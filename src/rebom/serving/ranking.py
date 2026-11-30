"""검색 결합 방식·임계치 (docs/search_threshold_v0.1_20261128.md 에서 질의 100개로 정한 값).

글 벡터가 있는 검색에만 쓴다(db 모드). 사진만 검색은 이번에 재지 않아 임계치 없이 사진 거리 순 그대로다.
- 글만: 질의마다 최고 글 유사도가 0.685~0.820 으로 달라 고정값 대신 '최고값 − 0.03' 위를 기본 노출로 한다.
- 글+사진: z합 0.7:0.3 으로 줄 세우고, 기준 유사도(0.7×글 + 0.3×사진) ≥ 0.75 를 기본 노출로 한다.
- 둘 다 기본 노출 바로 아래 0.03 구간을 '더보기'로 이어 붙이고, 기본 노출·더보기를 각각 500건에서 끊는다.
값을 바꾸면 보고서도 함께 고친다. 임베딩 버전이 바뀌면 유사도 분포가 달라지므로 같은 방법으로 다시 잰다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

TEXT_WEIGHT, IMAGE_WEIGHT = 0.7, 0.3
# z합의 평균·표준편차 (11-25 비교에서 잰 고정값. 후보마다 다시 재면 품종 적중률이 36.9% → 31.0% 로 떨어졌다)
Z_TEXT = (0.6662, 0.0522)
Z_IMAGE = (0.7322, 0.0605)
FUSED_THRESHOLD = 0.75  # 글+사진 기준 유사도. 72질의 기본 노출 중앙값 256건
TEXT_BELOW_TOP = 0.03  # 글만: 최고값에서 뺀 값. 28질의 기본 노출 중앙값 274건, 0건 질의 없음
MORE_BAND = 0.03  # 더보기 = 임계치 바로 아래 이 폭
MAX_MAIN = 500  # 기본 노출 상한 (진도견·믹스견처럼 비슷한 아이가 수천 마리인 경우)
MAX_MORE = 500  # 더보기 상한

Tier = Literal["main", "more"]
Mode = Literal["text", "fused"]


@dataclass(frozen=True)
class Ranked:
    no: str  # 구조번호
    tier: Tier  # main = 기본 노출, more = 더보기
    score: float  # 줄 세우는 값 (글만 = 글 유사도, 글+사진 = z합)
    base: float  # 임계치를 거는 기준 유사도
    text: float | None  # 글 유사도
    image: float | None  # 사진 유사도 (가장 닮은 칸)


def base_similarity(text: float | None, image: float | None) -> float | None:
    """기준 유사도: 있는 유사도만 가중 평균한다(사진 벡터가 없는 공고는 글 유사도만)."""
    parts = [(v, w) for v, w in ((text, TEXT_WEIGHT), (image, IMAGE_WEIGHT)) if v is not None]
    if not parts:
        return None
    return sum(v * w for v, w in parts) / sum(w for _, w in parts)


def z_sum(text: float | None, image: float | None) -> float:
    """z합 0.7:0.3. 없는 쪽은 평균(z=0)으로 본다."""
    zt = 0.0 if text is None else (text - Z_TEXT[0]) / Z_TEXT[1]
    zi = 0.0 if image is None else (image - Z_IMAGE[0]) / Z_IMAGE[1]
    return TEXT_WEIGHT * zt + IMAGE_WEIGHT * zi


def threshold(mode: Mode, top_text: float | None) -> float | None:
    """기본 노출 임계치. 글만인데 글 유사도가 하나도 없으면 None(보여 줄 것이 없음)."""
    if mode == "fused":
        return FUSED_THRESHOLD
    return None if top_text is None else top_text - TEXT_BELOW_TOP


def rank(rows: Sequence[tuple[str, float | None, float | None]], mode: Mode) -> list[Ranked]:
    """(구조번호, 글 유사도, 사진 유사도) → 기본 노출·더보기만 남겨 줄 세운 목록. 임계치 −0.03 아래는 버린다.
    rows 의 순서는 같은 점수일 때의 순서로 남는다(안정 정렬). 상한은 태그 순서를 정한 뒤 cap() 으로 건다."""
    top = max((t for _, t, _ in rows if t is not None), default=None)
    cut = threshold(mode, top)
    if cut is None:
        return []
    out: list[Ranked] = []
    for no, text, image in rows:
        if mode == "text":
            if text is None:
                continue
            base, score = text, text
        else:
            b = base_similarity(text, image)
            if b is None:
                continue
            base, score = b, z_sum(text, image)
        if base >= cut:
            out.append(Ranked(no, "main", score, base, text, image))
        elif base >= cut - MORE_BAND:
            out.append(Ranked(no, "more", score, base, text, image))
    out.sort(key=lambda r: (r.tier != "main", -r.score))
    return out


def cap(ranked: Sequence[Ranked]) -> list[Ranked]:
    """기본 노출·더보기를 각각 앞에서부터 상한까지만 (목록은 main 이 먼저인 순서여야 한다)."""
    main = [r for r in ranked if r.tier == "main"][:MAX_MAIN]
    more = [r for r in ranked if r.tier == "more"][:MAX_MORE]
    return main + more
