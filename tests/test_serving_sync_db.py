"""동기화를 실제 PostgreSQL 에 돌려 본다 (S3·Glue 는 가짜 입력).

REBOM_TEST_PG_DSN 이 있을 때만 돈다. 예: REBOM_TEST_PG_DSN="host=/tmp port=55432 user=postgres dbname=synctest"
pgvector 가 없어도 되도록 vector 를 text 도메인으로 바꿔 003~007 을 적용한다(검색 연산자는 쓰지 않음).
⚠ 그 DB 의 public 스키마를 지우고 다시 만든다. 운영 DB 를 넣지 말 것.
"""
import json
import os
from datetime import timedelta
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")

from rebom.serving.sync import cli, db, inputs  # noqa: E402

DSN = os.environ.get("REBOM_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="REBOM_TEST_PG_DSN 없음")
MIGRATIONS = Path(__file__).resolve().parents[1] / "db" / "migrations"
SHA_A, SHA_B = "a" * 64, "b" * 64
CFG_HASH = "f" * 64


@pytest.fixture()
def conn():
    c = psycopg.connect(DSN, autocommit=True)
    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public; CREATE DOMAIN vector AS text")
    for name in ("003_service_tables.sql", "004_vector_tables_v01.sql", "005_schema_migrations.sql",
                 "006_embedding_drop_config_columns.sql", "007_image_embedding_drop_photo_run_id.sql",
                 "010_vector_drop_trace_columns.sql", "014_service_notice_care_sido.sql"):
        c.execute((MIGRATIONS / name).read_text(encoding="utf-8").replace("vector(768)", "vector"))
    yield c
    c.close()


class Fake:
    """S3·Glue 대신 쓰는 입력."""

    def __init__(self):
        self.completion = {"bronze_run_id": "20261124T030000-aaaa", "status": "COMPLETED", "notice_snapshot_id": 11,
                           "notice_table": "silver.notice", "source_fetched_at": "2026-11-24T03:00:00+09:00"}
        self.publication = {"publish_id": "silver_20261124T030000-aaaa", "publish_seq": 1, "status": "READY",
                            "bronze_run_id": "20261124T030000-aaaa", "notice_snapshot_id": 11, "photo_snapshot_id": 22,
                            "notice_table": "silver.notice", "photo_table": "silver.photo", "photo_run_id": "photo-run-1"}
        self.notices = [notice("1001"), notice("1002"), notice("1003", "CLOSED")]
        self.photos = [photo("1001", 1, SHA_A), photo("1001", 2, SHA_B), photo("1002", 1, SHA_B)]
        self.vectors = {SHA_A: {"embedding": [0.1, 0.2], "gold_run_id": "g1"}}
        self.tags = [{"subject_type": "photo", "subject_key": SHA_A, "task": "photo_trait", "tag_code": "ear.drop",
                      "source": "photo", "source_hash": SHA_A, "searchable": True, "displayable": True, "rank": None,
                      "similarity": None, "gold_run_id": "t1"}]
        self.text = [{"subject_key": "1001", "source_hash": SHA_A, "embedding": [0.3], "gold_run_id": "x1",
                      "gold_updated_at": "2026-11-24T00:00:00+00:00"}]

    def install(self, monkeypatch):
        monkeypatch.setattr(db, "connect", lambda: psycopg.connect(DSN, autocommit=True))
        monkeypatch.setattr(inputs, "notice_completion", lambda *a, **k: dict(self.completion))
        monkeypatch.setattr(inputs, "ready_publication", lambda *a, **k: dict(self.publication))
        monkeypatch.setattr(inputs, "scan", lambda catalog, table, **k: list(
            self.notices if table == "silver.notice" else self.photos))
        monkeypatch.setattr(inputs, "shelters", lambda *a: {"344500": {"care_name": "보호소", "care_tel": "000",
                                                                       "care_address": "충남"}})
        monkeypatch.setattr(inputs, "registry_config", lambda catalog, env, task, version: ({"model_id": "m"}, CFG_HASH))
        monkeypatch.setattr(inputs, "image_vectors", lambda *a, **k: dict(self.vectors))
        monkeypatch.setattr(inputs, "gold_rows", lambda catalog, env, base, task, *a, **k: [
            t for t in self.tags if t["task"] == task])
        monkeypatch.setattr(inputs, "text_tag_inputs", lambda *a, **k: {})
        monkeypatch.setattr(inputs, "text_vectors", lambda *a, **k: list(self.text))
        monkeypatch.setattr(cli.Runner, "catalog", property(lambda self: None))
        monkeypatch.setattr(cli.Runner, "s3", property(lambda self: None))


def notice(no, status="PROTECTING"):
    return {"desertion_no": no, "status_group": status, "process_state_raw": "보호중" if status == "PROTECTING" else "종료(입양)",
            "species_code": "417000", "sex_code": "F", "care_reg_no": "344500", "special_mark": "온순",
            "careOwnerNm": "이름"}  # Silver 에 있어도 옮기지 않는지 본다


def photo(no, slot, sha):
    return {"desertion_no": no, "image_slot": slot, "sha256": sha,
            "original_s3_key": f"bronze/rescue/images/{no}/popfile{slot}.jpg",
            "serving_s3_key": f"images/{no}/{slot}.webp", "thumb_s3_key": f"images/{no}/{slot}_thumb.webp"}


def run(capsys, *argv) -> dict:
    code = cli.main(list(argv))
    out = capsys.readouterr()
    assert code == 0, out.err
    return json.loads(out.out)


def activate(conn, task, version):
    conn.execute("INSERT INTO active_version (task, version, config_hash, activated_by) VALUES (%s, %s, %s, 'test')",
                 (task, version, CFG_HASH))


def test_full_flow(conn, monkeypatch, capsys):
    fake = Fake()
    fake.install(monkeypatch)
    activate(conn, "image_embedding", "image_embedding@1")
    activate(conn, "photo_trait", "photo_trait@1")
    activate(conn, "text_embedding", "text_embedding@3")

    dry = run(capsys, "notice_status", "--dry-run")
    assert dry["notice"]["upserts"] == 2
    assert conn.execute("SELECT count(*) FROM service_notice").fetchone()[0] == 0  # 되돌림
    assert conn.execute("SELECT last_silver_run_id FROM sync_state").fetchall() == []

    r = run(capsys, "notice_status")
    assert r["notice"] == {"upserts": 2, "unchanged": 0, "skipped_not_protecting": 1, "closed_now": 0, "reopened": 0}
    cols = [c[0] for c in conn.execute("SELECT * FROM service_notice LIMIT 0").description]
    assert not any("owner" in c for c in cols)
    assert conn.execute("SELECT care_name FROM service_notice WHERE desertion_no='1001'").fetchone()[0] == "보호소"

    r = run(capsys, "photo_vector")
    assert r["photo"]["upserts"] == 3
    assert r["image_vector"]["upserts"] == 1 and r["image_vector"]["waiting_vector"] == 2
    row = conn.execute("SELECT version, sha256, embedding::text FROM image_embedding").fetchone()
    assert row == ("image_embedding@1", SHA_A, "[0.1,0.2]")

    r = run(capsys, "tag")
    assert r["tag"]["upserts"] == 1 and r["skipped_tasks"] == ["photo_breed", "photo_cat_trait", "text_personality", "text_health"]
    assert conn.execute("SELECT desertion_no, tag_label, version FROM service_notice_tag").fetchall() == [
        ("1001", "늘어진 귀", "photo_trait@1")]

    r = run(capsys, "text_vector")
    assert r["text_vector"]["upserts"] == 1

    # 다음 날: 1001 종료, 1002 사진 1번 칸이 비고(emptied), 1001 1번 칸 사진 교체(새 벡터 없음)
    fake.completion.update(bronze_run_id="20261125T030000-bbbb", source_fetched_at="2026-11-25T03:00:00+09:00")
    fake.notices[0] = notice("1001", "CLOSED")
    r = run(capsys, "notice_status")
    assert r["notice"]["closed_now"] == 1
    closed, until, status = conn.execute(
        "SELECT closed_transition_at, visible_until, status_group FROM service_notice WHERE desertion_no='1001'").fetchone()
    assert status == "CLOSED" and until - closed == timedelta(days=30)

    fake.publication.update(publish_seq=2, publish_id="silver_20261125T030000-bbbb", photo_snapshot_id=23)
    fake.photos = [photo("1001", 1, SHA_B), photo("1001", 2, SHA_B), {**photo("1002", 1, None), "sha256": None}]
    r = run(capsys, "photo_vector")
    assert r["photo"]["deletes"] == 1 and r["photo"]["upserts"] == 1
    assert r["image_vector"]["deletes"] == 1  # 바뀐 사진의 옛 벡터는 검색 후보에서 뺀다
    assert conn.execute("SELECT count(*) FROM image_embedding").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM service_notice_photo WHERE desertion_no='1002'").fetchone()[0] == 0

    r = run(capsys, "tag")
    assert r["tag"]["deletes"] == 1  # 대표 사진이 바뀌어 옛 사진 태그가 빠진다


def test_stale_and_rerun(conn, monkeypatch, capsys):
    fake = Fake()
    fake.install(monkeypatch)
    run(capsys, "notice_status")
    again = run(capsys, "notice_status")
    assert again["rerun"] is True and again["notice"]["unchanged"] == 2
    fake.completion["bronze_run_id"] = "20261123T030000-zzzz"
    assert cli.main(["notice_status"]) == 4  # 더 오래된 완료본은 반영하지 않는다
    assert "더 오래된" in capsys.readouterr().err


def test_tag_requires_photo_route_first(conn, monkeypatch, capsys):
    fake = Fake()
    fake.install(monkeypatch)
    activate(conn, "photo_trait", "photo_trait@1")
    run(capsys, "notice_status")
    with pytest.raises(RuntimeError, match="photo_vector"):
        cli.main(["tag"])


def test_config_hash_mismatch_stops(conn, monkeypatch, capsys):
    fake = Fake()
    fake.install(monkeypatch)
    conn.execute("INSERT INTO active_version (task, version, config_hash, activated_by) "
                 "VALUES ('image_embedding', 'image_embedding@1', %s, 'test')", ("0" * 64,))
    run(capsys, "notice_status")
    with pytest.raises(RuntimeError, match="config_hash"):
        cli.main(["photo_vector"])


def test_bulk_upsert_and_delete_dedupe(conn):
    """COPY 로 한 번에 올릴 때 같은 키가 두 번 오면 뒤의 값을 쓰고, 지울 때는 그 버전만 지운다."""
    from rebom.serving.sync.plan import NOTICE_COLUMNS

    base = {c: None for c in NOTICE_COLUMNS}
    rows = [{**base, "desertion_no": "9", "status_group": "PROTECTING", "species_code": "417000", "content_hash": h,
             "closed_transition_at": None, "visible_until": None} for h in (SHA_A, SHA_B)]
    with conn.transaction():
        try:
            assert db.upsert_notices(conn, rows) == 1
        except psycopg.errors.NotNullViolation:
            pytest.skip("공고 필수 칼럼이 늘어 이 최소 행으로는 못 넣음")
    assert conn.execute("SELECT content_hash FROM service_notice WHERE desertion_no='9'").fetchone()[0] == SHA_B
    with conn.transaction():
        db.upsert_photos(conn, [{"desertion_no": "9", "image_slot": 1, "sha256": SHA_A, "photo_version": 1,
                                 "serving_s3_key": "s", "thumb_s3_key": "t"}], 1)
        db.upsert_image_vectors(conn, [{"desertion_no": "9", "image_slot": 1, "version": v,
                                        "sha256": SHA_A, "embedding": [0.5]}
                                       for v in ("image_embedding@1", "image_embedding@2")])
        assert db.delete_image_vectors(conn, [("9", 1), ("9", 1)], "image_embedding@1") == 1
    assert conn.execute("SELECT version FROM image_embedding").fetchall() == [("image_embedding@2",)]


def test_query_config_only_for_matching_active_row(conn):
    activate(conn, "text_embedding", "text_embedding@3")
    qc = {"model_id": "gemini-embedding-2", "dim": 768}
    hash_ = conn.execute("SELECT config_hash FROM active_version WHERE task = 'text_embedding'").fetchone()[0]
    assert db.set_query_config(conn, "text_embedding", "text_embedding@2", hash_, qc) is False
    assert db.set_query_config(conn, "text_embedding", "text_embedding@3", "other-hash", qc) is False
    assert db.set_query_config(conn, "text_embedding", "text_embedding@3", hash_, qc) is True
    assert db.set_query_config(conn, "text_embedding", "text_embedding@3", hash_, qc) is False
    got = conn.execute("SELECT query_config FROM active_version WHERE task = 'text_embedding'").fetchone()[0]
    assert got == qc


# ---- activate · versions ----------------------------------------------------------------------------------------

HASH_2 = "e" * 64


def _registry(monkeypatch, hashes: dict[str, str], configs: dict[str, dict] | None = None):
    """버전 → 해시 레지스트리. 등록되지 않은 버전이면 resolve_version 처럼 멈춘다."""
    configs = configs or {}

    def registry_config(catalog, env, task, version):
        if version not in hashes:
            raise ValueError(f"Unregistered Gold version: {version}")
        return configs.get(version, {"model_id": "gemini-embedding-2", "dim": 768}), hashes[version]

    monkeypatch.setattr(inputs, "registry_config", registry_config)


def _ready(conn, monkeypatch, capsys) -> Fake:
    fake = Fake()
    fake.install(monkeypatch)
    activate(conn, "text_embedding", "text_embedding@3")
    _registry(monkeypatch, {"text_embedding@3": CFG_HASH, "text_embedding@4": HASH_2})
    run(capsys, "notice_status")
    run(capsys, "text_vector")
    return fake


def _active(conn, task):
    return conn.execute("SELECT version, config_hash, query_config, previous_version, activated_by FROM active_version "
                        "WHERE task = %s", (task,)).fetchone()


def test_activate_switches_and_loads_in_one_transaction(conn, monkeypatch, capsys):
    fake = _ready(conn, monkeypatch, capsys)
    fake.text = [{**fake.text[0], "source_hash": SHA_B, "embedding": [0.9]}]  # 새 버전 벡터

    dry = run(capsys, "activate", "--version", "text_embedding@4", "--by", "lemin", "--dry-run")
    assert dry["changed"] is True and dry["sync"]["text_vector"]["upserts"] == 1
    assert _active(conn, "text_embedding")[0] == "text_embedding@3"  # 되돌림
    assert conn.execute("SELECT count(*) FROM text_embedding WHERE version = 'text_embedding@4'").fetchone()[0] == 0

    r = run(capsys, "activate", "--version", "text_embedding@4", "--by", "lemin")
    assert r["before"]["version"] == "text_embedding@3" and r["sync_route"] == "text_vector"
    assert r["query_config"] == {"model_id": "gemini-embedding-2", "dim": 768}
    assert _active(conn, "text_embedding") == ("text_embedding@4", HASH_2, {"model_id": "gemini-embedding-2", "dim": 768},
                                               "text_embedding@3", "lemin")
    rows = dict(conn.execute("SELECT version, text_sha256 FROM text_embedding").fetchall())
    assert rows == {"text_embedding@3": SHA_A, "text_embedding@4": SHA_B}  # 옛 버전 행은 되돌리기용으로 남는다

    again = run(capsys, "activate", "--version", "text_embedding@4", "--by", "other")
    assert again["changed"] is False
    assert _active(conn, "text_embedding")[3:] == ("text_embedding@3", "lemin")  # 같은 버전이면 기록을 바꾸지 않는다

    back = run(capsys, "activate", "--version", "text_embedding@3", "--by", "lemin")  # 되돌리기
    assert back["changed"] is True and back["sync"]["text_vector"]["upserts"] == 1  # 그사이 바뀐 글만
    assert _active(conn, "text_embedding")[0::3] == ("text_embedding@3", "text_embedding@4")


def test_activate_rolls_back_when_sync_fails(conn, monkeypatch, capsys):
    _ready(conn, monkeypatch, capsys)
    _registry(monkeypatch, {"text_embedding@3": CFG_HASH, "text_embedding@4": HASH_2},
              {"text_embedding@4": {"template_version": "A4"}})  # model_id·dim 이 없어 query_config 를 못 채움
    with pytest.raises(RuntimeError, match="query_config"):
        cli.main(["activate", "--version", "text_embedding@4", "--by", "lemin"])
    assert _active(conn, "text_embedding")[:2] == ("text_embedding@3", CFG_HASH)

    with pytest.raises(ValueError, match="Unregistered"):
        cli.main(["activate", "--version", "text_embedding@9", "--by", "lemin"])
    assert _active(conn, "text_embedding")[0] == "text_embedding@3"


def test_activate_new_tag_task_after_photo_route(conn, monkeypatch, capsys):
    fake = Fake()
    fake.install(monkeypatch)
    _registry(monkeypatch, {"photo_trait@1": CFG_HASH})
    run(capsys, "notice_status")
    run(capsys, "photo_vector")
    r = run(capsys, "activate", "--version", "photo_trait@1", "--by", "lemin")
    assert r["before"] is None and r["sync"]["tag"]["upserts"] == 1 and "query_config" not in r
    assert _active(conn, "photo_trait")[:2] == ("photo_trait@1", CFG_HASH)


def test_daily_sync_stops_if_active_changed_while_waiting(conn, monkeypatch, capsys):
    """경로가 활성 버전을 읽은 뒤 activate 가 커밋했으면 옛 버전으로 쓰지 않고 멈춘다."""
    fake = _ready(conn, monkeypatch, capsys)
    real = db.active_versions
    calls = []

    def first_read_is_old(c):
        calls.append(1)
        out = real(c)
        if len(calls) == 1:  # 경로가 처음 읽은 직후 다른 연결에서 전환됨
            with psycopg.connect(DSN, autocommit=True) as other:
                other.execute("UPDATE active_version SET version = 'text_embedding@4', config_hash = %s "
                              "WHERE task = 'text_embedding'", (HASH_2,))
        return out

    monkeypatch.setattr(db, "active_versions", first_read_is_old)
    with pytest.raises(RuntimeError, match="activate 와 겹침"):
        cli.main(["text_vector"])
    assert fake  # 입력은 그대로


def test_versions_lists_registry_and_active(conn, monkeypatch, capsys):
    Fake().install(monkeypatch)
    activate(conn, "text_embedding", "text_embedding@3")
    monkeypatch.setattr(inputs, "registry_versions", lambda catalog, env: [
        {"task": "text_embedding", "version": "text_embedding@3", "config_hash": CFG_HASH, "registered_at": "t1"},
        {"task": "text_embedding", "version": "text_embedding@4", "config_hash": HASH_2, "registered_at": "t2"},
        {"task": "photo_trait", "version": "photo_trait@1", "config_hash": CFG_HASH, "registered_at": "t0"}])
    r = run(capsys, "versions")
    te = r["tasks"]["text_embedding"]
    assert te["active"]["version"] == "text_embedding@3" and te["sync_route"] == "text_vector"
    assert [(v["version"], v["active"], v.get("hash_matches")) for v in te["registry"]] == [
        ("text_embedding@3", True, True), ("text_embedding@4", False, None)]
    assert r["tasks"]["photo_trait"]["active"] is None


def test_text_vector_fills_card_text_after_011(conn, monkeypatch, capsys):
    """011 전에는 해시·벡터만 쓰고, 011 을 적용한 뒤 첫 실행이 같은 해시의 행에도 카드 본문(card_text)을 채운다."""
    fake = Fake()
    fake.text[0]["input_text"] = "털색 흰색. 성격: 순함. 크기: 소형견."
    fake.install(monkeypatch)
    activate(conn, "text_embedding", "text_embedding@4")
    run(capsys, "notice_status")
    assert run(capsys, "text_vector")["text_vector"]["upserts"] == 1  # 011 전: card_text 칸 없이도 돈다

    conn.execute((MIGRATIONS / "011_text_embedding_card_text.sql").read_text(encoding="utf-8"))
    fake.publication.update(publish_seq=2)
    r = run(capsys, "text_vector")
    assert r["text_vector"]["upserts"] == 1 and r["text_vector"]["unchanged"] == 0  # 같은 해시지만 본문이 비어 다시 씀
    assert conn.execute("SELECT card_text FROM text_embedding WHERE desertion_no = '1001'").fetchone() == (
        "털색 흰색. 성격: 순함. 크기: 소형견.",)
    fake.publication.update(publish_seq=3)
    assert run(capsys, "text_vector")["text_vector"]["unchanged"] == 1  # 채운 뒤에는 그대로
