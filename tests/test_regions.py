"""지역 표(serving/regions.py): 샘플 공고의 주소 첫 단어가 모두 시·도 하나 이상으로 읽히는지."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from rebom.serving import regions
from rebom.serving.query_rewrite import SIDO

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "data" / "sample"


def _first_words() -> set[str]:
    words = set()
    for path in SAMPLE_DIR.rglob("*.json"):
        rows = json.loads(path.read_text(encoding="utf-8"))
        for r in rows if isinstance(rows, list) else ():
            if isinstance(r, dict) and r.get("desertionNo"):
                words |= {regions.first_word(r.get(k)) for k in ("careAddr", "orgNm")}
    return words - {""}


@pytest.mark.parametrize("word", sorted(_first_words()))
def test_every_sample_first_word_maps_to_sido(word):
    assert regions.sido_of(word), f"{word} 가 serving/regions.py SIDO_WORDS 에 없습니다"


def test_rewrite_uses_same_list():
    assert SIDO is regions.SIDO and len(SIDO) == 17


def test_names_and_reverse_lookup():
    assert regions.names_of(["충남"]) == ["충청남도", "충남"]
    assert set(regions.names_of(["전북"])) == {"전라북도", "전북특별자치도", "전북"}
    assert regions.sido_of("전남광주통합특별시") == ("전남", "광주")
    assert regions.sido_of("뉴욕") == ()
    assert regions.sido_of_notice("충청남도 천안시", None) == {"충남"}
