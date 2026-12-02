"""글 태깅 DAG (Jev, 성격·건강정보). rescue_ingest 의 Silver 발행이 성공하면 자동으로 돈다(schedule=[Asset], 12/1).
손으로도 실행할 수 있다(처음 전체·버전 변경은 params 를 바꿔서).
tag_texts 가 성공하면 Asset(TEXT_TAGS_ASSET)이 갱신돼 after_tagging DAG(사진·글 태깅이 둘 다 끝나면)가 RDS 태그·글 임베딩을 이어서 한다(12/2).

실제 처리는 글 태깅 이미지(ECR rebom/tag-jev, infra/docker/tag-jev.Dockerfile)가 한다.
이 파일에는 순서와 호출만 둔다 (AGENTS.md 3번).

  select_texts → python -m rebom.tagging.run_text_tags select   Silver 보호중 개·고양이·기타 글을 정리하고, 끝난 것을 빼서 대상 목록을 S3 에 쓴다
  tag_texts    → python -m rebom.tagging.run_text_tags run      대상 목록을 읽어 글마다 Jev 에 한 번 묻고 Gold 에 쓴다

세 가지 경우를 params 로 나눈다(docs/data_contract.md 15절). 끝난 글(같은 공고·버전·글 해시)은 다시 부르지 않으므로
같은 명령이 상황에 따라 전체·증분이 된다.
  - 처음 전체: max_texts=0. 그 버전으로 한 번도 안 한 보호중 글 전체(약 1.5만 번, 동시 8 에서 약 65분, 약 $2.5)
  - 매일 증분: 기본값. 새 공고·글이 바뀐 공고·실패 재시도(3번 미만). 하루 평균 약 150번(2026-12-01 실측)
  - 버전 변경: versions 에 새 등록 버전(예: text_personality@2,text_health@1), max_texts=0. 바꾸지 않은 작업은 이미 끝나 다시 쓰지 않는다
    새 버전은 레지스트리에 먼저 등록하고(gold_version_registry), 이미지에 그 질문지가 들어 있어야 한다.

- silver_as_of 기본값은 비어 있다(현재 Silver, 매일 증분). 12/1 Silver·Gold·RDS prod 전환과 자동 연결로
  11/23(MVP v0.1) 고정을 풀었다. 글이 바뀐 공고에는 새 태그 행이 더해진다(이전 행은 남음).
  Silver prod 표는 12/1 이관 때 만든 스냅샷부터 있어, 그 전 날짜(예 2026-11-23)를 주면 '이전 스냅샷이 없습니다'로 멈춘다(쓰지 않음).
  v0.1 태그는 test 에서 만든 것을 gold_promote 로 prod 에 복사해 두었다.
- 두 task 는 같은 --run-id(Airflow run_id)를 받는다. 대상 목록 위치는 그 값으로 정해진다
  (s3://rebom-data-559987919299/gold/_work/text_tags/<run_id>/targets.json).
- versions 는 select 에만 넘긴다. run 은 대상 목록에 적힌 버전을 쓰고, Gold 에 쓰기 전에 지금 코드의 설정이
  레지스트리 등록값과 같은지 확인한다(다르면 실패).
- max_texts 는 이번 실행의 요청(서로 다른 글) 상한이다. 비용 안전장치라 평소 양의 10배 이상으로 둔다(기본 2000, 약 $0.33).
  넘치면 로그에 "상한 초과" 를 남기고 나머지는 다음 실행에서 이어 한다. 대량으로 바뀐 경우면 사람이 보고 0 으로 한 번에 돌린다.
- tag_texts 는 유료 호출이라 Airflow 재시도를 끈다(retries=0). 다시 돌리면 끝난 글은 건너뛰므로 손으로 다시 실행하면 된다.
  키·계정 오류(키 무효·크레딧 부족·키 한도)면 run 이 2 로 끝나 task 가 실패한다. 그 전까지 쓴 결과는 남는다.
- 동시에 두 개가 돌면 같은 글을 두 번 부르므로 max_active_runs=1. 전체·버전 변경 실행과 증분이 겹치지 않는다.
- OpenRouter 키는 K8s Secret rebom-tag-jev-prod(네임스페이스 rebom-tag-jev)의 OPENROUTER_KEY_TAG_JEV 를 환경변수로 받는다.
- S3·Glue 권한은 노드 역할(인스턴스 프로파일)로 받는다. AWS 키 없음.
- 운영 기록(/ops) 연결은 다음 단계에서 한다. 같은 rescue_ingest 실행의 sync_tag 는 이 DAG 를 기다리지 않아,
  새 태그는 다음 실행의 sync_tag 가 RDS 에 반영한다.
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.cncf.kubernetes.operators.pod import KubernetesPodOperator
from airflow.sdk import DAG, Asset, Param
from kubernetes.client import models as k8s

TAG_IMAGE = "559987919299.dkr.ecr.ap-northeast-2.amazonaws.com/rebom/tag-jev:develop"
DATA_BUCKET = "rebom-data-559987919299"
RUN_ID = "{{ run_id }}"
# 등록된 작업 버전(2026-11-25 등록). 버전을 올릴 때는 등록 먼저, 그다음 이 값을 바꾼다.
REGISTERED_VERSIONS = "text_personality@1,text_health@1"
# 대상 Silver 스냅샷 기준일. 비우면 현재 Silver(매일 증분, 12/1 자동 연결). 과거 기준으로 다시 돌릴 때만 params 로 준다
SERVICE_SILVER_AS_OF = ""
# Silver·Gold 환경 (12/1 prod 전환, rescue_ingest 의 SILVER_ENV·GOLD_ENV 와 같게). 되돌릴 때는 둘 다 "test"
SILVER_ENV = "prod"
GOLD_ENV = "prod"
# rescue_ingest 의 silver_gold_publish 가 성공하면(매일 03:00 실행, 손으로 돌린 실행 포함) 이 DAG 가 돈다(12/1 연결).
SILVER_PUBLISH_ASSET = Asset(name="rebom_silver_publish", uri="s3://rebom-data-559987919299/silver/rescue/publish")
# tag_texts 가 성공하면 갱신. after_tagging DAG 가 이것으로 돈다(12/2, 이름·주소는 그 DAG 와 같게)
TEXT_TAGS_ASSET = Asset(name="rebom_gold_text_tags", uri="s3://rebom-data-559987919299/gold/tag/text_tags")
COMMON_ARGS = ["--run-id", RUN_ID, "--bucket", DATA_BUCKET, "--silver-env", SILVER_ENV, "--gold-env", GOLD_ENV]
# 대상 축종: MVP v0.1 적재(2026-11-24, run mvp-v01-text)와 같이 개·고양이·기타 (run_text_tags 기본값은 개·고양이)
SPECIES = "417000,422400,429900"


def tag_task(task_id: str, name: str, arguments: list[str], **kwargs):
    """글 태깅 이미지를 띄우는 task. ENTRYPOINT 가 run_text_tags 라 arguments 만 준다."""
    return KubernetesPodOperator(
        task_id=task_id,
        name=name,
        namespace="rebom-tag-jev",
        service_account_name="rebom-tag-jev",
        image=TAG_IMAGE,
        image_pull_policy="Always",  # develop 태그를 덮어쓰므로 매번 새로 받는다
        arguments=arguments,
        # Silver prod 는 이 값이 "1" 인 파드에서만 열린다(storage.silver.environment_config)
        env_vars={"REBOM_SILVER_PROD_ENABLED": "1" if SILVER_ENV == "prod" else "0"},
        env_from=[k8s.V1EnvFromSource(secret_ref=k8s.V1SecretEnvSource(name="rebom-tag-jev-prod"))],
        node_selector={"rebom/pool": "main"},
        container_resources=k8s.V1ResourceRequirements(
            requests={"cpu": "100m", "memory": "256Mi"},
            limits={"memory": "1Gi"},
        ),
        get_logs=True,
        on_finish_action="delete_pod",
        in_cluster=True,
        **kwargs,
    )


# 작업이 실패하면 부른다(재시도를 끈 DAG 라 첫 실패가 곧 최종 실패). 웹훅 주소는 Airflow 연결에만 있다.
# 태깅이 실패하면 Asset 이 갱신되지 않아 after_tagging 이 돌지 않는다. '실패'가 아니라 '안 돎'이라 그쪽 알림도 오지 않으므로 여기서 알린다(12/2).
try:
    from airflow.providers.slack.notifications.slack_webhook import SlackWebhookNotifier

    FAILURE_CALLBACKS = [SlackWebhookNotifier(
        slack_webhook_conn_id="slack_rebom_alerts",
        text=(":rotating_light: *[글 태깅 DAG] 작업 실패* · {{ ti.task_id }}\n"
              "RDS 태그·글 벡터 미반영(after_tagging 미실행) → Airflow text_tags › 실행 {{ run_id }} 로그 확인 후 손으로 재실행"),
        timeout=10,
    )]
except Exception:  # noqa: BLE001 - 알림을 못 만들어도 태깅 DAG 는 읽혀야 한다 (이때 작업 실패 알림만 꺼진다)
    FAILURE_CALLBACKS = []


with DAG(
    dag_id="text_tags",
    description="보호중 공고 글(개·고양이·기타) → 성격·건강정보 태그 (Jev, Gold)",
    schedule=[SILVER_PUBLISH_ASSET],
    start_date=pendulum.datetime(2026, 12, 1, tz="Asia/Seoul"),
    catchup=False,
    max_active_runs=1,
    params={
        "versions": Param(REGISTERED_VERSIONS, type="string",
                          description="작업별 등록 버전(쉼표). 버전 변경 때만 바꾼다. 예: text_personality@2,text_health@1"),
        "max_texts": Param(2000, type="integer", minimum=0,
                           description="이번 실행 요청(서로 다른 글) 상한. 0 이면 상한 없음(처음 전체·버전 변경)"),
        "concurrency": Param(8, type="integer", minimum=1, maximum=16, description="동시 요청 수"),
        "silver_as_of": Param(SERVICE_SILVER_AS_OF, type="string",
                              description="이 날짜(YYYY-MM-DD, 그날 끝 KST) 기준 Silver 스냅샷. 비우면 현재 Silver(매일 증분, 기본)"),
    },
    default_args={
        "owner": "tag",
        "retries": 0,
        "on_failure_callback": FAILURE_CALLBACKS,
    },
    tags=["tag", "text"],
) as dag:
    select_texts = tag_task(
        task_id="select_texts",
        name="text-tags-select",
        arguments=["select", *COMMON_ARGS, "--species", SPECIES, "--version", "{{ params.versions }}",
                   "--silver-as-of", "{{ params.silver_as_of }}"],
        execution_timeout=timedelta(minutes=30),
    )

    tag_texts = tag_task(
        task_id="tag_texts",
        name="text-tags-run",
        arguments=["run", *COMMON_ARGS, "--max-texts", "{{ params.max_texts }}", "--concurrency", "{{ params.concurrency }}"],
        execution_timeout=timedelta(hours=3),
        outlets=[TEXT_TAGS_ASSET],  # 태깅 뒤 DAG(after_tagging)를 깨운다
    )

    select_texts >> tag_texts
