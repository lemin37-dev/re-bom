"""수집 이상 점검 알림 (Slack). 이상할 때만 보내고, 정상인 날은 조용하다. 작업 실패는 DAG 의 on_failure_callback 이 알린다.

  check    실행이 끝난 뒤 manifest 를 읽어 아래를 본다 (DAG 의 check_run, trigger_rule all_done)
           - 공고·사진 manifest 의 status 가 ok 가 아님
           - 사진 대상(to_process)이 상한보다 많음
           - 확인하지 못한 공고: 새 보류(reprocess_ids)·확정 미룸(lookup_deferred_ids)·충돌(conflicts) 은 생긴 날 한 번,
             보류·확정 미룸이 풀리면 한 번. 이어지는 동안은 보내지 않는다.

건수 불일치(count_mismatch) 자체는 알리지 않는다. 매일 나와서 무시하게 되고, 사람이 볼 것은 보류 공고다.
"새로 생김"은 직전 실행의 이벤트 manifest 와 비교한다(따로 상태 파일을 두지 않는다).

알림은 수집에 영향을 주지 않아야 한다: 읽기·전송이 실패해도 로그만 남기고 종료 코드 0 으로 끝낸다.
웹훅 주소는 Secrets Manager 에서 읽는다. 로그·예외 메시지에 남기지 않는다(오류는 예외 종류만 적는다).

사용 예 (레포 루트에서, 보내지 않고 화면에만 출력):
  PYTHONPATH=src python -m rebom.ingestion.slack_alert check --run-id 20261201T030013-a7fbd2 --bucket <버킷> --profile <프로필> --dry-run
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from rebom.common.secret_names import secret_id

REGION = "ap-northeast-2"
KST = timezone(timedelta(hours=9))
SECRET_NAME = "ingest/slack_webhook_url"  # rebom/<stage>/ 뒤. 이름만, 값은 파드 안에서 읽는다 (rebom.common.secret_names)
WEBHOOK_PREFIX = "https://hooks.slack.com/services/"
RAW_PREFIX = "bronze/rescue/raw"
EVENTS_PREFIX = "silver/rescue/events"
IMAGE_RUNS_PREFIX = "bronze/rescue/image_runs"
RUN_ID = re.compile(r"\d{8}T\d{6}-[0-9a-f]+")
NOTICE_URL = "https://www.animal.go.kr/front/awtis/protection/protectionDtl.do?desertionNo="
DEFAULT_PHOTO_LIMIT = 2000
SEND_ATTEMPTS = 3  # 한 번만 보내는 알림을 잠깐의 오류로 놓치지 않게 한다. 응답만 늦은 경우 같은 알림이 두 번 이상 갈 수 있다
SEND_WAIT = 5  # 다시 보내기 전 기다리는 초
MAX_LISTED = 10  # 한 메시지에 적는 공고 수. 넘으면 건수만 적는다
KIND_LABEL = {"reprocess": "보류", "deferred": "확정 미룸", "conflict": "충돌"}


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------- 읽기 (S3) ----------

def run_dt(run_id: str) -> str:
    return f"{run_id[:4]}-{run_id[4:6]}-{run_id[6:8]}"


def _get(s3, bucket: str, key: str) -> bytes | None:
    """없으면 None. 그 밖의 오류(권한·네트워크)는 '없음'으로 보지 않고 그대로 올린다."""
    try:
        return s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except Exception as e:
        code = str((getattr(e, "response", None) or {}).get("Error", {}).get("Code", ""))
        if code in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def _get_json(s3, bucket: str, key: str) -> dict[str, Any] | None:
    data = _get(s3, bucket, key)
    return json.loads(data) if data else None


def _manifest_keys(s3, bucket: str, prefix: str) -> Iterator[tuple[str, str]]:
    """prefix 아래 (run_id, manifest 키)."""
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            m = re.search(r"/run_id=([^/]+)/manifest\.json$", obj["Key"])
            if m and RUN_ID.fullmatch(m.group(1)):
                yield m.group(1), obj["Key"]


def latest_run(s3, bucket: str, dt: str) -> str | None:
    """그날 가장 늦은 수집 실행. 중단(aborted)된 실행은 run_id 를 넘기지 않아 이것으로 찾는다."""
    return max((r for r, _ in _manifest_keys(s3, bucket, f"{RAW_PREFIX}/dt={dt}/")), default=None)


def previous_events(s3, bucket: str, run_id: str) -> dict[str, Any] | None:
    """이 실행보다 앞선 가장 최근 이벤트 manifest."""
    older = [(r, k) for r, k in _manifest_keys(s3, bucket, f"{EVENTS_PREFIX}/") if r < run_id]
    return _get_json(s3, bucket, max(older)[1]) if older else None


def photo_manifest(s3, bucket: str, run_id: str) -> dict[str, Any] | None:
    """이 수집 실행을 처리한 사진 manifest. 재시도로 여러 개면 나중 것."""
    found = []
    for _, key in _manifest_keys(s3, bucket, f"{IMAGE_RUNS_PREFIX}/dt={run_dt(run_id)}/"):
        m = _get_json(s3, bucket, key)
        if m and m.get("bronze_run_id") == run_id:
            found.append(m)
    return max(found, key=lambda m: str(m.get("updated_at")), default=None)


def closed_states(s3, bucket: str, run_id: str) -> dict[str, str]:
    """이 실행에서 종료로 확정한 공고 -> 상태."""
    data = _get(s3, bucket, f"{EVENTS_PREFIX}/dt={run_dt(run_id)}/run_id={run_id}/events.jsonl.gz")
    rows = [json.loads(x) for x in gzip.decompress(data).decode("utf-8").splitlines() if x] if data else []
    return {r["desertionNo"]: r.get("processState") or "종료" for r in rows if r.get("event") == "vanished"}


# ---------- 판정 ----------

def unconfirmed(events: dict[str, Any] | None) -> dict[str, str]:
    """확인하지 못한 공고 -> 종류(reprocess, deferred, conflict)."""
    if not events:
        return {}
    out = {c["desertionNo"]: "conflict" for c in events.get("conflicts") or []}
    out.update({no: "deferred" for no in events.get("lookup_deferred_ids") or []})
    out.update({no: "reprocess" for no in events.get("reprocess_ids") or []})
    return out


def _listed(lines: list[str]) -> str:
    more = [f"… 외 {len(lines) - MAX_LISTED}건"] if len(lines) > MAX_LISTED else []
    return "\n".join(lines[:MAX_LISTED] + more)


def notice_messages(now: dict[str, Any], before: dict[str, Any] | None, closed: dict[str, str]) -> list[str]:
    """직전 실행과 비교해 새로 생긴 것과 풀린 것만. 이어지는 것은 보내지 않는다."""
    cur, prev = unconfirmed(now), unconfirmed(before)
    out = []
    for kind, label in KIND_LABEL.items():
        new = sorted(no for no, k in cur.items() if k == kind and prev.get(no) != kind)
        if new:
            out.append(f":mag: *[{label}] 새로 {len(new)}건* · 자동으로 확인하지 못함. 원본 공고에서 상태를 확인해 주세요\n"
                       + _listed([f"• {no} <{NOTICE_URL}{no}|원본 공고>" for no in new]))
    # 충돌은 그날 번호 조회로 보호중을 확인한 것이라 풀림을 따로 알리지 않는다
    gone = sorted(no for no, k in prev.items() if k != "conflict" and no not in cur)
    if gone:
        out.append(f":white_check_mark: *[보류 풀림] {len(gone)}건*\n"
                   + _listed([f"• {no}: {closed.get(no) or '종료로 확정되지 않음(보호중 유지)'}" for no in gone]))
    return out


def run_messages(raw: dict[str, Any] | None, photos: dict[str, Any] | None, photo_limit: int) -> list[str]:
    out = []
    if raw and raw.get("status") != "ok":
        why = "; ".join(str(w) for w in (raw.get("warnings") or []) if "중단" in str(w))
        out.append(f":warning: *[공고 수집] status={raw.get('status')}*" + (f"\n{why}" if why else ""))
    if photos:
        if photos.get("status") != "ok":
            why = photos.get("abort_reason")
            out.append(f":warning: *[사진 수집] status={photos.get('status')}*" + (f"\n{why}" if why else ""))
        todo = int((photos.get("counts") or {}).get("to_process") or 0)
        if todo > photo_limit:
            out.append(f":warning: *[사진 상한] 대상 {todo:,}칸 > 상한 {photo_limit:,}칸* · {todo - photo_limit:,}칸이 다음 실행으로 밀림")
    return out


def check(s3, bucket: str, run_id: str, photo_limit: int = DEFAULT_PHOTO_LIMIT, dt: str | None = None) -> list[str]:
    if not RUN_ID.fullmatch(run_id or ""):
        # 수집이 중단·실패하면 XCom 이 없다. 그날 manifest 가 있으면 그 실행을 보고, 없으면 작업 실패 알림(DAG 콜백)이 맡는다
        found = latest_run(s3, bucket, dt or datetime.now(KST).strftime("%Y-%m-%d"))
        if not found:
            log("수집 실행 id 와 manifest 가 없음. 점검할 것이 없음")
            return []
        raw = _get_json(s3, bucket, f"{RAW_PREFIX}/dt={run_dt(found)}/run_id={found}/manifest.json")
        messages = run_messages(raw, None, photo_limit)
        return [f"{m}\n실행 {found}" for m in messages]

    raw = _get_json(s3, bucket, f"{RAW_PREFIX}/dt={run_dt(run_id)}/run_id={run_id}/manifest.json")
    events = _get_json(s3, bucket, f"{EVENTS_PREFIX}/dt={run_dt(run_id)}/run_id={run_id}/manifest.json")
    messages = run_messages(raw, photo_manifest(s3, bucket, run_id), photo_limit)
    if events:  # 이벤트가 실패하면 manifest 가 없다. 풀린 것으로 잘못 알리지 않게 비교하지 않는다
        messages += notice_messages(events, previous_events(s3, bucket, run_id), closed_states(s3, bucket, run_id))
    return [f"{m}\n실행 {run_id}" for m in messages]


# ---------- 보내기 ----------

def load_webhook(secrets) -> str:
    url = str(secrets.get_secret_value(SecretId=secret_id(SECRET_NAME, "REBOM_SLACK_SECRET_ID"))["SecretString"]).strip()
    if not url.startswith(WEBHOOK_PREFIX):
        raise ValueError("웹훅 값의 모양이 맞지 않음")  # 값은 적지 않는다
    return url


def send(url: str, text: str, post=requests.post, sleep=time.sleep, extra: dict | None = None) -> bool:
    """보냈으면 True. 시간 초과·연결 오류·429·5xx 만 최대 SEND_ATTEMPTS 번 시도한다(주소 오류 등은 다시 보내도 같다).
    응답 본문·예외 메시지에는 주소가 섞일 수 있어 상태 코드와 예외 종류만 남긴다."""
    for attempt in range(1, SEND_ATTEMPTS + 1):
        try:
            r = post(url, json={"text": text, **(extra or {})}, timeout=10, allow_redirects=False)  # extra: blocks·attachments
        except requests.RequestException as e:
            reason, retry = type(e).__name__, isinstance(e, (requests.Timeout, requests.ConnectionError))
        else:
            if r.status_code == 200:
                return True
            reason, retry = f"HTTP {r.status_code}", r.status_code == 429 or r.status_code >= 500
        log(f"Slack 전송 실패({reason}) {attempt}/{SEND_ATTEMPTS}")
        if not retry or attempt == SEND_ATTEMPTS:
            return False
        sleep(SEND_WAIT)
    return False


def _client(service: str, profile: str | None):
    import boto3

    session = boto3.Session(profile_name=profile) if profile else boto3.Session()
    return session.client(service, region_name=REGION)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    c = sub.add_parser("check", help="실행이 끝난 뒤 점검")
    c.add_argument("--run-id", default="")
    c.add_argument("--photo-limit", type=int, default=DEFAULT_PHOTO_LIMIT)
    c.add_argument("--bucket", default=os.getenv("REBOM_S3_BUCKET", ""))
    c.add_argument("--dt", help="실행 id 가 없을 때 볼 수집일 YYYY-MM-DD (기본 오늘)")
    c.add_argument("--profile", help="AWS 프로필 (PC). 파드는 노드 역할")
    c.add_argument("--dry-run", action="store_true", help="보내지 않고 화면에만 출력 (웹훅을 읽지 않음)")
    args = ap.parse_args(argv)

    try:
        messages = check(_client("s3", args.profile), args.bucket, args.run_id, args.photo_limit, args.dt)
    except Exception as e:  # noqa: BLE001 - 알림 때문에 수집 DAG 가 실패로 보이면 안 된다
        log(f"점검 실패({type(e).__name__})")
        messages = [f":warning: *[운영 알림] 점검을 끝내지 못함* ({type(e).__name__}) · 실행 {args.run_id or '-'}"]
    log(f"알림 {len(messages)}건")
    if args.dry_run:
        for m in messages:
            log(m)
        return 0
    if not messages:
        return 0
    try:
        url = load_webhook(_client("secretsmanager", args.profile))
    except Exception as e:  # noqa: BLE001
        log(f"웹훅을 읽지 못함({type(e).__name__})")
        return 0
    sent = sum(send(url, m) for m in messages)
    log(f"보냄 {sent}/{len(messages)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
