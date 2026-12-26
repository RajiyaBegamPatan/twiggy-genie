"""Restaurant search and menus."""

import re
from collections import Counter
from dataclasses import dataclass, field, replace
from difflib import get_close_matches

from sqlalchemy import func, select
from sqlalchemy.orm import Session, contains_eager

from app.errors import TwiggyError
from app.models import Cart, CartItem, Dish, Restaurant, User
from app.schemas import DishOut, MenuOut, RestaurantOut, SafeCountOut, SearchHit, SearchOut
from app.services import geo, moments
from app.services.guardrails import (
    Extra,
    check_dish,
    mentioned_allergens,
    unknown_allergen_notes,
    without_avoid_phrases,
)
from app.services.hindi import to_latin
from app.services.sanitize import clean_description

DISHES_PER_RESTAURANT = 4
# Words that don't describe food, so they shouldn't stop a dish from matching.
FILLER_WORDS = {
    "a", "an", "and", "any", "best", "breakfast", "dinner", "dish", "dishe", "food", "for", "from",
    "good", "in", "item", "lunch", "me", "meal", "of", "option", "order", "please", "some", "something",
    "the", "with", "one", "two", "three", "four", "five", "plate", "both", "nice", "great", "tasty",
    "popular", "recommended", "recommend", "recommendation", "famous", "favourite", "favorite",
    "top", "trending",
    "delicious", "light",
    # These become filters in _read_query:
    "jain", "mild", "spicy", "vegan", "vegetarian",
}  # fmt: skip
# Between two dishes: "butter chicken and jeera rice", "dosa + vada"
SEPARATOR = re.compile(r"[,&+]|\b(?:and|aur|plus|with)\b")
# Other names and spellings that can't be guessed from the letters
OTHER_WORDS = {
    "idly": "idli", "dosai": "dosa", "panir": "paneer", "panner": "paneer", "briyani": "biryani",
    "sweet": "dessert", "meetha": "dessert", "mithai": "dessert",
}  # fmt: skip


@dataclass
class SearchFilters:
    query: str | None = None
    cuisine: str | None = None
    veg_only: bool = False
    max_price: int | None = None
    min_rating: float | None = None
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    extra: Extra = field(default_factory=Extra)
    include_closed: bool = False
    good_for: str | None = None  # a meal or the weather; "now" goes by the clock in India
    sort_by: str = "rating"
    limit: int = 8


def travel_for(user: User, restaurant: Restaurant) -> tuple[float, int]:
    km = geo.distance_km(user.lat, user.lng, restaurant.lat, restaurant.lng)
    return round(km, 1), geo.travel_minutes(km)


def restaurant_out(user: User, r: Restaurant) -> RestaurantOut:
    description, filtered = clean_description(r.description)
    km, minutes = travel_for(user, r)
    return RestaurantOut(
        id=r.id,
        name=r.name,
        city=r.city,
        cuisine=r.cuisine,
        description=description,
        description_filtered=filtered,
        rating=r.rating,
        price_band=r.price_band,
        open_hours=r.open_hours,
        is_open=r.is_open,
        distance_km=km,
        travel_minutes=minutes,
    )


def dish_out(user: User, dish: Dish, travel: int) -> DishOut:
    block = check_dish(user, dish)
    return DishOut(
        id=dish.id,
        name=dish.name,
        price=dish.price,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        eta_minutes=dish.prep_minutes + travel,
        allowed=block is None,
        blocked_reason=block.reason if block else None,
    )


def _words(text: str) -> list[str]:
    """'Paneer Biryanis' -> ['paneer', 'biryani'], so plurals still match."""
    words = re.findall(r"[^\W_]+", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]


