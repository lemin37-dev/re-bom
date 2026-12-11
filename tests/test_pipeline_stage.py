"""dags/pipeline_stage.py: 실행 환경(k3s 개발·EKS 운영)마다 다른 값을 환경 변수에서 정한다 (T3a)."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from dag_stage import K3S_PROD, load_stage, stage_parse

ROOT = Path(__file__).resolve().parents[1]
DEV = {"REBOM_STAGE": "dev", "REBOM_IMAGE_TAG": "develop", "REBOM_NODE_SELECTOR": "rebom/pool=main"}
EKS_PROD = {"REBOM_STAGE": "prod", "REBOM_IMAGE_TAG": "main", "REBOM_NODE_SELECTOR": "rebom.io/capacity=on-demand"}


def test_prod_values():
    s = load_stage(EKS_PROD)
    assert (s.SILVER_ENV, s.GOLD_ENV, s.DB_SECRET_ID) == ("prod", "prod", "rebom/prod/rebom-db")
    assert s.NODE_SELECTOR == {"rebom.io/capacity": "on-demand"}
    assert s.image("storage") == "559987919299.dkr.ecr.ap-northeast-2.amazonaws.com/rebom/storage:main"
    assert s.schedule("0 3 * * *") == "0 3 * * *"


def test_dev_values():
    s = load_stage(DEV)
    assert (s.SILVER_ENV, s.GOLD_ENV, s.DB_SECRET_ID) == ("test", "test", "rebom/dev/rebom-db")
    assert s.image("api").endswith("/rebom/api:develop")
    assert s.schedule("0 3 * * *") is None  # 개발은 손으로 실행


@pytest.mark.parametrize("missing", ["REBOM_STAGE", "REBOM_IMAGE_TAG", "REBOM_NODE_SELECTOR"])
def test_missing_env_stops_import(missing):
    env = {k: v for k, v in K3S_PROD.items() if k != missing}
    with pytest.raises(RuntimeError, match=missing):
        load_stage(env)


@pytest.mark.parametrize("key,value", [
    ("REBOM_STAGE", "test"), ("REBOM_STAGE", "PROD"), ("REBOM_IMAGE_TAG", "latest"),
    ("REBOM_NODE_SELECTOR", "rebom/pool"), ("REBOM_NODE_SELECTOR", "=main"),
])
def test_bad_values_stop_import(key, value):
    with pytest.raises(RuntimeError):
        load_stage({**K3S_PROD, key: value})


def test_node_selector_many_labels():
    s = load_stage({**K3S_PROD, "REBOM_NODE_SELECTOR": "a=1, b=2"})
    assert s.NODE_SELECTOR == {"a": "1", "b": "2"}


def _airflow_stage_env(name: str) -> dict:
    values = yaml.safe_load((ROOT / "infra/k8s/airflow" / name).read_text(encoding="utf-8"))
    return {e["name"]: e["value"] for e in yaml.safe_load(values["extraEnv"])}


def test_k3s_airflow_values_are_dev():
    """k3s 는 개발이다(T3a ④). 운영 DAG 는 EKS 에서만 돈다."""
    assert _airflow_stage_env("values-k3s.yaml") == DEV
    load_stage(DEV)  # 값이 허용 범위 안


def test_eks_airflow_values_are_prod_main():
    assert _airflow_stage_env("values-eks.yaml") == EKS_PROD
    load_stage(EKS_PROD)  # 값이 허용 범위 안


def test_common_values_has_no_stage_or_node():
    """공통 values 에 환경별 키가 있으면 Helm 이 다른 파일에서 지우지 못한다(null 이 빈 값으로 남음)."""
    values = yaml.safe_load((ROOT / "infra/k8s/airflow/values.yaml").read_text(encoding="utf-8"))
    assert "nodeSelector" not in values and "extraEnv" not in values
    assert not [e for e in values["env"] if e["name"].startswith("REBOM_")]


def _dag_schedule(name: str, env: dict):
    import ast
    tree = stage_parse((ROOT / "dags" / name).read_text(encoding="utf-8"), env)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "DAG":
            kw = {k.arg: k.value for k in node.keywords}
            return ast.literal_eval(kw["schedule"])
    raise AssertionError(name)


@pytest.mark.parametrize("name,cron", [
    ("rescue_ingest.py", "0 3 * * *"),
    ("chat_retention.py", "30 3 * * *"),
    ("daily_alert.py", "20 9 * * 1-5"),
])
def test_time_schedules_only_in_prod(name, cron):
    assert _dag_schedule(name, K3S_PROD) == cron
    assert _dag_schedule(name, DEV) is None


def test_pipeline_stage_is_ignored_as_dag_file():
    lines = (ROOT / "dags" / ".airflowignore").read_text(encoding="utf-8").splitlines()
    assert "pipeline_stage.py" in lines
