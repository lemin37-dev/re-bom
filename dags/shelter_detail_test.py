from datetime import timedelta

import pendulum
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from airflow.sdk import DAG
from kubernetes.client import models as k8s


REGISTRY = "559987919299.dkr.ecr.ap-northeast-2.amazonaws.com"
BUCKET = "rebom-data-559987919299"
PREFIX = "bench_tmp/b-storage-test/shelter-detail"

ENV = {
    "REBOM_S3_BUCKET": BUCKET,
    "REBOM_S3_PREFIX": PREFIX,
    "AWS_DEFAULT_REGION": "ap-northeast-2",
}


with DAG(
    dag_id="shelter_detail_test",
    description="보호소 상세정보 Bronze 수집 및 Silver TEST 적재",
    schedule=None,
    start_date=pendulum.datetime(2026, 12, 2, tz="Asia/Seoul"),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "storage",
        "retries": 0,
        "execution_timeout": timedelta(minutes=30),
    },
    tags=["shelter", "silver", "test"],
) as dag:

    collect = KubernetesPodOperator(
        task_id="shelter_collect",
        name="shelter-detail-collect",
        namespace="rebom-ingest",
        service_account_name="rebom-ingest",
        image=f"{REGISTRY}/rebom/ingest:develop",
        image_pull_policy="Always",
        cmds=["python", "-m", "rebom.ingestion.shelter_collect"],
        arguments=["--apply"],
        env_vars=ENV,
        env_from=[
            k8s.V1EnvFromSource(
                secret_ref=k8s.V1SecretEnvSource(
                    name="rebom-ingest"
                )
            )
        ],
        node_selector={"rebom/pool": "main"},
        do_xcom_push=True,
        get_logs=True,
        on_finish_action="delete_pod",
        in_cluster=True,
    )

    apply = KubernetesPodOperator(
        task_id="shelter_detail_apply",
        name="shelter-detail-apply",
        namespace="rebom-storage",
        service_account_name="rebom-storage",
        image=f"{REGISTRY}/rebom/storage:develop",
        image_pull_policy="Always",
        cmds=[
            "python",
            "scripts/storage/rebom_run_shelter_detail_test.py",
        ],
        arguments=[
            "--manifest-key",
            "{{ ti.xcom_pull(task_ids='shelter_collect')['manifest_key'] }}",
            "--apply",
        ],
        env_vars=ENV,
        node_selector={"rebom/pool": "main"},
        get_logs=True,
        on_finish_action="delete_pod",
        in_cluster=True,
    )

    collect >> apply
