"""운영 기록(마이그레이션 008·009, common/ops_log·ops_summary, storage/silver/ops_stats, 동기화 기록 줄) 시험. DB·S3 없이 돈다."""
from __future__ import annotations

import ast
import io
import json
import re
import sys
from pathlib import Path

import pytest

from rebom.common import ops_log, ops_summary
from rebom.storage.silver import ops_stats

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "db" / "migrations" / "008_ops_records.sql"
DBML = ROOT / "docs" / "schema" / "rds.dbml"
RUN = "20261127T030011-9c41a2"
AT = "2026-11-27T03:44:02+09:00"


def _enum(name: str) -> list[str]:
    body = re.search(rf"^Enum {name} \{{\n(.*?)^\}}", DBML.read_text(encoding="utf-8"), re.S | re.M).group(1)
    return re.findall(r'^\s+"([^"]+)"', body, re.M)


# ───────── 값 목록이 마이그레이션·DBML·코드에서 같은지 ─────────

def _latest_reason_check() -> tuple[str, ...]:
    """원인 코드 CHECK 를 마지막으로 정의한 마이그레이션의 값 (008 CREATE TABLE → 009 ALTER … ADD CONSTRAINT)."""
    found = None
    for path in sorted((ROOT / "db" / "migrations").glob("*.sql")):
        sql = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8"))
        for m in re.finditer(r"CHECK \(reason_code IN \((.*?)\)\)", sql, re.S):
            found = tuple(re.findall(r"'([a-z_]+)'", m.group(1)))
    assert found
    return found


def test_reason_codes_match_migration_and_dbml():
    assert _latest_reason_check() == ops_log.REASON_CODES
    assert tuple(_enum("ops_reason_code")) == ops_log.REASON_CODES
    # 009 는 008 의 값을 그대로 두고 뒤에만 더한다(옛 기록이 CHECK 에 걸리지 않게)
    sql8 = MIGRATION.read_text(encoding="utf-8")
    old = re.findall(r"'([a-z_]+)'", re.search(r"reason_code\s+text\s+NOT NULL CHECK \(reason_code IN \((.*?)\)\)",
                                               sql8, re.S).group(1))
    assert ops_log.REASON_CODES[:len(old)] == tuple(old)


def test_status_and_stage_match_migration_and_dbml():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert tuple(_enum("ops_run_status")) == ops_log.STATUSES
    assert f"'{ops_log.STAGE.pattern}'" in sql
    for value in _enum("ops_stage"):
        assert ops_log.STAGE.fullmatch(value.replace("<task>", "photo_trait").replace("<route>", "tag")), value
    subject = re.search(r"subject_type IN \((.*?)\)", sql).group(1)
    assert tuple(re.findall(r"'([a-z_]+)'", subject)) == ops_log.SUBJECT_TYPES


# ───────── 줄 만들기 ─────────

def test_rows_validate_and_scrub_owner_fields():
    row = ops_log.failure_row("test", RUN, "silver_notice", "animal", "448567202600142", "raw_content_conflict",
                              observed_at=AT, blocking=True,
                              evidence={"sources": ["a"], "careOwnerNm": "x", "nested": [{"callTel": "y", "ok": 1}]})
    assert row["evidence"] == {"sources": ["a"], "nested": [{"ok": 1}]}
    assert row["blocking"] is True
    with pytest.raises(ValueError):
        ops_log.failure_row("test", RUN, "silver_notice", "animal", "1", "made_up", observed_at=AT)
    with pytest.raises(ValueError):
        ops_log.stage_row("test", RUN, "silver", "ok", started_at=AT)
    with pytest.raises(ValueError):
        ops_log.stage_row("staging", RUN, "bronze", "ok", started_at=AT)
    assert ops_log.stage_row("test", RUN, "gold_photo_trait", "warn", started_at=AT)["stage"] == "gold_photo_trait"


def test_fingerprint_ignores_order_and_type_case():
    a = ops_log.fingerprint([("b", "int"), ("a", "string")])
    assert a == ops_log.fingerprint([("a", "STRING"), ("b", "int")])
    assert a != ops_log.fingerprint([("a", "string")])
    assert len(a) == 64


