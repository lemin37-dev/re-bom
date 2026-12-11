"""shelter_gold_cli 의 운영 DB 안전장치: 운영 동기화는 운영 DB 시크릿을 명시해야 한다 (T3a)."""
import sys

import pytest

from rebom.serving.sync import shelter_gold_cli


def _run(monkeypatch, secret_id):
    monkeypatch.setattr(sys, "argv", ["shelter_gold_cli", "--environment", "prod"])
    monkeypatch.setenv("REBOM_SHELTER_RDS_PROD_ENABLED", "1")
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")  # Silver prod 열기(storage.silver.environment_config)
    if secret_id is None:
        monkeypatch.delenv("REBOM_DB_SECRET_ID", raising=False)
    else:
        monkeypatch.setenv("REBOM_DB_SECRET_ID", secret_id)
    # 시크릿 확인을 지나면 db_params 를 부른다. 엉뚱한 주소를 돌려줘 다음 안전장치에서 멈추게 한다(AWS 호출 없음)
    import rebom.common.migrate as migrate
    monkeypatch.setattr(migrate, "db_params", lambda: {"host": "example.invalid", "port": 5432, "dbname": "rebom"})
    shelter_gold_cli.main()


@pytest.mark.parametrize("secret_id", [None, "rebom/dev/rebom-db", "rebom/other"])
def test_prod_requires_prod_secret(monkeypatch, secret_id):
    with pytest.raises(RuntimeError, match="UNEXPECTED_DATABASE_SECRET"):
        _run(monkeypatch, secret_id)


def test_prod_secret_passes_secret_guard(monkeypatch):
    with pytest.raises(RuntimeError, match="UNEXPECTED_PROD_DATABASE_TARGET"):
        _run(monkeypatch, "rebom/prod/rebom-db")
