"""수집 운영 알림(slack_alert) 테스트. 실제 S3·Slack 을 부르지 않는다."""
from __future__ import annotations

import gzip
import io
import json

import pytest
import requests

from rebom.ingestion import slack_alert as sa

PREV, RUN = "20261130T030012-aaaaaa", "20261201T030013-bbbbbb"
URL = sa.WEBHOOK_PREFIX + "T000/B000/secretvalue"


class NotFound(Exception):
    response = {"Error": {"Code": "NoSuchKey"}}


class FakeS3:
    def __init__(self):
        self.data: dict[str, bytes] = {}

    def put(self, key, obj):
        self.data[key] = json.dumps(obj).encode()

    def get_object(self, Bucket, Key):
        if Key not in self.data:
            raise NotFound()
        return {"Body": io.BytesIO(self.data[Key])}

    def get_paginator(self, _):
        return self

    def paginate(self, Bucket, Prefix):
        yield {"Contents": [{"Key": k} for k in sorted(self.data) if k.startswith(Prefix)]}

    def raw(self, run=RUN, **kw):
        self.put(f"{sa.RAW_PREFIX}/dt={sa.run_dt(run)}/run_id={run}/manifest.json", {"status": "ok", **kw})

    def events(self, run=RUN, hold=(), deferred=(), conflicts=(), closed=()):
        p = f"{sa.EVENTS_PREFIX}/dt={sa.run_dt(run)}/run_id={run}"
        self.put(f"{p}/manifest.json", {"reprocess_ids": list(hold), "lookup_deferred_ids": list(deferred),
                                        "conflicts": [{"desertionNo": c} for c in conflicts]})
        rows = [{"event": "vanished", "desertionNo": no, "processState": st} for no, st in closed]
        self.data[f"{p}/events.jsonl.gz"] = gzip.compress("\n".join(json.dumps(r) for r in rows).encode())

    def photos(self, bronze=RUN, photo_run="20261201T030653-cccccc", **kw):
        self.put(f"{sa.IMAGE_RUNS_PREFIX}/dt={sa.run_dt(photo_run)}/run_id={photo_run}/manifest.json",
                 {"status": "ok", "bronze_run_id": bronze, "counts": {"to_process": 800}, **kw})


@pytest.fixture
def s3():
    f = FakeS3()
    f.raw()
    f.photos()
    f.events(PREV)
    f.events()
    return f


def run(s3, run_id=RUN, **kw):
    return sa.check(s3, "b", run_id, **kw)


def test_normal_day_is_silent(s3):
    assert run(s3) == []


def test_count_mismatch_alone_is_silent(s3):
    s3.raw(partitions=[{"complete": False, "reason": "count_mismatch"}], warnings=["list_protect: 불완전(count_mismatch)"])
    assert run(s3) == []


@pytest.mark.parametrize("kind,label", [("hold", "보류"), ("deferred", "확정 미룸"), ("conflicts", "충돌")])
def test_new_unconfirmed_notice_is_sent_once(s3, kind, label):
    s3.events(**{kind: ["111"]})
    (msg,) = run(s3)
    assert f"[{label}] 새로 1건" in msg and "desertionNo=111" in msg and RUN in msg
    s3.events(PREV, **{kind: ["111"]})  # 다음 날도 이어지면 보내지 않는다
    assert run(s3) == []


def test_only_new_one_is_listed(s3):
    s3.events(PREV, hold=["111"])
    s3.events(hold=["111", "222"])
    (msg,) = run(s3)
    assert "222" in msg and "111" not in msg


def test_kind_change_is_new(s3):
    """보류(구간 불완전)와 충돌(목록에는 없는데 보호중)은 사람이 볼 이유가 달라 바뀌면 다시 알린다."""
    s3.events(PREV, hold=["111"])
    s3.events(conflicts=["111"])
    (msg,) = run(s3)
    assert "[충돌] 새로 1건" in msg


@pytest.mark.parametrize("kind", ["hold", "deferred"])
def test_release_is_sent_with_closed_state(s3, kind):
    s3.events(PREV, **{kind: ["111"]})
    s3.events(closed=[("111", "종료(안락사)")])
    (msg,) = run(s3)
    assert "[보류 풀림] 1건" in msg and "111: 종료(안락사)" in msg


