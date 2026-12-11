"""S3(Silver·Gold) → RDS 동기화 실행. 경로마다 따로 돌리고, 경로 하나 = 트랜잭션 하나다.

    python -m rebom.serving.sync notice_status [--run-id <bronze_run_id>] [--dry-run]
    python -m rebom.serving.sync photo_vector  [--publish-id <id>] [--dry-run]
    python -m rebom.serving.sync tag           [--publish-id <id>] [--dry-run]   # photo_vector 를 같은 발행으로 먼저
    python -m rebom.serving.sync text_vector   [--publish-id <id>] [--dry-run]
    python -m rebom.serving.sync versions                                         # 읽기만: Gold 레지스트리 · RDS 활성 버전
    python -m rebom.serving.sync activate --version <task@N> --by <이름> [--dry-run]  # 활성 버전 전환 (사람이)

- notice_status: Silver 공고 완료 기록(가장 늦은 run_id, 또는 --run-id)의 공고 스냅샷 + 보호소 표 → service_notice.
- photo_vector: READY 발행(가장 큰 순번, 또는 --publish-id)의 사진 스냅샷 → service_notice_photo, 그다음
  활성 image_embedding 버전의 Gold 벡터 → image_embedding.
- tag: 활성 태그 작업(photo_trait·photo_breed·photo_cat_trait·text_personality·text_health 중 active_version 에 있는 것)의 Gold 태그 →
  service_notice_tag. 대표 사진은 RDS service_notice_photo 에서 고르므로 같은 발행의 photo_vector 가 먼저 끝나 있어야 한다.
- text_vector: 활성 text_embedding 버전의 Gold 글 벡터 → text_embedding.
- 활성 버전은 RDS active_version 을 시작할 때 한 번 읽고, Gold 레지스트리의 설정 해시와 같아야 쓴다. 없는 작업은 건너뛴다.
- photo_vector·text_vector 는 같은 트랜잭션에서 active_version.query_config 를 그 버전의 레지스트리 model_id·dim 으로
  채운다(검색 API 가 사용자 입력을 같은 모델·차원으로 임베딩하도록). 사람이 손으로 넣지 않는다.
- versions: Gold 레지스트리(--gold-env)에 등록된 버전과 RDS active_version 을 나란히 보여 준다. 아무것도 쓰지 않는다.
- activate: 한 트랜잭션에서 active_version 을 그 버전·레지스트리 config_hash 로 바꾸고(직전 버전은 previous_version),
  그 작업의 경로(image_embedding → photo_vector, text_embedding → text_vector, 태그 작업 → tag)를 바로 돌려
  새 버전 벡터·태그와 query_config 를 넣은 뒤 함께 커밋한다. 전환과 반영 사이에 검색이 비는 시간이 없고, 중간에 실패하면
  전환도 되돌아간다. 되돌리기는 직전 버전으로 다시 activate 한다(옛 버전 벡터 행은 지우지 않아 바뀐 것만 다시 넣는다).
  전환은 사람이 한다(AGENTS.md 6번). AI 도구는 versions 와 activate --dry-run 까지만 돌리고 명령문을 넘긴다.
- --dry-run 은 같은 계산과 쓰기를 트랜잭션 안에서 해 보고 되돌린다(숫자만 출력).
- 종료 코드: 0 성공, 4 이미 반영한 것보다 오래된 입력(StaleInput), 그 밖의 오류는 1.
- 환경: --silver-env 가 Silver 경로·보호소 표의 기본값과 운영 기록 env 를, --gold-env 가 Gold 표를 정한다(기본 둘 다 test,
  DAG 는 12/1 부터 prod). Silver prod 는 REBOM_SILVER_PROD_ENABLED=1 이어야 열린다.
- 접속: Secrets Manager rebom/dev/rebom-db. PC 에서는 SSM 포트포워딩 뒤 REBOM_DB_HOST=127.0.0.1, REBOM_DB_PORT=15432.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from typing import Any

from rebom.serving.sync import db, inputs, plan

DATA_BUCKET = "rebom-data-559987919299"
PHOTO_FIELDS = ("desertion_no", "image_slot", "original_s3_key", "serving_s3_key", "thumb_s3_key", "sha256")
TAG_TASKS = ("photo_trait", "photo_breed", "photo_cat_trait", "text_personality", "text_health")
TEXT_TAG_TASKS = ("text_personality", "text_health")
VECTOR_TASKS = ("image_embedding", "text_embedding")
ROUTE_OF = {"image_embedding": "photo_vector", "text_embedding": "text_vector", **{t: "tag" for t in TAG_TASKS}}
COMMANDS = (*(r for r in db.ROUTES if r != "shelter_detail"), "versions", "activate")
TAG_FIELDS = ("subject_type", "subject_key", "task", "tag_code", "source", "source_hash", "searchable", "displayable",
              "rank", "similarity", "gold_run_id")


class _DryRun(Exception):
    pass


def _parse_time(text: str) -> datetime:
    at = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if at.tzinfo is None:
        raise ValueError(f"source_fetched_at 에 시간대가 없습니다: {text!r}")
    return at


def _labels() -> dict[str, str]:
    from rebom.tagging import tag_codes, text_tags

    out = {code: t.label for code, t in tag_codes.TAGS.items()}
    for t in (*text_tags.PERSONALITY_TAGS.values(), *text_tags.HEALTH_TAGS.values()):
        out[t.code] = t.label
    return out


class Runner:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self._s3 = self._catalog = None
        self._outer = False  # activate 안에서 경로를 돌릴 때: 커밋·되돌리기는 activate 의 트랜잭션이 정한다
        # 이번 실행이 읽은 입력의 bronze_run_id·publish_id. 운영 기록 키로 쓴다(--publish-id 없이 돌거나 중간에 실패해도)
        self.ref: dict[str, Any] = {}

    @property
    def s3(self):
        if self._s3 is None:
            import boto3

            session = boto3.Session(profile_name=self.args.profile) if self.args.profile else boto3.Session()
            self._s3 = session.client("s3", region_name=os.environ.get("AWS_DEFAULT_REGION", "ap-northeast-2"))
        return self._s3

    @property
    def catalog(self):
        if self._catalog is None:
            from rebom.storage.silver.aws_catalog import get_aws_catalog

            self._catalog = get_aws_catalog(profile=self.args.profile)
        return self._catalog

    @property
    def gold_env(self):
        from rebom.common.gold_catalog import get_gold_environment

        return get_gold_environment(self.args.gold_env)

    def config(self, active: dict[str, dict[str, Any]], task: str) -> tuple[str, dict[str, Any]]:
        """활성 버전과 레지스트리 설정. RDS 의 config_hash 가 레지스트리와 다르면 멈춘다."""
        version = active[task]["version"]
        config, config_hash = inputs.registry_config(self.catalog, self.gold_env, task, version)
        if config_hash != active[task]["config_hash"]:
            raise RuntimeError(f"active_version.config_hash 가 Gold 레지스트리({self.gold_env.name})와 다릅니다: {version}")
        return version, config

    @staticmethod
    def sync_query_config(conn, active: dict[str, dict[str, Any]], task: str, version: str,
                          config: dict[str, Any]) -> dict[str, Any] | str:
        qc = plan.query_config(config)
        if qc is None:
            return f"레지스트리 {version} 에 model_id·dim 이 없어 query_config 를 채우지 못함 (벡터 검색 503)"
        changed = db.set_query_config(conn, task, version, active[task]["config_hash"], qc)
        return {**qc, "changed": changed}

    def publication(self) -> dict[str, Any]:
        rec = inputs.ready_publication(self.s3, self.args.bucket, self.args.publish_prefix, self.args.publish_id)
        self.ref = {"silver_run_id": rec.get("bronze_run_id"), "publish_id": rec.get("publish_id")}
        return rec

    def transaction(self, conn, route: str, pos: db.Position, work,
                    active: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        """sync_state 잠금 → 순번 확인 → work(conn) → sync_state 저장. --dry-run 이면 되돌린다.

        active 를 주면 잠근 뒤 활성 버전을 다시 읽어 같은지 본다. 이 경로가 활성 버전을 읽은 뒤 잠금을 기다리는 사이에
        activate 가 커밋했으면, 옛 버전으로 새 버전의 행을 덮지 않게 멈춘다(다시 돌리면 새 버전으로 돈다)."""
        out: dict[str, Any] = {"route": route, "dry_run": self.args.dry_run}
        try:
            with conn.transaction():
                state = db.lock_route(conn, route)
                if active is not None and db.active_versions(conn) != active:
                    raise RuntimeError(f"{route}: 활성 버전을 읽은 뒤 active_version 이 바뀌었습니다(activate 와 겹침). "
                                       "다시 실행하세요")
                out["rerun"] = not db.check_order(route, state, pos)
                out.update(work(conn))
                db.save_route(conn, route, pos)
                if self.args.dry_run and not self._outer:
                    raise _DryRun
        except _DryRun:
            pass
        return out

    # ---- 경로 ----------------------------------------------------------------------------------------------------

    def notice_status(self, conn) -> dict[str, Any]:
        a = self.args
        rec = inputs.notice_completion(self.s3, a.bucket, a.notice_completion_prefix, a.run_id)
        self.ref = {"silver_run_id": rec["bronze_run_id"]}
        observed_at = _parse_time(rec["source_fetched_at"])
        silver = inputs.scan(self.catalog, rec["notice_table"], snapshot_id=rec["notice_snapshot_id"])
        shelters = inputs.shelters(self.catalog, a.shelter_table)
        rows = [plan.notice_row(r, shelters.get(str(r.get("care_reg_no") or "").strip()), include_region_metadata=True) for r in silver]
        pos = db.Position(silver_run_id=rec["bronze_run_id"], notice_snapshot_id=rec["notice_snapshot_id"])

        def work(c):
            existing = db.existing_notices(c)
            p = plan.plan_notices(rows, existing, observed_at)
            db.upsert_notices(c, p.upserts)
            return {"silver_run_id": rec["bronze_run_id"], "silver_rows": len(rows), "notice": p.stats,
                    "active_total": plan.protecting_total(existing, p.upserts)}

        return self.transaction(conn, "notice_status", pos, work)

    def photo_vector(self, conn) -> dict[str, Any]:
        rec = self.publication()
        progress(f"Silver 사진 읽는 중 ({rec['photo_table']}@{rec['photo_snapshot_id']})")
        photos, present = plan.current_photos(
            inputs.scan(self.catalog, rec["photo_table"], snapshot_id=rec["photo_snapshot_id"], fields=PHOTO_FIELDS))
        progress(f"Silver 사진 {len(photos)}칸")
        active = db.active_versions(conn)
        vector = None
        if "image_embedding" in active:
            version, config = self.config(active, "image_embedding")
            in_rds = db.notice_numbers(conn)  # RDS 에 없는 공고(보호중 아님)의 사진 벡터는 읽지 않는다
            # 이 버전 벡터가 RDS 에 같은 sha256 으로 이미 있는 칸은 plan 이 '그대로'로 두므로 읽지 않는다.
            # 넣거나 바꿀 칸의 sha256 만 읽는다(매일 수백 장. 전부 읽으면 파드 2Gi 를 넘었다, 12/1 OOMKilled)
            existing = db.existing_image_vectors(conn, version)
            shas = {p["sha256"] for key, p in photos.items()
                    if key[0] in in_rds and p.get("sha256") and existing.get(key) != p["sha256"]}
            progress(f"Gold 사진 벡터 읽는 중 (새로 넣을 사진 {len(shas)}장, RDS 에 이미 있는 칸 {len(existing)})")
            vector = (version, inputs.image_vectors(self.catalog, self.gold_env, version, config, shas,
                                                    legacy=self.args.legacy))
        pos = db.Position(publish_seq=rec["publish_seq"], silver_run_id=rec.get("bronze_run_id"),
                          notice_snapshot_id=rec["notice_snapshot_id"], image_snapshot_id=rec["photo_snapshot_id"])

        def work(c):
            progress("RDS 사진 칸 반영 중")
            pp = plan.plan_photos(photos, present, db.notice_numbers(c), db.existing_photos(c))
            db.delete_photos(c, pp.deletes)
            db.upsert_photos(c, pp.upserts, rec["publish_seq"])
            out = {"publish_id": rec["publish_id"], "publish_seq": rec["publish_seq"], "silver_photos": len(photos),
                   "photo": pp.stats}
            if vector is None:
                out["image_vector"] = "active_version 에 image_embedding 이 없어 건너뜀"
                return out
            version, vectors = vector
            final = {k: {**v, "original_s3_key": (photos.get(k) or {}).get("original_s3_key")}
                     for k, v in db.existing_photos(c).items()}
            out["query_config"] = self.sync_query_config(c, active, "image_embedding", version, config)
            vp = plan.plan_image_vectors(final, vectors, db.existing_image_vectors(c, version), version)
            progress(f"RDS 사진 벡터 반영 중 (넣기 {len(vp.upserts)}, 지우기 {len(vp.deletes)})")
            db.delete_image_vectors(c, vp.deletes, version)
            if not self.args.dry_run:  # dry-run 은 건수만. 벡터는 커서 RDS 로 올리는 데 오래 걸린다
                db.upsert_image_vectors(c, vp.upserts)
            out["image_vector"] = {"version": version, "gold_vectors": len(vectors), **vp.stats}
            return out

        return self.transaction(conn, "photo_vector", pos, work, active)

    def tag(self, conn) -> dict[str, Any]:
        from rebom.common import gold_catalog as gc

        rec = self.publication()
        active = db.active_versions(conn)
        versions: dict[str, str] = {}
        gold: list[dict[str, Any]] = []
        text_inputs: dict[tuple[str, str], str] = {}
        for task in TAG_TASKS:
            if task not in active:
                continue
            version, config = self.config(active, task)
            versions[task] = version
            gold += inputs.gold_rows(self.catalog, self.gold_env, gc.TAG_TABLE, task, version, config, TAG_FIELDS,
                                     legacy=self.args.legacy)
            if task in TEXT_TAG_TASKS:
                text_inputs.update(inputs.text_tag_inputs(self.catalog, self.gold_env, task, version, config,
                                                          legacy=self.args.legacy))
        labels = _labels()
        pos = db.Position(publish_seq=rec["publish_seq"], silver_run_id=rec.get("bronze_run_id"),
                          notice_snapshot_id=rec["notice_snapshot_id"], image_snapshot_id=rec["photo_snapshot_id"])

        def work(c):
            photo_state = db.lock_route(c, "photo_vector")
            if photo_state.get("last_publish_seq") != rec["publish_seq"]:
                raise RuntimeError(f"tag 는 대표 사진을 RDS 에서 고르므로 photo_vector 를 같은 발행(순번 {rec['publish_seq']})으로 "
                                   f"먼저 돌려야 합니다. 지금 photo_vector 순번: {photo_state.get('last_publish_seq')}")
            rep = plan.representative(db.existing_photos(c))
            tp = plan.plan_tags(db.notice_numbers(c), rep, text_inputs, gold, versions, labels, db.existing_tags(c))
            db.delete_tags(c, tp.deletes)
            db.upsert_tags(c, tp.upserts)
            return {"publish_seq": rec["publish_seq"], "versions": versions,
                    "skipped_tasks": [t for t in TAG_TASKS if t not in versions], "gold_rows": len(gold),
                    "tag": tp.stats}

        return self.transaction(conn, "tag", pos, work, active)

    def text_vector(self, conn) -> dict[str, Any]:
        rec = self.publication()
        active = db.active_versions(conn)
        pos = db.Position(publish_seq=rec["publish_seq"], silver_run_id=rec.get("bronze_run_id"),
                          notice_snapshot_id=rec["notice_snapshot_id"], image_snapshot_id=rec["photo_snapshot_id"])
        if "text_embedding" not in active:
            return {"route": "text_vector", "skipped": "active_version 에 text_embedding 이 없어 건너뜀"}
        version, config = self.config(active, "text_embedding")
        rows = inputs.text_vectors(self.catalog, self.gold_env, version, config, legacy=self.args.legacy)

        def work(c):
            qc = self.sync_query_config(c, active, "text_embedding", version, config)
            card_text = db.has_card_text(c)  # 011 적용 전이면 예전처럼 해시·벡터만
            tp = plan.plan_text_vectors(db.notice_numbers(c), rows, db.existing_text_vectors(c, version, card_text),
                                        version)
            db.delete_text_vectors(c, tp.deletes, version)
            if not self.args.dry_run:  # dry-run 은 건수만. 벡터는 커서 RDS 로 올리는 데 오래 걸린다
                db.upsert_text_vectors(c, tp.upserts, card_text)
            return {"publish_seq": rec["publish_seq"], "version": version, "gold_rows": len(rows), "query_config": qc,
                    "text_vector": tp.stats}

        return self.transaction(conn, "text_vector", pos, work, active)

    # ---- 활성 버전 ---------------------------------------------------------------------------------------------------

    def versions(self, conn) -> dict[str, Any]:
        """Gold 레지스트리와 RDS active_version 을 나란히. 읽기만 한다."""
        active = {r["task"]: r for r in db.active_rows(conn)}
        registry: dict[str, list[dict[str, Any]]] = {}
        for r in inputs.registry_versions(self.catalog, self.gold_env):
            act = active.get(r["task"])
            registry.setdefault(r["task"], []).append({
                "version": r["version"], "config_hash": r["config_hash"], "registered_at": r["registered_at"],
                "active": bool(act and act["version"] == r["version"]),
                **({"hash_matches": act["config_hash"] == r["config_hash"]}
                   if act and act["version"] == r["version"] else {})})
        tasks = sorted(set(registry) | set(active))
        return {"route": "versions", "gold_env": self.gold_env.name,
                "tasks": {t: {"active": active.get(t), "registry": registry.get(t, []),
                              "sync_route": ROUTE_OF.get(t)} for t in tasks}}

    def activate(self, conn) -> dict[str, Any]:
        """active_version 전환 + 그 작업의 경로 동기화를 한 트랜잭션으로. --dry-run 이면 둘 다 되돌린다."""
        a = self.args
        task = a.version.split("@", 1)[0]
        if task not in ROUTE_OF:
            raise ValueError(f"activate 할 수 없는 작업입니다: {task} (가능: {', '.join(ROUTE_OF)})")
        # 레지스트리에 없거나 해시가 맞지 않으면 여기서 멈춘다(resolve_version 이 확인)
        _, config_hash = inputs.registry_config(self.catalog, self.gold_env, task, a.version)
        route = ROUTE_OF[task]
        out: dict[str, Any] = {"route": "activate", "dry_run": a.dry_run, "task": task, "version": a.version,
                               "config_hash": config_hash, "gold_env": self.gold_env.name, "sync_route": route}
        self._outer = True
        try:
            with conn.transaction():
                db.lock_route(conn, route)  # 같은 경로의 매일 동기화와 겹치지 않게 먼저 잠근다
                before = db.activate(conn, task, a.version, config_hash, a.by)
                out["before"] = before
                out["changed"] = before is None or (before["version"], before["config_hash"]) != (a.version, config_hash)
                progress(f"active_version {task}: {before and before['version']} → {a.version}, {route} 동기화")
                out["sync"] = getattr(self, route)(conn)
                if task in VECTOR_TASKS:
                    out["query_config"] = db.query_config_of(conn, task)
                    if not out["query_config"]:
                        raise RuntimeError(f"{a.version}: query_config 를 채우지 못해 전환을 되돌립니다 "
                                           "(레지스트리 설정에 model_id·dim 이 있어야 검색 API 가 질의를 임베딩한다)")
                if a.dry_run:
                    raise _DryRun
        except _DryRun:
            pass
        finally:
            self._outer = False
        return out


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m rebom.serving.sync", description="S3(Silver·Gold) → RDS 동기화")
    ap.add_argument("route", choices=COMMANDS)
    ap.add_argument("--dry-run", action="store_true", help="계산·쓰기를 해 보고 되돌린다 (사진·글 벡터는 올리지 않고 건수만)")
    ap.add_argument("--run-id", help="notice_status: Silver 공고 완료 기록의 bronze_run_id (기본: 가장 늦은 것)")
    ap.add_argument("--publish-id", help="photo_vector·tag·text_vector: READY 발행 id (기본: 가장 큰 순번)")
    ap.add_argument("--gold-env", default="test", choices=("test", "prod"), help="Gold 표 환경 (기본 test)")
    ap.add_argument("--silver-env", default="test", choices=("test", "prod"),
                    help="Silver 환경. 아래 세 경로의 기본값과 운영 기록 env 를 정한다 (prod 는 REBOM_SILVER_PROD_ENABLED=1)")
    ap.add_argument("--bucket", default=os.environ.get("REBOM_S3_BUCKET", DATA_BUCKET))
    ap.add_argument("--notice-completion-prefix", default=None, help="기본: Silver 환경의 공고 완료 기록 경로")
    ap.add_argument("--publish-prefix", default=None, help="기본: Silver 환경의 발행 기록 경로")
    ap.add_argument("--shelter-table", default=None, help="기본: Silver 환경의 보호소 표")
    ap.add_argument("--no-legacy", dest="legacy", action="store_false",
                    help="version 칸이 빈 옛 Gold 행을 레지스트리 설정의 옛 키로 읽지 않는다")
    ap.add_argument("--profile", default=None, help="AWS 프로필 (PC). 파드는 노드 역할")
    ap.add_argument("--version", help="activate: 활성으로 바꿀 버전 task@N (Gold 레지스트리 등록값)")
    ap.add_argument("--by", help="activate: 전환한 사람 (active_version.activated_by)")
    return ap


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """비워 둔 Silver 경로·표를 --silver-env 의 값으로 채운다 (environment_config 가 원본)."""
    from rebom.storage.silver.environment_config import get_silver_environment

    ap = build_parser()
    args = ap.parse_args(argv)
    if args.route == "activate" and not (args.version and "@" in args.version and args.by and args.by.strip()):
        ap.error("activate 는 --version <task@N> 과 --by <이름> 이 필요합니다")
    if args.route == "versions":  # Silver 를 읽지 않는다
        return args
    fields = {"notice_completion_prefix": "notice_completion_prefix", "publish_prefix": "publish_prefix",
              "shelter_table": "shelter_table"}
    if any(getattr(args, a) is None for a in fields):
        silver = get_silver_environment(args.silver_env)  # prod 는 REBOM_SILVER_PROD_ENABLED=1 이어야 한다
        for a, f in fields.items():
            if getattr(args, a) is None:
                setattr(args, a, getattr(silver, f))
    return args


_T0 = time.time()


def progress(msg: str) -> None:
    """진행 상황(표준 오류). 결과 JSON 은 표준 출력이라 섞이지 않는다."""
    print(f"[{time.time() - _T0:6.1f}s] {msg}", file=sys.stderr, flush=True)


def _changed(stats: Any) -> int:
    """plan 의 stats 에서 RDS 에 쓴 행 수 (넣기·바꾸기 + 지우기)."""
    return int(stats.get("upserts", 0)) + int(stats.get("deletes", 0)) if isinstance(stats, dict) else 0


def ops_counts(route: str, result: dict[str, Any]) -> tuple[int | None, int | None]:
    """rds_<경로> 단계의 (input_count, output_count). input = 읽은 입력 행, output = RDS 에 쓴 행(바뀐 것만).
    photo_vector 의 output 은 사진 칸과 사진 벡터를 더한 값이다. 결과에 없으면 None (화면은 '—')."""
    if not result or "skipped" in result:
        return None, None
    if route == "notice_status":
        return result.get("silver_rows"), _changed(result.get("notice"))
    if route == "photo_vector":
        return result.get("silver_photos"), _changed(result.get("photo")) + _changed(result.get("image_vector"))
    if route == "tag":
        return result.get("gold_rows"), _changed(result.get("tag"))
    if route == "text_vector":
        return result.get("gold_rows"), _changed(result.get("text_vector"))
    return None, None


def ops_rows(args: argparse.Namespace, started_at: str, result: dict[str, Any] | None = None,
             exc: BaseException | None = None, ref: dict[str, Any] | None = None):
    """운영 기록 줄 (rds_<경로> 단계 1줄 + 실패 0~1줄). bronze_run_id 를 모르면 쓰지 않는다. --dry-run 도 쓰지 않는다.
    ref: Runner.ref (읽은 발행·완료 기록의 bronze_run_id·publish_id). --publish-id 없이 돈 after_tagging 의 tag·text_vector 나
    결과 없이 실패한 실행도 이것으로 키를 찾는다(12/3 부터 rds_tag·rds_text_vector 기록이 빠졌던 원인)."""
    from rebom.common import ops_log

    if args.dry_run or args.route not in db.ROUTES:  # versions·activate 는 실행(run_id) 단계가 아니다
        return [], []
    result = result or {}
    ref = ref or {}
    run_id = result.get("silver_run_id") or ref.get("silver_run_id") or args.run_id
    publish_id = result.get("publish_id") or ref.get("publish_id") or args.publish_id
    if not run_id and publish_id and publish_id.startswith("silver_"):
        run_id = publish_id[len("silver_"):]
    if not run_id:
        return [], []
    env, stage, at = os.environ.get("REBOM_OPS_ENV", args.silver_env), f"rds_{args.route}", ops_log.now()
    failures = []
    if exc is None:
        status = "skipped" if "skipped" in result else "ok"
    else:
        if isinstance(exc, db.StaleInput):
            status, reason, blocking = "warn", "stale_input", False
        elif "config_hash" in str(exc):
            status, reason, blocking = "failed", "config_hash_mismatch", True
        else:
            status, reason, blocking = "failed", "sync_error", True
        failures.append(ops_log.failure_row(env, run_id, stage, "route", args.route, reason, observed_at=at,
                                            message=f"{type(exc).__name__}: {exc}", blocking=blocking,
                                            publish_id=publish_id))
    stats = {k: v for k, v in result.items() if k not in ("route", "dry_run")}
    input_count, output_count = ops_counts(args.route, result)
    stage_row = ops_log.stage_row(env, run_id, stage, status, started_at=started_at, finished_at=at,
                                  publish_id=publish_id, input_count=input_count, output_count=output_count,
                                  failed_count=len(failures), stats=stats)
    return [stage_row], failures


def _record_ops(args: argparse.Namespace, started_at: str, result=None, exc=None, ref=None) -> None:
    from rebom.common import ops_log

    try:
        stages, failures = ops_rows(args, started_at, result, exc, ref)
    except Exception as err:  # noqa: BLE001 - 운영 기록 실패로 동기화 결과를 바꾸지 않는다
        print(f"OPS_LOG_SKIPPED: {type(err).__name__}: {err}", file=sys.stderr)
        return
    if stages:
        ops_log.safe_write(stages=stages, failures=failures)


def main(argv: list[str] | None = None) -> int:
    from rebom.common.ops_log import now

    args = parse_args(argv)
    runner = Runner(args)
    t0, started_at = time.time(), now()
    try:
        with db.connect() as conn:
            result = getattr(runner, args.route)(conn)
    except db.StaleInput as exc:
        print(f"동기화 중단: {exc}", file=sys.stderr)
        _record_ops(args, started_at, exc=exc, ref=runner.ref)
        return 4
    except Exception as exc:
        _record_ops(args, started_at, exc=exc, ref=runner.ref)
        raise
    result["seconds"] = round(time.time() - t0, 1)
    _record_ops(args, started_at, result=result, ref=runner.ref)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
