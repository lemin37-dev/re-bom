ALTER TABLE service_shelter_detail
    ADD COLUMN gold_snapshot_id bigint,
    ADD COLUMN policy_version text,
    ADD COLUMN map_displayable boolean;

ALTER TABLE service_shelter_detail
    ADD CONSTRAINT shelter_gold_snapshot_valid CHECK (
        gold_snapshot_id IS NULL OR gold_snapshot_id > 0
    ),
    ADD CONSTRAINT shelter_gold_metadata_pair CHECK (
        (
            gold_snapshot_id IS NULL
            AND policy_version IS NULL
            AND map_displayable IS NULL
        )
        OR (
            gold_snapshot_id IS NOT NULL
            AND policy_version IS NOT NULL
            AND map_displayable IS NOT NULL
        )
    ),
    ADD CONSTRAINT shelter_gold_coordinate_policy CHECK (
        map_displayable IS NULL
        OR (
            map_displayable = TRUE
            AND coordinate_status = 'range_valid'
            AND latitude IS NOT NULL
            AND longitude IS NOT NULL
        )
        OR (
            map_displayable = FALSE
            AND latitude IS NULL
            AND longitude IS NULL
        )
    );

COMMENT ON TABLE service_shelter_detail IS
    'Gold shelter serving data projected to RDS';

COMMENT ON COLUMN service_shelter_detail.gold_snapshot_id IS
    'Gold snapshot used for the last row change';

COMMENT ON COLUMN service_shelter_detail.policy_version IS
    'Gold coordinate serving policy version';

COMMENT ON COLUMN service_shelter_detail.map_displayable IS
    'Whether source coordinates may be exposed on the map';

ALTER TABLE sync_state
    ADD COLUMN shelter_gold_snapshot_id bigint,
    ADD COLUMN shelter_silver_snapshot_id bigint;

ALTER TABLE sync_state
    ADD CONSTRAINT shelter_sync_snapshot_pair CHECK (
        (
            shelter_gold_snapshot_id IS NULL
            AND shelter_silver_snapshot_id IS NULL
        )
        OR (
            route = 'shelter_detail'
            AND shelter_gold_snapshot_id IS NOT NULL
            AND shelter_silver_snapshot_id IS NOT NULL
            AND shelter_gold_snapshot_id > 0
            AND shelter_silver_snapshot_id > 0
        )
    );
