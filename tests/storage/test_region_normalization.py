import pytest

from rebom.storage.cleaning.region import normalize_sido


@pytest.mark.parametrize("address,expected", [
    ("강원도 춘천시", "강원특별자치도"),
    ("전라북도 전주시", "전북특별자치도"),
    ("전라남도 목포시", "전남광주통합특별시"),
    ("광주광역시 북구", "전남광주통합특별시"),
    ("충남 천안시", "충청남도"),
    ("경기도 광주시", "경기도"),
    ("경기도 수원시", "경기도"),
    ("서울특별시 강동구", "서울특별시"),
    ("강원특별자치도 춘천시", "강원특별자치도"),
    ("전북특별자치도 전주시", "전북특별자치도"),
    ("전남광주통합특별시", "전남광주통합특별시"),
    ("  전라북도   전주시  ", "전북특별자치도"),
    (None, None),
    ("", None),
    ("   ", None),
])
def test_normalize_sido(address, expected):
    assert normalize_sido(address) == expected

@pytest.mark.parametrize("address", [
    "전라도",
    "광주",
    "잘못된 주소",
    "12345",
    "미상",
])
def test_unknown_region(address):
    assert normalize_sido(address) is None