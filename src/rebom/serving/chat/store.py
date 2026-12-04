"""대화 기록 (마이그레이션 012: chat_session · chat_turn · chat_event).

sample 모드·테스트는 MemoryChatStore, db 모드는 DbChatStore. 다음 턴은 직전 행의 conditions·shown_desertion_nos 를 읽는다.
사용자 말의 전화번호는 [번호] 로 가려 저장한다. 90일 삭제는 retention.py 가 한다.
"""
from __future__ import annotations

import threading
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Protocol
from uuid import UUID

from rebom.serving.db_pool import ConnectionPool

TURN_COLS = ("session_id", "turn_no", "user_text", "suggestion_id", "focus_desertion_no", "tab", "intent", "conditions",
             "rest_text", "shown_desertion_nos", "answer", "dropped_sentences", "raw_answer", "suggestions",
             "fallback_reason", "llm", "latency_ms")
_JSON_COLS = {"conditions", "answer", "raw_answer", "llm"}


class ChatNotReady(RuntimeError):
    """대화 기록 표가 없다(마이그레이션 012 적용 전)."""


class SessionNotFound(LookupError):
    pass


@dataclass(frozen=True)
class TurnRecord:
    session_id: UUID
    turn_no: int
    user_text: str  # 전화번호는 [번호]
    suggestion_id: str | None
    focus_desertion_no: str | None
    tab: str | None
    intent: str
    conditions: dict  # asdict(Conditions)
    rest_text: str
    shown_desertion_nos: tuple[str, ...]
    answer: list[dict]
    dropped_sentences: int
    raw_answer: dict | None
    suggestions: tuple[str, ...]
    fallback_reason: str | None
    llm: list[dict] = field(default_factory=list)
    latency_ms: int = 0


class ChatStore(Protocol):
    def open_session(self, session_id: UUID, entry: str, entry_desertion_no: str | None, tab: str | None) -> int:
        """없으면 만들고, 지금까지 저장한 턴 수를 돌려준다."""
        ...

    def recent_turns(self, session_id: UUID, n: int) -> list[TurnRecord]:
        """최근 n 턴, 오래된 것 먼저."""
        ...

    def save_turn(self, rec: TurnRecord) -> None:
        """chat_session.turn_count·last_turn_at 도 함께 바꾼다."""
        ...

    def save_event(self, session_id: UUID, turn_no: int, event: str, target: str | None) -> None:
        """세션이 없으면 SessionNotFound."""
        ...


class MemoryChatStore:
    def __init__(self):
        self._lock = threading.Lock()
        self.sessions: dict[UUID, dict[str, Any]] = {}
        self.turns: dict[UUID, list[TurnRecord]] = {}
        self.events: list[tuple[UUID, int, str, str | None]] = []

    def open_session(self, session_id, entry, entry_desertion_no, tab) -> int:
        with self._lock:
            s = self.sessions.setdefault(session_id, {"entry": entry, "entry_desertion_no": entry_desertion_no,
                                                      "tab": tab, "turn_count": 0})
            return s["turn_count"]

    def recent_turns(self, session_id, n) -> list[TurnRecord]:
        with self._lock:
            return list(self.turns.get(session_id, [])[-n:])

    def save_turn(self, rec: TurnRecord) -> None:
        with self._lock:
            self.turns.setdefault(rec.session_id, []).append(rec)
            self.sessions[rec.session_id]["turn_count"] = rec.turn_no

    def save_event(self, session_id, turn_no, event, target) -> None:
        with self._lock:
            if session_id not in self.sessions:
                raise SessionNotFound(str(session_id))
            self.events.append((session_id, turn_no, event, target))


class DbChatStore:
    """검색 API 와 따로 연결 묶음(2개)을 둔다. 기록 쓰기가 검색을 막지 않게(ops_store 와 같은 방식)."""

    def __init__(self, connect: Callable[[], Any], pool_size: int = 2):
        self._pool = ConnectionPool(connect, size=pool_size)

    def _run(self, fn: Callable[[Any], Any]) -> Any:
        import psycopg

        def guarded(conn):
            try:
                return fn(conn)
            except psycopg.errors.UndefinedTable as exc:
                raise ChatNotReady(str(exc).splitlines()[0]) from None

        return self._pool.run(guarded)

    def open_session(self, session_id, entry, entry_desertion_no, tab) -> int:
        # 같은 세션을 다시 열면 아무것도 바꾸지 않고(DO UPDATE 는 행을 돌려받기 위한 것) 지금 턴 수만 읽는다
        sql = ("INSERT INTO chat_session (session_id, entry, entry_desertion_no, tab) VALUES (%s, %s, %s, %s) "
               "ON CONFLICT (session_id) DO UPDATE SET session_id = EXCLUDED.session_id RETURNING turn_count")
        return self._run(lambda c: c.execute(sql, [session_id, entry, entry_desertion_no, tab]).fetchone()[0])

    def recent_turns(self, session_id, n) -> list[TurnRecord]:
        sql = (f"SELECT {', '.join(TURN_COLS)} FROM chat_turn WHERE session_id = %s "
               "ORDER BY turn_no DESC LIMIT %s")
        rows = self._run(lambda c: c.execute(sql, [session_id, n]).fetchall())
        return [_record(dict(zip(TURN_COLS, r))) for r in reversed(rows)]

    def save_turn(self, rec: TurnRecord) -> None:
        from psycopg.types.json import Jsonb

        row = asdict(rec)
        values = [Jsonb(row[k]) if k in _JSON_COLS and row[k] is not None else
                  list(row[k]) if isinstance(row[k], tuple) else row[k] for k in TURN_COLS]
        insert = (f"INSERT INTO chat_turn ({', '.join(TURN_COLS)}) VALUES ({', '.join(['%s'] * len(TURN_COLS))})")
        update = "UPDATE chat_session SET turn_count = %s, last_turn_at = now() WHERE session_id = %s"

        def write(c):
            with c.transaction():
                c.execute(insert, values)
                c.execute(update, [rec.turn_no, rec.session_id])

        self._run(write)

    def save_event(self, session_id, turn_no, event, target) -> None:
        import psycopg

        sql = "INSERT INTO chat_event (session_id, turn_no, event, target) VALUES (%s, %s, %s, %s)"
        try:
            self._run(lambda c: c.execute(sql, [session_id, turn_no, event, target]))
        except psycopg.errors.ForeignKeyViolation:
            raise SessionNotFound(str(session_id)) from None


def _record(row: dict[str, Any]) -> TurnRecord:
    for k in ("shown_desertion_nos", "suggestions"):
        row[k] = tuple(row[k] or ())
    row["answer"] = row["answer"] or []
    row["llm"] = row["llm"] or []
    row["conditions"] = row["conditions"] or {}
    return TurnRecord(**row)