def test_release_back_to_list(s3):
    s3.events(PREV, hold=["111"])
    (msg,) = run(s3)
    assert "종료로 확정되지 않음" in msg


def test_conflict_gone_is_silent(s3):
    s3.events(PREV, conflicts=["111"])
    assert run(s3) == []


def test_missing_events_does_not_report_release(s3):
    """이벤트 작업이 실패해 manifest 가 없으면 '풀렸다'고 잘못 알리지 않는다."""
    s3.events(PREV, hold=["111"])
    for k in [k for k in s3.data if k.startswith(sa.EVENTS_PREFIX) and RUN in k]:
        del s3.data[k]
    assert run(s3) == []


def test_compares_with_latest_previous_run(s3):
    s3.events("20261129T030012-dddddd", hold=["111"])
    s3.events(PREV)
    s3.events("20261202T030000-eeeeee", hold=["111"])  # 나중 실행은 비교 대상이 아니다
    s3.events(hold=["111"])
    (msg,) = run(s3)
    assert "[보류] 새로 1건" in msg


def test_long_list_is_cut(s3):
    s3.events(hold=[f"{i:03d}" for i in range(13)])
    (msg,) = run(s3)
    assert "새로 13건" in msg and "외 3건" in msg and "012" not in msg


def test_photo_limit(s3):
    s3.photos(counts={"to_process": 2000})
    assert run(s3) == []
    s3.photos(counts={"to_process": 2801})
    (msg,) = run(s3)
    assert "2,801칸" in msg and "801칸이 다음 실행으로" in msg


@pytest.mark.parametrize("status", ["aborted", "in_progress"])
def test_photo_not_ok(s3, status):
    s3.photos(status=status, abort_reason="snapshot: X")
    (msg,) = run(s3)
    assert f"[사진 수집] status={status}" in msg and "snapshot: X" in msg


def test_photo_of_other_run_is_ignored(s3):
    s3.photos(bronze=PREV, photo_run="20261201T090000-ffffff", status="aborted", updated_at="9")
    assert run(s3) == []


def test_photo_retry_uses_latest(s3):
    s3.photos(status="aborted", updated_at="2026-12-01T03:10:00+09:00")
    s3.photos(photo_run="20261201T032000-ffffff", updated_at="2026-12-01T03:25:00+09:00")
    assert run(s3) == []


@pytest.mark.parametrize("missing", ["", "None"])
def test_aborted_run_without_xcom(s3, missing):
    s3.raw(status="aborted", warnings=["중단: 보호중 목록이 0건. 상태를 갱신하지 않음", "기타"])
    (msg,) = run(s3, missing, dt="2026-12-01")
    assert "[공고 수집] status=aborted" in msg and "보호중 목록이 0건" in msg and "기타" not in msg


def test_no_run_and_no_manifest_is_silent():
    assert run(FakeS3(), "None", dt="2026-12-01") == []


def test_read_error_is_not_treated_as_missing(s3):
    class Denied(Exception):
        response = {"Error": {"Code": "AccessDenied"}}

    def denied(**_):
        raise Denied()

    s3.get_object = denied
    with pytest.raises(Denied):
        run(s3)


# ---------- 보내기: 주소가 새지 않고, 실패해도 DAG 를 실패시키지 않는다 ----------

class Secrets:
    def __init__(self, value):
        self.value = value

    def get_secret_value(self, SecretId):
        assert SecretId == "rebom/dev/ingest/slack_webhook_url"
        return {"SecretString": self.value}


def use(monkeypatch, s3, value=URL, post=None):
    monkeypatch.delenv("REBOM_SLACK_SECRET_ID", raising=False)
    monkeypatch.setattr(sa, "_client", lambda service, profile: s3 if service == "s3" else Secrets(value))
    sent = []
    if post is None:
        def post(url, text):
            sent.append(text)
            return True
    monkeypatch.setattr(sa, "send", post)
    return sent


def test_main_sends_alert(monkeypatch, capsys, s3):
    s3.events(hold=["111"])
    sent = use(monkeypatch, s3)
    assert sa.main(["check", "--run-id", RUN, "--bucket", "b"]) == 0
    assert len(sent) == 1 and "111" in sent[0]
    assert "secretvalue" not in capsys.readouterr().out


