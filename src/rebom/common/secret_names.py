"""Secrets Manager 이름 규칙: rebom/<stage>/<용도>/<이름> (docs/eks_migration_task_20261210.md 시크릿 이름).

stage 는 환경 변수 REBOM_STAGE(dev|prod). 없으면 dev: 설정을 빠뜨려도 운영 키·운영 DB 가 아니라 개발 것에 붙는다.
작업 흐름(dags/)은 파드에 REBOM_STAGE 를 넣는다(dags/pipeline_stage.py 의 STAGE). 이름을 통째로 바꾸려면
모듈마다 있는 REBOM_*_SECRET_ID 환경 변수를 쓴다.
"""
from __future__ import annotations

import os

STAGES = ("dev", "prod")
DEFAULT_STAGE = "dev"


def stage() -> str:
    value = (os.environ.get("REBOM_STAGE") or DEFAULT_STAGE).strip()
    if value not in STAGES:
        raise ValueError(f"REBOM_STAGE 는 {'/'.join(STAGES)} 중 하나여야 한다: {value!r}")
    return value


def secret_id(name: str, override_env: str | None = None) -> str:
    """name 은 'embed/gemini_api_key' 처럼 stage 뒤의 부분. override_env 가 있으면 그 값이 먼저다."""
    if override_env and os.environ.get(override_env):
        return os.environ[override_env]
    return f"rebom/{stage()}/{name}"
