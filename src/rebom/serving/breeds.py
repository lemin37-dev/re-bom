"""품종 필터 (2026-11-30 결정, 12-01 수정): 강아지 62종, 고양이는 공고 품종 원문. 닮은 믹스견은 함께 볼지 고른다.

- 품종 X: 공고 품종(보호소 입력 kindNm)이 X 계열인 아이. 강아지 62종은 사진 품종 후보와 같은 목록이고, 한 종이
  여러 원문을 묶는다(예: 푸들 = 푸들·토이 푸들·미니어쳐 푸들…, tagging/data/breed_candidates_3y.json 의 kindNm).
  62종에 없는 이름(고양이 품종 등)은 원문과 그대로 맞춘다.
- 닮은 믹스견도 함께(with_similar): 공고 품종이 믹스견(is_mix)이고 사진 품종 태그 breed.X(닮은 품종 강 신호,
  searchable)가 붙은 아이도 남긴다. 따로 고르는 목록은 없다. 필터 창에서는 체크로 켜고, 자연어 검색은 묻지 않고 켠다.
메인 필터라 안 맞는 아이는 결과에서 뺀다.
"""
from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources

from rebom.tagging import breed_tags, tag_codes

MIX_CODES = frozenset({"000114", "000219", "000223", "000115"})  # Silver transform_notice 의 is_mix 와 같은 규칙


def is_mix(kind_cd: str | None, kind_nm: str | None) -> bool:
    """sample 모드용. db 모드는 Silver 가 계산한 service_notice.is_mix 를 쓴다."""
    return str(kind_cd or "").strip() in MIX_CODES or "믹스" in str(kind_nm or "")


@lru_cache(maxsize=1)
def _kind_names() -> dict[str, tuple[str, ...]]:
    text = resources.files("rebom.tagging").joinpath("data/breed_candidates_3y.json").read_text(encoding="utf-8")
    return {b["name"]: tuple(b["kindNm"]) for b in json.loads(text)["breeds"]}


def dog_breeds() -> tuple[str, ...]:
    """강아지 품종 필터 목록 (62종, 3년치 공고 빈도순)."""
    return breed_tags.load_candidates()


def kind_names(breeds: tuple[str, ...]) -> tuple[str, ...]:
    """고른 품종 → 맞춰 볼 공고 품종 원문들."""
    table = _kind_names()
    return tuple(dict.fromkeys(n for b in breeds for n in table.get(b, (b,))))


def similar_codes(similar: tuple[str, ...]) -> tuple[str, ...]:
    """믹스견(유사품종)에서 고른 품종 → 사진 품종 태그 코드."""
    return tuple(tag_codes.breed_tag(b).code for b in similar)


def parse_names(text: str | None) -> tuple[str, ...]:
    """쉼표로 나눈 품종 이름."""
    return tuple(dict.fromkeys(t.strip() for t in (text or "").split(",") if t.strip()))


def similar_of(names: tuple[str, ...]) -> tuple[str, ...]:
    """닮은 믹스견을 함께 볼 품종: 고른 품종 중 사진 품종 태그가 있는 강아지 62종만."""
    return tuple(n for n in names if n in _kind_names())


def catalog(species: str, kinds: dict[str, int], similar: dict[str, int]) -> dict:
    """품종 필터 목록 (GET /breeds). 강아지는 62종(빈도순), 고양이는 보호중 공고 품종 원문(많은 순).
    count 는 그 품종인 보호중인 아이 수, similar_count 는 그 품종을 닮은 보호중 믹스견 수(고양이는 0)."""
    if species != "dog":
        ranked = sorted(kinds.items(), key=lambda x: (-x[1], x[0]))
        return {"species": species, "breeds": [{"name": n, "count": c, "similar_count": 0} for n, c in ranked]}
    return {"species": species, "breeds": [
        {"name": b, "count": sum(kinds.get(n, 0) for n in kind_names((b,))), "similar_count": similar.get(code, 0)}
        for b, code in zip(dog_breeds(), similar_codes(dog_breeds()))]}
