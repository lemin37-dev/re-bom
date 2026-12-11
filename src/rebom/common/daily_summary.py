"""하루 요약 (Slack). DAG daily_alert 가 평일 09:20 KST 에 한 번 보낸다 (12/2 결정: 즉시 알림 대신 출근 시간 한 장).
월요일에는 토·일 실행의 '확인할 것'·'확인 필요'를 날짜([토]·[일])를 붙여 같이 보인다 (12/3: 서버가 주말 낮에 꺼짐).

    python -m rebom.common.daily_summary --env prod --gold-env prod --profile <프로필> --dry-run   # 보내지 않고 출력

두 칸으로 나눈다 (2026-12-02 결정, 노션 '운영 알림 Slack' 12/2 변경 결정).
  [매일 보는 것]   단계마다 한 줄 "✅/⚠️ *단계*  들어온 것 → 건너뜀 · 처리". Slack 은 표가 안 돼 줄 앞 이모지로 상태를 보인다.
                   정상인 날도 보낸다(요약이 안 오면 안 돈 것).
  [오늘 확인할 것] 고정 기준을 넘은 것만. 한 줄에 "어디 · 무엇 · 숫자 하나 → 확인할 곳".

모으는 곳 (읽기만 한다. RDS·ops 기록에 쓰지 않는다):
  ops_summary.collect_s3 / collect_gold   수집·사진·Silver·발행 manifest, Gold 임베딩 집계 (운영 화면과 같은 계산)
                                          단, ops 의 정보(evidence.info) 표시는 쓰지 않는다. 건수 차이는 여기 규칙으로 본다.
  gold/_work/{photo,text}_tags/<run>/targets.json   태깅 대상 수 → 상한에 걸렸는지 (로그를 읽지 않는다)
                                          태깅 숫자는 ops 연결 전이라 직접 읽는다. ops_summary 에 태깅 함수가 생기면 그 함수를 쓰도록 바꾼다.
  gold/image_embedding_canary/.../checks/           임베딩 기준 사진 코사인
  Silver 보호중 공고 · Gold 글 벡터 표              보호중인데 글 벡터가 없는 공고 수
  Airflow API (airflow_runs, Viewer 계정)          지난 요약 이후 실패한 task(확인 필요)·재시도 후 성공한 task(확인할 것)
  OpenRouter 관리 키 (openrouter_keys)            키별 사용액/한도, 90% 이상이면 확인할 것

알림은 파이프라인에 영향을 주지 않는다: 모으다 한 곳이 실패하면 그 줄에 '읽기 실패'를 적고, 전송이 실패해도 종료 코드는 0.
웹훅은 수집 알림과 같은 Secrets Manager 값(slack_alert.SECRET_NAME, rebom/<stage>/ingest/slack_webhook_url)을 파드 안에서 읽는다. 값은 로그에 남기지 않는다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

from rebom.common import openrouter_keys

DATA_BUCKET = "rebom-data-559987919299"
KST = timezone(timedelta(hours=9))
PUBLISH_PREFIX = "silver/rescue/publish"
TAG_WORK = {"photo": "gold/_work/photo_tags/", "text": "gold/_work/text_tags/"}
CANARY_PREFIX = "gold/image_embedding_canary/model=gemini-embedding-2/dim=768/checks/"
TEXT_EMBEDDING_VERSION = "text_embedding@4"  # ops 에 그날 글 임베딩 기록이 없을 때만 쓰는 기본값 (text_version)

# 기준값. 12/3 이후 실측으로 고친다.
PHOTO_TAG_LIMIT = 1000   # photo_tags params max_photos 기본값
TEXT_TAG_LIMIT = 2000    # text_tags params max_texts 기본값 (서로 다른 글 = 요청 수)
COUNT_GAP_ALERT = 2      # 구간 건수 차이가 이 이상이면 맨 위 '확인 필요'
CANARY_MIN = 0.99
AIRFLOW_MAX_LINES = 5    # 실패·재시도 task 를 이만큼만 줄로 적고 나머지는 '외 N개'
MARK = {True: "✅", False: "⚠️", None: "💰"}


def n(v: Any) -> str:
    return f"{int(v):,}" if isinstance(v, (int, float)) else "?"


# ---- 모으기 ------------------------------------------------------------------------------------------

def _guard(facts: dict[str, Any], key: str, fn: Callable[[], Any]) -> None:
    """한 곳이 실패해도 나머지는 모은다. 예외 메시지에는 주소·값이 섞일 수 있어 종류만 남긴다."""
    try:
        facts[key] = fn()
    except Exception as exc:  # noqa: BLE001
        facts.setdefault("read_errors", []).append(f"{key}: {type(exc).__name__}")


def _latest_json(s3, bucket: str, prefix: str, name: str) -> dict[str, Any] | None:
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys += [o for o in page.get("Contents", []) if o["Key"].endswith(name)]
    if not keys:
        return None
    last = max(keys, key=lambda o: o["LastModified"])
    data = json.loads(s3.get_object(Bucket=bucket, Key=last["Key"])["Body"].read())
    if isinstance(data, dict):
        data["_written_kst"] = last["LastModified"].astimezone(KST).strftime("%Y%m%d")  # 오늘 파일인지 보려고
    return data


def latest_publish_run(s3, bucket: str, prefix: str = PUBLISH_PREFIX) -> str:
    """가장 큰 순번의 발행 기록의 수집 실행 id (after_tagging 이 쓰는 발행과 같은 규칙)."""
    best: tuple[int, str] | None = None
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{prefix}/silver_"):
        for o in page.get("Contents", []):
            rec = json.loads(s3.get_object(Bucket=bucket, Key=o["Key"])["Body"].read())
            if rec.get("status", "READY") != "READY":
                continue
            seq, run_id = int(rec.get("publish_seq") or 0), str(rec.get("bronze_run_id") or "")
            if run_id and (best is None or seq > best[0]):
                best = (seq, run_id)
    if best is None:
        raise LookupError("READY 발행 없음")
    return best[1]


def coverage(catalog, silver_env: str, gold_env: str, version: str = TEXT_EMBEDDING_VERSION) -> dict[str, int]:
    """Silver 보호중 공고 수와, 그중 활성 버전 글 벡터가 Gold 에 없는 수 (종류별).
    12/4: @4(A4) 카드는 개 공고만 만든다(text_batch.card_species). 대상이 아닌 종류는 벡터가 없는 게 정상이므로
    경고(missing_vector)는 대상 종류만 세고, 종류별 수는 그대로 보인다.
    12/7: @6 부터 고양이(C1)도 대상이다. 대상 종류는 그 버전의 등록 설정(species_templates)에서 읽는다."""
    from rebom.embedding.text_batch import card_species
    from pyiceberg.expressions import EqualTo

    from rebom.common.gold_catalog import TEXT_EMBEDDING_TABLE, get_gold_environment
    from rebom.storage.silver.environment_config import get_silver_environment

    species = card_species_of(catalog, get_gold_environment(gold_env), version)

    notice = catalog.load_table(get_silver_environment(silver_env).notice_table)
    rows = notice.scan(row_filter=EqualTo("status_group", "PROTECTING"),
                       selected_fields=("desertion_no", "species_name")).to_arrow().to_pylist()
    protecting = {r["desertion_no"] for r in rows}
    gold = catalog.load_table(get_gold_environment(gold_env).table(TEXT_EMBEDDING_TABLE))
    vec = set(gold.scan(row_filter=EqualTo("version", version),
                        selected_fields=("subject_key",)).to_arrow().column("subject_key").to_pylist())
    kinds: dict[str, list[int]] = {}  # 종류 → [보호중, 벡터 없음]
    eligible_missing = 0
    for r in rows:
        sp = str(r.get("species_name") or "")
        kind = "개" if sp.startswith("개") else "고양이" if sp.startswith("고양이") else "기타"
        k = kinds.setdefault(kind, [0, 0])
        k[0] += 1
        if r["desertion_no"] not in vec:
            k[1] += 1
            eligible_missing += any(card_species(r, sp) for sp in species)
    return {"protecting": len(protecting), "missing_vector": eligible_missing, "closed_vector": len(vec - protecting),
            "by_kind": {kind: {"total": t, "missing": m} for kind, (t, m) in kinds.items()}}


def card_species_of(catalog, env, version: str) -> tuple[str, ...]:
    """글 임베딩 버전이 카드를 만드는 종류: 개(기본 템플릿) + 등록 설정 species_templates 의 종류 (@6: 개·고양이).
    등록 기록을 못 찾으면 개만."""
    from rebom.embedding import text_version

    for r in text_version.registered(catalog, env):
        if r["version"] == version:
            return ("dog", *sorted(text_version.species_names(r["config"])))
    return ("dog",)


def pending_cards(s3, catalog, bucket: str, gold_env: str, version: str = TEXT_EMBEDDING_VERSION) -> dict[str, Any]:
    """지금 embed_text 를 돌리면 다시 만들 글 카드 수 (12/3).
    after_tagging 과 같은 명령을 --write 없이(계획만) 부른다. 임베딩 API·LLM 호출·Gold 쓰기 없음.
    0 보다 크면 태그(사진·글)가 바뀌었는데 글 벡터에 아직 안 들어간 카드가 있다는 뜻
    (12/3: after_tagging 이 사진 태깅보다 먼저 시작해 185개 누락)."""
    from rebom.common.gold_catalog import get_gold_environment
    from rebom.common.silver_input import load_ready
    from rebom.embedding import text_batch

    published = load_ready(s3, bucket, PUBLISH_PREFIX, "latest")
    r = text_batch.run(catalog, get_gold_environment(gold_env), None, version,
                       limit=1_000_000, write=False, published=published)
    return {"planned": r["planned"], "cards": r["cards"]}


def ready_runs(s3, bucket: str, prefix: str = PUBLISH_PREFIX) -> list[str]:
    """READY 발행의 수집 실행 id 전부 (오래된 순). 월요일에 토·일 실행을 찾으려고 (12/3)."""
    runs: list[tuple[int, str]] = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=f"{prefix}/silver_"):
        for o in page.get("Contents", []):
            rec = json.loads(s3.get_object(Bucket=bucket, Key=o["Key"])["Body"].read())
            if rec.get("status", "READY") == "READY" and rec.get("bronze_run_id"):
                runs.append((int(rec.get("publish_seq") or 0), str(rec["bronze_run_id"])))
    return [r for _, r in sorted(runs)]


def collect(s3, catalog, bucket: str, silver_env: str, gold_env: str, run_id: str | None = None,
            *, light: bool = False) -> dict[str, Any]:
    """light=True 는 지난 날(월요일의 토·일) 용: 그 실행의 수집·Silver·임베딩 기록만 읽는다.
    태깅 대상·기준 사진·벡터 비교·반영 대기는 '지금' 상태라 지난 날에는 읽지 않는다."""
    from rebom.common import ops_summary

    facts: dict[str, Any] = {}
    if run_id is None:
        _guard(facts, "run_id", lambda: latest_publish_run(s3, bucket))
        run_id = facts.get("run_id")
    facts["run_id"] = run_id
    if run_id:
        def ops():
            stages, failures = ops_summary.collect_s3(s3, bucket, silver_env, run_id, PUBLISH_PREFIX)
            if catalog is not None:
                from rebom.common.gold_catalog import get_gold_environment
                stages += ops_summary.collect_gold(catalog, get_gold_environment(gold_env), silver_env, run_id,
                                                   f"silver_{run_id}")
            return {"stages": stages, "failures": failures}
        _guard(facts, "ops", ops)
        _guard(facts, "events", lambda: json.loads(s3.get_object(
            Bucket=bucket, Key=f"silver/rescue/events/dt={ops_summary.run_dt(run_id)}/run_id={run_id}/manifest.json")["Body"].read()))
    if light:
        return facts
    for kind, prefix in TAG_WORK.items():
        _guard(facts, f"{kind}_tags", lambda p=prefix: _latest_json(s3, bucket, p, "targets.json"))
    _guard(facts, "canary", lambda: _latest_json(s3, bucket, CANARY_PREFIX, ".json"))
    ver = text_version(facts)
    if catalog is not None:
        _guard(facts, "coverage", lambda: coverage(catalog, silver_env, gold_env, ver))
        _guard(facts, "pending_cards", lambda: pending_cards(s3, catalog, bucket, gold_env, ver))
    return facts


def text_version(facts: Mapping[str, Any]) -> str:
    """오늘 글 임베딩이 실제로 쓴 버전 = ops 의 gold_text_embedding 기록에서 실행 횟수가 가장 많은 stats.version
    (같으면 가장 늦게 시작한 쪽). 12/3 처럼 운영(@3) 2번 사이에 다른 버전 시험 실행(@4) 1번이 끼어도 운영 버전을 고른다.
    요약에 버전을 박아 두면 파이프라인이 바뀔 때 어긋난다 (12/4: after_tagging 이 @4 로 바뀌었는데 요약은 @3 을 보고
    '임베딩 실행 기록 없음·벡터 없음 223' 으로 잘못 보임). 기록이 없는 날만 기본값."""
    rows = [st for st in (facts.get("ops") or {}).get("stages", [])
            if st.get("stage") == "gold_text_embedding" and (st.get("stats") or {}).get("version")]
    if not rows:
        return TEXT_EMBEDDING_VERSION
    runs: dict[str, list[str]] = {}
    for st in rows:
        runs.setdefault(str(st["stats"]["version"]), []).append(str(st.get("started_at") or ""))
    return max(runs, key=lambda v: (len(runs[v]), max(runs[v])))


# ---- 문구 --------------------------------------------------------------------------------------------

def _stage(facts: Mapping[str, Any], name: str) -> Mapping[str, Any] | None:
    """같은 단계가 여러 번이면(손 실행) 가장 늦게 시작한 것 (12/2 결정: 마지막 실행만)."""
    rows = [s for s in (facts.get("ops") or {}).get("stages", []) if s.get("stage") == name]
    return max(rows, key=lambda s: str(s.get("started_at") or "")) if rows else None


def _total(facts: Mapping[str, Any], name: str, version: str | None = None) -> dict[str, int] | None:
    """임베딩은 같은 수집 실행의 모든 실행을 더한다 (12/3: 다시 돈 실행이 0 이면 마지막만 보면 0 으로 보임).
    version 을 주면 그 버전만 (12/3: 글 카드 @3 운영과 @4 시험 실행이 섞여 6,545 로 보임). 비용은 버전 구분 없이 _cost."""
    rows = [s for s in (facts.get("ops") or {}).get("stages", []) if s.get("stage") == name
            and (version is None or (s.get("stats") or {}).get("version") in (None, version))]
    if not rows:
        return None
    return {k: sum(int(s.get(k) or 0) for s in rows) for k in ("input_count", "output_count")} | {"runs": len(rows)}


def _stale(data: Mapping[str, Any], now: datetime) -> str | None:
    """파일이 오늘(KST) 쓴 것이 아니면 'MM/DD'. 날짜를 모르면 None."""
    day = str(data.get("_written_kst") or "")
    return f"{day[4:6]}/{day[6:]}" if day.isdigit() and day != f"{now:%Y%m%d}" else None


def _cost(facts: Mapping[str, Any], *names: str) -> float:
    """비용은 하루 합계 (12/2 결정). 손 실행 비용도 빠지지 않게 같은 단계의 모든 실행을 더한다."""
    return sum(float((s.get("stats") or {}).get("cost_usd") or 0)
               for s in (facts.get("ops") or {}).get("stages", []) if s.get("stage") in names)


def _gaps(facts: Mapping[str, Any]) -> list[tuple[str, int, int]]:
    out = []
    for f in (facts.get("ops") or {}).get("failures", []):
        if f.get("stage") == "bronze" and f.get("reason_code") == "count_mismatch":
            ev = f.get("evidence") or {}
            out.append((str(ev.get("start_date")), int(ev.get("total_count") or 0), int(ev.get("received_count") or 0)))
    return sorted(out)


PHOTO_REASON_LABEL = {"not_found": "404", "replaced_not_found": "404", "gave_up": "포기", "download_failed": "받기 오류"}


def _photo_reasons(facts: Mapping[str, Any], run_id: Any) -> str:
    """사진 실패를 사유별로 " (404 48 · 포기 2)" 처럼. 실패가 정상처럼 읽히지 않게 (12/3)."""
    got: dict[str, int] = {}
    for f in (facts.get("ops") or {}).get("failures", []):
        if f.get("stage") == "photo" and (run_id is None or f.get("bronze_run_id") == run_id):
            label = PHOTO_REASON_LABEL.get(str(f.get("reason_code")), str(f.get("reason_code")))
            got[label] = got.get(label, 0) + 1
    return f" ({' · '.join(f'{k} {n(v)}' for k, v in got.items())})" if got else ""


def _parts(facts: Mapping[str, Any], now: datetime) -> tuple[list[tuple[bool | None, str, str]], list[str], list[str]]:
    """(매일 보는 것, 오늘 확인할 것, 확인 필요) 세 칸을 만든다. 월요일의 토·일 실행에도 같은 규칙을 쓴다."""
    daily: list[tuple[bool | None, str, str]] = []  # (정상?, 단계, 내용). None 은 판정 없는 줄
    check: list[str] = []
    top: list[str] = []

    # 수집
    bronze, photo = _stage(facts, "bronze"), _stage(facts, "photo")
    events = facts.get("events") or {}
    cov = facts.get("coverage") or {}
    gaps = _gaps(facts)
    if bronze:
        held = len(events.get("reprocess_ids") or [])
        bronze_protect = ((photo or {}).get("stats") or {}).get("counts", {}).get("bronze_notices")
        parts = (bronze.get("stats") or {}).get("files") or {}
        line, ok = f"받은 {n(sum(parts.values()))}건", True
        if bronze_protect is not None and cov.get("protecting") is not None:
            ok = bronze_protect + held == cov["protecting"]
            line += f" · 보호중 {n(bronze_protect)} + 보류 {held} = Silver {n(cov['protecting'])}"
            if not ok:
                check.append(f"• 수집: 보호중 수가 Silver 와 다름 ({n(bronze_protect)}+{held} ≠ {n(cov['protecting'])}) → Airflow rescue_ingest › generate_ingest_events")
        daily.append((ok, "수집", line))
        for day, total, got in gaps:
            gap = total - got
            text = f"{day}: {n(total)}건 중 {n(got)}건 받음 ({gap}건 차이"
            if gap >= COUNT_GAP_ALERT:
                top.append(f"• 수집 {text}) → Airflow rescue_ingest › rescue_incremental")
            else:
                check.append(f"• 수집 {text}, null 레코드 추정) → Airflow rescue_ingest › rescue_incremental")
        if held:
            check.append(f"• Silver: 보류 공고 {held}건 → Airflow rescue_ingest › generate_ingest_events")
    else:
        top.append("• 수집 기록을 읽지 못함 → Airflow rescue_ingest")
    run_day = str(facts.get("run_id") or "")[:8]
    if run_day.isdigit() and run_day != f"{now:%Y%m%d}":
        top.append(f"• 오늘 수집 실행 없음 (마지막 수집 {run_day[4:6]}/{run_day[6:]}) → Airflow rescue_ingest")

    # Silver 공고
    sil = _stage(facts, "silver_notice")
    if sil and bronze:
        st = sil.get("stats") or {}
        got = ((bronze.get("stats") or {}).get("files") or {}).get("updated")
        changed = int(st.get("insert_count") or 0) + int(st.get("update_count") or 0)
        skipped = f" → 같은 내용 {n(got - changed)} 건너뜀" if isinstance(got, int) and got >= changed else ""
        daily.append((True, "Silver 공고", f"변경 목록 {n(got)}{skipped} · 바뀜 {n(changed)} 처리(신규 {n(st.get('insert_count'))}·변경 {n(st.get('update_count'))})"))

    # 사진 수집
    if photo:
        c = (photo.get("stats") or {}).get("counts") or {}
        ok = c.get("to_process") == (c.get("stored") or 0) + (c.get("failed") or 0)
        why = _photo_reasons(facts, photo.get("bronze_run_id"))
        daily.append((ok, "사진 수집", f"대상 {n(c.get('to_process'))} → 받음 {n(c.get('stored'))} · 실패 {n(c.get('failed'))}{why}"))
        if c.get("failed"):
            check.append(f"• 사진: 받지 못한 칸 {n(c.get('failed'))} (이전 사진 유지) → Airflow rescue_ingest › rescue_photos")

    # 태깅 (대상 수와 상한으로 판단, 로그를 읽지 않음)
    # targets.json 은 가장 최근 파일이라 오늘 것이 아니면 숫자 대신 '오늘 실행 없음' (12/3)
    for key, label, where in (("text_tags", "글 태깅", "text_tags"), ("photo_tags", "사진 태깅", "photo_tags")):
        old = _stale(facts.get(key) or {}, now)
        if old:
            daily.append((False, label, f"오늘 실행 없음 (마지막 {old})"))
            check.append(f"• {label}: 오늘 실행 없음 (마지막 {old}) → Airflow {where}")
            facts = {**facts, key: {}}
    tt = facts.get("text_tags") or {}
    if tt:
        req = tt.get("unique_texts")
        capped = isinstance(req, int) and req > TEXT_TAG_LIMIT
        daily.append((not capped, "글 태깅", f"대상 {n(tt.get('targets'))}공고 · 요청 {n(req)}번" + (" · 상한 초과" if capped else "")))
        if capped:
            check.append(f"• 글 태깅: 상한 {n(TEXT_TAG_LIMIT)}번 도달, 약 {n(req - TEXT_TAG_LIMIT)}번 남음(추정) → Airflow text_tags › tag_texts")
    pt = facts.get("photo_tags") or {}
    if pt:
        tg = pt.get("targets")
        capped = isinstance(tg, int) and tg > PHOTO_TAG_LIMIT
        done = min(tg, PHOTO_TAG_LIMIT) if isinstance(tg, int) else None
        daily.append((not capped, "사진 태깅", f"대상 {n(tg)} → 처리 {n(done)}"
                      + (f" · 상한으로 남음 {n(tg - PHOTO_TAG_LIMIT)}(추정)" if capped else "")))
        if capped:
            check.append(f"• 사진 태깅: 상한 {n(PHOTO_TAG_LIMIT)}장 도달, 약 {n(tg - PHOTO_TAG_LIMIT)}장 남음(추정) → Airflow photo_tags › tag_photos")

    # 임베딩·벡터
    ver = text_version(facts)
    te, ie = _total(facts, "gold_text_embedding", ver), _total(facts, "gold_image_embedding")
    if te or cov:
        line = ""
        if cov.get("protecting") is not None:
            miss = cov.get("missing_vector", 0)
            kinds = cov.get("by_kind") or {}
            if kinds:  # 12/4: 종류별 "벡터 없음 / 보호중" (고양이·기타는 아직 A4 대상 아님)
                order = sorted(kinds, key=lambda k: ("개", "고양이", "기타").index(k) if k in ("개", "고양이", "기타") else 9)
                line += f" 보호중 {n(cov['protecting'])} · 벡터 없음 " + " · ".join(
                    f"{k} {n(kinds[k]['missing'])}/{n(kinds[k]['total'])}" for k in order)
            else:
                line += f" 보호중 {n(cov['protecting'])} · 벡터 없음 {n(miss)}"
            if miss:
                check.append(f"• 글 벡터: 보호중인데 벡터 없는 공고 {n(miss)} → Airflow after_tagging › embed_text")
        if te:
            line += f" · 오늘 바뀐 카드 {n(te['output_count'])}" + (f" ({te['runs']}번 실행 합계)" if te["runs"] > 1 else "")
        else:
            line += " · 임베딩 실행 기록 없음"
        left = (facts.get("pending_cards") or {}).get("planned")
        if isinstance(left, int):
            line += f" · 반영 대기 {n(left)}"
            if left:
                check.append(f"• 글 카드: 태그가 바뀌었는데 벡터에 안 들어간 카드 {n(left)} "
                             "(태깅보다 먼저 임베딩됐을 수 있음) → Airflow after_tagging 손 실행")
        line += f" (@{ver.rpartition('@')[2]})"  # 어느 버전 기준인지
        daily.append((not cov.get("missing_vector") and te is not None and not left, "글 카드·벡터", line.lstrip(" ·")))
    if ie:
        daily.append((ie["input_count"] == ie["output_count"], "사진 벡터", f"{n(ie['input_count'])} → {n(ie['output_count'])}"
                      + (f" ({ie['runs']}번 실행 합계)" if ie["runs"] > 1 else "")))

    # 기록이 아예 없는 단계 (안 돈 단계는 줄이 사라지므로 따로 적는다). Gold 를 읽은 경우만 본다.
    if bronze and "ops" in facts and "coverage" in facts:
        for name, label, where in (("silver_notice", "Silver 공고", "rescue_ingest › silver_notice"),
                                   ("gold_image_embedding", "사진 벡터", "rescue_ingest › embed_photos"),
                                   ("gold_text_embedding", "글 카드·벡터", "after_tagging › embed_text")):
            if not _stage(facts, name):
                if name != "gold_text_embedding":  # 글은 위 '글 카드·벡터' 줄에 ⚠️ 로 표시
                    daily.append((False, label, "실행 기록 없음"))
                check.append(f"• {label}: 이번 수집 실행 기록 없음 → Airflow {where}")
    can = facts.get("canary") or {}
    old = _stale(can, now)
    if old:
        check.append(f"• 임베딩: 오늘 기준 사진 점검 기록 없음 (마지막 {old}) → Airflow rescue_ingest › check_embedding_drift")
    elif can and (not can.get("ok", True) or (can.get("min_cosine") or 1) < CANARY_MIN):
        check.append(f"• 임베딩: 기준 사진 코사인 {can.get('min_cosine')} (기준 {CANARY_MIN}) → Airflow rescue_ingest › check_embedding_drift")

    # Airflow 실행 기록 (12/3: 실패는 즉시 알림 대신 여기서 본다. 재시도는 결과가 정상이어도 알린다)
    af = facts.get("airflow")
    if af:
        failed, retried = af.get("failed") or [], af.get("retried") or []
        manual = af.get("manual_failed") or []
        daily.append((not failed, "Airflow 실행",
                      f"task {n(af.get('total'))} · 실패 {len(failed)} · 재시도 후 성공 {len(retried)}"
                      + (f" · 손 실행 실패 {len(manual)}" if manual else "")))
        for t in manual[:AIRFLOW_MAX_LINES]:  # 손 실행은 돌린 사람이 보통 이미 안다. 그 뒤 성공했으면 airflow_runs 가 뺀다
            check.append(f"• 손 실행 실패: {t['dag']} › {t['task']} ({_kst(t['start'])}) → Airflow {t['dag']} › 실행 {t['run']} 로그")
        for t in failed[:AIRFLOW_MAX_LINES]:
            top.append(f"• 실패: {t['dag']} › {t['task']} ({_kst(t['start'])}) → Airflow {t['dag']} › 실행 {t['run']} 로그")
        if len(failed) > AIRFLOW_MAX_LINES:
            top.append(f"• 실패 외 {len(failed) - AIRFLOW_MAX_LINES}개 → Airflow 화면 Browse › Task Instances (state=failed)")
        if retried:
            names = ", ".join(f"{t['dag']} › {t['task']} ({_kst(t['start'])})" for t in retried[:AIRFLOW_MAX_LINES])
            more = f" 외 {len(retried) - AIRFLOW_MAX_LINES}개" if len(retried) > AIRFLOW_MAX_LINES else ""
            check.append(f"• 재시도 후 성공 {len(retried)}: {names}{more} → 결과는 정상. 여러 개가 같은 시각이면 스케줄러 재시작 의심")

    # 비용 (로그에 남는 임베딩만)
    cost = _cost(facts, "gold_text_embedding", "gold_image_embedding")
    if cost:
        daily.append((None, "비용(임베딩)", f"${cost:.3f}"))

    # OpenRouter 키별 사용액/한도 (관리 키, 12/3). 90% 이상이면 그 기능이 곧 멈추므로 확인할 것
    keys = facts.get("openrouter")
    if keys:
        # 한 줄은 합계 + 한도 비율이 가장 큰 키만 (12/3 안 1: 키 5개를 다 쓰면 너무 김). 90% 이상은 아래 확인할 것에 키마다
        near = [k for k in keys if k["limit"] and k["usage"] >= openrouter_keys.WARN_RATIO * k["limit"]]
        total = sum(k["usage"] for k in keys)
        line = f"합계 ${total:.2f}"
        limited = [k for k in keys if k["limit"]]
        if limited:
            k = max(limited, key=lambda x: x["usage"] / x["limit"])
            line += f" · 최고 {k['name']} {k['usage'] / k['limit']:.0%} (${k['usage']:.2f}/${k['limit']:.0f})"
        daily.append((not near, "OpenRouter 키", line))
        for k in near:
            check.append(f"• OpenRouter: {k['name']} 키 한도의 {k['usage'] / k['limit']:.0%} (${k['usage']:.2f}/${k['limit']:.0f}) "
                         "→ OpenRouter Keys 화면에서 한도 올리거나 사용 확인")

    for e in facts.get("read_errors", []):
        check.append(f"• 요약: {e} 기록 못 읽음 (요약 쪽 접속 문제, 작업 실패 아님) → Airflow daily_alert › daily_summary")

    return daily, check, top


WEEKDAY = "월화수목금토일"


def _kst(iso: str) -> str:
    """API 시각(UTC ISO) → 'MM/DD HH:MM' KST. 못 읽으면 그대로."""
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KST).strftime("%m/%d %H:%M")
    except ValueError:
        return iso or "?"


def airflow_since(now: datetime) -> datetime:
    """지난 요약 이후: 월요일은 금요일 같은 시각부터(주말 포함), 그 밖에는 하루 전부터."""
    return now - timedelta(days=3 if now.weekday() == 0 else 1)


def weekend_parts(days: list[tuple[datetime, Mapping[str, Any] | None]]) -> tuple[list[str], list[str]]:
    """월요일 요약에 붙일 토·일 '확인 필요' (12/3: 서버가 주말 낮에 꺼져 요약이 평일만 돈다).
    days = [(그날 09:00 KST, 그날 마지막 수집 실행의 facts 또는 None)]. 실행이 없던 날은 확인 필요.
    주말 '확인할 것'은 가져오지 않는다 (12/4 안 ②: null 레코드·보류 공고·사진 404 처럼 매일 같은 항목이 [토]·[일]·월요일로
    세 번 나와 월요일 확인할 것이 12~15개가 됨. 월요일 것으로 충분하고, 주말에만 생긴 큰 문제는 확인 필요로 온다)."""
    top: list[str] = []
    check: list[str] = []
    for day, facts in days:
        tag = f"[{WEEKDAY[day.weekday()]}]"
        if facts is None:
            top.append(f"• {tag} 수집 실행 없음 → Airflow rescue_ingest")
            continue
        _, _, t = _parts(facts, day)
        top += [f"• {tag} {x[2:]}" for x in t]
    return top, check


RED, GREEN, YELLOW = "#E01E5A", "#2EB67D", "#ECB22E"  # Slack 색 막대 (attachment color)
SECTION_MAX = 2900  # Slack section 글자 한도 3000 아래로


def _sections(facts: Mapping[str, Any], now: datetime, manual: bool,
              weekend: tuple[list[str], list[str]] | None) -> dict[str, Any]:
    """글(text)과 Block Kit 이 같은 내용을 쓰도록 칸을 한 번만 만든다."""
    daily, check, top = _parts(facts, now)
    if weekend is not None:  # 월요일: 주말 항목을 앞에 붙인다
        top, check = weekend[0] + top, weekend[1] + check
    run = facts.get("run_id") or "?"
    title = f"하루 요약 {now:%m/%d %H:%M} KST · 수집 {run}{' (손 실행)' if manual else ''}"
    note = ["• 주말(토·일) 확인 필요 없음"] if weekend is not None and not weekend[0] and not weekend[1] else []
    return {"title": title, "top": top, "daily": daily, "check": check, "note": note}


def build(facts: Mapping[str, Any], *, now: datetime | None = None, manual: bool = False,
          weekend: tuple[list[str], list[str]] | None = None) -> str:
    """글 한 덩어리. --dry-run 출력과, Block Kit 전송이 실패했을 때 대신 보낼 글."""
    sec = _sections(facts, now or datetime.now(KST), manual, weekend)
    top, check = sec["top"], sec["check"]
    out = [f"{'⚠️' if top else '✅'} *{sec['title'].replace('하루 요약', '하루 요약*', 1)}"]
    if top:
        out += ["", "🚨 *확인 필요*", *top]
    out += ["", "📋 *매일 보는 것*"]
    out += [f"{MARK[ok]} *{label}*  {body}" for ok, label, body in sec["daily"]]
    out.append("")
    out.append(f"🔎 *오늘 확인할 것 {len(check)}*" if check else "🔎 *오늘 확인할 것* 없음")
    out += check + sec["note"]
    return "\n".join(out)


def _section(text: str) -> dict[str, Any]:
    if len(text) > SECTION_MAX:
        text = text[:SECTION_MAX].rsplit("\n", 1)[0] + "\n… (나머지는 Airflow daily_alert 로그)"
    return {"type": "section", "text": {"type": "mrkdwn", "text": text}}


GAP_LINE = re.compile(r"^• (\[.\] )?수집 (\d{4}-\d\d-\d\d): .*\(1건 차이, null 레코드 추정\) → (.+)$")
CHECK_BLOCK_MAX = 20  # 한 칸에 블록이 너무 많으면 Slack 이 거절한다 (항목당 2개)


def _check_items(check: list[str]) -> list[tuple[str, str]]:
    """확인할 것 한 줄을 (제목, 회색 안내) 로 나눈다 (12/3 안 1: 한 줄이 길어 읽기 어려움).
    같은 날짜 묶음(수집 1건 차이)은 한 항목으로 합친다. 글 요약(build)은 그대로 한 줄."""
    out: list[tuple[str, str]] = []
    gaps: dict[tuple[str, str], list[str]] = {}
    for line in check:
        m = GAP_LINE.match(line)
        if m:
            gaps.setdefault((m.group(1) or "", m.group(3)), []).append(m.group(2))
            continue
        body, _, where = line[2:].rpartition(" → ") if " → " in line else ("", "", line[2:])
        head, sep, rest = body.partition(": ")
        title = f"*{head}* {rest}" if sep else body
        out.append((title, "→ " + where[len("Airflow "):] if where.startswith("Airflow ") else where))
    for (tag, where), days in gaps.items():
        hint = " · ".join(days) + (" → " + where[len("Airflow "):] if where.startswith("Airflow ") else "")
        out.insert(0, (f"*{tag}수집* 1건 차이 {len(days)}일 (null 레코드 추정)", hint))
    return out


def _check_blocks(items: list[tuple[str, str]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    shown = items[:CHECK_BLOCK_MAX]
    for title, hint in shown:
        out.append(_section("• " + title))
        if hint:
            out.append({"type": "context", "elements": [{"type": "mrkdwn", "text": hint}]})
    if len(items) > len(shown):
        out.append(_section(f"• 외 {len(items) - len(shown)}개 → Airflow daily_alert 로그"))
    return out


def blocks(facts: Mapping[str, Any], *, now: datetime | None = None, manual: bool = False,
           weekend: tuple[list[str], list[str]] | None = None) -> dict[str, Any]:
    """Block Kit (12/3 시험 전송으로 웹훅에서 table 블록·색 막대 동작 확인).
    🚨 확인 필요 = 빨간 막대, 📋 매일 보는 것 = 표 + 초록 막대(⚠️ 줄이 있으면 노랑), 🔎 확인할 것 = 노랑(없으면 초록)."""
    sec = _sections(facts, now or datetime.now(KST), manual, weekend)
    top, check, daily = sec["top"], sec["check"], sec["daily"]
    cell = lambda t: {"type": "raw_text", "text": t or " "}  # noqa: E731
    rows = [[cell(" "), cell("단계"), cell("결과")]]
    rows += [[cell(MARK[ok]), cell(label), cell(body)] for ok, label, body in daily]
    att = []
    if top:
        att.append({"color": RED, "blocks": [_section("*🚨 확인 필요*\n" + "\n".join(top))]})
    att.append({"color": YELLOW if any(ok is False for ok, _, _ in daily) else GREEN,
                "blocks": [_section("*📋 매일 보는 것*"), {"type": "table", "rows": rows}]})
    items = _check_items(check)
    head = f"*🔎 오늘 확인할 것 {len(items)}*" if items else "*🔎 오늘 확인할 것* 없음"
    att.append({"color": YELLOW if check else GREEN,
                "blocks": [_section(head), *_check_blocks(items + [(x[2:], "") for x in sec["note"]])]})
    mark = "⚠️" if top else "✅"
    return {"blocks": [{"type": "header", "text": {"type": "plain_text", "text": f"{mark} {sec['title']}"[:150]}}],
            "attachments": att}


def deliver(url: str, text: str, rich: Mapping[str, Any] | None, send: Any) -> bool:
    """표·색 막대(Block Kit)로 보내고, 거절되면(형식 오류 등) 같은 내용을 글로 다시 보낸다. 알림 미리보기는 첫 줄."""
    if rich and send(url, text.split("\n", 1)[0], extra=dict(rich)):
        return True
    return send(url, text)


# ---- 실행 --------------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", default="prod", choices=("test", "prod"), help="Silver 환경")
    ap.add_argument("--gold-env", default="prod", choices=("test", "prod"))
    ap.add_argument("--bucket", default=DATA_BUCKET)
    ap.add_argument("--run-id", default=None, help="수집 실행 id. 비우면 가장 큰 순번의 READY 발행")
    ap.add_argument("--airflow-run-id", default="", help="Airflow run_id. manual__ 이면 '(손 실행)' 표시")
    ap.add_argument("--profile", default=None, help="AWS 프로필 (PC). 파드는 노드 역할")
    ap.add_argument("--dry-run", action="store_true", help="보내지 않고 출력")
    args = ap.parse_args(argv)

    from rebom.ingestion import slack_alert

    try:
        s3 = slack_alert._client("s3", args.profile)
        catalog = None
        try:
            from rebom.storage.silver.aws_catalog import get_aws_catalog
            catalog = get_aws_catalog(profile=args.profile)
        except Exception as exc:  # noqa: BLE001 - 표를 못 열어도 S3 쪽 요약은 보낸다
            print(f"카탈로그 열기 실패: {type(exc).__name__}", file=sys.stderr)
        facts = collect(s3, catalog, args.bucket, args.env, args.gold_env, args.run_id)
        now = datetime.now(KST)
        from rebom.common import airflow_runs
        _guard(facts, "airflow", lambda: airflow_runs.collect(
            airflow_since(now), secretsmanager=slack_alert._client("secretsmanager", args.profile)))
        from rebom.common import openrouter_keys
        _guard(facts, "openrouter", lambda: openrouter_keys.collect(
            secretsmanager=slack_alert._client("secretsmanager", args.profile)))
        if catalog is None:
            facts.setdefault("read_errors", []).append("Iceberg 표: 카탈로그 열기 실패")
        weekend = None
        if now.weekday() == 0 and args.run_id is None:  # 월요일: 토·일 실행도 본다
            runs = ready_runs(s3, args.bucket)
            days = []
            for back in (2, 1):
                day = (now - timedelta(days=back)).replace(hour=9, minute=0, second=0, microsecond=0)
                same = [r for r in runs if r[:8] == f"{day:%Y%m%d}"]
                days.append((day, collect(s3, catalog, args.bucket, args.env, args.gold_env, same[-1], light=True)
                             if same else None))
            weekend = weekend_parts(days)
        manual = args.airflow_run_id.startswith("manual__")
        text = build(facts, now=now, manual=manual, weekend=weekend)
        rich = blocks(facts, now=now, manual=manual, weekend=weekend)
    except Exception as exc:  # noqa: BLE001 - 요약을 못 만들어도 파이프라인은 멈추지 않는다
        text = f"⚠️ *하루 요약* 만들기 실패 ({type(exc).__name__}) → Airflow daily_alert › daily_summary"
        rich = None
    if args.dry_run:
        print(text)
        return 0
    try:
        url = slack_alert.load_webhook(slack_alert._client("secretsmanager", args.profile))
        sent = deliver(url, text, rich, slack_alert.send)
    except Exception as exc:  # noqa: BLE001
        print(f"웹훅 읽기 실패: {type(exc).__name__}", file=sys.stderr)
        sent = False
    print("보냄" if sent else "보내지 못함")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
