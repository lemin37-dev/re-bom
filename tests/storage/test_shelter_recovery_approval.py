from datetime import datetime, timezone
from copy import deepcopy

import pytest

from rebom.storage.silver.shelter_recovery_approval import (
    filter_approved_evidence,
)


NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)


def record():
    return {
        "approved": True,
        "approved_by": "test-reviewer",
        "verified_at": "2026-12-07T00:00:00+00:00",
        "approved_at": "2026-12-07T01:00:00+00:00",
    }


def test_approved():
    source = {"001": record()}
    original = deepcopy(source)

    accepted, rejected = filter_approved_evidence(
        source, NOW
    )

    assert accepted == source
    assert rejected == {}
    assert source == original


@pytest.mark.parametrize("changes,reason", [
    ({"approved": False}, "NOT_APPROVED"),
    ({"approved": 1}, "NOT_APPROVED"),
    ({"approved_by": ""}, "APPROVER_MISSING"),
    ({"approved_by": None}, "APPROVER_MISSING"),
    ({"verified_at": None}, "INVALID_TIMESTAMP"),
    ({"verified_at": "invalid"}, "INVALID_TIMESTAMP"),
    ({"verified_at": "2026-12-07"}, "INVALID_TIMESTAMP"),
    (
        {"approved_at": "2026-12-09T00:00:00+00:00"},
        "INVALID_APPROVAL_ORDER",
    ),
    (
        {"approved_at": "2026-12-06T00:00:00+00:00"},
        "INVALID_APPROVAL_ORDER",
    ),
    (
        {"verified_at": "2026-11-08T00:00:00+00:00"},
        "EVIDENCE_EXPIRED",
    ),
])
def test_rejected(changes, reason):
    source = record()
    source.update(changes)

    accepted, rejected = filter_approved_evidence(
        {"001": source}, NOW
    )

    assert accepted == {}
    assert rejected == {"001": reason}


def test_empty_evidence():
    assert filter_approved_evidence({}, NOW) == ({}, {})


@pytest.mark.parametrize("days", [0, -1, 31, True])
def test_invalid_expiration(days):
    with pytest.raises(ValueError):
        filter_approved_evidence({}, NOW, days)
