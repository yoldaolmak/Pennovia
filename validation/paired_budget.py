"""Shared decoding budget for both arms of the paired voice experiment."""

import os
import sys


DEFAULT_MAX_TOKENS = 1280
MIN_MAX_TOKENS = 640
MAX_MAX_TOKENS = 1280
BUDGET_ENV = "PENNOVIA_PAIRED_MAX_TOKENS"


def paired_max_tokens() -> int:
    """Read and report the decoding budget before either arm runs."""
    raw = os.environ.get(BUDGET_ENV, str(DEFAULT_MAX_TOKENS))
    error = (
        f"{BUDGET_ENV} must be a decimal integer between "
        f"{MIN_MAX_TOKENS} and {MAX_MAX_TOKENS}"
    )
    try:
        budget = int(raw, 10)
    except ValueError as exc:
        raise ValueError(error) from exc
    if not MIN_MAX_TOKENS <= budget <= MAX_MAX_TOKENS:
        raise ValueError(error)
    print(f"Paired decoding max_tokens={budget}", file=sys.stderr, flush=True)
    return budget