class FakeConn:
    def __init__(self, latest=None):
        self.sql, self.latest = [], latest

    def transaction(self):
        import contextlib

        return contextlib.nullcontext()

    def execute(self, sql, params=()):
        self.sql.append((sql.split()[0], sql, list(params)))
        conn = self

        class R:
            def fetchone(self):
                return conn.latest

        return R()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_write_replaces_failures_per_stage_and_skips_same_schema():
    st = ops_log.stage_row("test", RUN, "silver_notice", "failed", started_at=AT, stats={"x": 1})
    fl = ops_log.failure_row("test", RUN, "silver_notice", "animal", "1", "raw_content_conflict", observed_at=AT)
    sc = ops_log.schema_row("test", "gold", "gold_animal_tag", "rebom_gold.gold_animal_tag_test", 3,
                            [("subject_type", "string")], observed_at=AT)
    conn = FakeConn(latest=(sc["fingerprint"] + "  ", 3))
    out = ops_log.write(conn, stages=[st], failures=[fl], schemas=[sc],
                        replace_failures_for=[("test", RUN, "photo")])
    assert out == {"stages": 1, "failures": 1, "schemas": 0}
    kinds = [k for k, _, _ in conn.sql]
    assert kinds == ["INSERT", "DELETE", "DELETE", "INSERT", "SELECT"]
    assert "ON CONFLICT (env, bronze_run_id, stage) DO UPDATE" in conn.sql[0][1]
    assert json.loads(conn.sql[0][2][11]) == {"x": 1}  # stats 는 JSON 문자열 + ::jsonb
    conn2 = FakeConn(latest=("0" * 64, 2))
    assert ops_log.write(conn2, schemas=[sc])["schemas"] == 1


def test_safe_write_never_raises(monkeypatch, capsys):
    def boom():
        raise ConnectionError("no route to RDS")

    assert "ConnectionError" in ops_log.safe_write(stages=[], connect=boom)
    assert "OPS_LOG_SKIPPED" in capsys.readouterr().err
    monkeypatch.setenv("REBOM_OPS_LOG", "off")
    assert ops_log.safe_write(connect=boom) == "OPS_LOG_DISABLED"


# ───────── Silver 건수 기록 ─────────

def test_notice_stats_counts_without_values():
    prepared = {
        "ready": True, "run_id": RUN,
        "notice_delta_rows": [
            {"desertion_no": "1", "weight_parse_status": "ambiguous", "special_mark": "비공개 내용"},
            {"desertion_no": "2", "color_parse_status": "needs_review"},
            {"desertion_no": "3"},
        ],
        "history_rows": [
            {"event_type": "CHANGED", "previous_state_raw": "보호중", "process_state_raw": "종료(입양)"},
            {"event_type": "INITIAL", "previous_state_raw": None, "process_state_raw": "보호중"},
        ],
        "actual_closed_ids": ["2"], "inferred_closed_ids": [], "lookup_deferred_ids": [], "event_conflicts": [],
        "total_input": 5, "unique_count": 4, "unchanged_count": 1,
    }
    s = ops_stats.build_notice_stats(prepared, [{"desertion_no": "2"}, {"desertion_no": "3"}])
    assert (s["insert_count"], s["update_count"]) == (1, 2)
    assert (s["total_input"], s["unique_count"], s["unchanged_count"]) == (5, 4, 1)  # 화면의 입력 건수
    assert s["transitions"] == {"보호중 → 종료(입양)": 1}
    assert s["parse_hold"] == {"weight_parse_status": {"ambiguous": 1}, "color_parse_status": {"needs_review": 1}}
    assert "비공개 내용" not in json.dumps(s, ensure_ascii=False)


def test_notice_stats_keeps_conflicts_and_save_failure_is_quiet(capsys):
    s = ops_stats.build_notice_stats({"ready": False, "run_id": RUN, "stage": "NOTICE_DELTA", "conflicts": [
        {"desertion_no": "448567202600142", "sources": ["list_protect", "updated"], "reason": "raw_content_conflict"}]}, [])
    assert s["conflicts"][0]["desertion_no"] == "448567202600142"

    class S3:
        def __init__(self):
            self.put = {}

        def put_object(self, Bucket, Key, Body, ContentType):
            self.put[Key] = json.loads(Body)

    s3 = S3()
    assert ops_stats.save_notice_stats_s3(s3, "b", "test", s) is None
    assert s3.put["ops/test/silver_notice/20261127T030011-9c41a2.json"]["ready"] is False

    class Broken:
        def put_object(self, **kw):
            raise PermissionError("AccessDenied")

    assert "PermissionError" in ops_stats.save_notice_stats_s3(Broken(), "b", "test", s)
    assert "OPS_STATS_SKIPPED" in capsys.readouterr().err


# ───────── 요약 태스크 ─────────

BRONZE = {
    "run_id": RUN, "fetched_at": "2026-11-27T03:00:11+09:00", "status": "ok", "mode": "incremental", "calls": 90,
    "code_version": "2026-11-03", "dropped_count": 3, "duplicate_count": 41,
    "files": [{"kind": "updated", "record_count": 1288}, {"kind": "list_protect", "record_count": 7409}],
    "partitions": [
        {"kind": "list_protect", "start_date": "20261120", "end_date": "20261127", "total_count": 7412,
         "received_count": 7409, "complete": False, "reason": "count_mismatch"},
        {"kind": "updated", "start_date": "20261126", "end_date": "20261127", "total_count": 1288,
         "received_count": 1288, "complete": True},
    ],
}
PHOTO = {"run_id": "20261127T032004-71be0d", "bronze_run_id": RUN, "status": "ok", "generated_at": "2026-11-27T03:20:04+09:00",
         "updated_at": "2026-11-27T03:41:10+09:00", "counts": {"stored": 212, "failed": 2, "to_process": 214},
         "failed": [{"desertionNo": "448567202600131", "slot": 2, "status": "failed", "reason": "not_found", "attempts": 1},
                    {"desertionNo": "448567202600132", "slot": 1, "status": "gave_up", "reason": "timeout", "attempts": 3}]}


