"""운영 화면(/ops) '자연어·챗봇 추적' 탭의 모양 (2026-12-09). 순수 함수라 DB 없이 시험한다.

읽는 표: chat_turn(012) · rewrite_trace(018). 표가 없으면 그쪽은 ready=false.
'사람이 확인할 일'은 규칙으로 고른다:
  긴급  보안 의심(지시를 바꾸려는 말, trace_flags) · 모델 호출 실패(LLM status error)
  점검  답 생성·의도 분류 실패 fallback · 잘린 답(bad_answer) · 근거 검증에서 버린 문장 · 느린 응답 · 키 없음
  판단  근거 없음·범위 밖·공고 미선택·품종 자료 없음·턴 상한 · Rewrite 가 조건을 하나도 못 뽑음
"""
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Iterable, Mapping

from rebom.serving.trace_flags import INJECTION, injection_hits

SLOW_MS = 10_000
SEVERITY_RANK = {"urgent": 3, "check": 2, "judge": 1}
PROBLEMS: dict[str, tuple[str, str]] = {  # 코드 → (등급, 화면 문구)
    INJECTION: ("urgent", "보안 의심: 지시를 바꾸려는 말"),
    "llm_error": ("urgent", "모델 호출 실패"),
    "route_error": ("check", "의도 분류 실패로 고정 문구 답"),
    "answer_error": ("check", "답 생성 실패로 고정 문구 답"),
    "bad_answer": ("check", "모델 답이 잘리거나 깨짐"),
    "model_error": ("check", "Rewrite 모델 호출 실패로 원문 검색"),
    "no_key": ("check", "모델 키 없음"),
    "dropped": ("check", "근거 검증에서 버린 문장"),
    "slow": ("check", f"응답이 {SLOW_MS // 1000}초 넘게 걸림"),
    "no_evidence": ("judge", "근거가 없어 답하지 못함"),
    "out_of_scope": ("judge", "범위 밖 질문"),
    "no_focus": ("judge", "공고를 고르지 않고 공고 질문"),
    "no_breed": ("judge", "품종 자료에 없는 품종"),
    "turn_limit": ("judge", "세션 30턴 상한"),
    "no_conditions": ("judge", "Rewrite 가 조건을 하나도 뽑지 못함"),
}


def _json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, (datetime, date)) else value


def _calls(llm: Any) -> list[dict[str, Any]]:
    llm = _json(llm)
    if isinstance(llm, dict):
        return [llm]
    return [c for c in (llm or []) if isinstance(c, dict)]


def _cost(calls: list[dict[str, Any]]) -> float | None:
    costs = [float(c["cost_usd"]) for c in calls if isinstance(c.get("cost_usd"), (int, float))]
    return round(sum(costs), 6) if costs else None


def _has_conditions(cond: Any) -> bool:
    cond = _json(cond) or {}
    return any(v not in (None, "", [], ()) for v in cond.values()) if isinstance(cond, dict) else False


def chat_problems(row: Mapping[str, Any]) -> list[str]:
    calls = _calls(row.get("llm"))
    out = []
    if injection_hits(row.get("user_text")):
        out.append(INJECTION)
    if any(c.get("status") == "error" for c in calls):
        out.append("llm_error")
    if any(c.get("status") == "bad_answer" for c in calls):
        out.append("bad_answer")
    reason = row.get("fallback_reason")
    if reason in PROBLEMS:
        out.append(reason)
    if int(row.get("dropped_sentences") or 0) > 0:
        out.append("dropped")
    if (row.get("latency_ms") or 0) > SLOW_MS:
        out.append("slow")
    return list(dict.fromkeys(out))


