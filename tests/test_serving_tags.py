"""검색 API 사진 태그: /tags 사전·추천, /animals?tags= 보조 필터(다른 태그는 빼고 태그 없는 아이는 남김, 맞는 아이 먼저). 외부 호출 없음."""
from __future__ import annotations

import json
import shutil

import pytest
from fastapi.testclient import TestClient

from rebom.common.config import DEFAULT_SAMPLE_PATH, DataMode, Settings
from rebom.serving.app import create_app

SAMPLE_TAGS = DEFAULT_SAMPLE_PATH.with_name("photo_tags.json")
PROTECTED_DOGS, PROTECTED_CATS = (
    [r["desertionNo"] for r in json.loads(DEFAULT_SAMPLE_PATH.read_text(encoding="utf-8"))
     if r.get("upKindCd") == kind and r.get("processState") == "보호중"]
    for kind in ("417000", "422400")
)


def app_with_tags(tmp_path, items):
    shutil.copy(DEFAULT_SAMPLE_PATH, tmp_path / DEFAULT_SAMPLE_PATH.name)
    (tmp_path / "photo_tags.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    return TestClient(create_app(Settings(data_mode=DataMode.SAMPLE, sample_path=tmp_path / DEFAULT_SAMPLE_PATH.name,
                                          _env_file=None)))


@pytest.fixture()
def client(tmp_path):
    a, b, c, d = PROTECTED_DOGS[:4]
    return app_with_tags(tmp_path, [
        {"desertionNo": a, "tags": ["ear.drop", "fur.fluffy"]},
        {"desertionNo": b, "tags": ["ear.semi", "fur.fluffy", "breed.진도견"]},
        {"desertionNo": c, "tags": ["ear.drop", "fur.short"]},
        {"desertionNo": d, "tags": ["eye.round"]},
    ])


def ids(client, **params):
    body = client.get("/animals", params={"size": 100, **params}).json()
    return {i["desertionNo"] for i in body["items"]}


def test_catalog_groups_detail_tags_under_categories_without_breed(client):
    body = client.get("/tags").json()
    assert [c["key"] for c in body["categories"]] == ["fur", "ear", "eye"]
    ear = next(c for c in body["categories"] if c["key"] == "ear")
    assert ear["label"] == "귀 모양"
    assert [(t["code"], t["label"], t["count"]) for t in ear["tags"]] == [
        ("ear.drop", "늘어진 귀", 2), ("ear.semi", "반쯤 선 귀", 1), ("ear.prick", "선 귀", 0)]
    codes = {t["code"] for c in body["categories"] for t in c["tags"]}
    assert not any(code.startswith("breed.") for code in codes)


def ranked(client, **params):
    """(공고번호, 단계) 를 응답 순서대로, 그리고 matched."""
    body = client.get("/animals", params={"size": 100, "state": "protect", **params}).json()
    return [(i["desertionNo"], i["tagMatch"]) for i in body["items"]], body["matched"]


def test_different_tag_is_excluded_and_untagged_stays(client):
    a, b, c, d = PROTECTED_DOGS[:4]
    rows, matched = ranked(client, tags="ear.drop")
    order = [m for _, m in rows]
    assert dict(rows)[a] == dict(rows)[c] == "all" and matched == 2
    assert dict(rows)[d] == "unknown"  # 귀 태그가 없으면 남긴다
    assert b not in dict(rows)  # 귀 태그가 다르면 뺀다 (보조 필터, 지시서 7-1)
    assert order == sorted(order, key=["all", "some", "unknown"].index)
    assert len(rows) == client.get("/animals", params={"state": "protect"}).json()["total"] - 1


def test_some_categories_match(client):
    a, b, c, d = PROTECTED_DOGS[:4]
    rows, matched = ranked(client, tags="ear.drop,eye.round")
    got = dict(rows)
    assert matched == 0
    assert got[a] == got[c] == got[d] == "some" and b not in got


def test_any_category_with_different_tag_is_excluded(client):
    a, b, c, d = PROTECTED_DOGS[:4]
    got = dict(ranked(client, tags="fur.fluffy,ear.drop")[0])
    assert c not in got and b not in got  # c 는 짧은 털, b 는 반쯤 선 귀
    assert got[a] == "all" and got[d] == "unknown"
    got = dict(ranked(client, tags="fur.fluffy,fur.short")[0])  # 같은 범주에서 둘 다 고르면 하나만 맞아도 된다
    assert {got[a], got[b], got[c]} == {"all"}


def test_untagged_and_other_species_stay_after_matches(client):
    a, _, c, _ = PROTECTED_DOGS[:4]
    body = client.get("/animals", params={"size": 100, "tags": "ear.drop"}).json()
    assert [i["desertionNo"] for i in body["items"][:2]] == sorted([a, c], key=[i["desertionNo"] for i in body["items"]].index)
    assert {i["desertionNo"] for i in body["items"][:2]} == {a, c}
    cats = {i["desertionNo"] for i in body["items"]} & set(PROTECTED_CATS)  # 탭이 없으면(보호센터 보기) 고양이도 정보 없음으로 남는다
    assert cats and {i["tagMatch"] for i in body["items"] if i["desertionNo"] in cats} == {"unknown"}


def test_without_tags_no_match_fields(client):
    body = client.get("/animals", params={"size": 3}).json()
    assert body["matched"] is None and {i["tagMatch"] for i in body["items"]} == {None}