def test_bronze_and_photo_rows():
    stage, failures = ops_summary.bronze_rows("test", BRONZE, manifest_key="k")
    assert (stage["status"], stage["input_count"], stage["output_count"]) == ("ok", 8700, 8697)  # 건수 불일치·버린 항목은 정보
    assert [f["reason_code"] for f in failures] == ["count_mismatch", "dropped_row"]
    assert failures[0]["subject_key"] == "list_protect 20261120~20261127"
    stage, failures = ops_summary.photo_rows("test", PHOTO)
    assert (stage["stage"], stage["input_count"], stage["output_count"]) == ("photo", 214, 212)
    assert [(f["subject_key"], f["reason_code"]) for f in failures] == [
        ("448567202600131#2", "not_found"), ("448567202600132#1", "gave_up")]
    aborted, fl = ops_summary.bronze_rows("test", {**BRONZE, "status": "aborted", "partitions": [], "dropped_count": 0})
    assert aborted["status"] == "failed" and fl[0]["reason_code"] == "aborted" and fl[0]["blocking"] is True


def test_silver_rows_blocking_conflicts_only():
    stats = {"ready": False, "stage": "NOTICE_DELTA", "observed_at": AT, "conflicts": [
        {"desertion_no": "448567202600142", "sources": ["list_protect", "updated"], "reason": "raw_content_conflict"}]}
    stage, failures = ops_summary.silver_notice_rows("test", RUN, stats)
    assert stage["status"] == "failed"
    assert [(f["subject_key"], f["blocking"]) for f in failures] == [("448567202600142", True)]
    ok, none = ops_summary.silver_notice_rows("test", RUN, {"ready": True, "insert_count": 286, "update_count": 512,
                                                            "total_input": 19150,
                                                            "parse_hold": {"weight_parse_status": {"ambiguous": 61}}})
    assert ok["status"] == "warn" and ok["output_count"] == 798 and none == []  # 값 보류는 실패 줄이 아님
    assert ok["input_count"] == 19150


JOURNAL = {"run_id": "20261127T032004-71be0d", "manifest_status": "ok", "processing_status": "APPLIED",
           "applied_count": 212, "failed_count": 2, "needs_review": True,
           "processed_at": "2026-11-26T18:45:00+00:00", "current_snapshot_id": 7}


def test_silver_photo_rows_from_journal():
    st = ops_summary.silver_photo_rows("test", RUN, JOURNAL, journal_key="j")
    assert (st["stage"], st["status"], st["input_count"], st["output_count"], st["failed_count"]) == (
        "silver_photo", "warn", 214, 212, 2)
    assert st["finished_at"] == JOURNAL["processed_at"] and st["stats"]["journal_key"] == "j"
    clean = ops_summary.silver_photo_rows("test", RUN, {**JOURNAL, "failed_count": 0, "needs_review": False})
    assert clean["status"] == "ok"


def test_gold_rows_counts_and_cost():
    stages = ops_summary.gold_rows("test", RUN,
        [{"gold_run_id": "g1", "task": "photo_trait", "version": "photo_trait@1", "publish_id": f"silver_{RUN}",
          "started_at": "2026-11-27T04:02:11+09:00"}],
        [{"gold_run_id": "g1", "status": "OK"}, {"gold_run_id": "g1", "status": "OK"},
         {"gold_run_id": "g1", "status": "FAILED"}, {"gold_run_id": "other", "status": "OK"}],
        [{"gold_run_id": "g1", "status": "OK", "cost_usd": 0.003, "latency_ms": 1000, "requested_model": "m", "response_model": "m"},
         {"gold_run_id": "g1", "status": "ERROR", "cost_usd": None, "latency_ms": 3000, "requested_model": "m", "response_model": "n"}])
    (s,) = stages
    assert (s["stage"], s["status"], s["input_count"], s["output_count"], s["failed_count"]) == ("gold_photo_trait", "warn", 3, 2, 1)
    assert s["stats"]["calls"] == 2 and s["stats"]["call_errors"] == 1 and s["stats"]["cost_usd"] == 0.003
    assert s["stats"]["models"] == {"m → m": 1, "m → n": 1}
    assert s["finished_at"] is None  # 처리 시각이 없으면 비움


