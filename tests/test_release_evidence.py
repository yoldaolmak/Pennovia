"""A release needs real-model drafts that the released code can check again."""
import hashlib
import json
from pathlib import Path

import pytest

from pennovia.exporter.writer import save_local
from pennovia.ingestion.reader import read_file
from validation import release_evidence as release

ROOT = Path(__file__).resolve().parents[1]
DIGEST = "a" * 64


def _book():
    sentence = ("The old harbour woke slowly, and nobody on the quay seemed to mind. "
                "I walked past the boats and counted the lamps that were still burning. ")
    chapters = "".join(f"\nCHAPTER {n}.\n\n" + f"Part {n} began. " + sentence * 20
                       for n in ("I", "II", "III", "IV", "V"))
    return "The Innocents Abroad\nMark Twain\n\nPREFACE\n\nA note.\n" + chapters


def _committed():
    return json.loads((ROOT / "release/live-model-evidence.json").read_text(encoding="utf-8"))


def _evidence(book):
    requests = release.release_requests(book, "test", "test-model", max_tokens=900, temperature=0.7)
    responses = []
    for index, (request, real) in enumerate(zip(requests, _committed()["responses"], strict=True)):
        text = real["text"]
        responses.append({
            "request_id": request["request_id"], "ok": True, "receipt_id": f"receipt-{index}",
            "provider": "test", "model": "test-model", "model_match": "exact", "model_reported": True,
            "fallback_chain": ["test"], "unapplied_parameters": [], "system_source": "caller",
            "effective_context_sha256": request["effective_context_sha256"],
            "requested_parameters": dict(request["requested_parameters"]),
            "provider_completion_status": "STOP", "text": text,
            "response_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        })
    return {"schema": release.SCHEMA, "version": release.__version__, "provider": "test",
            "model": "test-model", "max_tokens": 900, "temperature": 0.7,
            "source_url": release.SOURCE, "source_sha256": DIGEST, "responses": responses}


def test_complete_evidence_is_rebuilt_and_exported(tmp_path):
    book = _book()
    drafts, summary = release.verify_evidence(_evidence(book), book, DIGEST)
    assert summary["model_calls"] == len(drafts) == 4
    release.verify_exports(drafts, tmp_path)
    assert len(list(tmp_path.iterdir())) == 12


def _change(path, value):
    def apply(evidence):
        *parents, last = path
        target = evidence
        for key in parents:
            target = target[key]
        target[last] = value
    return apply


@pytest.mark.parametrize(("change", "message"), [
    (_change(("version",), "0.0.1"), "different version"),
    (_change(("source_sha256",), "b" * 64), "different source"),
    (_change(("max_tokens",), 1200), "sha256 mismatch|max_tokens mismatch"),
    (_change(("responses", 0, "text"), "A draft that the model never wrote."), "response_sha256"),
    (_change(("responses", 0, "effective_context_sha256"), "c" * 64), "effective_context_sha256"),
    (_change(("responses", 0, "provider_completion_status"), "TRUNCATED"), "styled_generation_truncated"),
    (_change(("responses", 1, "provider_completion_status"), "UNREPORTED"), "neutral_generation_unknown"),
    (_change(("responses", 1, "receipt_id"), "receipt-0"), "One receipt"),
    (lambda e: e["responses"].pop(), "one response for each request"),
    (lambda e: e.update(note="extra"), "contract"),
])
def test_evidence_that_was_not_produced_by_these_prompts_is_refused(change, message):
    book = _book()
    evidence = _evidence(book)
    change(evidence)
    with pytest.raises(ValueError, match=message):
        release.verify_evidence(evidence, book, DIGEST)


def test_one_draft_cannot_stand_for_two_calls():
    book = _book()
    evidence = _evidence(book)
    for field in ("text", "response_sha256"):
        evidence["responses"][1][field] = evidence["responses"][0][field]
    with pytest.raises(ValueError, match="One draft"):
        release.verify_evidence(evidence, book, DIGEST)


def test_prompt_change_makes_old_evidence_stale(monkeypatch):
    book = _book()
    evidence = _evidence(book)
    monkeypatch.setattr(release, "SYSTEM", release.SYSTEM + " Changed.")
    with pytest.raises(ValueError, match="effective_context_sha256"):
        release.verify_evidence(evidence, book, DIGEST)


@pytest.mark.parametrize("damage", [
    lambda text: text[:-40],
    lambda text: text.replace("“", "").replace(",", ""),
    lambda text: text.replace("the ", "the", 1),
])
def test_lossy_export_is_refused(tmp_path, monkeypatch, damage):
    monkeypatch.setattr(release, "save_local",
                        lambda text, title, fmt, folder: save_local(damage(text), title, fmt, folder))
    with pytest.raises(ValueError, match="complete draft"):
        release.verify_exports({"release-1-neutral": _committed()["responses"][1]["text"]}, tmp_path)


def test_committed_evidence_holds_intact_drafts_for_this_version():
    evidence = _committed()
    assert evidence["version"] == release.__version__
    for response in evidence["responses"]:
        assert hashlib.sha256(response["text"].encode("utf-8")).hexdigest() == response["response_sha256"]


def test_release_job_checks_the_evidence_before_it_builds():
    workflow = (ROOT / ".github/workflows/live-model-release.yml").read_text(encoding="utf-8")
    job = workflow[workflow.index("\n  release:"):]
    assert job.index("validation.release_evidence verify") < job.index("python -m build") < job.index("gh release create")
    assert '--commit "$GITHUB_SHA"' in job and "vars.PENNOVIA_RELEASE_EVIDENCE_PIN" in job


def test_release_needs_the_operators_pin_for_this_evidence_and_commit(tmp_path, monkeypatch, capsys):
    path = ROOT / "release/live-model-evidence.json"
    raw, commit = path.read_bytes(), "a" * 40
    monkeypatch.setattr(release, "_download_source", lambda *_: pytest.fail("unpinned evidence was used"))
    other = release.evidence_pin(raw, "b" * 40)
    for pin in (None, "", commit, other, release.evidence_pin(raw + b" ", commit)):
        if pin is None:
            monkeypatch.delenv(release.PIN, raising=False)
        else:
            monkeypatch.setenv(release.PIN, pin)
        arguments = ["verify", "--evidence", str(path), "--output", str(tmp_path / "out"), "--commit", commit]
        assert release.main(arguments) == 1
        assert "did not pin" in capsys.readouterr().err
    release.verify_pin(raw, commit, release.evidence_pin(raw, commit))
    with pytest.raises(ValueError, match="exact release commit"):
        release.evidence_pin(raw, "main")


def test_pdf_export_keeps_turkish_letters(tmp_path):
    text = "Ağrı Dağı'nın eteğinde ılık bir gün, İstanbul'a şimşekler düştü. Yarı‑açık “kapı” durdu."
    found = read_file(save_local(text, "Başlık: Iğdır", "pdf", str(tmp_path)))
    assert " ".join(found.split()) == "Başlık: Iğdır " + text.replace("‑", "-")
