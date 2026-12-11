# Shelter Coordinate Fallback and Recovery

## Summary

- Missing shelter detail records: 54 IDs
- Active unmatched notices: 1088
- Fallback recovery: 3 IDs / 56 notices
- Coordinate conflict recovery candidates: 10 IDs / 499 notices
- Total potential improvement: 555 active notices
- Production deployment: NOT PERFORMED

## Fallback Policy

- Preserve the original shelter registration ID.
- Require exact name and address matches.
- Require normalized phone number match.
- Reject ambiguous candidates.
- Reject inconsistent notice identities.
- Require valid and displayable coordinates.
- Never override an existing shelter detail ID.

## Coordinate Recovery Policy

- Preserve Bronze source coordinates.
- Keep the existing 100-meter conflict threshold.
- Require independent address verification.
- Reject invalid coordinates and excessive distance.
- Check reference coordinate consistency.
- Check conflicts with other valid coordinates.
- Require explicit approval and expiration checks.
- Proposed maximum evidence age: 30 days.
- Revoke recovery when evidence becomes invalid.

## Production Data Validation

Silver snapshot: 6375737525459910880

- Total shelter detail rows: 301
- Conflict records evaluated: 12
- Recovery candidates: 10
- Outliers retained as blocked: 2
- Directly affected active notices: 499
- Address mismatches: 0

Blocked registration IDs:

- 326331201100001
- 326334202600001

## Performance

Measured median query latency:

- Baseline: 54.94 ms
- Original fallback: 85.93 ms
- Failed optimization: 2635.34 ms

The MATERIALIZED CTE optimization was reverted.

Its execution plan increased repeated notice scans
from 3 to 344.

These measurements cover shelter aggregation SQL,
not complete API response latency.

## Testing

- Latest related regression: 188 passed
- Known baseline failures: 3 deselected
- New regression failures observed: 0
- Silver to Gold to PostgreSQL to API: PASS
- Replay and recovery revocation: PASS

Known failures reproduced at baseline fbf0647:

- test_visible_rows_and_health
- test_reconnects_after_connection_drop
- test_normalized_shelter_region

## Deployment Restrictions

- Recovery evidence persistence is not implemented.
- Approval identity and access control require team review.
- Evidence usage and retention policy require confirmation.
- Recovery is not connected to the scheduled production job.
- Full API load testing remains pending.
- Production schemas and data were not modified.
- Team approval is required before merge or deployment.
