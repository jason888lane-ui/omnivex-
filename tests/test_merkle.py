from omnivex.merkle import (
    EMPTY_ROOT,
    audit_event_payload,
    build_merkle_proofs,
    hash_audit_event,
    verify_merkle_proof,
)


def event(index):
    return {
        "id": f"event-{index}",
        "tenant_id": "tenant-a",
        "actor_subject": "user-a",
        "action": "portfolio.updated",
        "resource_type": "portfolio",
        "resource_id": f"portfolio-{index}",
        "details": {"value": index},
        "created_at": f"2026-12-06T12:00:{index:02d}+00:00",
    }


def test_merkle_proofs_verify_for_even_and_odd_leaf_counts():
    for count in (1, 2, 3, 4, 7):
        events = [event(index) for index in range(count)]
        root, leaves, proofs = build_merkle_proofs(events)

        assert len(leaves) == count
        assert len(proofs) == count
        for leaf, proof in zip(leaves, proofs, strict=True):
            assert verify_merkle_proof(leaf, proof, root)


def test_merkle_proof_rejects_tampered_leaf_and_sibling():
    events = [event(index) for index in range(5)]
    root, leaves, proofs = build_merkle_proofs(events)

    assert not verify_merkle_proof("00" * 32, proofs[2], root)

    tampered = [dict(step) for step in proofs[2]]
    tampered[0]["hash"] = "ff" * 32
    assert not verify_merkle_proof(leaves[2], tampered, root)


def test_empty_merkle_tree_has_stable_root():
    root, leaves, proofs = build_merkle_proofs([])
    assert root == EMPTY_ROOT
    assert leaves == []
    assert proofs == []


def test_audit_event_payload_normalizes_datetime():
    payload = audit_event_payload(event(1))
    assert payload["id"] == "event-1"
    assert payload["tenant_id"] == "tenant-a"
    assert hash_audit_event(payload) == build_merkle_proofs([payload])[1][0]