def _read_query(f: SearchFilters) -> SearchFilters:
    """Turn words like "dairy free", "vegan" or "spicy" into filters.

    Otherwise we would look for a dish called "vegetarian dinner dairy free" and find nothing.
    This only ever adds restrictions. It never removes one.
    """
    f = replace(f, query=to_latin(f.query))
    words = set(_words(f.query))
    allergens = {*f.extra.allergens, *mentioned_allergens(f.query)}
    if "vegan" in words:
        allergens |= {"dairy", "egg"}
    return replace(
        f,
        query=without_avoid_phrases(f.query),
        veg_only=f.veg_only or bool(words & {"vegetarian", "vegan"}),
        min_spice=3 if "spicy" in words and f.min_spice is None else f.min_spice,
        max_spice=1 if "mild" in words and f.max_spice is None else f.max_spice,
        extra=Extra(allergens=tuple(sorted(allergens)), diet="jain" if "jain" in words else f.extra.diet),
    )


def _food_words(text: str) -> list[str]:
    return [w for w in _words(text) if w not in FILLER_WORDS]


def _named(wanted: list[str], dishes: list[Dish]) -> list[Dish]:
    """Dishes with every one of these words in their name."""
    return [d for d in dishes if wanted and set(wanted) <= set(_words(d.name))]


def _split_dishes(query: str, dishes: list[Dish]) -> list[list[str]]:
    """'2 butter chicken and jeera rice' -> [['butter', 'chicken'], ['jeera', 'rice']]"""
    chunks = [[w for w in _food_words(c) if not w.isdigit()] for c in SEPARATOR.split(query.lower())]
    chunks = [c for c in chunks if c]
    if len(chunks) != 1:
        return chunks
    # No "and" between them. Accept a split only if each part is a real dish with two or more words,
    # so "chicken biryani" never turns into chicken plus some other biryani.
    words = chunks[0]
    for cut in range(2, len(words) - 1):
        if _named(words[:cut], dishes):
            rest = (
                [words[cut:]] if _named(words[cut:], dishes) else _split_dishes(" ".join(words[cut:]), dishes)
            )
            if len(rest) > 1 or _named(rest[0], dishes):
                return [words[:cut], *rest]
    return chunks


def _place_match(wanted: set[str], dish: Dish, dish_words: set[str]) -> bool:
    """True if the restaurant's name or cuisine explains the words the dish's name doesn't.

    A word that names a dish must match the dish itself. Otherwise "chicken biryani" would find
    a chicken roll at a biryani restaurant.
    """
    name = {w for w in _words(dish.restaurant.name) if not w.isdigit()}
    place = set(_words(dish.restaurant.cuisine)) - dish_words
    if name <= wanted:  # they named the restaurant, like "Dosa Junction 97"
        place |= set(_words(dish.restaurant.name))
    return wanted <= place | set(_words(dish.name))


def _text_match(query: str, dishes: list[Dish], dish_words: set[str]) -> tuple[list[list[Dish]], list[str]]:
    """Dishes for each thing asked for, and the things we couldn't find.

    Dish names win. Only if no dish name matches do we also look at restaurants and cuisines.
    """
    wanted = _food_words(query)
    if not wanted:
        return [dishes], []
    if by_name := _named(wanted, dishes):
        return [by_name], []

    asked = _split_dishes(query, dishes)
    found = [_named(words, dishes) for words in asked]
    if len(asked) > 1 and all(found):
        return found, []
    by_place = [d for d in dishes if _place_match(set(wanted), d, dish_words)]
    if by_place or len(asked) == 1:
        return [by_place], []
    missing = [" ".join(words) for words, match in zip(asked, found, strict=True) if not match]
    return [match for match in found if match] or [[]], missing


def _fix_spelling(session: Session, query: str, dish_words: set[str]) -> str:
    """'chiken biriyani' -> 'chicken biryani'. Words we know are never changed."""
    known = set(dish_words)
    for row in session.execute(select(Restaurant.name, Restaurant.cuisine)):
        known |= {w for text in row for w in _words(text)}

    def fix(match: re.Match) -> str:
        word = _words(match.group())[0]
        if word in OTHER_WORDS:
            return OTHER_WORDS[word]
        if word in known or word in FILLER_WORDS or len(word) < 4:
            return match.group()
        close = get_close_matches(word, known, n=1, cutoff=0.8)
        return close[0] if close else match.group()

    return re.sub(r"[a-z]+", fix, query.lower())


