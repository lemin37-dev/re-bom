"""보호 현황 질문(stats, 12-09): 지금 보호 중인 아이의 품종·지역별 수.

숫자는 코드가 RDS 보호중 공고 집계(검색 화면의 품종·지역 필터와 같은 `breed_counts`·`region_counts`)에서 넣고,
모델은 근거의 숫자를 옮기기만 한다(answer.outside_numbers 가 근거에 없는 숫자를 쓴 문장을 버린다).
- 강아지 품종: 필터의 62종으로 묶은 수(푸들 = 푸들·토이 푸들…). 믹스견은 따로 세고, 사진으로 닮은 품종을 본 수를 덧붙인다.
- 고양이 품종: 보호소가 적은 품종 이름 그대로(한국 고양이·믹스묘 포함).
- 지역: 보호소 위치의 시·도(GET /regions 와 같은 16개).
"""
from __future__ import annotations

import re

from rebom.serving import breeds, regions
from rebom.serving.chat import breed_info, cat_breed_info, suggest

LABEL = "보호 현황"
TOP_BREEDS, TOP_LIKE, TOP_REGIONS = 6, 4, 3

CAT_WORDS = re.compile(r"고양이|냥이|냥|묘|캣")
DOG_WORDS = re.compile(r"강아지|댕댕|멍멍|견")
REGION_WORDS = re.compile(r"지역|어디|어느 ?(곳|쪽|동네|도시|지방)|시도|시·도|동네|도시|지방|전국")
BREED_WORDS = re.compile(r"품종|종류|견종|묘종")
NAMED_SIDO = re.compile("|".join(sorted({*regions.SIDO_NAMES, "전남", "광주"}, key=len, reverse=True)))


def species_of(message: str, tab: str | None, kept: str | None) -> str:
    """물은 종: 말에 고양이·강아지가 있으면 그것, 없으면 지금 탭, 그다음 이어 온 검색 조건의 종(없으면 강아지)."""
    if CAT_WORDS.search(message):
        return "cat"
    if DOG_WORDS.search(message):
        return "dog"
    return tab or kept or "dog"


def aspects_of(message: str) -> tuple[str, ...]:
    """물은 것: breeds(품종)·regions(지역). 둘 다 말하지 않았으면('몇 마리 있어?') 둘 다."""
    out = tuple(a for a, words in (("breeds", BREED_WORDS), ("regions", REGION_WORDS)) if words.search(message))
    if not out and NAMED_SIDO.search(message):
        return ("regions",)
    return out or ("breeds", "regions")


def named_sido(message: str) -> str | None:
    m = NAMED_SIDO.search(message)
    return regions.short_name(m.group(0)) if m else None


def _n(count: int) -> str:
    return f"{count:,}마리"


def _ranked(counts: dict[str, int]) -> list[tuple[str, int]]:
    return sorted(((k, v) for k, v in counts.items() if v > 0), key=lambda x: (-x[1], x[0]))


def dog_breeds(kinds: dict[str, int], similar: dict[str, int]) -> tuple[list[tuple[str, int]], int, list[tuple[str, int]]]:
    """공고 품종 원문 수 → (62종 많은 순, 믹스견 수, 닮은 품종 많은 순)."""
    names = breeds.dog_breeds()
    grouped = {b: sum(kinds.get(n, 0) for n in breeds.kind_names((b,))) for b in names}
    mix = sum(v for k, v in kinds.items() if breeds.is_mix(None, k))
    like = {b: similar.get(code, 0) for b, code in zip(names, breeds.similar_codes(names))}
    return _ranked(grouped), mix, _ranked(like)


def evidence(repo, species: str, message: str) -> dict[str, str]:
    """근거 ID → 값. 값의 숫자는 모두 RDS 집계 그대로."""
    word = "고양이" if species == "cat" else "강아지"
    kinds, similar = repo.breed_counts(species)
    by_region = repo.region_counts(species)
    aspects = aspects_of(message)
    ev = {"stats.total": f"지금 Re:봄에서 보호 중인 {word}: {_n(sum(kinds.values()))}"}
    if "breeds" in aspects:
        if species == "dog":
            ranked, mix, like = dog_breeds(kinds, similar)
            pure = sum(v for k, v in kinds.items() if not breeds.is_mix(None, k))
            if ranked:
                ev["stats.breeds"] = ("보호소가 적은 품종 많은 순: " + ", ".join(f"{b} {_n(c)}" for b, c in ranked[:TOP_BREEDS])
                                      + f" (품종이 적힌 아이 {_n(pure)}, 필터 62종 중 {len(ranked)}종이 있음)")
            if mix:
                ev["stats.mix"] = f"믹스견(품종을 하나로 적지 않은 아이): {_n(mix)}"
            if like:
                ev["stats.mix_like"] = ("믹스견 중 사진으로 닮은 품종을 본 아이 많은 순: "
                                        + ", ".join(f"{b} 닮은 아이 {_n(c)}" for b, c in like[:TOP_LIKE]))
        else:
            ranked = _ranked(kinds)
            if ranked:
                ev["stats.breeds"] = ("보호소가 적은 품종 많은 순: " + ", ".join(f"{b} {_n(c)}" for b, c in ranked[:TOP_BREEDS])
                                      + f" (품종 이름 {len(ranked)}가지)")
        ev["stats.breed_scope"] = "품종은 보호소가 공고에 적은 이름 기준이라 실제와 다를 수 있어요. 품종 숫자는 전국 기준이에요."
    if "regions" in aspects:
        ranked = _ranked(by_region)
        if ranked:
            ev["stats.regions"] = ("시·도 많은 순: " + ", ".join(f"{r} {_n(c)}" for r, c in ranked[:TOP_REGIONS])
                                   + " / 적은 순: " + ", ".join(f"{r} {_n(c)}" for r, c in ranked[::-1][:2]))
        if (sido := named_sido(message)) is not None:
            ev["stats.region_named"] = f"{sido}: {_n(by_region.get(sido, 0))}"
        ev["stats.region_scope"] = "시·도는 보호소가 있는 곳 기준이에요."
    ev["stats.scope"] = "보호 중인 공고를 하루 한 번 새로 세서 숫자가 조금씩 바뀌어요."
    return ev


def cards(repo, species: str, message: str) -> tuple[suggest.Suggestion, ...]:
    """보호 현황 뒤 카드: 많은 품종 친구들 만나기 2개, 지역을 물었으면 그 지역(없으면 가장 많은 지역) 아이 보기."""
    word = "고양이" if species == "cat" else "강아지"
    aspects = aspects_of(message)
    out: list[suggest.Suggestion] = []
    if "breeds" in aspects:
        kinds, similar = repo.breed_counts(species)
        ranked = dog_breeds(kinds, similar)[0] if species == "dog" else _ranked(kinds)
        resolve = breed_info.resolve if species == "dog" else cat_breed_info.resolve
        # 카드는 '친구들 만나기'가 찾을 수 있는 품종만(강아지 62종, 고양이 품종 자료가 있는 이름). 믹스·품종 미기재는 빼고,
        # 한국 고양이는 가장 많은 아이들이라 남긴다
        names = [n for b, _ in ranked if not breeds.is_mix(None, b) and (n := resolve(b)) and n != "품종 미기재"]
        out += [suggest.breed_friends(n) for n in dict.fromkeys(names[:2])]
    if "regions" in aspects:
        sido = named_sido(message) or next(iter(_ranked(repo.region_counts(species))), (None,))[0]
        if sido:
            out.append(suggest.region_friends(sido, word))
    return tuple(out)
