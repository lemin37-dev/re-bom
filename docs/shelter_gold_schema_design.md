# Shelter Gold Data Contract

## Purpose

Build a service-ready shelter projection from a committed Silver snapshot.

## Tables

- Test: rebom_gold.gold_shelter_serving_test
- Prod: rebom_gold.gold_shelter_serving
- Key: care_reg_no

## Input

- Silver shelter detail committed state
- Pinned Silver snapshot
- Existing Silver coordinate status

## Serving Policy v1

- range_valid: expose valid source coordinates
- other statuses: hide map coordinates
- Keep shelter information even when coordinates are blocked
- Never overwrite Silver source coordinates
- No automatic deletion
- No external geocoding result persistence

## Additional Fields

- care_sido
- serving_latitude
- serving_longitude
- map_displayable
- validation_status
- policy_version
- source_hash
- silver_snapshot_id
- gold_run_id
- gold_updated_at

## Incremental Processing

- Compare source hash and policy version
- Upsert new and changed rows only
- Preserve unchanged rows
- Reject invalid or duplicate keys
- Track successful input and output snapshots

## Verification

- Environment isolation
- Source snapshot consistency
- Coordinate exposure policy
- Duplicate prevention
- Idempotency
- No automatic deletion

## Deferred

- External geocoding policy approval
- Address-level coordinate verification
- Manual coordinate correction workflow
