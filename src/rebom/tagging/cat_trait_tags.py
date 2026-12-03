"""고양이 사진 특징 태그(털 길이·눈매) 질문지와 판정 규칙. 작업 photo_cat_trait, prompt_version cat-trait-vision-v1.

질문 문구와 응답 스키마는 실험의 cat-v4(exp/tag-cat-eye-fur 687c03f, scripts/cat_trait_prompt.py)와 글자까지 같다.
사람 라벨과 비교한 평가 결과(docs/cat_photo_tags_task_20261203.md 2절)를 그대로 쓰기 위해서다.
- 강아지 질문지(trait_tags)와 섞지 않는다. 고양이에는 이 질문지만 묻는다.
- 태그는 털(장모·단모)·눈매(둥근 눈·아몬드형) 두 가지이고, 2회 답이 같을 때만 붙인다. '애매함'·'판단 어려움'·'안 보임'은 태그 없음.
- kitten(어린 새끼인가) 답은 태그로 만들지 않고 처리 기록(detail)에만 남긴다. 공고 나이는 성묘인데 새끼 사진인 경우를 찾는 데 쓴다.

질문지를 바꾸면 PROMPT_VERSION 을 올리고 다시 태깅한다.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from rebom.tagging.tag_codes import CAT_EYE_CODES, CAT_FUR_CODES

PROMPT_VERSION = "cat-trait-vision-v1"
TASK = "photo_cat_trait"

FUR_OPTIONS = ("장모", "단모", "애매함", "판단 어려움")
EYE_OPTIONS = ("둥근 눈", "아몬드형", "애매함", "안 보임")
KITTEN_OPTIONS = ("예", "아니오", "모름")

SYSTEM_PROMPT = (
    "너는 보호소 유기묘 사진에서 입양 희망자가 눈으로 확인할 수 있는 생김새를 기록하는 도우미다. "
    "사진에 직접 보이는 것만 근거로 판단한다. 품종을 짐작해서 채우지 않는다. "
    "성격이나 건강이 아니라 털과 눈의 생김새만 고른다."
)

USER_PROMPT =  """사진에서 가장 크게, 가운데에 보이는 고양이 한 마리를 기준으로 고르세요.
사진 한 장에 여러 컷이 이어 붙어 있으면 얼굴이 가장 잘 보이는 컷을 기준으로 하세요.

[털 길이] 몸 전체의 털이 얼마나 긴지 보세요.
- 장모: 털이 단모보다 확실히 길어 몸이 푹신하고 부풀어 보임. 꼬리가 풍성하거나 목 둘레·배·다리 털이 길게 늘어져 보이면 장모. 중간 길이의 푹신한 털도 장모에 포함
- 단모: 털이 짧고 몸에 붙어 몸 윤곽이 그대로 보임 (촘촘하고 두툼한 짧은 털 포함)
- 애매함: 길이를 확실히 말할 수 없음 (곱슬털, 털이 거의 없는 고양이 등)
- 판단 어려움: 털이 젖었거나 엉켰거나, 생후 몇 주 된 새끼의 부스스한 솜털이거나, 너무 어둡거나 작게 찍혔거나, 철장·물건에 가려 판단할 수 없음
새끼 고양이의 부스스한 솜털은 장모가 아닙니다.

[눈 모양] 눈 윤곽이 보이면 모양을 고르세요. 눈을 조금 가늘게 떴거나 살짝 찡그렸어도 윤곽이 보이면 모양을 고릅니다. 아래 순서로 판단하세요.
1단계 (가장 중요) 눈이 얼마나 열려 있는가
- 정면에서 홍채(색이 있는 부분)의 위·아래 경계가 거의 다 보일 만큼 눈이 크게 열려 있으면 둥근 눈
- 위 눈꺼풀이 홍채의 윗부분을 살짝 덮어 차분하고 가늘어 보이면 아몬드형
2단계 (1단계로 정하기 어려울 때만 보조로) 눈 윤곽의 생김새
- 둥근 눈: 위·아래 눈꺼풀이 모두 깊은 반원이라 윤곽이 원에 가깝고, 가로 길이가 세로 높이의 1~1.2배 정도. 양 끝이 둥글고 뭉툭함
- 아몬드형: 위 눈꺼풀은 완만한 아치이고 아래 눈꺼풀은 비교적 평평해서 눕힌 물방울 모양. 가로 길이가 세로 높이의 1.5배 이상이고, 눈앞머리와 눈꼬리가 뾰족하며 눈꼬리가 귀 쪽으로 살짝 올라감
- 얼굴이 비스듬히 찍혔으면 눈꼬리 기울기는 보지 않고 열린 정도와 곡선만 봄
- 애매함: 1단계와 2단계가 엇갈리거나 중간 형태(타원형)라 정말 가르기 어려움
- 안 보임: 눈이 완전히 감겼거나, 옆모습·뒷모습이거나, 철장·털·물건에 가려 윤곽이 안 보이거나, 얼굴이 너무 작게 찍혀 눈 모양을 알 수 없음. 눈곱이나 붓기로 윤곽이 심하게 가려진 경우
표정이나 눈빛(순함·사나움)과 눈 색은 눈 모양이 아닙니다. 눈 윤곽이 실제로 보이면 '안 보임'을 고르지 마세요.

