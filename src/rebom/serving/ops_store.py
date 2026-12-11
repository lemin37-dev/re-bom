"""운영 화면(/ops)이 읽는 RDS 질의. 쓰기는 없다(기록은 rebom.common.ops_log 가 쓴다).

표: ops_run_summary · ops_failure · ops_schema_snapshot (마이그레이션 008·009), service_notice, schema_migrations,
information_schema.columns. 표가 아직 없으면(008 적용 전) OpsNotReady 를 낸다.
"""
from __future__ import annotations

from typing import Any, Callable, Sequence

from rebom.serving.db_pool import ConnectionPool

SUMMARY_COLS = ("bronze_run_id, publish_id, gold_run_id, stage, status, started_at, finished_at, input_count, "
                "output_count, failed_count, stats, code_version, created_at")
FAILURE_COLS = ("id, bronze_run_id, publish_id, stage, subject_type, subject_key, reason_code, message, attempts, "
                "evidence, evidence_ref, blocking, observed_at")
# 보류 공고(reprocess_hold)가 이 실행까지 며칠째인지: 같은 공고의 보류 줄이 남은 실행 날짜(run_id 앞 8자리)를 읽을 때 센다.
# 저장하지 않으므로 옛 줄을 고칠 일이 없다. 중간에 풀렸다가 다시 보류되면 그 날들도 합쳐 센다(보류가 드물어 단순하게).
HELD_COLS = ("CASE WHEN f.reason_code = 'reprocess_hold' THEN (SELECT count(DISTINCT left(o.bronze_run_id, 8)) "
             "FROM ops_failure o WHERE o.env = f.env AND o.reason_code = 'reprocess_hold' "
             "AND o.subject_key = f.subject_key AND o.bronze_run_id <= f.bronze_run_id) END AS held_days, "
             "CASE WHEN f.reason_code = 'reprocess_hold' THEN (SELECT min(left(o.bronze_run_id, 8)) "
             "FROM ops_failure o WHERE o.env = f.env AND o.reason_code = 'reprocess_hold' "
             "AND o.subject_key = f.subject_key) END AS held_since")

CHAT_COLS = ("session_id, turn_no, created_at, user_text, suggestion_id, focus_desertion_no, tab, intent, conditions, "
             "rest_text, shown_desertion_nos, dropped_sentences, fallback_reason, llm, latency_ms")
REWRITE_COLS = ("id, created_at, tab, input_text, source, fallback_reason, conditions, rest_text, changes, "
                "prompt_version, llm, latency_ms, flags")


class OpsNotReady(RuntimeError):
    """운영 기록 표가 없다(마이그레이션 008 적용 전)."""


