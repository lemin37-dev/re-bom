"""챗봇 대화 기록 90일 보관 (12/4 결정: Airflow DAG, 매일). 실제 처리는 src/rebom/serving/chat/retention.py.

  purge_chat_log → python -m rebom.serving.chat.retention   started_at 90일 지난 chat_session 삭제(턴·이벤트는 CASCADE)

- 03:30 KST (운영만. 개발은 시간표 없음, dags/pipeline_stage.py). 처음엔 dev 서버가 매일 밤 02:40~04:00 에만 켜져서 정한 시각이다.
  rescue_ingest(03:00)와 같은 창이지만 DELETE 한 번이라 겹쳐도 짐이 되지 않는다. 하루 빠져도 다음 날 같은 범위를 지운다.
- 이미지는 검색 API(rebom/api). 접속 코드(rebom.serving.db_repository·rebom.common.config)가 serve 의존성을 쓰고
  임베딩 이미지에는 pydantic-settings 가 없다. 파드는 rebom-ingest(Airflow 가 파드를 띄우는 곳),
  DB 접속은 노드 역할로 Secrets Manager rebom/prod/rebom-db(DB_SECRET_ID)를 읽는다(after_tagging 의 sync 와 같음).
- 시험할 때는 arguments 에 "--dry-run" 을 넣는다(지울 건수만 출력).
- 실패 알림은 출근 요약(daily_alert, 평일 09:20)이 Airflow API 로 모아 보낸다(즉시 실패 콜백 없음).
- 이 파일에는 시간표와 호출만 둔다 (AGENTS.md 3번).
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from airflow.sdk import DAG
from kubernetes.client import models as k8s

import pipeline_stage as stage  # 실행 환경(개발·운영)마다 다른 값 (dags/pipeline_stage.py)

API_IMAGE = stage.image("api")
# DB 시크릿을 명시한다(운영 rebom/prod/rebom-db, 개발 rebom/dev/rebom-db. dags/pipeline_stage.py).
# 모든 파드에 넣어 DB 를 쓰는 task 를 빠뜨리지 않는다(tests/test_dag_db_secret.py)
DB_SECRET_ID = stage.DB_SECRET_ID


with DAG(
    dag_id="chat_retention",
    description="챗봇 대화 기록 90일 지난 세션 삭제 (매일 03:30 KST)",
    schedule=stage.schedule("30 3 * * *"),
    start_date=pendulum.datetime(2026, 12, 4, tz="Asia/Seoul"),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "serve",
        "retries": 1,
        "retry_delay": timedelta(minutes=10),
    },
    tags=["serve", "rds", "chat"],
) as dag:
    purge_chat_log = KubernetesPodOperator(
        task_id="purge_chat_log",
        name="purge-chat-log",
        namespace="rebom-ingest",
        service_account_name="rebom-ingest",
        image=API_IMAGE,
        image_pull_policy="Always",
        cmds=["python", "-m", "rebom.serving.chat.retention"],
        arguments=[],
        env_vars={"REBOM_DB_SECRET_ID": DB_SECRET_ID, "REBOM_STAGE": stage.STAGE, "AWS_DEFAULT_REGION": "ap-northeast-2"},
        node_selector=stage.NODE_SELECTOR,
        container_resources=k8s.V1ResourceRequirements(
            requests={"cpu": "50m", "memory": "256Mi"},
            limits={"memory": "512Mi"},
        ),
        get_logs=True,
        on_finish_action="delete_pod",
        in_cluster=True,
        execution_timeout=timedelta(minutes=10),
    )
