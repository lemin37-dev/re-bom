"""챗봇 LLM 2 (chat-answer-v1) 근거 검증과 선택 카드. 가짜 모델 답만 쓴다."""
from __future__ import annotations

import json

from rebom.common.openrouter import ChatResult, OpenRouterError
from rebom.serving.chat import answer as an
from rebom.serving.chat import suggest
from rebom.serving.chat.evidence import Evidence

EV = {e.id: e for e in (
    Evidence("notice.sex", "수컷", "공고"),
    Evidence("notice.shelter_name", "마포 보호소", "공고"),
    Evidence("tag.ear.drop", "늘어진 귀", "AI 판단(사진)"),
    Evidence("a1.rank.similarity", "직전 검색 결과 1번째", "검색 유사도"),
)}


def fake(answer=None, error=None):
    calls = []

    def chat(req):
        calls.append(req)
        if error:
            raise error
        content = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
        return ChatResult(content=content, request_id="r", requested_model=an.MODEL, response_model=an.MODEL,
                          provider="Anthropic", prompt_tokens=100, completion_tokens=20, reasoning_tokens=0,
                          cost_usd=0.002, latency_ms=300, attempts=1)

    chat.calls = calls
    return chat


def test_verify_drops_unknown_and_empty_evidence_and_sets_label_by_code():
    raw = {"sentences": [
        {"text": "수컷이에요.", "evidence": ["notice.sex"]},
        {"text": "사진을 보고 AI 가 판단한 것으로는 귀가 늘어졌어요.", "evidence": ["tag.ear.drop", "notice.sex"]},
        {"text": "검색 결과 첫 번째예요.", "evidence": ["a1.rank.similarity"]},
        {"text": "진돗개는 충성심이 강해요.", "evidence": []},
        {"text": "산책을 좋아해요.", "evidence": ["notice.sex", "notice.walk"]},
        {"text": "", "evidence": ["notice.sex"]},
        "깨진 항목",
    ]}
    sentences, dropped = an.verify(raw, EV)
    assert [(s.text, s.label) for s in sentences] == [
        ("수컷이에요.", "공고"),
        ("사진을 보고 AI 가 판단한 것으로는 귀가 늘어졌어요.", "AI 판단(사진)"),
        ("검색 결과 첫 번째예요.", "검색 유사도"),
    ]
    assert dropped == 4


def test_model_label_is_ignored():
    sentences, _ = an.verify({"sentences": [{"text": "귀가 늘어졌어요.", "evidence": ["tag.ear.drop"], "label": "공고"}]}, EV)
    assert sentences[0].label == "AI 판단(사진)"


def test_answer_keeps_raw_and_llm_record():
    raw = {"sentences": [{"text": "수컷이에요.", "evidence": ["notice.sex"]}], "suggestion_ids": ["notice.health"]}
    chat = fake(raw)
    out = an.Answerer(chat).answer("notice", "성별이 뭐예요?", EV)
    assert out.fallback is None and out.raw == raw and out.dropped == 0 and out.suggestion_ids == ("notice.health",)
    assert out.llm.step == "answer" and out.llm.prompt_version == "chat-answer-v7" and out.llm.prompt_tokens == 100
    prompt = chat.calls[0].prompt
    assert prompt.endswith("사용자 말: 성별이 뭐예요?") and "notice.sex [공고]: 수컷" in prompt and "tag.ear.drop" not in prompt
    assert chat.calls[0].body()["response_format"]["json_schema"]["strict"] is True


def test_all_dropped_becomes_no_evidence():
    out = an.Answerer(fake({"sentences": [{"text": "몰라요", "evidence": ["x"]}], "suggestion_ids": []})).answer(
        "notice", "산책 잘해?", EV)
    assert out.sentences == () and out.fallback == "no_evidence" and out.dropped == 1 and out.raw is not None


def test_failures_become_answer_error():
    for chat in (fake(error=OpenRouterError("boom")), fake("{"), fake({"no": "sentences"})):
        assert an.Answerer(chat).answer("notice", "?", EV).fallback == "answer_error"


