"""태깅이 모두 끝난 뒤의 일: 글(요약 카드) 임베딩 → RDS 태그 · RDS 글 벡터 (12/2, 순서 12/3).

photo_tags(tag_photos)·text_tags(tag_texts) 가 **둘 다** 성공하면(각 Asset 이 지난 실행 뒤 한 번 이상 갱신) 돈다.
글 카드에는 사진 태그(털·귀·눈매·품종)와 글 태그(성격·건강)가 들어가므로, 두 태깅이 끝나야 카드가 그날 값이 된다.
사진 임베딩은 태그를 쓰지 않아 rescue_ingest 에서 Silver 발행 뒤 바로 돈다.

  embed_text                           python -m rebom.embedding.cli embed-text --publish-id latest ... --write
                                       가장 큰 순번의 READY 발행의 보호중 공고 중 카드가 새로 생기거나 바뀐 공고 → Gold 글 벡터
  [rds_sync_enabled, embed_text] → sync_tag           python -m rebom.serving.sync tag           Gold 태그(활성 버전) → RDS
  [rds_sync_enabled, embed_text] → sync_text_vector   python -m rebom.serving.sync text_vector   Gold 글 벡터 → RDS
  embed_text → (all_done) write_ops_summary   python -m rebom.common.ops_summary --run-id latest --gold-only
                                       글 임베딩·태깅 Gold 단계를 그 발행의 운영 기록(ops_run_summary)에 덧붙임

  전체 흐름: 수집 → 정제(Silver 발행) → 이미지 임베딩 → RDS 사진 벡터            (rescue_ingest)
                                    → 사진 태깅 · 글 태깅                    (photo_tags · text_tags)
                                    → 글 임베딩 → RDS 태그 · RDS 글 벡터      (이 DAG)

- 발행은 "가장 큰 순번의 READY 발행" 하나로 맞춘다. 임베딩은 --publish-id latest, 동기화는 --publish-id 없이(같은 규칙).
- sync_tag 는 photo_vector 가 같은 발행 순번까지 RDS 에 반영돼 있어야 돈다(대표 사진을 RDS 에서 고름). rescue_ingest 의
  sync_photo_vector 가 실패한 날에는 sync_tag 도 실패한다. 그때는 rescue_ingest 의 sync_* 를 먼저 다시 돌리고 이 DAG 를 다시 돌린다.
  sync_tag 와 sync_text_vector 는 서로 기다리지 않는다(둘 다 embed_text 뒤). 글 임베딩이 실패한 날은 둘 다 돌지 않는다.
- 태깅 하나가 실패하면 그날은 돌지 않는다(그 Asset 이 갱신되지 않음). 다음 날 둘 다 끝나면 돌고, 급하면 손으로 실행한다.
- RDS 쓰기는 Variable rebom_rds_sync_enabled 가 "true" 일 때만(rescue_ingest 와 같은 스위치). 꺼져 있어도 글 임베딩(Gold)은 돈다.
- 동시에 두 개가 돌지 않게 max_active_runs=1. RDS 쪽도 sync_state 행 잠금으로 순서가 지켜진다.
- write_ops_summary: rescue_ingest 끝의 운영 기록 요약은 글 임베딩·태깅보다 먼저 돌아 그 단계들이 빠진다. 여기서 같은 발행
  (가장 큰 순번)의 Gold 단계만 다시 모아 덮어쓴다(12/8). 기록이 실패해도 종료 코드 0.
- 실제 처리는 임베딩 이미지(rebom/embed)가 한다. 이 파일에는 순서와 호출만 둔다 (AGENTS.md 3번).
- Gemini 키(rebom/<stage>/embed/gemini_api_key)와 DB 접속(rebom/prod/rebom-db, DB_SECRET_ID)은 노드 역할로 Secrets Manager 에서 읽는다.
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from airflow.providers.standard.operators.python import ShortCircuitOperator
from airflow.sdk import DAG, Asset, Variable
from kubernetes.client import models as k8s

import pipeline_stage as stage  # 실행 환경(개발·운영)마다 다른 값 (dags/pipeline_stage.py)

EMBED_IMAGE = stage.image("embed")
GEMINI_SECRET_ID = stage.secret("embed/gemini_api_key")
DATA_BUCKET = "rebom-data-559987919299"
# rescue_ingest 의 SILVER_ENV·GOLD_ENV·SILVER_PUBLISH_PREFIX 와 같게 (12/1 prod 전환)
SILVER_ENV = stage.SILVER_ENV
GOLD_ENV = stage.GOLD_ENV
# DB 시크릿을 명시한다(운영 rebom/prod/rebom-db, 개발 rebom/dev/rebom-db. dags/pipeline_stage.py).
# 모든 파드에 넣어 DB 를 쓰는 task 를 빠뜨리지 않는다(tests/test_dag_db_secret.py)
DB_SECRET_ID = stage.DB_SECRET_ID
SILVER_PROD_ENABLED = "1" if SILVER_ENV == "prod" else "0"
SILVER_PUBLISH_PREFIX = "bench_tmp/b-storage-test/publish" if SILVER_ENV == "test" else "silver/rescue/publish"
# @6 = 개 A4 + 고양이 C1 (12-07). RDS 활성 버전을 @6 으로 바꾼 날 함께 머지한다(DAG 만 먼저 바뀌면 활성 @4 에 새 개 공고가 안 들어감)
# @7 = 개 A4 + 고양이 C2 (12-09, #184). #171 뒤 @6 은 실행 전 검사(species_templates 지문)에서 멈춘다(12-09 새벽 실패).
#     RDS 활성 버전을 @7 로 바꾼 날 함께 머지한다(DAG 만 먼저 바뀌면 활성 @6 에 새 공고가 안 들어감)
TEXT_EMBEDDING_VERSION = "text_embedding@7"
# 태깅 DAG 의 outlets 와 같은 이름·주소여야 한다(tests/test_dag_after_tagging.py 가 확인)
PHOTO_TAGS_ASSET = Asset(name="rebom_gold_photo_tags", uri="s3://rebom-data-559987919299/gold/tag/photo_tags")
TEXT_TAGS_ASSET = Asset(name="rebom_gold_text_tags", uri="s3://rebom-data-559987919299/gold/tag/text_tags")

# 작업 실패 알림은 출근 요약(daily_alert, 평일 09:20)이 Airflow API 로 모아 보낸다 (12/3, 즉시 실패 콜백 끔).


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
        env_vars={"REBOM_DB_SECRET_ID": DB_SECRET_ID, "REBOM_STAGE": stage.STAGE,
            "REBOM_SILVER_PROD_ENABLED": SILVER_PROD_ENABLED,
            "REBOM_S3_BUCKET": DATA_BUCKET,
            "AWS_DEFAULT_REGION": "ap-northeast-2",
            "REBOM_GEMINI_SECRET_ID": GEMINI_SECRET_ID,  # 시크릿 이름만. 키 값은 Pod 안에서 읽는다
            "REBOM_USAGE_TAG": f"rebom-embed:airflow:{task_id}",
        },
        node_selector=stage.NODE_SELECTOR,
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
    description="사진·글 태깅이 모두 끝나면 글 카드 임베딩 → RDS 태그·글 벡터",
    schedule=(PHOTO_TAGS_ASSET & TEXT_TAGS_ASSET),
    start_date=pendulum.datetime(2026, 12, 2, tz="Asia/Seoul"),
    catchup=False,
    max_active_runs=1,
    default_args={
        "owner": "serve",
        "retries": 1,
        "retry_delay": timedelta(minutes=10),
        "execution_timeout": timedelta(hours=1),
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
            # @4(A4) 부터 Gold 에 없는 개 공고만 Haiku 글 카드 정리를 먼저 부른다(같은 상한, 건당 약 $0.00044)
            # @6 부터 고양이(C1, text_card@2)도 같은 방식으로 먼저 부른다. @7 은 고양이 C2(text_card@3)
            "--limit", "5000",
            "--write",
        ],
    )
    sync_text_vector = sync_pod("sync_text_vector", "sync-text-vector-after-tagging", "text_vector")

    [rds_sync_enabled, embed_text] >> sync_tag
    [rds_sync_enabled, embed_text] >> sync_text_vector

    # 운영 기록: 이 발행의 Gold 단계(글 임베딩·태깅)를 덧붙인다. 글 임베딩이 실패해도 한 번(all_done)
    write_ops_summary = embed_pod(
        task_id="write_ops_summary",
        name="write-ops-summary-after-tagging",
        cmds=["python", "-m", "rebom.common.ops_summary"],
        arguments=["--run-id", "latest", "--gold-only", "--env", SILVER_ENV, "--gold-env", GOLD_ENV,
                   "--bucket", DATA_BUCKET, "--publish-prefix", SILVER_PUBLISH_PREFIX],
        trigger_rule="all_done",
        retries=0,
    )
    embed_text >> write_ops_summary  # Gold 만 모으므로 RDS 동기화를 기다리지 않는다(스위치가 꺼져도 돎)
