"""글·사진 벡터 검색. Gemini·RDS 는 부르지 않고 가짜 임베더와 가짜 연결을 쓴다."""
from __future__ import annotations

import io
import statistics
from datetime import date

import pytest

pytest.importorskip("PIL")
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from rebom.common.config import DataMode, Settings  # noqa: E402
from rebom.serving import db_repository  # noqa: E402
from rebom.serving.app import create_app  # noqa: E402
from rebom.serving.db_repository import DbRepository  # noqa: E402
from rebom.serving.repository import AnimalQuery, QueryVector, VectorSpec  # noqa: E402
from rebom.serving.tags import parse_tags  # noqa: E402

DIM = 4
NOTICE = {c: None for c in db_repository.NOTICE_FIELDS} | {
    "status_group": "PROTECTING", "species_code": "417000", "species_name": "개"}


class FakeEmbedder:
    def __init__(self, dim):
        self.dim, self.texts, self.images = dim, [], []

    def embed_texts(self, texts):
        self.texts += texts
        return [[0.1] * self.dim for _ in texts]

    def embed_image(self, data):
        self.images.append(data)
        return [0.2] * self.dim


class FakeDb:
    """SQL 을 받아 미리 정한 행을 돌려준다. 자리표시자 수와 값 수가 다르면 실패한다."""

    def __init__(self, dist, idist=None):
        self.dist = dist  # desertion_no → 거리 (None 이면 벡터 없음). 넣은 순서가 거리 순
        self.idist = idist or {}  # 글+사진 검색의 사진 거리
        self.ndist = {}  # 부정(exclude) 글 벡터와의 거리
        self.calls = []
        qc = {"model_id": "gemini-embedding-2", "dim": DIM}
        self.active = {"text_embedding": ("text_embedding@3", qc), "image_embedding": ("image_embedding@1", qc)}

    def rows(self, sql, args=()):
        assert sql.count("%s") == len(args), sql
        self.calls.append((sql, list(args)))
        if "FROM active_version" in sql:
            row = self.active.get(args[0])
            return [{"version": row[0], "query_config": row[1]}] if row else []
        if sql.startswith("WITH d AS"):
            dists = sorted(d for d in self.dist.values() if d is not None)
            nth = args[-1]
            return [{"scored": len(dists), "missing": len(self.dist) - len(dists),
                     "top": 1 - dists[0] if dists else None, "median": 1 - statistics.median(dists) if dists else None,
                     "nth": 1 - dists[nth] if len(dists) > nth else None}]
        if sql.startswith("SELECT count(*)"):
            return [{"n": len(self.dist)}]
        if "AS tdist" in sql:  # 글 벡터 검색(임계치): 필터 통과 전체의 글·사진 거리
            return [{"desertion_no": no, "tdist": d, "idist": self.idist.get(no) if "vi.dist" in sql else None,
                     "ndist": self.ndist.get(no) if "vn.dist" in sql else None} for no, d in self.dist.items()]
        if "AS dist" in sql:
            has_vec = "v.dist" in sql
            hits = [{"desertion_no": no, "dist": d if has_vec else None} for no, d in self.dist.items()]
            return hits[args[-1]:args[-1] + args[-2]] if sql.endswith("LIMIT %s OFFSET %s") else hits
        if "FROM service_notice n WHERE n.desertion_no = ANY" in sql:
            return [NOTICE | {"desertion_no": no} for no in args[0]]
        return []


@pytest.fixture()
def db():
    return FakeDb({"1001": 0.1, "1002": 0.4, "1003": None})


@pytest.fixture()
def no_fill(monkeypatch):
    """최소 20건 채우기를 끈다 (기본 노출·더보기 경계만 보는 테스트)."""
    from rebom.serving import ranking

    monkeypatch.setattr(ranking, "MIN_MAIN", 0)


@pytest.fixture()
def app(db):
    a = create_app(Settings(data_mode=DataMode.DB, db_dsn="postgresql://unused", _env_file=None),
                   embedder_factory=FakeEmbedder)
    a.state.repo._rows = db.rows
    a.state.repo._today = lambda: date(2026, 11, 25)
    return a