class OpsStore:
    """운영 화면용 연결 묶음(2개). 검색 API 의 묶음과 따로 둬 운영 화면이 검색을 막지 않게 한다."""

    def __init__(self, connect: Callable[[], Any], pool_size: int = 2):
        self._pool = ConnectionPool(connect, size=pool_size)

    def rows(self, sql: str, args: Sequence[Any] = ()) -> list[dict[str, Any]]:
        import psycopg
        from psycopg.rows import dict_row

        def query(conn) -> list[dict[str, Any]]:
            try:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(sql, args)
                    return list(cur.fetchall())
            except psycopg.errors.UndefinedTable as exc:
                raise OpsNotReady(str(exc).splitlines()[0]) from None

        return self._pool.run(query)

    # ───────── 실행·단계 ─────────

    def latest_bronze(self, env: str) -> dict[str, Any] | None:
        rows = self.rows(f"SELECT {SUMMARY_COLS} FROM ops_run_summary WHERE env = %s AND stage = 'bronze' "
                         "ORDER BY bronze_run_id DESC LIMIT 1", (env,))
        return rows[0] if rows else None

    def last_success_bronze(self, env: str) -> dict[str, Any] | None:
        rows = self.rows(f"SELECT {SUMMARY_COLS} FROM ops_run_summary WHERE env = %s AND stage = 'bronze' "
                         "AND status IN ('ok', 'warn') ORDER BY bronze_run_id DESC LIMIT 1", (env,))
        return rows[0] if rows else None

    def run_stages(self, env: str, run_id: str) -> list[dict[str, Any]]:
        return self.rows(f"SELECT {SUMMARY_COLS} FROM ops_run_summary WHERE env = %s AND bronze_run_id = %s "
                         "ORDER BY started_at, stage", (env, run_id))

    def day_stages(self, env: str, prefix: str) -> list[dict[str, Any]]:
        """수집일(실행 id 앞 8자리 YYYYMMDD)이 같은 모든 실행의 단계 줄."""
        return self.rows(f"SELECT {SUMMARY_COLS} FROM ops_run_summary WHERE env = %s AND bronze_run_id LIKE %s "
                         "ORDER BY bronze_run_id, started_at, stage", (env, f"{prefix}T%"))

    def run_days(self, env: str, limit: int = 90) -> list[str]:
        """기록이 있는 수집일(YYYYMMDD), 최근 것 먼저."""
        rows = self.rows("SELECT DISTINCT left(bronze_run_id, 8) AS d FROM ops_run_summary WHERE env = %s "
                         "AND bronze_run_id ~ '^[0-9]{8}T' ORDER BY d DESC LIMIT %s", (env, limit))
        return [r["d"] for r in rows]

    # ───────── 실패 ─────────

    def day_failure_counts(self, env: str, prefix: str) -> list[dict[str, Any]]:
        return self.rows(
            "SELECT bronze_run_id, stage, reason_code, count(*) AS count, "
            "count(*) FILTER (WHERE blocking) AS blocking, "
            "count(*) FILTER (WHERE evidence->>'info' = 'true') AS info, "
            "count(*) FILTER (WHERE evidence->>'recovered' = 'true') AS recovered "
            "FROM ops_failure WHERE env = %s AND bronze_run_id LIKE %s "
            "GROUP BY bronze_run_id, stage, reason_code", (env, f"{prefix}T%"))

    def failure_counts(self, env: str, run_id: str) -> list[dict[str, Any]]:
        return self.rows(
            "SELECT stage, reason_code, count(*) AS count, "
            "count(*) FILTER (WHERE blocking) AS blocking, "
            "count(*) FILTER (WHERE evidence->>'info' = 'true') AS info, "
            "count(*) FILTER (WHERE evidence->>'recovered' = 'true') AS recovered "
            "FROM ops_failure WHERE env = %s AND bronze_run_id = %s "
            "GROUP BY stage, reason_code ORDER BY stage, count(*) DESC", (env, run_id))

    def failures(self, env: str, run_id: str, stage: str | None, reason_code: str | None, blocking_only: bool,
                 limit: int, offset: int) -> tuple[int, list[dict[str, Any]]]:
        where, args = ["env = %s", "bronze_run_id = %s"], [env, run_id]
        if stage:
            where.append("stage = %s")
            args.append(stage)
        if reason_code:
            where.append("reason_code = %s")
            args.append(reason_code)
        if blocking_only:
            where.append("blocking")
        cond = " AND ".join(where)
        total = self.rows(f"SELECT count(*) AS n FROM ops_failure WHERE {cond}", args)[0]["n"]
        rows = self.rows(f"SELECT {FAILURE_COLS}, {HELD_COLS} FROM ops_failure f WHERE {cond} "
                         "ORDER BY blocking DESC, stage, reason_code, subject_key LIMIT %s OFFSET %s",
                         [*args, limit, offset])
        return int(total), rows

    def animal_failures(self, env: str, desertion_no: str, limit: int = 200) -> list[dict[str, Any]]:
        """공고번호 하나의 실패 기록 (공고 대상 = 번호, 사진 칸 = 번호#칸)."""
        return self.rows(f"SELECT {FAILURE_COLS} FROM ops_failure WHERE env = %s "
                         "AND (subject_key = %s OR subject_key LIKE %s) ORDER BY observed_at DESC, id DESC LIMIT %s",
                         (env, desertion_no, f"{desertion_no}#%", limit))

    def animal_service_row(self, desertion_no: str) -> dict[str, Any] | None:
        rows = self.rows("SELECT n.desertion_no, n.status_group, n.process_state_raw, n.closed_transition_at, "
                         "n.visible_until, n.silver_publish_seq, n.synced_at, "
                         "(SELECT count(*) FROM service_notice_photo p WHERE p.desertion_no = n.desertion_no) AS photos, "
                         "(SELECT count(*) FROM service_notice_tag t WHERE t.desertion_no = n.desertion_no) AS tags "
                         "FROM service_notice n WHERE n.desertion_no = %s", (desertion_no,))
        return rows[0] if rows else None

    # ───────── 자연어·챗봇 추적 (012 chat_turn, 018 rewrite_trace) ─────────

    def _maybe(self, sql: str, args: Sequence[Any]) -> list[dict[str, Any]] | None:
        """표가 없으면(마이그레이션 적용 전) None."""
        try:
            return self.rows(sql, args)
        except OpsNotReady:
            return None

    def trace_rows(self, day: str, limit: int = 2000) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]] | None]:
        """KST 하루(day = YYYY-MM-DD)의 챗봇 턴·Rewrite 기록 (최근 것 먼저). 표가 없으면 그쪽은 None."""
        span = "created_at >= (%s::date)::timestamp AT TIME ZONE 'Asia/Seoul' " \
               "AND created_at < (%s::date + 1)::timestamp AT TIME ZONE 'Asia/Seoul'"
        chat = self._maybe(f"SELECT {CHAT_COLS} FROM chat_turn WHERE {span} ORDER BY created_at DESC LIMIT %s",
                           (day, day, limit))
        rewrite = self._maybe(f"SELECT {REWRITE_COLS} FROM rewrite_trace WHERE {span} "
                              "ORDER BY created_at DESC LIMIT %s", (day, day, limit))
        return chat, rewrite

    def trace_one(self, kind: str, trace_id: str) -> dict[str, Any] | None:
        if kind == "chat":
            session, _, turn = trace_id.rpartition(":")
            if not session or not turn.isdigit():
                return None
            rows = self.rows(f"SELECT {CHAT_COLS}, answer, raw_answer, suggestions FROM chat_turn "
                             "WHERE session_id::text = %s AND turn_no = %s", (session, int(turn)))
        else:
            if not trace_id.isdigit():
                return None
            rows = self.rows(f"SELECT {REWRITE_COLS} FROM rewrite_trace WHERE id = %s", (int(trace_id),))
        return rows[0] if rows else None

    # ───────── 스키마 ─────────

    def schema_snapshots(self, env: str) -> list[dict[str, Any]]:
        """표마다 가장 최근 관측과 지금까지 바뀐 횟수."""
        return self.rows(
            "SELECT DISTINCT ON (table_name) table_name, layer, physical_name, schema_id, fingerprint, columns, "
            "observed_at, bronze_run_id, count(*) OVER (PARTITION BY table_name) AS versions "
            "FROM ops_schema_snapshot WHERE env = %s ORDER BY table_name, observed_at DESC, id DESC", (env,))

    def rds_columns(self) -> list[dict[str, Any]]:
        return self.rows("SELECT table_name, column_name, data_type FROM information_schema.columns "
                         "WHERE table_schema = 'public' ORDER BY table_name, ordinal_position")

    def applied_migrations(self) -> list[dict[str, Any]]:
        try:
            return self.rows("SELECT filename, sha256, applied_at, applied_by, how FROM schema_migrations "
                             "ORDER BY filename")
        except OpsNotReady:
            return []
