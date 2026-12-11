"""검색 질의(글·사진)를 Gold 벡터와 같은 규칙으로 임베딩한다.

- 글: gemini.query_text 접두어("task: search result | query: …"). 공고 카드는 document_text 로 만들었다(text_card.py).
- 사진: prep.to_jpeg(EXIF 회전·RGB·긴 변 1024·JPEG 90). Gold 사진 임베딩과 같은 전처리다.
- 정규화는 하지 않는다. 코사인 거리는 벡터 크기와 상관없다.
검색 API 는 요청마다 기다리므로 요청 1번 5초, 재요청 2번(gemini.GeminiEmbedder 설명)으로 부른다.
- 같은 질의는 다시 부르지 않는다(QueryCache, 파드 메모리 최근 CACHE_SIZE 개). '더 만나기'·정렬·조건 변경은 같은 문장·사진을
  다시 보내는데, 전에는 그때마다 Gemini 를 불렀다. 키에 활성 버전·모델·차원이 들어가므로 버전을 바꾸면 옛 벡터를 쓰지 않는다.
키는 검색 질의 임베딩 전용 OpenRouter 키(SEARCH_EMBED_KEY_ENV, OpenRouter 키 이름 rebom-search-embed-prod)만 쓴다.
Gold 임베딩 배치의 GEMINI_API_KEY 로 넘어가지 않는다(검색·배치 비용을 나눠 보려고, 2026-12-01 결정).
"""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from typing import Any, Callable, Hashable, Protocol, Sequence

from rebom.common.openrouter import load_key
from rebom.embedding import gemini, prep
from rebom.serving.repository import QueryVector, VectorSpec, VectorUnavailable

MAX_IMAGE_BYTES = 10 * 1024 * 1024
CACHE_SIZE = 512  # 768차원 벡터 하나 약 25KB → 약 13MB (api 파드 메모리 한도 512Mi)
SEARCH_EMBED_KEY_ENV = "OPENROUTER_KEY_SEARCH_EMBED"
USAGE_TAG = "rebom-search-embed"  # OpenRouter 사용 기록의 user (누가 부른 요청인지)


class Embedder(Protocol):
    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_image(self, data: bytes) -> list[float]: ...


class BadQueryImage(ValueError):
    """사진으로 열 수 없거나 너무 크거나 거의 빈 사진."""


def default_embedder(dim: int) -> Embedder:
    """검색 질의 임베딩 키로 OpenRouter(google/gemini-embedding-2)를 부르는 임베더. 키가 없으면 RuntimeError."""
    key = load_key(SEARCH_EMBED_KEY_ENV)
    if not gemini.is_openrouter_key(key):
        raise RuntimeError(f"{SEARCH_EMBED_KEY_ENV} 는 OpenRouter 키(sk-or-...)여야 합니다")
    client = gemini.OpenRouterClient(key, timeout=5, user=USAGE_TAG)
    return gemini.GeminiEmbedder(dim=dim, client=client, timeout=5, max_retries=2)


class QueryCache:
    """최근에 쓴 질의 벡터 size 개(LRU). 여러 요청 스레드가 같이 쓴다. 실패한 임베딩은 넣지 않는다."""

    def __init__(self, size: int = CACHE_SIZE):
        self._size = size
        self._items: OrderedDict[Hashable, QueryVector] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = self.misses = 0

    def get_or_make(self, key: Hashable, make: Callable[[], QueryVector]) -> QueryVector:
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                self.hits += 1
                return self._items[key]
            self.misses += 1
        vector = make()  # Gemini 호출은 잠금 밖에서(다른 질의를 막지 않게). 같은 질의가 동시에 오면 둘 다 부를 수 있다
        with self._lock:
            self._items[key] = vector
            self._items.move_to_end(key)
            while len(self._items) > self._size:
                self._items.popitem(last=False)
        return vector

    def __len__(self) -> int:
        return len(self._items)


def _spec_key(spec: VectorSpec) -> tuple[str, str, str, int]:
    return (spec.kind, spec.version, spec.model, spec.dim)


class QueryEmbedder:
    """차원별 임베더를 처음 쓸 때 만든다(키 읽기를 서버 시작에서 미룸). 활성 버전의 모델이 이 코드가 부르는
    모델(gemini.MODEL)과 다르면 임베딩하지 않는다. 다른 모델의 벡터끼리 비교한 순위는 뜻이 없다.
    같은 버전·같은 질의(글은 접두어를 붙인 문장, 사진은 올린 파일의 sha256)는 cache 에서 꺼낸다."""

    def __init__(self, factory: Callable[[int], Embedder] = default_embedder, cache_size: int = CACHE_SIZE):
        self._factory = factory
        self._by_dim: dict[int, Embedder] = {}
        self._dim_lock = threading.Lock()
        self.cache = QueryCache(cache_size)

    def _get(self, spec: VectorSpec) -> Embedder:
        if spec.model != gemini.MODEL:
            raise VectorUnavailable(f"{spec.version} 의 모델 {spec.model} 은 검색 API 가 임베딩할 수 없습니다"
                                    f"(지원: {gemini.MODEL}). 질의 임베딩 코드를 먼저 맞춰야 합니다.")
        with self._dim_lock:  # 요청 스레드 여럿이 처음에 같이 와도 임베더는 하나만 만든다
            if spec.dim not in self._by_dim:
                try:
                    self._by_dim[spec.dim] = self._factory(spec.dim)
                except RuntimeError as exc:  # 키 없음 (default_embedder)
                    raise VectorUnavailable(
                        f"검색 임베딩 키를 읽지 못했습니다({exc}). 사람에게 {SEARCH_EMBED_KEY_ENV} 에 OpenRouter 키 "
                        "rebom-search-embed-prod 를 넣어 달라고 요청해 주세요(PC 는 .env, 배포는 Secret rebom-search)."
                    ) from None
            return self._by_dim[spec.dim]

    def text(self, spec: VectorSpec, text: str) -> QueryVector:
        prepared = gemini.query_text(text)
        return self.cache.get_or_make(
            (_spec_key(spec), "text", prepared),
            lambda: self._check(spec, self._get(spec).embed_texts([prepared])[0]))

    def image(self, spec: VectorSpec, data: bytes) -> QueryVector:
        if len(data) > MAX_IMAGE_BYTES:
            raise BadQueryImage("사진은 10MB 까지입니다.")
        key = (_spec_key(spec), "image", hashlib.sha256(data).hexdigest())
        return self.cache.get_or_make(key, lambda: self._image(spec, data))

    def _image(self, spec: VectorSpec, data: bytes) -> QueryVector:
        try:
            gemini.sniff_mime(data)
            if prep.is_blank(data):
                raise BadQueryImage("거의 빈 사진이라 찾을 수 없습니다.")
            jpeg = prep.to_jpeg(data)
        except (BadQueryImage, ImportError):  # Pillow 가 없는 건 사진 탓이 아니다 (503)
            raise
        except Exception as exc:  # noqa: BLE001 - 형식 판별·Pillow 오류를 한 메시지로
            raise BadQueryImage("JPEG·PNG·WEBP·GIF 사진만 받습니다.") from exc
        return self._check(spec, self._get(spec).embed_image(jpeg))

    @staticmethod
    def _check(spec: VectorSpec, values: Sequence[Any]) -> QueryVector:
        if len(values) != spec.dim:
            raise RuntimeError(f"질의 벡터 차원 {len(values)} != {spec.dim}")
        return QueryVector(spec, tuple(float(x) for x in values))
