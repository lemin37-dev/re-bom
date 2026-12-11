"""Airflow 실행 기록 읽기 (rebom.common.airflow_runs). 실제 API 대신 가짜 응답으로."""
import json
from datetime import datetime, timezone

from rebom.common import airflow_runs as ar


class Resp:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


class Secrets:
    def get_secret_value(self, SecretId):
        assert SecretId == "rebom/dev/alert/airflow_api"
        return {"SecretString": json.dumps({"username": "u", "password": "p"})}


def ti(dag, task, state, tries=1, start="2026-12-02T18:24:59Z"):
    return {"dag_id": dag, "task_id": task, "dag_run_id": "r", "state": state, "try_number": tries, "start_date": start}


def test_collect_logs_in_pages_and_splits_failed_and_retried():
    rows = [ti("rescue_ingest", "embed_photos", "success", 2), ti("photo_tags", "tag_photos", "failed"),
            ti("after_tagging", "sync_tag", "upstream_failed"), ti("text_tags", "tag_texts", "success")]
    calls = []

    def post(url, json, timeout):
        assert url.endswith("/auth/token") and json == {"username": "u", "password": "p"}
        return Resp({"access_token": "T"})

    def get(url, params, headers, timeout):
        calls.append(params["offset"])
        assert url.endswith("/api/v2/dags/~/dagRuns/~/taskInstances") and headers["Authorization"] == "Bearer T"
        return Resp({"task_instances": rows[params["offset"]:params["offset"] + 3], "total_entries": len(rows)})

    since = datetime(2026, 12, 2, 0, 20, tzinfo=timezone.utc)
    out = ar.collect(since, secretsmanager=Secrets(), post=post, get=get, base="http://x")
    assert calls == [0, 3]  # 두 페이지
    assert [t["task"] for t in out["failed"]] == ["tag_photos", "sync_tag"]
    assert [t["task"] for t in out["retried"]] == ["embed_photos"]
    assert out["total"] == 4


def test_manual_failure_dropped_when_later_success_else_kept_apart():
    """12/4: 손 실행 실패는 정기 실패와 나누고, 그 뒤 같은 task 가 성공했으면 뺀다."""
    def row(task, state, run, start):
        return {"dag_id": "photo_tags", "task_id": task, "dag_run_id": run, "state": state, "try_number": 1, "start_date": start}
    out = ar.summarize([
        row("tag_photos", "failed", "manual__2026-12-03T04:35", "2026-12-03T04:35:40Z"),
        row("tag_photos", "success", "asset_triggered__x", "2026-12-03T18:21:10Z"),
        row("select_targets", "failed", "manual__2026-12-03T04:35", "2026-12-03T04:35:33Z"),
        row("sync", "failed", "asset_triggered__x", "2026-12-03T18:30:00Z"),
    ])
    assert [t["task"] for t in out["failed"]] == ["sync"]
    assert [t["task"] for t in out["manual_failed"]] == ["select_targets"]
    assert out["manual_resolved"] == 1
