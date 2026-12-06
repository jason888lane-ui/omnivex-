"""Deterministic SHA-256 Merkle proofs for tenant audit snapshots."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Mapping, Sequence


LEAF_PREFIX = b"omnivex:audit:leaf:v1:"
NODE_PREFIX = b"omnivex:audit:node:v1:"
EMPTY_ROOT = hashlib.sha256(b"omnivex:audit:empty:v1").hexdigest()


def audit_event_payload(event: Any) -> dict[str, Any]:
    """Return the canonical, tenant-scoped fields covered by the leaf hash."""
    def value(name: str) -> Any:
        return event[name] if isinstance(event, Mapping) else getattr(event, name)

    created_at = value("created_at")
    if isinstance(created_at, datetime):
        created_at = created_at.isoformat()

    return {
        "id": str(value("id")),
        "tenant_id": str(value("tenant_id")),
        "actor_subject": str(value("actor_subject")),
        "action": str(value("action")),
        "resource_type": str(value("resource_type")),
        "resource_id": str(value("resource_id")),
        "details": value("details") or {},
        "created_at": str(created_at),
    }


def hash_audit_event(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        dict(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(LEAF_PREFIX + canonical).hexdigest()


def build_merkle_proofs(
    events: Sequence[Mapping[str, Any]],
) -> tuple[str, list[str], list[list[dict[str, str]]]]:
    """Build one Merkle root and an inclusion proof for every ordered event."""
    leaves = [hash_audit_event(event) for event in events]
    if not leaves:
        return EMPTY_ROOT, [], []

    levels: list[list[bytes]] = [[bytes.fromhex(leaf) for leaf in leaves]]
    while len(levels[-1]) > 1:
        current = levels[-1]
        if len(current) % 2:
            current = current + [current[-1]]
        parents = [
            hashlib.sha256(NODE_PREFIX + current[index] + current[index + 1]).digest()
            for index in range(0, len(current), 2)
        ]
        levels.append(parents)

    proofs: list[list[dict[str, str]]] = []
    for leaf_index in range(len(leaves)):
        index = leaf_index
        proof: list[dict[str, str]] = []
        for level in levels[:-1]:
            sibling_index = index ^ 1
            if sibling_index >= len(level):
                sibling_index = index
            side = "left" if sibling_index < index else "right"
            proof.append({
                "side": side,
                "hash": level[sibling_index].hex(),
            })
            index //= 2
        proofs.append(proof)

    return levels[-1][0].hex(), leaves, proofs


def verify_merkle_proof(
    leaf_hash: str,
    proof: Sequence[Mapping[str, str]],
    expected_root: str,
) -> bool:
    """Verify a leaf inclusion path against a claimed root."""
    try:
        current = bytes.fromhex(leaf_hash)
        for step in proof:
            sibling = bytes.fromhex(step["hash"])
            if step["side"] == "left":
                current = hashlib.sha256(NODE_PREFIX + sibling + current).digest()
            elif step["side"] == "right":
                current = hashlib.sha256(NODE_PREFIX + current + sibling).digest()
            else:
                return False
        return current.hex() == expected_root
    except (KeyError, TypeError, ValueError):
        return False
