# 글 태깅 (src/rebom/tagging/run_text_tags.py) 이미지. 빌드 컨텍스트는 레포 루트 (.dockerignore).
# Airflow DAG(dags/text_tags.py)가 KubernetesPodOperator 로 띄운다 (네임스페이스 rebom-tag-jev).
#   docker build -f infra/docker/tag-jev.Dockerfile -t rebom-tag-jev .
#   docker run --rm rebom-tag-jev select --help
# OpenRouter 키(OPENROUTER_KEY_TAG_JEV)는 실행할 때 환경변수로만 받는다(K8s Secret rebom-tag-jev-prod). 이미지에 넣지 않는다.
# 사진 태깅(tag-img)과 이미지를 나눈다(2026-11-19 결정). 글 태깅은 사진 처리가 없어 의존성 묶음 tag-text 만 설치한다.

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /src
COPY pyproject.toml ./
COPY src ./src
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install ".[tag-text]"

FROM python:3.12-slim
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AWS_DEFAULT_REGION=ap-northeast-2
RUN useradd --system --uid 10004 --no-create-home rebom-tag-jev
COPY --from=build /opt/venv /opt/venv
WORKDIR /tmp
USER 10004
ENTRYPOINT ["python", "-m", "rebom.tagging.run_text_tags"]