def rewrite_problems(row: Mapping[str, Any]) -> list[str]:
    calls = _calls(row.get("llm"))
    out = []
    if INJECTION in (row.get("flags") or ()) or injection_hits(row.get("input_text")):
        out.append(INJECTION)
    if any(c.get("status") == "error" for c in calls):
        out.append("llm_error")
    reason = row.get("fallback_reason")
    if reason in ("model_error", "bad_answer", "no_key") and not (reason == "model_error" and "llm_error" in out):
        out.append(reason)
    if row.get("source") == "model" and not _has_conditions(row.get("conditions")):
        out.append("no_conditions")
    if (row.get("latency_ms") or 0) > SLOW_MS:
        out.append("slow")
    return list(dict.fromkeys(out))


def _severity(problems: list[str]) -> str | None:
    ranks = [PROBLEMS[p][0] for p in problems if p in PROBLEMS]
    return max(ranks, key=SEVERITY_RANK.get) if ranks else None


def chat_id(row: Mapping[str, Any]) -> str:
    return f"{row['session_id']}:{row['turn_no']}"


def _item(kind: str, tid: str, row: Mapping[str, Any], text: str, outcome: str, problems: list[str],
          calls: list[dict[str, Any]]) -> dict[str, Any]:
    return {"kind": kind, "id": tid, "at": _iso(row.get("created_at")), "text": text[:160], "tab": row.get("tab"),
            "outcome": outcome, "fallbackReason": row.get("fallback_reason"), "problems": problems,
            "severity": _severity(problems), "latencyMs": row.get("latency_ms"), "costUsd": _cost(calls),
            "conditions": _json(row.get("conditions")) or {}, "restText": row.get("rest_text") or ""}