def test_dry_run_does_not_read_webhook(monkeypatch, capsys, s3):
    s3.events(hold=["111"])
    sent = use(monkeypatch, s3)
    monkeypatch.setattr(sa, "load_webhook", lambda c: pytest.fail("읽으면 안 됨"))
    assert sa.main(["check", "--run-id", RUN, "--bucket", "b", "--dry-run"]) == 0
    assert sent == [] and "[보류] 새로 1건" in capsys.readouterr().out


def test_silent_day_does_not_read_webhook(monkeypatch, s3):
    use(monkeypatch, s3)
    monkeypatch.setattr(sa, "load_webhook", lambda c: pytest.fail("읽으면 안 됨"))
    assert sa.main(["check", "--run-id", RUN, "--bucket", "b"]) == 0


def test_check_error_is_reported_and_exits_zero(monkeypatch, s3):
    sent = use(monkeypatch, s3)

    def boom(*a, **k):
        raise RuntimeError("secretvalue")

    monkeypatch.setattr(sa, "check", boom)
    assert sa.main(["check", "--run-id", RUN, "--bucket", "b"]) == 0
    assert "점검을 끝내지 못함" in sent[0] and "RuntimeError" in sent[0] and "secretvalue" not in sent[0]


@pytest.mark.parametrize("value", ['{"url": "x-secretvalue"}', "http://evil/secretvalue", ""])
def test_bad_webhook_value_is_not_logged(monkeypatch, capsys, s3, value):
    s3.events(hold=["111"])
    sent = use(monkeypatch, s3, value=value)
    assert sa.main(["check", "--run-id", RUN, "--bucket", "b"]) == 0
    assert sent == [] and "secretvalue" not in capsys.readouterr().out


def test_webhook_value_is_trimmed():
    assert sa.load_webhook(Secrets(f" {URL}\n")) == URL


@pytest.mark.parametrize("status,ok", [(200, True), (302, False), (404, False), (500, False)])
def test_send_status(status, ok, capsys):
    seen = {}

    def post(url, **kw):
        seen.update(kw)
        r = requests.Response()
        r.status_code = status
        r._content = URL.encode()
        return r

    assert sa.send(URL, "hi", post, sleep=lambda s: None) is ok
    assert seen["allow_redirects"] is False and seen["timeout"]
    assert "secretvalue" not in capsys.readouterr().out


def test_send_exception_hides_url(capsys):
    def post(url, **kw):
        raise requests.ConnectionError(url)

    assert sa.send(URL, "hi", post, sleep=lambda s: None) is False
    out = capsys.readouterr().out
    assert "ConnectionError" in out and "secretvalue" not in out


def send_with(*outcomes):
    """순서대로 상태 코드 또는 예외를 내는 가짜 post 로 보낸다. (결과, 보낸 횟수, 기다린 초)"""
    todo, waits, calls = list(outcomes), [], []

    def post(url, **kw):
        calls.append(kw["json"]["text"])
        o = todo.pop(0)
        if isinstance(o, Exception):
            raise o
        res = requests.Response()
        res.status_code = o
        return res

    return sa.send(URL, "hi", post, sleep=waits.append), len(calls), waits


@pytest.mark.parametrize("first", [429, 500, 503, requests.Timeout(), requests.ConnectionError()])
def test_temporary_error_is_retried(first):
    assert send_with(first, 200) == (True, 2, [sa.SEND_WAIT])


@pytest.mark.parametrize("error", [500, 429, requests.Timeout()])
def test_gives_up_after_three_attempts(error):
    assert send_with(error, error, error, 200) == (False, 3, [sa.SEND_WAIT] * 2)


@pytest.mark.parametrize("error", [302, 400, 403, 404, 410, requests.exceptions.InvalidURL()])
def test_permanent_error_is_not_retried(error):
    assert send_with(error, 200) == (False, 1, [])


def test_success_sends_once():
    assert send_with(200, 200) == (True, 1, [])


def test_second_message_is_sent_even_if_first_fails(monkeypatch, s3):
    s3.events(hold=["111"])
    s3.photos(counts={"to_process": 2801})
    tried = []
    use(monkeypatch, s3, post=lambda url, text: bool(tried.append(text)))
    assert sa.main(["check", "--run-id", RUN, "--bucket", "b"]) == 0
    assert len(tried) == 2
