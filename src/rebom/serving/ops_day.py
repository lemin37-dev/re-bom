"""운영 화면(/ops) 현황 탭의 날짜 기준 모양 (2026-12-09 재설계). 순수 함수라 DB 없이 시험한다.

날짜 = 수집 실행 id(bronze_run_id, KST)의 날짜. 하루에 실행이 여럿이면 단계마다 더한다:
건수는 합, 상태는 가장 나쁜 것, 종료 시각은 가장 늦은 것, 소요는 합, p50 은 호출 수 가중 평균, p95 는 최대.
전일 대비는 전날 같은 지표. 카드는 '이 단계가 다룬 건수' 하나와 결과 줄(신규·수정·빠짐·그대로·실패)만 낸다.
입력 → 출력 화살표는 쓰지 않는다(같은 실행의 입력·출력을 어제 → 오늘로 읽는 오해, 12-09).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping

RUN_ID = re.compile(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})-[0-9a-f]{6}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STATUS_RANK = {"failed": 4, "warn": 3, "ok": 2, "skipped": 1}
LAYERS = ("bronze", "silver", "gold", "rds")
BRONZE_STAGES = ("bronze", "photo")
SILVER_STAGES = ("silver_notice", "silver_photo")
RDS_STAGES = ("rds_notice_status", "rds_photo_vector", "rds_tag", "rds_text_vector")
# 매일 돌아야 하는 Gold 작업. 그날 수집 기록이 있는데 이 단계 줄이 없으면 '실행 기록 없음'(실패) 카드를 만든다(12-09 lemin:
# 없는 카드는 사람이 못 알아챔). text_card 는 새로 요약할 공고가 없으면 기록이 없으므로 글 임베딩도 없을 때만 빠짐으로 본다.
GOLD_STAGES = ("gold_image_embedding", "gold_text_embedding", "gold_text_card", "gold_photo_trait", "gold_photo_cat_trait",
               "gold_photo_breed", "gold_text_personality", "gold_text_health")
EXPECTED_STAGES = (*BRONZE_STAGES, *SILVER_STAGES, *GOLD_STAGES, *RDS_STAGES)
# 이 날짜 전에는 그 단계가 돌아도 운영 기록을 못 남겼다: after_tagging 의 tag·text_vector 동기화는 --publish-id 없이 돌아
# 실행 id 를 몰라 기록을 건너뜀(12-03~, PR #185 로 12-09 09:49 고침 → 12-10 실행부터). 이 전에 빠지면 실패가 아니라 '기록 안 남김'
RECORDED_SINCE = {"rds_tag": "2026-12-10", "rds_text_vector": "2026-12-10"}
DONE_HOUR_KST = 6  # 평소 04시 전에 끝난다. 오늘 이 시각 전이면 빠진 단계는 '아직'(pending)


def _json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, (datetime, date)) else value


def _dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def run_started(run_id: str | None) -> datetime | None:
    m = RUN_ID.fullmatch(run_id or "")
    if not m:
        return None
    y, mo, d, h, mi, s = m.groups()
    return datetime.fromisoformat(f"{y}-{mo}-{d}T{h}:{mi}:{s}+09:00")


def day_prefix(day: str) -> str:
    """'2026-12-09' → '20261209' (bronze_run_id 앞 8자리)."""
    if not DATE.fullmatch(day or ""):
        raise ValueError(f"날짜 형식 오류: {day!r}")
    return day.replace("-", "")


def prev_day(day: str) -> str:
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def _add(a: int | float | None, b: int | float | None) -> int | float | None:
    if a is None:
        return b
    if b is None:
        return a
    return a + b


def _num(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


# ───────── 단계 줄 → 카드 값 ─────────

def _times(row: Mapping[str, Any]) -> tuple[datetime | None, datetime | None]:
    """(시작, 끝). 수집 단계는 끝 시각이 따로 없어 기록 시각(started_at)을 끝, 실행 id 시각을 시작으로 본다."""
    started, finished = _dt(row.get("started_at")), _dt(row.get("finished_at"))
    if row["stage"] in BRONZE_STAGES and finished is None:
        return run_started(row.get("bronze_run_id")), started
    if finished is None:
        return None, started
    return started, finished


def _split(stats: Mapping[str, Any] | None) -> dict[str, int | None]:
    """RDS 동기화 plan stats → 신규·수정·빠짐·그대로. inserts 가 없는 옛 기록(12-09 전)은 신규·수정을 나누지 못해 None."""
    if not isinstance(stats, Mapping):
        return {"new": None, "updated": None, "removed": None, "unchanged": None, "changed": None}
    ups, ins = _num(stats.get("upserts")) or 0, _num(stats.get("inserts"))
    removed = _num(stats.get("deletes"))
    closed = _num(stats.get("closed_now"))
    if closed is not None:  # 공고: 보호중 → 종료가 '빠짐'(행은 남아 upserts 에 들어 있다)
        removed = closed
    updated = None if ins is None else max(ups - ins - (closed or 0), 0)
    return {"new": ins, "updated": updated, "removed": removed, "unchanged": _num(stats.get("unchanged")),
            "changed": ups + (_num(stats.get("deletes")) or 0)}


def _photo_seen(stats: Any) -> int | None:
    """silver_photos 를 적지 않은 옛 기록(12-09 09:49 전 배포): plan_photos 는 Silver 사진 칸마다 바꿈(upserts)·그대로
    (unchanged)·공고 없음(no_notice) 중 하나로 세므로, 셋을 더하면 읽은 Silver 사진 칸 수와 같다."""
    if not isinstance(stats, Mapping) or stats.get("unchanged") is None:
        return None
    return sum(_num(stats.get(k)) or 0 for k in ("upserts", "unchanged", "no_notice"))


def card_values(row: Mapping[str, Any], photo_counts: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """단계 줄 하나 → 카드의 '다룬 건수'(handled)와 결과(result). 결과 키는 단계마다 다르고 없는 값은 None('—')."""
    stage, stats = row["stage"], _json(row.get("stats")) or {}
    inp, out, failed = _num(row.get("input_count")), _num(row.get("output_count")), _num(row.get("failed_count"))
    if stage == "bronze":
        return {"handled": out, "result": {"received": out, "failed": failed,
                                           "duplicates": _num(stats.get("duplicate_count")),
                                           "dropped": _num(stats.get("dropped_count"))}}
    if stage == "photo":
        counts = stats.get("counts") or {}
        return {"handled": inp, "result": {"stored": out, "failed": failed, "new": _num(counts.get("new")),
                                           "replaced": _num(counts.get("replaced")),
                                           "retry": _num(counts.get("retry"))}}
    if stage == "silver_notice":
        new, upd, same = (_num(stats.get(k)) for k in ("insert_count", "update_count", "unchanged_count"))
        closed = _add(_num(stats.get("actual_closed_count")), _num(stats.get("inferred_closed_count")))
        handled = _num(stats.get("unique_count")) or inp
        if handled is None and None not in (new, upd, same):
            handled = new + upd + same
        return {"handled": handled, "result": {"new": new, "updated": upd, "removed": closed, "unchanged": same,
                                               "failed": failed}}
    if stage == "silver_photo":
        pc = photo_counts or {}
        return {"handled": inp, "result": {"new": _num(pc.get("new")), "updated": _num(pc.get("replaced")),
                                           "removed": None, "unchanged": None, "applied": out, "failed": failed}}
    if stage.startswith("gold_"):
        return {"handled": inp, "result": {"ok": out, "failed": failed}}
    if stage == "rds_notice_status":
        return {"handled": _num(stats.get("silver_rows")) or inp, "result": {**_split(stats.get("notice")),
                                                                              "failed": failed}}
    if stage == "rds_photo_vector":
        photo, vec = _split(stats.get("photo")), _split(stats.get("image_vector"))
        return {"handled": _num(stats.get("silver_photos")) or inp or _photo_seen(stats.get("photo")),
                "result": {**photo, "failed": failed, "vectorChanged": vec["changed"]}}
    if stage in ("rds_tag", "rds_text_vector"):
        key = "tag" if stage == "rds_tag" else "text_vector"
        return {"handled": _num(stats.get("gold_rows")) or inp, "result": {**_split(stats.get(key)), "failed": failed}}
    return {"handled": inp, "result": {"ok": out, "failed": failed}}


def _merge_result(a: dict[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(a)
    for k, v in b.items():
        out[k] = _add(out.get(k), v) if k in out else v
    return out


def _models(stats: Mapping[str, Any]) -> dict[str, int]:
    return {str(k): int(v) for k, v in (stats.get("models") or {}).items() if isinstance(v, (int, float))}


def _versions(stats: Mapping[str, Any]) -> set[str]:
    """Gold 단계의 결과 버전: 임베딩(gold_rows)은 version 하나, 태깅(tag_rows)은 versions 목록."""
    vs = stats.get("versions")
    vs = list(vs) if isinstance(vs, (list, tuple)) else []
    if stats.get("version"):
        vs.append(stats["version"])
    return {str(v) for v in vs if v}


def stage_cards(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """하루 단계 줄들 → 단계별 카드 하나 (여러 실행은 더한다)."""
    rows = list(rows)
    photo_counts: dict[str, dict] = {}
    for r in rows:
        if r["stage"] == "photo":
            photo_counts[r.get("bronze_run_id")] = (_json(r.get("stats")) or {}).get("counts") or {}
    cards: dict[str, dict[str, Any]] = {}
    for r in sorted(rows, key=lambda r: (r.get("bronze_run_id") or "", r["stage"])):
        stage, stats = r["stage"], _json(r.get("stats")) or {}
        values = card_values(r, photo_counts.get(r.get("bronze_run_id")))
        start, end = _times(r)
        dur = (end - start).total_seconds() if start and end and end >= start else None
        calls = _num(stats.get("calls"))
        c = cards.get(stage)
        if c is None:
            cards[stage] = c = {"stage": stage, "status": r["status"], "handled": values["handled"],
                                "result": values["result"], "finishedAt": end, "durationSec": dur,
                                "runIds": [], "publishSeq": None, "calls": calls,
                                "costUsd": stats.get("cost_usd"), "p50Ms": None, "p95Ms": None, "_p50w": [],
                                "models": _models(stats), "versions": set()}
        else:
            if STATUS_RANK.get(r["status"], 0) > STATUS_RANK.get(c["status"], 0):
                c["status"] = r["status"]
            c["handled"] = _add(c["handled"], values["handled"])
            c["result"] = _merge_result(c["result"], values["result"])
            c["durationSec"] = _add(c["durationSec"], dur)
            if end and (c["finishedAt"] is None or end > c["finishedAt"]):
                c["finishedAt"] = end
            c["calls"] = _add(c["calls"], calls)
            c["costUsd"] = _add(c["costUsd"], stats.get("cost_usd"))
            for m, n in _models(stats).items():
                c["models"][m] = c["models"].get(m, 0) + n
        c["versions"] |= _versions(stats)
        c["runIds"].append(r.get("bronze_run_id"))
        if stage == "silver_publish" and stats.get("publish_seq") is not None:
            c["publishSeq"] = stats.get("publish_seq")
        p50, p95 = stats.get("latency_p50_ms"), stats.get("latency_p95_ms")
        if p50 is not None:
            c["_p50w"].append((p50, calls or 1))
        if p95 is not None:
            c["p95Ms"] = max(c["p95Ms"] or 0, p95)
        if stage == "rds_notice_status" and stats.get("active_total") is not None:
            c["activeTotal"] = stats["active_total"]  # 정렬 순서상 마지막(가장 늦은) 실행 값이 남는다
    for c in cards.values():
        w = c.pop("_p50w")
        total = sum(n for _, n in w)
        c["p50Ms"] = round(sum(p * n for p, n in w) / total) if total else None
        c["finishedAt"] = _iso(c["finishedAt"])
        c["versions"] = sorted(c["versions"])
        c["durationSec"] = round(c["durationSec"]) if c["durationSec"] is not None else None
        if c["costUsd"] is not None:
            c["costUsd"] = round(float(c["costUsd"]), 6)
    return cards


# ───────── SILVER 배지 ─────────

def silver_badge(cards: Mapping[str, Mapping[str, Any]], blocking_silver: int) -> dict[str, Any]:
    """발행 카드 대신 SILVER 배지: published(발행 완료) · rds_behind(발행했는데 RDS 공고 반영이 안 됨) · blocked(발행 차단)
    · pending(정제는 됐고 발행 전) · none(그날 정제 기록 없음). 순번(publishSeq)은 툴팁용."""
    pub = cards.get("silver_publish")
    notice = cards.get("silver_notice")
    if pub is None:
        if notice is None:
            return {"state": "none", "publishSeq": None}
        if notice.get("status") == "failed" or blocking_silver:
            return {"state": "blocked", "publishSeq": None}
        return {"state": "pending", "publishSeq": None}  # 정제는 됐고 아직 발행 전
    rds = cards.get("rds_notice_status")
    behind = rds is None or rds.get("status") == "failed" or \
        set(pub.get("runIds") or ()) - set((rds or {}).get("runIds") or ())
    return {"state": "rds_behind" if behind else "published", "publishSeq": pub.get("publishSeq")}


# ───────── 실패 원인 ─────────

def day_reasons(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """(실행, 단계, 원인) 별 건수 → (단계, 원인) 별로 더한다. runIds 는 드릴다운용(가장 늦은 것이 마지막)."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        key = (r["stage"], r["reason_code"])
        count, known, recovered = int(r["count"]), int(r.get("known_exception") or 0), int(r.get("recovered") or 0)
        o = out.setdefault(key, {"stage": key[0], "reasonCode": key[1], "count": 0, "blocking": 0,
                                 "knownException": 0, "recovered": 0, "actionable": 0, "runIds": []})
        o["count"] += count
        o["blocking"] += int(r.get("blocking") or 0)
        o["knownException"] += known
        o["recovered"] += recovered
        o["actionable"] += count - known - recovered
        if r.get("bronze_run_id") and r["bronze_run_id"] not in o["runIds"]:
            o["runIds"].append(r["bronze_run_id"])
    for o in out.values():
        o["runIds"].sort()
    return sorted(out.values(), key=lambda o: (-o["blocking"], -o["actionable"], -o["count"], o["stage"]))


