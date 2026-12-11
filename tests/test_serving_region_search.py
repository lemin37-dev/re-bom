from datetime import date

import pytest

from rebom.serving.repository import AnimalQuery, _matches
from rebom.serving.db_repository import where


@pytest.mark.parametrize("token", [
    "강원",
    "강원도",
    "강원특별자치도",
])
@pytest.mark.parametrize("address", [
    "강원도 춘천시",
    "강원특별자치도 원주시",
])
def test_gangwon_search(token, address):
    query = AnimalQuery(regions=(token,))

    assert _matches({"careAddr": address}, query, date.today())
    assert not _matches({"careAddr": "경기도 수원시"}, query, date.today())


@pytest.mark.parametrize("token", [
    "전북",
    "전라북도",
    "전북특별자치도",
])
@pytest.mark.parametrize("address", [
    "전라북도 전주시",
    "전북특별자치도 익산시",
])
def test_jeonbuk_search(token, address):
    query = AnimalQuery(regions=(token,))

    assert _matches({"careAddr": address}, query, date.today())
    assert not _matches({"careAddr": "경기도 수원시"}, query, date.today())


@pytest.mark.parametrize("tokens", [
    ("강원", "강원도", "강원특별자치도"),
    ("전북", "전라북도", "전북특별자치도"),
])
def test_db_region_aliases_use_same_conditions(tokens):
    conditions = [
        where(AnimalQuery(regions=(token,)), date.today())
        for token in tokens
    ]

    assert all(condition == conditions[0] for condition in conditions)


def test_other_region_search_unchanged():
    query = AnimalQuery(regions=("경기",))

    assert _matches({"careAddr": "경기도 수원시"}, query, date.today())
    assert not _matches({"careAddr": "강원도 춘천시"}, query, date.today())


def test_multiple_regions():
    query = AnimalQuery(regions=("강원도", "전라북도"))

    assert _matches({"careAddr": "강원특별자치도 춘천시"}, query, date.today())
    assert _matches({"careAddr": "전북특별자치도 전주시"}, query, date.today())
    assert not _matches({"careAddr": "경기도 수원시"}, query, date.today())


def test_db_region_reads_care_sido_column_when_present():
    # care_sido 칸(014)이 있으면 행마다 to_jsonb 를 만들지 않고 칸을 바로 읽는다(12-10, 시·도 목록이 0.6~0.8초 걸리던 문제)
    query = AnimalQuery(regions=("경기",))
    fast, fast_args = where(query, date.today(), care_sido=True)
    slow, slow_args = where(query, date.today())
    assert "n.care_sido" in fast and "to_jsonb" not in fast
    assert "to_jsonb(n)->>'care_sido'" in slow
    assert fast_args == slow_args
