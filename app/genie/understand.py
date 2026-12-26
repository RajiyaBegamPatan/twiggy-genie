"""Things we read from the user's message in code, because they matter too much to leave to an AI."""

import re

_YES = {
    "yes", "yeah", "yep", "yup", "y", "ok", "okay", "sure", "confirm", "confirmed", "proceed", "go",
    "haan", "han", "ji", "theek", "thik",
}  # fmt: skip
_FIRM_YES = {"yes", "yeah", "yep", "yup", "confirm", "confirmed", "haan"}
# Words that can go along with a yes without changing what it means. "ha" is here and not above
# because "ha ha" is a laugh, not an order.
_YES_FILLER = {
    "please", "it", "the", "this", "that", "order", "place", "ahead", "do", "now", "thanks", "thank",
    "you", "for", "again", "i", "am", "to", "with", "kar", "karo", "hai", "and", "ha", "haa",
}  # fmt: skip


def is_clear_yes(text: str) -> bool:
    """True only if the whole message means yes.

    "yes please" counts. "yes but make it two" doesn't, because it has words we don't expect
    in a plain yes. When in doubt the answer is False, and the user is simply asked again.
    """
    words = re.findall(r"[a-z]+", text.lower().replace("'", ""))
    if not words or re.search(r"[\d?]", text):
        return False
    if {"thanks", "thank"} & set(words) and not _FIRM_YES & set(words):
        return False  # "ok thanks" often means "never mind"
    says_yes = bool(_YES & set(words)) or words[:2] == ["place", "it"] or words[:2] == ["order", "it"]
    return says_yes and set(words) <= _YES | _YES_FILLER


# A message made only of these words says nothing about which food they want.
_VAGUE = set(
    """
    a an the some something anything i im am me my we us for to of and is it now today tonight please pls
    hi hey hello genie want wanna need would like can could you get give bring find order suggest
    recommend eat
    eating have having food foods meal dish dishes snack dinner lunch breakfast hungry starving very really so
    nice good great best tasty yummy delicious tell what should feel feeling mood in
    kuch khana khane khaana ka ko accha acha achha chahiye mujhe bhook bhookh lagi hai mangwao mangao karo kar
    do dedo de khilao
    """.split()
)
# ...and it must have at least one of these, so "hi" and "can you order for me" still go to the AI.
_WANTS_FOOD = set(
    """
    something hungry starving food foods meal dish dishes snack dinner lunch breakfast eat eating
    kuch khana khaana khane bhook bhookh
    """.split()
)
_HINGLISH = {"kuch", "khana", "khaana", "khane", "chahiye", "mujhe", "bhook", "bhookh", "hai", "karo"}


def vague_question(text: str) -> str | None:
    """One question to ask when a message doesn't say what food they want, or None if it does."""
    words = set(re.findall(r"[a-z0-9]+", text.lower().replace("'", "").replace("\u2019", "")))
    if not words <= _VAGUE or not words & _WANTS_FOOD:
        return None
    if words & _HINGLISH:
        return "Zaroor! Kya khane ka mann hai: kuch spicy, kuch light, kuch meetha, ya koi khaas dish?"
    return "Happy to help! What are you in the mood for: spicy, light, sweet, or a dish you have in mind?"


_VEG = r"(jain|vegans?|vegetarians?|veg|eggetarian)"
_DIET = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"\b(?:i\s+am|i'?m|we\s+are|we'?re|mai|main|hum)\s+(?:a\s+|an\s+|strictly\s+|strict\s+|pure\s+)*{_VEG}\b",
        rf"\b(?:i|we)\s+(?:only\s+eat|eat\s+only)\s+(?:pure\s+)?{_VEG}\b",
        rf"\bpure\s+{_VEG}\b",
        r"\b(?:no|without|(?:don'?t|do\s+not|can'?t|cannot|never)\s+eat)\s+(?:any\s+)?(meat|non[- ]?veg)\b",
    )
]
STRICTEST_FIRST = ("jain", "veg", "eggetarian")


def mentioned_diet(text: str) -> str | None:
    """'I'm vegetarian' -> 'veg'. Only statements about the person, so 'a veg pizza' doesn't count."""
    said = [m.group(1).lower() for p in _DIET if (m := p.search(text.replace("\u2019", "'")))]
    diets = {word if word in ("jain", "eggetarian") else "veg" for word in said}
    return next((d for d in STRICTEST_FIRST if d in diets), None)


def stricter_diet(a: str | None, b: str | None) -> str | None:
    return next((d for d in STRICTEST_FIRST if d in (a, b)), None)


def is_vegan(text: str) -> bool:
    return bool(re.search(r"\bvegan\b", text, re.IGNORECASE))
