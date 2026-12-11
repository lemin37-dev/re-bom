from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from rebom.storage.silver.shelter_detail_writer_lock import (
    shelter_detail_writer_lock,
    TEST_BUCKET,
    TEST_LOCK_KEY,
)


def make_s3():
    s3 = Mock()
    s3.put_object.return_value = {"ETag": '"owner-etag"'}
    return s3


def test_lock_acquire_release():
    s3 = make_s3()

    with shelter_detail_writer_lock(s3, TEST_BUCKET, "run-001"):
        assert s3.put_object.call_args.kwargs["IfNoneMatch"] == "*"
        s3.delete_object.assert_not_called()

    s3.delete_object.assert_called_once_with(
        Bucket=TEST_BUCKET,
        Key=TEST_LOCK_KEY,
        IfMatch='"owner-etag"',
    )


@pytest.mark.parametrize("code", ["412", "409"])
def test_concurrent_writer_blocked(code):
    s3 = make_s3()
    s3.put_object.side_effect = ClientError(
        {"Error": {"Code": code}},
        "PutObject",
    )

    with pytest.raises(RuntimeError, match="SHELTER_DETAIL_WRITER_LOCKED"):
        with shelter_detail_writer_lock(s3, TEST_BUCKET, "run-002"):
            pytest.fail("LOCK_NOT_ENFORCED")

    s3.delete_object.assert_not_called()


def test_lock_released_on_failure():
    s3 = make_s3()

    with pytest.raises(ValueError):
        with shelter_detail_writer_lock(s3, TEST_BUCKET, "run-003"):
            raise ValueError("PROCESS_FAILED")

    s3.delete_object.assert_called_once()


def test_wrong_bucket_blocked():
    s3 = make_s3()

    with pytest.raises(RuntimeError, match="DETAIL_BUCKET_MISMATCH"):
        with shelter_detail_writer_lock(s3, "wrong-bucket", "run-004"):
            pytest.fail("BUCKET_NOT_BLOCKED")

    s3.put_object.assert_not_called()
