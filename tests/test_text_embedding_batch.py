from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from rebom.common import gold_catalog as gc
from rebom.common.gold_version_registry import register_version
from rebom.embedding import gemini, text_batch, text_card, text_version


def test_gold_text_batch_uses_current_tags_and_only_embeds_changed_cards(tmp_path):
    pytest.importorskip("pyiceberg")
    pytest.importorskip("sqlalchemy")
    import pyarrow as pa
    from pyiceberg.catalog.sql import SqlCatalog

    catalog = SqlCatalog("text", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}/wh")
    gold = gc.GoldEnvironment("test", "rebom_gold", "_test", f"file://{tmp_path}/wh/gold")
    gc.create_tables(gold, catalog)
    catalog.create_namespace("silver")
    silver = SimpleNamespace(notice_table="silver.notice", image_table="silver.image")
    notices = pa.table({
        "desertion_no": ["1", "2", "3"], "status_group": ["PROTECTING", "PROTECTING", "CLOSED"],
        "breed_name_raw": ["믹스견", "믹스묘", "믹스견"], "info_text": ["온순", "활발", "온순"],
    })
    catalog.create_table(silver.notice_table, schema=notices.schema).append(notices)
    photos = pa.table({
        "desertion_no": ["1", "1"], "image_slot": [2, 1], "sha256": ["b", "a"],
        "original_s3_key": ["photo-b", "photo-a"],
    })
    catalog.create_table(silver.image_table, schema=photos.schema).append(photos)
    tags = catalog.load_table(gold.table(gc.TAG_TABLE))
    versions = {"photo_trait": "photo_trait@1", "text_personality": "text-personality-v1",
                "text_health": "text-health-v1"}
    version = "text_embedding@1"
    assert register_version(catalog, gold, text_batch.TASK, version, text_version.runtime_config("A2", versions))

    def tag(source, subject, key, input_hash, task, code, *, selected=None):
        return {
            "source": source, "subject_type": subject, "subject_key": key, "source_hash": input_hash, "task": task,
            "tag_code": code, "tagger_version": "test", "prompt_version": versions[task], "version": selected,
            "searchable": True,
        }

    current = text_card.text_sha256("온순")
    first_tags = [
        tag("photo", "photo", "a", "a", "photo_trait", "fur.fluffy", selected=versions["photo_trait"]),
        tag("photo", "photo", "b", "b", "photo_trait", "eye.sharp", selected=versions["photo_trait"]),
        tag("photo", "photo", "a", "a", "photo_trait", "ear.drop", selected="photo_trait@2"),
        tag("jev", "animal", "1", current, "text_personality", "personality.gentle"),
        tag("jev", "animal", "1", "old", "text_personality", "personality.timid"),
    ]
    tags.append(pa.Table.from_pylist(first_tags, schema=tags.schema().as_arrow()))
    inputs = []

    class Embedder:
        def __init__(self, dim):
            self.dim = dim

        def embed_texts_recorded(self, texts):
            inputs.append(texts)
            return [[1.0] * self.dim for _ in texts], {"requested_at": datetime.now(UTC), "request_id": f"r{len(inputs)}"}

    def execute(write=True):
        return text_batch.run(catalog, gold, silver, version, limit=10, write=write, embedder_factory=Embedder)

    planned = execute(write=False)
    assert (planned["cards"], planned["selected"], planned["planned"], planned["written"]) == (2, 2, 2, 0)
    assert planned["with_tags"] == {"photo_trait": 1, "text_personality": 1, "text_health": 0}
    assert planned["silver_as_of"] is None and set(planned["silver_snapshots"]) == {"silver.notice", "silver.image"}
    assert not inputs
    assert execute()["written"] == 2
    assert "복슬복슬" in inputs[0][0] and "성격 순함" in inputs[0][0]
    assert all(value not in inputs[0][0] for value in ("날카로운", "늘어진", "겁많음"))
    assert execute()["written"] == 0

    tags.append(pa.Table.from_pylist([
        tag("text", "animal", "1", current, "text_health", "health.none"),  # 출처 값(11/24). jev 도 받는다
    ], schema=tags.schema().as_arrow()))
    assert execute()["written"] == 1
    assert "건강정보 없음" in inputs[1][0]
    assert execute()["written"] == 0

    results = catalog.load_table(gold.table(gc.TEXT_EMBEDDING_TABLE)).scan().to_arrow().to_pylist()
    assert len(results) == 3
    assert {r["version"] for r in results} == {version}
    assert len({r["source_hash"] for r in results if r["subject_key"] == "1"}) == 2
    requests = catalog.load_table(gold.table(gc.REQUEST_LOG_TABLE)).scan().to_arrow().to_pylist()
    assert sorted(r["batch_size"] for r in requests) == [1, 2]
    logs = catalog.load_table(gold.table(gc.INFERENCE_LOG_TABLE)).scan().to_arrow().to_pylist()
    assert len(logs) == 3 and {r["status"] for r in logs} == {"OK"}

    from rebom.common.silver_input import load_ready
    import io
    import json

    notice_table = catalog.load_table(silver.notice_table)
    photo_table = catalog.load_table(silver.image_table)
    record = {
        "publish_id": "p1", "status": "READY", "bronze_run_id": "r1",
        "notice_run_id": "r1", "photo_run_id": "photo-r1",
        "notice_table": silver.notice_table, "photo_table": silver.image_table,
        "notice_snapshot_id": notice_table.current_snapshot().snapshot_id,
        "photo_snapshot_id": photo_table.current_snapshot().snapshot_id,
    }
    class S3:
        def get_object(self, **kwargs):
            assert kwargs == {"Bucket": "test", "Key": "publish/p1.json"}
            return {"Body": io.BytesIO(json.dumps(record).encode())}

    published = load_ready(S3(), "test", "publish", "p1")
    notice_table.overwrite(pa.Table.from_pylist([
        {"desertion_no": "new", "status_group": "PROTECTING", "breed_name_raw": "새 공고", "info_text": "새 글"},
    ], schema=notice_table.schema().as_arrow()))
    photo_table.overwrite(pa.Table.from_pylist([
        {"desertion_no": "1", "image_slot": 1, "sha256": "new", "original_s3_key": "new-photo"},
    ], schema=photo_table.schema().as_arrow()))
    result = text_batch.run(catalog, gold, None, version, limit=10, write=True,
                            published=published, embedder_factory=Embedder)
    assert result["cards"] == 2 and result["written"] == 0
    [run_input] = catalog.load_table(gold.table(gc.RUN_INPUT_TABLE)).scan().to_arrow().to_pylist()
    assert run_input["publish_id"] == "p1" and run_input["gold_run_id"] == result["gold_run_id"]

    candidate = "text_embedding@2"
    assert register_version(catalog, gold, text_batch.TASK, candidate, text_version.runtime_config("A2", versions))
    result = text_batch.run(catalog, gold, None, candidate, limit=10, write=True,
                            published=published, embedder_factory=Embedder)
    assert result["written"] == 2
    rows = catalog.load_table(gold.table(gc.TEXT_EMBEDDING_TABLE)).scan().to_arrow().to_pylist()
    written = [row for row in rows if row["version"] == candidate]
    assert {row["subject_key"] for row in written} == {"1", "2"}
    assert all(row["gold_run_id"] == result["gold_run_id"] for row in written)
    assert "복슬복슬" in next(row["input_text"] for row in written if row["subject_key"] == "1")
    runs = catalog.load_table(gold.table(gc.RUN_INPUT_TABLE)).scan().to_arrow().to_pylist()
    [candidate_run] = [row for row in runs if row["gold_run_id"] == result["gold_run_id"]]
    assert candidate_run["publish_id"] == "p1"
    assert result["silver_snapshots"] == {
        silver.notice_table: published.notice_snapshot_id,
        silver.image_table: published.photo_snapshot_id,
    }
    from pyiceberg.expressions import EqualTo

    run_filter = EqualTo("gold_run_id", result["gold_run_id"])
    requests = catalog.load_table(gold.table(gc.REQUEST_LOG_TABLE)).scan(row_filter=run_filter).to_arrow().to_pylist()
    logs = catalog.load_table(gold.table(gc.INFERENCE_LOG_TABLE)).scan(row_filter=run_filter).to_arrow().to_pylist()
    [request] = requests
    assert (request["task"], request["version"], request["batch_size"]) == (text_batch.TASK, candidate, 2)
    assert {row["subject_key"] for row in logs} == {"1", "2"}
    for row in logs:
        assert (row["task"], row["version"], row["status"]) == (text_batch.TASK, candidate, "OK")
        assert json.loads(row["detail"])["request_id"] == request["request_id"]
        assert json.loads(row["detail"])["silver_snapshots"] == result["silver_snapshots"]

    record["status"] = "BLOCKED"
    with pytest.raises(ValueError, match="READY"):
        load_ready(S3(), "test", "publish", "p1")


