"""Re-check a real-model release run from its public evidence.

The release run drafts from public-domain writing only, so its drafts can live
in the repository. ``verify`` trusts no summary: it rebuilds the prompts with
the code being released, matches every response to them, judges the drafts and
writes and reads back the product's exports.

Those checks show that the evidence fits this code, not who produced it: CI
cannot query the gateway's receipts. The operator who ran the model therefore
still pins the exact evidence bytes to the exact commit, outside the
repository. Passing says nothing about narrative quality.
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import sys
from html import unescape
from pathlib import Path

import requests

from pennovia import __version__
from pennovia.exporter.writer import _PDF_EQUIVALENTS, save_local
from pennovia.ingestion.reader import read_file
from pennovia.voice.analyzer import analyze

from .live_model import MIRROR, SOURCE, _download_source, select_chapters
from .paired_voice import TOPICS, Case, evaluate_pair
from .private_paired_voice import (
    _build_consult_request,
    _build_safe_style_prompt,
    _unique_keys,
    _validate_consult_response,
    _validate_generation_budget,
)

SCHEMA = "pennovia.live-model-evidence.v1"
FIELDS = {"schema", "version", "provider", "model", "max_tokens", "temperature",
          "source_url", "source_sha256", "responses"}
ARMS = ("guided", "neutral")
PIN = "PENNOVIA_RELEASE_EVIDENCE_PIN"
SYSTEM = (
    "Write one original English narrative scene with natural paragraphs, aiming for 180-260 words. "
    "Return only the draft. Follow the brief. Never invent real firsthand visits, interviews, "
    "sources or quotations; the scene is fiction."
)


def release_requests(book, provider, model, *, max_tokens, temperature):
    """Build the exact guided and neutral requests for the public-domain case."""
    _validate_generation_budget(max_tokens, temperature, None)
    chapters = select_chapters(book)
    voice = analyze([chapters[name] for name in ("I", "II", "IV")], language="en")
    built = []
    for index, topic in enumerate(TOPICS["en"], 1):
        prompts = {"guided": _build_safe_style_prompt(voice, SYSTEM, topic), "neutral": (SYSTEM, topic)}
        built += [_build_consult_request(f"release-{index}-{arm}", f"release-{index}", arm, provider, model,
                                         *prompts[arm], max_tokens=max_tokens, temperature=temperature, seed=None)
                  for arm in ARMS]
    return built


def evidence_pin(raw, commit):
    """What the operator stores in the repository variable for one release commit."""
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Expected the exact release commit")
    return f"{commit}:{hashlib.sha256(raw).hexdigest()}"


def verify_pin(raw, commit, pinned):
    if not isinstance(pinned, str) or not hmac.compare_digest(pinned.encode(), evidence_pin(raw, commit).encode()):
        raise ValueError("The operator did not pin this evidence to this commit")


def verify_evidence(evidence, book, source_sha256):
    """Return the drafts and a summary, or raise ValueError."""
    if not isinstance(evidence, dict) or set(evidence) != FIELDS or evidence["schema"] != SCHEMA:
        raise ValueError("Invalid live-model evidence contract")
    if evidence["version"] != __version__:
        raise ValueError("Live-model evidence belongs to a different version")
    if evidence["source_sha256"] != source_sha256:
        raise ValueError("Live-model evidence used a different source text")
    for field in ("provider", "model"):
        if not isinstance(evidence[field], str) or not evidence[field].strip():
            raise ValueError(f"Invalid {field}")
    expected = release_requests(book, evidence["provider"], evidence["model"],
                                max_tokens=evidence["max_tokens"], temperature=evidence["temperature"])
    responses = evidence["responses"]
    if not isinstance(responses, list) or len(responses) != len(expected):
        raise ValueError("Live-model evidence does not hold one response for each request")
    results = {}
    for request, response in zip(expected, responses, strict=True):
        if not isinstance(response, dict) or response.get("request_id") != request["request_id"]:
            raise ValueError("Live-model responses do not follow the request order")
        results[request["request_id"]] = _validate_consult_response(request, response)
    if len({result.receipt_id for result in results.values()}) != len(results):
        raise ValueError("One receipt is used for more than one response")
    if len({result.response_sha256 for result in results.values()}) != len(results):
        raise ValueError("One draft is used for more than one response")

    chapters = select_chapters(book)
    training = tuple(chapters[name] for name in ("I", "II", "IV"))
    comparisons = []
    for index in range(1, len(TOPICS["en"]) + 1):
        guided, neutral = (results[f"release-{index}-{arm}"] for arm in ARMS)
        checks = evaluate_pair(guided.text, neutral.text,
                               Case(f"release-{index}", "public-domain", "en", training, chapters["III"], ()),
                               guided.completion_status, neutral.completion_status)
        if not checks["eligible_for_style_comparison"]:
            raise ValueError(f"Comparison {index} is not valid: {', '.join(checks['invalid_reasons'])}")
        comparisons.append(checks)
    return ({name: result.text for name, result in results.items()},
            {"provider": evidence["provider"], "model": evidence["model"], "version": __version__,
             "source_url": evidence["source_url"], "source_sha256": source_sha256,
             "model_calls": len(results), "comparisons": comparisons})


def verify_exports(drafts, output):
    """Write each draft with the product's exporters and read every file back.

    Only the amount of white space between words may differ.
    """
    for name, text in drafts.items():
        for fmt in ("txt", "html", "pdf"):
            path = Path(save_local(text, name, fmt, str(output)))
            if fmt == "html":
                body = path.read_text(encoding="utf-8").split("<body>", 1)[1]
                found = unescape(re.sub(r"<[^>]+>", " ", body))
            else:
                found = read_file(str(path))
            expected = text if fmt == "txt" else f"{name}\n\n{text}"
            if fmt == "pdf":
                expected = expected.translate(_PDF_EQUIVALENTS)
            if found.split() != expected.split():
                raise ValueError(f"The {fmt} export of {name} does not hold the complete draft")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="Write the requests to send to the model gateway")
    prepare.add_argument("--provider", required=True)
    prepare.add_argument("--model", required=True)
    prepare.add_argument("--max-tokens", type=int, default=2400)
    prepare.add_argument("--temperature", type=float, default=0.7)
    prepare.add_argument("--output", type=Path, required=True)
    verify = commands.add_parser("verify", help="Re-check committed evidence and the product's exports")
    verify.add_argument("--evidence", type=Path, required=True)
    verify.add_argument("--output", type=Path, required=True)
    verify.add_argument("--commit", help=f"Release commit; requires the operator's pin in {PIN}")
    pin = commands.add_parser("pin", help="Print the pin for one release commit")
    pin.add_argument("--evidence", type=Path, required=True)
    pin.add_argument("--commit", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            book, digest, url = _download_source()
            built = release_requests(book, args.provider, args.model,
                                     max_tokens=args.max_tokens, temperature=args.temperature)
            with args.output.open("x", encoding="utf-8") as out:
                json.dump({"source_url": url, "source_sha256": digest, "requests": built}, out,
                          ensure_ascii=False, indent=2)
            return 0
        raw = args.evidence.read_bytes()
        if args.command == "pin":
            print(evidence_pin(raw, args.commit))
            return 0
        if args.commit is not None:
            verify_pin(raw, args.commit, os.environ.get(PIN))
        evidence = json.loads(raw, object_pairs_hook=_unique_keys)
        url = evidence.get("source_url") if isinstance(evidence, dict) else None
        if url not in (SOURCE, MIRROR):
            raise ValueError("Live-model evidence names an unknown source")
        book, digest, _ = _download_source((url,))
        drafts, summary = verify_evidence(evidence, book, digest)
        args.output.mkdir(parents=True, exist_ok=True)
        verify_exports(drafts, args.output)
        summary["evidence_sha256"] = hashlib.sha256(raw).hexdigest()
        with (args.output / "verification.json").open("x", encoding="utf-8") as out:
            json.dump(summary, out, ensure_ascii=False, indent=2)
        print(f"{summary['model_calls']} real-model drafts and their exports verified.")
    except (ValueError, OSError, RuntimeError, requests.RequestException) as exc:
        print(f"Live-model evidence not accepted: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
