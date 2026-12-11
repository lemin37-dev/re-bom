"""dags/daily_alert.py 확인 (12/2). Airflow 가 없으면 import 테스트는 건너뛴다."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from dag_stage import stage_parse

DAG_FILE = Path(__file__).resolve().parents[1] / "dags" / "daily_alert.py"
SRC = DAG_FILE.read_text(encoding="utf-8")


def _dag_kwargs() -> dict:
    for node in ast.walk(stage_parse(SRC)):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "DAG":
            return {k.arg: k.value for k in node.keywords}
    raise AssertionError("DAG(...) 를 찾지 못했습니다")


def test_runs_daily_at_nine_kst():
    kw = _dag_kwargs()
    assert ast.literal_eval(kw["dag_id"]) == "daily_alert"
    assert ast.literal_eval(kw["schedule"]) == "20 9 * * 1-5"  # 서버가 평일 09:00 에 켜짐 (12/3)
    assert 'tz="Asia/Seoul"' in SRC
    assert ast.literal_eval(kw["catchup"]) is False


def test_summary_pod_in_ingest_namespace_and_no_retry():
    assert 'namespace="rebom-ingest"' in SRC
    assert 'cmds=["python", "-m", "rebom.common.daily_summary"]' in SRC
    assert '"retries": 0' in SRC
    assert '"on_failure_callback": FAILURE_CALLBACKS' in SRC  # 이 DAG 만 즉시 실패 알림


def test_summary_args_parse(monkeypatch):
    from rebom.common import daily_summary

    monkeypatch.setattr(daily_summary, "collect", lambda *a, **k: {})
    monkeypatch.setattr("rebom.ingestion.slack_alert._client", lambda *a, **k: object())
    assert daily_summary.main(["--env", "prod", "--gold-env", "prod", "--airflow-run-id",
                               "scheduled__x", "--dry-run"]) == 0


def test_dag_only_calls_no_rebom_logic():
    for node in ast.walk(stage_parse(SRC)):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("rebom")


def test_dag_imports_with_airflow():
    pytest.importorskip("airflow")
    pytest.importorskip("airflow.providers.cncf.kubernetes")
    from airflow.models import DagBag

    bag = DagBag(dag_folder=str(DAG_FILE), include_examples=False)
    assert not bag.import_errors, bag.import_errors
    assert bag.get_dag("daily_alert") is not None
