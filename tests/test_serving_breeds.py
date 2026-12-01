"""검색 API 품종 필터: /breeds 목록, /animals?breed=·with_similar=·neuter= (sample 모드). 외부 호출 없음."""
from __future__ import annotations

import json
import shutil

import pytest
from fastapi.testclient import TestClient

from rebom.common.config import DEFAULT_SAMPLE_PATH, DataMode, Settings
from rebom.serving import breeds
from rebom.serving.app import create_app
from rebom.storage.silver.transform_notice import transform_notice

ROWS = json.loads(DEFAULT_SAMPLE_PATH.read_text(encoding="utf-8"))
PROTECTED = [r for r in ROWS if r.get("processState") == "보호중"]
MIX_DOGS = [r["desertionNo"] for r in PROTECTED if r.get("upKindCd") == "417000" and r.get("kindNm") == "믹스견"]
POODLES = {r["desertionNo"] for r in ROWS if r.get("kindNm") in breeds.kind_names(("푸들",))}
MALTESE = next(r["desertionNo"] for r in PROTECTED if r.get("kindNm") == "말티즈")


@pytest.fixture()
def client(tmp_path):
    shutil.copy(DEFAULT_SAMPLE_PATH, tmp_path / DEFAULT_SAMPLE_PATH.name)
    items = [{"desertionNo": MIX_DOGS[0], "tags": ["breed.푸들"]},
             {"desertionNo": MIX_DOGS[1], "tags": ["breed.푸들", "breed.시바"]},
             {"desertionNo": MALTESE, "tags": ["breed.푸들"]}]  # 순종 공고의 품종 태그는 닮은 믹스견으로 치지 않는다
    (tmp_path / "photo_tags.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    return TestClient(create_app(Settings(data_mode=DataMode.SAMPLE, sample_path=tmp_path / DEFAULT_SAMPLE_PATH.name,
                                          _env_file=None)))


def ids(client, **params):
    body = client.get("/animals", params={"size": 100, **params})
    assert body.status_code == 200, body.text
    return {i["desertionNo"] for i in body.json()["items"]}


def test_breed_groups_kind_names():
    assert {"푸들", "토이 푸들", "미니어쳐 푸들"} <= set(breeds.kind_names(("푸들",)))
    assert breeds.kind_names(("한국 고양이",)) == ("한국 고양이",)  # 62종 밖은 원문 그대로
    assert breeds.similar_codes(("진도견",)) == ("breed.진도견",)
    assert breeds.similar_of(breeds.parse_names("푸들, 한국 고양이")) == ("푸들",)  # 사진 품종 태그는 강아지 62종만


def test_sample_mix_rule_matches_silver():
    for r in ROWS:
        assert breeds.is_mix(r.get("kindCd"), r.get("kindNm")) is transform_notice(r)["is_mix"], r["desertionNo"]


def test_breed_filter_keeps_only_that_breed(client):
    assert POODLES and ids(client, breed="푸들") == POODLES


def test_with_similar_adds_mixed_dogs_that_look_alike(client):
    assert ids(client, breed="푸들", with_similar="true") == POODLES | set(MIX_DOGS[:2])
    assert ids(client, breed="시바", with_similar="true") >= {MIX_DOGS[1]}
    assert ids(client, breed="푸들", with_similar="false") == POODLES  # 끄면 순종만
    assert ids(client, breed="한국 고양이", with_similar="true") == {
        r["desertionNo"] for r in ROWS if r.get("kindNm") == "한국 고양이"}  # 고양이는 닮은 품종 태그가 없다


def test_neuter_filter(client):
    got = ids(client, neuter="Y", state="protect")
    assert got and got == {r["desertionNo"] for r in PROTECTED if r.get("neuterYn") == "Y"}


def test_breed_catalog(client):
    dog = client.get("/breeds", params={"species": "dog"}).json()
    assert [b["name"] for b in dog["breeds"]] == list(breeds.dog_breeds()) and len(dog["breeds"]) == 62
    counts = {b["name"]: b["count"] for b in dog["breeds"]}
    assert counts["푸들"] == sum(1 for r in PROTECTED if r["desertionNo"] in POODLES)
    similar = {b["name"]: b["similarCount"] for b in dog["breeds"]}
    assert similar["푸들"] == 2 and similar["시바"] == 1  # 순종 공고의 푸들 태그는 세지 않는다
    cat = client.get("/breeds", params={"species": "cat"}).json()
    assert {b["similarCount"] for b in cat["breeds"]} == {0} and cat["breeds"][0]["count"] >= cat["breeds"][-1]["count"]
    assert {b["name"] for b in cat["breeds"]} >= {"한국 고양이"}
