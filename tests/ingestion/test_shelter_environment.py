import pytest

from rebom.ingestion.shelter_environment import (
    SHELTER_BUCKET,
    SHELTER_PREFIXES,
    validate_shelter_environment,
)


@pytest.fixture(autouse=True)
def setup_environment(monkeypatch):
    monkeypatch.setenv("REBOM_S3_BUCKET", SHELTER_BUCKET)
    monkeypatch.delenv("REBOM_SILVER_PROD_ENABLED", raising=False)


def test_default_test_environment(monkeypatch):
    monkeypatch.setenv("REBOM_S3_PREFIX", SHELTER_PREFIXES["test"])

    assert validate_shelter_environment() == (
        SHELTER_BUCKET,
        SHELTER_PREFIXES["test"],
    )


def test_prod_disabled(monkeypatch):
    monkeypatch.setenv("REBOM_S3_PREFIX", SHELTER_PREFIXES["prod"])

    with pytest.raises(RuntimeError, match="PROD_DISABLED"):
        validate_shelter_environment("prod")


def test_prod_explicit_activation(monkeypatch):
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")
    monkeypatch.setenv("REBOM_S3_PREFIX", SHELTER_PREFIXES["prod"])

    assert validate_shelter_environment("prod") == (
        SHELTER_BUCKET,
        SHELTER_PREFIXES["prod"],
    )


@pytest.mark.parametrize("environment,source", [
    ("test", "prod"),
    ("prod", "test"),
])
def test_cross_prefix_blocked(monkeypatch, environment, source):
    monkeypatch.setenv("REBOM_SILVER_PROD_ENABLED", "1")
    monkeypatch.setenv("REBOM_S3_PREFIX", SHELTER_PREFIXES[source])

    with pytest.raises(RuntimeError, match="DETAIL_SOURCE_PREFIX_MISMATCH"):
        validate_shelter_environment(environment)


def test_wrong_bucket(monkeypatch):
    monkeypatch.setenv("REBOM_S3_BUCKET", "wrong-bucket")
    monkeypatch.setenv("REBOM_S3_PREFIX", SHELTER_PREFIXES["test"])

    with pytest.raises(RuntimeError, match="DETAIL_BUCKET_MISMATCH"):
        validate_shelter_environment("test")


def test_empty_prefix(monkeypatch):
    monkeypatch.setenv("REBOM_S3_PREFIX", "")

    with pytest.raises(RuntimeError, match="DETAIL_SOURCE_PREFIX_MISMATCH"):
        validate_shelter_environment("test")


def test_unknown_environment():
    with pytest.raises(ValueError, match="UNKNOWN_SHELTER_ENVIRONMENT"):
        validate_shelter_environment("unknown")