def test_gold_rows_finished_at_is_last_inference():
    from datetime import datetime, timezone

    t1, t2 = datetime(2026, 12, 7, 18, 25, tzinfo=timezone.utc), datetime(2026, 12, 7, 18, 27, tzinfo=timezone.utc)
    (s,) = ops_summary.gold_rows("test", RUN, [{"gold_run_id": "g1", "task": "image_embedding", "started_at": t1}],
                                 [{"gold_run_id": "g1", "status": "OK", "gold_updated_at": t2},
                                  {"gold_run_id": "g1", "status": "OK", "gold_updated_at": t1}], [])
    assert (s["started_at"], s["finished_at"]) == (t1.isoformat(), t2.isoformat())


def test_tag_rows_group_by_task_in_publish_window():
    from datetime import datetime, timezone

    at = lambda m: datetime(2026, 12, 7, 19, m, tzinfo=timezone.utc)  # noqa: E731
    inference = [
        {"task": "photo_trait", "version": "photo_trait@1", "status": "OK", "gold_run_id": "r1", "gold_updated_at": at(5)},
        {"task": "photo_trait", "version": "photo_trait@1", "status": "FAILED", "gold_run_id": "r1", "gold_updated_at": at(9)},
        {"task": "photo_breed", "version": "photo_breed@1", "status": "OK", "gold_run_id": "r1", "gold_updated_at": at(6)},
        {"task": "photo_breed", "version": "photo_breed@1", "status": "NO_RESULT", "gold_run_id": "r1",
         "gold_updated_at": at(7)},
        {"task": "text_personality", "version": "text_personality@1", "status": "NO_TEXT", "gold_run_id": "t2",
         "gold_updated_at": at(30)},
        {"task": "text_health", "version": "text_health@2", "status": "OK", "gold_run_id": "t1", "gold_updated_at": at(20)},
        {"task": "text_health", "version": "text_health@2", "status": "OK", "gold_run_id": "t2", "gold_updated_at": at(30)},
    ]
    requests = [{"task": "photo_trait", "status": "OK", "cost_usd": 0.01, "latency_ms": 900, "requested_at": at(1),
                 "requested_model": "google/gemini-3.1-flash-lite", "response_model": "gemini-3.1-flash-lite"},
                {"task": "photo_trait", "status": "ERROR", "cost_usd": None, "latency_ms": 100, "requested_at": at(8)},
                {"task": "text_jev", "status": "OK", "cost_usd": 0.002, "latency_ms": 500, "requested_at": at(29),
                 "gold_run_id": "t2"}]
    rows = {r["stage"]: r for r in ops_summary.tag_rows("prod", RUN, f"silver_{RUN}", inference, requests)}
    assert set(rows) == {"gold_photo_trait", "gold_photo_breed", "gold_text_health", "gold_text_personality"}
    pb = rows["gold_photo_breed"]  # '닮은 품종 없음'(NO_RESULT)도 처리 끝난 것
    assert (pb["input_count"], pb["output_count"], pb["failed_count"]) == (2, 2, 0)
    # 글 태깅은 한 요청(text_jev)으로 두 작업을 묻는다 → 같은 실행의 작업들에 같이 붙임
    tp = rows["gold_text_personality"]
    assert (tp["stats"]["calls"], tp["stats"]["shared_request_tasks"]) == (1, ["text_jev"])
    assert rows["gold_text_health"]["stats"]["calls"] == 1
    pt = rows["gold_photo_trait"]
    assert (pt["status"], pt["input_count"], pt["output_count"], pt["failed_count"]) == ("warn", 2, 1, 1)
    assert (pt["started_at"], pt["finished_at"]) == (at(1).isoformat(), at(9).isoformat())  # 첫 요청 ~ 마지막 처리
    assert (pt["gold_run_id"], pt["publish_id"], pt["stats"]["calls"], pt["stats"]["call_errors"]) == (
        "r1", f"silver_{RUN}", 2, 1)
    th = rows["gold_text_health"]  # 창 안에 두 번 돈 실행은 합치고, gold_run_id 는 stats 에만
    assert (th["input_count"], th["gold_run_id"], th["stats"]["gold_run_ids"]) == (2, None, ["t1", "t2"])
    assert th["started_at"] == at(20).isoformat()
    # 모델명(요청 → 응답)도 작업별로 센다 (12-09 전 기록에는 없음)
    assert pt["stats"]["models"] == {"google/gemini-3.1-flash-lite → gemini-3.1-flash-lite": 1, "None → None": 1}
    assert pt["stats"]["versions"] == ["photo_trait@1"]



def test_tag_rows_include_text_card_summary():
    """글 카드 LLM 정리(text_card)는 gold_run_input 이 없어 발행 창으로 모은다 (status 는 소문자 ok)."""
    from datetime import datetime, timezone

    at = datetime(2026, 12, 8, 19, 0, tzinfo=timezone.utc)
    inference = [{"task": "text_card", "version": "text_card@3", "status": "ok", "gold_run_id": "c1",
                  "gold_updated_at": at}]
    requests = [{"task": "text_card", "status": "ok", "cost_usd": 0.00044, "latency_ms": 1200, "requested_at": at,
                 "gold_run_id": "c1", "requested_model": "anthropic/claude-haiku-4.5", "response_model": "claude-haiku-4.5"}]
    [row] = ops_summary.tag_rows("prod", RUN, f"silver_{RUN}", inference, requests)
    assert row["stage"] == "gold_text_card" and (row["input_count"], row["output_count"]) == (1, 1)
    assert row["stats"]["models"] == {"anthropic/claude-haiku-4.5 → claude-haiku-4.5": 1}
    assert row["stats"]["versions"] == ["text_card@3"]


