-- 021: 운영 기록 실패 원인에 보류 공고(reprocess_hold)를 더한다.
--   reprocess_hold  Silver 이벤트에서 구간이 불완전(count_mismatch)한데 번호 조회로도 종료를 확인하지 못해
--                   보호중으로 둔 공고. 공고마다 한 줄(stage = silver_notice, subject_type = animal).
-- 같은 날 count_mismatch·dropped_row 는 정보(evidence.info = true)로 낮춘다(코드 변경, 표 구조는 그대로).
-- 009 와 같은 방식으로 CHECK(ops_failure_reason_code_check)를 같은 이름으로 바꾼다. 순서는 rebom.common.ops_log.REASON_CODES 와 같다.
-- 적용 순서: 이 마이그레이션을 운영 DB 에 먼저 적용한 뒤 코드를 배포한다(반대면 reprocess_hold 줄이 CHECK 에 막혀 그날 기록이 빠짐).

ALTER TABLE ops_failure DROP CONSTRAINT IF EXISTS ops_failure_reason_code_check;
ALTER TABLE ops_failure ADD CONSTRAINT ops_failure_reason_code_check CHECK (reason_code IN (
    'aborted', 'count_mismatch', 'dropped_row', 'not_found', 'replaced_not_found', 'gave_up',
    'download_failed', 'raw_content_conflict', 'silver_transform_conflict',
    'status_history_conflict', 'partition_incomplete', 'publish_blocked', 'stale_input',
    'config_hash_mismatch', 'no_active_version', 'fk_skipped', 'sync_error',
    'api_result_error', 'api_timeout', 'api_http_error', 'invalid_partition',
    'reprocess_hold'));
