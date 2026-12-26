"""The commerce REST API. Each endpoint is a thin wrapper around a service."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import SessionDep, UserDep
from app.schemas import (
    CartAddIn,
    CartOut,
    CartSetIn,
    MenuOut,
    OrderOut,
    PlaceOrderIn,
    PreviewOut,
    ProfileIn,
    SafeCountOut,
    SearchOut,
    SortBy,
)
from app.services import cart, catalog, orders

router = APIRouter(prefix="/api")


@router.get("/restaurants")
def search_restaurants(
    user: UserDep,
    session: SessionDep,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: Annotated[int | None, Query(gt=0)] = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    max_eta_minutes: Annotated[int | None, Query(gt=0)] = None,
    min_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    max_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    include_closed: bool = False,
    sort_by: SortBy = "rating",
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
) -> SearchOut:
    filters = catalog.SearchFilters(
        query=query,
        cuisine=cuisine,
        veg_only=veg_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        max_spice=max_spice,
        include_closed=include_closed,
        sort_by=sort_by,
        limit=limit,
    )
    return catalog.search(session, user, filters)


@router.post("/safe-count")
def safe_count(profile: ProfileIn, session: SessionDep) -> SafeCountOut:
    """For the first screen, before there is a user."""
    return catalog.count_safe(session, profile.city, profile.diet, profile.allergens)


@router.get("/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str, user: UserDep, session: SessionDep) -> MenuOut:
    return catalog.get_menu(session, user, restaurant_id)


@router.get("/cart")
def view_cart(user: UserDep, session: SessionDep) -> CartOut:
    return cart.view_cart(session, user)


@router.post("/cart/items")
def add_to_cart(data: CartAddIn, user: UserDep, session: SessionDep) -> CartOut:
    return cart.add_to_cart(session, user, data.dish_id, data.quantity, data.replace_cart)


@router.put("/cart/items/{dish_id}")
def set_quantity(dish_id: str, data: CartSetIn, user: UserDep, session: SessionDep) -> CartOut:
    return cart.set_quantity(session, user, dish_id, data.quantity)


@router.delete("/cart")
def clear_cart(user: UserDep, session: SessionDep) -> CartOut:
    return cart.clear_cart(session, user)


@router.post("/orders/preview")
def preview_order(user: UserDep, session: SessionDep) -> PreviewOut:
    return orders.preview_order(session, user)


@router.post("/orders", status_code=201)
def place_order(data: PlaceOrderIn, user: UserDep, session: SessionDep) -> OrderOut:
    return orders.place_order(session, user, data.confirmation_id, data.second_yes)


@router.get("/orders")
def list_orders(user: UserDep, session: SessionDep) -> list[OrderOut]:
    return orders.list_orders(session, user)


@router.get("/orders/{order_id}")
def track_order(order_id: str, user: UserDep, session: SessionDep) -> OrderOut:
    return orders.track_order(session, user, order_id)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: str, user: UserDep, session: SessionDep) -> OrderOut:
    return orders.cancel_order(session, user, order_id)
