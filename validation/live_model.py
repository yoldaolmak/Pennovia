"""Source verification for the public-domain Mark Twain benchmark corpus.

Runs --source-only in CI without provider keys or local Ollama reliance.
External live-model trials use authorized provider-neutral ActoNet
consultation via ``python -m validation.paired_voice private-local``.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

import requests

SOURCE = "https://www.gutenberg.org/cache/epub/3176/pg3176.txt"
MIRROR = "https://raw.githubusercontent.com/GITenberg/The-Innocents-Abroad_3176/master/3176-0.txt"
TOPICS = (
    "A practical guide to arriving in an unfamiliar seaside town",
    "How to plan a walk through a small city without rushing",
)


def select_chapters(book: str) -> dict[str, str]:
    """Select nonoverlapping narrative excerpts, not the table of contents."""
    if "The Innocents Abroad" not in book or "Mark Twain" not in book:
        raise ValueError("Source is not the expected Mark Twain work")
    # The Gutenberg text contains a contents list as well as chapter headings.
    # Anchor the split after the preface, never at a table-of-contents entry.
    prefaces = list(re.finditer(r"(?mi)^[ \t]*PREFACE[ \t]*$", book))
    if not prefaces:
        raise ValueError("Expected a preface boundary before chapter text")
    body_start = prefaces[-1].end()
    body = book[body_start:]
    headings = {}
    for number in ("I", "II", "III", "IV", "V"):
        match = re.search(
            rf"(?mi)^[ \t]*CHAPTER[ \t]+{number}\.[ \t]*$", body
        )
        if match is None:
            candidates = [
                line.strip() for line in body.splitlines()
                if "CHAPTER" in line.upper()
            ][:8]
            raise ValueError(f"Missing body heading {number}; candidates: {candidates}")
        headings[number] = match
    if list(headings.values()) != sorted(headings.values(), key=lambda m: m.start()):
        raise ValueError("Chapter headings are not in book order")
    pieces = {}
    for number, next_number in (("I", "II"), ("II", "III"),
                                ("III", "IV"), ("IV", "V")):
        chapter = book[headings[number].end():headings[next_number].start()]
        tokens = list(re.finditer(r"\S+", chapter))
        if len(tokens) < 350:
            raise ValueError(f"Chapter {number} is unexpectedly short")
        # Keep paragraph boundaries and original punctuation intact.
        pieces[number] = chapter[:tokens[349].end()].strip()
    return pieces


def _download_source(sources: tuple[str, ...] = (SOURCE, MIRROR)) -> tuple[str, str, str]:
    """Prefer Gutenberg; accept only its independently checked GITenberg mirror.

    A transient origin failure must not force the acceptance experiment to
    use an unrelated or synthetic corpus. Record which exact URL served it.
    """
    for source in sources:
        try:
            response = requests.get(source, timeout=(10, 45))
            response.raise_for_status()
            raw = response.content
            if not raw or len(raw) > 3_000_000:
                raise ValueError("Unexpected source size")
            # Normalize line endings only after hashing the downloaded bytes.
            text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
            select_chapters(text)
            return text, hashlib.sha256(raw).hexdigest(), source
        except (requests.RequestException, ValueError, UnicodeError):
            continue
    raise RuntimeError("Neither the Gutenberg source nor its GITenberg mirror passed verification")


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-only", action="store_true",
                        help="Validate the downloaded public-domain source without model inference")
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)

    if not args.source_only:
        raise RuntimeError(
            "Local Ollama live-model execution has been removed. "
            "Use --source-only for public benchmark source verification, or run "
            "'python -m validation.paired_voice private-local' with an authorized "
            "ActoNet consultation transport/receipt."
        )

    book, source_sha256, source_url = _download_source()
    chapters = select_chapters(book)
    summary = {
        "source_url": source_url,
        "source_sha256": source_sha256,
        "chapters": list(chapters),
        "word_counts": {k: len(v.split()) for k, v in chapters.items()},
    }
    _write_json(out / "source-evidence.json", summary)
    print(json.dumps(summary))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, requests.RequestException) as exc:
        print(f"Live model validation failed: {exc}", file=sys.stderr)
        sys.exit(1)
