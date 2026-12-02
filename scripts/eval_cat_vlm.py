"""고양이 사진에 사진 태깅 VLM 을 돌려 답을 모은다 (일회성 평가 스크립트).

모델·공급자·해상도·reasoning·temperature·사진 준비는 운영 설정(version_config, image_input)을 그대로 쓰고,
질문지만 scripts/cat_trait_prompt.py 의 고양이용 시험판(cat-v1, cat-v2)을 쓴다. src 는 바꾸지 않는다.
사진당 2회. 결과는 data/eval/cat_vlm/results_<질문지>.jsonl 에 한 줄씩 쌓고, 이미 받은 (사진, 회차)는 건너뛴다.
키는 .env 의 OPENROUTER_KEY_TAG_IMG 를 load_key 가 읽는다(출력·기록하지 않는다).

사용 (PC 레포 루트):
    python scripts/eval_cat_vlm.py --prompt cat-v3 --limit 3    # 소량 시험
    python scripts/eval_cat_vlm.py --prompt cat-v3              # 성묘 100장 x 2회
    python scripts/eval_cat_vlm.py --photos data/eval/cat_photos_adult2 --id-prefix B --suffix _set2   # 2차 사진
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, "src")
from rebom.common.openrouter import AccountError, ChatRequest, OpenRouterClient  # noqa: E402
from rebom.tagging import image_input, version_config as vc  # noqa: E402

import cat_trait_prompt as cat  # noqa: E402  (scripts/ 의 시험용 고양이 질문지)

KEY_ENV = "OPENROUTER_KEY_TAG_IMG"
PHOTOS = Path("data/eval/cat_photos_adult")  # --photos 로 바꾼다
OUT_DIR = Path("data/eval/cat_vlm")


def request(image: bytes, mime: str, version: str) -> ChatRequest:
    spec = cat.SPECS[version]
    return ChatRequest(
        model=vc.MODEL, provider=vc.PROVIDER, system=spec["system"], prompt=spec["user"],
        schema=cat.response_schema(version), schema_name="trait", image=image, image_mime=mime,
        reasoning_effort=vc.REASONING, media_resolution=vc.MEDIA_RESOLUTION, temperature=vc.TEMPERATURE,
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--prompt", choices=tuple(cat.SPECS), default="cat-v3")
    ap.add_argument("--photos", default=str(PHOTOS), help="사진 폴더(manifest.csv 가 있어야 함)")
    ap.add_argument("--id-prefix", default="A", help="사진 번호 앞글자 (A001, B001 ...)")
    ap.add_argument("--suffix", default="", help="결과 파일 이름 뒤에 붙일 말. 예: _set2")
    a = ap.parse_args()

    photos = Path(a.photos)
    rows = [r for r in csv.DictReader(open(photos / "manifest.csv", encoding="utf-8")) if r["status"] == "ok"]
    items = [(f"{a.id_prefix}{i:03d}", r["file"]) for i, r in enumerate(rows, 1)]
    if a.limit:
        items = items[: a.limit]
    out = OUT_DIR / f"results_{a.prompt}{a.suffix}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        for line in out.read_text(encoding="utf-8").splitlines():
            d = json.loads(line)
            if "error" not in d:
                done.add((d["id"], d["run"]))
    jobs = [(i, f, run) for i, f in items for run in (1, 2) if (i, run) not in done]
    print(f"호출 {len(jobs)}건 (모델 {vc.MODEL}, 공급자 {vc.PROVIDER}, 질문지 {a.prompt})")
    client = OpenRouterClient(KEY_ENV, app_name="rebom-cat-eval")
    lock = threading.Lock()
    stop = threading.Event()
    totals = {"cost": 0.0, "n": 0, "fail": 0}

    def work(job):
        pid, fname, run = job
        if stop.is_set():
            return
        rec = {"id": pid, "run": run, "file": fname}
        try:
            img, mime = image_input.prepare_image((photos / fname).read_bytes())
            res = client.chat(request(img, mime, a.prompt))
            rec.update(cat.parse_answer(res.json(), a.prompt), cost_usd=res.cost_usd, prompt_tokens=res.prompt_tokens,
                       completion_tokens=res.completion_tokens, latency_ms=res.latency_ms, response_model=res.response_model)
        except AccountError as e:
            stop.set()
            rec["error"] = f"account:{e}"[:200]
        except Exception as e:  # noqa: BLE001 - 한 장의 실패는 기록하고 계속
            rec["error"] = f"{type(e).__name__}: {e}"[:200]
        with lock:
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            totals["n"] += 1
            totals["fail"] += "error" in rec
            totals["cost"] += float(rec.get("cost_usd") or 0)

    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(work, jobs))
    print("완료 %d건, 실패 %d건, 비용 합계 USD %.4f" % (totals["n"], totals["fail"], totals["cost"]))


if __name__ == "__main__":
    main()
