"""검색 결합 방식·임계치 (v0.2, 2026-12-01 결정: docs/search_threshold_v0.2_20261201.md).

글 벡터가 있는 검색에만 쓴다(db 모드). 사진만 검색은 재지 않아 임계치 없이 사진 거리 순 그대로다.
- 글만: 질의마다 최고 점수가 달라 고정값 대신 '최고값 − 0.03' 위를 기본 노출로 한다(60질의 실측, v0.1 과 같은 값).
- 글+사진: 기준 유사도(0.4×글 + 0.6×사진, 있는 것만 가중 평균)에 '최고값 − 0.03' 을 걸고, z합 0.4:0.6 으로 줄 세운다.
  사진을 넣는 사용자는 '이 사진과 닮은 아이'를 원하므로 사진 쪽을 60% 로 둔다(72질의 실측, 품종 적중률 36.9% → 45.5%).
  v0.1 의 고정 ≥ 0.75 는 가중치를 바꾸면 노출 수가 크게 흔들려(4:6 에서 중앙값 1,040건) 상대값으로 바꿨다.
- 기본 노출이 20건 미만이면 더보기에서 기준 유사도 순으로 20건까지 채운다. 그 아래 0.03 구간이 더보기(화면은 8건씩).
- 기본 노출·더보기는 각각 500건에서 끊는다.
- 부정(질의 리라이트의 exclude: '피부병 없이' → 피부병): 글 점수 = 글 유사도 − 0.3 × (제외 말 유사도).
  임베딩 유사도는 '없이'를 읽지 못해 피부병 공고를 위로 올린다. 공고를 빼지 않고 순위만 내린다(규칙 오탐으로 사라지지 않게).
값을 바꾸면 보고서도 함께 고친다. 임베딩 버전이 바뀌면 유사도 분포가 달라지므로 같은 방법으로 다시 잰다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Mapping, Sequence

TEXT_WEIGHT, IMAGE_WEIGHT = 0.4, 0.6
# z합의 평균·표준편차 (11-25 비교에서 잰 고정값. 12-01 A3 분포로 다시 잰 값은 품종 적중률이 2~5%p 낮아 유지)
Z_TEXT = (0.6662, 0.0522)
Z_IMAGE = (0.7322, 0.0605)
TEXT_BELOW_TOP = 0.03  # 글만: 최고값에서 뺀 값. 60질의 기본 노출 중앙값 36건(A3), 성격 일치 88%
FUSED_BELOW_TOP = 0.03  # 글+사진: 기준 유사도 최고값에서 뺀 값. 72질의 기본 노출 중앙값 34건, 500 초과 0
MORE_BAND = 0.03  # 더보기 = 임계치 바로 아래 이 폭
MIN_MAIN = 20  # 기본 노출이 이보다 적으면 더보기에서 기준 유사도 순으로 채운다
MAX_MAIN = 500  # 기본 노출 상한 (진도견·믹스견처럼 비슷한 아이가 수천 마리인 경우)
MAX_MORE = 500  # 더보기 상한
NEG_ALPHA = 0.3  # 부정 처리: 글 점수에서 뺄 제외 말 유사도의 비율 (0.5 이상은 점수 분포가 크게 흔들림)

Tier = Literal["main", "more"]
Mode = Literal["text", "fused"]


@dataclass(frozen=True)
class Ranked:
    no: str  # 구조번호
    tier: Tier  # main = 기본 노출, more = 더보기
    score: float  # 줄 세우는 값 (글만 = 글 점수, 글+사진 = z합)
    base: float  # 임계치를 거는 기준 유사도
    text: float | None  # 글 점수 (부정 처리 뒤)
    image: float | None  # 사진 유사도 (가장 닮은 칸)
    filled: bool = False  # 기본 노출이 MIN_MAIN 보다 적어 더보기에서 올린 아이


def base_similarity(text: float | None, image: float | None) -> float | None:
    """기준 유사도: 있는 유사도만 가중 평균한다(사진 벡터가 없는 공고는 글 유사도만)."""
    parts = [(v, w) for v, w in ((text, TEXT_WEIGHT), (image, IMAGE_WEIGHT)) if v is not None]
    if not parts:
        return None
    return sum(v * w for v, w in parts) / sum(w for _, w in parts)


def z_sum(text: float | None, image: float | None) -> float:
    """z합 0.4:0.6. 없는 쪽은 평균(z=0)으로 본다."""
    zt = 0.0 if text is None else (text - Z_TEXT[0]) / Z_TEXT[1]
    zi = 0.0 if image is None else (image - Z_IMAGE[0]) / Z_IMAGE[1]
    return TEXT_WEIGHT * zt + IMAGE_WEIGHT * zi


def threshold(mode: Mode, top: float | None) -> float | None:
    """기본 노출 임계치 = 최고 기준 유사도 − 0.03. 점수가 하나도 없으면 None(보여 줄 것이 없음)."""
    if top is None:
        return None
    return top - (FUSED_BELOW_TOP if mode == "fused" else TEXT_BELOW_TOP)


def text_score(text: float | None, neg: float | None) -> float | None:
    """부정 처리: 글 유사도 − 0.3 × 제외 말 유사도 (제외 말이 없으면 글 유사도 그대로)."""
    if text is None or neg is None:
        return text
    return text - NEG_ALPHA * neg


def rank(rows: Sequence[tuple[str, float | None, float | None]], mode: Mode,
         neg: Mapping[str, float] | None = None) -> list[Ranked]:
    """(구조번호, 글 유사도, 사진 유사도) → 기본 노출·더보기만 남겨 줄 세운 목록. 임계치 −0.03 아래는 버린다.
    neg: 구조번호 → 제외 말 유사도 (질의에 부정이 있을 때). rows 의 순서는 같은 점수일 때의 순서로 남는다(안정 정렬).
    상한은 태그 순서를 정한 뒤 cap() 으로 건다."""
    scored = []
    for no, text, image in rows:
        t = text_score(text, (neg or {}).get(no))
        if mode == "text":
            if t is None:
                continue
            scored.append((no, t, t, t, image))
        else:
            b = base_similarity(t, image)
            if b is None:
                continue
            scored.append((no, z_sum(t, image), b, t, image))
    cut = threshold(mode, max((b for _, _, b, _, _ in scored), default=None))
    if cut is None:
        return []
    main = [Ranked(no, "main", s, b, t, i) for no, s, b, t, i in scored if b >= cut]
    more = [Ranked(no, "more", s, b, t, i) for no, s, b, t, i in scored if cut - MORE_BAND <= b < cut]
    if len(main) < MIN_MAIN:  # 더보기에서 기준 유사도 순으로 채운다
        fill = sorted(more, key=lambda r: -r.base)[:MIN_MAIN - len(main)]
        up = {r.no for r in fill}
        main += [Ranked(r.no, "main", r.score, r.base, r.text, r.image, filled=True) for r in fill]
        more = [r for r in more if r.no not in up]
    out = main + more
    out.sort(key=lambda r: (r.tier != "main", -r.score))
    return out


def cap(ranked: Sequence[Ranked]) -> list[Ranked]:
    """기본 노출·더보기를 각각 앞에서부터 상한까지만 (목록은 main 이 먼저인 순서여야 한다)."""
    main = [r for r in ranked if r.tier == "main"][:MAX_MAIN]
    more = [r for r in ranked if r.tier == "more"][:MAX_MORE]
    return main + more
