"""챗봇 품종 '생활 경향' 자료(src/rebom/serving/chat/data/breed_trends.json)를 만든다. 일회성, 다시 돌리면 같은 결과.

자료: Darwin's Ark 보호자 설문 (Morrill 외 2022, Science, doi:10.5061/dryad.g4f4qrfr0, CC0-1.0).
Zenodo 사본(https://zenodo.org/records/6522639)의 DarwinsArk.zip 을 풀어 그 폴더를 --darwin 으로 준다.
같은 묶음의 ReferenceData_stereotypes_*.csv(AKC 기질 점수·설명)는 AKC 내용이라 쓰지 않는다.

규칙(12-09 결정):
- 품종마다 그 문항에 답한 개가 20마리 이상일 때만 본다.
- '자주·항상' 또는 '그렇다·매우 그렇다' 비율의 99% Wilson 범위가 전체 평균을 벗어날 때만 '많은 편'/'적은 편'으로 남긴다.
- 범위 안이면 남기지 않는다('비슷하다'고 말하지 않는다).

    python scripts/chat/build_breed_trends.py --darwin <풀어 둔 DarwinsArk 폴더>
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BREED_INFO = ROOT / "src/rebom/serving/chat/data/breed_info.json"
OUT = ROOT / "src/rebom/serving/chat/data/breed_trends.json"
SOURCE = "Darwin's Ark 설문"
URL = "https://doi.org/10.5061/dryad.g4f4qrfr0"
MIN_DOGS = 20
Z99 = 2.576

OFTEN = ("Often", "Always")
AGREE = ("Strongly Agree", "Agree")
# 설문 문항 번호 → (근거 칸 이름, 축, 행동(쉬운 한국어), '그렇다'로 셀 답)
QUESTIONS: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "19": ("alone_whine", "혼자 있기", "혼자 있을 때 자주 낑낑댐", OFTEN),
    "40": ("damage", "혼자 있기", "문·울타리·벽을 자주 망가뜨림", OFTEN),
    "6": ("active", "활동량", "늘 움직이고 놀고 싶어 함", AGREE),
    "108": ("calm", "활동량", "대체로 차분함", AGREE),
    "78": ("cat", "다른 동물", "고양이에게 공격적으로 행동함", AGREE),
    "22": ("dog_play", "다른 동물", "다른 개와 잘 놂", AGREE),
    "79": ("dog_pushy", "다른 동물", "다른 개에게 밀어붙이는 편", AGREE),
    "42": ("stranger_friendly", "사람", "처음 보는 사람에게 친근함", AGREE),
    "46": ("stranger_fear", "사람", "처음 보는 사람을 무서워함", AGREE),
    "86": ("noise", "소리", "소리에 민감함", AGREE),
    "17": ("howl", "소리", "하울링을 자주 함", OFTEN),
    "23": ("recall", "산책", "목줄 없이 불렀을 때 바로 옴", AGREE),
}
# FCI 표준 이름(소문자)이 Darwin's Ark 품종 이름과 다를 때. 푸들은 세 크기를 합친다
ALIAS = {
    "poodle": ["poodle", "toy poodle", "miniature poodle"], "shiba": ["shiba inu"], "brittany spaniel": ["brittany"],
    "english pointer": ["pointer"], "hungarian short-haired pointer (vizsla)": ["vizsla"], "bulldog": ["english bulldog"],
    "australian silky terrier": ["silky terrier"],
    "miniature schnauzer / fci 182 schnauzer / fci 181 giant schnauzer":
        ["miniature schnauzer", "standard schnauzer", "giant schnauzer"],
    "belgian shepherd dog": ["belgian shepherd", "belgian malinois", "malinois"],
    "dobermann": ["doberman pinscher", "dobermann"], "pyrenean mountain dog": ["great pyrenees"],
    "st. bernard": ["saint bernard", "st. bernard"], "welsh corgi (pembroke)": ["pembroke welsh corgi"],
    "welsh corgi (cardigan)": ["cardigan welsh corgi"], "german short- haired pointing dog": ["german shorthaired pointer"],
    "italian sighthound": ["italian greyhound"], "continental toy spaniel": ["papillon"],
}


def wilson(k: int, n: int, z: float = Z99) -> tuple[float, float]:
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return mid - half, mid + half


def darwin_names(fci_standard: str) -> list[str]:
    en = re.sub(r"^FCI \d+\s*", "", fci_standard).lower()
    return ALIAS.get(en, [en]) if en else []


def build(darwin: Path) -> dict:
    dogs = {r["id"]: r["consensus_breed"] for r in csv.DictReader(open(darwin / "DarwinsArk_20191115_dogs.csv", encoding="utf-8"))}
    counts = {q: collections.defaultdict(collections.Counter) for q in QUESTIONS}
    with open(darwin / "DarwinsArk_20191115_answers.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            q = r["question"]
            if q in QUESTIONS:
                counts[q][dogs.get(r["dog"], "")][r["option"] in QUESTIONS[q][3]] += 1
    overall = {q: sum(c[True] for c in counts[q].values()) / sum(sum(c.values()) for c in counts[q].values())
               for q in QUESTIONS}
    breeds_out: dict[str, dict] = {}
    info = json.loads(BREED_INFO.read_text(encoding="utf-8"))["breeds"]
    for ko, b in info.items():
        names = darwin_names((b["fields"].get("fci_standard") or {}).get("value", ""))
        items = {}
        for q, (key, _, _, _) in QUESTIONS.items():
            k = sum(counts[q][x][True] for x in names)
            n = sum(sum(counts[q][x].values()) for x in names)
            if n < MIN_DOGS:
                continue
            lo, hi = wilson(k, n)
            if lo > overall[q] or hi < overall[q]:
                items[key] = {"dir": "more" if lo > overall[q] else "less", "n": n, "pct": round(100 * k / n)}
        if items:
            breeds_out[ko] = items
    return {
        "source": SOURCE, "url": URL, "license": "CC0-1.0",
        "rule": f"그 문항에 답한 개 {MIN_DOGS}마리 이상, 99% 범위가 전체 평균을 벗어날 때만",
        "questions": {key: {"axis": axis, "behavior": text, "overall_pct": round(100 * overall[q])}
                      for q, (key, axis, text, _) in QUESTIONS.items()},
        "breeds": breeds_out,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--darwin", type=Path, required=True, help="DarwinsArk.zip 을 푼 폴더")
    data = build(ap.parse_args().darwin)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{OUT.relative_to(ROOT)}: 품종 {len(data['breeds'])} · 문장 {sum(len(v) for v in data['breeds'].values())}")


if __name__ == "__main__":
    main()
