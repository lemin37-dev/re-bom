"""시크릿 이름 규칙 rebom/<stage>/<이름> (rebom.common.secret_names)."""
import pytest

from rebom.common.secret_names import secret_id


def test_default_stage_is_dev(monkeypatch):
    monkeypatch.delenv("REBOM_STAGE", raising=False)
    assert secret_id("embed/gemini_api_key") == "rebom/dev/embed/gemini_api_key"


def test_prod_stage(monkeypatch):
    monkeypatch.setenv("REBOM_STAGE", "prod")
    assert secret_id("ingest/slack_webhook_url") == "rebom/prod/ingest/slack_webhook_url"


def test_override_env_wins(monkeypatch):
    monkeypatch.setenv("REBOM_STAGE", "prod")
    monkeypatch.setenv("REBOM_X_SECRET_ID", "custom/name")
    assert secret_id("a/b", "REBOM_X_SECRET_ID") == "custom/name"
    monkeypatch.setenv("REBOM_X_SECRET_ID", "")
    assert secret_id("a/b", "REBOM_X_SECRET_ID") == "rebom/prod/a/b"


def test_unknown_stage_fails(monkeypatch):
    monkeypatch.setenv("REBOM_STAGE", "staging")
    with pytest.raises(ValueError):
        secret_id("a/b")