def test_cli_rejects_two_silver_input_selectors(capsys):
    from rebom.embedding.cli import main

    with pytest.raises(SystemExit) as exc:
        main(["embed-text", "--version", "text_embedding@1", "--limit", "2",
              "--silver-as-of", "2026-11-23", "--publish-id", "p1"])
    assert exc.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_tag_index_accepts_origin_source_and_legacy_jev_only():
    """source 는 출처(photo·text·rule). 글 태그는 바뀔 때까지 jev 도 받고, 다른 출처는 받지 않는다."""
    from rebom.embedding import text_batch

    def row(source, subject="animal", code="personality.gentle"):
        return {"task": "text_personality", "source": source, "subject_type": subject, "subject_key": "1",
                "source_hash": "h", "tag_code": code, "searchable": True, "version": None, "prompt_version": "v"}

    index = text_batch._tag_index([row("text"), row("jev", code="personality.active"), row("photo", code="x"),
                                   row("text", subject="photo", code="y")], {"text_personality": "v"})
    assert index[("text_personality", "1", "h")] == {"personality.gentle", "personality.active"}


def test_tag_matches_registry_name_or_legacy_prompt_name():
    """글 태그 행은 version(새 이름)·prompt_version(옛 이름) 중 하나가 등록 설정의 이름과 같으면 쓴다 (12-01).
    둘 다 다르면 이름이 바뀐 것이라 renamed_tags 가 알린다."""
    from rebom.embedding import text_batch

    def row(version, prompt):
        return {"task": "text_health", "source": "text", "subject_type": "animal", "subject_key": "1",
                "source_hash": "h", "tag_code": "health.info", "searchable": True, "version": version, "prompt_version": prompt}

    rows = [row("text_health@1", "text-health-v1")]
    for config_name in ("text-health-v1", "text_health@1"):
        assert text_batch._tag_index(rows, {"text_health": config_name})[("text_health", "1", "h")] == {"health.info"}
        assert text_batch.renamed_tags(rows, {"text_health": config_name}) == {}
    renamed = [row("text_health@2", "text-health-v2")]
    assert text_batch.renamed_tags(renamed, {"text_health": "text-health-v1"}) == {
        "text_health": ["text-health-v2", "text_health@2"]}
    assert not text_batch._tag_index(renamed, {"text_health": "text-health-v1"})


