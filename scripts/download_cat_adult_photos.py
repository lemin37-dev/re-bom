"""고양이 성묘 대표 사진 내려받기 (눈으로 보며 털·눈매 특징을 확인하기 위한 일회성 스크립트).

Silver 공고 표에서 고양이(422400) 중 출생연도가 기준 이하인 공고를 골라, image 표의 1번 사진 원본을
S3 에서 받아 data/eval/cat_photos_adult/<desertionNo>.<확장자> 로 저장하고 manifest.csv 를 쓴다.
읽기 전용: 표를 쓰거나 지우지 않는다. 보호자 실명·연락처·특이사항·상세 글 칸은 읽지 않는다.
data/ 아래는 커밋하지 않는다(AGENTS.md).

선택 규칙: 순종(한국 고양이·믹스묘·기타 제외)은 품종마다 --per-breed 장까지 먼저 담고,
나머지는 털색 계열(color_tag)을 돌아가며 한국 고양이·믹스묘에서 무작위(seed 고정)로 채운다.

사용 (PC 레포 루트, AWS 로그인 뒤):
    python scripts/download_cat_adult_photos.py --profile rebom [--silver-env test] [--n 80]
운영(prod) 환경은 REBOM_SILVER_PROD_ENABLED=1 을 사람이 직접 켠 셸에서만 읽힌다.
"""
from __future__ import annotations

import argparse
import csv
import random
import sys
from collections import defaultdict
from pathlib import Path

CAT = "422400"
NOT_PURE = {"한국 고양이", "믹스묘", "기타", "고양이", "", None}
NOTICE_COLS = ("desertion_no", "birth_year", "age_note", "breed_name_raw", "is_mix", "sex_code", "neuter_code",
               "weight_kg", "color_raw", "color_tag", "color_pattern", "status_group", "notice_start_date")
OUT = Path("data/eval/cat_photos_adult")


def eligible(rows: list[dict], max_birth_year: int, min_weight: float, exclude: set) -> list[dict]:
    """성묘 후보만 남긴다. 출생연도가 기준 이하, 공고 나이 칸에 '60일'이 없고, 몸무게가 min_weight 이상(없으면 제외), 이미 쓴 공고 제외.

    출생연도만 보면 보호소가 연도를 잘못 적은 새끼(0.2~1kg, '2023(60일미만)')가 섞인다(2026-12-02 확인)."""
    out = []
    for r in rows:
        if r["desertion_no"] in exclude or not r.get("birth_year") or int(r["birth_year"]) > max_birth_year:
            continue
        if "60일" in str(r.get("age_note") or ""):
            continue
        w = r.get("weight_kg")
        if w is None or float(w) < min_weight:
            continue
        out.append(r)
    return out


def pick(rows: list[dict], n: int, per_breed: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    rows = sorted(rows, key=lambda r: r["desertion_no"])
    rng.shuffle(rows)
    chosen, by_breed = [], defaultdict(int)
    for r in rows:
        b = r.get("breed_name_raw")
        if b not in NOT_PURE and by_breed[b] < per_breed:
            by_breed[b] += 1
            chosen.append(r)
    groups: dict = defaultdict(list)
    for r in rows:
        if r.get("breed_name_raw") in NOT_PURE:
            groups[str(r.get("color_tag"))].append(r)
    order = sorted(groups)
    while len(chosen) < n and any(groups.values()):
        for k in order:
            if groups[k] and len(chosen) < n:
                chosen.append(groups[k].pop())
    return chosen[:n]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", default="rebom")
    ap.add_argument("--silver-env", default="test")
    ap.add_argument("--max-birth-year", type=int, default=2024, help="이 해 이하 출생만 성묘로 본다")
    ap.add_argument("--n", type=int, default=80)
    ap.add_argument("--min-weight", type=float, default=1.5, help="이 몸무게(kg) 미만은 새끼로 보고 뺀다")
    ap.add_argument("--exclude-manifest", action="append", default=[], help="이미 받은 사진의 manifest.csv (여러 번 가능). 그 공고는 다시 뽑지 않는다")
    ap.add_argument("--per-breed", type=int, default=5)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    sys.path.insert(0, "src")
    import boto3
    from pyiceberg.expressions import EqualTo
    from rebom.storage.silver.aws_catalog import get_aws_catalog
    from rebom.storage.silver.environment_config import get_silver_environment

    env = get_silver_environment(a.silver_env)
    cat = get_aws_catalog(profile=a.profile)
    cols = {f.name for f in cat.load_table(env.notice_table).schema().fields}
    rows = cat.load_table(env.notice_table).scan(
        row_filter=EqualTo("species_code", CAT), selected_fields=tuple(c for c in NOTICE_COLS if c in cols)
    ).to_arrow().to_pylist()
    exclude = set()
    for m in a.exclude_manifest:
        exclude |= {r["desertion_no"] for r in csv.DictReader(open(m, encoding="utf-8"))}
    rows = eligible(rows, a.max_birth_year, a.min_weight, exclude)
    print(f"성묘 후보 {len(rows)}건 (출생 {a.max_birth_year} 이하, {a.min_weight}kg 이상, 제외 {len(exclude)}건)")

    imgs = {}
    for r in cat.load_table(env.image_table).scan(
        row_filter=EqualTo("image_slot", "1"), selected_fields=("desertion_no", "original_s3_key", "serving_s3_key")
    ).to_arrow().to_pylist():
        imgs[r["desertion_no"]] = r
    rows = [r for r in rows if r["desertion_no"] in imgs]
    chosen = pick(rows, a.n, a.per_breed, a.seed)

    bucket = env.iceberg_prefix.split("/")[2]
    s3 = boto3.Session(profile_name=a.profile).client("s3")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = []
    for r in chosen:
        no, im = r["desertion_no"], imgs[r["desertion_no"]]
        status, name = "ok", ""
        for key in (im.get("original_s3_key"), im.get("serving_s3_key")):
            if not key:
                continue
            try:
                body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
                name = f"{no}.{key.rsplit('.', 1)[-1].lower()}"
                (out / name).write_bytes(body)
                break
            except Exception as e:  # noqa: BLE001 - 일회성, 실패는 표에 남김
                status = f"fail:{type(e).__name__}"
        else:
            name = ""
        if name:
            status = "ok"
        manifest.append({"file": name, "status": status, "desertion_no": no, "group": "adult",
                         **{k: r.get(k) for k in NOTICE_COLS if k != "desertion_no"}})
    with (out / "manifest.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(manifest[0]))
        w.writeheader()
        w.writerows(manifest)
    ok = sum(m["status"] == "ok" for m in manifest)
    print(f"{ok}/{len(manifest)} saved -> {out}")


if __name__ == "__main__":
    main()
