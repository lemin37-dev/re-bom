"""dags/chat_retention.py 확인 (12/4). Airflow 가 없으면 import 테스트는 건너뛴다."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from dag_stage import stage_parse

DAG_FILE = Path(__file__).resolve().parents[1] / "dags" / "chat_retention.py"
SRC = DAG_FILE.read_text(encoding="utf-8")


def _dag_kwargs() -> dict:
    for node in ast.walk(stage_parse(SRC)):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "DAG":
            return {k.arg: k.value for k in node.keywords}
    raise AssertionError("DAG(...) 를 찾지 못했습니다")


def test_runs_daily_in_night_window_kst():
    kw = _dag_kwargs()
    assert ast.literal_eval(kw["dag_id"]) == "chat_retention"
    assert ast.literal_eval(kw["schedule"]) == "30 3 * * *"  # dev 서버 밤 창 02:40~04:00 (매일)
    assert 'tz="Asia/Seoul"' in SRC
    assert ast.literal_eval(kw["catchup"]) is False


def test_pod_runs_retention_with_api_image():
    assert 'namespace="rebom-ingest"' in SRC
    assert 'stage.image("api")' in SRC  # 접속 코드가 serve 의존성(pydantic-settings)을 씀
    assert 'cmds=["python", "-m", "rebom.serving.chat.retention"]' in SRC
    assert '"--dry-run"' not in SRC.split("with DAG(")[1]


def test_retention_cli_dry_run_parses():
    from rebom.serving.chat import retention

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def execute(self, sql):
            assert sql.startswith("SELECT count(*)")
            return type("R", (), {"fetchone": lambda self: (0,)})()

    assert retention.main(["--dry-run"], connect=Conn) == 0


def test_dag_only_calls_no_rebom_logic():
    for node in ast.walk(stage_parse(SRC)):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [node.module or ""] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
            assert not any(n.startswith("rebom") for n in names)


def test_dag_imports_with_airflow():
    pytest.importorskip("airflow")
    pytest.importorskip("airflow.providers.cncf.kubernetes")
    from airflow.models import DagBag

    bag = DagBag(dag_folder=str(DAG_FILE), include_examples=False)
    assert not bag.import_errors, bag.import_errors
    assert bag.get_dag("chat_retention") is not None