@pytest.fixture
def pinned(tmp_path):
    """기준 시각 전(첫 스냅샷)과 뒤(둘째 스냅샷)의 Silver 가 다른 환경."""
    pytest.importorskip("pyiceberg")
    pytest.importorskip("sqlalchemy")
    import time as clock

    import pyarrow as pa
    from pyiceberg.catalog.sql import SqlCatalog

    catalog = SqlCatalog("text", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}/wh")
    gold = gc.GoldEnvironment("test", "rebom_gold", "_test", f"file://{tmp_path}/wh/gold")
    gc.create_tables(gold, catalog)
    catalog.create_namespace("silver")
    silver = SimpleNamespace(notice_table="silver.notice", image_table="silver.image")

    def notice(*rows):
        return pa.table({"desertion_no": [r[0] for r in rows], "status_group": [r[1] for r in rows],
                         "breed_name_raw": ["믹스견"] * len(rows), "info_text": [r[2] for r in rows]})

    def photo(*rows):
        return pa.table({"desertion_no": [r[0] for r in rows], "image_slot": [1] * len(rows),
                         "sha256": [r[1] for r in rows], "original_s3_key": ["k"] * len(rows)})

    notices = catalog.create_table(silver.notice_table, schema=notice(("1", "PROTECTING", "온순")).schema)
    images = catalog.create_table(silver.image_table, schema=photo(("1", "a")).schema)
    notices.append(notice(("1", "PROTECTING", "온순"), ("2", "PROTECTING", "활발")))
    images.append(photo(("1", "a")))
    clock.sleep(0.05)
    at = datetime.now(UTC)
    clock.sleep(0.05)
    notices.overwrite(notice(("1", "CLOSED", "온순"), ("2", "PROTECTING", "글이 바뀜"), ("9", "PROTECTING", "새 공고")))
    images.overwrite(photo(("1", "new")))
    versions = {"photo_trait": "trait-vision-v10", "text_personality": "text-personality-v1", "text_health": "text-health-v1"}
    register_version(catalog, gold, text_batch.TASK, "text_embedding@1", text_version.runtime_config("A2", versions))

    def add_tags(*tags, prompt_version=None):
        table = catalog.load_table(gold.table(gc.TAG_TABLE))
        table.append(pa.Table.from_pylist([
            {"source": source, "subject_type": subject, "subject_key": key, "source_hash": h, "task": task, "tag_code": code,
             "tagger_version": "t", "prompt_version": prompt_version or versions[task], "searchable": True}
            for source, subject, key, h, task, code in tags], schema=table.schema().as_arrow()))

    sent = []

    class Embedder:
        def __init__(self, dim):
            self.dim = dim

        def embed_texts_recorded(self, texts):
            sent.extend(texts)
            return [[1.0] * self.dim for _ in texts], {"requested_at": datetime.now(UTC), "request_id": f"r{len(sent)}"}

    def run(**kwargs):
        version = kwargs.pop("version", "text_embedding@1")
        return text_batch.run(catalog, gold, silver, version,
                              **{"limit": 10, "write": True, "embedder_factory": Embedder, **kwargs})

    return SimpleNamespace(catalog=catalog, gold=gold, at=at, add_tags=add_tags, run=run, sent=sent, notices=notices, images=images)