class FakeS3:
    def __init__(self, objects):
        self.objects = objects

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise KeyError(f"NoSuchKey {Key}")
        return {"Body": io.BytesIO(json.dumps(self.objects[Key]).encode())}

    def get_paginator(self, name):
        s3 = self

        class P:
            def paginate(self, Bucket, Prefix):
                yield {"Contents": [{"Key": k} for k in s3.objects if k.startswith(Prefix)]}

        return P()


def test_collect_s3_marks_missing_stages_skipped():
    s3 = FakeS3({
        f"bronze/rescue/raw/dt=2026-11-27/run_id={RUN}/manifest.json": BRONZE,
        "bronze/rescue/image_runs/dt=2026-11-27/run_id=20261127T032004-71be0d/manifest.json": PHOTO,
        "bronze/rescue/image_runs/dt=2026-11-27/run_id=x/manifest.json": {**PHOTO, "bronze_run_id": "other"},
    })
    stages, failures = ops_summary.collect_s3(s3, "b", "test", RUN)
    assert [(s["stage"], s["status"]) for s in stages] == [
        ("bronze", "ok"), ("photo", "warn"), ("silver_notice", "skipped"), ("silver_photo", "skipped"),
        ("silver_publish", "skipped")]
    assert len(failures) == 4


PUBLISH = {"bronze_run_id": RUN, "publish_id": f"silver_{RUN}", "publish_seq": 3, "status": "READY",
           "published_at": "2026-11-26T18:30:00+00:00", "photo_journal_key": "journals/photo/p.json"}


def test_collect_s3_reads_silver_photo_journal_from_publish():
    s3 = FakeS3({f"pub/silver_{RUN}.json": PUBLISH, "journals/photo/p.json": JOURNAL})
    stages, _ = ops_summary.collect_s3(s3, "b", "test", RUN, publish_prefix="pub")
    by = {s["stage"]: s for s in stages}
    assert (by["silver_photo"]["status"], by["silver_photo"]["output_count"]) == ("warn", 212)
    assert by["silver_publish"]["status"] == "ok"


def test_collect_s3_bronze_finished_at_from_file_time():
    from datetime import datetime, timezone

    key = f"bronze/rescue/raw/dt=2026-11-27/run_id={RUN}/manifest.json"
    s3 = FakeS3({key: BRONZE})
    s3.head_object = lambda Bucket, Key: {"LastModified": datetime(2026, 11, 26, 18, 1, 30, tzinfo=timezone.utc)}
    stages, _ = ops_summary.collect_s3(s3, "b", "test", RUN)
    assert stages[0]["finished_at"] == "2026-11-26T18:01:30+00:00"


def test_publish_window_and_latest():
    later = "20261128T030011-aaaaaa"
    s3 = FakeS3({f"pub/silver_{RUN}.json": PUBLISH,
                 f"pub/silver_{later}.json": {**PUBLISH, "bronze_run_id": later, "publish_seq": 4,
                                               "published_at": "2026-11-27T18:30:00+00:00"},
                 "pub/silver_20261129T030011-bbbbbb.json": {"status": "FAILED", "publish_seq": 5}})
    assert ops_summary.publish_window(s3, "b", "pub", RUN) == ("2026-11-26T18:30:00+00:00", "2026-11-27T18:30:00+00:00")
    assert ops_summary.publish_window(s3, "b", "pub", later) == ("2026-11-27T18:30:00+00:00", None)
    assert ops_summary.publish_window(s3, "b", "pub", "20261101T030011-cccccc") == (None, None)
    assert ops_summary.latest_publish_run(s3, "b", "pub") == later  # READY 중 가장 큰 순번