def test_unknown_or_hidden_tag_is_rejected(client):
    for tags in ("ear.flat", "breed.진도견"):
        res = client.get("/animals", params={"tags": tags})
        assert res.status_code == 422 and tags in res.json()["detail"]


@pytest.mark.parametrize("species, tags", [("cat", "fur.fluffy"), ("dog", "cat_fur.long"), ("etc", "ear.drop")])
def test_tag_from_another_tab_is_rejected(client, species, tags):
    res = client.get("/animals", params={"species": species, "tags": tags})
    assert res.status_code == 422 and tags in res.json()["detail"]


def test_tag_of_the_tab_is_accepted(client):
    assert client.get("/animals", params={"species": "cat", "tags": "cat_fur.long,cat_eye.round"}).status_code == 200


def test_without_tag_file_search_still_works(tmp_path):
    shutil.copy(DEFAULT_SAMPLE_PATH, tmp_path / DEFAULT_SAMPLE_PATH.name)
    client = TestClient(create_app(Settings(data_mode=DataMode.SAMPLE, sample_path=tmp_path / DEFAULT_SAMPLE_PATH.name,
                                            _env_file=None)))
    assert {t["count"] for c in client.get("/tags").json()["categories"] for t in c["tags"]} == {0}
    body = client.get("/animals", params={"tags": "ear.drop"}).json()
    assert body["matched"] == 0 and body["total"] == client.get("/animals").json()["total"] > 0


def test_real_sample_tags_match_catalog_counts():
    client = TestClient(create_app(Settings(data_mode=DataMode.SAMPLE, _env_file=None)))
    items = json.loads(SAMPLE_TAGS.read_text(encoding="utf-8"))["items"]
    body = client.get("/tags").json()
    for tag in (t for c in body["categories"] for t in c["tags"]):
        expected = sum(1 for i in items if tag["code"] in i["tags"])
        assert tag["count"] == expected
        matched = client.get("/animals", params={"tags": tag["code"], "state": "protect"}).json()["matched"]
        assert matched == expected


def test_animals_carry_their_photo_tags_as_chips(client):
    a, b, _, _ = PROTECTED_DOGS[:4]
    items = {i["desertionNo"]: i for i in client.get("/animals", params={"size": 100}).json()["items"]}
    assert items[a]["photoTags"] == [{"code": "fur.fluffy", "label": "복슬복슬"}, {"code": "ear.drop", "label": "늘어진 귀"}]
    assert [t["code"] for t in items[b]["photoTags"]] == ["fur.fluffy", "ear.semi"]  # 품종 태그는 칩에 없다
    untagged = next(i for no, i in items.items() if no not in PROTECTED_DOGS[:4])
    assert untagged["photoTags"] == []
    assert client.get(f"/animals/{a}").json()["photoTags"] == items[a]["photoTags"]


def test_tag_sets_use_known_visible_codes_once():
    from rebom.serving.tags import TAG_SETS
    from rebom.tagging import tag_codes

    codes = [code for cats in TAG_SETS.values() for c in cats for code in c.codes]
    assert len(codes) == len(set(codes)), "한 코드는 한 종·한 범주에만"
    for code in codes:
        tag = tag_codes.TAGS[code]
        assert tag.searchable and tag.displayable, code


def test_tag_catalog_per_species(client):
    dog = client.get("/tags").json()
    assert dog["species"] == "dog" and dog == client.get("/tags", params={"species": "dog"}).json()
    cat = client.get("/tags", params={"species": "cat"}).json()
    assert cat["species"] == "cat" and [c["key"] for c in cat["categories"]] == ["fur", "eye"]
    assert {t["code"] for c in cat["categories"] for t in c["tags"]}.isdisjoint(
        {t["code"] for c in dog["categories"] for t in c["tags"]})
    assert client.get("/tags", params={"species": "etc"}).status_code == 422


@pytest.fixture()
def cat_client(tmp_path):
    a, b, c, _ = PROTECTED_CATS[:4]
    return app_with_tags(tmp_path, [
        {"desertionNo": a, "tags": ["cat_fur.long", "cat_eye.round"]},
        {"desertionNo": b, "tags": ["cat_fur.short", "cat_eye.almond"]},
        {"desertionNo": c, "tags": ["cat_fur.long"]},
    ])


def test_cat_catalog_has_fur_and_eye(cat_client):
    body = cat_client.get("/tags", params={"species": "cat"}).json()
    assert [(c["key"], c["label"]) for c in body["categories"]] == [("fur", "털"), ("eye", "눈매")]
    assert [(t["code"], t["label"], t["count"]) for c in body["categories"] for t in c["tags"]] == [
        ("cat_fur.long", "장모", 2), ("cat_fur.short", "단모", 1),
        ("cat_eye.round", "둥근 눈", 1), ("cat_eye.almond", "아몬드형 눈", 1)]


def test_cat_fur_conflict_is_excluded_and_untagged_cat_stays(cat_client):
    a, b, c, d = PROTECTED_CATS[:4]
    got = dict(ranked(cat_client, tags="cat_fur.long", species="cat")[0])
    assert got[a] == got[c] == "all" and got[d] == "unknown" and b not in got


def test_cat_eye_conflict_is_excluded_and_untagged_cat_stays(cat_client):
    a, b, c, d = PROTECTED_CATS[:4]
    got = dict(ranked(cat_client, tags="cat_eye.round", species="cat")[0])
    assert got[a] == "all" and got[c] == got[d] == "unknown" and b not in got
