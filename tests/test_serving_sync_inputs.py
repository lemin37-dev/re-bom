"""RDS 동기화 입력: Gold 벡터 읽기. 로컬 SQLite 카탈로그 + 임시 폴더 (AWS 없음)."""
from __future__ import annotations

from array import array
from datetime import datetime, timezone

import pytest

pytest.importorskip("pyiceberg")
pytest.importorskip("sqlalchemy")

from rebom.common import gold_catalog as gc
from rebom.embedding import gold_store as gs
from rebom.serving.sync import db, inputs

AT = datetime(2026, 12, 1, tzinfo=timezone.utc)
VERSION = "image_embedding@1"
CONFIG = {"model_id": "gemini-embedding-2", "dim": 768, "prompt_version": "prep"}


def image(sha, value, version=VERSION):
    return {"subject_type": "photo", "subject_key": sha, "task": "image_embedding", "model": "gemini-embedding-2:768",
            "prompt_version": "prep", "source_hash": sha, "embedding": array("f", [value] * 768), "gold_run_id": f"r-{sha}",
            "gold_updated_at": AT, "version": version}


@pytest.fixture
def gold(tmp_path):
    from pyiceberg.catalog.sql import SqlCatalog

    catalog = SqlCatalog("t", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}/wh")
    env = gc.GoldEnvironment("prod", "rebom_gold", "", f"file://{tmp_path}/wh/prod")
    gc.create_tables(env, catalog, group="embedding")
    t = catalog.load_table(env.table(gc.IMAGE_EMBEDDING_TABLE))
    t.append(gs.table_arrow(t, [image("a", 0.1), image("b", 0.2), image("c", 0.3), image("a", 0.9, "image_embedding@2")],
                            vector=True))
    return catalog, env


@pytest.mark.parametrize("in_filter_max", [5000, 0])  # sha256 로 스캔에서 거를 때·안 거를 때 같은 결과
def test_image_vectors_keep_float32_and_only_requested(gold, monkeypatch, in_filter_max):
    monkeypatch.setattr(inputs, "IN_FILTER_MAX", in_filter_max)
    out = inputs.image_vectors(*gold, VERSION, CONFIG, {"a", "c", "missing"})
    assert set(out) == {"a", "c"}
    assert isinstance(out["a"]["embedding"], array) and out["a"]["embedding"].typecode == "f"
    assert out["a"]["embedding"] == array("f", [0.1] * 768) and out["c"]["gold_run_id"] == "r-c"  # @2 의 a 는 안 섞임
    assert db.to_vector_literal(out["c"]["embedding"]).startswith("[0.300000012,")  # float32 값 그대로 RDS 로


def test_image_vectors_empty_request_reads_nothing(gold):
    assert inputs.image_vectors(*gold, VERSION, CONFIG, set()) == {}
