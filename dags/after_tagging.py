"""태깅이 모두 끝난 뒤의 일: RDS 태그 · 글(요약 카드) 임베딩 · RDS 글 벡터 (12/2).

photo_tags(tag_photos)·text_tags(tag_texts) 가 **둘 다** 성공하면(각 Asset 이 지난 실행 뒤 한 번 이상 갱신) 돈다.
글 카드에는 사진 태그(털·귀·눈매·품종)와 글 태그(성격·건강)가 들어가므로, 두 태깅이 끝나야 카드가 그날 값이 된다.
사진 임베딩은 태그를 쓰지 않아 rescue_ingest 에서 Silver 발행 뒤 바로 돈다.

  rds_sync_enabled → sync_tag          python -m rebom.serving.sync tag                    Gold 태그(활성 버전) → RDS
  embed_text                           python -m rebom.embedding.cli embed-text --publish-id latest ... --write
                                       가장 큰 순번의 READY 발행의 보호중 공고 중 카드가 새로 생기거나 바뀐 공고 → Gold 글 벡터
  [rds_sync_enabled, embed_text] → sync_text_vector   python -m rebom.serving.sync text_vector   Gold 글 벡터 → RDS
  [sync_tag, sync_text_vector] → daily_summary        python -m rebom.common.daily_summary      하루 요약 Slack (12/2)

- 발행은 "가장 큰 순번의 READY 발행" 하나로 맞춘다. 임베딩은 --publish-id latest, 동기화는 --publish-id 없이(같은 규칙).
  rescue_ingest 가 이미 같은 순번으로 sync_tag 를 돌렸으면 다시 적용(멱등)으로 끝난다.
- sync_tag 는 photo_vector 가 같은 발행 순번까지 RDS 에 반영돼 있어야 돈다(대표 사진을 RDS 에서 고름). rescue_ingest 의
  sync_photo_vector 가 실패한 날에는 sync_tag 도 실패한다. 그때는 rescue_ingest 의 sync_* 를 먼저 다시 돌리고 이 DAG 를 다시 돌린다.
  글 임베딩·글 벡터 동기화는 sync_tag 와 상관없이 돈다.
- 태깅 하나가 실패하면 그날은 돌지 않는다(그 Asset 이 갱신되지 않음). 다음 날 둘 다 끝나면 돌고, 급하면 손으로 실행한다.
- RDS 쓰기는 Variable rebom_rds_sync_enabled 가 "true" 일 때만(rescue_ingest 와 같은 스위치). 꺼져 있어도 글 임베딩(Gold)은 돈다.
- 동시에 두 개가 돌지 않게 max_active_runs=1. RDS 쪽도 sync_state 행 잠금으로 순서가 지켜진다.
- 실제 처리는 임베딩 이미지(rebom/embed)가 한다. 이 파일에는 순서와 호출만 둔다 (AGENTS.md 3번).
- daily_summary 는 앞 작업이 실패하거나 건너뛰어도 돈다(all_done). 하루 파이프라인 전체를 읽기만 하고 Slack 으로 한 번 보낸다.
  실패해도 종료 코드 0 이라 이 DAG 를 실패로 만들지 않는다. 웹훅은 수집 알림과 같은 Secrets Manager 값을 파드 안에서 읽는다.
- Gemini 키(rebom/embed/prod/gemini_api_key)와 DB 접속(rebom/dev/rebom-db)은 노드 역할로 Secrets Manager 에서 읽는다.
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from airflow.providers.standard.operators.python import ShortCircuitOperator
from airflow.sdk import DAG, Asset, Variable
from kubernetes.client import models as k8s

EMBED_IMAGE = "559987919299.dkr.ecr.ap-northeast-2.amazonaws.com/rebom/embed:develop"
GEMINI_SECRET_ID = "rebom/embed/prod/gemini_api_key"
DATA_BUCKET = "rebom-data-559987919299"
# rescue_ingest 의 SILVER_ENV·GOLD_ENV·SILVER_PUBLISH_PREFIX 와 같게 (12/1 prod 전환)
SILVER_ENV = "prod"
GOLD_ENV = "prod"
SILVER_PROD_ENABLED = "1" if SILVER_ENV == "prod" else "0"
SILVER_PUBLISH_PREFIX = "bench_tmp/b-storage-test/publish" if SILVER_ENV == "test" else "silver/rescue/publish"
TEXT_EMBEDDING_VERSION = "text_embedding@3"
# 태깅 DAG 의 outlets 와 같은 이름·주소여야 한다(tests/test_dag_after_tagging.py 가 확인)
PHOTO_TAGS_ASSET = Asset(name="rebom_gold_photo_tags", uri="s3://rebom-data-559987919299/gold/tag/photo_tags")
TEXT_TAGS_ASSET = Asset(name="rebom_gold_text_tags", uri="s3://rebom-data-559987919299/gold/tag/text_tags")

try:
    from airflow.providers.slack.notifications.slack_webhook import SlackWebhookNotifier

    FAILURE_CALLBACKS = [SlackWebhookNotifier(
        slack_webhook_conn_id="slack_rebom_alerts",
        text=(":rotating_light: *[태깅 뒤 DAG] 작업 실패* · {{ ti.task_id }}\n"
              "실행 {{ run_id }} · 시도 {{ ti.try_number }}번\nAirflow 에서 이 작업의 로그를 확인해 주세요"),
        timeout=10,
    )]
except Exception:  # noqa: BLE001 - 알림을 못 만들어도 DAG 는 읽혀야 한다
    FAILURE_CALLBACKS = []


def is_rds_sync_enabled():
    return str(Variable.get("rebom_rds_sync_enabled", default="false")).strip().lower() == "true"


def embed_pod(task_id: str, name: str, arguments: list[str], cmds: list[str] | None = None, **kwargs):
    """임베딩 이미지 파드. cmds 를 비우면 ENTRYPOINT(rebom.embedding.cli)."""
    return KubernetesPodOperator(
        task_id=task_id,
        name=name,
        namespace="rebom-ingest",
        service_account_name="rebom-ingest",
        image=EMBED_IMAGE,
        image_pull_policy="Always",
        cmds=cmds,
        arguments=arguments,
        env_vars={
            "REBOM_SILVER_PROD_ENABLED": SILVER_PROD_ENABLED,
            "REBOM_S3_BUCKET": DATA_BUCKET,
            "AWS_DEFAULT_REGION": "ap-northeast-2",
            "REBOM_GEMINI_SECRET_ID": GEMINI_SECRET_ID,  # 시크릿 이름만. 키 값은 Pod 안에서 읽는다
            "REBOM_USAGE_TAG": f"rebom-embed:airflow:{task_id}",
        },
        node_selector={"rebom/pool": "main"},
        container_resources=k8s.V1ResourceRequirements(
            requests={"cpu": "250m", "memory": "512Mi"},
            limits={"memory": "2Gi"},
        ),
        get_logs=True,
        on_finish_action="delete_pod",
        in_cluster=True,
        **kwargs,
    )


def sync_pod(task_id: str, name: str, route: str):
    """RDS 동기화. --publish-id 없이 가장 큰 순번의 READY 발행."""
    return embed_pod(task_id, name, [route, "--silver-env", SILVER_ENV, "--gold-env", GOLD_ENV],  # 시험: "--dry-run"
                     cmds=["python", "-m", "rebom.serving.sync"])


with DAG(
    dag_id="after_tagging",
    description="사진·글 태깅이 모두 끝나면 RDS 태그 → 글 카드 임베딩 → RDS 글 벡터",
    schedule=(PHOTO_TAGS_ASSET & TEXT_TAGS_ASSET),
    start_date=pendulum.datetime(2026, 12, 2, tz="Asia/Seoul"),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "serve",
        "retries": 1,
        "retry_delay": timedelta(minutes=10),
        "execution_timeout": timedelta(hours=1),
        "on_failure_callback": FAILURE_CALLBACKS,
    },
    tags=["embed", "serve", "rds", "tag"],
) as dag:
    rds_sync_enabled = ShortCircuitOperator(task_id="rds_sync_enabled", python_callable=is_rds_sync_enabled)
    sync_tag = sync_pod("sync_tag", "sync-tag-after-tagging", "tag")

    embed_text = embed_pod(
        task_id="embed_text",
        name="embed-text",
        arguments=[
            "embed-text", "--silver-env", SILVER_ENV, "--gold-env", GOLD_ENV,
            "--version", TEXT_EMBEDDING_VERSION,
            "--publish-id", "latest",
            "--publish-bucket", DATA_BUCKET,
            "--publish-prefix", SILVER_PUBLISH_PREFIX,
            # 상한. 평소 하루 새·바뀐 카드 수백 개(글이라 5000개도 약 $0.05). 시험할 때는 "--write" 를 뺀다(계획만)
            "--limit", "5000",
            "--write",
        ],
    )
    sync_text_vector = sync_pod("sync_text_vector", "sync-text-vector-after-tagging", "text_vector")

    # 하루 요약: 앞이 실패·건너뜀이어도 보낸다. 손으로 돌린 실행이면 '(손 실행)' 표시
    daily_summary = embed_pod(
        task_id="daily_summary",
        name="daily-summary",
        arguments=["--env", SILVER_ENV, "--gold-env", GOLD_ENV, "--airflow-run-id", "{{ run_id }}"],
        cmds=["python", "-m", "rebom.common.daily_summary"],
        trigger_rule="all_done",
        retries=0,
        execution_timeout=timedelta(minutes=15),
    )

    rds_sync_enabled >> sync_tag
    [rds_sync_enabled, embed_text] >> sync_text_vector
    [sync_tag, sync_text_vector] >> daily_summary
