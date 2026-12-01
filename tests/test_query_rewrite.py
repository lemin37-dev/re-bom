"""Query Rewrite: 가짜 모델 답(fixture)으로 정규화·폴백·요청 모양·API 를 시험한다. OpenRouter 는 부르지 않는다."""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from rebom.common.config import DataMode, Settings
from rebom.common.openrouter import AccountError, ChatResult, OpenRouterError
from rebom.serving import query_rewrite as qr
from rebom.serving.app import create_app

CASES = json.loads((Path(__file__).parent / "fixtures" / "query_rewrite_cases.json").read_text(encoding="utf-8"))
CAT_BREEDS = {"한국 고양이", "페르시안", "믹스묘"}


def result(content: str) -> ChatResult:
    return ChatResult(content=content, request_id="r", requested_model=qr.MODEL, response_model=qr.MODEL,
                      provider="Anthropic", prompt_tokens=1, completion_tokens=1, reasoning_tokens=0, cost_usd=0.0,
                      latency_ms=1, attempts=1)


class Fake:
    def __init__(self, answer=None, error: Exception | None = None, raw: str | None = None):
        self.answer, self.error, self.raw, self.requests = answer, error, raw, []

    def __call__(self, req):
        self.requests.append(req)
        if self.error:
            raise self.error
        return result(self.raw if self.raw is not None else json.dumps(self.answer, ensure_ascii=False))


def conditions(rw) -> dict:
    return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(rw.conditions).items() if v}


@pytest.mark.parametrize("case", CASES, ids=[c["text"][:20] for c in CASES])
def test_fixture_answers_are_normalized(case):
    rw = qr.QueryRewriter(Fake(case["answer"])).rewrite(case["text"], CAT_BREEDS)
    assert rw.source == "model"
    assert conditions(rw) == case["expect"] and rw.rest_text == case["rest"]


def test_request_pins_anthropic_with_structured_output_and_no_sampling():
    fake = Fake(CASES[0]["answer"])
    qr.QueryRewriter(fake).rewrite("아무 문장")
    body = fake.requests[0].body()
    assert body["model"] == "anthropic/claude-haiku-5.5"
    assert body["provider"] == {"order": ["anthropic"], "allow_fallbacks": False, "require_parameters": True}
    assert body["response_format"]["json_schema"]["strict"] is True
    schema = body["response_format"]["json_schema"]["schema"]
    assert schema["additionalProperties"] is False and set(schema["required"]) == set(schema["properties"])
    assert "temperature" not in body and "reasoning" not in body  # Haiku 5.5 는 기본값 밖 샘플링 값을 거절
    assert "age" not in schema["properties"]  # 나이는 필터 결정표에 없어 뽑지 않는다


@pytest.mark.parametrize("fake, reason", [
    (Fake(error=OpenRouterError("timeout")), "model_error"),
    (Fake(error=AccountError("no credit", status=402)), "model_error"),
    (Fake(raw="이건 JSON 이 아님"), "bad_answer"),
    (Fake(answer={"species": "dog"}), "bad_answer"),  # rest_text 없음
])
def test_failures_fall_back_to_original_text(fake, reason):
    rw = qr.QueryRewriter(fake).rewrite("  하얀   진돗개 ")
    assert (rw.source, rw.reason, rw.rest_text) == ("fallback", reason, "하얀 진돗개")
    assert conditions(rw) == {}


def test_without_key_falls_back_without_calling(monkeypatch):
    monkeypatch.delenv(qr.KEY_ENV, raising=False)
    monkeypatch.setattr("rebom.common.openrouter.REPO_ROOT", Path("/nonexistent"))
    assert qr.QueryRewriter().rewrite("푸들").reason == "no_key"
    assert qr.QueryRewriter(Fake()).rewrite("   ").reason == "empty"


def test_api_returns_conditions_and_rest_text():
    fake = Fake(CASES[0]["answer"])
    client = TestClient(create_app(Settings(data_mode=DataMode.SAMPLE, _env_file=None), rewriter=qr.QueryRewriter(fake)))
    body = client.get("/query/rewrite", params={"text": CASES[0]["text"]}).json()
    assert body["source"] == "model" and body["restText"] == CASES[0]["rest"]
    assert body["conditions"]["breed"] == "보더 콜리" and body["conditions"]["tags"] == ["fur.fluffy"]
    assert body["conditions"]["breeds"] == ["보더 콜리"] and body["conditions"]["breedMode"] == "exact"
    assert body["version"]["prompt"] == qr.PROMPT_VERSION
    fake.error = OpenRouterError("down")
    down = client.get("/query/rewrite", params={"text": "온순한 아이"}).json()
    assert (down["source"], down["restText"], down["conditions"]["regions"]) == ("fallback", "온순한 아이", [])