CALM = text_card.text_sha256("온순")
FULL = (("photo", "photo", "a", "a", "photo_trait", "fur.fluffy"),
        ("text", "animal", "1", CALM, "text_personality", "personality.gentle"),
        ("text", "animal", "1", CALM, "text_health", "health.info"))


def test_silver_as_of_reads_both_tables_before_cutoff(pinned):
    import json

    pinned.add_tags(*FULL)
    result = pinned.run(silver_as_of=pinned.at.isoformat())
    assert result["written"] == 2 and result["with_tags"] == {"photo_trait": 1, "text_personality": 1, "text_health": 1}
    assert any("복슬복슬" in t and "성격 순함" in t for t in pinned.sent)  # 기준 시각의 사진(a)·글
    assert not any("새 공고" in t or "글이 바뀜" in t for t in pinned.sent)  # 뒤에 들어온 내용은 없음
    logs = pinned.catalog.load_table(pinned.gold.table(gc.INFERENCE_LOG_TABLE)).scan().to_arrow().to_pylist()
    first = {"silver.notice": pinned.notices.metadata.snapshots[0].snapshot_id,
             "silver.image": pinned.images.metadata.snapshots[0].snapshot_id}
    assert result["silver_snapshots"] == first
    assert all(json.loads(r["detail"])["silver_snapshots"] == first for r in logs)  # 어느 Silver 로 만들었는지
    current = pinned.run(write=False)
    assert current["cards"] == 2 and current["silver_snapshots"] != first  # 비우면 현재 Silver


def test_silver_cutoff_matches_photo_tagging_rule(pinned):
    at, inclusive = text_batch.silver_cutoff("2026-11-23")
    assert (at.isoformat(), inclusive) == ("2026-11-24T00:00:00+09:00", False)
    assert text_batch.silver_cutoff("2026-11-23T12:00:00")[0].isoformat() == "2026-11-23T12:00:00+09:00"
    assert text_batch.silver_cutoff(None) is None and text_batch.silver_cutoff("") is None
    with pytest.raises(ValueError, match="no snapshot before"):
        pinned.run(silver_as_of="2020-01-01")


def test_require_tags_makes_only_complete_cards_first(pinned):
    pinned.add_tags(*FULL)
    tasks = ("photo_trait", "text_personality", "text_health")
    plan = pinned.run(write=False, silver_as_of=pinned.at.isoformat(), require_tags=tasks, show=5)
    assert (plan["cards"], plan["selected"], plan["planned"]) == (2, 1, 1)
    assert [c["notice"] for c in plan["show"]] == ["1"] and "건강정보 있음" in plan["show"][0]["text"]
    assert pinned.sent == []
    assert pinned.run(silver_as_of=pinned.at.isoformat(), require_tags=tasks)["written"] == 1
    rest = pinned.run(silver_as_of=pinned.at.isoformat())  # 나중에 전체를 만들면 이미 만든 카드는 다시 보내지 않음
    assert rest["written"] == 1 and len(pinned.sent) == 2
    with pytest.raises(ValueError, match="require_tags"):
        pinned.run(write=False, require_tags=("photo_breed",))


def test_unknown_tag_source_stops_instead_of_dropping_tags(pinned):
    pinned.add_tags(*FULL[:2], ("info_text", "animal", "1", CALM, "text_health", "health.info"))
    with pytest.raises(ValueError, match="info_text"):
        pinned.run(silver_as_of=pinned.at.isoformat())
    assert pinned.sent == []


