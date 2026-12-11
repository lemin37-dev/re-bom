"""지역 표(serving/regions.py): 보호소 데이터의 시·도 정규화(storage/cleaning/region.py)와 같은 16개로 읽는지."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from rebom.serving import regions
from rebom.serving.query_rewrite import SIDO
from rebom.storage.cleaning.region import VALID_SIDOS

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "data" / "sample"


def _care_addresses() -> set[str]:
    found = set()
    for path in SAMPLE_DIR.rglob("*.json"):
        rows = json.loads(path.read_text(encoding="utf-8"))
        for r in rows if isinstance(rows, list) else ():
            if isinstance(r, dict) and r.get("desertionNo") and r.get("careAddr"):
                found.add(r["careAddr"].split()[0])
    return found


@pytest.mark.parametrize("word", sorted(_care_addresses()))
def test_every_sample_care_address_reads_as_sido(word):
    assert regions.sido_of(None, word), f"{word} 를 시·도로 못 읽습니다 (storage/cleaning/region.py SIDO_ALIASES)"


def test_one_short_name_per_shelter_sido():
    assert SIDO is regions.SIDO and len(SIDO) == 16
    assert set(regions.SIDO_NAMES.values()) == VALID_SIDOS


def test_sido_of_follows_shelter_normalization():
    assert regions.sido_of(None, "충청남도 천안시") == "충남"
    assert regions.sido_of(None, "강원도 춘천시") == "강원"
    assert regions.sido_of(None, "광주광역시 북구") == "전남·광주"
    assert regions.sido_of(None, "전라남도 목포시") == "전남·광주"
    assert regions.sido_of(None, "경기도 광주시") == "경기"
    assert regions.sido_of(None, "뉴욕") is None and regions.sido_of(None, None) is None
    # Silver 가 정한 care_sido 가 주소보다 먼저다
    assert regions.sido_of("경기도", "서울특별시 강남구") == "경기"


def test_address_words_cover_old_names():
    assert set(regions.address_words(["충남"])) == {"충청남도", "충남"}
    assert set(regions.address_words(["전북"])) == {"전라북도", "전북특별자치도"}
    assert set(regions.address_words(["전남·광주"])) == {"광주광역시", "전남광주통합특별시", "전라남도"}


@pytest.mark.parametrize(("name", "short"), [
    ("강원", "강원"), ("강원도", "강원"), ("강원특별자치도", "강원"), ("전라북도", "전북"),
    ("광주", "전남·광주"), ("전남", "전남·광주"), ("광주광역시", "전남·광주"), ("충청남도", "충남"),
    ("뉴욕", None), ("", None),
])
def test_short_name_reads_short_official_and_old_names(name, short):
    assert regions.short_name(name) == short