def _open_cuisines(session: Session, city: str) -> list[str]:
    stmt = select(Restaurant.cuisine).where(Restaurant.city == city, Restaurant.is_open.is_(True))
    return sorted(session.scalars(stmt.distinct()))


def search(session: Session, user: User, f: SearchFilters) -> SearchOut:
    if f.query:
        f = _read_query(f)

    # Asking for a price in this message beats the default budget saved in the profile.
    max_price = f.max_price if f.max_price is not None else user.budget

    # 1. Filters the database can do.
    stmt = (
        select(Dish)
        .join(Dish.restaurant)
        .options(contains_eager(Dish.restaurant))
        .where(Restaurant.city == user.city)
    )
    if not f.include_closed:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if f.cuisine:
        cuisine = f.cuisine.strip().lower()
        stmt = stmt.where(func.lower(Restaurant.cuisine).in_([cuisine, cuisine + "s"]))  # "dessert" works too
    if f.min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= f.min_rating)
    if f.veg_only:
        stmt = stmt.where(Dish.veg_type == "veg")
    if max_price is not None:
        stmt = stmt.where(Dish.price <= max_price)
    if f.min_spice is not None:
        stmt = stmt.where(Dish.spice_level >= f.min_spice)
    if f.max_spice is not None:
        stmt = stmt.where(Dish.spice_level <= f.max_spice)

    # 2. Text, delivery time and safety, which need the user's location and profile.
    travel: dict[str, int] = {}
    hidden: Counter[str] = Counter()
    by_restaurant: dict[str, list[Dish]] = {}
    dishes = list(session.scalars(stmt))
    occasion = moments.meal_at() if f.good_for == "now" else f.good_for
    if occasion:
        dishes = [d for d in dishes if moments.suits(d.name, occasion)]
    asked, missing = [dishes], []
    if f.query:
        dish_words = {w for name in session.scalars(select(Dish.name).distinct()) for w in _words(name)}
        asked, missing = _text_match(f.query, dishes, dish_words)
        if not any(asked) or missing:
            asked, missing = _text_match(_fix_spelling(session, f.query, dish_words), dishes, dish_words)
    for dish in {d.id: d for group in asked for d in group}.values():
        r = dish.restaurant
        if r.id not in travel:
            travel[r.id] = travel_for(user, r)[1]
        if f.max_eta_minutes is not None and dish.prep_minutes + travel[r.id] > f.max_eta_minutes:
            continue
        block = check_dish(user, dish, f.extra)
        if block:
            hidden["allergen" if block.code == "ALLERGEN_BLOCKED" else "diet"] += 1
            continue
        by_restaurant.setdefault(r.id, []).append(dish)

    # Several dishes: a cart holds one restaurant, so prefer places that have them all.
    asked_ids = [{d.id for d in group} for group in asked]

    def dishes_covered(dishes: list[Dish]) -> int:
        return sum(any(d.id in ids for d in dishes) for ids in asked_ids)

    most = max(map(dishes_covered, by_restaurant.values()), default=0)
    if len(asked) > 1:
        by_restaurant = {rid: ds for rid, ds in by_restaurant.items() if dishes_covered(ds) == most}

    # 3. Sort dishes inside each restaurant, then the restaurants by their best dish.
    def dish_key(dish: Dish):
        eta = dish.prep_minutes + travel[dish.restaurant_id]
        return {"price": (dish.price, -dish.rating), "eta": (eta, -dish.rating)}.get(
            f.sort_by, (-dish.rating, dish.price)
        )

    def restaurant_key(dishes: list[Dish]):
        best = dishes[0]
        return (-best.restaurant.rating, dish_key(best)) if f.sort_by == "rating" else dish_key(best)

    groups = [sorted(dishes, key=dish_key) for dishes in by_restaurant.values()]
    groups.sort(key=restaurant_key)

    # A cart holds one restaurant, so the one already in the cart comes first if it has the dish.
    in_cart = session.scalar(
        select(Dish.restaurant_id).join(CartItem).join(Cart).where(Cart.user_id == user.id).limit(1)
    )
    if in_cart in by_restaurant and f.sort_by == "rating":
        groups.sort(key=lambda dishes: dishes[0].restaurant_id != in_cart)

    results = []
    for dishes in groups[: f.limit]:
        r = dishes[0].restaurant
        if len(asked) > 1:  # show the best of each dish first
            best = [next((d for d in dishes if d.id in ids), None) for ids in asked_ids]
            dishes = list(dict.fromkeys([*filter(None, best), *dishes]))
        shown = [dish_out(user, d, travel[r.id]) for d in dishes[:DISHES_PER_RESTAURANT]]
        results.append(SearchHit(**restaurant_out(user, r).model_dump(), dishes=shown))

    if occasion and not results:
        other = search(session, user, replace(f, good_for=None))
        if other.results:
            other.notes.insert(
                0, f"Nothing here suits {occasion.replace('_', ' ')}, but these match the rest."
            )
        return other

    notes = []
    if f.max_price is None and user.budget:
        notes.append(f"Used the user's default budget of ₹{user.budget} as the maximum dish price.")
    if occasion and results:
        when = f"It is {moments.clock()} in India. " if f.good_for == "now" else ""
        notes.append(
            f"{when}These dishes suit: {occasion.replace('_', ' ')}. Offer different kinds of dishes."
        )
    if missing:
        notes.append(f"Nothing matched: {', '.join(missing)}. Tell the user.")
    if results and results[0].id == in_cart:
        notes.append(f"The cart already has food from {results[0].name}, so it is listed first.")
    if results and len(asked) > 1:
        notes.append(
            f"Each restaurant listed has all {len(asked)} dishes asked for. Add each one."
            if most == len(asked)
            else f"No open restaurant has all {len(asked)} dishes with these filters. These have {most}. "
            "Tell the user."
        )
    if not results:
        notes.append(
            "Nothing safe matched. Tell the user, and offer a change. "
            f"Cuisines open in {user.city}: {', '.join(_open_cuisines(session, user.city))}."
        )
    notes += unknown_allergen_notes(user, f.extra)

    return SearchOut(
        results=results,
        total_restaurants=len(groups),
        total_dishes=sum(len(g) for g in groups),
        applied={
            "query": f.query,
            "city": user.city,
            "cuisine": f.cuisine,
            "diet": f.extra.diet or user.diet,
            "veg_only": f.veg_only,
            "avoiding_allergens": sorted(set(user.allergens) | set(f.extra.allergens)),
            "max_price": max_price,
            "min_rating": f.min_rating,
            "max_eta_minutes": f.max_eta_minutes,
            "min_spice": f.min_spice,
            "max_spice": f.max_spice,
            "good_for": occasion,
            "sort_by": f.sort_by,
        },
        hidden_for_safety=dict(hidden),
        notes=notes,
    )


def count_safe(session: Session, city: str, diet: str, allergens: list[str]) -> SafeCountOut:
    """How many dishes at open restaurants suit this profile. Uses the same check as ordering."""
    someone = User(diet=diet, allergens=allergens)
    stmt = select(Dish).join(Dish.restaurant).where(Restaurant.city == city, Restaurant.is_open.is_(True))
    dishes = list(session.scalars(stmt))
    return SafeCountOut(safe=sum(check_dish(someone, d) is None for d in dishes), total=len(dishes))


def get_menu(session: Session, user: User, restaurant_id: str) -> MenuOut:
    restaurant = session.get(Restaurant, restaurant_id.strip().upper())
    if not restaurant:
        raise TwiggyError("RESTAURANT_NOT_FOUND", f"There is no restaurant with id {restaurant_id}.", 404)
    dishes = session.scalars(select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id))
    travel = travel_for(user, restaurant)[1]
    return MenuOut(
        restaurant=restaurant_out(user, restaurant),
        dishes=[dish_out(user, d, travel) for d in dishes],
    )