# ───────── 하루 화면 ─────────

def _kpis(cards: Mapping[str, Mapping[str, Any]], reasons: list[dict[str, Any]]) -> dict[str, Any]:
    gold = [c for s, c in cards.items() if s.startswith("gold_")]
    cost = None
    for c in gold:
        cost = _add(cost, c.get("costUsd"))
    return {
        "failures": sum(r["actionable"] for r in reasons),
        "blocking": sum(r["blocking"] for r in reasons),
        "activeNotices": (cards.get("rds_notice_status") or {}).get("activeTotal"),
        "modelHandled": sum(c.get("handled") or 0 for c in gold) if gold else None,
        "modelFailed": sum((c.get("result") or {}).get("failed") or 0 for c in gold) if gold else None,
        "costUsd": round(cost, 4) if cost is not None else None,
    }


def _model_rows(cards: Mapping[str, Mapping[str, Any]], prev: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for stage in sorted(s for s in cards if s.startswith("gold_")):
        c, p = cards[stage], prev.get(stage) or {}
        rows.append({"stage": stage, "task": stage[len("gold_"):], "models": sorted(c.get("models") or {}),
                     "versions": list(c.get("versions") or []), "missing": bool(c.get("missing")), "handled": c.get("handled"), "failed": (c.get("result") or {}).get("failed"),
                     "calls": c.get("calls"), "p50Ms": c.get("p50Ms"), "p95Ms": c.get("p95Ms"),
                     "costUsd": c.get("costUsd"), "finishedAt": c.get("finishedAt"),
                     "durationSec": c.get("durationSec"), "status": c.get("status"),
                     "prevHandled": p.get("handled"), "prevCostUsd": p.get("costUsd")})
    return rows


def _notice_panel(cards: Mapping[str, Mapping[str, Any]], prev: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    rds = cards.get("rds_notice_status") or {}
    res = rds.get("result") or {}
    silver = (cards.get("silver_notice") or {}).get("result") or {}
    active, prev_active = rds.get("activeTotal"), (prev.get("rds_notice_status") or {}).get("activeTotal")
    return {"new": res.get("new"), "updated": res.get("updated"), "removed": res.get("removed"),
            "unchanged": res.get("unchanged"), "activeTotal": active, "prevActiveTotal": prev_active,
            "delta": active - prev_active if active is not None and prev_active is not None else None,
            "silverNew": silver.get("new"), "silverClosed": silver.get("removed")}


def layer_of(stage: str) -> str | None:
    if stage in BRONZE_STAGES:
        return "bronze"
    if stage.startswith("silver_"):
        return "silver"
    if stage.startswith("gold_"):
        return "gold"
    if stage.startswith("rds_"):
        return "rds"
    return None


def _order(stage: str) -> tuple[int, str]:
    fixed = (*BRONZE_STAGES, *SILVER_STAGES, *RDS_STAGES)
    return (fixed.index(stage), stage) if stage in fixed else (len(fixed), stage)


def missing_stages(cards: Mapping[str, Any]) -> list[str]:
    """그날 기록이 하나라도 있을 때, 있어야 하는데 줄이 없는 단계."""
    if not cards:
        return []
    out = [st for st in EXPECTED_STAGES if st not in cards]
    if "gold_text_card" in out and "gold_text_embedding" in cards:
        out.remove("gold_text_card")
    return out


def _missing_card(stage: str, status: str) -> dict[str, Any]:
    return {"stage": stage, "status": status, "missing": True, "handled": None,
            "result": {}, "finishedAt": None, "durationSec": None, "runIds": [], "publishSeq": None, "calls": None,
            "costUsd": None, "p50Ms": None, "p95Ms": None, "models": {}, "versions": []}


def day_view(day: str, rows: Iterable[Mapping[str, Any]], reason_rows: Iterable[Mapping[str, Any]],
             prev_rows: Iterable[Mapping[str, Any]], prev_reason_rows: Iterable[Mapping[str, Any]],
             *, still_running: bool = False) -> dict[str, Any]:
    """still_running: 오늘이고 아직 DONE_HOUR_KST 전 → 빠진 단계를 실패가 아니라 '아직'으로."""
    cards, prev_cards = stage_cards(rows), stage_cards(prev_rows)
    missing = []
    for st in missing_stages(cards):
        if day < RECORDED_SINCE.get(st, ""):
            cards[st] = _missing_card(st, "unrecorded")
            continue
        missing.append(st)
        cards[st] = _missing_card(st, "pending" if still_running else "failed")
    reasons, prev_reasons = day_reasons(reason_rows), day_reasons(prev_reason_rows)
    blocking_silver = sum(r["blocking"] for r in reasons if r["stage"].startswith("silver_"))
    layers: dict[str, dict[str, Any]] = {name: {"stages": []} for name in LAYERS}
    for stage in sorted(cards, key=_order):
        layer = layer_of(stage)
        if layer is None or stage == "silver_publish":
            continue
        c = dict(cards[stage])
        c["prevHandled"] = (prev_cards.get(stage) or {}).get("handled")
        layers[layer]["stages"].append(c)
    layers["silver"]["badge"] = silver_badge(cards, blocking_silver)
    run_ids = sorted({r for c in cards.values() for r in c.get("runIds") or () if r})
    kpis = {**_kpis(cards, reasons), "missingStages": 0 if still_running else len(missing)}
    return {"date": day, "prevDate": prev_day(day), "runIds": run_ids,
            "kpis": kpis, "prevKpis": _kpis(prev_cards, prev_reasons),
            "layers": layers, "reasons": reasons, "models": _model_rows(cards, prev_cards),
            "notices": _notice_panel(cards, prev_cards)}
