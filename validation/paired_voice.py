"""Rights-aware, paired voice-comparison contract & source verification.

Public mode supports --source-only benchmark verification. Private operator
trials use ``private-local`` with provider-neutral ActoNet consultation.
"""
import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from pennovia.voice.analyzer import _detect_language, analyze
from pennovia.voice.integrity import repeated_fourgram_share
if __package__:
    from .corpus_diagnostics import diagnose_corpus
    from .live_model import _download_source, select_chapters
else:
    from corpus_diagnostics import diagnose_corpus
    from live_model import _download_source, select_chapters


if __package__:
    from .paired_budget import paired_max_tokens
else:
    from paired_budget import paired_max_tokens

MAX_TOKENS = paired_max_tokens()  # identical model decoding budget for both arms


TURKISH_STORIES = (
    ("Velinimet", "https://tr.wikisource.org/wiki/Velinimet"),
    ("Nâdan", "https://tr.wikisource.org/wiki/N%C3%A2dan"),
    ("Tos", "https://tr.wikisource.org/wiki/Tos"),
)
TOPICS = {
    "en": (
        "Write an original fictional scene: a traveler takes shelter from rain near "
        "a market and decides whether to keep walking. Aim for 180-260 words. "
        "This is fiction; do not claim a real firsthand visit.",
        "Write an original fictional scene: an old letter is found inside a borrowed "
        "book, but its message is ambiguous. Aim for 180-260 words. "
        "This is fiction; do not invent verifiable real-world facts.",
    ),
    "tr": (
        "Özgün bir kurmaca sahne yazın: yağmurdan bir çarşı yakınında korunan "
        "yolcu yürümeye devam edip etmeyeceğine karar veriyor. 180-260 kelime "
        "hedefleyin. Gerçekte yaşanmış bir ziyaret iddia etmeyin.",
        "Özgün bir kurmaca sahne yazın: ödünç bir kitabın içinde eski bir mektup "
        "bulunuyor ama mesajı belirsiz. 180-260 kelime hedefleyin. "
        "Gerçek dünyaya ilişkin doğrulanamaz olgular uydurmayın.",
    ),
}


@dataclass(frozen=True)
class Case:
    identifier: str
    author: str
    language: str
    training: tuple[str, ...]
    held_out: str
    sources: tuple[dict, ...]


def _excerpt(text: str, words: int = 350) -> str:
    """Keep the first fixed number of whitespace tokens and paragraph rhythm."""
    spans = list(re.finditer(r"\S+", text))
    if len(spans) < words:
        raise ValueError("Public-domain writing sample is unexpectedly short")
    return text[:spans[words - 1].end()].strip()


def _wikisource_text(html: str, expected_title: str) -> str:
    """Extract story prose, excluding navigation and editorial site furniture."""
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.select_one("#firstHeading")
    if heading is None or heading.get_text(" ", strip=True) != expected_title:
        raise ValueError(f"Unexpected Wikisource work identity: {expected_title}")
    root = soup.select_one("#mw-content-text .mw-parser-output")
    if root is None:
        raise ValueError(f"Missing prose body in Wikisource work: {expected_title}")
    for node in root.select("table, script, style, nav, aside, .mw-editsection, .noprint, .metadata"):
        node.decompose()
    paragraphs = [node.get_text(" ", strip=True) for node in root.select("p")]
    prose = "\n\n".join(p for p in paragraphs if p)
    if len(prose.split()) < 350:
        raise ValueError(f"Too little usable work text: {expected_title}")
    return prose


def _fixed_source(url: str) -> tuple[str, str]:
    """Fetch only allowlisted benchmark pages and retain the exact source hash."""
    if url not in dict(TURKISH_STORIES).values():
        raise ValueError("Unapproved benchmark source")
    response = requests.get(url, timeout=(10, 45), headers={
        "User-Agent": "Pennovia-Quality-Benchmark/0.1 (public literary source)",
    })
    response.raise_for_status()
    raw = response.content
    if not raw or len(raw) > 2_000_000:
        raise ValueError("Unusable or oversized benchmark source")
    return raw.decode(response.encoding or "utf-8", errors="replace"), hashlib.sha256(raw).hexdigest()


def load_cases() -> list[Case]:
    english, english_hash, english_url = _download_source()
    chapters = select_chapters(english)
    twain = Case(
        "twain-en", "Mark Twain", "en",
        tuple(chapters[name] for name in ("I", "II", "IV")), chapters["III"],
        ({"url": english_url, "catalog": "https://www.gutenberg.org/ebooks/3176",
          "sha256": english_hash,
          "license": "Public domain (US); Project Gutenberg #3176",
          "train": ["I", "II", "IV"], "holdout": "III"},),
    )
    stories = []
    for title, url in TURKISH_STORIES:
        html, sha = _fixed_source(url)
        extracted = _wikisource_text(html, title)
        stories.append((title, url, _excerpt(extracted), sha))
    seyfettin = Case(
        "seyfettin-tr", "Ömer Seyfettin", "tr",
        tuple(item[2] for item in stories[:2]), stories[2][2],
        tuple({"url": item[1], "sha256": item[3],
               "license": "Public-domain original; Wikisource transcription (CC BY-SA)",
               "role": "holdout" if i == 2 else "train"}
              for i, item in enumerate(stories)),
    )
    for case in (twain, seyfettin):
        if case.held_out in "\n".join(case.training):
            raise RuntimeError(f"Training/holdout leakage in {case.identifier}")
        if any(len(doc.split()) < 300 for doc in case.training):
            raise RuntimeError(f"Insufficient training sample in {case.identifier}")
    return [twain, seyfettin]


