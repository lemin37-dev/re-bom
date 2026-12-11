"""하루 실행(bronze_run_id 하나)의 운영 기록을 모아 RDS 에 쓴다. DAG rescue_ingest 의 마지막 태스크 write_ops_summary.

    python -m rebom.common.ops_summary --run-id 20261127T030011-9c41a2 --env test            # 모아서 RDS 에 씀
    python -m rebom.common.ops_summary --run-id 20261127T030011-9c41a2 --env test --dry-run  # 쓰지 않고 JSON 만 출력
    python -m rebom.common.ops_summary --run-id latest --gold-only --env prod --gold-env prod # 가장 큰 순번 READY 발행의 Gold 만

rescue_ingest 끝(write_ops_summary)에는 글 임베딩·태깅이 아직 돌지 않았으므로, after_tagging 끝에서 --gold-only 로 다시
모은다(같은 실행·단계 줄은 덮어씀).

모으는 곳 (모두 이미 남는 기록이고, 없으면 그 단계는 skipped):
  bronze          bronze/rescue/raw/dt=/run_id=/manifest.json            구간별 total·received, API 오류 종류, 중단, 버린 행
                  state/rescue_state.json                                마지막 성공 실행(last_run_id)
  photo           bronze/rescue/image_runs/dt=/run_id=/manifest.json     bronze_run_id 가 같은 사진 실행의 저장·실패 칸
  silver_notice   ops/<env>/silver_notice/<run_id>.json                  Silver 가 멈추기 전에 남긴 건수·충돌 (storage/silver/ops_stats.py)
  silver_photo    발행 기록의 photo_journal_key (Silver 사진 처리 journal)    적용·보류 칸 수, 처리 시각
  silver_publish  <발행 prefix>/silver_<run_id>.json                     READY 발행 기록
  gold_<task>     Gold gold_run_input(publish_id) → gold_inference_log·gold_model_request_log 를 gold_run_id 로 집계
  gold_<태깅>      태깅은 gold_run_input 을 남기지 않고 Silver 발행이 아닌 현재 Silver 를 읽으므로, 이 발행 시각부터 다음 발행
                  시각 전까지 gold_inference_log·gold_model_request_log 에 남은 태깅 작업 기록을 작업별로 모은다
                  (태깅 DAG 는 발행 Asset 으로 돈다)
  스키마 관측      Glue 의 Silver·Gold 표 현재 schema-id·칼럼 → ops_schema_snapshot (바뀌었을 때만)
RDS 동기화 단계(rds_<route>)는 동기화가 끝날 때 스스로 쓴다(serving/sync/cli.py). Gold 실패 건은 복사하지 않는다.

모으다 한 곳이 실패해도 나머지는 쓰고, 운영 기록 쓰기가 실패해도 종료 코드는 0 이다(파이프라인을 멈추지 않음).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

from rebom.common import ops_log

DATA_BUCKET = "rebom-data-559987919299"
RAW_PREFIX = "bronze/rescue/raw"
IMAGE_RUNS_PREFIX = "bronze/rescue/image_runs"
PUBLISH_PREFIX = "bench_tmp/b-storage-test/publish"  # DAG SILVER_TEST_PUBLISH_PREFIX 와 같음
KST = timezone(timedelta(hours=9))
RUN_ID = re.compile(r"^(\d{4})(\d{2})(\d{2})T\d{6}-[0-9a-f]{6}$")
PHOTO_REASONS = {"not_found", "replaced_not_found"}
STATE_KEY = "state/rescue_state.json"  # 수집 상태 파일 (rescue_incremental.STATE_KEY 와 같음)


def run_dt(run_id: str) -> str:
    m = RUN_ID.fullmatch(run_id or "")
    if not m:
        raise ValueError(f"INVALID_RUN_ID: {run_id!r}")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


# ───────── 단계별로 줄 만들기 (S3·Iceberg 없이 시험할 수 있는 순수 함수) ─────────

# count_mismatch(받은 건수 ≠ totalCount)·dropped_row 는 정보로만 남긴다(evidence.info = true, 단계 상태를 warn 으로
# 만들지 않음). API 가 null 레코드를 세는 날처럼 매일 생겨 사람이 볼 일이 아니고, 사람이 볼 것은 그 때문에 종료를
# 확정하지 못한 보류 공고(reprocess_hold)다. 고정 날짜 예외 목록은 날짜가 바뀌어(11/27 확인) 두지 않는다.
INFO_REASONS = frozenset({"count_mismatch", "dropped_row"})
API_ERROR_REASONS = {"timeout": "api_timeout", "http_error": "api_http_error", "result_code": "api_result_error"}
PARTITION_REASONS = {"api_result_error": "api_result_error", "invalid_date": "invalid_partition",
                     "invalid_date_range": "invalid_partition", "invalid_count": "invalid_partition"}


def _part_key(p: Mapping[str, Any]) -> str:
    return f"{p.get('kind')} {p.get('start_date')}~{p.get('end_date')}"


def bronze_rows(env: str, manifest: Mapping[str, Any], *, manifest_key: str | None = None,
                state: Mapping[str, Any] | None = None):
    """수집 manifest → bronze 단계 줄과 실패 줄.

    실패 줄: 불완전 구간(원인별), 재시도한 API 오류(종류별, 받아냈으면 evidence.recovered), 중단, 버린 항목.
    정보(count_mismatch·dropped_row)와 재시도해서 받아낸 API 오류는 목록에는 남기되 단계 상태를 warn 으로 만들지 않는다.
    state: 수집 상태 파일(state/rescue_state.json). 마지막 성공 실행을 stats 에 남긴다.
    """
    run_id = manifest["run_id"]
    at = manifest.get("fetched_at") or ops_log.now()
    parts = manifest.get("partitions") or []
    files = manifest.get("files") or []
    failures, serious, infos = [], 0, 0

    def add(row, counts=True):
        nonlocal serious
        failures.append(row)
        serious += int(counts)

    for p in parts:
        key = _part_key(p)
        evidence = {k: p.get(k) for k in ("kind", "start_date", "end_date", "result_code", "total_count",
                                          "received_count", "dropped_count", "complete", "reason")}
        if not p.get("complete", True):
            raw = p.get("reason")
            reason = raw if raw in ops_log.REASON_CODES else PARTITION_REASONS.get(raw, "count_mismatch")
            info = reason in INFO_REASONS
            infos += int(info)
            add(ops_log.failure_row(
                env, run_id, "bronze", "partition", key, reason, observed_at=at,
                message=f"total {p.get('total_count')} / received {p.get('received_count')}",
                evidence={**evidence, "info": info}, evidence_ref=manifest_key), counts=not info)
        for kind, n in (p.get("api_errors") or {}).items():
            codes = n if isinstance(n, Mapping) else None
            total = sum(int(v) for v in codes.values()) if codes else int(n)
            recovered = bool(p.get("complete", True))
            detail = f"resultCode {', '.join(f'{c}×{v}' for c, v in sorted(codes.items()))}" if codes else f"{total}번"
            add(ops_log.failure_row(
                env, run_id, "bronze", "partition", key, API_ERROR_REASONS.get(kind, "api_http_error"),
                observed_at=at, attempts=total,
                message=f"{detail} · {'재시도해서 받음' if recovered else '구간 불완전'}",
                evidence={"kind": p.get("kind"), "start_date": p.get("start_date"), "end_date": p.get("end_date"),
                          "error": kind, "count": total, "codes": codes, "recovered": recovered},
                evidence_ref=manifest_key), counts=not recovered)
    aborted = manifest.get("status") == "aborted"
    if aborted:
        add(ops_log.failure_row(
            env, run_id, "bronze", "run", run_id, "aborted", observed_at=at, blocking=True,
            message="; ".join(manifest.get("warnings") or [])[:300], evidence_ref=manifest_key))
    dropped = int(manifest.get("dropped_count") or 0)
    if dropped:
        # null 레코드처럼 API 가 준 빈 항목. 정보로만 남긴다
        add(ops_log.failure_row(
            env, run_id, "bronze", "run", run_id, "dropped_row", observed_at=at,
            message=f"버린 항목 {dropped}건", evidence={"dropped_count": dropped, "info": True},
            evidence_ref=manifest_key), counts=False)
    status = "failed" if aborted else ("warn" if serious else "ok")
    last = (state or {}).get("last_run_id")
    stage = ops_log.stage_row(
        env, run_id, "bronze", status, started_at=at,
        input_count=sum(int(p.get("total_count") or 0) for p in parts),
        output_count=sum(int(f.get("record_count") or 0) for f in files),
        failed_count=serious,
        stats={"mode": manifest.get("mode"), "calls": manifest.get("calls"), "run_status": manifest.get("status"),
               "duplicate_count": manifest.get("duplicate_count"), "dropped_count": dropped,
               "files": {f.get("kind"): f.get("record_count") for f in files},
               "incomplete_partitions": sum(1 for p in parts if not p.get("complete", True)),
               "info_partitions": infos, "api_errors": manifest.get("api_errors") or {},
               "last_success_run_id": last, "last_success_at": run_started_at(last),
               "last_enupd": (state or {}).get("last_enupd")},
        code_version=manifest.get("code_version"))
    return stage, failures


def run_started_at(run_id: str | None) -> str | None:
    """수집 run_id(YYYYMMDDTHHMMSS-xxxxxx, KST 시각)의 시작 시각. 형식이 다르면 None."""
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})-[0-9a-f]{6}", run_id or "")
    if not m:
        return None
    y, mo, d, h, mi, se = m.groups()
    return f"{y}-{mo}-{d}T{h}:{mi}:{se}+09:00"


def photo_rows(env: str, manifest: Mapping[str, Any], *, manifest_key: str | None = None):
    run_id = manifest["bronze_run_id"]
    at = manifest.get("updated_at") or manifest.get("generated_at") or ops_log.now()
    failures = []
    for item in manifest.get("failed") or []:
        reason = item.get("reason")
        if reason not in PHOTO_REASONS:
            reason = "gave_up" if item.get("status") == "gave_up" else "download_failed"
        failures.append(ops_log.failure_row(
            env, run_id, "photo", "photo_slot", f"{item.get('desertionNo')}#{item.get('slot')}", reason,
            observed_at=at, attempts=item.get("attempts"), message=item.get("reason"),
            evidence={k: item.get(k) for k in ("desertionNo", "slot", "status", "reason", "attempts", "version")},
            evidence_ref=manifest_key))
    counts = manifest.get("counts") or {}
    status = {"aborted": "failed", "in_progress": "failed"}.get(manifest.get("status"), "warn" if failures else "ok")
    stage = ops_log.stage_row(
        env, run_id, "photo", status, started_at=manifest.get("generated_at") or at, finished_at=at,
        input_count=counts.get("to_process"), output_count=counts.get("stored"),
        failed_count=counts.get("failed", len(failures)),
        stats={"photo_run_id": manifest.get("run_id"), "counts": counts},
        code_version=manifest.get("code_version"))
    return stage, failures


def silver_notice_rows(env: str, run_id: str, stats: Mapping[str, Any], *, stats_key: str | None = None):
    at = stats.get("observed_at") or ops_log.now()
    failures = []
    if not stats.get("ready"):
        for c in stats.get("conflicts") or []:
            reason = c.get("reason")
            if stats.get("stage") == "STATUS_HISTORY" or reason not in ops_log.REASON_CODES:
                reason = "status_history_conflict"
            failures.append(ops_log.failure_row(
                env, run_id, "silver_notice", "animal", c.get("desertion_no") or run_id, reason, observed_at=at,
                blocking=True, message=f"sources: {', '.join(c.get('sources') or [])}",
                evidence={"sources": c.get("sources"), "stage": stats.get("stage"), "detail": c.get("reason")},
                evidence_ref=stats_key))
        stage = ops_log.stage_row(env, run_id, "silver_notice", "failed", started_at=at, failed_count=len(failures),
                                  stats={"stage": stats.get("stage")})
        return stage, failures
    holds = stats.get("parse_hold") or {}
    hold_total = sum(sum(v.values()) for v in holds.values())
    stage = ops_log.stage_row(
        env, run_id, "silver_notice", "warn" if hold_total else "ok", started_at=at,
        input_count=stats.get("total_input"),  # 2026-12-08 전 기록에는 없음
        output_count=int(stats.get("insert_count") or 0) + int(stats.get("update_count") or 0), failed_count=0,
        stats={k: stats.get(k) for k in ("total_input", "unique_count", "unchanged_count",
                                         "insert_count", "update_count", "history_count", "transitions",
                                         "actual_closed_count", "inferred_closed_count", "lookup_deferred_count",
                                         "event_conflict_count", "parse_hold")})
    return stage, failures


def silver_photo_rows(env: str, run_id: str, journal: Mapping[str, Any], *, journal_key: str | None = None):
    """Silver 사진 처리 journal → silver_photo 단계 줄. 입력 = 적용 + 보류 칸, 보류(다운로드 실패 칸)는 failed_count.
    보류 칸은 사진 단계(photo)의 실패 줄과 같은 칸이라 실패 줄을 따로 만들지 않는다."""
    applied, held = int(journal.get("applied_count") or 0), int(journal.get("failed_count") or 0)
    at = journal.get("processed_at") or ops_log.now()
    partial = journal.get("processing_status") != "APPLIED"
    return ops_log.stage_row(
        env, run_id, "silver_photo", "warn" if (held or partial or journal.get("needs_review")) else "ok",
        started_at=at, finished_at=at, input_count=applied + held, output_count=applied, failed_count=held,
        stats={"photo_run_id": journal.get("run_id"), "journal_key": journal_key,
               **{k: journal.get(k) for k in ("manifest_status", "processing_status", "needs_review",
                                              "current_snapshot_id")}})



EVENTS_PREFIX = "silver/rescue/events"


def reprocess_rows(env: str, run_id: str, events: Mapping[str, Any], *, events_key: str | None = None):
    """Silver 이벤트 manifest 의 보류 공고(reprocess_ids) → silver_notice 실패 줄(공고마다 한 줄, reprocess_hold).
    보류 = 구간이 불완전(count_mismatch)한데 번호 조회로도 종료를 확인하지 못해 보호중으로 둔 공고. 사람이 볼 대상이다."""
    at = events.get("generated_at") or ops_log.now()
    return [ops_log.failure_row(
        env, run_id, "silver_notice", "animal", str(no), "reprocess_hold", observed_at=at,
        message="구간 불완전 + 번호 조회 실패 → 보호중 유지, 다음 실행에서 다시 확인",
        evidence={"source": "silver_events"}, evidence_ref=events_key)
        for no in events.get("reprocess_ids") or []]


def publish_rows(env: str, run_id: str, record: Mapping[str, Any]):
    return ops_log.stage_row(
        env, run_id, "silver_publish", "ok", started_at=record.get("published_at") or ops_log.now(),
        publish_id=record.get("publish_id"),
        stats={k: record.get(k) for k in ("publish_seq", "notice_snapshot_id", "photo_snapshot_id", "photo_run_id",
                                          "notice_table", "photo_table")})


def gold_rows(env: str, run_id: str, run_inputs: Iterable[Mapping[str, Any]],
              inference: Iterable[Mapping[str, Any]], requests: Iterable[Mapping[str, Any]]):
    """gold_run_input 한 행 = 단계 하나. 처리 상태별 건수와 호출 수·비용·지연."""
    by_run: dict[str, Counter] = defaultdict(Counter)
    last: dict[str, Any] = {}
    for row in inference:
        gid = row.get("gold_run_id")
        by_run[gid][row.get("status") or "UNKNOWN"] += 1
        at = row.get("gold_updated_at")
        if at is not None and (gid not in last or at > last[gid]):
            last[gid] = at
    calls: dict[str, dict[str, Any]] = defaultdict(lambda: {"calls": 0, "errors": 0, "cost_usd": 0.0, "latency": [],
                                                              "models": Counter()})
    for row in requests:
        c = calls[row.get("gold_run_id")]
        c["calls"] += 1
        c["errors"] += int((row.get("status") or "OK") != "OK")
        c["cost_usd"] += float(row.get("cost_usd") or 0)
        if row.get("latency_ms") is not None:
            c["latency"].append(int(row["latency_ms"]))
        c["models"][f"{row.get('requested_model')} → {row.get('response_model')}"] += 1
    stages = []
    for ri in sorted(run_inputs, key=lambda r: str(r.get("started_at"))):
        gid, task = ri["gold_run_id"], ri["task"]
        counts, c = by_run.get(gid, Counter()), calls.get(gid)
        failed = sum(counts[s] for s in ("FAILED", "BAD_IMAGE", "READ_ERROR", "SHA_MISMATCH"))
        lat = sorted(c["latency"]) if c else []
        stats = {"version": ri.get("version"), "status_counts": dict(counts)}
        if c:
            stats.update({"calls": c["calls"], "call_errors": c["errors"], "cost_usd": round(c["cost_usd"], 6),
                          "latency_p50_ms": lat[len(lat) // 2] if lat else None,
                          "latency_p95_ms": lat[min(len(lat) - 1, int(len(lat) * 0.95))] if lat else None,
                          "models": dict(c["models"])})
        stages.append(ops_log.stage_row(
            env, run_id, f"gold_{task}", "warn" if failed else "ok",
            started_at=_iso(ri.get("started_at")) or ops_log.now(), finished_at=_iso(last.get(gid)),
            publish_id=ri.get("publish_id"), gold_run_id=gid, input_count=sum(counts.values()),
            output_count=counts.get("OK", 0), failed_count=failed, stats=stats))
    return stages


# 발행 시각 창으로 모으는 Gold 작업: 태깅 + 글 카드 LLM 정리(text_card, embed_text 안에서 돌고 gold_run_input 을 남기지
# 않음, 12-09 추가). 글 임베딩(text_embedding)은 gold_run_input 이 있어 collect_gold 가 모은다.
TAG_TASKS = ("photo_trait", "photo_breed", "photo_cat_trait", "text_personality", "text_health", "text_card")
FAILED_STATUSES = ("FAILED", "BAD_IMAGE", "READ_ERROR", "SHA_MISMATCH")


def _iso(v: Any) -> str | None:
    return v.isoformat() if hasattr(v, "isoformat") else v


def tag_rows(env: str, run_id: str, publish_id: str, inference: Iterable[Mapping[str, Any]],
             requests: Iterable[Mapping[str, Any]]):
    """발행 시각 창 안의 태깅 기록 → gold_<작업> 단계 줄 (작업 하나 = 줄 하나, 그 창에 돈 태깅 실행을 합친다).
    input = 그 창에 처리 기록이 남은 대상, output = 실패가 아닌 것(OK 와 NO_RESULT·NO_TEXT·NO_PHOTO 같은 '태그 없음'
    판정), failed = 실패 상태. 시작·끝은 요청·처리 기록의 처음·마지막 시각.
    요청 기록의 task 가 작업 이름이 아니면(글 태깅은 한 요청으로 성격·건강을 같이 묻고 task=text_jev) gold_run_id 가 같은
    작업들에 같이 붙이고 stats.shared_request_tasks 에 적는다(비용이 작업마다 겹쳐 보임)."""
    by_task: dict[str, dict[str, Any]] = defaultdict(lambda: {"status": Counter(), "runs": set(), "versions": set(),
                                                               "first": None, "last": None, "calls": 0, "errors": 0,
                                                               "cost_usd": 0.0, "latency": [], "models": Counter()})

    def span(t, at):
        if at is not None:
            t["first"] = at if t["first"] is None or at < t["first"] else t["first"]
            t["last"] = at if t["last"] is None or at > t["last"] else t["last"]

    tasks_of_run: dict[str, set[str]] = defaultdict(set)
    for row in inference:
        if row.get("task") not in TAG_TASKS:
            continue
        t = by_task[row.get("task")]
        t["status"][row.get("status") or "UNKNOWN"] += 1
        t["runs"].add(row.get("gold_run_id"))
        tasks_of_run[row.get("gold_run_id")].add(row.get("task"))
        t["versions"].add(row.get("version"))
        span(t, row.get("gold_updated_at"))
    for row in requests:
        task = row.get("task")
        targets = [task] if task in TAG_TASKS else sorted(tasks_of_run.get(row.get("gold_run_id"), ()))
        for name in targets:
            t = by_task[name]
            if task not in TAG_TASKS:
                t.setdefault("shared", set()).add(task)
            t["calls"] += 1
            t["errors"] += int((row.get("status") or "OK") != "OK")
            t["cost_usd"] += float(row.get("cost_usd") or 0)
            if row.get("latency_ms") is not None:
                t["latency"].append(int(row["latency_ms"]))
            t["models"][f"{row.get('requested_model')} → {row.get('response_model')}"] += 1
            span(t, row.get("requested_at"))
    stages = []
    for task in sorted(by_task):
        t = by_task[task]
        counts, lat = t["status"], sorted(t["latency"])
        failed = sum(counts[s] for s in FAILED_STATUSES)
        runs = sorted(r for r in t["runs"] if r)
        stages.append(ops_log.stage_row(
            env, run_id, f"gold_{task}", "warn" if failed else "ok",
            started_at=_iso(t["first"]) or ops_log.now(), finished_at=_iso(t["last"]), publish_id=publish_id,
            gold_run_id=runs[-1] if len(runs) == 1 else None, input_count=sum(counts.values()),
            output_count=sum(counts.values()) - failed, failed_count=failed,
            stats={"versions": sorted(v for v in t["versions"] if v), "gold_run_ids": runs,
                   **({"shared_request_tasks": sorted(t["shared"])} if t.get("shared") else {}),
                   "status_counts": dict(counts), "calls": t["calls"], "call_errors": t["errors"],
                   "cost_usd": round(t["cost_usd"], 6),
                   "latency_p50_ms": lat[len(lat) // 2] if lat else None,
                   "latency_p95_ms": lat[min(len(lat) - 1, int(len(lat) * 0.95))] if lat else None,
                   "models": dict(t["models"]), "attribution": "publish_window"}))
    return stages


# ───────── 읽기 (S3 · Iceberg) ─────────

def _get_json(s3, bucket: str, key: str) -> dict[str, Any] | None:
    try:
        return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    except Exception as exc:  # noqa: BLE001 - 없는 단계는 skipped
        if type(exc).__name__ not in ("NoSuchKey",) and "NoSuchKey" not in str(exc) and "404" not in str(exc):
            print(f"OPS_SUMMARY_READ: {key}: {type(exc).__name__}: {str(exc)[:160]}", file=sys.stderr)
        return None


def _photo_manifest(s3, bucket: str, run_id: str) -> tuple[dict[str, Any] | None, str | None]:
    prefix = f"{IMAGE_RUNS_PREFIX}/dt={run_dt(run_id)}/"
    best, best_key = None, None
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            if not obj["Key"].endswith("/manifest.json"):
                continue
            m = _get_json(s3, bucket, obj["Key"])
            if m and m.get("bronze_run_id") == run_id and (best is None or
                                                            str(m.get("updated_at")) > str(best.get("updated_at"))):
                best, best_key = m, obj["Key"]
    return best, best_key


def _skipped(env: str, run_id: str, stage: str, why: str) -> dict[str, Any]:
    return ops_log.stage_row(env, run_id, stage, "skipped", started_at=ops_log.now(), stats={"why": why})


def latest_manifest_run(s3, bucket: str, dt: str) -> str | None:
    """그날(dt=YYYY-MM-DD) 수집 manifest 중 가장 늦은 실행 id. 중단(aborted)된 실행은 XCom 을 넘기지 않아서 이것으로 찾는다."""
    best, best_at = None, ""
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{RAW_PREFIX}/dt={dt}/"):
        for obj in page.get("Contents", []):
            m = re.search(r"/run_id=([^/]+)/manifest\.json$", obj["Key"])
            if m and RUN_ID.fullmatch(m.group(1)) and m.group(1)[:15] > best_at:  # 시작 시각(YYYYMMDDTHHMMSS)이 늦은 것
                best, best_at = m.group(1), m.group(1)[:15]
    return best


def collect_s3(s3, bucket: str, env: str, run_id: str, publish_prefix: str = PUBLISH_PREFIX):
    stages, failures = [], []
    key = f"{RAW_PREFIX}/dt={run_dt(run_id)}/run_id={run_id}/manifest.json"
    manifest = _get_json(s3, bucket, key)
    if manifest:
        st, fl = bronze_rows(env, manifest, manifest_key=key, state=_get_json(s3, bucket, STATE_KEY))
        stages.append(st)
        failures += fl
    else:
        stages.append(_skipped(env, run_id, "bronze", "manifest 없음"))
    if manifest and stages[-1].get("finished_at") is None:
        stages[-1]["finished_at"] = _last_modified(s3, bucket, key)  # manifest 에 끝 시각이 없어 파일 시각으로
    photo, pkey = _photo_manifest(s3, bucket, run_id)
    if photo:
        st, fl = photo_rows(env, photo, manifest_key=pkey)
        stages.append(st)
        failures += fl
    else:
        stages.append(_skipped(env, run_id, "photo", "사진 manifest 없음"))
    from rebom.storage.silver.ops_stats import stats_key

    skey = stats_key(env, run_id)
    stats = _get_json(s3, bucket, skey)
    if stats:
        st, fl = silver_notice_rows(env, run_id, stats, stats_key=skey)
        stages.append(st)
        failures += fl
    else:
        stages.append(_skipped(env, run_id, "silver_notice", "Silver 건수 기록 없음"))
    ekey = f"{EVENTS_PREFIX}/dt={run_dt(run_id)}/run_id={run_id}/manifest.json"
    events = _get_json(s3, bucket, ekey)
    holds = reprocess_rows(env, run_id, events, events_key=ekey) if events else []
    if holds:
        failures += holds
        st = next(x for x in stages if x["stage"] == "silver_notice")
        st["failed_count"] = int(st.get("failed_count") or 0) + len(holds)
        if st["status"] in ("ok", "skipped"):
            st["status"] = "warn"
    record = _get_json(s3, bucket, f"{publish_prefix.rstrip('/')}/silver_{run_id}.json")
    ready = bool(record and record.get("status") == "READY")
    jkey = (record or {}).get("photo_journal_key") if ready else None
    journal = _get_json(s3, bucket, jkey) if jkey else None
    stages.append(silver_photo_rows(env, run_id, journal, journal_key=jkey) if journal
                  else _skipped(env, run_id, "silver_photo", "발행 기록에 사진 journal 없음"))
    stages.append(publish_rows(env, run_id, record) if ready
                  else _skipped(env, run_id, "silver_publish", "READY 발행 없음"))
    return stages, failures


def _last_modified(s3, bucket: str, key: str) -> str | None:
    try:
        return _iso(s3.head_object(Bucket=bucket, Key=key)["LastModified"])
    except Exception:  # noqa: BLE001 - 시각이 없으면 화면에 소요 시간만 안 보인다
        return None


def publish_window(s3, bucket: str, publish_prefix: str, run_id: str) -> tuple[str | None, str | None]:
    """(이 발행의 published_at, 다음 READY 발행의 published_at). 이 발행이 없으면 (None, None)."""
    prefix = f"{publish_prefix.rstrip('/')}/"
    mine = _get_json(s3, bucket, f"{prefix}silver_{run_id}.json")
    if not mine or mine.get("status") != "READY" or not mine.get("published_at"):
        return None, None
    later = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{prefix}silver_"):
        for obj in page.get("Contents", []):
            m = re.search(r"/silver_([^/]+)\.json$", obj["Key"])
            if m and m.group(1) > run_id:  # run_id 는 시작 시각 순
                rec = _get_json(s3, bucket, obj["Key"])
                if rec and rec.get("status") == "READY" and rec.get("published_at"):
                    later.append(rec["published_at"])
    return mine["published_at"], min(later) if later else None


def latest_publish_run(s3, bucket: str, publish_prefix: str) -> str | None:
    """가장 큰 publish_seq 의 READY 발행의 bronze_run_id (after_tagging 의 --run-id latest)."""
    best = None
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{publish_prefix.rstrip('/')}/silver_"):
        for obj in page.get("Contents", []):
            if not obj["Key"].endswith(".json"):
                continue
            rec = _get_json(s3, bucket, obj["Key"])
            if rec and rec.get("status") == "READY" and (best is None or
                                                          int(rec.get("publish_seq") or 0) > int(best.get("publish_seq") or 0)):
                best = rec
    return (best or {}).get("bronze_run_id")


def collect_gold(catalog, gold_env, env: str, run_id: str, publish_id: str):
    from pyiceberg.expressions import EqualTo, In

    from rebom.common import gold_catalog as gc

    run_inputs = catalog.load_table(gold_env.table(gc.RUN_INPUT_TABLE)).scan(
        row_filter=EqualTo("publish_id", publish_id)).to_arrow().to_pylist()
    ids = sorted({r["gold_run_id"] for r in run_inputs})
    if not ids:
        return []
    inference = catalog.load_table(gold_env.table(gc.INFERENCE_LOG_TABLE)).scan(
        row_filter=In("gold_run_id", ids), selected_fields=("gold_run_id", "status", "gold_updated_at")).to_arrow().to_pylist()
    requests = catalog.load_table(gold_env.table(gc.REQUEST_LOG_TABLE)).scan(
        row_filter=In("gold_run_id", ids),
        selected_fields=("gold_run_id", "status", "cost_usd", "latency_ms", "requested_model", "response_model"),
    ).to_arrow().to_pylist()
    return gold_rows(env, run_id, run_inputs, inference, requests)


def collect_tags(catalog, gold_env, env: str, run_id: str, publish_id: str, since: str, until: str | None):
    """[since, until) 에 남은 태깅 작업의 처리·요청 기록 (publish_window)."""
    from pyiceberg.expressions import And, GreaterThanOrEqual, In, LessThan

    from rebom.common import gold_catalog as gc

    def window(col):
        f = GreaterThanOrEqual(col, since)
        return And(f, LessThan(col, until)) if until else f

    inference = catalog.load_table(gold_env.table(gc.INFERENCE_LOG_TABLE)).scan(
        row_filter=And(In("task", TAG_TASKS), window("gold_updated_at")),
        selected_fields=("task", "version", "status", "gold_run_id", "gold_updated_at")).to_arrow().to_pylist()
    runs = sorted({r["gold_run_id"] for r in inference if r.get("gold_run_id")})
    if not runs:
        return []
    # 요청 기록은 작업 이름이 아닐 수 있어(text_jev) 태깅 실행 id 로 고른다
    requests = catalog.load_table(gold_env.table(gc.REQUEST_LOG_TABLE)).scan(
        row_filter=And(In("gold_run_id", runs), window("requested_at")),
        selected_fields=("task", "status", "cost_usd", "latency_ms", "requested_at", "gold_run_id",
                         "requested_model", "response_model")).to_arrow().to_pylist()
    return tag_rows(env, run_id, publish_id, inference, requests)


def observed_tables(env: str, gold_env) -> list[tuple[str, str, str]]:
    """(층, 문서 표 이름, 실제 Glue 이름). Silver 는 environment_config, Gold 는 gold_catalog 기준."""
    from rebom.common import gold_catalog as gc
    from rebom.storage.silver.environment_config import get_silver_environment

    out = []
    silver = get_silver_environment(env)
    for doc, physical in (("silver_animal_notice", silver.notice_table),
                          ("silver_animal_status_history", silver.history_table),
                          ("silver_animal_image", silver.image_table),
                          ("silver_shelter", silver.shelter_table),
                          ("silver_shelter_detail", silver.shelter_detail_table)):
        out.append(("silver", doc, physical))
    for base in gc.schemas():
        out.append(("gold", base, gold_env.table(base)))
    out.append((
        "gold",
        "gold_shelter_serving",
        gold_env.table("gold_shelter_serving"),
    ))
    return out


def collect_schemas(catalog, env: str, run_id: str, tables: Iterable[tuple[str, str, str]]):
    rows, at = [], ops_log.now()
    for layer, doc, physical in tables:
        try:
            schema = catalog.load_table(physical).schema()
        except Exception as exc:  # noqa: BLE001 - 없는 표는 건너뜀 (화면에서 "표 없음")
            print(f"OPS_SUMMARY_SCHEMA: {physical}: {type(exc).__name__}", file=sys.stderr)
            continue
        cols = [(f.name, str(f.field_type)) for f in schema.fields]
        rows.append(ops_log.schema_row(env, layer, doc, physical, schema.schema_id, cols, observed_at=at,
                                       bronze_run_id=run_id))
    return rows


def s3_client(profile: str | None = None):
    import boto3

    session = boto3.Session(profile_name=profile) if profile else boto3.Session()
    return session.client("s3", region_name="ap-northeast-2")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run-id", required=True, help="Bronze 수집 실행 id. latest = 가장 큰 순번 READY 발행의 실행")
    ap.add_argument("--env", default="test", choices=ops_log.ENVS, help="Silver 환경 (기록의 env)")
    ap.add_argument("--gold-env", default="test", choices=("test", "prod"))
    ap.add_argument("--bucket", default=DATA_BUCKET)
    ap.add_argument("--publish-prefix", default=PUBLISH_PREFIX)
    ap.add_argument("--skip-gold", action="store_true")
    ap.add_argument("--gold-only", action="store_true",
                    help="Gold 단계(gold_<작업>)만 모은다. after_tagging 끝에서 글 임베딩·태깅을 덧붙일 때")
    ap.add_argument("--skip-schema", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="RDS 에 쓰지 않고 모은 줄만 출력")
    ap.add_argument("--profile", default=None, help="AWS 프로필 (PC). 파드는 노드 역할")
    ap.add_argument("--dt", default=None, help="실행 id 가 없을 때 manifest 를 찾을 수집일(YYYY-MM-DD, 기본 오늘 KST)")
    args = ap.parse_args(argv)

    s3 = s3_client(args.profile)
    if args.run_id == "latest":
        args.run_id = latest_publish_run(s3, args.bucket, args.publish_prefix)
        if not args.run_id:
            print(json.dumps({"run_id": "latest", "skipped": "READY 발행 없음"}, ensure_ascii=False))
            return 0
    if args.gold_only:
        args.skip_gold, args.skip_schema = False, True
    if not RUN_ID.fullmatch(args.run_id or ""):
        # 수집이 중단(aborted)·실패하면 XCom 이 없어 "None" 이 온다. 그날 manifest 가 있으면(중단) 그 실행을 기록하고,
        # 없으면(수집이 manifest 도 못 쓰고 실패) 쓸 것이 없다. 화면은 그날 bronze 줄이 없으면 "실행 안 됨"으로 본다.
        dt = args.dt or datetime.now(KST).strftime("%Y-%m-%d")
        found = latest_manifest_run(s3, args.bucket, dt)
        if not found:
            print(json.dumps({"run_id": args.run_id, "dt": dt, "skipped": "수집 실행 id·manifest 없음"},
                             ensure_ascii=False))
            return 0
        args.run_id, args.skip_gold, args.skip_schema = found, True, True
    stages, failures = ([], []) if args.gold_only else collect_s3(s3, args.bucket, args.env, args.run_id,
                                                                    args.publish_prefix)
    schemas, notes = [], []
    if not (args.skip_gold and args.skip_schema):
        try:
            from rebom.common.gold_catalog import get_gold_environment
            from rebom.storage.silver.aws_catalog import get_aws_catalog

            catalog, gold_env = get_aws_catalog(profile=args.profile), get_gold_environment(args.gold_env)
            if not args.skip_gold:
                publish_id = f"silver_{args.run_id}"
                stages += collect_gold(catalog, gold_env, args.env, args.run_id, publish_id)
                since, until = publish_window(s3, args.bucket, args.publish_prefix, args.run_id)
                if since:
                    stages += collect_tags(catalog, gold_env, args.env, args.run_id, publish_id, since, until)
            if not args.skip_schema:
                schemas = collect_schemas(catalog, args.env, args.run_id, observed_tables(args.env, gold_env))
        except Exception as exc:  # noqa: BLE001 - Gold·스키마를 못 읽어도 S3 쪽 기록은 쓴다
            notes.append(f"Gold·스키마 읽기 실패: {type(exc).__name__}: {str(exc)[:200]}")
    result: dict[str, Any] = {"run_id": args.run_id, "stages": len(stages), "failures": len(failures),
                              "schemas": len(schemas), "notes": notes}
    if args.dry_run:
        result.update({"stage_rows": stages, "failure_rows": failures, "schema_rows": schemas})
    else:
        result["written"] = ops_log.safe_write(stages=stages, failures=failures, schemas=schemas)
    print(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
