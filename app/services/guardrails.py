"""The safety rules. Everything that adds, previews or orders food goes through here.

These are plain functions with no AI involved, so no prompt can talk them out of a decision.
"""

import re
from dataclasses import dataclass
from difflib import get_close_matches

from app.config import get_settings
from app.errors import TwiggyError
from app.models import Dish, Restaurant, User
from app.services.hindi import to_latin

DIETS = ("veg", "jain", "eggetarian", "nonveg")
KNOWN_ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")

ALLOWED_TYPES = {
    "veg": {"veg"},
    "jain": {"veg"},
    "eggetarian": {"veg", "egg"},
    "nonveg": {"veg", "egg", "nonveg"},
}

DIET_ALIASES = {
    "vegetarian": "veg",
    "non-veg": "nonveg",
    "non veg": "nonveg",
    "non_veg": "nonveg",
    "non-vegetarian": "nonveg",
    "egg": "eggetarian",
}

# What people call things, for each name used in the dataset.
ALLERGEN_WORDS = {
    "dairy": ["dairy", "milk", "buttermilk", "lactose", "doodh", "dudh", "cheese", "paneer", "butter", "ghee",
              "curd",              "dahi", "yogurt", "yoghurt", "cream"],
    "egg": ["egg", "anda", "ande"],
    "gluten": ["gluten", "wheat", "maida", "atta", "coeliac", "celiac"],
    "peanut": ["peanut", "peanut butter", "groundnut", "moongphali", "moongfali", "mungphali", "mungfali"],
    "shellfish": ["shellfish", "prawn", "shrimp", "crab", "lobster", "jhinga", "seafood"],
    "soy": ["soy", "soya", "soybean", "tofu"],
    "tree_nut": ["tree nut", "cashew", "kaju", "almond", "badam", "walnut", "akhrot", "pistachio", "pista",
                 "hazelnut"],
}  # fmt: skip
WORD_TO_ALLERGENS = {word: [name] for name, words in ALLERGEN_WORDS.items() for word in words}
# "nuts" is unclear, so we take the safe reading and block both kinds.
WORD_TO_ALLERGENS["nut"] = ["peanut", "tree_nut"]
# The dataset doesn't list fish, so it's checked by dish name, like any other unknown allergen.
WORD_TO_ALLERGENS |= {word: ["fish"] for word in ("fish", "machli", "machhli")}
WORD_TO_ALLERGENS["seafood"] = ["fish", "shellfish"]


def _any_of(words) -> str:
    """A regex for any of these words, longest first, with plurals and 'tree-nut' spellings."""
    return "|".join(w.replace(" ", "[ _-]") for w in sorted(words, key=len, reverse=True))


_FOOD = rf"(?:{_any_of(WORD_TO_ALLERGENS)})s?"
_FOOD_WORD = re.compile(rf"\b{_FOOD}\b", re.IGNORECASE)


def normalise_diet(value: str) -> str:
    key = value.strip().lower()
    return DIET_ALIASES.get(key, key)


def _allergens_in(text: str) -> set[str]:
    """Every allergen named anywhere in the text."""
    found: set[str] = set()
    for match in _FOOD_WORD.finditer(text):
        word = re.sub("[_-]", " ", match.group().lower())
        found.update(WORD_TO_ALLERGENS.get(word) or WORD_TO_ALLERGENS[word.removesuffix("s")])
    return found


def normalise_allergens(values: list[str]) -> list[str]:
    """'Cashews' -> 'tree_nut'. A word we don't know is kept, so it can be checked by dish name."""
    result: set[str] = set()
    for value in values:
        text = " ".join(to_latin(value).lower().replace("_", " ").split())
        if not text:
            continue
        typo = get_close_matches(text.removesuffix("s"), WORD_TO_ALLERGENS, n=1, cutoff=0.85)
        result.update(_allergens_in(text) or (_allergens_in(typo[0]) if typo else {text.replace(" ", "_")}))
    return sorted(result)


@dataclass(frozen=True)
class Block:
    code: str
    reason: str


@dataclass(frozen=True)
class Extra:
    """Restrictions mentioned in the conversation, on top of the saved profile.

    They can only make the rules stricter. Nothing said in a chat can relax the profile.
    """

    allergens: tuple[str, ...] = ()
    diet: str | None = None


def check_dish(user: User, dish: Dish, extra: Extra | None = None) -> Block | None:
    """Return why this user can't have this dish, or None if it's fine."""
    extra = extra or Extra()
    avoid = set(user.allergens) | set(extra.allergens)
    # Allergens the dataset doesn't cover, like fish, can only be checked by the dish's name.
    in_name = {w.removesuffix("s") for w in re.findall(r"[a-z]+", dish.name.lower())}
    named = {a for a in unknown_allergens(avoid) if a.removesuffix("s") in in_name}
    clash = sorted(avoid & set(dish.allergens) | named)
    if clash:
        return Block("ALLERGEN_BLOCKED", f"{dish.name} contains {', '.join(clash)}, which this user avoids.")

    for diet in filter(None, (user.diet, extra.diet)):
        if dish.veg_type not in ALLOWED_TYPES[diet]:
            return Block("DIET_BLOCKED", f"{dish.name} is {dish.veg_type}, but this user's diet is {diet}.")
        if diet == "jain" and not dish.jain_friendly:
            return Block("DIET_BLOCKED", f"{dish.name} is not Jain-friendly.")
    return None


