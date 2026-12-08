"""챗봇 LLM 1 (chat-route-v2): 가짜 모델 답으로 조건 합치기·reset·목록 밖 값·실패 시 fallback 을 시험한다.
OpenRouter 는 부르지 않는다."""
from __future__ import annotations

import hashlib
import json

from rebom.common.openrouter import ChatResult, OpenRouterError
from rebom.serving import query_rewrite as qr
from rebom.serving.chat import router as rt
from rebom.serving.query_rewrite import Conditions, Rewrite

# query-rewrite-v6 SYSTEM 의 sha256. 글을 바꾸면 PROMPT_VERSION 도 올려야 해서 여기서 잡는다
V6_SYSTEM_SHA256 = "f2a5c38a9202e3d83627d616a0dce909e8d9c182813998f230baa66864db0d22"
PREV = Rewrite(Conditions(species="dog", regions=("서울",), size="medium"), "순한", "previous")


def result(answer, model: str = rt.MODEL) -> ChatResult:
    content = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
    return ChatResult(content=content, request_id="r", requested_model=rt.MODEL, response_model=model,
                      provider="Anthropic", prompt_tokens=10, completion_tokens=5, reasoning_tokens=0, cost_usd=0.001,
                      latency_ms=42, attempts=1)


class Fake:
    def __init__(self, answer=None, error: Exception | None = None):
        self.answer, self.error, self.requests = answer, error, []

    def __call__(self, req):
        self.requests.append(req)
        if self.error:
            raise self.error
        return result(self.answer)


def answer(intent="search", reset=False, **kw):
    base = {"intent": intent, "reset": reset, "traits": [], "proxies": [], "species": None, "regions": [], "sex": None, "neuter": None, "size": None,
            "breeds": [], "breed_mode": None, "colors": [], "tags": [], "exclude": [], "changes": [], "rest_text": ""}
    return base | kw


def test_v6_system_prompt_is_byte_identical():
    assert hashlib.sha256(qr.SYSTEM.encode("utf-8")).hexdigest() == V6_SYSTEM_SHA256
    assert qr.SYSTEM.endswith(qr.CONDITION_RULES) and rt.SYSTEM.endswith(qr.CONDITION_RULES)
    assert qr.PROMPT_VERSION == "query-rewrite-v6"


def test_schema_is_rewrite_schema_plus_intent_and_reset():
    assert set(rt.SCHEMA["properties"]) == set(qr.SCHEMA["properties"]) | {"intent", "reset", "traits", "proxies", "about_breeds"}
    assert set(rt.SCHEMA["required"]) == set(rt.SCHEMA["properties"])
    assert rt.SCHEMA["properties"]["intent"]["enum"] == ["search", "explain", "notice", "breed", "out_of_scope"]
    assert "intent" not in qr.SCHEMA["properties"]  # v5 스키마는 그대로


def test_request_pins_model_and_prompt_lines():
    fake = Fake(answer(species="dog", regions=["서울"], size="medium", sex="M", rest_text="순한"))
    rt.ChatRouter(fake).route("수컷만", tab="dog", previous=PREV, shown=5, focus="4001",
                              recent=["서울 중형견", "순한 아이"])
    req = fake.requests[0]
    body = req.body()
    assert body["model"] == "anthropic/claude-haiku-5.5" and body["provider"]["order"] == ["anthropic"]
    assert "temperature" not in body and body["reasoning"] == {"effort": "low"}  # 챗봇은 effort low 고정, temperature 는 안 보냄
    lines = req.prompt.splitlines()
    assert lines[0] == "[검색 탭: 강아지]"
    prev = json.loads(lines[1].removeprefix("직전 조건: "))
    assert prev["regions"] == ["서울"] and prev["size"] == "medium" and prev["rest_text"] == "순한"
    assert "직전에 보여 준 아이: 5마리" in lines and "지금 보고 있는 공고: 있음 (4001)" in lines
    assert "- 서울 중형견" in lines and lines[-1] == "이번 말: 수컷만"


def test_merged_conditions_come_from_model_and_are_normalized():
    route = rt.ChatRouter(Fake(answer(species="dog", regions=["서울", "뉴욕"], size="medium", sex="M",
                                      tags=["ear.drop", "cat_fur.long", "cute"], rest_text="순한"))).route(
        "수컷만", tab="dog", previous=PREV)
    assert route.intent == "search" and route.source == "model" and not route.reset
    c = route.rewrite.conditions
    assert (c.species, c.regions, c.size, c.sex) == ("dog", ("서울",), "medium", "M")
    assert c.tags == ("ear.drop",)  # 목록 밖(뉴욕·cute)과 다른 축종 태그는 버림
    assert route.llm.step == "route" and route.llm.prompt_version == "chat-route-v5" and route.llm.cost_usd == 0.001


def test_reset_replaces_previous_conditions():
    route = rt.ChatRouter(Fake(answer(reset=True, species="cat", rest_text=""))).route(
        "다른 아이 보여줘, 고양이로", tab="dog", previous=PREV)
    assert route.reset and route.rewrite.conditions == Conditions(species="cat")
    assert route.rewrite.rest_text == ""