def _fingerprint(text: str, language: str) -> dict[str, float]:
    p = analyze([text], language=language)
    return {key: float(getattr(p, key)) for key in (
        "avg_sentence_words", "short_sentence_rate", "long_sentence_rate",
        "first_person_rate", "question_rate", "negative_rate",
        "avg_paragraph_sentences", "semicolon_rate",
    )}


SCALES = {
    "avg_sentence_words": 12.0,
    "short_sentence_rate": 0.30,
    "long_sentence_rate": 0.30,
    "first_person_rate": 0.35,
    "question_rate": 0.25,
    "negative_rate": 0.25,
    "avg_paragraph_sentences": 4.0,
    "semicolon_rate": 8.0,
}


def heldout_distance(draft: str, held_out: str, language: str) -> float:
    """Independent descriptive distance, *not* Pennovia's own audit or a human judgment."""
    target, actual = _fingerprint(held_out, language), _fingerprint(draft, language)
    terms = [min(1.0, abs(actual[key] - target[key]) / scale)
             for key, scale in SCALES.items()]
    return round(sum(terms) / len(terms), 4)


def copied_long_span(draft: str, training: tuple[str, ...], *, size: int = 12) -> bool:
    """Detect verbatim long spans that could mean memorized rather than imitated prose."""
    tokens = re.findall(r"\b\w+\b", draft.casefold())
    if len(tokens) < size:
        return False
    source = set()
    for document in training:
        items = re.findall(r"\b\w+\b", document.casefold())
        source.update(tuple(items[i:i + size]) for i in range(len(items) - size + 1))
    return any(tuple(tokens[i:i + size]) in source for i in range(len(tokens) - size + 1))


def evaluate_pair(styled: str, neutral: str, case: Case,
                  styled_completion: str = "complete",
                  neutral_completion: str = "complete") -> dict:
    """Record diagnostics for every pair; never count a non-comparable win."""
    styled_words, neutral_words = len(styled.split()), len(neutral.split())
    if not styled_words or not neutral_words:
        raise ValueError("Empty model output")
    ratio = styled_words / neutral_words
    comparable = 0.6 <= ratio <= 1.67
    styled_language, neutral_language = _detect_language(styled), _detect_language(neutral)
    styled_distance = heldout_distance(styled, case.held_out, case.language)
    neutral_distance = heldout_distance(neutral, case.held_out, case.language)
    styled_copy = copied_long_span(styled, case.training)
    neutral_copy = copied_long_span(neutral, case.training)
    styled_repeated, _, styled_tokens = repeated_fourgram_share(styled)
    neutral_repeated, _, neutral_tokens = repeated_fourgram_share(neutral)

    reasons = []
    if styled_completion != "complete":
        reasons.append("styled_generation_" + styled_completion)
    if neutral_completion != "complete":
        reasons.append("neutral_generation_" + neutral_completion)
    if not comparable:
        reasons.append("incomparable_lengths")
    if min(styled_words, neutral_words) < 120:
        reasons.append("insufficient_output_length")
    if styled_language != case.language or neutral_language != case.language:
        reasons.append("unverified_output_language")
    if styled_copy or neutral_copy:
        reasons.append("verbatim_source_copy")
    if ((styled_tokens >= 120 and styled_repeated >= 0.45)
            or (neutral_tokens >= 120 and neutral_repeated >= 0.45)):
        reasons.append("severe_text_repetition")

    eligible = not reasons
    return {
        "styled_words": styled_words, "neutral_words": neutral_words,
        "length_ratio": round(ratio, 3), "length_comparable": comparable,
        "styled_language": styled_language, "neutral_language": neutral_language,
        "styled_heldout_distance": styled_distance,
        "neutral_heldout_distance": neutral_distance,
        "styled_better_on_descriptive_distance": (
            styled_distance < neutral_distance if eligible else None
        ),
        "styled_12gram_source_copy": styled_copy,
        "neutral_12gram_source_copy": neutral_copy,
        "styled_repeated_fourgram_share": styled_repeated,
        "neutral_repeated_fourgram_share": neutral_repeated,
        "styled_completion_status": styled_completion,
        "neutral_completion_status": neutral_completion,
        "eligible_for_style_comparison": eligible,
        "invalid_reasons": reasons,
    }


def main() -> None:
    if sys.argv[1:2] == ["private-local"]:
        try:
            if __package__:
                from .private_paired_voice import main as private_main
            else:
                from private_paired_voice import main as private_main
        except ModuleNotFoundError as exc:
            if exc.name not in ('validation.private_paired_voice', 'private_paired_voice'):
                raise
            raise SystemExit('HOLD: private-local requires the private paired evaluation harness') from exc
        private_main(sys.argv[2:])
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--source-only", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if not args.source_only:
        parser.error(
            "Local Ollama paired-voice execution has been removed. "
            "Use --source-only for public benchmark source verification, or "
            "'private-local' for provider-neutral ActoNet consultation."
        )
    cases = load_cases()
    corpus_diagnostics = {
        case.identifier: diagnose_corpus(case.training, (case.held_out,))
        for case in cases
    }
    summary = {
        "cases": [case.identifier for case in cases],
        "languages": [case.language for case in cases],
        "source_verified": True,
        "corpus_diagnostics": corpus_diagnostics,
    }
    (args.output / "source-evidence.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary))
    contaminated_cases = [
        identifier for identifier, diagnostics in corpus_diagnostics.items()
        if diagnostics["cross_split_duplicate_detected"]
    ]
    if contaminated_cases:
        parser.error("training and held-out samples overlap in " + ", ".join(contaminated_cases))


if __name__ == "__main__":
    main()