def test_no_evidence_does_not_call_model():
    chat = fake({"sentences": [], "suggestion_ids": []})
    assert an.Answerer(chat).answer("search", "?", {}).fallback == "no_evidence" and chat.calls == []


def test_suggestions_drop_unknown_dedupe_and_cap_at_three():
    picks = suggest.pick(["made.up", "explain.why", "notice.health", "explain.why", "notice.shelter",
                          "search.similar", 3], focus=True, shown=True)
    assert [p.id for p in picks] == ["explain.why", "notice.health", "notice.shelter"]


def test_suggestions_need_screen_state():
    assert [p.id for p in suggest.pick(["notice.health", "search.similar"], focus=False, shown=True)] == ["search.similar"]
    assert suggest.pick(None, focus=False, shown=False) == ()
    assert [p.id for p in suggest.pick(None, focus=False, shown=True)] == ["search.similar", "search.relax", "explain.why"]
    assert set(suggest.REGISTRY) == {"notice.health", "notice.personality", "notice.shelter", "breed.info",
                                     "search.similar", "search.relax", "explain.why"}
    assert an.SCHEMA["properties"]["suggestion_ids"]["items"]["enum"] == list(suggest.REGISTRY)


def test_zero_results_always_offer_relax_first():
    picks = suggest.pick(["explain.why", "notice.health", "search.relax"], focus=True, shown=False, empty=True)
    assert [p.id for p in picks] == ["search.relax", "notice.health"]


def test_ai_evidence_is_kept_out_of_the_answer():
    """AI 판단 값은 화면이 챗봇 답과 떼어 보인다. 모델은 공고·검색 근거로만 말하고, 출처를 말한 문장은 버린다."""
    ev = {**EV, "tag.personality.gentle": Evidence("tag.personality.gentle", "순함", "AI 판단(공고 글)")}
    raw = {"suggestion_ids": [], "sentences": [
        {"text": "순한 편이에요.", "evidence": ["tag.personality.gentle"]},  # 모델이 받지 못한 ID
        {"text": "AI 가 정리한 것으로는 수컷이에요.", "evidence": ["notice.sex"]},
        {"text": "공고에 수컷이라고 적혀 있어요.", "evidence": ["notice.sex"]}]}
    chat = fake(raw)
    out = an.Answerer(chat).answer("notice", "성격 어때?", ev, traits=("털이 안 날리는",))
    assert [(s.text, s.label) for s in out.sentences] == [("공고에 수컷이라고 적혀 있어요.", "공고")]
    assert out.dropped == 2
    prompt = chat.calls[-1].prompt
    assert "AI 판단" not in prompt and "확인할 특성: 털이 안 날리는" in prompt
    assert prompt.index("근거 목록:") < prompt.index("사용자 말:") and prompt.endswith("사용자 말: 성격 어때?")


def test_trait_counts_as_confirmed_only_with_notice_evidence():
    """확인할 특성은 물은 특성이고, 근거가 이번 근거 목록의 공고 칸일 때만 확인된 것으로 본다."""
    ev = {**EV, "a2.notice.special_mark": Evidence("a2.notice.special_mark", "입질 없음, 사람 좋아함", "공고")}
    raw = {"suggestion_ids": [], "sentences": [
        {"text": "2번 아이 공고에 입질이 없다고 적혀 있어요.", "evidence": ["a2.notice.special_mark"]}],
        "traits": [{"trait": "입질 없는", "evidence": ["a2.notice.special_mark"]},
                   {"trait": "털이 안 날리는", "evidence": ["a1.rank.similarity"]},  # 공고 칸이 아님
                   {"trait": "짖음이 적은", "evidence": ["a3.notice.special_mark"]},  # 근거 목록에 없음
                   {"trait": "안 물은 특성", "evidence": ["a2.notice.special_mark"]}]}
    out = an.Answerer(fake(raw)).answer("search", "입질 없고 털 안 날리고 짖음 적은 애", ev,
                                        traits=("입질 없는", "털이 안 날리는", "짖음이 적은"))
    assert out.traits == ("입질 없는",)
