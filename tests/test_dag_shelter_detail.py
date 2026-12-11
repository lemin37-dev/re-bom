import ast
from pathlib import Path

import pytest
from dag_stage import stage_parse


ROOT = Path(__file__).resolve().parents[1]
DAG_FILE = ROOT / "dags" / "shelter_detail.py"


def source():
    return DAG_FILE.read_text(encoding="utf-8-sig")


def dag_kwargs():
    for node in ast.walk(stage_parse(source())):
        if isinstance(node, ast.Call):
            if getattr(node.func, "id", None) == "DAG":
                return {k.arg: k.value for k in node.keywords}

    raise AssertionError("DAG_NOT_FOUND")


def test_dag_initial_safety():
    kw = dag_kwargs()

    assert ast.literal_eval(kw["dag_id"]) == "shelter_detail"
    assert ast.literal_eval(kw["schedule"]) is None
    assert ast.literal_eval(kw["catchup"]) is False
    assert ast.literal_eval(kw["max_active_runs"]) == 1
    assert ast.literal_eval(kw["is_paused_upon_creation"]) is True


def test_task_dependencies():
    assert "collect >> silver >> gold >> rds_enabled >> rds" in source()


def test_base_run_id_is_explicit():
    assert "dag_run.conf['base_run_id']" in source()
    assert '"--base-run-id", BASE_RUN_ID' in source()


def test_bronze_manifest_reference():
    assert "xcom_pull(task_ids='shelter_collect')" in source()
    assert '"--manifest-key", MANIFEST_KEY' in source()


def test_gold_receives_silver_identity():
    assert '"--expected-silver-run-id", SILVER_RUN_ID' in source()
    assert '"--expected-silver-snapshot-id", SILVER_SNAPSHOT_ID' in source()


def test_rds_receives_gold_identity():
    assert '"--expected-gold-run-id", GOLD_RUN_ID' in source()
    assert '"--expected-gold-snapshot-id", GOLD_SNAPSHOT_ID' in source()


def test_rds_has_two_write_switches():
    text = source()

    assert '"rebom_rds_sync_enabled"' in text
    assert '"rebom_shelter_rds_sync_enabled"' in text
    assert text.count('default="false"') == 2


def _resolved_env(env=None) -> dict:
    """stage 를 값으로 바꾼 뒤 ENVIRONMENT 와 Silver·RDS prod 스위치 값을 읽는다."""
    tree = stage_parse(source(), env)
    consts = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant):
            consts[node.targets[0].id] = node.value.value
    env_ = consts["ENVIRONMENT"]
    return {"ENVIRONMENT": env_, "prod_switch": "1" if env_ == "prod" else "0"}


def test_production_environment():
    # 운영(k3s 지금 값)이면 prod, 개발이면 test. 두 스위치는 ENVIRONMENT 를 따른다
    assert _resolved_env() == {"ENVIRONMENT": "prod", "prod_switch": "1"}
    dev = {"REBOM_STAGE": "dev", "REBOM_IMAGE_TAG": "develop", "REBOM_NODE_SELECTOR": "rebom/pool=main"}
    assert _resolved_env(dev) == {"ENVIRONMENT": "test", "prod_switch": "0"}
    assert '"REBOM_SILVER_PROD_ENABLED": "1" if ENVIRONMENT == "prod" else "0"' in source()
    assert '"REBOM_SHELTER_RDS_PROD_ENABLED": "1" if ENVIRONMENT == "prod" else "0"' in source()


def test_xcom_enabled():
    assert "do_xcom_push=True" in source()
    assert '/airflow/xcom/return.json' in source()


def test_storage_image_contains_runners():
    dockerfile = (
        ROOT / "infra/docker/storage.Dockerfile"
    ).read_text(encoding="utf-8")

    assert "COPY scripts/storage/rebom_run_shelter_detail_test.py" in dockerfile
    assert "COPY scripts/storage/rebom_run_shelter_gold.py" in dockerfile


def test_no_local_credentials():
    text = source()

    assert "--profile" not in text
    assert "REBOM_SHELTER_TEST_DSN" not in text
    assert "127.0.0.1" not in text


def test_dag_imports_with_airflow():
    pytest.importorskip("airflow")
    pytest.importorskip("airflow.providers.cncf.kubernetes")

    from airflow.models import DagBag

    bag = DagBag(
        dag_folder=str(DAG_FILE.parent),
        include_examples=False,
    )

    assert not bag.import_errors, bag.import_errors

    dag = bag.get_dag("shelter_detail")

    assert dag is not None
    assert len(dag.tasks) == 5
    assert dag.max_active_runs == 1
    assert dag.get_task("shelter_detail_apply").upstream_task_ids == {"shelter_collect"}
    assert dag.get_task("shelter_gold_apply").upstream_task_ids == {"shelter_detail_apply"}
    assert dag.get_task("rds_sync_enabled").upstream_task_ids == {"shelter_gold_apply"}
    assert dag.get_task("shelter_rds_sync").upstream_task_ids == {"rds_sync_enabled"}
