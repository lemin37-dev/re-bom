"""검색 API 털색 보조 필터 /animals?color= (sample 모드): 다른 털색은 빼고 털색 정보가 없는 아이는 남긴다. 외부 호출 없음."""
from __future__ import annotations

import json
import shutil

import pytest
from fastapi.testclient import TestClient

from rebom.common.config import DEFAULT_SAMPLE_PATH, DataMode, Settings
from rebom.serving.app import create_app
from rebom.storage.cleaning.color import parse_color_tags

ROWS = json.loads(DEFAULT_SAMPLE_PATH.read_text(encoding="utf-8"))


def groups(r):
    return set(parse_color_tags(r.get("colorCd"), r.get("upKindNm"))[0] or ())


@pytest.fixture()
def client(tmp_path):
    rows = [dict(r) for r in ROWS]
    rows[0]["colorCd"] = ""  # 털색 정보가 없는 아이
    path = tmp_path / DEFAULT_SAMPLE_PATH.name
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    shutil.copy(DEFAULT_SAMPLE_PATH.with_name("photo_tags.json"), tmp_path / "photo_tags.json")
    return TestClient(create_app(Settings(data_mode=DataMode.SAMPLE, sample_path=path, _env_file=None))), rows


def ids(client, **params):
    """모든 쪽을 넘겨 받은 공고번호."""
    got, page = set(), 1
    while True:
        res = client.get("/animals", params={"size": 100, "page": page, **params})
        assert res.status_code == 200, res.text
        body = res.json()
        got |= {i["desertionNo"] for i in body["items"]}
        if page * 100 >= body["total"]:
            return got
        page += 1


def test_color_keeps_matching_and_unknown(client):
    client, rows = client
    want = {r["desertionNo"] for r in rows if not groups(r) or groups(r) & {"흰색계열"}}
    got = ids(client, color="흰색계열")
    assert got == want and rows[0]["desertionNo"] in got
    assert any(groups(r) and "흰색계열" not in groups(r) for r in rows)  # 실제로 빠지는 아이가 있다


def test_several_colors_are_any_of(client):
    client, rows = client
    want = {r["desertionNo"] for r in rows if not groups(r) or groups(r) & {"검정계열", "갈색계열"}}
    assert ids(client, color="검정계열,갈색계열") == want


def test_unknown_color_is_rejected(client):
    client, _ = client
    assert client.get("/animals", params={"color": "보라"}).status_code == 422
