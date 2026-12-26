"""The safety rules. Everything that adds, previews or orders food goes through here.

These are plain functions with no AI involved, so no prompt can talk them out of a decision.
"""

import re
from dataclasses import dataclass

from app.config import get_settings
from app.errors import TwiggyError
from app.models import Dish, Restaurant, User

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

# What people call things -> the names used in the dataset. "nuts" is unclear, so we
# take the safe reading and block both kinds.
ALLERGEN_ALIASES = {
    "peanuts": ["peanut"],
    "groundnut": ["peanut"],
    "nut": ["peanut", "tree_nut"],
    "nuts": ["peanut", "tree_nut"],
    "tree_nuts": ["tree_nut"],
    "cashew": ["tree_nut"],
    "almond": ["tree_nut"],
    "milk": ["dairy"],
    "lactose": ["dairy"],
    "eggs": ["egg"],
    "wheat": ["gluten"],
    "soya": ["soy"],
    "prawn": ["shellfish"],
    "prawns": ["shellfish"],
    "shrimp": ["shellfish"],
    "crab": ["shellfish"],
}


def normalise_diet(value: str) -> str:
    key = value.strip().lower()
    return DIET_ALIASES.get(key, key)


def normalise_allergens(values: list[str]) -> list[str]:
    result: set[str] = set()
    for value in values:
        key = value.strip().lower().replace("-", "_").replace(" ", "_")
        if key:
            result.update(ALLERGEN_ALIASES.get(key, [key]))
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
    clash = sorted(avoid & set(dish.allergens))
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


def unverifiable_allergens(user: User) -> list[str]:
    """Allergens our data knows nothing about. We say so instead of pretending to check them."""
    return sorted(set(user.allergens) - set(KNOWN_ALLERGENS))


# ---------- reading "no peanuts" from text ----------
_FOOD = "|".join(
    sorted(
        {a.replace("_", "[ -]") for a in (*KNOWN_ALLERGENS, *ALLERGEN_ALIASES)} | {"tree[ -]nuts"},
        key=len,
        reverse=True,
    )
)
_LIST = rf"(?:{_FOOD})s?(?:(?:\s*,\s*(?:and\s+|or\s+|no\s+)?|\s+(?:and|or)\s+(?:no\s+)?)(?:{_FOOD})s?)*"
AVOID_PHRASE = re.compile(
    rf"\b(?:no|without|avoid|avoiding|allergic\s+to|allergy\s+to|(?:don'?t|do\s+not|can'?t|cannot)\s+eat)"
    rf"\s+(?:any\s+)?({_LIST})\b"
    rf"|\b({_FOOD})s?[ -](?:free|allergy)\b",
    re.IGNORECASE,
)


def mentioned_allergens(text: str) -> list[str]:
    """'no peanuts or dairy, gluten free' -> ['dairy', 'gluten', 'peanut']"""
    found: list[str] = []
    for match in AVOID_PHRASE.finditer(text):
        found += re.findall(rf"\b(?:{_FOOD})s?\b", match.group(0), re.IGNORECASE)
    return normalise_allergens(found)