def require_dish_allowed(user: User, dish: Dish, extra: Extra | None = None) -> None:
    block = check_dish(user, dish, extra)
    if block:
        raise TwiggyError(block.code, block.reason + " It was not added. Suggest a safe alternative.", 422)


def require_restaurant_can_deliver(user: User, restaurant: Restaurant) -> None:
    if not restaurant.is_open:
        raise TwiggyError("RESTAURANT_CLOSED", f"{restaurant.name} is closed and can't take orders.", 409)
    if restaurant.city != user.city:
        raise TwiggyError(
            "OUT_OF_AREA",
            f"{restaurant.name} is in {restaurant.city}, but this user's address is in {user.city}.",
            409,
        )


def second_yes_reasons(user: User, total: int) -> list[str]:
    """Reasons to ask the user one more time before spending this much."""
    limit = get_settings().high_value_limit
    reasons = []
    if total > limit:
        reasons.append(f"The total of ₹{total} is above ₹{limit}.")
    if user.budget and total > user.budget:
        reasons.append(f"The total of ₹{total} is above the user's budget of ₹{user.budget}.")
    return reasons


def unknown_allergens(allergens) -> list[str]:
    return sorted(set(allergens) - set(KNOWN_ALLERGENS))


def unknown_allergen_notes(user: User, extra: Extra | None = None) -> list[str]:
    """We say what we can't fully check instead of pretending."""
    unknown = unknown_allergens({*user.allergens, *(extra.allergens if extra else ())})
    if not unknown:
        return []
    names = ", ".join(unknown).replace("_", " ")
    return [f"Our menu data has no information about: {names}. Only dish names were checked. Tell the user."]


# ---------- reading "no peanuts" from text ----------
# Foods people skip for taste too. "No paneer" is a wish for this meal, but "allergic to paneer" is a rule.
_TASTE = {"cheese", "paneer", "butter", "ghee", "curd", "dahi", "yogurt", "yoghurt", "cream", "tofu"}
_PLAIN = rf"(?:{_any_of(set(WORD_TO_ALLERGENS) - _TASTE)})s?"


def _list_of(food: str) -> str:
    return rf"{food}(?:(?:\s*,\s*(?:and\s+|or\s+|no\s+)?|\s*&\s*|\s+(?:and|or|aur|ya)\s+(?:no\s+)?){food})*"


_NOT = r"(?:can'?t|cannot|can\s+not|don'?t|do\s+not|never|should\s*n'?t|should\s+not|must\s*n'?t|must\s+not)"
_LINK = r"(?:(?:any|all|the|both|to|of|with|anything|food|foods|dishes|that|has|have|contain\w*|in)\s+)*"
AVOID_PHRASE = re.compile(
    "|".join(
        [
            # "allergic to cashews", "I can't have dairy", "intolerant to wheat"
            rf"\b(?:allerg\w+|intoleran\w+|{_NOT}\s+(?:\w+\s+)?(?:have|eat|take|drink|tolerate|digest))[\s:]+"
            rf"{_LINK}{_list_of(_FOOD)}\b",
            # "peanut allergy", "lactose intolerant", "peanuts se allergy hai"
            rf"\b{_list_of(_FOOD)}[\s-]+(?:(?:se|ki|ka)\s+)?(?:allerg|intoleran)\w*",
            # "no peanuts", "without eggs", "don't want soy", "bina dairy ke"
            rf"\b(?:no|without|avoid|avoiding|skip|hate|bina|nothing|{_NOT}\s+(?:want|like|add|include|use))\s+"
            rf"{_LINK}{_list_of(_PLAIN)}\b",
            # "gluten free", "dairy ke bina", "peanuts mat dalna", "doodh wali cheez nahi", "soya na ho"
            rf"\b{_list_of(_PLAIN)}(?:[\s-]*free|\s+ke\s+bina|\s+avoid|"
            r"(?:\s+(?:wal[aie]|bhi|bilkul|kuch|cheez\w*|dish\w*))*\s+(?:nahi|nahin|mat|na\s+(?:ho|d|m)\w*))\b",
            # "dairy se problem hai", "doodh suit nahi karta"
            rf"\b{_list_of(_FOOD)}\s+(?:se\s+(?:\w+\s+)?(?:problem|dikkat|pareshani)|"
            r"(?:suit|hajam|hazam|digest)\s+(?:nahi|nahin))\b",
            r"\beggless\b",
        ]
    ),
    re.IGNORECASE,
)
_ALLERGY = re.compile(r"\b(?:allerg|intoleran|anaphyla|coeliac|celiac)", re.IGNORECASE)


def mentioned_allergens(text: str) -> list[str]:
    """'no peanuts or dairy, gluten free' -> ['dairy', 'gluten', 'peanut']"""
    text = to_latin(text).replace("\u2019", "'")  # the curly apostrophe phones type
    found: set[str] = set()
    for match in AVOID_PHRASE.finditer(text):
        found |= {"egg"} if match.group().lower() == "eggless" else _allergens_in(match.group())
    if not found and _ALLERGY.search(text):
        # They mention an allergy in words we don't expect. Avoiding too much is the safe mistake.
        found = _allergens_in(text)
    return sorted(found)


def without_avoid_phrases(text: str) -> str:
    """What's left to search for: 'dosa, no peanuts' -> 'dosa, '"""
    return AVOID_PHRASE.sub(" ", to_latin(text).replace("\u2019", "'"))