def test_main_latest_gold_only(capsys, monkeypatch):
    """after_tagging 끝: 가장 큰 순번 발행의 Gold 단계만 (S3 단계·스키마는 다시 쓰지 않음)."""
    monkeypatch.setattr(ops_summary, "s3_client", lambda profile=None: FakeS3({}))
    assert ops_summary.main(["--run-id", "latest", "--gold-only"]) == 0
    assert "READY 발행 없음" in capsys.readouterr().out

    seen = {}
    monkeypatch.setattr(ops_summary, "s3_client", lambda profile=None: FakeS3({f"pub/silver_{RUN}.json": PUBLISH}))
    monkeypatch.setattr(ops_summary, "collect_s3", lambda *a, **k: pytest.fail("gold-only 는 S3 단계를 모으지 않는다"))
    monkeypatch.setattr(ops_summary, "collect_schemas", lambda *a, **k: pytest.fail("스키마도 읽지 않는다"))
    monkeypatch.setattr(ops_summary, "collect_gold", lambda c, g, env, run, pub: seen.setdefault("gold", (run, pub)) and [])
    monkeypatch.setattr(ops_summary, "collect_tags",
                        lambda c, g, env, run, pub, since, until: seen.setdefault("tags", (since, until)) and [])
    import types

    import rebom.common.gold_catalog as gc
    monkeypatch.setattr(gc, "get_gold_environment", lambda name: object())
    # aws_catalog 는 boto3·pyiceberg 를 바로 import 한다. CI(기본 의존성)에는 없으니 가짜 모듈로 바꿔 끼운다.
    fake_ac = types.ModuleType("rebom.storage.silver.aws_catalog")
    fake_ac.get_aws_catalog = lambda profile=None: object()
    monkeypatch.setitem(sys.modules, "rebom.storage.silver.aws_catalog", fake_ac)
    assert ops_summary.main(["--run-id", "latest", "--gold-only", "--publish-prefix", "pub", "--dry-run"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["run_id"] == RUN and out["notes"] == []
    assert seen == {"gold": (RUN, f"silver_{RUN}"), "tags": (PUBLISH["published_at"], None)}


def test_main_without_run_id_and_manifest_is_quiet(capsys, monkeypatch):
    monkeypatch.setattr(ops_summary, "s3_client", lambda profile=None: FakeS3({}))
    assert ops_summary.main(["--run-id", "None", "--dt", "2026-11-27"]) == 0
    assert "manifest 없음" in capsys.readouterr().out


def test_main_records_aborted_run_found_by_date(capsys, monkeypatch):
    """중단된 수집은 XCom 이 없다. 그날 manifest 를 찾아 bronze 를 failed/aborted 로 남긴다(화면: 수집 상태 aborted)."""
    aborted = "20261127T050011-0000aa"  # 같은 날 뒤에 다시 돌린 실행(중단)
    objects = {
        f"bronze/rescue/raw/dt=2026-11-27/run_id={RUN}/manifest.json": BRONZE,
        f"bronze/rescue/raw/dt=2026-11-27/run_id={aborted}/manifest.json":
            {**BRONZE, "run_id": aborted, "status": "aborted", "partitions": [], "dropped_count": 0,
             "warnings": ["중단: 보호중 목록이 0건"]},
        "state/rescue_state.json": {"last_enupd": "20261126", "last_run_id": "20261126T030009-5b1c2d"},
    }
    monkeypatch.setattr(ops_summary, "s3_client", lambda profile=None: FakeS3(objects))
    assert ops_summary.main(["--run-id", "None", "--dt", "2026-11-27", "--dry-run"]) == 0
    out = json.loads(capsys.readouterr().out)
    bronze = out["stage_rows"][0]
    assert (out["run_id"], bronze["status"], bronze["stats"]["run_status"]) == (aborted, "failed", "aborted")
    assert bronze["stats"]["last_success_run_id"] == "20261126T030009-5b1c2d"
    assert bronze["stats"]["last_success_at"] == "2026-11-26T03:00:09+09:00"
    assert [f["reason_code"] for f in out["failure_rows"]] == ["aborted"]
    assert out["schemas"] == 0  # 중단된 날은 Gold·스키마를 읽지 않는다


def test_count_mismatch_and_dropped_row_are_info_not_warning():
    """건수 불일치·버린 항목은 날짜와 상관없이 정보(evidence.info)로만 남고 단계를 warn 으로 만들지 않는다."""
    parts = [{"kind": "list_protect", "start_date": "2025-08-07", "end_date": "2025-08-07", "total_count": 33,
              "received_count": 30, "complete": False, "reason": "count_mismatch"},
             {"kind": "list_notice", "start_date": "2023-02-01", "end_date": "2023-02-28", "total_count": 900,
              "received_count": 899, "complete": False, "reason": "count_mismatch"}]
    stage, failures = ops_summary.bronze_rows("test", {**BRONZE, "partitions": parts, "dropped_count": 2})
    assert [f["evidence"]["info"] for f in failures] == [True, True, True]
    assert failures[2]["reason_code"] == "dropped_row"
    assert (stage["status"], stage["failed_count"], stage["stats"]["info_partitions"]) == ("ok", 0, 2)
    assert not hasattr(ops_summary, "KNOWN_COUNT_EXCEPTIONS")


def test_reprocess_ids_become_one_hold_row_per_notice_on_silver_notice():
    """Silver 이벤트의 보류 공고는 공고마다 silver_notice 실패 줄(reprocess_hold)이 되고 그 단계를 warn 으로 만든다."""
    ekey = f"silver/rescue/events/dt=2026-11-27/run_id={RUN}/manifest.json"
    rows = ops_summary.reprocess_rows("test", RUN, {"reprocess_ids": ["A1", "A2"], "generated_at": "t"},
                                      events_key=ekey)
    assert [(r["stage"], r["subject_type"], r["subject_key"], r["reason_code"]) for r in rows] == [
        ("silver_notice", "animal", "A1", "reprocess_hold"), ("silver_notice", "animal", "A2", "reprocess_hold")]
    assert rows[0]["evidence_ref"] == ekey and not rows[0]["blocking"]
    assert ops_summary.reprocess_rows("test", RUN, {"reprocess_ids": []}) == []
    objects = {f"bronze/rescue/raw/dt=2026-11-27/run_id={RUN}/manifest.json": BRONZE,
               ekey: {"reprocess_ids": ["A1"], "generated_at": "t"}}
    stages, failures = ops_summary.collect_s3(FakeS3(objects), "b", "test", RUN)
    silver = next(s for s in stages if s["stage"] == "silver_notice")
    assert (silver["status"], silver["failed_count"]) == ("warn", 1)
    assert [f["reason_code"] for f in failures if f["stage"] == "silver_notice"] == ["reprocess_hold"]


def test_api_error_kinds_become_failure_rows():
    parts = [{"kind": "updated", "start_date": "2026-01-01", "end_date": "2026-01-31", "total_count": 5,
              "received_count": 5, "complete": True, "reason": "complete",
              "api_errors": {"timeout": 2, "result_code": {"03": 1, "99": 1}}},
             {"kind": "list_notice", "start_date": "2026-02-01", "end_date": "2026-02-28", "total_count": 5,
              "received_count": 5, "complete": False, "reason": "api_result_error", "result_code": "000",
              "api_errors": {"http_error": 1}},
             {"kind": "list_notice", "start_date": "2026-03-01", "end_date": "2026-02-01", "total_count": 5,
              "received_count": 5, "complete": False, "reason": "invalid_date_range"}]
    stage, failures = ops_summary.bronze_rows("test", {**BRONZE, "partitions": parts, "dropped_count": 0,
                                                       "api_errors": {"timeout": 2, "http_error": 1}})
    got = [(f["reason_code"], f["attempts"], f["evidence"].get("recovered")) for f in failures]
    assert got == [("api_timeout", 2, True), ("api_result_error", 2, True),
                   ("api_result_error", None, None), ("api_http_error", 1, False), ("invalid_partition", None, None)]
    assert failures[1]["message"].startswith("resultCode 03×1, 99×1")
    # 재시도해서 받은 오류는 목록에만, 불완전 구간·형식 오류는 warn
    assert (stage["status"], stage["failed_count"]) == ("warn", 3)
    assert stage["stats"]["api_errors"] == {"timeout": 2, "http_error": 1}
    clean, _ = ops_summary.bronze_rows("test", {**BRONZE, "partitions": parts[:1], "dropped_count": 0})
    assert clean["status"] == "ok"


# ───────── RDS 동기화 기록 줄 ─────────

def test_sync_ops_rows():
    sync_cli = pytest.importorskip("rebom.serving.sync.cli")
    from rebom.serving.sync import db

    args = sync_cli.build_parser().parse_args(["tag", "--publish-id", f"silver_{RUN}"])
    (stage,), fails = sync_cli.ops_rows(args, AT, result={"publish_id": f"silver_{RUN}", "publish_seq": 43})
    assert (stage["stage"], stage["bronze_run_id"], stage["status"], fails) == ("rds_tag", RUN, "ok", [])
    (stage,), (fail,) = sync_cli.ops_rows(args, AT, exc=db.StaleInput("older"))
    assert (stage["status"], fail["reason_code"], fail["blocking"]) == ("warn", "stale_input", False)
    _, (fail,) = sync_cli.ops_rows(args, AT, exc=RuntimeError("active_version.config_hash 가 다릅니다"))
    assert fail["reason_code"] == "config_hash_mismatch" and fail["blocking"] is True
    dry = sync_cli.build_parser().parse_args(["tag", "--dry-run", "--publish-id", f"silver_{RUN}"])
    assert sync_cli.ops_rows(dry, AT, result={}) == ([], [])


def test_sync_ops_rows_finds_run_from_ref_without_publish_id():
    """after_tagging 은 --publish-id 없이 돈다. 읽은 발행(Runner.ref)으로 키를 찾아야 rds_tag·rds_text_vector 가 남는다."""
    sync_cli = pytest.importorskip("rebom.serving.sync.cli")

    ref = {"silver_run_id": RUN, "publish_id": f"silver_{RUN}"}
    for route, result in (("tag", {"publish_seq": 16, "gold_rows": 900, "tag": {"upserts": 10, "deletes": 2}}),
                          ("text_vector", {"publish_seq": 16, "gold_rows": 800,
                                           "text_vector": {"upserts": 5, "deletes": 0, "unchanged": 795}})):
        args = sync_cli.build_parser().parse_args([route])
        assert sync_cli.ops_rows(args, AT, result=result) == ([], [])  # 예전 동작: 키를 몰라 쓰지 않음
        (stage,), _ = sync_cli.ops_rows(args, AT, result=result, ref=ref)
        assert (stage["stage"], stage["bronze_run_id"], stage["publish_id"]) == (f"rds_{route}", RUN, f"silver_{RUN}")
    # 결과 없이 실패해도 기록한다
    args = sync_cli.build_parser().parse_args(["tag"])
    (stage,), (fail,) = sync_cli.ops_rows(args, AT, exc=RuntimeError("photo_vector 를 먼저"), ref=ref)
    assert (stage["status"], stage["input_count"], fail["reason_code"]) == ("failed", None, "sync_error")
    # 활성 버전이 없어 건너뛴 text_vector 는 skipped
    args = sync_cli.build_parser().parse_args(["text_vector"])
    (stage,), _ = sync_cli.ops_rows(args, AT, result={"route": "text_vector", "skipped": "없음"}, ref=ref)
    assert (stage["status"], stage["output_count"]) == ("skipped", None)


def test_sync_ops_rows_fill_counts():
    """화면의 '입력 → 출력' 칸. 예전에는 stats 에만 있고 input_count·output_count 가 비어 '—' 로 보였다."""
    sync_cli = pytest.importorskip("rebom.serving.sync.cli")

    notice = {"silver_run_id": RUN, "silver_rows": 25189,
              "notice": {"upserts": 21296, "unchanged": 0, "closed_now": 442}}
    args = sync_cli.build_parser().parse_args(["notice_status"])
    (stage,), _ = sync_cli.ops_rows(args, AT, result=notice)
    assert (stage["input_count"], stage["output_count"]) == (25189, 21296)

    photo = {"publish_id": f"silver_{RUN}", "publish_seq": 16, "silver_photos": 48733,
             "photo": {"upserts": 637, "deletes": 3, "unchanged": 44098, "no_notice": 3995},
             "image_vector": {"version": "image_embedding@1", "gold_vectors": 558, "upserts": 637, "deletes": 1}}
    args = sync_cli.build_parser().parse_args(["photo_vector"])
    (stage,), _ = sync_cli.ops_rows(args, AT, result=photo)
    assert (stage["input_count"], stage["output_count"]) == (48733, 640 + 638)
    # 활성 image_embedding 이 없으면 image_vector 는 안내 문장 → 사진 칸만 센다
    (stage,), _ = sync_cli.ops_rows(args, AT, result={**photo, "image_vector": "건너뜀"})
    assert stage["output_count"] == 640


def test_sync_silver_env_sets_paths_and_ops_env(monkeypatch):
    """--silver-env 가 Silver 경로·보호소 표의 기본값과 운영 기록 env 를 정한다 (12/1 prod 전환)."""
    sync_cli = pytest.importorskip("rebom.serving.sync.cli")
    from rebom.storage.silver import environment_config as ec

    monkeypatch.delenv("REBOM_OPS_ENV", raising=False)
    monkeypatch.delenv("REBOM_SILVER_PROD_ENABLED", raising=False)
    test = sync_cli.parse_args(["notice_status"])
    assert (test.publish_prefix, test.notice_completion_prefix, test.shelter_table) == (
        ec.TEST.publish_prefix, ec.TEST.notice_completion_prefix, ec.TEST.shelter_table)
    with pytest.raises(RuntimeError, match="PROD_DISABLED"):
        sync_cli.parse_args(["notice_status", "--silver-env", "prod"])
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")
    prod = sync_cli.parse_args(["tag", "--silver-env", "prod", "--publish-id", f"silver_{RUN}"])
    assert (prod.publish_prefix, prod.notice_completion_prefix, prod.shelter_table) == (
        "silver/rescue/publish", "silver/rescue/notice_completion", "rebom_silver.silver_shelter")
    (stage,), _ = sync_cli.ops_rows(prod, AT, result={"publish_id": f"silver_{RUN}"})
    assert stage["env"] == "prod"
    given = sync_cli.parse_args(["tag", "--silver-env", "prod", "--publish-prefix", "x/publish"])
    assert given.publish_prefix == "x/publish"  # 직접 준 값이 우선


# ───────── DAG ─────────

def test_dag_has_ops_summary_last():
    tree = ast.parse((ROOT / "dags" / "rescue_ingest.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "KubernetesPodOperator"]
    kw = next({k.arg: k.value for k in c.keywords} for c in calls
              if any(k.arg == "task_id" and getattr(k.value, "value", None) == "write_ops_summary" for k in c.keywords))
    assert ast.literal_eval(kw["trigger_rule"]) == "all_done"
    assert ast.literal_eval(kw["cmds"]) == ["python", "-m", "rebom.common.ops_summary"]
    assert "write_ops_summary" in ast.unparse(tree).split("[task for task in dag.tasks if task is not write_ops_summary]")[1][:40]
