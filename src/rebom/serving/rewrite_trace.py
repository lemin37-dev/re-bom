"""검색창 자연어 처리(Query Rewrite) 기록 (마이그레이션 018 rewrite_trace, 2026-12-09).

GET /query/rewrite 한 번 = 1행. 검색 API 는 응답 뒤(BackgroundTasks)에 쓰고, 쓰기에 실패해도 경고 로그만 남긴다.
sample 모드·테스트는 MemoryRewriteTraceStore, db 모드는 DbRewriteTraceStore. 90일 삭제는 chat/retention.py.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Protocol

from rebom.embedding.text_card import PHONE
from rebom.serving.db_pool import ConnectionPool
from rebom.serving.query_rewrite import PROMPT_VERSION, Rewrite
from rebom.serving.trace_flags import flags_of

log = logging.getLogger(__name__)

COLS = ("tab", "input_text", "source", "fallback_reason", "conditions", "rest_text", "changes", "prompt_version", "llm",
        "latency_ms", "flags")
_JSON_COLS = {"conditions", "changes", "llm"}


@dataclass(frozen=True)
class RewriteTrace:
    tab: str | None
    input_text: str  # 전화번호는 [번호]
    source: str
    fallback_reason: str | None
    conditions: dict
    rest_text: str
    changes: list[dict]
    prompt_version: str
    llm: dict | None
    latency_ms: int
    flags: list[str] = field(default_factory=list)


def trace_of(text: str, tab: str | None, out: Rewrite, latency_ms: int) -> RewriteTrace | None:
    """Rewrite 결과 → 기록 한 줄. 빈 문장은 None(기록하지 않음)."""
    if out.reason == "empty" or not text.strip():
        return None
    masked = PHONE.sub("[번호]", " ".join(text.split()))
    return RewriteTrace(tab=tab if tab in ("dog", "cat") else None, input_text=masked, source=out.source,
                        fallback_reason=out.reason if out.source == "fallback" else None,
                        conditions=asdict(out.conditions), rest_text=out.rest_text,
                        changes=[dict(c) for c in out.changes], prompt_version=PROMPT_VERSION,
                        llm=asdict(out.llm) if out.llm is not None else None, latency_ms=latency_ms,
                        flags=flags_of(text))


class RewriteTraceStore(Protocol):
    def save(self, rec: RewriteTrace) -> None: ...


class MemoryRewriteTraceStore:
    def __init__(self, limit: int = 1000):
        self._lock = threading.Lock()
        self.rows: list[RewriteTrace] = []
        self._limit = limit

    def save(self, rec: RewriteTrace) -> None:
        with self._lock:
            self.rows.append(rec)
            del self.rows[:-self._limit]


class DbRewriteTraceStore:
    """검색 API 와 따로 연결 1개. 쓰기가 검색을 막지 않게(chat_store 와 같은 방식)."""

    def __init__(self, connect: Callable[[], Any], pool_size: int = 1):
        self._pool = ConnectionPool(connect, size=pool_size)

    def save(self, rec: RewriteTrace) -> None:
        from psycopg.types.json import Jsonb

        row = asdict(rec)
        values = [Jsonb(row[k]) if k in _JSON_COLS and row[k] is not None else row[k] for k in COLS]
        sql = f"INSERT INTO rewrite_trace ({', '.join(COLS)}) VALUES ({', '.join(['%s'] * len(COLS))})"
        self._pool.run(lambda c: c.execute(sql, values))


def save_quietly(store: RewriteTraceStore | None, rec: RewriteTrace | None) -> None:
    """기록 실패(표 없음·연결 끊김 등)는 검색에 영향을 주지 않는다."""
    if store is None or rec is None:
        return
    try:
        store.save(rec)
    except Exception as exc:  # noqa: BLE001 — 기록은 부가 기능이라 어떤 실패도 삼킨다
        log.warning("rewrite_trace 기록 실패(%s): %s", type(exc).__name__, str(exc).splitlines()[0] if str(exc) else "")
