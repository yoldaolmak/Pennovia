"""The existing release gate accepts only an exact, operator-pinned execution receipt."""
import hashlib
import json

import pytest

from validation.release_attestation import make_receipt, verify_receipt

COMMIT = "a" * 40
PUBLIC = b"public drafts"


def _pin(raw):
    return hashlib.sha256(raw).hexdigest()


def _sample():
    def arm(i):
        return {
            "receipt_id": f"synthetic-receipt-{i}",
            "provider": "test", "model": "test-model",
            "response_sha256": str(i) * 64,
            "effective_context_sha256": "f" * 64,
            "completion_status": "complete",
            "private_text": "MUST NOT LEAVE LOCAL EVIDENCE",
        }

    evidence = {
        "status": "awaiting_independent_review",
        "mode": "three_arm_role_hierarchy",
        "provider": "test", "model": "test-model",
        "manifest_sha256": "b" * 64,
        "triplets": {"private-profile": {"arms": {
            "neutral": arm(1), "independent": arm(2), "hierarchy": arm(3),
        }}},
    }
    return json.dumps(evidence).encode("utf-8")


def test_redacted_exact_commit_receipt():
    receipt = make_receipt(_sample(), COMMIT, PUBLIC)
    result = verify_receipt(receipt, _pin(receipt), COMMIT, PUBLIC)
    assert result["actual_model_calls"] == 3
    assert result["evidence_sha256"] == _pin(_sample())
    assert b"PRIVATE" not in receipt
    assert b"private-profile" not in receipt
    assert b"synthetic-receipt" not in receipt


@pytest.mark.parametrize("change", [
    {"commit_sha": "c" * 40},
    {"actual_model_calls": 2},
    {"actual_model_calls": True},
    {"status": "source_only"},
    {"evidence_sha256": ""},
    {"manifest_sha256": None},
    {"public_evidence_sha256": ""},
    {"schema": "pennovia.live-model-attestation.v1"},
])
def test_reject_malformed_even_when_pin_matches(change):
    receipt = json.loads(make_receipt(_sample(), COMMIT, PUBLIC))
    receipt.update(change)
    raw = json.dumps(receipt).encode("utf-8")
    with pytest.raises(ValueError):
        verify_receipt(raw, _pin(raw), COMMIT, PUBLIC)


def test_reject_missing_wrong_pin_and_stale_commit():
    raw = make_receipt(_sample(), COMMIT, PUBLIC)
    for broken, pin, commit in [(b"", _pin(raw), COMMIT),
                                 (raw, "", COMMIT),
                                 (raw, "0" * 64, COMMIT),
                                 (raw, _pin(raw), "c" * 40)]:
        with pytest.raises(ValueError):
            verify_receipt(broken, pin, commit, PUBLIC)


def test_reject_duplicate_execution_id():
    sample = json.loads(_sample())
    arms = sample["triplets"]["private-profile"]["arms"]
    arms["hierarchy"]["receipt_id"] = arms["neutral"]["receipt_id"]
    with pytest.raises(ValueError, match="Duplicate model call"):
        make_receipt(json.dumps(sample).encode("utf-8"), COMMIT, PUBLIC)


def test_public_drafts_changed_after_the_pin_are_refused():
    raw = make_receipt(_sample(), COMMIT, PUBLIC)
    with pytest.raises(ValueError, match="did not pin these public drafts"):
        verify_receipt(raw, _pin(raw), COMMIT, PUBLIC + b" rewritten")
