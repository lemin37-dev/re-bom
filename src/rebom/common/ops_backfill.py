"""옛 운영 기록(ops_run_summary)의 빈 값을 이미 남아 있는 원본에서 다시 세어 채운다 (2026-12-09).

그날 실행이 적지 않은 값만 채우고, 이미 값이 있는 칸은 건드리지 않는다. 채운 줄은 stats.backfilled 에 표시한다.

  silver_notice      total_input·unique_count·unchanged_count   그 실행의 Bronze 원본(updated·list_notice·list_protect)
                     (12-09 09:49 PR #185 전 배포)                 줄 수·공고번호 수. 그대로 = 공고번호 수 − 신규 − 수정
  rds_notice_status  active_total (보호 중 공고, 재설계 전 배포)      공고 완료 기록의 Silver 스냅샷에서 보호중 공고 수
                                                                    (Iceberg 스냅샷이 정리된 날은 못 셈 → 건너뜀)
  gold_<태깅>        stats.models (모델명, 12-09 전 기록)과            --gold: ops_summary --gold-only 를 그 실행으로 다시 돌림
  gold_text_card     글 카드 LLM 정리 줄 (12-09 전엔 모으지 않음)

RDS photo_vector 의 '다룬 건수'는 화면(ops_day)이 옛 기록에서 바로 계산하므로 여기서 채우지 않는다.
RDS 의 신규·수정 구분(inserts)은 RDS 에 처음 들어온 시각이 없어 다시 셀 수 없다.

    python -m rebom.common.ops_backfill --env prod --since 2026-11-27 --profile rebom --dry-run   # 채울 값만 출력
    python -m rebom.common.ops_backfill --env prod --since 2026-11-27 --profile rebom              # RDS 에 씀 (사람)
    python -m rebom.common.ops_backfill --env prod --since 2026-11-27 --profile rebom --gold       # + 태깅 모델명
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from typing import Any, Callable, Iterable, Mapping

from rebom.common import ops_log
from rebom.common.ops_summary import DATA_BUCKET, RAW_PREFIX, TAG_TASKS, run_dt

NOTICE_KINDS = ("updated", "list_notice", "list_protect")  # storage/silver/prepare_notice_delta.NOTICE_KINDS 와 같음
PROTECTING = "PROTECTING"

SELECT_SQL = (
    "SELECT bronze_run_id, stage, status, input_count, stats FROM ops_run_summary "
    "WHERE env = %s AND left(bronze_run_id, 8) >= %s AND bronze_run_id ~ '^[0-9]{8}T' "
    "AND (stage IN ('silver_notice', 'rds_notice_status') OR stage LIKE 'gold\\_%%') ORDER BY bronze_run_id, stage"
)
UPDATE_SQL = (
    "UPDATE ops_run_summary SET stats = COALESCE(stats, '{}'::jsonb) || %s::jsonb, "
    "input_count = COALESCE(input_count, %s) WHERE env = %s AND bronze_run_id = %s AND stage = %s"
)


def _stats(row: Mapping[str, Any]) -> dict[str, Any]:
    s = row.get("stats")
    if isinstance(s, str):
        s = json.loads(s)
    return dict(s or {})


# ───────── 무엇을 채울지 (순수 함수) ─────────

def needs_silver(row: Mapping[str, Any]) -> bool:
    st = _stats(row)
    return row["stage"] == "silver_notice" and row.get("status") != "failed" and st.get("unique_count") is None


def needs_active(row: Mapping[str, Any]) -> bool:
    return row["stage"] == "rds_notice_status" and _stats(row).get("active_total") is None


def needs_models(row: Mapping[str, Any]) -> bool:
    return row["stage"][len("gold_"):] in TAG_TASKS and not _stats(row).get("models")


def bronze_counts(rows_by_kind: Mapping[str, Iterable[Mapping[str, Any]]]) -> dict[str, int]:
    """prepare_notice_delta 와 같은 방식: 세 출처의 줄 수(total_input)와 공고번호 수(unique_count)."""
    total, keys = 0, set()
    for kind in NOTICE_KINDS:
        for raw in rows_by_kind.get(kind) or ():
            total += 1
            key = str((raw or {}).get("desertionNo") or "").strip()
            if key:
                keys.add(key)
    return {"total_input": total, "unique_count": len(keys)}


def silver_patch(stats: Mapping[str, Any], counts: Mapping[str, int]) -> dict[str, Any]:
    """그대로 = 공고번호 수 − 신규 − 수정 (Silver 는 공고번호마다 신규·수정·그대로 중 하나로 나눈다)."""
    changed = int(stats.get("insert_count") or 0) + int(stats.get("update_count") or 0)
    return {"total_input": counts["total_input"], "unique_count": counts["unique_count"],
            "unchanged_count": max(counts["unique_count"] - changed, 0)}


def count_protecting(rows: Iterable[Mapping[str, Any]]) -> int:
    return sum(1 for r in rows if str(r.get("status_group") or "").strip() == PROTECTING)


def mark(patch: dict[str, Any], source: str) -> dict[str, Any]:
    return {**patch, "backfilled": {"at": ops_log.now(), "fields": sorted(patch), "source": source}}


# ───────── 읽기 (S3 · Iceberg) ─────────

def read_bronze(s3, bucket: str, run_id: str) -> dict[str, list[dict[str, Any]]] | None:
    """그 실행의 Bronze 공고 원본 세 파일. 하나라도 없으면 None (세지 않음)."""
    prefix = f"{RAW_PREFIX}/dt={run_dt(run_id)}/run_id={run_id}"
    out = {}
    for kind in NOTICE_KINDS:
        try:
            body = s3.get_object(Bucket=bucket, Key=f"{prefix}/{kind}.jsonl.gz")["Body"].read()
        except Exception:  # noqa: BLE001 - 없는 날은 건너뜀
            return None
        out[kind] = [json.loads(line) for line in gzip.decompress(body).decode("utf-8-sig").splitlines() if line.strip()]
    return out


def read_active(s3, catalog, bucket: str, completion_prefix: str, run_id: str) -> int:
    from rebom.serving.sync import inputs

    rec = inputs.notice_completion(s3, bucket, completion_prefix, run_id)
    rows = inputs.scan(catalog, rec["notice_table"], snapshot_id=rec["notice_snapshot_id"], fields=("status_group",))
    return count_protecting(rows)


# ───────── 실행 ─────────

def plan(rows: Iterable[Mapping[str, Any]], *, bronze: Callable[[str], Mapping | None],
         active: Callable[[str], int]) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """채울 줄 목록, 건너뛴 이유, --gold 로 다시 모을 실행 id."""
    updates, skipped, gold_runs = [], [], []
    for row in rows:
        run, stage = row["bronze_run_id"], row["stage"]
        try:
            if needs_silver(row):
                raw = bronze(run)
                if raw is None:
                    skipped.append(f"{run} silver_notice: Bronze 원본 없음")
                    continue
                patch = silver_patch(_stats(row), bronze_counts(raw))
                updates.append({"run": run, "stage": stage, "patch": mark(patch, "bronze_raw"),
                                "input_count": patch["total_input"]})
            elif needs_active(row):
                updates.append({"run": run, "stage": stage,
                                "patch": mark({"active_total": active(run)}, "silver_snapshot"), "input_count": None})
            elif needs_models(row) and run not in gold_runs:
                gold_runs.append(run)
        except Exception as exc:  # noqa: BLE001 - 한 날이 실패해도 나머지는 채움
            skipped.append(f"{run} {stage}: {type(exc).__name__}: {str(exc)[:160]}")
    # 글 카드 정리(text_card)는 12-09 전엔 모으지 않았다: Gold 기록은 있는데 gold_text_card 줄이 없는 실행도 다시 모은다
    stages: dict[str, set[str]] = {}
    for row in rows:
        stages.setdefault(row["bronze_run_id"], set()).add(row["stage"])
    for run, names in stages.items():
        if any(n.startswith("gold_") for n in names) and "gold_text_card" not in names and run not in gold_runs:
            gold_runs.append(run)
    return updates, skipped, sorted(gold_runs)


def gold_args(args: argparse.Namespace, run: str, publish_prefix: str) -> list[str]:
    """ops_summary --gold-only 인자. 발행 기록 경로는 Silver 환경의 것(ops_summary 기본값은 test 경로라 prod 는 태깅
    창을 못 찾아 태깅·글 카드 줄이 안 생긴다, 12-09)."""
    return ["--run-id", run, "--gold-only", "--env", args.env, "--gold-env", args.gold_env or args.env,
            "--bucket", args.bucket, "--publish-prefix", publish_prefix,
            *(["--profile", args.profile] if args.profile else [])]


def _rerun_gold(ops_summary, argv: list[str]) -> dict[str, Any]:
    """ops_summary 가 출력하는 JSON 에서 줄 수·쓰기 결과·메모만 남긴다."""
    import contextlib
    import io

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ops_summary.main(argv)
    try:
        out = json.loads(buf.getvalue())
    except ValueError:
        return {"output": buf.getvalue()[-500:]}
    return {k: out.get(k) for k in ("stages", "written", "notes")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", default="prod", choices=ops_log.ENVS, help="운영 기록 env (= Silver 환경)")
    ap.add_argument("--gold-env", default=None, choices=("test", "prod"), help="--gold 의 Gold 환경 (기본 --env)")
    ap.add_argument("--since", default="2026-11-27", help="이 날(KST, YYYY-MM-DD)부터의 실행")
    ap.add_argument("--bucket", default=DATA_BUCKET)
    ap.add_argument("--gold", action="store_true", help="모델명이 없는 태깅 기록을 ops_summary --gold-only 로 다시 모음")
    ap.add_argument("--dry-run", action="store_true", help="RDS 에 쓰지 않고 채울 값만 출력")
    ap.add_argument("--profile", default=None, help="AWS 프로필 (PC)")
    args = ap.parse_args(argv)

    from rebom.common.migrate import connect
    from rebom.common.ops_summary import s3_client
    from rebom.storage.silver.aws_catalog import get_aws_catalog
    from rebom.storage.silver.environment_config import get_silver_environment

    s3 = s3_client(args.profile)
    catalog = None
    silver = get_silver_environment(args.env)
    prefix = silver.notice_completion_prefix

    def active(run: str) -> int:
        nonlocal catalog
        catalog = catalog or get_aws_catalog(profile=args.profile)
        return read_active(s3, catalog, args.bucket, prefix, run)

    with connect() as conn:
        cur = conn.execute(SELECT_SQL, (args.env, args.since.replace("-", "")))
        cols = [d.name for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        updates, skipped, gold_runs = plan(rows, bronze=lambda r: read_bronze(s3, args.bucket, r), active=active)
        if not args.dry_run:
            with conn.transaction():
                for u in updates:
                    conn.execute(UPDATE_SQL, (json.dumps(u["patch"], ensure_ascii=False), u["input_count"],
                                              args.env, u["run"], u["stage"]))
    gold_done = []
    if args.gold and not args.dry_run:
        from rebom.common import ops_summary

        for run in gold_runs:
            gold_done.append({"run": run, **_rerun_gold(ops_summary, gold_args(args, run, silver.publish_prefix))})
    print(json.dumps({"env": args.env, "since": args.since, "dry_run": args.dry_run, "updates": updates,
                      "skipped": skipped, "gold_runs_missing_models": gold_runs, "gold_rerun": gold_done},
                     ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
