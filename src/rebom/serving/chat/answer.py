"""LLM 2 — 답변 생성 (chat-answer-v1) 과 근거 검증 (지시서 6절).

모델 지식은 어떤 경우에도 쓰지 않는다. 그래서 모델 답을 그대로 내보내지 않고 코드가 다시 거른다(verify):
- 근거 ID 가 비었거나, 하나라도 이번 근거 목록에 없으면 그 문장을 버린다.
- label 은 모델이 아니라 근거 ID 로 코드가 정한다(AI 판단 > 검색 유사도 > 공고). 모델이 고지를 빠뜨려도 배지는 남는다.
- 선택 카드는 표(suggest.REGISTRY) 안의 ID 만 남긴다.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal

from rebom.common.openrouter import ChatRequest, OpenRouterError
from rebom.serving.chat import suggest
from rebom.serving.chat.evidence import EvidenceSet, Label, label_of, lines
from rebom.serving.chat.router import EFFORT, MODEL, PROVIDER, Chat, Intent, LazyChat, LlmCall, llm_call

log = logging.getLogger(__name__)

# v2: AI 판단 근거에 사진·공고 글 중 무엇을 보고 판단했는지 붙임
# v3: 품종 질문(breed) — [품종 자료] 근거만, 출처를 밝히고, 자료 없음은 '알 수 없음'으로
PROMPT_VERSION = "chat-answer-v3"
Fallback = Literal["route_error", "answer_error", "no_evidence", "out_of_scope", "no_focus", "no_breed", "turn_limit"]


@dataclass(frozen=True)
class Sentence:
    text: str
    evidence: tuple[str, ...]
    label: Label


@dataclass(frozen=True)
class Answer:
    sentences: tuple[Sentence, ...]
    suggestion_ids: tuple[str, ...]
    dropped: int
    raw: dict | None
    fallback: Fallback | None
    llm: LlmCall | None


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sentences", "suggestion_ids"],
    "properties": {
        "sentences": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["text", "evidence"],
            "properties": {"text": {"type": "string"}, "evidence": {"type": "array", "items": {"type": "string"}}}}},
        "suggestion_ids": {"type": "array", "items": {"type": "string", "enum": list(suggest.REGISTRY)}},
    },
}

INTENT_WORD = {"search": "조건으로 찾기", "explain": "추천 이유 묻기", "notice": "보고 있는 공고에 대한 질문",
               "breed": "품종의 일반 정보 질문"}

SYSTEM = """유기동물 입양 상담 챗봇의 답을 쓴다. 아래 '근거 목록'에 있는 사실만 쓴다.
- 근거 목록에 없는 내용은 말하지 않는다. 일반 상식, 추측, 알고 있는 지식을 쓰지 않는다.
  품종 특성도 [품종 자료] 근거에 적힌 것만 말한다. 근거가 없는 질문이면 sentences 를 빈 목록으로 낸다.
- 문장마다 evidence 에 근거 ID 를 1개 이상 단다. ID 는 근거 목록에 적힌 그대로 쓴다.
- [AI 판단] 근거를 쓴 문장은 문장 안에서도 AI 판단임을 밝힌다. 값 끝 괄호에 적힌 대로 말한다:
  '(사진을 보고 AI 가 판단)'이면 '사진을 보고 AI 가 판단한 것으로는', '(공고 글을 보고 AI 가 판단)'이면
  '공고 글을 보고 AI 가 정리한 것으로는'. 괄호가 사진이 아니면 '사진'이라고 말하지 않는다.
  공고 글을 보고 AI 가 판단한 근거와 같은 내용이 [공고] 근거에도 있으면 [공고] 근거를 쓴다.
- 닮은 품종(breed_like)은 'OO 를 닮았다(AI 판단)'까지만 말한다. 그 품종의 성격·특성은 [품종 자료] 근거가 있을 때만 말한다.
- [품종 자료] 근거를 쓴 문장은 값 끝 '(출처 …)'의 출처 이름(FCI, The Dog API, 국가유산청)을 문장 안에 밝힌다.
  출처는 그 문장이 단 근거 값 끝 괄호에 적힌 이름만 쓴다. 다른 출처를 덧붙이거나 섞지 않는다.
  값 끝에 '(출처 …)'가 없는 근거(breedinfo.scope, breedinfo.other, '공개 자료에 없음')만 쓴 문장에는 출처를 붙이지 않는다.
  값은 이미 '한국어(영어 원문)' 꼴이다. 그 꼴 그대로 쓴다: 예 '장난기가 많음(Playful), 온화함(Gentle)'.
  새로 옮기거나 다른 말로 바꾸지 않고, 괄호 속 원문을 빼지 않는다. 숫자·단위도 그대로 쓴다.
  값이 '공개 자료(…)에 없음'이고 사용자가 그 칸을 물었으면 '공개 자료에 없어 알 수 없어요'라고 그 근거 ID 를 달아 말한다.
  breedinfo.scope 근거(품종 일반 정보이지 이 아이 개체의 정보가 아님)는 한 번 꼭 말한다.
  breedinfo.resembled 근거가 있으면 사진을 보고 AI 가 닮았다고 판단한 품종의 자료라는 점을 먼저 말한다.
  사용자가 묻지 않은 칸까지 다 늘어놓지 않는다. 특정 칸을 묻지 않았으면 원산지·크기·기질 위주로 짧게.