def test_non_search_intent_keeps_previous_conditions():
    route = rt.ChatRouter(Fake(answer(intent="explain", regions=["부산"], rest_text="딴말"))).route(
        "왜 이 아이가 나왔어?", tab="dog", previous=PREV)
    assert route.intent == "explain" and route.rewrite.conditions == PREV.conditions and route.rewrite.rest_text == "순한"


def test_failures_keep_previous_conditions_and_search_with_message():
    cases = [(Fake(error=OpenRouterError("timeout")), "model_error", False),
             (Fake("not json"), "bad_answer", True),
             (Fake(answer(intent="adoption")), "bad_answer", True)]
    for fake, reason, called in cases:
        route = rt.ChatRouter(fake).route("  털   짧은 애로 ", tab="dog", previous=PREV)
        assert (route.intent, route.source, route.reason) == ("search", "fallback", reason)
        assert route.rewrite.conditions == PREV.conditions and route.rewrite.rest_text == "털 짧은 애로"
        assert (route.llm is not None) == called


def test_no_key_falls_back_without_call(monkeypatch):
    monkeypatch.setattr(rt.LazyChat, "get", lambda self: None)
    route = rt.ChatRouter().route("푸들", tab=None, previous=PREV)
    assert route.reason == "no_key" and route.rewrite.conditions == PREV.conditions


def test_client_uses_chat_app_name_and_own_url(monkeypatch):
    monkeypatch.setenv(rt.KEY_ENV, "test-key")
    client = rt.LazyChat().get().__self__
    assert client.app_name == "rebom-chat" and client.app_url == rt.APP_URL
    assert client.max_retries == 0 and client.timeout == 8.0
    assert client.app_url != "https://github.com/lemin37-dev/re-bom"  # 다른 역할과 Referer 가 겹치면 비용이 섞인다


def test_conditions_round_trip_through_stored_json():
    c = Conditions(species="dog", regions=("서울", "경기"), tags=("ear.drop",), breeds=("푸들",), breed_mode="exact")
    stored = json.loads(json.dumps(rt.asdict(c)))
    assert rt.conditions_from(stored) == c
    assert rt.conditions_from(None) == Conditions() and rt.conditions_from({"unknown": 1}) == Conditions()


def test_traits_stay_in_rest_text():
    # v2~v4 는 이 말을 남은 문장에서 뺐다. 공고 특징 글에 적혀 있을 수 있어 이제는 그대로 찾는다
    fake = Fake(answer(traits=["털이 적게 빠지는", " ", "털이 적게 빠지는", "입질 없는"],
                       rest_text="순하고 얌전한, 털이 적게 빠지는"))
    route = rt.ChatRouter(fake).route("순하고 얌전하고 털 적게 빠지고 입질 없는 아이", tab="dog", previous=PREV)
    assert route.traits == ("털이 적게 빠지는", "입질 없는")
    assert route.rewrite.rest_text == "순하고 얌전한, 털이 적게 빠지는 입질 없는"  # 모델이 지운 말은 코드가 붙인다
    assert "사람을 잘 따름" in rt.SYSTEM and "traits" in rt.SYSTEM


def test_proxies_keep_only_this_species_tags_for_asked_traits():
    fake = Fake(answer(traits=["털이 안 날리는"], rest_text="털이 안 날리는",
                       proxies=[{"trait": "털이 안 날리는", "tag": "fur.short"},
                                {"trait": "털이 안 날리는", "tag": "cat_fur.short"},  # 고양이 태그
                                {"trait": "안 물은 말", "tag": "ear.drop"}]))
    route = rt.ChatRouter(fake).route("털 안 날리는 애", tab="dog", previous=PREV)
    assert route.proxies == (("털이 안 날리는", "fur.short"),)


def test_traits_are_ignored_outside_search():
    route = rt.ChatRouter(Fake(answer("notice", traits=["털 빠짐"]))).route("털 많이 빠져?", tab="dog", previous=PREV)
    assert route.traits == () and route.proxies == ()


def test_cached_request_marks_system_and_prompt_head():
    req = rt.CachedRequest(model="m", provider="p", system="규칙", prompt="근거 목록:\nx\n\n사용자 말: 안녕", schema={},
                           schema_name="s", reasoning_effort=None, cache_prefix=len("근거 목록:\nx\n\n"))
    system, user = req.body()["messages"]
    assert system["content"] == [{"type": "text", "text": "규칙", "cache_control": {"type": "ephemeral"}}]
    assert user["content"] == [{"type": "text", "text": "근거 목록:\nx\n\n", "cache_control": {"type": "ephemeral"}},
                               {"type": "text", "text": "사용자 말: 안녕"}]
    plain = rt.CachedRequest(model="m", provider="p", system="규칙", prompt="말", schema={}, schema_name="s",
                             reasoning_effort=None).body()["messages"][1]
    assert plain["content"] == [{"type": "text", "text": "말"}]
