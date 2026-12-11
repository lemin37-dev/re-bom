from rebom.serving.sync.plan import notice_row


def make_notice():
    return {
        "desertion_no": "123456789",
        "status_group": "PROTECTING",
        "care_reg_no": "12345",
    }


def test_region_mapping_preserves_address():
    address = "\uc804\ub77c\ubd81\ub3c4 \uc804\uc8fc\uc2dc"

    row = notice_row(
        make_notice(),
        {
            "care_address": address,
            "sido": "\uc804\ubd81\ud2b9\ubcc4\uc790\uce58\ub3c4",
        },
    )

    assert row["care_address"] == address
    assert row["care_sido"] == "\uc804\ubd81\ud2b9\ubcc4\uc790\uce58\ub3c4"


def test_legacy_shelter_without_region():
    row = notice_row(
        make_notice(),
        {"care_address": "legacy address"},
    )

    assert row["care_sido"] is None
    assert row["care_address"] == "legacy address"


def test_missing_shelter():
    row = notice_row(make_notice(), None)

    assert row["care_sido"] is None


def test_region_change_updates_hash():
    old = notice_row(
        make_notice(),
        {"care_address": "address"},
    )

    new = notice_row(
        make_notice(),
        {"care_address": "address", "sido": "region"},
    )

    assert old["content_hash"] != new["content_hash"]


def test_region_mapping_is_idempotent():
    shelter = {
        "care_address": "address",
        "sido": "region",
    }

    first = notice_row(make_notice(), shelter)
    second = notice_row(make_notice(), shelter)

    assert first == second


from datetime import datetime, timezone

import pytest

from rebom.serving.sync.plan import plan_notices


NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "shelter, expected_sido, expected_updates",
    [
        ({"care_address": "address"}, "region", 0),
        ({"care_address": "changed"}, None, 1),
        ({"care_address": "address", "sido": None}, None, 1),
        ({"care_address": "address", "sido": "new_region"}, "new_region", 1),
        ({"care_address": "address", "sido": "region"}, "region", 0),
    ],
)
def test_region_guard(shelter, expected_sido, expected_updates):
    notice = make_notice()

    previous = notice_row(
        notice,
        {"care_address": "address", "sido": "region"},
    )

    existing = {previous["desertion_no"]: previous}
    current = notice_row(notice, shelter, include_region_metadata=True)

    result = plan_notices([current], existing, NOW)

    assert len(result.upserts) == expected_updates

    final = result.upserts[0] if result.upserts else previous
    assert final["care_sido"] == expected_sido

    if result.upserts:
        assert "_sido_available" not in final


def test_region_guard_does_not_preserve_across_shelters():
    notice = make_notice()
    previous = notice_row(
        notice,
        {"care_address": "address", "sido": "region"},
    )

    existing = {previous["desertion_no"]: previous}

    current = notice_row(
        {**notice, "care_reg_no": "different"},
        {"care_address": "address"},
        include_region_metadata=True,
    )

    result = plan_notices([current], existing, NOW)

    assert len(result.upserts) == 1
    assert result.upserts[0]["care_sido"] is None
