import io
import json

import pytest
from botocore.exceptions import ClientError

from rebom.storage.silver.publish_log import reserve_publish_seq


class FakeS3:
    def __init__(self):
        self.objects = {}

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey"}},
                "GetObject",
            )

        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, Bucket, Key, Body, **kwargs):
        assert kwargs["IfNoneMatch"] == "*"

        if Key in self.objects:
            raise ClientError(
                {"Error": {"Code": "412"}},
                "PutObject",
            )

        self.objects[Key] = Body
        return {"ETag": '"fake-etag"'}

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def paginate(self, Bucket, Prefix):
        yield {
            "Contents": [
                {"Key": key}
                for key in sorted(self.objects)
                if key.startswith(Prefix)
            ]
        }


BUCKET = "local-test"
PREFIX = "silver/publish"


def test_default_sequence_unchanged():
    s3 = FakeS3()

    assert reserve_publish_seq(
        s3, BUCKET, PREFIX, "publish-1"
    ) == 1


def test_sequence_starts_after_floor():
    s3 = FakeS3()

    assert reserve_publish_seq(
        s3, BUCKET, PREFIX, "publish-1",
        sequence_floor=8,
    ) == 9


def test_sequence_retry_reuses_existing():
    s3 = FakeS3()

    first = reserve_publish_seq(
        s3, BUCKET, PREFIX, "publish-1",
        sequence_floor=8,
    )

    before = dict(s3.objects)

    repeated = reserve_publish_seq(
        s3, BUCKET, PREFIX, "publish-1",
        sequence_floor=8,
    )

    assert first == repeated == 9
    assert s3.objects == before


def test_sequence_increases_above_floor():
    s3 = FakeS3()

    for expected in (9, 10, 11):
        assert reserve_publish_seq(
            s3, BUCKET, PREFIX, f"publish-{expected}",
            sequence_floor=8,
        ) == expected


def test_existing_mapping_below_floor_blocked():
    s3 = FakeS3()

    reserve_publish_seq(
        s3, BUCKET, PREFIX, "publish-1"
    )

    before = dict(s3.objects)

    with pytest.raises(
        RuntimeError, match="PUBLISH_SEQUENCE_BELOW_FLOOR"
    ):
        reserve_publish_seq(
            s3, BUCKET, PREFIX, "publish-1",
            sequence_floor=8,
        )

    assert s3.objects == before


def test_existing_slot_below_floor_blocked():
    s3 = FakeS3()

    reserve_publish_seq(
        s3, BUCKET, PREFIX, "publish-1"
    )

    del s3.objects[
        f"{PREFIX}/_sequence/by_id/publish-1.json"
    ]

    before = dict(s3.objects)

    with pytest.raises(
        RuntimeError, match="PUBLISH_SEQUENCE_BELOW_FLOOR"
    ):
        reserve_publish_seq(
            s3, BUCKET, PREFIX, "publish-1",
            sequence_floor=8,
        )

    assert s3.objects == before


@pytest.mark.parametrize("floor", [-1, True, "8", None, 1.5])
def test_invalid_floor_blocked(floor):
    s3 = FakeS3()

    with pytest.raises(
        ValueError, match="INVALID_SEQUENCE_FLOOR"
    ):
        reserve_publish_seq(
            s3, BUCKET, PREFIX, "publish-1",
            sequence_floor=floor,
        )

    assert not s3.objects
