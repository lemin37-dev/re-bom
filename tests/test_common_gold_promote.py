"""Gold test → prod 복사 (rebom.common.gold_promote). 로컬 SQLite 카탈로그 + 임시 폴더로 확인한다(AWS 없음)."""
from __future__ import annotations

from array import array
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("pyiceberg")
pytest.importorskip("sqlalchemy")

from rebom.common import gold_catalog as gc, gold_promote as gp
from rebom.embedding import gold_store as gs
from rebom.embedding.log_copy import CopyError

KST = timezone(timedelta(hours=9))
T0 = datetime(2026, 11, 23, 3, tzinfo=KST)
LATER = T0 + timedelta(days=2)
IMG_V, TXT_V, TAG_V = "image_embedding@1", "text_embedding@1", "photo_trait@1"
VECTOR_TABLES = (gc.IMAGE_EMBEDDING_TABLE, gc.TEXT_EMBEDDING_TABLE)


def registry(version, task=None, h="h1", at=T0):
    return {"task": task or version.split("@")[0], "version": version, "config_json": "{}", "config_hash": h,
            "registered_at": at}


def run_input(run, at=T0):
    return {"gold_run_id": run, "publish_id": "p1", "task": "image_embedding", "version": IMG_V, "started_at": at}


def log(sha, status="OK", task="image_embedding", at=T0):
    return {"subject_type": "photo", "subject_key": sha, "task": task, "version": IMG_V, "input_hash": sha,
            "status": status, "attempts": 1, "gold_run_id": "r1", "gold_updated_at": at, "detail": "{}"}


def request(i, at=T0):
    return {"request_id": f"g{i}", "subject_type": "photo", "subject_key": f"s{i}", "task": "image_embedding",
            "cost_usd": 0.0001, "requested_at": at, "gold_run_id": "r1", "dt": "2026-11-22", "batch_size": 1}


def tag(no, version=TAG_V, at=T0):
    return {"subject_type": "animal", "subject_key": no, "tag_code": "ear.drop", "source": "model",
            "tagger_version": "t", "task": "photo_trait", "prompt_version": "p", "gold_run_id": "r1",
            "gold_updated_at": at, "version": version}


def image(sha, value=0.5, at=T0, version=IMG_V, dim=768):
    return {"subject_type": "photo", "subject_key": sha, "task": "image_embedding", "model": "gemini-embedding-2:768",
            "prompt_version": "prep", "source_hash": sha, "embedding": array("f", [value] * dim), "gold_run_id": "r1",
            "gold_updated_at": at, "version": version}


def text(no, value=0.1, at=T0, version=TXT_V):
    return {"subject_type": "animal", "subject_key": no, "task": "text_embedding", "model": "m:768",
            "prompt_version": "A2", "source_hash": f"h{no}", "input_text": "카드", "embedding": array("f", [value] * 768),
            "gold_run_id": "r1", "gold_updated_at": at, "version": version}


def canary(run, at=T0):
    return {"gold_run_id": run, "task": "image_embedding", "model": "gemini-embedding-2:768", "checked_at": at,
            "passed": True}


@pytest.fixture
def world(tmp_path):
    from pyiceberg.catalog.sql import SqlCatalog

    catalog = SqlCatalog("t", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}/wh")
    prod = gc.GoldEnvironment("prod", "rebom_gold", "", f"file://{tmp_path}/wh/prod")
    test = gc.GoldEnvironment("test", "rebom_gold", "_test", f"file://{tmp_path}/wh/test")
    gc.create_tables(test, catalog)
    gc.create_tables(prod, catalog)

    class World:
        pass

    w = World()
    w.catalog, w.prod, w.test = catalog, prod, test

    def add(env, base, rows):
        t = catalog.load_table(env.table(base))
        t.append(gs.table_arrow(t, rows, vector=base in VECTOR_TABLES))

    def rows(env, base):
        t = catalog.load_table(env.table(base))
        return gp._rows(t, base in VECTOR_TABLES)

    w.add, w.rows = add, rows
    w.plan = lambda **kw: gp.plan(catalog, test, prod, **kw)
    w.verify = lambda **kw: gp.verify(catalog, test, prod, **kw)
    add(test, gc.VERSION_REGISTRY_TABLE, [registry(IMG_V), registry(TXT_V)])
    add(test, gc.RUN_INPUT_TABLE, [run_input("r1")])
    add(test, gc.INFERENCE_LOG_TABLE, [log("a"), log("b"), log("z", "BLANK"), log("a", "FAILED", "photo_trait")])
    add(test, gc.REQUEST_LOG_TABLE, [request(1)])
    add(test, gc.TAG_TABLE, [tag("100"), tag("100", version=None)])  # 버전이 빈 옛 행과 새 버전 행은 다른 행
    add(test, gc.IMAGE_EMBEDDING_TABLE, [image("a"), image("b", value=0.1)])
    add(test, gc.TEXT_EMBEDDING_TABLE, [text("100")])
    add(test, gc.EMBEDDING_CANARY_TABLE, [canary("c1")])
    # prod 에서 11/24 뒤 매일 실행으로 늘어난 사진 (기록은 있지만 test 에 없음 → 비교·복사 대상 아님)
    add(prod, gc.IMAGE_EMBEDDING_TABLE, [image("p_only", at=LATER, version=None)])
    add(prod, gc.INFERENCE_LOG_TABLE, [log("p_only", at=LATER)])
    return w


