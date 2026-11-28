"""로컬 검색 실험실(serving/lab.py) 테스트. 외부 호출 없이 순수 함수와 켜짐 조건만 본다."""
from __future__ import annotations

from fastapi.testclient import TestClient

from rebom.common.config import DataMode, Settings
from rebom.serving import lab
from rebom.serving.app import create_app
from rebom.serving.repository import QueryVector, VectorSpec
from rebom.serving.tags import parse_tags


def test_query_terms_drops_endings_and_common_words():
    assert lab.query_terms("겁이 많지만 사람을 좋아하는 소심한 아이") == ["겁", "많", "사람", "좋아", "소심"]
    assert lab.query_terms(None) == []


def test_text_evidence_picks_phrases_with_most_hits():
    raw = {"specialMark": "사람을 잘 따르나 겁이 많음. 소심해요", "colorCd": "흰색"}
    ev = lab.text_evidence(raw, lab.query_terms("겁이 많지만 사람을 좋아하는 소심한 아이"))
    assert ev[0] == {"field": "특징", "phrase": "사람을 잘 따르나 겁이 많음", "hits": ["겁", "많", "사람"]}
    assert ev[1]["hits"] == ["소심"]  # 세 글자 말은 어간 두 글자로도 맞음
    assert lab.text_evidence({"specialMark": "활발함"}, ["겁"]) == []


def test_tag_evidence_reports_each_category():
    groups = parse_tags("ear.drop,fur.fluffy")
    ev = {e["category"]: e["result"] for e in lab.tag_evidence(frozenset({"ear.drop"}), groups)}
    assert ev == {"털": "없음", "귀 모양": "맞음"}
    ev = {e["category"]: e for e in lab.tag_evidence(frozenset({"ear.prick"}), groups)}
    assert ev["귀 모양"]["result"] == "다름" and ev["귀 모양"]["have"]


def test_score_rows_converts_distance_and_drops_opposite_fur():
    nos = ["1", "2", "3"]
    rows = lab.score_rows({"1": 0.2, "2": 0.4}, {"1": (0.1, 2)}, nos,
                          {"3": frozenset({"fur.short"})}, parse_tags("fur.fluffy"))
    assert rows == [["1", 0.8, 0.9, 2, "unknown"], ["2", 0.6, None, None, "unknown"]]  # 3 은 털이 반대라 뺌
    assert lab.score_rows({}, {}, ["1"], {}, ()) == [["1", None, None, None, None]]


def test_vector_cache_reuses_same_query():
    calls = []
    spec = VectorSpec("text", "text_embedding@3", "m", 2)

    def make():
        calls.append(1)
        return QueryVector(spec, (0.1, 0.2))

    cache = lab.VectorCache(size=2)
    a = cache.get("text", "v", "겁 많은", make)
    assert cache.get("text", "v", "겁 많은", make) is a and len(calls) == 1
    cache.get("text", "v", "다른 글", make)
    cache.get("text", "v", "또 다른 글", make)
    cache.get("text", "v", "겁 많은", make)  # 크기 2 라 밀려났다가 다시 만듦
    assert len(calls) == 4


def test_lab_is_off_by_default_and_in_sample_mode():
    off = TestClient(create_app(Settings(data_mode=DataMode.SAMPLE, _env_file=None)))
    assert off.post("/lab/scores").status_code in (404, 405)
    sample_on = TestClient(create_app(Settings(data_mode=DataMode.SAMPLE, search_lab=True, _env_file=None)))
    assert sample_on.post("/lab/scores").status_code in (404, 405)  # db 모드에서만 붙는다
