"""OpenRouter 키별 사용액·한도 읽기 (하루 요약용, 12/3).

태깅·임베딩·검색이 키를 나눠 쓰고 키마다 한도가 있다(12/2: tag-img 혼자 한도의 8%). 한도에 가까워지면 그 기능이 멈추므로
출근 요약에 키별 사용액/한도를 한 줄로 보이고, 90% 이상이면 확인할 것에 올린다.

- 관리 키: Secrets Manager `rebom/<stage>/alert/openrouter_mgmt_key` (운영 `rebom/prod/alert/openrouter_mgmt_key`) (값 = 키 문자열 그대로). 파드 노드 역할로 읽는다.
- `GET /api/v1/keys` (관리 키 전용) → 키 목록. 운영(-prod) 키만, name·limit·limit_remaining·usage·disabled 만 쓴다.
- 키 값과 API 가 주는 label(키 앞부분)은 어디에도 남기지 않는다. 이름에서 앞 "rebom-" 과 뒤 "-prod" 를 떼어 보인다.
"""
from __future__ import annotations

from typing import Any, Callable

from rebom.common.secret_names import secret_id

SECRET_NAME = "alert/openrouter_mgmt_key"
API = "https://openrouter.ai/api/v1/keys"
WARN_RATIO = 0.9


def mgmt_key(secretsmanager) -> str:
    return str(secretsmanager.get_secret_value(SecretId=secret_id(SECRET_NAME, "REBOM_OPENROUTER_MGMT_SECRET_ID"))["SecretString"]).strip()


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """운영(-prod) 키만, 이름·이번 한도 기간 사용액·한도. 사용액이 큰 순.

    12/3 실제 응답: usage 는 누적이라 한도와 비교하면 안 된다(tag-img-prod 누적 $55 > 한도 $50 인데 남은 한도 $41).
    한도가 매달 초기화되는 키(limit_reset=monthly)도, 아닌 키도 한도 − limit_remaining 이 한도에 쓰인 금액이다.
    한도 없는 키는 누적 usage 를 보인다."""
    out = []
    for r in rows:
        name = str(r.get("name") or "")
        if r.get("disabled") or not name.endswith("-prod"):
            continue
        short = name.removeprefix("rebom-").removesuffix("-prod")
        limit = r.get("limit")
        if limit in (None, ""):
            out.append({"name": short, "usage": float(r.get("usage") or 0), "limit": None})
        else:
            limit = float(limit)
            left = r.get("limit_remaining")  # 없으면 누적 usage 로 (100% 로 잘못 보이지 않게)
            used = limit - float(left) if left not in (None, "") else float(r.get("usage") or 0)
            out.append({"name": short, "usage": round(used, 6), "limit": limit})
    return sorted(out, key=lambda k: -k["usage"])


def collect(*, secretsmanager, get: Callable | None = None) -> list[dict[str, Any]]:
    import requests

    get = get or requests.get
    r = get(API, headers={"Authorization": f"Bearer {mgmt_key(secretsmanager)}"}, timeout=20)
    r.raise_for_status()
    return summarize(r.json().get("data") or [])