def snapshot(w, env):
    return {b: sorted(map(repr, w.rows(env, b))) for b in (s.base for s in gp.SPECS)}


def test_check_only_does_not_write(world, monkeypatch, capsys):
    monkeypatch.setattr("rebom.storage.silver.aws_catalog.get_aws_catalog", lambda **k: world.catalog)
    monkeypatch.setattr(gc, "get_gold_environment", lambda name: {"prod": world.prod, "test": world.test}[name])
    before = snapshot(world, world.prod)
    assert gp.main([]) == 0
    out = capsys.readouterr().out
    assert "확인만 했습니다" in out and '"add": 2' in out
    assert snapshot(world, world.prod) == before
    stats = {p.spec.name: p.stats() for p in world.plan()}
    assert list(stats) == list(gp.NAMES)  # 레지스트리 먼저
    assert {k: v["add"] for k, v in stats.items()} == {
        "registry": 2, "run_input": 1, "inference": 4, "request": 1, "tag": 2, "image": 2, "text": 1, "canary": 1}
    assert stats["image"]["only_in_prod"] == 1 and stats["inference"]["only_in_prod"] == 1


def test_write_adds_missing_keys_and_is_idempotent(world, monkeypatch, capsys):
    test_before = snapshot(world, world.test)
    gp.write(world.plan())
    ok, report = world.verify()
    assert ok and all(r["add"] == 0 and r["ok"] for r in report)
    assert not any(p.add for p in world.plan())  # 다시 해도 더할 것 없음
    gp.write(world.plan())
    assert len(world.rows(world.prod, gc.IMAGE_EMBEDDING_TABLE)) == 3
    assert len(world.rows(world.prod, gc.TAG_TABLE)) == 2
    assert snapshot(world, world.test) == test_before  # test 는 읽기만
    # CLI 쓰기 → 경고와 검증, --verify-only
    monkeypatch.setattr("rebom.storage.silver.aws_catalog.get_aws_catalog", lambda **k: world.catalog)
    monkeypatch.setattr(gc, "get_gold_environment", lambda name: {"prod": world.prod, "test": world.test}[name])
    assert gp.main(["--write"]) == 0
    captured = capsys.readouterr()
    assert "03:00" in captured.err and "검증 통과" in captured.out
    assert gp.main(["--verify-only"]) == 0 and "검증 통과" in capsys.readouterr().out


def test_vectors_kept_exactly(world):
    gp.write(world.plan())
    images = {r["subject_key"]: r for r in world.rows(world.prod, gc.IMAGE_EMBEDDING_TABLE)}
    assert images["b"]["embedding"] == array("f", [0.1] * 768) and len(images["a"]["embedding"]) == 768
    [t] = world.rows(world.prod, gc.TEXT_EMBEDDING_TABLE)
    assert t["embedding"] == array("f", [0.1] * 768) and t["input_text"] == "카드"
    ok, report = world.verify()
    vec = {r["name"]: r for r in report if "max_vector_diff" in r}
    assert ok and vec["image"]["max_vector_diff"] == 0 and vec["image"]["only_in_prod"] == 1


def test_same_value_skipped_newer_prod_kept_older_stops(world):
    world.add(world.prod, gc.IMAGE_EMBEDDING_TABLE, [image("a")])
    world.add(world.prod, gc.INFERENCE_LOG_TABLE, [log("z", "OK", at=LATER)])  # prod 에서 다시 처리한 것
    parts = {p.spec.name: p for p in world.plan()}
    assert parts["image"].same == 1 and len(parts["image"].add) == 1
    assert parts["inference"].keep_newer == 1
    gp.write(list(parts.values()))
    [z] = [r for r in world.rows(world.prod, gc.INFERENCE_LOG_TABLE) if r["subject_key"] == "z"]
    assert z["status"] == "OK"  # prod 행은 바꾸지 않음
    ok, report = world.verify()
    assert ok and {r["name"]: r["keep_newer"] for r in report}["inference"] == 1


