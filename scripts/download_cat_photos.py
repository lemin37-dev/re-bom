"""고양이 공고 대표 사진 내려받기 (눈으로 보며 털·눈매 특징을 확인하기 위한 일회성 스크립트).

data/sample/rescue_sample.json 의 고양이(upKindCd 422400) 공고에서 popfile1 사진을 받아
data/eval/cat_photos/<desertionNo>.<확장자> 로 저장하고 manifest.csv 에 나이·털색·품종을 적는다.
data/ 아래는 커밋하지 않는다(AGENTS.md). 보호자 실명·연락처 칸은 쓰지 않는다.

사용 (PC 레포 루트):  python scripts/download_cat_photos.py
"""
from __future__ import annotations

import csv
import json
import time
import urllib.request
from pathlib import Path

SRC = Path("data/sample/rescue_sample.json")
OUT = Path("data/eval/cat_photos")


def main() -> None:
    items = json.loads(SRC.read_text(encoding="utf-8"))
    cats = [x for x in items if str(x.get("upKindCd")) == "422400" and x.get("popfile1")]
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for x in cats:
        url = x["popfile1"]
        ext = url.rsplit(".", 1)[-1].lower()[:4]
        path = OUT / f"{x['desertionNo']}.{ext}"
        status = "ok"
        if not path.exists():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                path.write_bytes(urllib.request.urlopen(req, timeout=30).read())
                time.sleep(0.2)
            except Exception as e:  # noqa: BLE001 - 일회성, 실패는 표에 남김
                status = f"fail:{type(e).__name__}"
        rows.append({"file": path.name, "status": status, "age": x.get("age"), "color": x.get("colorCd"),
                     "kind": x.get("kindNm"), "state": x.get("processState"), "sex": x.get("sexCd")})
    with (OUT / "manifest.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{sum(r['status'] == 'ok' for r in rows)}/{len(rows)} saved -> {OUT}")


if __name__ == "__main__":
    main()
