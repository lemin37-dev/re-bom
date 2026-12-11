"""챗봇 대화 기록 90일 보관: started_at 이 90일 지난 chat_session 을 지운다 (턴·이벤트는 012 의 ON DELETE CASCADE).
검색창 자연어 처리 기록(018 rewrite_trace)도 created_at 이 90일 지난 행을 함께 지운다. 표가 아직 없으면(018 적용 전) 건너뛴다.

    python -m rebom.serving.chat.retention --dry-run   # 지울 세션 수만 출력, 지우지 않음
    python -m rebom.serving.chat.retention             # 지움 (Airflow chat_retention DAG 가 매일)

접속은 검색 API 와 같다: REBOM_DB_DSN, 없으면 Secrets Manager(rebom.common.migrate.db_params, REBOM_DB_HOST·PORT 덮어쓰기).
"""
from __future__ import annotations

import argparse
import sys
from typing import Any, Callable

RETENTION_DAYS = 90
EXPIRED = f"started_at < now() - interval '{RETENTION_DAYS} days'"
COUNT_SQL = f"SELECT count(*) FROM chat_session WHERE {EXPIRED}"
DELETE_SQL = f"DELETE FROM chat_session WHERE {EXPIRED}"
TRACE_EXPIRED = f"created_at < now() - interval '{RETENTION_DAYS} days'"
TRACE_COUNT_SQL = f"SELECT count(*) FROM rewrite_trace WHERE {TRACE_EXPIRED}"
TRACE_DELETE_SQL = f"DELETE FROM rewrite_trace WHERE {TRACE_EXPIRED}"


def purge_expired(connect: Callable[[], Any], *, dry_run: bool) -> int:
    """지운(dry_run 이면 지울) 세션 수."""
    with connect() as conn:
        if dry_run:
            return conn.execute(COUNT_SQL).fetchone()[0]
        return conn.execute(DELETE_SQL).rowcount


def purge_rewrite_traces(connect: Callable[[], Any], *, dry_run: bool) -> int | None:
    """지운(dry_run 이면 지울) rewrite_trace 행 수. 표가 없으면 None."""
    import psycopg

    with connect() as conn:
        try:
            if dry_run:
                return conn.execute(TRACE_COUNT_SQL).fetchone()[0]
            return conn.execute(TRACE_DELETE_SQL).rowcount
        except psycopg.errors.UndefinedTable:
            return None


def main(argv: list[str] | None = None, connect: Callable[[], Any] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m rebom.serving.chat.retention", description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="지울 세션 수만 출력")
    args = parser.parse_args(argv)
    if connect is None:
        from rebom.common.config import get_settings
        from rebom.serving.db_repository import connect_from_settings

        connect = connect_from_settings(get_settings().db_dsn)
    n = purge_expired(connect, dry_run=args.dry_run)
    t = purge_rewrite_traces(connect, dry_run=args.dry_run)
    traces = "rewrite_trace 표 없음(018 적용 전)" if t is None else f"rewrite_trace {t}건"
    if args.dry_run:
        print(f"[dry-run] {RETENTION_DAYS}일 지난 chat_session {n}건, {traces} (지우지 않음)")
    else:
        print(f"{RETENTION_DAYS}일 지난 chat_session {n}건 삭제 (턴·이벤트는 CASCADE), {traces} 삭제")
    return 0


if __name__ == "__main__":
    sys.exit(main())
