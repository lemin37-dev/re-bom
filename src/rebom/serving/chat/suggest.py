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


@dataclass(frozen=True)
class Suggestion:
    id: str
    label: str
    message: str
    needs: Literal["focus", "shown"] | None = None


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


def breed_like(name: str, with_particle: str) -> Suggestion:
    return Suggestion(f"{BREED_LIKE_PREFIX}{name}", f"{with_particle} 비슷한 친구들 보기",
                      f"{with_particle} 비슷한 친구들을 찾아 주세요")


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


def pick(ids: Iterable[str] | None, *, focus: bool, shown: bool, empty: bool = False) -> tuple[Suggestion, ...]:
    """ids 가 None 이면(고정 문구 답) 지금 쓸 수 있는 카드를 표 순서대로 채운다.
    empty: 검색 결과가 0마리. 모델이 고르지 않아도 '조건 넓히기'를 맨 앞에 둔다."""
    ok = {"focus": focus, "shown": shown, None: True}
    pool = REGISTRY if ids is None else dict.fromkeys(i for i in ids if isinstance(i, str))
    picks = tuple(REGISTRY[i] for i in pool if i in REGISTRY and ok[REGISTRY[i].needs])
    if empty:
        picks = (REGISTRY["search.relax"], *(p for p in picks if p.id != "search.relax"))
    return picks[:MAX]
