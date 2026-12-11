"""Airflow 실행 기록 읽기 (하루 요약용, 12/3).

출근 시간 요약 DAG(daily_alert)는 밤사이 실패한 순간 그 자리에 없으므로, Airflow 가 이미 가진 실행 기록을
API 로 읽어 "어느 DAG·task 가 실패/재시도했는지"를 찾는다 (12/2 결정: RDS 기록 대신 Airflow API, 12/3 이민혁 합의).

- 계정: Viewer 역할 `rebom-alert` (읽기만). 비밀번호는 Secrets Manager `rebom/<stage>/alert/airflow_api` (운영 `rebom/prod/alert/airflow_api`)
  ({"username", "password"}) 에서 파드 노드 역할로 읽는다. 값은 로그에 남기지 않는다.
- 주소: 클러스터 안 `airflow-api-server` 서비스. 다른 주소는 환경 변수 REBOM_AIRFLOW_API_URL 로 바꾼다(PC 에서 port-forward 등).
- 로그인: Airflow 3 + FAB 인증의 `POST /auth/token` → access_token, 그 뒤 `/api/v2/...` 에 Bearer 로 붙인다.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Callable

from rebom.common.secret_names import secret_id

SECRET_NAME = "alert/airflow_api"
DEFAULT_URL = "http://airflow-api-server.airflow.svc.cluster.local:8080"
FAILED = {"failed", "upstream_failed"}
PAGE = 100


def credentials(secretsmanager) -> tuple[str, str]:
    value = json.loads(secretsmanager.get_secret_value(SecretId=secret_id(SECRET_NAME, "REBOM_AIRFLOW_API_SECRET_ID"))["SecretString"])
    return value["username"], value["password"]


def token(base: str, username: str, password: str, post: Callable) -> str:
    r = post(f"{base}/auth/token", json={"username": username, "password": password}, timeout=20)
    r.raise_for_status()
    return r.json()["access_token"]


def task_instances(base: str, tok: str, since: datetime, get: Callable) -> list[dict[str, Any]]:
    """since 이후 시작한 모든 DAG·실행의 task (dag_id·dag_run_id 를 ~ 로 묶어 한 번에, 페이지로)."""
    rows: list[dict[str, Any]] = []
    offset = 0
    while True:
        r = get(f"{base}/api/v2/dags/~/dagRuns/~/taskInstances",
                params={"start_date_gte": since.isoformat(), "limit": PAGE, "offset": offset},
                headers={"Authorization": f"Bearer {tok}"}, timeout=30)
        r.raise_for_status()
        body = r.json()
        page = body.get("task_instances") or []
        rows += page
        offset += len(page)
        if not page or offset >= int(body.get("total_entries") or 0):
            return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, str]]]:
    """실패한 task 와, 재시도 끝에 성공한 task (12/3: 03:24 에 task 3개가 동시에 재시도됨)."""
    def short(t):
        return {"dag": str(t.get("dag_id")), "task": str(t.get("task_id")), "run": str(t.get("dag_run_id")),
                "start": str(t.get("start_date") or ""), "state": str(t.get("state")),
                "try": int(t.get("try_number") or 1)}
    failed = [short(t) for t in rows if t.get("state") in FAILED]
    retried = [short(t) for t in rows if t.get("state") == "success" and int(t.get("try_number") or 1) > 1]
    # 손 실행(manual__) 실패는 정기 실패와 나눈다 (12/4: 전날 오후 시험 실행 실패 2개가 맨 위 확인 필요에 뜸).
    # 그 뒤 같은 DAG·task 가 성공했으면 해결된 것으로 빼고, 아니면 확인할 것으로 보인다.
    ok = [short(t) for t in rows if t.get("state") == "success"]
    later_ok = lambda f: any(o["dag"] == f["dag"] and o["task"] == f["task"] and o["start"] > f["start"] for o in ok)  # noqa: E731
    manual = [f for f in failed if f["run"].startswith("manual__")]
    return {"failed": [f for f in failed if f not in manual], "manual_failed": [f for f in manual if not later_ok(f)],
            "manual_resolved": sum(1 for f in manual if later_ok(f)), "retried": retried, "total": len(rows)}


def collect(since: datetime, *, secretsmanager, post: Callable | None = None, get: Callable | None = None,
            base: str | None = None) -> dict[str, Any]:
    import requests

    base = (base or os.environ.get("REBOM_AIRFLOW_API_URL") or DEFAULT_URL).rstrip("/")
    user, pw = credentials(secretsmanager)
    tok = token(base, user, pw, post or requests.post)
    return summarize(task_instances(base, tok, since, get or requests.get))
