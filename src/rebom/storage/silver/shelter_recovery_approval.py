from datetime import datetime, timedelta


def filter_approved_evidence(evidence, now, max_age_days=30):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("TIMEZONE_REQUIRED")

    if type(max_age_days) is not int or not 1 <= max_age_days <= 30:
        raise ValueError("INVALID_MAX_AGE")

    accepted = {}
    rejected = {}

    for key, record in evidence.items():
        if record.get("approved") is not True:
            rejected[key] = "NOT_APPROVED"
            continue

        approver = record.get("approved_by")

        if not isinstance(approver, str) or not approver.strip():
            rejected[key] = "APPROVER_MISSING"
            continue

        try:
            checked = datetime.fromisoformat(
                record["verified_at"]
            )
            approved = datetime.fromisoformat(
                record["approved_at"]
            )

            if any(
                value.tzinfo is None
                or value.utcoffset() is None
                for value in (checked, approved)
            ):
                raise ValueError("TIMEZONE_REQUIRED")

        except (KeyError, TypeError, ValueError):
            rejected[key] = "INVALID_TIMESTAMP"
            continue

        if not checked <= approved <= now:
            rejected[key] = "INVALID_APPROVAL_ORDER"
            continue

        if now - checked >= timedelta(days=max_age_days):
            rejected[key] = "EVIDENCE_EXPIRED"
            continue

        accepted[key] = dict(record)

    return accepted, rejected
