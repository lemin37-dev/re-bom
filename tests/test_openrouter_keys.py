"""OpenRouter 키별 사용액·한도 (rebom.common.openrouter_keys). 실제 API 대신 가짜 응답."""
from rebom.common import openrouter_keys as ok


class Resp:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.body


class Secrets:
    def get_secret_value(self, SecretId):
        assert SecretId == "rebom/dev/alert/openrouter_mgmt_key"
        return {"SecretString": "sk-mgmt\n"}


def test_collect_prod_only_and_usage_within_limit_period():
    """12/3 실제 응답 모양: usage 는 누적, 한도에 쓰인 금액은 limit - limit_remaining. dev·Default 키는 뺀다."""
    rows = [{"name": "rebom-tag-img-prod", "label": "sk-or-v1-abc...", "usage": 55.3, "limit": 50, "limit_remaining": 41.35,
             "limit_reset": "monthly", "disabled": False},
            {"name": "rebom-embed-prod", "label": "sk-or-v1-def...", "usage": 2.08, "limit": 20, "limit_remaining": 18.9},
            {"name": "rebom-tag-img-dev", "usage": 3.8, "limit": 20, "limit_remaining": 16.2},
            {"name": "Default key", "usage": 0, "limit": 100, "limit_remaining": 100},
            {"name": "rebom-old-prod", "usage": 9, "limit": 10, "limit_remaining": 1, "disabled": True},
            {"name": "rebom-search-llm-prod", "usage": 0.004, "limit": None}]

    def get(url, headers, timeout):
        assert url == ok.API and headers["Authorization"] == "Bearer sk-mgmt"
        return Resp({"data": rows})

    out = ok.collect(secretsmanager=Secrets(), get=get)
    assert out == [{"name": "tag-img", "usage": 8.65, "limit": 50.0}, {"name": "embed", "usage": 1.1, "limit": 20.0},
                   {"name": "search-llm", "usage": 0.004, "limit": None}]
    assert "sk-or" not in str(out)
