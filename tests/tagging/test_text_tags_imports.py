"""글 태깅이 임베딩·사진 태깅 코드에 기대지 않는지 (2026-12-01). 글 태깅 이미지·DAG 를 따로 두기 위한 조건."""
from __future__ import annotations

import subprocess
import sys

FORBIDDEN = ("rebom.embedding", "rebom.tagging.run_photo_tags", "rebom.tagging.breed_tags", "rebom.tagging.trait_tags",
             "rebom.tagging.image_input", "rebom.tagging.version_config")


def test_run_text_tags_does_not_import_embedding_or_photo_tagging():
    code = (
        "import sys, rebom.tagging.run_text_tags\n"
        f"bad = sorted(m for m in sys.modules if m.startswith({FORBIDDEN!r}))\n"
        "print('\\n'.join(bad))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "", f"글 태깅이 가져오면 안 되는 모듈: {out}"
