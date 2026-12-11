"""작업 흐름(DAG) 테스트 도우미. dags/pipeline_stage.py 를 정해진 환경으로 불러오고,
DAG 코드의 stage.X·stage.image(...)·stage.schedule(...) 를 그 환경의 값으로 바꾼 AST 를 돌려준다.
그래서 기존 AST 테스트(상수·인자를 literal 로 읽음)를 그대로 쓸 수 있다. Airflow 는 필요 없다.
"""
from __future__ import annotations

import ast
import importlib.util
import os
from pathlib import Path
from types import ModuleType
from unittest import mock

STAGE_FILE = Path(__file__).resolve().parents[1] / "dags" / "pipeline_stage.py"

# DAG AST 테스트의 기본 환경: 운영 값(이미지는 develop, k3s 노드). 운영 DAG 의 상수(prod·시간표)를 그대로 확인하려고 쓴다.
# 실제 k3s 는 2026-12-11 부터 dev(values-k3s.yaml), EKS 는 prod·main(values-eks.yaml). 둘은 tests/test_pipeline_stage.py 가 본다
K3S_PROD = {"REBOM_STAGE": "prod", "REBOM_IMAGE_TAG": "develop", "REBOM_NODE_SELECTOR": "rebom/pool=main"}


def load_stage(env: dict[str, str] | None = None) -> ModuleType:
    """pipeline_stage.py 를 env 로 새로 불러온다(다른 테스트의 환경 변수와 섞이지 않게 매번)."""
    env = K3S_PROD if env is None else env
    spec = importlib.util.spec_from_file_location("pipeline_stage_under_test", STAGE_FILE)
    module = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, env, clear=False):
        for key in ("REBOM_STAGE", "REBOM_IMAGE_TAG", "REBOM_NODE_SELECTOR"):
            if key not in env:
                os.environ.pop(key, None)
        spec.loader.exec_module(module)
    return module


class _Resolve(ast.NodeTransformer):
    def __init__(self, stage: ModuleType):
        self.stage = stage

    @staticmethod
    def _is_stage(node: ast.AST) -> bool:
        return isinstance(node, ast.Name) and node.id == "stage"

    def _literal(self, value, like: ast.AST) -> ast.expr:
        new = ast.parse(repr(value), mode="eval").body
        return ast.copy_location(new, like)

    def visit_Attribute(self, node: ast.Attribute):
        if self._is_stage(node.value):
            return self._literal(getattr(self.stage, node.attr), node)
        return self.generic_visit(node)

    def visit_Call(self, node: ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and self._is_stage(func.value):
            node.args = [self.visit(a) for a in node.args]
            try:
                args = [ast.literal_eval(a) for a in node.args]
            except ValueError:  # 인자가 변수면(예: stage.image(image)) 그대로 둔다
                return node
            return self._literal(getattr(self.stage, func.attr)(*args), node)
        return self.generic_visit(node)


def stage_parse(source: str, env: dict[str, str] | None = None) -> ast.Module:
    """DAG 소스를 파싱하고 stage 참조를 env(기본: 지금 k3s 운영) 값으로 바꾼다."""
    tree = ast.parse(source.lstrip("﻿"))
    return ast.fix_missing_locations(_Resolve(load_stage(env)).visit(tree))