def test_renamed_tag_version_stops_before_api(pinned):
    """태그 버전 이름이 바뀌면(11-25 Jev) 태그가 빠진 카드를 만들지 않고 멈춘다."""
    pinned.add_tags(*FULL[:1])
    pinned.add_tags(*FULL[1:2], prompt_version="text_personality@1")
    pinned.add_tags(*FULL[2:], prompt_version="text_health@1")
    plan = pinned.run(write=False, silver_as_of=pinned.at.isoformat())
    assert plan["missing_tags"] == {"text_health": ["text_health@1"], "text_personality": ["text_personality@1"]}
    with pytest.raises(ValueError, match="text_health 등록 text-health-v1, 표"):
        pinned.run(silver_as_of=pinned.at.isoformat())
    assert pinned.sent == []
    for base in (gc.TEXT_EMBEDDING_TABLE, gc.REQUEST_LOG_TABLE, gc.INFERENCE_LOG_TABLE, gc.RUN_INPUT_TABLE):
        assert pinned.catalog.load_table(pinned.gold.table(base)).scan().to_arrow().num_rows == 0


def test_tag_rows_named_by_registry_still_match_legacy_config(pinned):
    """11-25 뒤 글 태그 행은 version='text_personality@1', prompt_version='text-personality-v1' 둘 다 가진다.
    옛 이름을 담은 등록 설정(text_embedding@1~3)도 이 태그를 카드에 넣는다 (12-01: 이름이 안 맞아 태그가 다 빠지던 문제)."""
    table = pinned.catalog.load_table(pinned.gold.table(gc.TAG_TABLE))
    names = {"photo_trait": (None, "trait-vision-v10"), "text_personality": ("text_personality@1", "text-personality-v1"),
             "text_health": ("text_health@1", "text-health-v1")}
    table.append(pa.Table.from_pylist([
        {"source": source, "subject_type": subject, "subject_key": key, "source_hash": h, "task": task, "tag_code": code,
         "tagger_version": "t", "version": names[task][0], "prompt_version": names[task][1], "searchable": True}
        for source, subject, key, h, task, code in FULL], schema=table.schema().as_arrow()))
    plan = pinned.run(write=False, silver_as_of=pinned.at.isoformat(), show=5)
    assert plan["missing_tags"] == {}
    assert plan["with_tags"]["text_personality"] == 1 and plan["with_tags"]["text_health"] == 1
    pinned.run(silver_as_of=pinned.at.isoformat())  # 멈추지 않고 쓴다
    assert any("순함" in text or "성격" in text for text in pinned.sent)


def test_changed_card_code_or_template_stops_before_api(pinned, monkeypatch):
    """등록한 뒤 카드 생성 코드가 바뀌면 같은 버전으로 실행되지 않는다."""
    from rebom.embedding import card_template

    pinned.add_tags(*FULL)
    plan = pinned.run(write=False, silver_as_of=pinned.at.isoformat())
    assert plan["template"] == "A2" and plan["template_recorded"] is True and plan["template_sha256"] == card_template.load("A2").sha256
    monkeypatch.setattr(text_batch, "HEALTH", {"health.info": "정보 있음", "health.none": "정보 없음"})
    with pytest.raises(card_template.TemplateError, match="golden_sha256"):
        pinned.run(silver_as_of=pinned.at.isoformat())
    assert pinned.sent == []


def test_versions_with_different_tags_are_kept_side_by_side(pinned):
    """실행 버전을 올려도 이전 버전의 벡터는 그대로 남는다."""
    pinned.add_tags(*FULL)
    pinned.run(silver_as_of=pinned.at.isoformat())
    config = text_version.runtime_config("A2", {"photo_trait": "photo_trait@9", "text_personality": "text-personality-v1",
                                                "text_health": "text-health-v1"})
    assert text_version.register(pinned.catalog, pinned.gold, "text_embedding@2", config)
    pinned.add_tags(("photo", "photo", "other", "other", "photo_trait", "fur.fluffy"), prompt_version="photo_trait@9")
    pinned.run(version="text_embedding@2", silver_as_of=pinned.at.isoformat())
    rows = pinned.catalog.load_table(pinned.gold.table(gc.TEXT_EMBEDDING_TABLE)).scan().to_arrow().to_pylist()
    first = {r["version"]: r["input_text"] for r in rows if r["subject_key"] == "1"}
    assert "복슬복슬" in first["text_embedding@1"] and "복슬복슬" not in first["text_embedding@2"]
    assert len(rows) == 4 and {r["prompt_version"] for r in rows} == {"A2"}
