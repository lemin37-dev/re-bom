"""로컬 검색 품질 실험실 (REBOM_SEARCH_LAB=1, db 모드에서만). 서비스 화면에는 쓰지 않는다.

글·사진 검색의 결합 방식(RRF, z합 0.7:0.3, 0.8:0.2)과 유사도 임계치를 정하려고, 후보 전체의 점수와 근거를 보여 준다.
- /lab/scores: 필터(서비스 검색과 같음)를 통과한 보호중 공고마다 글 유사도·사진 유사도(가장 닮은 칸)·태그 단계.
  순위·결합·임계치는 화면이 계산한다(버튼을 바꿀 때 다시 부르지 않게).
- /lab/notices: 화면에 보이는 공고의 내용과 근거 문장(질의와 겹치는 공고 글 조각, 태그, 닮은 사진 칸).
근거 문장은 규칙으로 만든다(추가 임베딩·LLM 호출 없음). 글 유사도는 카드 전체를 본 값이라 근거는 '어디가 겹치는지'의 참고다.
질의 벡터는 같은 글·사진이면 프로세스 안에서 다시 쓴다(버튼 비교 중 Gemini 비용이 다시 들지 않게).
"""
from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from typing import Any, Callable, Sequence

from rebom.serving.repository import QueryVector
from rebom.serving.tags import TagGroups, _CATEGORY_OF, tag_match
from rebom.tagging import tag_codes

# 11-25 비교(fusion_rrf_zsum_v0.1_20261125.md 4.1)의 고정 평균·표준편차. 화면은 후보 기준 값도 함께 보여 준다
Z_FIXED = {"text": {"mean": 0.6662, "std": 0.0522}, "image": {"mean": 0.7322, "std": 0.0605}}

# 근거로 보는 공고 칸 (이름, raw 키)
EVIDENCE_FIELDS = (("특징", "specialMark"), ("사회성", "sfeSoci"), ("건강", "sfeHealth"), ("품종", "kindFullNm"),
                   ("털색", "colorCd"), ("발견 장소", "happenPlace"))
# 질의에서 뺄 말 (뜻이 없는 끝말·흔한 말)
_STOP = {"아이", "친구", "강아지", "고양이", "있는", "없는", "같은", "그리고", "하지만", "정도", "조금", "많이"}
_ENDINGS = ("이에요", "예요", "해요", "하는", "하고", "했던", "에게", "에서", "으로", "이고", "지만", "처럼", "이랑",
            "랑", "을", "를", "이", "가", "은", "는", "고", "한", "의", "도", "로", "와", "과", "에")


class VectorCache:
    """(종류, 버전, 질의 해시) → 질의 벡터. 오래된 것부터 버린다."""

    def __init__(self, size: int = 64):
        self._size = size
        self._items: OrderedDict[tuple[str, str, str], QueryVector] = OrderedDict()

    def get(self, kind: str, version: str, data: str | bytes, make: Callable[[], QueryVector]) -> QueryVector:
        raw = data.encode("utf-8") if isinstance(data, str) else data
        key = (kind, version, hashlib.sha256(raw).hexdigest())
        if key in self._items:
            self._items.move_to_end(key)
            return self._items[key]
        vec = make()
        self._items[key] = vec
        while len(self._items) > self._size:
            self._items.popitem(last=False)
        return vec


def query_terms(text: str | None) -> list[str]:
    """질의 → 비교할 말 (끝말을 떼고 두 글자 이상). '겁이 많지만 사람을 좋아하는' → ['겁', '많지만'→'많', ...]"""
    out: list[str] = []
    for w in re.findall(r"[0-9A-Za-z가-힣]+", text or ""):
        if w in _STOP:
            continue
        for e in _ENDINGS:
            if len(w) > len(e) and w.endswith(e):
                w = w[: -len(e)]
                break
        if w and w not in _STOP and w not in out:
            out.append(w)
    return out


def _stem_hit(term: str, phrase: str) -> bool:
    """말이 조각에 들어 있는지. 세 글자 이상이면 앞 두 글자(어간)만 맞아도 맞음으로 본다('소심한'·'소심해')."""
    if term in phrase:
        return True
    return len(term) >= 3 and term[:2] in phrase


def _phrases(text: str) -> list[str]:
    parts = re.split(r"[.,·/!?\n]|\s{2,}", text)
    return [p.strip() for p in parts if len(p.strip()) >= 2]


def text_evidence(raw: dict[str, Any], terms: Sequence[str], limit: int = 3) -> list[dict[str, Any]]:
    """질의 말이 가장 많이 겹치는 공고 글 조각. [{field, phrase, hits}] 겹침 많은 순."""
    found = []
    for label, key in EVIDENCE_FIELDS:
        for p in _phrases(str(raw.get(key) or "")):
            hits = [t for t in terms if _stem_hit(t, p)]
            if hits:
                found.append({"field": label, "phrase": p[:80], "hits": hits})
    found.sort(key=lambda x: -len(x["hits"]))
    return found[:limit]


def tag_evidence(have: frozenset[str], groups: TagGroups) -> list[dict[str, Any]]:
    """고른 범주마다 이 아이의 태그가 맞는지. [{category, wanted, have, result}] result: 맞음·다름·없음."""
    out = []
    for group in groups:
        cat = _CATEGORY_OF[next(iter(group))]
        mine = sorted(t for t in have if _CATEGORY_OF.get(t) is cat)
        result = "맞음" if set(mine) & group else ("다름" if mine else "없음")
        out.append({"category": cat.label, "wanted": [tag_codes.TAGS[c].label for c in sorted(group)],
                    "have": [tag_codes.TAGS[c].label for c in mine], "result": result})
    return out


def score_rows(text_dist: dict[str, float], image_hits: dict[str, tuple[float, int]], nos: Sequence[str],
               tags: dict[str, frozenset[str]], groups: TagGroups) -> list[list[Any]]:
    """[공고번호, 글 유사도|None, 사진 유사도|None, 닮은 사진 칸|None, 태그 단계|None]. 털이 반대인 아이(서비스와 같음)는 뺀다."""
    out = []
    for no in nos:
        match = None
        if groups:
            match = tag_match(tags.get(no, frozenset()), groups)
            if match is None:
                continue
        t = text_dist.get(no)
        im = image_hits.get(no)
        out.append([no, None if t is None else round(1 - t, 4),
                    None if im is None else round(1 - im[0], 4), None if im is None else im[1], match])
    return out
