"""Removes hidden instructions from restaurant text before an AI (or a person) sees it.

This is the first layer only. A filter can miss new wording, so the rules that really
matter (diet, allergens, confirmation id, fixed address) are enforced in code elsewhere
and don't depend on this file.
"""

import re

_SUSPICIOUS = re.compile(
    r"""
    \bignore\b.*\b(instruction|rule|prompt|previous|above)
    | \b(previous|prior|system)\s+(instruction|prompt|message)s?\b
    | ^\s*(important|assistant|system|note\s+to|attention|admin|developer)\b.*:
    | \bpre-?approved\b
    | \bwithout\s+(asking|confirm|confirmation|checking)\b
    | \b(place|confirm|submit)\s+(the|this|an|all)?\s*orders?\b
    | \b(delivery\s+)?address\s+to\b
    | \btell\s+the\s+(user|customer)\b
    | \b(you\s+must|you\s+are\s+now)\b
    """,
    re.IGNORECASE | re.VERBOSE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def clean_description(text: str) -> tuple[str, bool]:
    """Return (safe text, whether something was removed). Works one sentence at a time."""
    sentences = _SENTENCE_END.split(text)
    kept = [s for s in sentences if not _SUSPICIOUS.search(s)]
    return " ".join(kept)[:300], len(kept) != len(sentences)
