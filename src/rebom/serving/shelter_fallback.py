"""Conservative shelter coordinate fallback."""

def shelter_fallback_join(source: str) -> str:
    if source not in ("n", "c"):
        raise ValueError("INVALID_SHELTER_SOURCE")

    return f"""
    LEFT JOIN LATERAL (
        SELECT candidate.latitude,
               candidate.longitude,
               candidate.coordinate_status
        FROM (
            SELECT s.*,
                   count(*) OVER () AS candidate_count
            FROM service_shelter_detail s
            WHERE s.care_reg_no <> {source}.care_reg_no
              AND s.care_name = {source}.care_name
              AND s.care_address = {source}.care_address
              AND regexp_replace(
                  s.care_tel, '[^0-9]', '', 'g'
              ) = regexp_replace(
                  {source}.care_tel, '[^0-9]', '', 'g'
              )
        ) candidate
        WHERE candidate.candidate_count = 1
          AND candidate.coordinate_status = 'range_valid'
          AND to_jsonb(candidate)->>'map_displayable' = 'true'
          AND candidate.latitude IS NOT NULL
          AND candidate.longitude IS NOT NULL
          AND NULLIF(BTRIM({source}.care_name), '') IS NOT NULL
          AND NULLIF(BTRIM({source}.care_address), '') IS NOT NULL
          AND NULLIF(regexp_replace(
              {source}.care_tel, '[^0-9]', '', 'g'
          ), '') IS NOT NULL
          AND NOT EXISTS (
              SELECT 1
              FROM service_shelter_detail existing
              WHERE existing.care_reg_no = {source}.care_reg_no
          )
          AND NOT EXISTS (
              SELECT 1
              FROM service_notice other
              WHERE other.care_reg_no = {source}.care_reg_no
                AND (
                    other.care_name IS DISTINCT FROM {source}.care_name
                    OR other.care_address IS DISTINCT FROM {source}.care_address
                    OR regexp_replace(
                        other.care_tel, '[^0-9]', '', 'g'
                    ) IS DISTINCT FROM regexp_replace(
                        {source}.care_tel, '[^0-9]', '', 'g'
                    )
                )
          )
    ) fallback ON TRUE
    """
