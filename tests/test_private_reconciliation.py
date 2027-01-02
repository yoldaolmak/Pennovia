"""Offline reconciliation with synthetic gateway receipts."""

import hashlib
import json

import pytest

from validation import private_paired_voice as trial


def _bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(trial, "_require_private_session", lambda: None)
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    prepared = tmp_path / "prepared"
    prepared.mkdir()
    plan = [
        trial._build_consult_request(
            key, "P1", "neutral", "synthetic", "model", "system", key,
            max_tokens=256, temperature=0.5, seed=None,
        )
        for key in ("a", "b", "c", "d")
    ]
    trial._write(prepared / "prepared-requests.json", {
        "schema": trial.PREPARED_REQUESTS_SCHEMA, "requests": plan,
    })
    trial._write(prepared / "prepared-state.json", {"schema": trial.PREPARED_STATE_SCHEMA})
    replies = []
    for request in plan[:3]:
        key = request["request_id"]
        replies.append({
            **request, "ok": True, "receipt_id": "receipt-" + key,
            "text": "synthetic draft", "response_sha256": trial._text_sha256("synthetic draft"),
            "finish_reason": "stop",
        })
    replies[1]["finish_reason"] = "length"
    replies[2]["response_sha256"] = "0" * 64
    return prepared, replies


def _save(tmp_path, replies):
    path = tmp_path / "responses.json"
    raw = json.dumps(replies).encode()
    path.write_bytes(raw)
    return path, hashlib.sha256(raw).hexdigest()


def _pins(prepared):
    return tuple(hashlib.sha256((prepared / name).read_bytes()).hexdigest()
                 for name in ("prepared-requests.json", "prepared-state.json"))


def test_reconcile_offline_only(tmp_path, monkeypatch):
    prepared, replies = _bundle(tmp_path, monkeypatch)
    path, digest = _save(tmp_path, replies)
    output = tmp_path / "report"
    args = ["--attest", "--prepared-dir", str(prepared), "--responses-sha256", digest,
            "--output", str(output), "--reconcile-responses", str(path)]
    request_pin, state_pin = _pins(prepared)
    flags = ["--prepared-requests-sha256", request_pin, "--prepared-state-sha256", state_pin]
    for index, supplied in enumerate(([], flags[:2], flags[2:])):
        report = tmp_path / f"missing-{index}"
        with pytest.raises(SystemExit) as error:
            trial.main([*args[:6], str(report), *args[7:], *supplied],
                       transport=lambda request: pytest.fail("unexpected consultation"))
        assert error.value.code == 2
        assert not (report / "reconciliation.json").exists()
    trial.main([*args, *flags], transport=lambda request: pytest.fail("unexpected consultation"))
    assert list(output.iterdir()) == [output / "reconciliation.json"]
    assert json.loads((output / "reconciliation.json").read_bytes()) == {
        "a": "verified_complete", "b": "present_invalid_or_incomplete",
        "c": "present_invalid_or_incomplete", "d": "absent_issuance_unknown",
    }
    args[-2] = "--ingest-responses"
    args[6] = str(tmp_path / "ingest")
    with pytest.raises(SystemExit) as error:
        trial.main(args)
    assert error.value.code == 2


def test_reconciliation_rejects_unbound_inventory(tmp_path, monkeypatch):
    prepared, replies = _bundle(tmp_path, monkeypatch)
    path, digest = _save(tmp_path, replies)
    with pytest.raises(trial.Hold):
        trial._reconcile(prepared, path, "0" * 64, *_pins(prepared))
    for extra in (replies[0], {"request_id": "extra"}):
        with pytest.raises(trial.Hold):
            trial._reconcile(prepared, *_save(tmp_path, [*replies, extra]), *_pins(prepared))
    replies[1]["receipt_id"] = replies[0]["receipt_id"]
    with pytest.raises(trial.Hold, match="receipt"):
        trial._reconcile(prepared, *_save(tmp_path, replies), *_pins(prepared))


@pytest.mark.parametrize("filename", ["prepared-requests.json", "prepared-state.json"])
def test_reconciliation_binds_original_bytes(tmp_path, monkeypatch, filename):
    prepared, replies = _bundle(tmp_path, monkeypatch)
    pins = _pins(prepared)
    artifact = prepared / filename
    artifact.write_bytes(artifact.read_bytes() + b"\n")
    with pytest.raises(trial.Hold, match="SHA-256"):
        trial._reconcile(prepared, *_save(tmp_path, replies), *pins)


@pytest.mark.parametrize("field,value", [("prompt", "changed"), ("system", "changed"), ("prompt", None)])
@pytest.mark.parametrize("index", [0, 3])
def test_reconciliation_checks_even_unanswered_contexts(tmp_path, monkeypatch, field, value, index):
    prepared, replies = _bundle(tmp_path, monkeypatch)
    path = prepared / "prepared-requests.json"
    plan = json.loads(path.read_bytes())
    plan["requests"][index][field] = value
    path.write_bytes(json.dumps(plan).encode())
    with pytest.raises(trial.Hold, match="[Cc]ontext|prepared request field"):
        trial._reconcile(prepared, *_save(tmp_path, replies), *_pins(prepared))
