"""Silver 실행 환경별 테이블 및 저장소 설정."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class SilverEnvironment:
    name: str
    notice_table: str
    history_table: str
    # 칸별 현재 사진 표. rescue_ingest 사진 처리가 쓰고, 태깅·사진 임베딩·글 카드가 읽는다.
    # 이 표는 iceberg_prefix 밖(bench_tmp/b-storage-test/iceberg/)에 있어 table_location() 으로 위치를 만들지 않는다.
    image_table: str
    iceberg_prefix: str
    s3_state_prefix: str
    image_history_table: str
    shelter_table: str
    auxiliary_iceberg_prefix: str
    photo_journal_prefix: str
    shelter_journal_prefix: str
    shelter_bootstrap_run_id: str
    notice_lock_key: str
    shelter_lock_key: str
    photo_lock_key: str
    publish_prefix: str
    notice_completion_prefix: str
    migration_record_key: str = ""
    shelter_detail_table: str = ""
    shelter_detail_lock_key: str = ""

    def auxiliary_table_location(self, table_name: str) -> str:
        return f"{self.auxiliary_iceberg_prefix.rstrip('/')}/{table_name.split('.')[-1]}"

    def table_location(self, table_name: str) -> str:
        return f"{self.iceberg_prefix.rstrip('/')}/{table_name.split('.')[-1]}"


TEST = SilverEnvironment(
    name="test",
    notice_table="rebom_silver.silver_animal_notice_real_20261111_test",
    history_table="rebom_silver.silver_animal_status_history_real_20261111_test",
    image_table="rebom_silver.silver_animal_image_auto_b_test",
    iceberg_prefix=(
        "s3://rebom-data-559987919299/"
        "bench_tmp/b-storage-test/iceberg/real-bronze-20261111"
    ),
    s3_state_prefix="bench_tmp/b-storage-test/journal-recovery-20261111",
    image_history_table="rebom_silver.silver_animal_image_version_history_auto_b_test",
    shelter_table="rebom_silver.silver_shelter_b_test",
    shelter_detail_table="rebom_silver.silver_shelter_detail_b_test",
    shelter_detail_lock_key="bench_tmp/b-storage-test/locks/shelter-detail.lock.json",
    auxiliary_iceberg_prefix="s3://rebom-data-559987919299/bench_tmp/b-storage-test/iceberg",
    photo_journal_prefix="bench_tmp/b-storage-test/journals/photo_auto_runs",
    shelter_journal_prefix="bench_tmp/b-storage-test/shelter-journal",
    shelter_bootstrap_run_id="20261124T030012-f65718",
    notice_lock_key="bench_tmp/b-storage-test/locks/notice-history.lock.json",
    shelter_lock_key="bench_tmp/b-storage-test/locks/shelter.lock.json",
    photo_lock_key="bench_tmp/b-storage-test/locks/photo.lock.json",
    publish_prefix="bench_tmp/b-storage-test/publish",
    notice_completion_prefix="bench_tmp/b-storage-test/notice_completion",
)


PROD = SilverEnvironment(
    name="prod",
    notice_table="rebom_silver.silver_animal_notice",
    history_table="rebom_silver.silver_animal_status_history",
    image_table="rebom_silver.silver_animal_image",
    iceberg_prefix="s3://rebom-data-559987919299/silver/rescue/iceberg",
    s3_state_prefix="silver/rescue/journals/notice",
    image_history_table="rebom_silver.silver_animal_image_version_history",
    shelter_table="rebom_silver.silver_shelter",
    shelter_detail_table="rebom_silver.silver_shelter_detail",
    shelter_detail_lock_key="silver/rescue/locks/shelter-detail.lock.json",
    auxiliary_iceberg_prefix="s3://rebom-data-559987919299/silver/rescue/iceberg",
    photo_journal_prefix="silver/rescue/journals/photo",
    shelter_journal_prefix="silver/rescue/journals/shelter",
    shelter_bootstrap_run_id="",
    notice_lock_key="silver/rescue/locks/notice-history.lock.json",
    shelter_lock_key="silver/rescue/locks/shelter.lock.json",
    photo_lock_key="silver/rescue/locks/photo.lock.json",
    publish_prefix="silver/rescue/publish",
    notice_completion_prefix="silver/rescue/notice_completion",
    migration_record_key="silver/rescue/migration/silver-prod-20261201/completed.json",
)


def get_silver_environment(name: str = "test") -> SilverEnvironment:
    if name == "test":
        return TEST

    if name == "prod":
        if os.getenv("REBOM_SILVER_PROD_ENABLED") != "1":
            raise RuntimeError("PROD_DISABLED: explicit activation required")

        return PROD

    raise ValueError(f"UNKNOWN_SILVER_ENVIRONMENT: {name}")