def _jpeg(color=(200, 50, 50), noise=True):
    img = Image.new("RGB", (64, 64), color)
    if noise:
        for x in range(0, 64, 4):
            for y in range(0, 64, 4):
                img.putpixel((x, y), ((x * 7) % 255, (y * 11) % 255, 0))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def test_text_search_embeds_query_and_ranks_by_similarity(app, db, no_fill):
    # 유사도 0.9·0.88 은 최고값 − 0.03(0.87) 위 → 기본 노출, 0.855 는 더보기(0.84~0.87), 0.8·벡터 없음은 빠짐
    db.dist = {"1005": None, "1004": 0.2, "1003": 0.145, "1002": 0.12, "1001": 0.1}
    body = TestClient(app).get("/animals", params={"text": "겁 많은 아이", "species": "dog"}).json()
    assert [i["desertionNo"] for i in body["items"]] == ["1001", "1002", "1003"]
    assert [i["similarity"] for i in body["items"]] == [0.9, 0.88, 0.855]
    assert body["total"] == 3 and body["main"] == 2
    embedder = app.state.embedder._by_dim[DIM]
    assert embedder.texts == ["task: search result | query: 겁 많은 아이"]
    sql, args = next(c for c in db.calls if "AS tdist" in c[0])
    assert "FROM text_embedding t" in sql and "NULL::float8 AS idist" in sql
    assert args[:3] == ["[0.1,0.1,0.1,0.1]", "text_embedding@3", "417000"]


def test_without_text_keeps_plain_listing(app, db):
    body = TestClient(app).get("/animals").json()
    assert all(i["similarity"] is None for i in body["items"])
    assert not any("<=>" in sql for sql, _ in db.calls)  # 벡터 거리 비교 없음 (한 줄 소개는 text_embedding.card_text 를 읽기만 함)