- 건강은 공고 문구 그대로 전한다. 진단하거나 권고하지 않는다.
- [검색 유사도] 근거는 검색 결과에서 가까운 순서라는 뜻으로만 말한다.
- similar.basis 근거가 있으면 첫 문장에서 그 기준(무엇이 비슷한 아이를 찾았는지)을 그 근거 ID 를 달아 말한다.
  '품종이 같거나 닮았다는 뜻은 아님'이 적혀 있으면 그 말도 빼지 않는다.
- a1, a2 … 로 시작하는 ID 는 카드 번호다. 그 아이를 '1번 아이', '2번 아이'로 부른다.
- 3~5문장, 존댓말. 근거가 적으면 더 짧아도 된다.
- suggestion_ids: 다음에 누를 만한 선택 카드를 아래 목록에서 0~3개 고른다.
""" + "\n".join(f"  - {s.id}: {s.label}" for s in suggest.REGISTRY.values())


def prompt_of(intent: Intent, message: str, evidence: EvidenceSet) -> str:
    return f"의도: {INTENT_WORD.get(intent, intent)}\n사용자 말: {message.strip()}\n\n근거 목록:\n{lines(evidence)}"


def _id(cited: str) -> str:
    """모델이 근거 ID 대신 근거 줄 전체('b1.breedinfo.origin [품종 자료]: …')를 적는 일이 있어 ID 만 뗀다.
    떼어 낸 ID 도 근거 목록에 있어야 하므로 검증이 느슨해지지는 않는다."""
    return cited.split(" [", 1)[0].strip()


def verify(raw: dict, evidence: EvidenceSet) -> tuple[tuple[Sentence, ...], int]:
    """모델 답 → (남은 문장, 버린 문장 수). 모양이 틀리면 ValueError."""
    items = raw.get("sentences") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise ValueError("sentences 없음")
    kept = []
    for s in items:
        text = " ".join(str(s.get("text") or "").split()) if isinstance(s, dict) else ""
        ids = tuple(dict.fromkeys(_id(i) for i in (s.get("evidence") or ()) if isinstance(i, str))) if text else ()
        if ids and all(i in evidence for i in ids):
            kept.append(Sentence(text, ids, label_of(ids, evidence)))
    return tuple(kept), len(items) - len(kept)


def failed(reason: Fallback, llm: LlmCall | None = None, raw: dict | None = None) -> Answer:
    return Answer((), (), 0, raw, reason, llm)


class Answerer:
    def __init__(self, chat: Chat | None = None):
        self._chat = LazyChat(chat)

    def answer(self, intent: Intent, message: str, evidence: EvidenceSet) -> Answer:
        """근거가 없으면 모델을 부르지 않는다(no_evidence). 남은 문장이 없어도 no_evidence."""
        if not evidence:
            return failed("no_evidence")
        chat = self._chat.get()
        if chat is None:
            return failed("answer_error")
        req = ChatRequest(model=MODEL, provider=PROVIDER, system=SYSTEM, prompt=prompt_of(intent, message, evidence),
                          schema=SCHEMA, schema_name="chat_answer", reasoning_effort=EFFORT)
        try:
            result = chat(req)
        except OpenRouterError as exc:
            log.warning("챗봇 답변 호출 실패(%s): %s", type(exc).__name__, exc)
            return failed("answer_error")
        call = llm_call("answer", PROMPT_VERSION, result)
        try:
            raw = result.json()
            sentences, dropped = verify(raw, evidence)
        except (ValueError, TypeError) as exc:
            log.warning("챗봇 답을 읽지 못함: %s", type(exc).__name__)
            return failed("answer_error", call)
        ids = tuple(i for i in (raw.get("suggestion_ids") or ()) if isinstance(i, str))
        return Answer(sentences, ids, dropped, raw, None if sentences else "no_evidence", call)
