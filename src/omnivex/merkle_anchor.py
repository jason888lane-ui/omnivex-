"""Optional write-once Google Cloud Storage anchor for tenant Merkle roots."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Any


class AnchorNotConfiguredError(RuntimeError):
    pass


class AnchorWriteError(RuntimeError):
    pass


class GCSMerkleAnchor:
    """Write a Merkle snapshot as a create-only GCS object.

    Strong immutability still requires bucket retention/versioning and IAM controls
    configured outside this application.
    """

    def __init__(self, client: Any, bucket_name: str):
        if not bucket_name or "/" in bucket_name:
            raise ValueError("a valid GCS bucket name is required")
        self.client = client
        self.bucket_name = bucket_name

    @classmethod
    def from_env(cls) -> "GCSMerkleAnchor":
        bucket_name = os.getenv("OMNIVEX_GCS_AUDIT_BUCKET", "").strip()
        if not bucket_name:
            raise AnchorNotConfiguredError(
                "OMNIVEX_GCS_AUDIT_BUCKET is not configured"
            )
        try:
            from google.cloud import storage
        except ImportError as exc:
            raise AnchorNotConfiguredError(
                'Install the optional dependency with: pip install -e ".[gcs]"'
            ) from exc
        try:
            client = storage.Client()
        except Exception as exc:
            raise AnchorNotConfiguredError(
                "Google Cloud Application Default Credentials are unavailable"
            ) from exc
        return cls(client, bucket_name)

    def write_root(self, record: dict[str, Any]) -> dict[str, str]:
        root = str(record.get("root", ""))
        tenant_id = str(record.get("tenant_id", ""))
        if not re.fullmatch(r"[0-9a-f]{64}", root):
            raise ValueError("root must be a lowercase SHA-256 hex digest")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", tenant_id):
            raise ValueError("tenant_id has an invalid format")

        anchored_at = datetime.now(timezone.utc).isoformat()
        payload = {
            **record,
            "anchor_version": "omnivex:gcs-anchor:v1",
            "anchored_at": anchored_at,
            "storage": "google-cloud-storage",
        }
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        object_name = (
            f"omnivex/audit-roots/{tenant_id}/{timestamp}-{root}.json"
        )
        blob = self.client.bucket(self.bucket_name).blob(object_name)

        try:
            blob.upload_from_string(
                json.dumps(
                    payload,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                    allow_nan=False,
                ),
                content_type="application/json",
                if_generation_match=0,
            )
            if getattr(blob, "generation", None) is None and hasattr(blob, "reload"):
                blob.reload()
        except Exception as exc:
            raise AnchorWriteError(
                "Merkle root could not be anchored to Cloud Storage"
            ) from exc

        generation = getattr(blob, "generation", None)
        if generation is None:
            raise AnchorWriteError(
                "Cloud Storage accepted the upload but returned no object generation"
            )
        return {
            "bucket": self.bucket_name,
            "object": object_name,
            "generation": str(generation),
            "uri": f"gs://{self.bucket_name}/{object_name}",
            "anchored_at": anchored_at,
        }