def trace_items(chat: Iterable[Mapping[str, Any]], rewrite: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    items = []
    for r in chat:
        items.append(_item("chat", chat_id(r), r, r.get("user_text") or "", r.get("intent") or "", chat_problems(r),
                           _calls(r.get("llm"))))
    for r in rewrite:
        items.append(_item("rewrite", str(r["id"]), r, r.get("input_text") or "", r.get("source") or "",
                           rewrite_problems(r), _calls(r.get("llm"))))
    items.sort(key=lambda i: i["at"] or "", reverse=True)
    items.sort(key=lambda i: SEVERITY_RANK.get(i["severity"], 0), reverse=True)  # 안정 정렬: 문제 건 위, 그 안은 최근 먼저
    return items


def todos(items: Iterable[Mapping[str, Any]], samples: int = 5) -> list[dict[str, Any]]:
    """(등급, 문제) 별로 묶은 '사람이 확인할 일'. 최근 건 몇 개를 바로 열 수 있게 붙인다."""
    groups: dict[str, dict[str, Any]] = {}
    for i in sorted(items, key=lambda i: i["at"] or "", reverse=True):
        for p in i["problems"]:
            severity, label = PROBLEMS[p]
            g = groups.setdefault(p, {"code": p, "severity": severity, "label": label, "count": 0, "kinds": [],
                                      "samples": []})
            g["count"] += 1
            if i["kind"] not in g["kinds"]:
                g["kinds"].append(i["kind"])
            if len(g["samples"]) < samples:
                g["samples"].append({"kind": i["kind"], "id": i["id"], "at": i["at"], "text": i["text"][:80]})
    return sorted(groups.values(), key=lambda g: (-SEVERITY_RANK[g["severity"]], -g["count"], g["code"]))


def _p95(values: list[int]) -> int | None:
    v = sorted(values)
    return v[min(len(v) - 1, int(len(v) * 0.95))] if v else None


def trace_view(chat: list[Mapping[str, Any]] | None, rewrite: list[Mapping[str, Any]] | None,
               limit: int = 300) -> dict[str, Any]:
    items = trace_items(chat or [], rewrite or [])
    all_calls = [c for r in (chat or []) for c in _calls(r.get("llm"))] + \
                [c for r in (rewrite or []) for c in _calls(r.get("llm"))]
    fallbacks = sum(1 for r in (chat or []) if r.get("fallback_reason")) + \
        sum(1 for r in (rewrite or []) if r.get("source") == "fallback")
    total = len(chat or []) + len(rewrite or [])
    return {
        "ready": {"chat": chat is not None, "rewrite": rewrite is not None},
        "kpis": {"chatTurns": len(chat or []), "rewrites": len(rewrite or []),
                 "sessions": len({r["session_id"] for r in (chat or [])}),
                 "fallbacks": fallbacks, "fallbackRate": round(fallbacks / total, 4) if total else None,
                 "security": sum(1 for i in items if INJECTION in i["problems"]),
                 "llmCalls": len(all_calls), "llmErrors": sum(1 for c in all_calls if c.get("status") != "ok"),
                 "costUsd": _cost(all_calls),
                 "p95LatencyMs": _p95([int(i["latencyMs"]) for i in items if i["latencyMs"] is not None])},
        "todos": todos(items),
        "items": items[:limit], "total": len(items),
    }


# ───────── 한 건 단계 상세 ─────────

def _step(name: str, status: str, detail: Mapping[str, Any], llm: Mapping[str, Any] | None = None) -> dict[str, Any]:
    return {"name": name, "status": status, "detail": dict(detail), "llm": dict(llm) if llm else None}


def _llm_status(call: Mapping[str, Any] | None) -> str:
    if call is None:
        return "skip"
    return {"ok": "ok", "bad_answer": "warn"}.get(call.get("status"), "error")


def trace_detail(kind: str, row: Mapping[str, Any]) -> dict[str, Any]:
    calls = _calls(row.get("llm"))
    if kind == "chat":
        problems = chat_problems(row)
        by_step = {c.get("step"): c for c in calls}
        answer = _json(row.get("answer")) or []
        dropped = int(row.get("dropped_sentences") or 0)
        reason = row.get("fallback_reason")
        steps = [
            _step("입력", "warn" if INJECTION in problems else "ok",
                  {"text": row.get("user_text"), "tab": row.get("tab"), "focus": row.get("focus_desertion_no"),
                   "suggestionId": row.get("suggestion_id"), "securityHits": injection_hits(row.get("user_text"))}),
            _step("의도 분류", _llm_status(by_step.get("route")),
                  {"intent": row.get("intent"), "conditions": _json(row.get("conditions")) or {},
                   "restText": row.get("rest_text")}, by_step.get("route")),
            _step("검색", "ok" if row.get("shown_desertion_nos") else "skip",
                  {"shown": list(row.get("shown_desertion_nos") or [])}),
            _step("답 생성", _llm_status(by_step.get("answer")), {"rawAnswer": _json(row.get("raw_answer"))},
                  by_step.get("answer")),
            _step("근거 검증", "warn" if dropped else ("ok" if answer else "skip"),
                  {"kept": answer, "dropped": dropped}),
            _step("결과", "warn" if reason else "ok",
                  {"fallbackReason": reason, "suggestions": list(row.get("suggestions") or []),
                   "latencyMs": row.get("latency_ms")}),
        ]
        tid = chat_id(row)
    else:
        problems = rewrite_problems(row)
        call = calls[0] if calls else None
        steps = [
            _step("입력", "warn" if INJECTION in problems else "ok",
                  {"text": row.get("input_text"), "tab": row.get("tab"), "flags": list(row.get("flags") or []),
                   "securityHits": injection_hits(row.get("input_text"))}),
            _step("모델 호출", _llm_status(call), {"promptVersion": row.get("prompt_version")}, call),
            _step("표와 맞추기", "ok" if row.get("source") == "model" else "skip",
                  {"conditions": _json(row.get("conditions")) or {}, "changes": _json(row.get("changes")) or [],
                   "restText": row.get("rest_text")}),
            _step("결과", "warn" if row.get("source") == "fallback" else "ok",
                  {"source": row.get("source"), "fallbackReason": row.get("fallback_reason"),
                   "latencyMs": row.get("latency_ms")}),
        ]
        tid = str(row["id"])
    return {"kind": kind, "id": tid, "at": _iso(row.get("created_at")), "problems": problems,
            "problemLabels": [PROBLEMS[p][1] for p in problems], "severity": _severity(problems),
            "costUsd": _cost(calls), "steps": steps}
