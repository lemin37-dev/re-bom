"""챗봇 대화 기록 90일 삭제(serving/chat/retention.py)와 012 마이그레이션의 CASCADE. DB 없이 돈다."""
from __future__ import annotations

import re
from pathlib import Path

from rebom.serving.chat import retention

MIGRATION = Path(__file__).resolve().parents[1] / "db" / "migrations" / "012_chat_log.sql"


class _Result:
    def __init__(self, count: int):
        self.rowcount = count

    def fetchone(self):
        return (self.rowcount,)


class FakeConn:
    def __init__(self, expired: int):
        self.expired = expired
        self.sql: list[str] = []
        self.closed = False

    def execute(self, sql: str):
        self.sql.append(sql)
        n = self.expired
        if sql.lstrip().upper().startswith("DELETE"):
            self.expired = 0
        return _Result(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True


def test_dry_run_counts_and_deletes_nothing(capsys):
    conn = FakeConn(expired=7)
    assert retention.main(["--dry-run"], connect=lambda: conn) == 0
    assert "7건" in capsys.readouterr().out
    assert conn.expired == 7
    assert not any("DELETE" in s.upper() for s in conn.sql)
    assert conn.closed


def test_run_deletes_sessions_older_than_90_days(capsys):
    conn = FakeConn(expired=3)
    assert retention.main([], connect=lambda: conn) == 0
    assert "3건 삭제" in capsys.readouterr().out
    assert conn.expired == 0
    sql, trace_sql = conn.sql
    assert re.fullmatch(r"DELETE FROM chat_session WHERE started_at < now\(\) - interval '90 days'", sql)
    assert re.fullmatch(r"DELETE FROM rewrite_trace WHERE created_at < now\(\) - interval '90 days'", trace_sql)


def test_turns_and_events_go_with_their_session():
    sql = MIGRATION.read_text(encoding="utf-8")
    for table in ("chat_turn", "chat_event"):
        body = re.search(rf"CREATE TABLE IF NOT EXISTS {table} \((.*?)\n\);", sql, re.S).group(1)
        assert re.search(r"session_id\s+uuid\s+NOT NULL REFERENCES chat_session \(session_id\) ON DELETE CASCADE", body), table
    assert "CREATE INDEX IF NOT EXISTS chat_session_started_at ON chat_session (started_at)" in sql
    assert "REFERENCES service_notice" not in sql  # 공고가 지워져도 대화 기록은 90일 남긴다
