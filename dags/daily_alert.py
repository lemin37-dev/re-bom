"""평일 09:20 KST 알림 한 장 (12/2 결정, 12/3 평일 09:20). 일하는 DAG 의 즉시 실패 알림 대신 이 DAG 하나가 Slack 으로 보낸다.

  daily_summary → python -m rebom.common.daily_summary   하루 파이프라인(수집 → Silver → 태깅 → 벡터)을 읽기만 하고 Slack 한 번

- 출근 시간에 보는 이유: 밤 3시 실패도 출근해서 보므로, 실패·하루 숫자·비용을 한 장으로 본다.
- 평일 09:20 (운영만. 개발은 시간표 없음, dags/pipeline_stage.py). 처음엔 dev 서버가 평일 09:00 에 켜져서 정한 시각이다.
  수집은 주말에도 새벽 구간에 돈다. 그래서 월요일 요약은 토·일 실행의 '확인할 것'을 날짜를 붙여 같이 보인다.
- 읽는 곳: S3 수집·발행 기록과 Gold 표(ops_summary 숫자 함수, targets.json, 벡터 비교). 읽기만 한다.
  task 실패·재시도는 Airflow API(Viewer 계정 rebom-alert, Secrets Manager rebom/prod/alert/airflow_api)로 읽는다(12/3).
  지난 요약 이후(월요일은 금요일부터) 시작한 task 를 본다. 안 돈 날은 S3 수집 기록으로 본다('오늘 수집 실행 없음').
- 파드는 rebom-ingest(임베딩 이미지). 키·웹훅은 노드 역할로 Secrets Manager 에서 읽는다(전용 네임스페이스 없음, 12/2).
- 이 DAG 자체가 실패하면 9시 알림이 안 오므로, 이 DAG 에만 실패 즉시 알림(on_failure_callback)을 남긴다.
  요약 코드는 모으다 실패해도 종료 코드 0 이라 보통은 실패하지 않는다(파드를 못 띄우는 경우 등만).
- 실제 처리는 임베딩 이미지(rebom/embed)가 한다. 이 파일에는 시간표와 호출만 둔다 (AGENTS.md 3번).
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from airflow.sdk import DAG
from kubernetes.client import models as k8s

import pipeline_stage as stage  # 실행 환경(개발·운영)마다 다른 값 (dags/pipeline_stage.py)

EMBED_IMAGE = stage.image("embed")
DATA_BUCKET = "rebom-data-559987919299"
# rescue_ingest·after_tagging 의 SILVER_ENV·GOLD_ENV 와 같게
SILVER_ENV = stage.SILVER_ENV
GOLD_ENV = stage.GOLD_ENV
# DB 시크릿을 명시한다(운영 rebom/prod/rebom-db, 개발 rebom/dev/rebom-db. dags/pipeline_stage.py).
# 모든 파드에 넣어 DB 를 쓰는 task 를 빠뜨리지 않는다(tests/test_dag_db_secret.py)
DB_SECRET_ID = stage.DB_SECRET_ID
SILVER_PROD_ENABLED = "1" if SILVER_ENV == "prod" else "0"

try:
    from airflow.providers.slack.notifications.slack_webhook import SlackWebhookNotifier

    FAILURE_CALLBACKS = [SlackWebhookNotifier(
        slack_webhook_conn_id="slack_rebom_alerts",
        text=(":rotating_light: *[출근 알림 DAG] 작업 실패* · {{ ti.task_id }}\n"
              "오늘 하루 요약이 오지 않습니다 → Airflow daily_alert › 실행 {{ run_id }} 로그 확인 후 손으로 재실행"),
        timeout=10,
    )]
except Exception:  # noqa: BLE001 - 알림을 못 만들어도 DAG 는 읽혀야 한다
    FAILURE_CALLBACKS = []


with DAG(
    dag_id="daily_alert",
    description="평일 09:20 KST 하루 요약 Slack 한 장 (월요일은 주말 포함)",
    schedule=stage.schedule("20 9 * * 1-5"),
    start_date=pendulum.datetime(2026, 12, 3, tz="Asia/Seoul"),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "alert",
        "retries": 0,  # 다시 돌면 Slack 이 두 번 간다
        "on_failure_callback": FAILURE_CALLBACKS,
    },
    tags=["alert", "slack"],
) as dag:
    daily_summary = KubernetesPodOperator(
        task_id="daily_summary",
        name="daily-summary",
        namespace="rebom-ingest",
        service_account_name="rebom-ingest",
        image=EMBED_IMAGE,
        image_pull_policy="Always",
        cmds=["python", "-m", "rebom.common.daily_summary"],
        arguments=["--env", SILVER_ENV, "--gold-env", GOLD_ENV, "--airflow-run-id", "{{ run_id }}"],
        env_vars={"REBOM_DB_SECRET_ID": DB_SECRET_ID, "REBOM_STAGE": stage.STAGE,
            "REBOM_SILVER_PROD_ENABLED": SILVER_PROD_ENABLED,
            "REBOM_S3_BUCKET": DATA_BUCKET,
            "AWS_DEFAULT_REGION": "ap-northeast-2",
        },
        node_selector=stage.NODE_SELECTOR,
        container_resources=k8s.V1ResourceRequirements(
            requests={"cpu": "100m", "memory": "512Mi"},
            limits={"memory": "2Gi"},
        ),
        get_logs=True,
        on_finish_action="delete_pod",
        in_cluster=True,
        execution_timeout=timedelta(minutes=15),
    )
