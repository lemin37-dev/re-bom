CREATE TABLE service_shelter_detail (
    care_reg_no varchar(20) PRIMARY KEY,
    care_name text,
    care_address text,
    care_tel text,
    org_name text,
    latitude double precision,
    longitude double precision,
    facility_type text,
    weekday_open_time text,
    weekday_close_time text,
    weekend_open_time text,
    weekend_close_time text,
    closed_days text,
    source_updated_date date,
    coordinate_status text NOT NULL,
    content_hash char(64) NOT NULL,
    silver_snapshot_id bigint NOT NULL,
    synced_at timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT shelter_coordinate_pair CHECK (
        (latitude IS NULL) = (longitude IS NULL)
    ),

    CONSTRAINT shelter_coordinate_status CHECK (
        coordinate_status IN (
            'range_valid',
            'missing',
            'invalid',
            'out_of_range',
            'address_conflict',
            'address_missing',
            'address_changed',
            'coordinate_conflict'
        )
    ),

    CONSTRAINT shelter_coordinate_range CHECK (
        latitude IS NULL OR (
            latitude BETWEEN 33 AND 38.7
            AND longitude BETWEEN 124.5 AND 132
        )
    )
);

COMMENT ON TABLE service_shelter_detail IS
    'Silver 보호소 상세정보의 서비스용 사본';

ALTER TABLE sync_state
    DROP CONSTRAINT sync_state_route_check;

ALTER TABLE sync_state
    ADD CONSTRAINT sync_state_route_check
    CHECK (
        route IN (
            'notice_status',
            'photo_vector',
            'tag',
            'text_vector',
            'shelter_detail'
        )
    );
