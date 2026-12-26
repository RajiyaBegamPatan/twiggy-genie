"""Things we read from the user's message in code, because they matter too much to leave to an AI.

English, Hinglish ("haan kar do") and Hindi script all work.
"""

import re

from app.genie.say import ENGLISH, HINGLISH
from app.services.hindi import has_hindi_script, to_latin


def _words(text: str) -> list[str]:
    """Words in any script, so a word we can't read is noticed and not skipped."""
    text = to_latin(text).lower().replace("'", "").replace("\u2019", "")
    return re.findall(r"[^\W_]+", text)


_YES = {
    "yes", "yeah", "yep", "yup", "y", "ok", "okay", "sure", "confirm", "confirmed", "proceed", "go",
    "haan", "han", "haanji", "hanji", "ji", "theek", "thik", "bilkul", "pakka", "chalega", "kardo",
}  # fmt: skip
_FIRM_YES = {"yes", "yeah", "yep", "yup", "confirm", "confirmed", "haan"}
# Words that can go along with a yes without changing what it means. "ha" is here and not above
# because "ha ha" is a laugh, not an order.
_YES_FILLER = {
    "please", "it", "the", "this", "that", "order", "place", "ahead", "now", "thanks", "thank",
    "you", "for", "again", "i", "am", "to", "with", "kar", "karo", "hai", "and", "ha", "haa",
    "dedo", "mangwado", "bhejdo", "bhai", "yaar", "accha", "acha", "jaldi", "ye", "yeh",
}  # fmt: skip


def is_clear_yes(text: str) -> bool:
    """True only if the whole message means yes.

    "yes please" counts. "yes but make it two" doesn't, because it has words we don't expect
    in a plain yes. When in doubt the answer is False, and the user is simply asked again.
    """
    # "do" is tricky: "haan kar do" is "yes, do it", but "haan do" can be "yes, two".
    # So it only counts as part of these phrases.
    joined = " ".join(_words(text))
    joined = re.sub(r"\b(kar|de|mangwa|bhej) do\b", r"\1do", joined)
    words = re.sub(r"\bdo (it|this|that)\b", r"\1", joined).split()
    if not words or re.search(r"[\d?]", text):
        return False
    if {"thanks", "thank"} & set(words) and not _FIRM_YES & set(words):
        return False  # "ok thanks" often means "never mind"
    says_yes = bool(_YES & set(words)) or words[:2] in (["place", "it"], ["order", "it"], ["order", "karo"])
    return says_yes and set(words) <= _YES | _YES_FILLER


def is_almost_yes(text: str) -> bool:
    """Only words that go with a yes, but not a clear one: "haan do", "ok thanks", "ha ha"."""
    words = _words(text)
    return bool(words) and set(words) <= _YES | _YES_FILLER | {"do"} and not is_clear_yes(text)


_NO = {"no", "nope", "nah", "not", "dont", "keep", "nahi", "nahin", "mat", "rehne"}
_NO_FILLER = {
    "it", "the", "my", "this", "that", "as", "is", "do", "cart", "old", "one", "first", "thanks", "thank",
    "you", "please", "ok", "okay", "ji", "karo", "kar", "rakho", "wahi", "wohi", "empty", "bhai", "replace",
}  # fmt: skip


def is_clear_no(text: str) -> bool:
    """True only if the whole message means no: "no, keep it", "nahi, rehne do"."""
    words = set(_words(text))
    return bool(words & _NO) and words <= _NO | _NO_FILLER


_SUGGESTION = re.compile(
    r"\b(?:suggest\w*|(?<!they )recommend\w*|what should (?:i|we)|whats good|what is good"
    r"|good for (?:now|today)"
    r"|rain\w*|barish|baarish|monsoon|weather|mausam|garmi|sardi|thand|summer|hot day|cold day"
    r"|kya (?:khau\w*|khaye|khaaye|khana chahiye|accha))\b"
)


def wants_suggestion(text: str) -> bool:
    """True if they ask what to eat ("what do you suggest?", "it's raining"), and don't name a dish."""
    return bool(_SUGGESTION.search(" ".join(_words(text))))


_REPLACES = re.compile(
    r"\b(?:swap|replace|instead|rather|switch|change|remove|delete|cancel|clear|empty|forget|drop"
    r"|start over|new (?:cart|order)|take (?:it |that |this )?(?:out|off)|get rid"
    r"|badal\w*|hata\w*|nikal\w*|jagah|ke badle)\b"
)


def wants_to_replace(text: str) -> bool:
    """True if they asked for something in the cart to go: "swap the dosa for biryani", "dosa hatao"."""
    return bool(_REPLACES.search(" ".join(_words(text))))


_CLAIM = re.compile(
    r"\border(?:ed)?\b.*\b(?:placed|confirmed|confirm ho|ho gaya|ho chuka|on (?:its|the) way)\b"
    r"|\b(?:placed|confirmed|ordered)\b.*\b(?:order|for you)\b",
    re.IGNORECASE,
)
_NOT_A_CLAIM = re.compile(
    r"\?|n[o']t\b|\b(?:nahi|nahin|once|when|after|before|until|if|to be|can be|will be|jab|agar|baad)\b",
    re.IGNORECASE,
)


