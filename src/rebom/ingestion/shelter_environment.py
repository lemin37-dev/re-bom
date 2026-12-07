import os


SHELTER_BUCKET = "rebom-data-559987919299"

SHELTER_PREFIXES = {
    "test": "bench_tmp/b-storage-test/shelter-detail",
    "prod": "shelter-detail",
}


def validate_shelter_environment(environment="test"):
    if environment not in SHELTER_PREFIXES:
        raise ValueError("UNKNOWN_SHELTER_ENVIRONMENT")

    if environment == "prod":
        if os.getenv("REBOM_SILVER_PROD_ENABLED") != "1":
            raise RuntimeError("PROD_DISABLED")

    bucket = os.getenv("REBOM_S3_BUCKET", "")
    prefix = os.getenv("REBOM_S3_PREFIX", "").strip("/")

    if bucket != SHELTER_BUCKET:
        raise RuntimeError("DETAIL_BUCKET_MISMATCH")

    if prefix != SHELTER_PREFIXES[environment]:
        raise RuntimeError("DETAIL_SOURCE_PREFIX_MISMATCH")

    return bucket, prefix
