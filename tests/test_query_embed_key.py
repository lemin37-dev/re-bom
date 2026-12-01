"""검색 질의 임베딩은 검색 전용 OpenRouter 키(OPENROUTER_KEY_SEARCH_EMBED)만 쓴다. 외부 호출 없음."""
from __future__ import annotations

from pathlib import Path

import pytest

from rebom.embedding import gemini
from rebom.serving import query_embed
from rebom.serving.repository import VectorSpec, VectorUnavailable

SPEC = VectorSpec("text", "text@1", gemini.MODEL, 8)


@pytest.fixture(autouse=True)
def no_dotenv(monkeypatch):
    monkeypatch.setattr("rebom.common.openrouter.REPO_ROOT", Path("/nonexistent"))  # 레포 .env 를 읽지 않게
    monkeypatch.delenv(query_embed.SEARCH_EMBED_KEY_ENV, raising=False)


def test_uses_search_embed_key_via_openrouter(monkeypatch):
    monkeypatch.setenv(query_embed.SEARCH_EMBED_KEY_ENV, "sk-or-search")
    monkeypatch.setenv("GEMINI_API_KEY", "sk-or-gold")
    made = []

    class Recorder(gemini.OpenRouterClient):
        def __init__(self, key, **kw):
            made.append((key, kw.get("user")))
            super().__init__(key, **kw)

    monkeypatch.setattr(gemini, "OpenRouterClient", Recorder)
    embedder = query_embed.default_embedder(8)
    assert made == [("sk-or-search", query_embed.USAGE_TAG)] and embedder.via_openrouter


def test_missing_key_does_not_fall_back_to_gold_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "sk-or-gold")
    with pytest.raises(VectorUnavailable, match="rebom-search-embed-prod"):
        query_embed.QueryEmbedder().text(SPEC, "온순한 아이")


def test_non_openrouter_key_is_rejected(monkeypatch):
    monkeypatch.setenv(query_embed.SEARCH_EMBED_KEY_ENV, "AIza-google-key")
    with pytest.raises(RuntimeError, match="OpenRouter"):
        query_embed.default_embedder(8)