[어린 새끼 고양이인가] 예 = 생후 몇 달 안 된 새끼(몸에 비해 머리·발이 크고 아기 같은 비율) / 아니오 = 다 자란 고양이 / 모름

털 길이와 눈 모양은 각각 evidence 에 사진에서 실제로 본 것을 한국어 한 문장으로 먼저 쓰고, value 에 보기 하나를 그대로 고르세요."""


def _axis(options: Sequence[str], desc: str) -> dict:
    return {
        "type": "object",
        "properties": {
            "evidence": {"type": "string", "description": desc},
            "value": {"type": "string", "enum": list(options)},
        },
        "required": ["evidence", "value"],
        "propertyOrdering": ["evidence", "value"],
    }


def response_schema() -> dict:
    """구조화 출력용 JSON 스키마(cat-v4 그대로). 근거를 먼저 쓰게 evidence 를 value 앞에 둔다."""
    return {
        "type": "object",
        "properties": {
            "fur": _axis(FUR_OPTIONS, "털 길이에 대해 사진에서 본 것, 한 문장"),
            "eyes": _axis(EYE_OPTIONS, "눈 모양에 대해 사진에서 본 것, 한 문장"),
            "kitten": {"type": "string", "enum": list(KITTEN_OPTIONS), "description": "어린 새끼 고양이인가"},
        },
        "required": ["fur", "eyes", "kitten"],
        "propertyOrdering": ["fur", "eyes", "kitten"],
    }


@dataclass(frozen=True)
class CatTraitAnswer:
    """한 회차의 답."""

    fur: str
    fur_evidence: str
    eyes: str
    eyes_evidence: str
    kitten: str

    def to_dict(self) -> dict:
        return {"fur": self.fur, "fur_evidence": self.fur_evidence, "eyes": self.eyes,
                "eyes_evidence": self.eyes_evidence, "kitten": self.kitten}


def parse_answer(text: str | dict) -> CatTraitAnswer:
    """모델 응답 JSON → CatTraitAnswer. 보기에 없는 값이면 ValueError."""
    data = json.loads(text) if isinstance(text, str) else text
    out = {}
    for key, options in (("fur", FUR_OPTIONS), ("eyes", EYE_OPTIONS)):
        node = data.get(key) or {}
        value = (node.get("value") or "").strip()
        if value not in options:
            raise ValueError(f"{key}: 보기에 없는 값 {value!r}")
        out[key] = value
        out[key + "_evidence"] = (node.get("evidence") or "").strip()
    kitten = (data.get("kitten") or "").strip()
    if kitten not in KITTEN_OPTIONS:
        raise ValueError(f"kitten: 보기에 없는 값 {kitten!r}")
    return CatTraitAnswer(kitten=kitten, **out)


def decide_tags(runs: Sequence[CatTraitAnswer]) -> list[str]:
    """2회(이상) 답 → 태그 코드 목록. 모든 회차가 같은 보기를 골랐고 그 보기가 태그일 때만 붙인다. kitten 은 태그가 아니다."""
    if len(runs) < 2:
        return []
    codes: list[str] = []
    for key, table in (("fur", CAT_FUR_CODES), ("eyes", CAT_EYE_CODES)):
        values = {getattr(r, key) for r in runs}
        if len(values) == 1 and (v := values.pop()) in table:
            codes.append(table[v])
    return codes
