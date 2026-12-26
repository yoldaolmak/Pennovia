"""Offline diagnostics for author-voice evaluation document splits.

Pass one complete document per entry before excerpting when available. The
function also accepts excerpts, but can only compare the supplied text. Keep
source identity, document boundaries and reuse permissions in the calling
manifest. These diagnostics neither establish permission nor certify that a
corpus represents an author or genre.
"""

import re
import unicodedata
from collections.abc import Sequence
from itertools import combinations


MIN_SHINGLES = 20
NEAR_DUPLICATE_THRESHOLD = 0.8


def _document_features(text: str) -> tuple[tuple[str, ...], set[tuple[str, ...]]]:
    normalized = unicodedata.normalize("NFC", text).casefold()
    tokens = tuple(re.findall(r"[^\W_]+", normalized))
    shingles = {tokens[index:index + 5] for index in range(len(tokens) - 4)}
    return tokens, shingles


def diagnose_corpus(training: Sequence[str], held_out: Sequence[str]) -> dict:
    """Report document coverage and near matches without changing the corpus.

    Exact matches ignore case, punctuation and whitespace. Near matches use
    five-word shingle containment, which can catch an excerpt copied from a
    longer document. Short or highly repetitive passages with fewer distinct
    shingles only receive the exact-match check. Results contain no text.
    """
    documents = [
        (f"{split}-{index}", split, *_document_features(text))
        for split, texts in (("train", training), ("holdout", held_out))
        for index, text in enumerate(texts, 1)
    ]
    coverage = []
    for identifier, split, tokens, shingles in documents:
        coverage.append({
            "id": identifier,
            "split": split,
            "word_count": len(tokens),
            "distinct_five_word_spans": len(shingles),
            "near_duplicate_screened": len(shingles) >= MIN_SHINGLES,
        })

    matches = []
    for left, right in combinations(documents, 2):
        left_id, left_split, left_tokens, left_shingles = left
        right_id, right_split, right_tokens, right_shingles = right
        exact = bool(left_tokens) and left_tokens == right_tokens
        denominator = min(len(left_shingles), len(right_shingles))
        containment = None
        if denominator >= MIN_SHINGLES:
            containment = len(left_shingles & right_shingles) / denominator
        if exact or (containment is not None and containment >= NEAR_DUPLICATE_THRESHOLD):
            matches.append({
                "documents": [left_id, right_id],
                "kind": "exact" if exact else "near",
                "crosses_split": left_split != right_split,
                "five_word_containment": containment,
            })

    training_words = sum(len(tokens) for _, split, tokens, _ in documents if split == "train")
    largest_training_document = max(
        (len(tokens) for _, split, tokens, _ in documents if split == "train"),
        default=0,
    )
    return {
        "documents": coverage,
        "largest_training_document_word_share": (
            largest_training_document / training_words if training_words else None
        ),
        "duplicate_matches": matches,
        "cross_split_duplicate_detected": any(match["crosses_split"] for match in matches),
    }
