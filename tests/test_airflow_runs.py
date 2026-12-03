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
        assert SecretId == ar.SECRET_ID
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
