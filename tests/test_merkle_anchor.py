import json

import pytest

from omnivex.merkle_anchor import (
    AnchorWriteError,
    GCSMerkleAnchor,
)


class FakeBlob:
    def __init__(self, name, fail=False):
        self.name = name
        self.fail = fail
        self.generation = None
        self.body = None
        self.precondition = None

    def upload_from_string(self, body, *, content_type, if_generation_match):
        if self.fail:
            raise RuntimeError("write rejected")
        self.body = body
        self.content_type = content_type
        self.precondition = if_generation_match
        self.generation = 123


class FakeBucket:
    def __init__(self, fail=False):
        self.blobs = {}
        self.fail = fail

    def blob(self, name):
        blob = FakeBlob(name, fail=self.fail)
        self.blobs[name] = blob
        return blob


class FakeClient:
    def __init__(self, fail=False):
        self.fake_bucket = FakeBucket(fail=fail)

    def bucket(self, name):
        self.bucket_name = name
        return self.fake_bucket


def valid_record():
    return {
        "tenant_id": "tenant-alpha",
        "root": "ab" * 32,
        "leaf_count": 3,
        "algorithm": "SHA-256",
    }


def test_gcs_anchor_writes_create_only_object():
    client = FakeClient()
    anchor = GCSMerkleAnchor(client, "omnivex-audit")
    result = anchor.write_root(valid_record())

    assert result["bucket"] == "omnivex-audit"
    assert result["generation"] == "123"
    assert result["uri"].startswith("gs://omnivex-audit/")
    blob = next(iter(client.fake_bucket.blobs.values()))
    assert blob.precondition == 0
    assert blob.content_type == "application/json"
    assert json.loads(blob.body)["root"] == "ab" * 32


def test_gcs_anchor_rejects_invalid_root_and_tenant():
    anchor = GCSMerkleAnchor(FakeClient(), "omnivex-audit")

    with pytest.raises(ValueError):
        anchor.write_root({**valid_record(), "root": "not-a-hash"})

    with pytest.raises(ValueError):
        anchor.write_root({**valid_record(), "tenant_id": "../other-tenant"})


def test_gcs_anchor_wraps_storage_write_failures():
    anchor = GCSMerkleAnchor(FakeClient(fail=True), "omnivex-audit")

    with pytest.raises(AnchorWriteError):
        anchor.write_root(valid_record())
