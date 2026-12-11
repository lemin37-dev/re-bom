"""운영 DAG 의 모든 파드가 운영 DB 시크릿(rebom/prod/rebom-db)과 AWS 리전을 명시하는지 확인한다 (T3a, T3).

리전: EKS 노드는 IMDS hop 1 이라 파드가 인스턴스 메타데이터에서 리전을 못 읽는다. 그래서 파드마다 AWS_DEFAULT_REGION 을 준다.

코드 기본값 rebom/dev/rebom-db 는 개발 DB(rebom_dev)를 가리키게 바뀌므로, 빠뜨린 파드는 개발 DB 에 쓴다.
Airflow 없이 AST 로 본다.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from dag_stage import stage_parse

DAGS = Path(__file__).resolve().parents[1] / "dags"
PROD_DAGS = [
    "rescue_ingest.py",
    "after_tagging.py",
    "photo_tags.py",
    "text_tags.py",
    "chat_retention.py",
    "daily_alert.py",
    "shelter_detail.py",
]
KEY = "REBOM_DB_SECRET_ID"


def _tree(name: str) -> ast.Module:
    return stage_parse((DAGS / name).read_text(encoding="utf-8-sig"))


def _module_dicts(tree: ast.Module) -> dict[str, ast.Dict]:
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out[t.id] = node.value
    return out


def _ok(key: str, v: ast.expr) -> bool:
    if key == KEY:
        return isinstance(v, ast.Name) and v.id == "DB_SECRET_ID"
    if key == "REBOM_STAGE":  # stage.STAGE 는 AST 에서 운영 값으로 바뀐다(dag_stage.stage_parse)
        return isinstance(v, ast.Constant) and v.value == "prod"
    return isinstance(v, ast.Constant) and v.value == "ap-northeast-2"


def _has_key(d: ast.Dict, named: dict[str, ast.Dict], key: str = KEY) -> bool:
    for k, v in zip(d.keys, d.values):
        if k is None and isinstance(v, ast.Name) and v.id in named and _has_key(named[v.id], named, key):
            return True  # **ENV
        if isinstance(k, ast.Constant) and k.value == key:
            return _ok(key, v)
    return False


@pytest.mark.parametrize("name", PROD_DAGS)
def test_prod_db_secret_constant(name):
    tree = _tree(name)
    values = [
        node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "DB_SECRET_ID" for t in node.targets)
        and isinstance(node.value, ast.Constant)
    ]
    assert values == ["rebom/prod/rebom-db"]


# REBOM_STAGE: 파드 안 코드가 다른 시크릿 이름(rebom/<stage>/embed/... 등)을 고른다(rebom.common.secret_names). 빠뜨리면 dev
@pytest.mark.parametrize("key", [KEY, "AWS_DEFAULT_REGION", "REBOM_STAGE"])
@pytest.mark.parametrize("name", PROD_DAGS)
def test_every_pod_env_has_db_secret(name, key):
    tree = _tree(name)
    named = _module_dicts(tree)
    env_dicts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "env_vars" and isinstance(node.value, ast.Dict):
            env_dicts.append(node.value)
    if name == "shelter_detail.py":
        assert _has_key(named["ENV"], named, key)  # 기본 env (env_vars 를 안 주면 ENV)
    assert env_dicts, "env_vars 를 찾지 못했습니다"
    missing = [d.lineno for d in env_dicts if not _has_key(d, named, key)]
    assert not missing, f"{name} 의 env_vars 에 {key} 가 없습니다 (줄 {missing})"
