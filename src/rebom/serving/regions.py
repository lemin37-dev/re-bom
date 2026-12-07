"""지역(시·도) 표. 검색 화면·챗봇·질의 리라이트가 같은 17개 이름을 쓰고, 공고 주소의 첫 단어로 맞춘다.

주소 첫 단어는 시기마다 이름이 달라서(전라북도 → 전북특별자치도, 강원도 → 강원특별자치도) 한 시·도가 여러 단어를 덮는다.
전남광주통합특별시는 전남·광주 둘 다로 센다. 새 표기가 나오면 tests/test_regions.py 가 샘플로 잡는다.
"""
from __future__ import annotations

from collections.abc import Iterable

# 짧은 시·도 이름 → 그 시·도인 주소 첫 단어. 순서가 화면·챗봇 목록 순서다
SIDO_WORDS: dict[str, tuple[str, ...]] = {
    "서울": ("서울특별시", "서울"),
    "경기": ("경기도", "경기"),
    "인천": ("인천광역시", "인천"),
    "강원": ("강원도", "강원특별자치도", "강원"),
    "충북": ("충청북도", "충북"),
    "충남": ("충청남도", "충남"),
    "대전": ("대전광역시", "대전"),
    "세종": ("세종특별자치시", "세종"),
    "전북": ("전라북도", "전북특별자치도", "전북"),
    "전남": ("전라남도", "전남", "전남광주통합특별시"),
    "광주": ("광주광역시", "광주", "전남광주통합특별시"),
    "경북": ("경상북도", "경북"),
    "경남": ("경상남도", "경남"),
    "부산": ("부산광역시", "부산"),
    "대구": ("대구광역시", "대구"),
    "울산": ("울산광역시", "울산"),
    "제주": ("제주특별자치도", "제주도", "제주"),
}
SIDO: tuple[str, ...] = tuple(SIDO_WORDS)
_SIDO_OF = {w: tuple(n for n, ws in SIDO_WORDS.items() if w in ws) for ws in SIDO_WORDS.values() for w in ws}


def first_word(text: str | None) -> str:
    """'경기도 수원시' → '경기도'. 없으면 ''."""
    parts = (text or "").split()
    return parts[0] if parts else ""


def names_of(sido: Iterable[str]) -> list[str]:
    """짧은 시·도 이름들 → 그 시·도들의 주소 첫 단어 전부 (겹침 없이)."""
    return list(dict.fromkeys(w for s in sido for w in SIDO_WORDS[s]))


def sido_of(word: str | None) -> tuple[str, ...]:
    """주소 첫 단어 → 짧은 시·도 이름들. 모르는 단어는 ()."""
    return _SIDO_OF.get(word or "", ())


def sido_of_notice(care_address: str | None, org_name: str | None) -> set[str]:
    """보호소 주소·관할 기관 첫 단어가 가리키는 시·도 전부. 둘 중 하나만 맞아도 그 시·도 공고다."""
    return {*sido_of(first_word(care_address)), *sido_of(first_word(org_name))}
