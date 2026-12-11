"""Gold test → prod 복사 (2026-12-01 지시서). 11/23 Silver 기준으로 _test 에 쌓인 Gold 결과·로그를 prod 로 옮긴다.

    python -m rebom.common.gold_promote [--write | --verify-only] [--tables a,b] [--until ISO시각] [--profile rebom]

- 임베딩 전용이 아니라 Gold 표 전체(레지스트리·실행 입력·공용 로그·태그·벡터·canary)가 대상이라 common 에 둔다.
  행 변환·키 중복 검사는 embedding 의 복사 도구(gold_store·log_copy)와 같은 함수를 쓴다.
- 방향은 test → prod 하나다. test 는 읽기만 한다. 태그·임베딩을 다시 돌리지 않는다(비용 0).
- 기본은 확인만 한다. --write 여야 prod 에 쓴다(사람이 실행, 03:00 DAG·sync 와 겹치지 않을 때).
- prod 표는 이미 있어야 한다. 없으면 gold_catalog --env prod --create --group … 안내 후 멈춘다(만들지 않는다).
- append only: prod 에 없는 키만 더한다. prod 행은 지우거나 바꾸지 않는다.
  같은 키의 값이 모두 같으면 건너뛰고(same), 다르면 prod 가 더 최신일 때만 그대로 두고(keep_newer) 아니면 멈춘다.
  그래서 중간에 실패해도 다시 실행하면 이어서 된다.
- 레지스트리는 같은 (task, version) 인데 config_hash 가 다르면 멈춘다(버전 이름 재사용 금지).
- 쓰기 전 일관성 검사: test 의 OK 사진 임베딩 처리 기록 사진 = test 사진 벡터 사진(test 안에서만 비교),
  복사할 벡터 행의 version 이 prod 레지스트리(이번에 복사할 레지스트리 포함)에 있음(version 이 빈 옛 행은 통과).
- 쓴 뒤 다시 읽어 검증한다(--verify-only 로 언제든 다시 할 수 있다). 중단·검증 실패는 종료 코드 2.
- 옛 임베딩 로그(gold_embedding_*_log)는 대상이 아니다(log_copy --gold-env prod 로 따로).
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from rebom.common import gold_catalog as gc
from rebom.embedding.gold_store import IMAGE_TASK, OK, load_logs, table_arrow, vectors_of
from rebom.embedding.log_copy import CopyError, _index, _request_key

SOURCE_ENV, TARGET_ENV = "test", "prod"
DIM = 768
VECTOR_CHUNK = 5000  # 벡터 표는 나눠서 append (768 × float32 × 5,000 ≈ 15MB)
WARNING = "주의: 03:00 DAG·sync 실행과 겹치지 않을 때 실행하세요."


@dataclass(frozen=True)
class Spec:
    name: str
    base: str
    key: Callable[[dict], tuple]
    time: str  # --until 과 비교하고, 값이 다를 때 어느 쪽이 최신인지 보는 칸
    vector: bool = False


def _cols(*names: str) -> Callable[[dict], tuple]:
    return lambda row: tuple(row.get(n) for n in names)


def _image_key(row: dict) -> tuple:
    return tuple(row[k] for k in gc.IMAGE_EMBEDDING_KEYS) + (row.get("version"),)


def _text_key(row: dict) -> tuple:
    """같은 카드 본문을 다른 버전으로 다시 임베딩한 행이 있다(예 text_embedding@1 과 @3, tag_versions 만 다름).
    사진 벡터·태그처럼 version 까지 키로 본다."""
    return tuple(row[k] for k in gc.TEXT_EMBEDDING_KEYS) + (row.get("version"),)


SPECS = (  # 복사 순서 (레지스트리 먼저)
    Spec("registry", gc.VERSION_REGISTRY_TABLE, _cols("task", "version"), "registered_at"),
    Spec("run_input", gc.RUN_INPUT_TABLE, _cols("gold_run_id"), "started_at"),
    Spec("inference", gc.INFERENCE_LOG_TABLE, _cols(*gc.INFERENCE_LOG_KEYS), "gold_updated_at"),
    Spec("request", gc.REQUEST_LOG_TABLE, _request_key, "requested_at"),
    # 태그는 이전 버전 행을 남기므로(11/20 결정) version 이 다르면 다른 행이다. version 이 빈 옛 행도 있다
    Spec("tag", gc.TAG_TABLE,
         _cols("subject_type", "subject_key", "task", "prompt_version", "tag_code", "version"), "gold_updated_at"),
    Spec("image", gc.IMAGE_EMBEDDING_TABLE, _image_key, "gold_updated_at", vector=True),
    Spec("text", gc.TEXT_EMBEDDING_TABLE, _text_key, "gold_updated_at", vector=True),
    Spec("canary", gc.EMBEDDING_CANARY_TABLE, _cols("gold_run_id"), "checked_at"),
)
NAMES = tuple(s.name for s in SPECS)
GROUP_OF = {base: group for group, bases in gc.GROUPS.items() for base in bases}


@dataclass
class Part:
    spec: Spec
    target: Any
    source_rows: int  # 복사 범위(--until 전)의 test 행
    after: int  # test 에 있지만 --until 뒤라 복사하지 않는 행
    target_rows: int
    only_target: int  # prod 에만 있는 키 (prod 에서 직접 만든 행)
    add: list[dict] = field(default_factory=list)
    same: int = 0
    keep_newer: int = 0
    max_diff: float = 0.0  # 벡터 표: 같은 키(keep_newer 제외)의 벡터 값 최대 차이
    bad_dim: int = 0  # 벡터 표: 같은 키 prod 행 중 길이가 DIM 이 아닌 것

    def stats(self) -> dict[str, Any]:
        return {"name": self.spec.name, "table": ".".join(self.target.name()), "source_rows": self.source_rows,
                "after_until": self.after, "add": len(self.add), "same": self.same, "keep_newer": self.keep_newer,
                "only_in_prod": self.only_target}


def _rows(table, vector: bool, selected: tuple[str, ...] | None = None) -> list[dict]:
    arrow = table.scan(selected_fields=selected).to_arrow() if selected else table.scan().to_arrow()
    if not vector:
        return arrow.to_pylist()
    vectors = vectors_of(arrow)  # 파이썬 float 로 풀지 않는다 (수만 × 768)
    rows = arrow.drop_columns(["embedding"]).to_pylist()
    for row, vec in zip(rows, vectors, strict=True):
        row["embedding"] = vec
    return rows


def _before(rows: list[dict], col: str, until: datetime | None, name: str) -> list[dict]:
    if until is None:
        return rows
    if any(r[col] is None for r in rows):
        raise CopyError(f"{name}: {col} 이 빈 행이 있어 --until 로 나눌 수 없음")
    return [r for r in rows if r[col] < until]


def _newer(a: dict, b: dict, col: str) -> bool:
    return a[col] is not None and b[col] is not None and a[col] > b[col]


def _target(catalog, env, base: str):
    from pyiceberg.exceptions import NoSuchTableError

    try:
        return catalog.load_table(env.table(base))
    except NoSuchTableError:
        raise CopyError(f"{env.table(base)} 표가 없습니다. 먼저 python -m rebom.common.gold_catalog --env {env.name} "
                        f"--create --group {GROUP_OF[base]} --profile rebom (이 도구는 표를 만들지 않습니다)") from None


def select(tables: str | None) -> list[Spec]:
    if not tables:
        return list(SPECS)
    names = {t.strip() for t in tables.split(",") if t.strip()}
    unknown = names - set(NAMES)
    if unknown or not names:
        raise CopyError(f"모르는 표 {sorted(unknown)} (고를 수 있는 것: {', '.join(NAMES)})")
    return [s for s in SPECS if s.name in names]


def _check_envs(source_env, target_env) -> None:
    if source_env.name != SOURCE_ENV or target_env.name != TARGET_ENV or \
            source_env.table("x") == target_env.table("x"):
        raise CopyError(f"test → prod 만 복사합니다 (받은 값: {source_env.name} → {target_env.name})")


def _photos_agree(catalog, env, until: datetime | None) -> None:
    """test 안에서만: OK 사진 임베딩 처리 기록의 사진 = 사진 벡터의 사진 (한쪽만 복사되지 않게)."""
    from pyiceberg.expressions import EqualTo

    log_t = catalog.load_table(env.table(gc.INFERENCE_LOG_TABLE))
    logs = log_t.scan(row_filter=EqualTo("task", IMAGE_TASK),
                      selected_fields=("subject_key", "status", "gold_updated_at")).to_arrow().to_pylist()
    logs = _before(logs, "gold_updated_at", until, ".".join(log_t.name()))
    image_t = catalog.load_table(env.table(gc.IMAGE_EMBEDDING_TABLE))
    images = _rows(image_t, False, ("subject_key", "gold_updated_at"))
    images = _before(images, "gold_updated_at", until, ".".join(image_t.name()))
    logged = {r["subject_key"] for r in logs if r["status"] == OK}
    vectors = {r["subject_key"] for r in images}
    if logged != vectors:
        raise CopyError(f"test 의 OK 사진 임베딩 처리 기록 {len(logged)}장과 사진 벡터 {len(vectors)}장의 사진이 다름 "
                        f"(기록만 {len(logged - vectors)}장, 벡터만 {len(vectors - logged)}장)")


def _versions_registered(catalog, target_env, parts: list[Part]) -> None:
    """복사할 벡터 행의 (task, version) 이 prod 레지스트리(+ 이번에 더할 레지스트리)에 있어야 한다."""
    need = {(r["task"], r["version"]) for p in parts if p.spec.vector for r in p.add if r.get("version") is not None}
    if not need:
        return
    known = {(r["task"], r["version"]) for p in parts if p.spec.name == "registry" for r in p.add}
    registry = _target(catalog, target_env, gc.VERSION_REGISTRY_TABLE)
    known |= {(r["task"], r["version"]) for r in _rows(registry, False, ("task", "version"))}
    missing = sorted(need - known)
    if missing:
        raise CopyError(f"prod 레지스트리에 없는 버전의 벡터 행 {missing}. --tables 에 registry 를 넣어 주세요.")


def plan(catalog, source_env, target_env, *, tables: str | None = None, until: datetime | None = None) -> list[Part]:
    _check_envs(source_env, target_env)
    if until is not None and until.tzinfo is None:
        raise CopyError("--until 에 시간대가 없습니다 (예: 2026-11-24T00:00:00+09:00)")
    specs = select(tables)
    targets = {s.name: _target(catalog, target_env, s.base) for s in specs}  # 없는 표가 있으면 읽기 전에 멈춘다
    if any(s.base in (gc.INFERENCE_LOG_TABLE, gc.REQUEST_LOG_TABLE) for s in specs):
        load_logs(catalog, source_env)
        load_logs(catalog, target_env)  # 공용 로그 칸(detail·batch_size)이 없으면 LogSchemaError
    parts = []
    for spec in specs:
        source, target = catalog.load_table(source_env.table(spec.base)), targets[spec.name]
        src_name, dst_name = ".".join(source.name()), ".".join(target.name())
        everything = _rows(source, spec.vector)
        rows = _before(everything, spec.time, until, src_name)
        have = {f.name for f in target.schema().fields}
        names = [f.name for f in source.schema().fields]
        lost = [n for n in names if n not in have and any(r[n] is not None for r in rows)]
        if lost:
            raise CopyError(f"{dst_name}: 칸이 없어 값이 사라짐 {lost}. gold_catalog --env prod --create "
                            f"--group {GROUP_OF[spec.base]} 로 칸을 먼저 더해 주세요.")
        if spec.vector and any(len(r["embedding"]) != DIM for r in rows):
            raise CopyError(f"{src_name}: 길이가 {DIM} 이 아닌 벡터가 있음")
        common = [n for n in names if n in have]
        src = _index(rows, spec.key, src_name)
        dst = _index(_rows(target, spec.vector), spec.key, dst_name)
        part = Part(spec, target, len(rows), len(everything) - len(rows), len(dst), len(set(dst) - set(src)))
        for key, row in src.items():
            old = dst.get(key)
            if old is None:
                part.add.append(row)
                continue
            if spec.name == "registry" and old["config_hash"] != row["config_hash"]:
                raise CopyError(f"{dst_name}: 같은 버전 {key} 의 config_hash 가 다름 (버전 이름을 다시 쓰지 않습니다)")
            if all(old[c] == row[c] for c in common):
                part.same += 1
            elif _newer(old, row, spec.time):
                part.keep_newer += 1
                continue
            else:
                raise CopyError(f"{dst_name}: 같은 키의 값이 다름 {key} (prod 가 더 최신이 아니라 덮어쓰지 않습니다)")
            if spec.vector:
                if len(old["embedding"]) != DIM:
                    part.bad_dim += 1
                elif old["embedding"] != row["embedding"]:  # float32 배열 비교(C). 다를 때만 차이를 잰다
                    diff = max(abs(a - b) for a, b in zip(old["embedding"], row["embedding"]))
                    part.max_diff = max(part.max_diff, diff)
        parts.append(part)
    picked = {s.name for s in specs}
    if picked & {"inference", "image"}:
        _photos_agree(catalog, source_env, until)
    _versions_registered(catalog, target_env, parts)
    return parts


def write(parts: list[Part]) -> dict[str, int]:
    """표마다 없는 키만 append (벡터 표는 VECTOR_CHUNK 행씩). upsert·overwrite·delete 는 하지 않는다."""
    done = {}
    for p in parts:
        step = VECTOR_CHUNK if p.spec.vector else max(len(p.add), 1)
        for i in range(0, len(p.add), step):
            p.target.append(table_arrow(p.target, p.add[i:i + step], vector=p.spec.vector))
        done[p.spec.name] = len(p.add)
    return done


def verify(catalog, source_env, target_env, *, tables: str | None = None,
           until: datetime | None = None) -> tuple[bool, list[dict]]:
    """다시 읽어: 더할 행 0, prod 행 수 ≥ 복사 범위 test 행 수, 벡터 같은 키의 값 차이 0·길이 DIM."""
    report, ok = [], True
    for p in plan(catalog, source_env, target_env, tables=tables, until=until):
        row = {"name": p.spec.name, "add": len(p.add), "prod_rows": p.target_rows, "test_rows": p.source_rows,
               "keep_newer": p.keep_newer, "only_in_prod": p.only_target}
        good = not p.add and p.target_rows >= p.source_rows
        if p.spec.vector:
            row |= {"max_vector_diff": p.max_diff, "bad_dim": p.bad_dim}
            good = good and p.max_diff == 0 and p.bad_dim == 0
        row["ok"] = good
        ok = ok and good
        report.append(row)
    return ok, report


def _until(value: str) -> datetime:
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise argparse.ArgumentTypeError("시간대를 넣어 주세요 (예: 2026-11-24T00:00:00+09:00)")
    return at


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m rebom.common.gold_promote",
                                 description="Gold test → prod 복사 (append only, 기본은 확인만)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="prod 표에 실제로 쓴다 (사람이 실행)")
    mode.add_argument("--verify-only", action="store_true", help="쓰지 않고 복사 결과만 검증")
    ap.add_argument("--tables", default=None, help=f"일부 표만, 쉼표로 ({','.join(NAMES)}). 기본 전부")
    ap.add_argument("--until", type=_until, default=None, help="이 시각 전의 행만 (시간대 포함). 기본 제한 없음")
    ap.add_argument("--profile", default=None, help="AWS 프로필 (PC)")
    args = ap.parse_args(argv)

    from pyiceberg.exceptions import NoSuchTableError

    from rebom.embedding.gold_store import LogSchemaError
    from rebom.storage.silver.aws_catalog import get_aws_catalog

    catalog = get_aws_catalog(profile=args.profile)
    envs = gc.get_gold_environment(SOURCE_ENV), gc.get_gold_environment(TARGET_ENV)
    opts = {"tables": args.tables, "until": args.until}
    try:
        if not args.verify_only:
            parts = plan(catalog, *envs, **opts)
            print(json.dumps([p.stats() for p in parts], ensure_ascii=False, indent=2))
            if not args.write:
                print("확인만 했습니다. 쓰려면 --write")
                return 0
            print(WARNING, file=sys.stderr)
            write(parts)
        ok, report = verify(catalog, *envs, **opts)
    except (CopyError, LogSchemaError, NoSuchTableError) as exc:
        print(f"복사 중단: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("검증", "통과" if ok else "실패")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
