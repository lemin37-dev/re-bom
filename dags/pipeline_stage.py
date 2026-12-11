"""Re:봄 작업 흐름 파일이 같이 쓰는 환경 설정. 실행 환경(k3s 개발 / EKS 운영)마다 다른 값은 여기서만 정한다.

값은 실행기 파드의 환경 변수에서 읽는다(infra/k8s/airflow values 의 env). 셋 다 없으면 import 가 실패해서
작업 흐름 파일이 등록되지 않는다. 엉뚱한 환경(예: 개발 서버가 운영 DB)에 쓰는 것보다 멈추는 편이 안전하다.

  REBOM_STAGE          prod | dev       데이터 환경. prod 면 Silver·Gold prod, 운영 DB, 정해진 시간표.
                                        dev 면 Silver·Gold test, 개발 DB, 시간표 없음(손으로 실행).
  REBOM_IMAGE_TAG      develop | main   파드 이미지 태그(코드 버전). k3s 는 develop, EKS 는 main.
  REBOM_NODE_SELECTOR  키=값[,키=값]    파드를 띄울 노드 라벨. k3s 는 rebom/pool=main,
                                        EKS 는 rebom.io/capacity=on-demand.

docs/eks_migration_task_20261210.md (T3a). 이 파일은 작업 흐름이 아니므로 .airflowignore 에 넣어 두었다.
"""
from __future__ import annotations

import os

REGISTRY = "559987919299.dkr.ecr.ap-northeast-2.amazonaws.com"
STAGES = ("prod", "dev")
IMAGE_TAGS = ("develop", "main")


def _required(name: str, allowed: tuple[str, ...] | None = None) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"환경 변수 {name} 가 없습니다 (pipeline_stage.py 설명 참고)")
    if allowed and value not in allowed:
        raise RuntimeError(f"{name}={value!r} 는 쓸 수 없습니다. 허용: {', '.join(allowed)}")
    return value


def _node_selector(text: str) -> dict[str, str]:
    out = {}
    for part in text.split(","):
        key, sep, value = part.strip().partition("=")
        if not sep or not key or not value:
            raise RuntimeError(f"REBOM_NODE_SELECTOR 는 키=값[,키=값] 모양이어야 합니다: {text!r}")
        out[key] = value
    return out


STAGE = _required("REBOM_STAGE", STAGES)
IMAGE_TAG = _required("REBOM_IMAGE_TAG", IMAGE_TAGS)
NODE_SELECTOR = _node_selector(_required("REBOM_NODE_SELECTOR"))

# Silver·Gold 환경 이름은 prod / test 다 (docs/data_contract.md 13.4)
SILVER_ENV = "prod" if STAGE == "prod" else "test"
GOLD_ENV = SILVER_ENV
# 운영 DB rebom / 개발 DB rebom_dev (같은 RDS 인스턴스). 시크릿 이름이 환경을 정한다
DB_SECRET_ID = f"rebom/{STAGE}/rebom-db"


def secret(name: str) -> str:
    """시크릿 이름 rebom/<stage>/<name>. 파드 안 코드는 REBOM_STAGE 로 같은 이름을 만든다(rebom.common.secret_names)."""
    return f"rebom/{STAGE}/{name}"


def image(name: str) -> str:
    """우리 ECR 이미지 주소. name 은 ingest, storage, embed, tag-img, tag-jev, api."""
    return f"{REGISTRY}/rebom/{name}:{IMAGE_TAG}"


def schedule(cron: str) -> str | None:
    """운영만 정해진 시각에 돈다. 개발은 켰을 때 손으로 실행한다(T5 개발 서버 수동 운영)."""
    return cron if STAGE == "prod" else None
