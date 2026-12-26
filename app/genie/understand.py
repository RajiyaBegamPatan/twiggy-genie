"""Things we read from the user's message in code, because they matter too much to leave to an AI."""

import re

_YES = {
    "yes", "yeah", "yep", "yup", "y", "ok", "okay", "sure", "confirm", "confirmed", "proceed", "go",
    "haan", "han", "ha", "haa", "ji", "theek", "thik", "done",
}  # fmt: skip
# Words that can go along with a yes without changing what it means.
_YES_FILLER = {
    "please", "it", "the", "this", "that", "order", "place", "ahead", "do", "now", "thanks", "thank",
    "you", "for", "again", "i", "am", "to", "with", "kar", "karo", "hai", "and",
}  # fmt: skip


def is_clear_yes(text: str) -> bool:
    """True only if the whole message means yes.

    "yes please" counts. "yes but make it two" doesn't, because it has words we don't expect
    in a plain yes. When in doubt the answer is False, and the user is simply asked again.
    """
    words = re.findall(r"[a-z]+", text.lower().replace("'", ""))
    if not words or re.search(r"[\d?]", text):
        return False
    says_yes = bool(_YES & set(words)) or words[:2] == ["place", "it"] or words[:2] == ["order", "it"]
    return says_yes and set(words) <= _YES | _YES_FILLER


_DIET = re.compile(
    r"\b(?:i\s+am|i'?m|we\s+are|we'?re)\s+(?:a\s+|an\s+|strictly\s+|pure\s+)*(jain|vegetarians?|veg|eggetarian)\b",
    re.IGNORECASE,
)


def mentioned_diet(text: str) -> str | None:
    """'I'm vegetarian' -> 'veg'. Only statements about the person, so 'a veg pizza' doesn't count."""
    match = _DIET.search(text)
    if not match:
        return None
    word = match.group(1).lower()
    return "veg" if word.startswith("veg") else word