def test_photo_search_uses_current_photo_slots(app, db):
    r = TestClient(app).post("/animals/photo-search", params={"size": 2}, content=_jpeg(),
                             headers={"Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    assert [i["desertionNo"] for i in r.json()["items"]] == ["1001", "1002"]
    assert r.json()["main"] is None  # 사진만은 임계치 없음
    sent = app.state.embedder._by_dim[DIM].images[0]
    assert sent[:3] == b"\xff\xd8\xff"  # Gold 와 같은 JPEG 전처리
    sql, args = next(c for c in db.calls if "AS dist" in c[0])
    assert args[1] == "image_embedding@1"
    # 현재 사진 칸은 동기화가 맞춰 둔다. 검색에서 다시 조인하면 행 수 추정이 1행이 되어 nested loop 로 느려진다
    assert "service_notice_photo" not in sql and "min(e.embedding <=>" in sql


def test_photo_search_runs_off_the_event_loop(app, db):
    """사진 검색(Gemini 호출·DB 질의)은 스레드에서 돈다. 이벤트 루프에서 돌면 그동안 다른 요청이 모두 멈춘다."""
    import asyncio

    on_loop = []
    rows = db.rows

    def rows_checking_loop(sql, args=()):
        try:
            asyncio.get_running_loop()
            on_loop.append(sql)
        except RuntimeError:  # 실행 중인 이벤트 루프가 없는 스레드
            pass
        return rows(sql, args)

    app.state.repo._rows = rows_checking_loop
    r = TestClient(app).post("/animals/photo-search", content=_jpeg(), headers={"Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    assert db.calls and not on_loop


@pytest.mark.parametrize("data,msg", [(b"not an image", "사진만"), (_jpeg((255, 255, 255), noise=False), "빈 사진")])
def test_photo_search_rejects_bad_images(app, data, msg):
    r = TestClient(app).post("/animals/photo-search", content=data, headers={"Content-Type": "image/png"})
    assert r.status_code == 422 and msg in r.json()["detail"]


TEXT_VEC = QueryVector(VectorSpec("text", "text_embedding@3", "gemini-embedding-2", DIM), (0.1,) * DIM)
IMAGE_VEC = QueryVector(VectorSpec("image", "image_embedding@1", "gemini-embedding-2", DIM), (0.2,) * DIM)


def test_tags_rank_first_then_similarity(app, db):
    db.dist = {"1001": 0.1, "1002": 0.11}
    repo = app.state.repo
    repo._tags = lambda nos: {"1002": frozenset({"ear.drop"})}
    page = repo.search(AnimalQuery(tags=parse_tags("ear.drop"), vector=TEXT_VEC))
    assert [r["desertionNo"] for r in page.rows] == ["1002", "1001"]
    assert [r["_similarity"] for r in page.rows] == [0.89, 0.9]
    assert page.matched == 1 and page.main == 2


def test_more_tier_stays_after_main_even_if_tags_match(app, db, no_fill):
    # 1002 는 태그가 맞지만 더보기 구간(0.855)이라 태그가 안 맞는 기본 노출(1001) 뒤
    db.dist = {"1001": 0.1, "1002": 0.145}
    repo = app.state.repo
    repo._tags = lambda nos: {"1002": frozenset({"ear.drop"})}
    page = repo.search(AnimalQuery(tags=parse_tags("ear.drop"), vector=TEXT_VEC))
    assert [r["desertionNo"] for r in page.rows] == ["1001", "1002"] and page.main == 1


def test_text_and_photo_fuse_with_z_sum(app, db, no_fill):
    # 기준 = 0.4×글 + 0.6×사진: 1002 0.4×0.75+0.6×0.95 = 0.87 / 1001 0.4×0.80+0.6×0.85 = 0.83 / 1003 0.4×0.70+0.6×0.88 = 0.808
    # 최고 0.87 − 0.03 = 0.84 위가 기본 노출(1002), 0.81~0.84 가 더보기(1001), 1003 은 빠짐
    db.dist = {"1001": 0.20, "1002": 0.25, "1003": 0.30}
    db.idist = {"1001": 0.15, "1002": 0.05, "1003": 0.12}
    r = TestClient(app).post("/animals/photo-search", params={"text": "흰색 진도 믹스"}, content=_jpeg(),
                             headers={"Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["desertionNo"] for i in body["items"]] == ["1002", "1001"]
    assert [i["similarity"] for i in body["items"]] == [0.87, 0.83]
    assert body["main"] == 1 and body["total"] == 2
    sql, args = next(c for c in db.calls if "AS tdist" in c[0])
    assert "vi.dist AS idist" in sql and args[1] == "text_embedding@3" and args[3] == "image_embedding@1"


def test_no_active_version_is_503(app, db):
    db.active = {}
    r = TestClient(app).get("/animals", params={"text": "온순한 아이"})
    assert r.status_code == 503 and "활성 버전" in r.json()["detail"]


def test_embedding_failure_is_503_without_details(app):
    class Broken(FakeEmbedder):
        def embed_texts(self, texts):
            raise RuntimeError("secret detail")

    app.state.embedder._by_dim[DIM] = Broken(DIM)
    r = TestClient(app).get("/animals", params={"text": "온순한 아이"})
    assert r.status_code == 503 and "secret" not in r.text


def test_sample_mode_text_falls_back_to_word_match():
    client = TestClient(create_app(Settings(data_mode=DataMode.SAMPLE, _env_file=None), embedder_factory=FakeEmbedder))
    by_text = client.get("/animals", params={"text": "온순"}).json()
    assert by_text == client.get("/animals", params={"q": "온순"}).json()


def test_closed_notices_get_no_vector_rank(app, db):
    TestClient(app).get("/animals", params={"text": "온순한 아이"})
    sql = next(sql for sql, _ in db.calls if "AS tdist" in sql)
    assert "ON vt.desertion_no = n.desertion_no AND n.status_group = 'PROTECTING'" in sql


@pytest.mark.parametrize("species, code", [("cat", "422400"), ("dog", "417000")])
def test_text_and_photo_distances_only_cover_the_tab_species(app, db, species, code):
    TestClient(app).post("/animals/photo-search", params={"text": "순한 아이", "species": species, "exclude": "입질"},
                         content=_jpeg(), headers={"Content-Type": "image/png"})
    sql, args = next(c for c in db.calls if "AS tdist" in c[0])
    for kind in ("text_embedding t", "image_embedding e"):  # 글·사진·부정 벡터 모두 탭 축종 보호중 공고하고만 거리를 잰다
        assert kind in sql
    assert sql.count("WHERE t.version = %s AND s.species_code = %s") == 2  # 글 + 부정(exclude)
    assert sql.count("WHERE e.version = %s AND s.species_code = %s") == 1
    assert args.count(code) == 4  # 벡터 3개 + 바깥 필터


def test_photo_only_distance_covers_the_tab_species(app, db):
    TestClient(app).post("/animals/photo-search", params={"species": "cat"}, content=_jpeg(),
                         headers={"Content-Type": "image/png"})
    sql, args = next(c for c in db.calls if "AS dist" in c[0])
    assert "WHERE e.version = %s AND s.species_code = %s" in sql and args[1:3] == ["image_embedding@1", "422400"]


def test_without_tab_distance_still_skips_closed_notices(app, db):
    TestClient(app).get("/animals", params={"text": "온순한 아이"})
    sql = next(sql for sql, _ in db.calls if "AS tdist" in sql)
    assert "s.status_group = 'PROTECTING'" in sql and "s.species_code" not in sql


def test_missing_query_config_asks_a_human(app, db):
    db.active["text_embedding"] = ("text_embedding@3", None)
    r = TestClient(app).get("/animals", params={"text": "온순한 아이"})
    assert r.status_code == 503
    assert "python -m rebom.serving.sync text_vector" in r.json()["detail"]


def test_other_model_is_not_embedded(app, db):
    db.active["text_embedding"] = ("text_embedding@9", {"model_id": "other-model", "dim": DIM})
    r = TestClient(app).get("/animals", params={"text": "온순한 아이"})
    assert r.status_code == 503 and "other-model" in r.json()["detail"]
    assert app.state.embedder._by_dim == {}


def test_unreadable_key_asks_a_human(db):
    def no_key(dim):
        raise RuntimeError("Secrets Manager rebom/embed/prod/gemini_api_key 를 읽지 못했습니다: AccessDenied")

    app = create_app(Settings(data_mode=DataMode.DB, db_dsn="postgresql://unused", _env_file=None), embedder_factory=no_key)
    app.state.repo._rows = db.rows
    r = TestClient(app).get("/animals", params={"text": "온순한 아이"})
    assert r.status_code == 503 and "사람에게" in r.json()["detail"]


def test_livez_does_not_touch_db(app, db):
    assert TestClient(app).get("/livez").json() == {"status": "ok"}
    assert db.calls == []


def test_query_config_comes_from_registry_model_and_dim():
    from rebom.serving.sync.plan import query_config

    assert query_config({"model_id": "gemini-embedding-2", "dim": 768, "template_version": "A2"}) == \
        {"model_id": "gemini-embedding-2", "dim": 768}
    assert query_config({"model_id": "gemini-embedding-2"}) is None


def test_repository_without_vector_query_has_no_join():
    repo = DbRepository(lambda: None)
    db = FakeDb({"1001": None})
    repo._rows = db.rows
    repo.search(AnimalQuery())
    assert all("LEFT JOIN" not in sql for sql, _ in db.calls)


def test_fewer_than_twenty_main_are_filled_from_more(app, db):
    """기본 노출이 20건 미만이면 더보기에서 기준 유사도 순으로 채워 main 에 센다."""
    db.dist = {"1001": 0.1, "1002": 0.12, "1003": 0.145, "1004": 0.2}  # 0.9·0.88 기본, 0.855 더보기, 0.8 빠짐
    body = TestClient(app).get("/animals", params={"text": "겁 많은 아이"}).json()
    assert [i["desertionNo"] for i in body["items"]] == ["1001", "1002", "1003"] and body["main"] == 3


def test_exclude_embeds_terms_and_lowers_matching_notices(app, db, no_fill):
    """부정: exclude 말을 글로 임베딩해 그 유사도의 0.3 배를 글 점수에서 뺀다. 공고는 빼지 않고 순위만 내린다."""
    db.dist = {"1001": 0.10, "1002": 0.12}  # 글 유사도 0.90 · 0.88
    db.ndist = {"1001": 0.70, "1002": 0.90}  # '피부병' 유사도 0.30 · 0.10 → 점수 0.81 · 0.85
    r = TestClient(app).get("/animals", params={"text": "털이 깨끗한", "exclude": "피부병, 질병"})
    body = r.json()
    assert [i["desertionNo"] for i in body["items"]] == ["1002", "1001"] and body["main"] == 1  # 1001 은 더보기로 내려감
    assert app.state.embedder._by_dim[DIM].texts == ["task: search result | query: 털이 깨끗한",
                                                      "task: search result | query: 피부병 질병"]
    sql, args = next(c for c in db.calls if "AS tdist" in c[0])
    assert "vn.dist AS ndist" in sql and args.count("text_embedding@3") == 2


def test_offset_starts_page_at_that_position(app, db, no_fill):
    """첫 화면 20건 뒤 8건씩: offset 을 주면 page 대신 그 위치부터 size 만큼."""
    db.dist = {"1001": 0.10, "1002": 0.11, "1003": 0.12}
    body = TestClient(app).get("/animals", params={"text": "겁 많은 아이", "offset": 1, "size": 1}).json()
    assert [i["desertionNo"] for i in body["items"]] == ["1002"]


# ---- 질의 벡터 캐시 (query_embed.QueryCache) ---------------------------------------------------------------------

def test_load_more_and_sort_reuse_text_vector(app, db):
    """'더 만나기'(offset)·정렬 변경은 같은 문장을 다시 보낸다. 문장·제외어 임베딩은 처음 한 번만 부른다."""
    c = TestClient(app)
    params = {"text": "겁 많은 아이", "exclude": "피부병"}
    c.get("/animals", params=params)
    c.get("/animals", params={**params, "offset": 1, "size": 1})
    c.get("/animals", params={**params, "sort": "notice_end"})
    assert app.state.embedder._by_dim[DIM].texts == ["task: search result | query: 겁 많은 아이",
                                                      "task: search result | query: 피부병"]
    assert app.state.embedder.cache.hits == 4


def test_load_more_reuses_photo_vector(app, db):
    c, photo = TestClient(app), _jpeg()
    for params in ({"size": 2}, {"offset": 2, "size": 1}):
        r = c.post("/animals/photo-search", params=params, content=photo, headers={"Content-Type": "image/png"})
        assert r.status_code == 200, r.text
    assert len(app.state.embedder._by_dim[DIM].images) == 1
    other = c.post("/animals/photo-search", content=_jpeg((10, 200, 10)), headers={"Content-Type": "image/png"})
    assert other.status_code == 200 and len(app.state.embedder._by_dim[DIM].images) == 2  # 다른 사진은 새로


def test_new_active_version_does_not_reuse_old_vector(app, db):
    """활성 버전을 바꾸면 키가 달라져 다시 임베딩한다(옛 버전 공간의 벡터로 새 버전과 비교하지 않는다)."""
    c = TestClient(app)
    c.get("/animals", params={"text": "겁 많은 아이"})
    db.active["text_embedding"] = ("text_embedding@4", db.active["text_embedding"][1])
    c.get("/animals", params={"text": "겁 많은 아이"})
    assert len(app.state.embedder._by_dim[DIM].texts) == 2


def test_failed_embedding_is_not_cached():
    from rebom.serving.query_embed import QueryEmbedder

    class Flaky(FakeEmbedder):
        fail = True

        def embed_texts(self, texts):
            if Flaky.fail:
                raise RuntimeError("timeout")
            return super().embed_texts(texts)

    q = QueryEmbedder(Flaky)
    spec = VectorSpec("text", "text_embedding@3", "gemini-embedding-2", DIM)
    with pytest.raises(RuntimeError):
        q.text(spec, "겁 많은 아이")
    Flaky.fail = False
    assert q.text(spec, "겁 많은 아이").values == (0.1,) * DIM
    assert len(q.cache) == 1


def test_cache_keeps_most_recent():
    from rebom.serving.query_embed import QueryCache

    cache, made = QueryCache(size=2), []

    def make(name):
        def f():
            made.append(name)
            return name
        return f

    for key in ("a", "b", "a", "c", "b"):  # c 가 들어올 때 가장 오래 안 쓴 b 가 빠진다
        cache.get_or_make(key, make(key))
    assert made == ["a", "b", "c", "b"] and len(cache) == 2
