"""챗봇 대화 기록: MemoryChatStore 동작과 DbChatStore 가 보내는 SQL(가짜 연결, 실제 DB 없음)."""
from __future__ import annotations

import contextlib
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")

from rebom.serving.chat.store import (  # noqa: E402
    TURN_COLS, ChatNotReady, DbChatStore, MemoryChatStore, SessionNotFound, TurnRecord,
)

SID = uuid.UUID("3f1c2a9e-7b4d-4e0a-9c55-1d2e3f4a5b6c")


def record(turn_no: int, **kw) -> TurnRecord:
    base = dict(session_id=SID, turn_no=turn_no, user_text=f"말 {turn_no}", suggestion_id=None, focus_desertion_no=None,
                tab="dog", intent="search", conditions={"species": "dog", "regions": ["서울"]}, rest_text="순한",
                shown_desertion_nos=("1", "2"), answer=[{"text": "t", "evidence": ["a1.notice.sex"], "label": "공고"}],
                dropped_sentences=0, raw_answer={"sentences": []}, suggestions=("explain.why",), fallback_reason=None,
                llm=[{"step": "route"}], latency_ms=12)
    return TurnRecord(**(base | kw))


def test_memory_store_counts_turns_and_returns_recent_oldest_first():
    s = MemoryChatStore()
    assert s.open_session(SID, "panel", None, "dog") == 0
    for n in (1, 2, 3, 4):
        s.save_turn(record(n))
    assert s.open_session(SID, "detail", "999", "cat") == 4
    assert s.sessions[SID]["entry"] == "panel"  # 첫 요청 값만 남는다
    assert [t.turn_no for t in s.recent_turns(SID, 3)] == [2, 3, 4]
    s.save_event(SID, 4, "card_open", "1")
    with pytest.raises(SessionNotFound):
        s.save_event(uuid.uuid4(), 1, "panel_close", None)


class FakeConn:
    def __init__(self, results=(), error: Exception | None = None):
        self.sql, self.results, self.error, self.closed = [], list(results), error, False
        self.transactions = 0

    @contextlib.contextmanager
    def transaction(self):
        self.transactions += 1
        yield

    def execute(self, sql, params=()):
        self.sql.append((" ".join(sql.split()), list(params)))
        if self.error:
            raise self.error
        rows = self.results.pop(0) if self.results else []

        class Cur:
            def fetchone(self):
                return rows[0] if rows else None

            def fetchall(self):
                return rows

        return Cur()

    def close(self):
        self.closed = True


def store(conn: FakeConn) -> DbChatStore:
    return DbChatStore(lambda: conn)


def test_db_open_session_inserts_once_and_returns_turn_count():
    conn = FakeConn([[(7,)]])
    assert store(conn).open_session(SID, "detail", "448567202600123", "cat") == 7
    sql, args = conn.sql[0]
    assert sql.startswith("INSERT INTO chat_session (session_id, entry, entry_desertion_no, tab)")
    assert "ON CONFLICT (session_id) DO UPDATE" in sql and sql.endswith("RETURNING turn_count")
    assert args == [SID, "detail", "448567202600123", "cat"]


def test_db_recent_turns_reads_latest_and_reverses():
    rows = [tuple(record(n).__dict__[c] for c in TURN_COLS) for n in (5, 4)]
    rows[1] = tuple(None if c in ("raw_answer",) else list(v) if isinstance(v, tuple) else v
                    for c, v in zip(TURN_COLS, rows[1]))
    conn = FakeConn([rows])
    out = store(conn).recent_turns(SID, 2)
    assert [t.turn_no for t in out] == [4, 5]
    assert out[0].shown_desertion_nos == ("1", "2") and out[0].raw_answer is None
    sql, args = conn.sql[0]
    assert "FROM chat_turn WHERE session_id = %s ORDER BY turn_no DESC LIMIT %s" in sql and args == [SID, 2]


def test_db_save_turn_writes_turn_and_session_in_one_transaction():
    conn = FakeConn()
    store(conn).save_turn(record(3, fallback_reason="no_evidence"))
    assert conn.transactions == 1 and len(conn.sql) == 2
    (insert, values), (update, uargs) = conn.sql
    assert insert.startswith(f"INSERT INTO chat_turn ({', '.join(TURN_COLS)})")
    row = dict(zip(TURN_COLS, values))
    assert isinstance(row["conditions"], psycopg.types.json.Jsonb) and row["conditions"].obj["regions"] == ["서울"]
    assert isinstance(row["llm"], psycopg.types.json.Jsonb) and isinstance(row["answer"], psycopg.types.json.Jsonb)
    assert row["shown_desertion_nos"] == ["1", "2"] and row["suggestions"] == ["explain.why"]
    assert row["fallback_reason"] == "no_evidence" and row["turn_no"] == 3
    assert update == "UPDATE chat_session SET turn_count = %s, last_turn_at = now() WHERE session_id = %s"
    assert uargs == [3, SID]


def test_db_save_turn_keeps_null_raw_answer():
    conn = FakeConn()
    store(conn).save_turn(record(1, raw_answer=None))
    assert dict(zip(TURN_COLS, conn.sql[0][1]))["raw_answer"] is None


def test_db_event_and_errors():
    conn = FakeConn()
    store(conn).save_event(SID, 2, "tel_click", "448567202600123")
    assert conn.sql[0] == ("INSERT INTO chat_event (session_id, turn_no, event, target) VALUES (%s, %s, %s, %s)",
                           [SID, 2, "tel_click", "448567202600123"])
    with pytest.raises(SessionNotFound):
        store(FakeConn(error=psycopg.errors.ForeignKeyViolation("fk"))).save_event(SID, 1, "panel_close", None)
    with pytest.raises(ChatNotReady):
        store(FakeConn(error=psycopg.errors.UndefinedTable("relation \"chat_session\" does not exist"))).open_session(
            SID, "panel", None, None)
