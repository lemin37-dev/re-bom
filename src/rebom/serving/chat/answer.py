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

PROMPT_VERSION = "chat-answer-v2"  # v2: AI 판단 근거에 사진·공고 글 중 무엇을 보고 판단했는지 붙임
Fallback = Literal["route_error", "answer_error", "no_evidence", "out_of_scope", "no_focus", "turn_limit"]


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

INTENT_WORD = {"search": "조건으로 찾기", "explain": "추천 이유 묻기", "notice": "보고 있는 공고에 대한 질문"}

SYSTEM = """유기동물 입양 상담 챗봇의 답을 쓴다. 아래 '근거 목록'에 있는 사실만 쓴다.
- 근거 목록에 없는 내용은 말하지 않는다. 일반 상식, 품종 특성, 추측, 알고 있는 지식을 쓰지 않는다.
  근거가 없는 질문이면 sentences 를 빈 목록으로 낸다.
- 문장마다 evidence 에 근거 ID 를 1개 이상 단다. ID 는 근거 목록에 적힌 그대로 쓴다.
- [AI 판단] 근거를 쓴 문장은 문장 안에서도 AI 판단임을 밝힌다. 값 끝 괄호에 적힌 대로 말한다:
  '(사진을 보고 AI 가 판단)'이면 '사진을 보고 AI 가 판단한 것으로는', '(공고 글을 보고 AI 가 판단)'이면
  '공고 글을 보고 AI 가 정리한 것으로는'. 괄호가 사진이 아니면 '사진'이라고 말하지 않는다.
  공고 글을 보고 AI 가 판단한 근거와 같은 내용이 [공고] 근거에도 있으면 [공고] 근거를 쓴다.
- 닮은 품종(breed_like)은 'OO 를 닮았다(AI 판단)'까지만 말한다. 그 품종의 성격·특성은 말하지 않는다.
- 건강은 공고 문구 그대로 전한다. 진단하거나 권고하지 않는다.
- [검색 유사도] 근거는 검색 결과에서 가까운 순서라는 뜻으로만 말한다.
- a1, a2 … 로 시작하는 ID 는 카드 번호다. 그 아이를 '1번 아이', '2번 아이'로 부른다.
- 3~5문장, 존댓말. 근거가 적으면 더 짧아도 된다.
- suggestion_ids: 다음에 누를 만한 선택 카드를 아래 목록에서 0~3개 고른다.
""" + "\n".join(f"  - {s.id}: {s.label}" for s in suggest.REGISTRY.values())


def prompt_of(intent: Intent, message: str, evidence: EvidenceSet) -> str:
    return f"의도: {INTENT_WORD.get(intent, intent)}\n사용자 말: {message.strip()}\n\n근거 목록:\n{lines(evidence)}"


def verify(raw: dict, evidence: EvidenceSet) -> tuple[tuple[Sentence, ...], int]:
    """모델 답 → (남은 문장, 버린 문장 수). 모양이 틀리면 ValueError."""
    items = raw.get("sentences") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise ValueError("sentences 없음")
    kept = []
    for s in items:
        text = " ".join(str(s.get("text") or "").split()) if isinstance(s, dict) else ""
        ids = tuple(dict.fromkeys(i for i in (s.get("evidence") or ()) if isinstance(i, str))) if text else ()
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