def test_different_value_without_newer_prod_stops(world):
    world.add(world.prod, gc.IMAGE_EMBEDDING_TABLE, [image("b", value=0.9, at=T0 - timedelta(hours=1))])
    with pytest.raises(CopyError, match="같은 키의 값이 다름"):
        world.plan()


def test_registry_hash_mismatch_stops(world):
    world.add(world.prod, gc.VERSION_REGISTRY_TABLE, [registry(IMG_V, h="other", at=LATER)])
    with pytest.raises(CopyError, match="config_hash"):
        world.plan()


def test_missing_prod_table_stops_without_creating(world):
    world.catalog.drop_table(world.prod.table(gc.TAG_TABLE))
    with pytest.raises(CopyError, match="--group tagging"):
        world.plan()
    assert world.prod.table(gc.TAG_TABLE) not in {".".join(t) for t in world.catalog.list_tables("rebom_gold")}


def test_only_test_to_prod(world):
    with pytest.raises(CopyError, match="test → prod"):
        gp.plan(world.catalog, world.prod, world.test)
    with pytest.raises(CopyError, match="test → prod"):
        gp.plan(world.catalog, world.test, world.test)


def test_stops_when_prod_table_lacks_column_with_value(world):
    from pyiceberg.types import StringType

    t = world.catalog.load_table(world.test.table(gc.EMBEDDING_CANARY_TABLE))
    with t.update_schema() as u:
        u.add_column("extra", StringType())
    world.add(world.test, gc.EMBEDDING_CANARY_TABLE, [canary("c2") | {"extra": "x"}])
    with pytest.raises(CopyError, match="칸이 없어 값이 사라짐"):
        world.plan(tables="canary")


def test_consistency_failures_do_not_write(world):
    before = snapshot(world, world.prod)
    world.add(world.test, gc.INFERENCE_LOG_TABLE, [log("no-vector")])
    with pytest.raises(CopyError, match="사진이 다름"):
        world.plan()
    with pytest.raises(CopyError, match="사진이 다름"):
        world.plan(tables="image")  # 한쪽만 골라도 test 안에서 맞춰 본다
    assert snapshot(world, world.prod) == before


def test_wrong_dimension_stops(world):
    world.add(world.test, gc.IMAGE_EMBEDDING_TABLE, [image("short", dim=3)])
    world.add(world.test, gc.INFERENCE_LOG_TABLE, [log("short")])
    with pytest.raises(CopyError, match="768"):
        world.plan(tables="image")


def test_same_card_in_two_text_versions_are_two_rows(world):
    world.add(world.test, gc.VERSION_REGISTRY_TABLE, [registry("text_embedding@3")])
    world.add(world.test, gc.TEXT_EMBEDDING_TABLE, [text("100", value=0.2, at=LATER, version="text_embedding@3")])
    gp.write(world.plan())
    got = sorted((r["version"], r["embedding"][0]) for r in world.rows(world.prod, gc.TEXT_EMBEDDING_TABLE))
    assert got == [(TXT_V, array("f", [0.1])[0]), ("text_embedding@3", array("f", [0.2])[0])]
    assert world.verify()[0]


def test_vector_version_must_be_registered(world):
    with pytest.raises(CopyError, match="레지스트리에 없는 버전"):
        world.plan(tables="image")
    gp.write(world.plan(tables="registry"))
    assert len(world.plan(tables="image")[0].add) == 2


def test_tables_and_until(world):
    assert [p.spec.name for p in world.plan(tables="run_input,registry")] == ["registry", "run_input"]
    with pytest.raises(CopyError, match="모르는 표"):
        world.plan(tables="registry,nope")
    world.add(world.test, gc.RUN_INPUT_TABLE, [run_input("r2", at=LATER)])
    [part] = world.plan(tables="run_input", until=LATER)  # 기준 시각 자체는 복사하지 않는다
    assert (part.source_rows, part.after, [r["gold_run_id"] for r in part.add]) == (1, 1, ["r1"])
    with pytest.raises(CopyError, match="시간대"):
        world.plan(tables="run_input", until=datetime(2026, 11, 24))
