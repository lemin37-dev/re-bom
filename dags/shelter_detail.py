from datetime import timedelta

import pendulum
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from airflow.providers.standard.operators.python import ShortCircuitOperator
from airflow.sdk import DAG, Variable
from kubernetes.client import models as k8s

import pipeline_stage as stage  # 실행 환경(개발·운영)마다 다른 값 (dags/pipeline_stage.py)


BUCKET = "rebom-data-559987919299"
ENVIRONMENT = stage.SILVER_ENV  # Silver·Gold·RDS 환경 (prod | test)
# DB 시크릿을 명시한다(운영 rebom/prod/rebom-db, 개발 rebom/dev/rebom-db. dags/pipeline_stage.py).
# 모든 파드에 넣어 DB 를 쓰는 task 를 빠뜨리지 않는다(tests/test_dag_db_secret.py)
DB_SECRET_ID = stage.DB_SECRET_ID

ENV = {
    "REBOM_DB_SECRET_ID": DB_SECRET_ID, "REBOM_STAGE": stage.STAGE,
    "REBOM_S3_BUCKET": BUCKET,
    "REBOM_S3_PREFIX": "",
    "REBOM_SILVER_PROD_ENABLED": "1" if ENVIRONMENT == "prod" else "0",
    "AWS_DEFAULT_REGION": "ap-northeast-2",
}

XCOM_PATH = "/airflow/xcom/return.json"

BASE_RUN_ID = "{{ dag_run.conf['base_run_id'] }}"
MANIFEST_KEY = "{{ ti.xcom_pull(task_ids='shelter_collect')['manifest_key'] }}"
SILVER_RUN_ID = "{{ ti.xcom_pull(task_ids='shelter_detail_apply')['source_run_id'] }}"
SILVER_SNAPSHOT_ID = "{{ ti.xcom_pull(task_ids='shelter_detail_apply')['silver_snapshot_id'] }}"
GOLD_RUN_ID = "{{ ti.xcom_pull(task_ids='shelter_gold_apply')['gold_run_id'] }}"
GOLD_SNAPSHOT_ID = "{{ ti.xcom_pull(task_ids='shelter_gold_apply')['gold_snapshot_id'] }}"


def is_rds_sync_enabled():
    return (
        str(
            Variable.get(
                "rebom_rds_sync_enabled",
                default="false",
            )
        ).strip().lower() == "true"
        and str(
            Variable.get(
                "rebom_shelter_rds_sync_enabled",
                default="false",
            )
        ).strip().lower() == "true"
    )


def shelter_pod(
    task_id,
    namespace,
    image,
    cmds,
    arguments,
    env_vars=None,
    **kwargs,
):
    return KubernetesPodOperator(
        task_id=task_id,
        name=task_id.replace("_", "-"),
        namespace=namespace,
        service_account_name=namespace,
        image=stage.image(image),
        image_pull_policy="Always",
        cmds=cmds,
        arguments=arguments,
        env_vars=ENV if env_vars is None else env_vars,
        node_selector=stage.NODE_SELECTOR,
        container_resources=k8s.V1ResourceRequirements(
            requests={"cpu": "100m", "memory": "256Mi"},
            limits={"memory": "1Gi"},
        ),
        do_xcom_push=True,
        get_logs=True,
        on_finish_action="delete_pod",
        in_cluster=True,
        **kwargs,
    )


with DAG(
    dag_id="shelter_detail",
    description="Shelter Bronze to Silver to Gold to RDS",
    schedule=None,
    start_date=pendulum.datetime(2026, 12, 7, tz="Asia/Seoul"),
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=True,
    default_args={
        "owner": "storage",
        "retries": 0,
        "execution_timeout": timedelta(minutes=30),
    },
    tags=["shelter", "storage", "gold", "rds", "prod"],
) as dag:

    collect = shelter_pod(
        task_id="shelter_collect",
        namespace="rebom-ingest",
        image="ingest",
        cmds=["python", "-m", "rebom.ingestion.shelter_collect"],
        arguments=[
            "--environment", ENVIRONMENT,
            "--apply",
        ],
        env_from=[
            k8s.V1EnvFromSource(
                secret_ref=k8s.V1SecretEnvSource(
                    name="rebom-ingest",
                )
            )
        ],
    )

    silver = shelter_pod(
        task_id="shelter_detail_apply",
        namespace="rebom-storage",
        image="storage",
        cmds=[
            "python",
            "scripts/storage/rebom_run_shelter_detail_test.py",
        ],
        arguments=[
            "--environment", ENVIRONMENT,
            "--manifest-key", MANIFEST_KEY,
            "--base-run-id", BASE_RUN_ID,
            "--xcom-output", XCOM_PATH,
            "--apply",
        ],
        env_vars={
            **ENV,
            "REBOM_SHELTER_RECOVERY_ENABLED":
                "{{ var.value.get('rebom_shelter_recovery_enabled', '0') }}",
            "REBOM_SHELTER_RECOVERY_SHA256":
                "{{ var.value.get('rebom_shelter_recovery_sha256', '') }}",
            "REBOM_SHELTER_RECOVERY_PUBLIC_KEY":
                "{{ var.value.get('rebom_shelter_recovery_public_key', '') }}",
        },
    )

    gold = shelter_pod(
        task_id="shelter_gold_apply",
        namespace="rebom-storage",
        image="storage",
        cmds=[
            "python",
            "scripts/storage/rebom_run_shelter_gold.py",
        ],
        arguments=[
            "--environment", ENVIRONMENT,
            "--expected-silver-run-id", SILVER_RUN_ID,
            "--expected-silver-snapshot-id", SILVER_SNAPSHOT_ID,
            "--xcom-output", XCOM_PATH,
            "--apply",
        ],
    )

    rds_enabled = ShortCircuitOperator(
        task_id="rds_sync_enabled",
        python_callable=is_rds_sync_enabled,
    )

    rds = shelter_pod(
        task_id="shelter_rds_sync",
        namespace="rebom-ingest",
        image="embed",
        cmds=[
            "python",
            "-m",
            "rebom.serving.sync.shelter_gold_cli",
        ],
        arguments=[
            "--environment", ENVIRONMENT,
            "--expected-silver-run-id", SILVER_RUN_ID,
            "--expected-silver-snapshot-id", SILVER_SNAPSHOT_ID,
            "--expected-gold-run-id", GOLD_RUN_ID,
            "--expected-gold-snapshot-id", GOLD_SNAPSHOT_ID,
            "--xcom-output", XCOM_PATH,
            "--apply",
        ],
        env_vars={
            **ENV,
            "REBOM_SHELTER_RDS_PROD_ENABLED": "1" if ENVIRONMENT == "prod" else "0",
        },
    )

    collect >> silver >> gold >> rds_enabled >> rds