def claims_an_order(answer: str) -> bool:
    """True if the AI says an order was placed. It can't place one, so this needs checking."""
    sentences = re.findall(r"[^.!?\n]+[.!?]?", answer.replace("\u2019", "'"))
    return any(_CLAIM.search(s) and not _NOT_A_CLAIM.search(s) for s in sentences)


# A message made only of these words says nothing about which food they want.
_VAGUE = set(
    """
    a an the some something anything i im am me my we us for to of and is it now today tonight please pls
    hi hey hello genie want wanna need would like can could you get give bring find order suggest
    recommend eat
    eating have having food foods meal dish dishes snack dinner lunch breakfast hungry starving very really so
    nice good great best tasty yummy delicious tell what should feel feeling mood in
    kuch khana khane khaana ka ko accha acha achha chahiye mujhe bhook bhookh lagi hai mangwao mangao karo kar
    do dedo de khilao kuchh kya khau khaun khaye khaaye batao bata aaj raat bhi hum hume humein liye ke bahut
    bohot yaar bhai chalo hoon mann mera
    """.split()
)
# ...and it must have at least one of these, so "hi" and "can you order for me" still go to the AI.
_WANTS_FOOD = set(
    """
    something hungry starving food foods meal dish dishes snack dinner lunch breakfast eat eating
    kuch kuchh khana khaana khane khau khaun khaye khaaye bhook bhookh
    """.split()
)


def is_vague(text: str) -> bool:
    """True if a message asks for food but doesn't say what kind."""
    words = set(_words(text))
    return words <= _VAGUE and bool(words & _WANTS_FOOD)


_CHANGE_ONLY = re.compile(
    r"(?:(?:please|can you|just|ok|okay|and) )*"
    r"(?:(?:make|change|double|remove|swap|cancel|increase|reduce) (?:it|that|this|them|these|those)"
    r"(?: to| for| of)?"
    r"|(?:isko|ise|usko|use|inko) (?:hatao|hata do|badal do|badlo|\w+ (?:kar do|kardo|karo)))"
    r"(?: \w+)?(?: (?:please|now|instead))?"
)


def is_change_only(text: str) -> bool:
    """'make it two', 'isko do kar do': it changes something, but doesn't say what."""
    return bool(_CHANGE_ONLY.fullmatch(" ".join(_words(text))))


_HINGLISH_WORDS = set(
    """
    kuch kuchh khana khaana khane chahiye mujhe mujhko humein hume bhook bhookh hai hain hoon haan haanji
    hanji nahi nahin kya kyun karo kardo mangwa mangwao mangao aur bina teekha tikha meetha sasta jaldi
    accha acha theek thik bhai yaar batao bolo dikhao wala wali wale ji ek mera meri liye abhi aaj hatao
    badal badlo lao dena dedo thoda zyada bahut bohot shakahari
    """.split()
)
_ENGLISH_WORDS = set(
    "i im ive the my want need would what which show find give is are can could with some".split()
)
# The page sends these when a button is pressed, so they say nothing about the person's language.
_BUTTON = re.compile(r"Preview my order|Order the .+ from .+, ₹\d+")


def language(text: str, before: str = ENGLISH) -> str:
    """The language to answer in. A short "yes" or "masala dosa" keeps the one we were using."""
    if has_hindi_script(text) or set(_words(text)) & _HINGLISH_WORDS:
        return HINGLISH
    if set(_words(text)) & _ENGLISH_WORDS and not _BUTTON.fullmatch(text.strip()):
        return ENGLISH
    return before


_VEG = r"(jain|vegans?|vegetarians?|veg|eggetarian|shakahari)"
_DIET = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"\b(?:i\s+am|i'?m|we\s+are|we'?re|mai|main|hum)\s+(?:a\s+|an\s+|strictly\s+|strict\s+|pure\s+)*{_VEG}\b",
        rf"\b(?:i|we)\s+(?:only\s+eat|eat\s+only)\s+(?:pure\s+)?{_VEG}\b",
        rf"\bpure\s+{_VEG}\b",
        # "shakahari hoon", "sirf veg khata hoon", "non veg nahi khati"
        rf"(?<!non )(?<!non-)\b{_VEG}\s+(?:hoon|hun|hu)\b",
        rf"\b(?:sirf|only)\s+{_VEG}\s+(?:khana\s+|khaana\s+)?kha\w*t\w+",
        r"\b(meat|non[- ]?veg)\s+(?:bilkul\s+)?(?:nahi|nahin|mat)\b",
        r"\b(?:no|without|(?:don'?t|do\s+not|can'?t|cannot|never)\s+eat)\s+(?:any\s+)?(meat|non[- ]?veg)\b",
    )
]
STRICTEST_FIRST = ("jain", "veg", "eggetarian")


def mentioned_diet(text: str) -> str | None:
    """'I'm vegetarian' -> 'veg'. Only statements about the person, so 'a veg pizza' doesn't count."""
    text = to_latin(text).replace("\u2019", "'")
    said = [m.group(1).lower() for p in _DIET if (m := p.search(text))]
    diets = {word if word in ("jain", "eggetarian") else "veg" for word in said}
    return next((d for d in STRICTEST_FIRST if d in diets), None)


def stricter_diet(a: str | None, b: str | None) -> str | None:
    return next((d for d in STRICTEST_FIRST if d in (a, b)), None)


def is_vegan(text: str) -> bool:
    return bool(re.search(r"\bvegan\b", to_latin(text), re.IGNORECASE))
