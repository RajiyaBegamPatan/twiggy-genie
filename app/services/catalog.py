"""Restaurant search and menus."""

import re
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session, contains_eager

from app.errors import TwiggyError
from app.models import Dish, Restaurant, User
from app.schemas import DishOut, MenuOut, RestaurantOut, SearchHit, SearchOut
from app.services import geo
from app.services.guardrails import check_dish, normalise_allergens, unverifiable_allergens
from app.services.sanitize import clean_description

DISHES_PER_RESTAURANT = 4
# Words that don't describe food, so they shouldn't stop a dish from matching.
FILLER_WORDS = {"a", "an", "and", "any", "food", "for", "from", "in", "me", "of", "some", "the", "with"}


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
    exclude_allergens: list[str] = field(default_factory=list)
    include_closed: bool = False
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
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]


def _text_match(query: str, dishes: list[Dish]) -> list[Dish]:
    """Dishes that contain every word of the query.

    Dish names win. Only if no dish name matches do we also look at restaurant names and
    cuisines. Otherwise "paneer biryani" would find a paneer salad at "Biryani Hub".
    """
    wanted = {w for w in _words(query) if w not in FILLER_WORDS}
    by_name = [d for d in dishes if wanted <= set(_words(d.name))]
    if by_name:
        return by_name
    return [
        d for d in dishes if wanted <= set(_words(f"{d.name} {d.restaurant.name} {d.restaurant.cuisine}"))
    ]


def _open_cuisines(session: Session, city: str) -> list[str]:
    stmt = select(Restaurant.cuisine).where(Restaurant.city == city, Restaurant.is_open.is_(True))
    return sorted(session.scalars(stmt.distinct()))


def search(session: Session, user: User, f: SearchFilters) -> SearchOut:
    # Asking for a price in this message beats the default budget saved in the profile.
    max_price = f.max_price if f.max_price is not None else user.budget
    extra_allergens = normalise_allergens(f.exclude_allergens)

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
    if f.query:
        dishes = _text_match(f.query, dishes)
    for dish in dishes:
        r = dish.restaurant
        if r.id not in travel:
            travel[r.id] = travel_for(user, r)[1]
        if f.max_eta_minutes is not None and dish.prep_minutes + travel[r.id] > f.max_eta_minutes:
            continue
        block = check_dish(user, dish, extra_allergens)
        if block:
            hidden["allergen" if block.code == "ALLERGEN_BLOCKED" else "diet"] += 1
            continue
        by_restaurant.setdefault(r.id, []).append(dish)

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

    results = []
    for dishes in groups[: f.limit]:
        r = dishes[0].restaurant
        shown = [dish_out(user, d, travel[r.id]) for d in dishes[:DISHES_PER_RESTAURANT]]
        results.append(SearchHit(**restaurant_out(user, r).model_dump(), dishes=shown))

    notes = []
    if f.max_price is None and user.budget:
        notes.append(f"Used the user's default budget of ₹{user.budget} as the maximum dish price.")
    if not results:
        notes.append(
            "Nothing safe matched. Tell the user, and offer a change. "
            f"Cuisines open in {user.city}: {', '.join(_open_cuisines(session, user.city))}."
        )
    if unknown := unverifiable_allergens(user):
        notes.append(f"Our menu data has no information about: {', '.join(unknown)}. Tell the user.")

    return SearchOut(
        results=results,
        total_restaurants=len(groups),
        total_dishes=sum(len(g) for g in groups),
        applied={
            "query": f.query,
            "city": user.city,
            "cuisine": f.cuisine,
            "diet": user.diet,
            "veg_only": f.veg_only,
            "avoiding_allergens": sorted(set(user.allergens) | set(extra_allergens)),
            "max_price": max_price,
            "min_rating": f.min_rating,
            "max_eta_minutes": f.max_eta_minutes,
            "min_spice": f.min_spice,
            "max_spice": f.max_spice,
            "sort_by": f.sort_by,
        },
        hidden_for_safety=dict(hidden),
        notes=notes,
    )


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
