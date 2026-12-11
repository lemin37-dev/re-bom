"""운영 DAG 의 모든 파드가 운영 DB 시크릿(rebom/prod/rebom-db)을 명시하는지 확인한다 (T3a).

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


def _has_key(d: ast.Dict, named: dict[str, ast.Dict]) -> bool:
    for k, v in zip(d.keys, d.values):
        if k is None and isinstance(v, ast.Name) and v.id in named and _has_key(named[v.id], named):
            return True  # **ENV
        if isinstance(k, ast.Constant) and k.value == KEY:
            return isinstance(v, ast.Name) and v.id == "DB_SECRET_ID"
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


@pytest.mark.parametrize("name", PROD_DAGS)
def test_every_pod_env_has_db_secret(name):
    tree = _tree(name)
    named = _module_dicts(tree)
    env_dicts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "env_vars" and isinstance(node.value, ast.Dict):
            env_dicts.append(node.value)
    if name == "shelter_detail.py":
        assert _has_key(named["ENV"], named)  # 기본 env (env_vars 를 안 주면 ENV)
    assert env_dicts, "env_vars 를 찾지 못했습니다"
    missing = [d.lineno for d in env_dicts if not _has_key(d, named)]
    assert not missing, f"{name} 의 env_vars 에 {KEY} 가 없습니다 (줄 {missing})"
