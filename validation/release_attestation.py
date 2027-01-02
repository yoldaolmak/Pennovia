"""Validate a redacted, operator-authenticated ActoNet live-model receipt.

Private source text, drafts and review files never enter GitHub Actions.
The repository's trusted operator pins the exact redacted receipt bytes
separately from the JSON payload; a hash alone is not origin authentication.
The same pin covers the public drafts that the release job checks again.
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import sys
from pathlib import Path

SCHEMA = "pennovia.live-model-attestation.v2"
SHA256 = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _digest(value, field):
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise ValueError(f"Invalid {field}")
    return value


def _identifier(value, field):
    if not isinstance(value, str) or not value.strip() or len(value) > 256:
        raise ValueError(f"Invalid {field}")
    return value


def _read_json(raw):
    result = json.loads(raw, object_pairs_hook=_unique_object)
    if not isinstance(result, dict):
        raise ValueError("Expected JSON object")
    return result


def make_receipt(evidence_bytes, commit, public_evidence):
    """Project existing local experiment evidence; never include private text or IDs."""
    if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
        raise ValueError("Expected exact candidate commit")
    data = _read_json(evidence_bytes)
    if data.get("status") != "awaiting_independent_review":
        raise ValueError("Expected completed private model execution evidence")
    provider = _identifier(data.get("provider"), "provider")
    model = _identifier(data.get("model"), "model")
    groups = data.get("triplets") if data.get("mode") == "three_arm_role_hierarchy" else data.get("pairs")
    expected_arms = {"neutral", "independent", "hierarchy"} if data.get("mode") == "three_arm_role_hierarchy" else {"guided", "neutral"}
    if not isinstance(groups, dict) or not groups:
        raise ValueError("No executed comparisons")
    calls = []
    for group in groups.values():
        arms = group.get("arms") if isinstance(group, dict) else None
        if not isinstance(arms, dict) or set(arms) != expected_arms:
            raise ValueError("Incomplete matched comparison")
        for arm in sorted(arms):
            info = arms[arm]
            if not isinstance(info, dict) or info.get("provider") != provider or info.get("model") != model:
                raise ValueError("Provider/model mismatch in evidence")
            receipt_id = _identifier(info.get("receipt_id"), "receipt_id")
            calls.append({
                "receipt_id_sha256": hashlib.sha256(receipt_id.encode("utf-8")).hexdigest(),
                "response_sha256": _digest(info.get("response_sha256"), "response_sha256"),
                "context_sha256": _digest(info.get("effective_context_sha256"), "context_sha256"),
                "completion_status": info.get("completion_status"),
            })
    receipt = {
        "schema": SCHEMA,
        "status": "real_model_executed",
        "commit_sha": commit,
        "manifest_sha256": _digest(data.get("manifest_sha256"), "manifest_sha256"),
        "evidence_sha256": hashlib.sha256(evidence_bytes).hexdigest(),
        "public_evidence_sha256": hashlib.sha256(public_evidence).hexdigest(),
        "provider": provider,
        "model": model,
        "actual_model_calls": len(calls),
        "calls": calls,
    }
    raw = json.dumps(receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    verify_receipt(raw, hashlib.sha256(raw).hexdigest(), commit, public_evidence)
    return raw


def check_origin(public_evidence, gateway_answers):
    """Match the public drafts to the answers the operator saved from the gateway.

    A receipt ID cannot be looked up from here, so the operator's own saved
    answers decide, never the file that a contributor may have written.
    """
    saved = json.loads(gateway_answers, object_pairs_hook=_unique_object)
    if not isinstance(saved, list) or not all(isinstance(answer, dict) for answer in saved):
        raise ValueError("Expected the saved gateway answers as a JSON list")
    by_receipt = {answer.get("receipt_id"): answer for answer in saved}
    responses = _read_json(public_evidence).get("responses")
    if not isinstance(responses, list) or not responses:
        raise ValueError("The public evidence holds no responses")
    for response in responses:
        answer = by_receipt.get(response.get("receipt_id")) if isinstance(response, dict) else None
        fields = ("provider", "model", "text", "response_sha256", "effective_context_sha256",
                  "provider_completion_status")
        if answer is None or any(field not in answer or answer[field] != response.get(field) for field in fields):
            raise ValueError("A public draft is not among the operator's saved gateway answers")


def verify_receipt(raw, pinned_sha256, commit, public_evidence):
    """Check the existing real-model gate; do not mistake it for quality acceptance."""
    if not raw or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(),
                                          _digest(pinned_sha256, "operator-pinned receipt SHA-256")):
        raise ValueError("Missing or mismatched operator-authenticated receipt")
    if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
        raise ValueError("Expected exact candidate commit")
    receipt = _read_json(raw)
    required = {"schema", "status", "commit_sha", "manifest_sha256", "evidence_sha256",
                "public_evidence_sha256", "provider", "model", "actual_model_calls", "calls"}
    if set(receipt) != required or receipt["schema"] != SCHEMA or receipt["status"] != "real_model_executed":
        raise ValueError("Invalid live-model receipt contract")
    if receipt["commit_sha"] != commit:
        raise ValueError("Receipt belongs to a different commit")
    for field in ("manifest_sha256", "evidence_sha256", "public_evidence_sha256"):
        _digest(receipt[field], field)
    if receipt["public_evidence_sha256"] != hashlib.sha256(public_evidence).hexdigest():
        raise ValueError("The operator did not pin these public drafts")
    for field in ("provider", "model"):
        _identifier(receipt[field], field)
    calls = receipt["calls"]
    count = receipt["actual_model_calls"]
    if type(count) is not int or count < 3 or not isinstance(calls, list) or len(calls) != count:
        raise ValueError("Insufficient actual model calls")
    identifiers = set()
    keys = {"receipt_id_sha256", "response_sha256", "context_sha256", "completion_status"}
    for call in calls:
        if not isinstance(call, dict) or set(call) != keys:
            raise ValueError("Invalid model call receipt")
        for field in keys - {"completion_status"}:
            _digest(call[field], field)
        identifier = call["receipt_id_sha256"]
        if identifier in identifiers:
            raise ValueError("Duplicate model call receipt")
        identifiers.add(identifier)
        if call["completion_status"] not in ("complete", "truncated", "unknown"):
            raise ValueError("Invalid completion status")
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--evidence", type=Path, required=True)
    prepare.add_argument("--commit", required=True)
    prepare.add_argument("--output", type=Path, required=True)
    prepare.add_argument("--public-evidence", type=Path, required=True)
    prepare.add_argument("--public-answers", type=Path, required=True,
                         help="The operator's own saved gateway answers for the public drafts")
    verify = sub.add_parser("verify")
    verify.add_argument("--commit", required=True)
    verify.add_argument("--public-evidence", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            check_origin(args.public_evidence.read_bytes(), args.public_answers.read_bytes())
            raw = make_receipt(args.evidence.read_bytes(), args.commit, args.public_evidence.read_bytes())
            with args.output.open("xb") as out:
                out.write(raw)
            print(hashlib.sha256(raw).hexdigest())
        else:
            raw = os.environ.get("PENNOVIA_LIVE_MODEL_RECEIPT", "").encode("utf-8")
            pin = os.environ.get("PENNOVIA_LIVE_MODEL_RECEIPT_SHA256", "")
            verify_receipt(raw, pin, args.commit, args.public_evidence.read_bytes())
            print("Exact-commit live-model execution receipt verified.")
    except (ValueError, OSError) as exc:
        print(f"Live-model receipt not accepted: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
