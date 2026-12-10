"""선택 카드 (지시서 6절). 모델은 자유 문장을 만들지 않고 이 표의 ID 만 고른다. 코드가 표 밖 ID 를 버리고 최대 3개.

카드를 누르면 화면이 message 를 사용자 말로, id 를 suggestionId 로 보낸다.
needs: 카드가 뜻이 있으려면 필요한 화면 상태. focus = 왼쪽에 공고가 열려 있음, shown = 앞서 보여 준 아이가 있음.
나중에 지원제도·행사·시설 카드를 같은 표에 더한다(D 단계).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

MAX = 3
ID_MAX = 40  # ChatIn.suggestion_id 길이


@dataclass(frozen=True)
class Suggestion:
    id: str
    label: str
    message: str
    needs: Literal["focus", "shown"] | None = None
    href: str | None = None  # 있으면 화면은 message 를 보내지 않고 이 화면 주소로 간다(입양 안내 페이지 단계, 12-09)


REGISTRY: dict[str, Suggestion] = {
    s.id: s
    for s in (
        Suggestion("notice.health", "이 아이 건강 정보", "이 아이 건강 상태는 어때요?", "focus"),
        Suggestion("notice.personality", "성격", "이 아이 성격은 어때요?", "focus"),
        Suggestion("notice.shelter", "보호소 연락처", "보호소 연락처 알려 주세요", "focus"),
        Suggestion("breed.info", "품종 정보", "이 아이 품종은 어떤 특징이 있어요?", "focus"),
        Suggestion("search.similar", "비슷한 아이 더 보기", "비슷한 아이 더 보여 주세요", "shown"),
        Suggestion("search.relax", "조건 넓히기", "조건을 조금 넓혀서 찾아 주세요", "shown"),
        Suggestion("explain.why", "왜 추천됐는지", "왜 이 아이들이 추천됐어요?", "shown"),
    )
}


# 품종 답 뒤에 붙는 카드 두 가지. 품종마다 생기므로 표(REGISTRY)가 아니라 ID 에 품종 이름을 담는다.
# 누르면 api.run_turn 이 LLM 없이 바로 조건을 만들고, 화면은 그 조건을 왼쪽 목록(품종 필터 등)에 그대로 적용한다.
# - search.breed.<이름>     '같은 품종 친구들 만나기': 그 품종만
# - search.breedlike.<이름> '비슷한 친구들 보기': 닮은 믹스견이 있으면 품종 + 닮은 믹스견도 함께,
#                           없으면 그 품종의 대표 크기·기질과 비슷한 아이(품종 자료 기준)
BREED_PREFIX = "search.breed."
BREED_LIKE_PREFIX = "search.breedlike."


def breed_friends(name: str) -> Suggestion:
    return Suggestion(f"{BREED_PREFIX}{name}", f"{name} 친구들 만나기", f"{name} 친구들 보여 주세요")


REGION_PREFIX = "search.region."


def region_friends(sido: str, word: str) -> Suggestion:
    """보호 현황 뒤 '경기 강아지 만나기'(12-09). 누르면 그 시·도로 찾는 말을 보낸다."""
    return Suggestion(f"{REGION_PREFIX}{sido}", f"{sido} {word} 만나기", f"{sido}에 있는 {word} 보여 주세요")


def breed_like(name: str, with_particle: str) -> Suggestion:
    return Suggestion(f"{BREED_LIKE_PREFIX}{name}", f"{with_particle} 비슷한 친구들 보기",
                      f"{with_particle} 비슷한 친구들을 찾아 주세요")


# 품종 대화 질문 카드(12-09). 품종 답 뒤에 이어 물을 만한 것을 코드가 고른다(api.breed_topic_cards).
# 누르면 message 가 그대로 사용자 말이 되어 router 를 거친다(품종 이름이 말에 들어 있어 같은 품종으로 이어진다).
TOPIC_PREFIX = "breed.ask."
TOPIC_CARDS: dict[str, tuple[str, str]] = {  # aspect → (카드 글, 보낼 말 틀)
    "tips": ("품종 특징", "{name} 특징 알려 주세요"),  # 12-09: '알아두면 좋은 점' → 특징(외모·털·돌봄)
    "personality": ("성격은 어때요?", "{name} 성격은 어때요?"),
    "guide": ("보호소에 물어볼 질문", "{name} 입양 전에 보호소에 뭘 물어보면 좋을까요?"),
    "history": ("품종 역사·원산지", "{name} 역사와 원산지 알려 주세요"),
    "health": ("품종 건강", "{name} 건강은 어때요?"),  # 고양이(OMIA 유전 질환 기록이 있는 품종)
}


def breed_topic(aspect: str, name: str) -> Suggestion:
    label, message = TOPIC_CARDS[aspect]
    return Suggestion(f"{TOPIC_PREFIX}{aspect}.{name}"[:ID_MAX], label, message.format(name=name))


# 품종 조건으로 찾은 뒤 '비슷한 아이 더 보기'(search.similar) 대신 보이는 카드. 품종은 지금 조건에서 읽으므로 ID 는 하나다.
# 누르면 api.run_turn 이 LLM 없이 지금 조건에 '닮은 믹스견도 함께'(breed_mode similar)만 켠다. 순종을 빼지 않는다.
# '비슷한 아이'라고만 쓰면 무엇이 비슷한지(순종만? 닮은 믹스견만?) 알 수 없었다(12-08)
WITH_MIX = "search.withmix"


def with_mix(name_obj: str) -> Suggestion:
    """name_obj: 목적격 조사를 붙인 품종 이름 (예: '포메라니안을')."""
    return Suggestion(WITH_MIX, f"{name_obj} 닮은 믹스견도 함께 보기", f"{name_obj} 닮은 믹스견도 함께 보여 주세요", "shown")


def breed_of(suggestion_id: str | None) -> str | None:
    """'search.breed.말티즈' → '말티즈'. 다른 카드면 None."""
    if suggestion_id and suggestion_id.startswith(BREED_PREFIX):
        return suggestion_id[len(BREED_PREFIX):] or None
    return None


def breed_like_of(suggestion_id: str | None) -> str | None:
    """'search.breedlike.말티즈' → '말티즈'. 다른 카드면 None."""
    if suggestion_id and suggestion_id.startswith(BREED_LIKE_PREFIX):
        return suggestion_id[len(BREED_LIKE_PREFIX):] or None
    return None


# 공고에서 확인하지 못한 특성(router traits) 뒤에 붙는 카드 두 가지. 특성 구절을 ID 에 담는다(ChatIn.suggestion_id 40자 안).
# 누르면 api.run_turn 이 LLM 없이 지금 왼쪽 목록 조건에서 그 구절을 남은 문장에서 빼고(필요하면 태그를 더해) 다시 찾는다.
# - search.drop.<구절>          '그 말 빼고 찾기'
# - search.proxy.<태그>|<구절>   '비슷한 조건(사진 태그)으로 바꿔 찾기'. 태그가 그 특성을 보장한다는 뜻이 아님을 문구에 둔다
DROP_PREFIX = "search.drop."
PROXY_PREFIX = "search.proxy."


def trait_drop(trait: str) -> Suggestion | None:
    s = Suggestion(f"{DROP_PREFIX}{trait}", f"'{trait}' 빼고 찾기", f"'{trait}' 은 빼고 찾아 주세요")
    return s if len(s.id) <= ID_MAX else None


def trait_proxy(trait: str, tag: str, tag_label: str) -> Suggestion | None:
    s = Suggestion(f"{PROXY_PREFIX}{tag}|{trait}", f"{tag_label}(사진)으로 바꿔 찾기",
                   f"'{trait}' 대신 사진이 {tag_label}인 아이로 찾아 주세요")
    return s if len(s.id) <= ID_MAX else None


def drop_of(suggestion_id: str | None) -> str | None:
    """'search.drop.털이 안 날리는' → '털이 안 날리는'. 다른 카드면 None."""
    if suggestion_id and suggestion_id.startswith(DROP_PREFIX):
        return suggestion_id[len(DROP_PREFIX):].strip() or None
    return None


def proxy_of(suggestion_id: str | None) -> tuple[str, str] | None:
    """'search.proxy.fur.short|털이 안 날리는' → ('fur.short', '털이 안 날리는'). 다른 카드면 None."""
    if suggestion_id and suggestion_id.startswith(PROXY_PREFIX):
        tag, _, trait = suggestion_id[len(PROXY_PREFIX):].partition("|")
        if tag and trait.strip():
            return tag, trait.strip()
    return None


def pick(ids: Iterable[str] | None, *, focus: bool, shown: bool, empty: bool = False) -> tuple[Suggestion, ...]:
    """ids 가 None 이면(고정 문구 답) 지금 쓸 수 있는 카드를 표 순서대로 채운다.
    empty: 검색 결과가 0마리. 모델이 고르지 않아도 '조건 넓히기'를 맨 앞에 둔다."""
    ok = {"focus": focus, "shown": shown, None: True}
    pool = REGISTRY if ids is None else dict.fromkeys(i for i in ids if isinstance(i, str))
    picks = tuple(REGISTRY[i] for i in pool if i in REGISTRY and ok[REGISTRY[i].needs])
    if empty:
        picks = (REGISTRY["search.relax"], *(p for p in picks if p.id != "search.relax"))
    return picks[:MAX]
