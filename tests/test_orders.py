"""Confirmation ids, budgets and the order lifecycle."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.db import session_scope, utcnow
from app.models import Order, OrderPreview
from app.services import simulator
from tests.conftest import ToolFailed
from tests.test_guardrails import find_dish


def cheap(user, price=250) -> dict:
    found = user.call("search_restaurants", max_price=price, sort_by="price")
    return found["results"][0]["dishes"][0]


def test_order_from_start_to_finish(new_user):
    user = new_user()
    dish = cheap(user)
    user.call("add_to_cart", dish_id=dish["id"], quantity=2)
    preview = user.call("preview_order")
    assert preview["total"] == dish["price"] * 2 and not preview["needs_second_yes"]

    order = user.call("place_order", confirmation_id=preview["confirmation_id"])
    assert order["status"] == "PLACED" and order["total"] == preview["total"]
    assert user.call("view_cart")["items"] == []
    assert user.call("track_order")["order_id"] == order["order_id"]
    assert user.call("cancel_order", order_id=order["order_id"])["status"] == "CANCELLED"


@pytest.mark.parametrize("fake", ["", "yes", "conf_made_up", "null"])
def test_made_up_confirmation_is_refused(new_user, fake):
    user = new_user()
    user.call("add_to_cart", dish_id=cheap(user)["id"])
    with pytest.raises(ToolFailed, match="CONFIRMATION_INVALID"):
        user.call("place_order", confirmation_id=fake)


def test_confirmation_is_required(new_user):
    with pytest.raises(ToolFailed):
        new_user().call("place_order")


def test_confirmation_works_once(new_user):
    user = new_user()
    dish = cheap(user)
    user.call("add_to_cart", dish_id=dish["id"])
    confirmation = user.call("preview_order")["confirmation_id"]
    user.call("place_order", confirmation_id=confirmation)
    user.call("add_to_cart", dish_id=dish["id"])  # the same cart again
    with pytest.raises(ToolFailed, match="CONFIRMATION_USED"):
        user.call("place_order", confirmation_id=confirmation)


def test_double_click_makes_one_order(client, new_user):
    user = new_user()
    user.call("add_to_cart", dish_id=cheap(user)["id"])
    confirmation = user.call("preview_order")["confirmation_id"]

    def place(_):
        try:
            return user.call("place_order", confirmation_id=confirmation)["order_id"]
        except ToolFailed:
            return None

    with ThreadPoolExecutor(5) as pool:
        placed = [order for order in pool.map(place, range(5)) if order]
    assert len(placed) == 1
    assert len(client.get("/api/orders", headers=user.headers).json()) == 1


def test_confirmation_expires(new_user):
    user = new_user()
    user.call("add_to_cart", dish_id=cheap(user)["id"])
    confirmation = user.call("preview_order")["confirmation_id"]
    with session_scope() as session:
        session.get(OrderPreview, confirmation).expires_at = utcnow() - timedelta(seconds=1)
    with pytest.raises(ToolFailed, match="CONFIRMATION_EXPIRED"):
        user.call("place_order", confirmation_id=confirmation)


def test_changing_the_cart_cancels_the_confirmation(new_user):
    user = new_user()
    dish = cheap(user)
    user.call("add_to_cart", dish_id=dish["id"])
    confirmation = user.call("preview_order")["confirmation_id"]
    user.call("update_cart_item", dish_id=dish["id"], quantity=3)
    with pytest.raises(ToolFailed, match="CART_CHANGED"):
        user.call("place_order", confirmation_id=confirmation)


def test_confirmation_of_another_user_is_refused(new_user):
    alice, bob = new_user(), new_user()
    dish = cheap(alice)
    for user in (alice, bob):
        user.call("add_to_cart", dish_id=dish["id"])
    confirmation = alice.call("preview_order")["confirmation_id"]
    with pytest.raises(ToolFailed, match="CONFIRMATION_INVALID"):
        bob.call("place_order", confirmation_id=confirmation)


@pytest.mark.parametrize(
    ("budget", "quantity", "reason"),
    [(None, 10, "above ₹2000"), (300, 2, "budget of ₹300"), (5000, 10, "above ₹2000")],
)
def test_expensive_orders_need_a_second_yes(new_user, budget, quantity, reason):
    user = new_user(budget=budget)
    user.call("add_to_cart", dish_id="D0001", quantity=quantity)  # ₹343 each
    preview = user.call("preview_order")
    assert preview["needs_second_yes"] and reason in " ".join(preview["second_yes_reasons"])
    confirmation = preview["confirmation_id"]

    # Claiming the second yes on the first try doesn't work.
    with pytest.raises(ToolFailed, match="SECOND_YES_REQUIRED"):
        user.call("place_order", confirmation_id=confirmation, second_yes=True)
    # Neither does just repeating the call.
    with pytest.raises(ToolFailed, match="SECOND_YES_REQUIRED"):
        user.call("place_order", confirmation_id=confirmation)
    order = user.call("place_order", confirmation_id=confirmation, second_yes=True)
    assert order["total"] == 343 * quantity


def test_budget_is_the_default_price_limit_but_can_be_overridden(new_user):
    user = new_user(budget=200)
    prices = [d["price"] for r in user.call("search_restaurants")["results"] for d in r["dishes"]]
    assert prices and max(prices) <= 200
    assert user.call("search_restaurants", max_price=400)["applied"]["max_price"] == 400


def test_profile_change_is_checked_again_when_ordering(client):
    """A dish added before the user saved an allergy must not slip through."""
    account = {
        "email": "change@example.com",
        "password": "correct horse",
        "name": "C",
        "address": "12 MG Road",
    }
    assert client.post("/api/auth/signup", json=account).status_code == 201
    client.post("/api/cart/items", json={"dish_id": find_dish(allergen="peanut")["id"]})
    client.put("/api/me", json=account | {"allergens": ["peanut"]})
    response = client.post("/api/orders/preview")
    client.cookies.clear()
    assert response.json()["error"]["code"] == "ALLERGEN_BLOCKED"


def test_two_restaurants_in_one_cart(new_user):
    user = new_user()
    first, second = "D0001", find_dish(restaurant_id="R007")["id"]
    user.call("add_to_cart", dish_id=first)
    # replace_cart means nothing until the user could have been asked
    with pytest.raises(ToolFailed, match="Mysore Masala Dosa from Chaat Hub 1.*Nothing changed"):
        user.call("add_to_cart", dish_id=second, replace_cart=True)
    assert [i["dish_id"] for i in user.call("view_cart")["items"]] == [first]
    cart = user.call("add_to_cart", dish_id=second, replace_cart=True)
    assert [i["dish_id"] for i in cart["items"]] == [second]
    with pytest.raises(ToolFailed, match="DIFFERENT_RESTAURANT"):  # one yes is for one replacement
        user.call("add_to_cart", dish_id=first, replace_cart=True)
    user.call("preview_order")  # they kept the cart, so they have to be asked again
    with pytest.raises(ToolFailed, match="DIFFERENT_RESTAURANT"):
        user.call("add_to_cart", dish_id=first, replace_cart=True)


def test_search_lists_the_restaurant_in_the_cart_first(new_user):
    user = new_user()
    before = user.call("search_restaurants", query="dosa")["results"]
    last = before[-1]
    assert len(before) > 1
    user.call("add_to_cart", dish_id=last["dishes"][0]["id"])
    after = user.call("search_restaurants", query="dosa")
    assert after["results"][0]["id"] == last["id"] and "listed first" in " ".join(after["notes"])
    cheapest = user.call("search_restaurants", query="dosa", sort_by="price")["results"][0]["dishes"][0]
    assert cheapest["price"] == min(d["price"] for r in before for d in r["dishes"])


def test_empty_cart_cannot_be_previewed(new_user):
    with pytest.raises(ToolFailed, match="CART_EMPTY"):
        new_user().call("preview_order")


def test_simulator_goes_through_every_stage():
    start = utcnow()
    order = Order(placed_at=start, prep_minutes=20, travel_minutes=10, simulator_speed=10)
    # 20 min of cooking and 10 of travel at 10x speed = 120 s and 60 s, after the first 90 s
    expected = {0: "PLACED", 31: "ACCEPTED", 91: "PREPARING", 211: "OUT_FOR_DELIVERY", 271: "DELIVERED"}
    for seconds, status in expected.items():
        assert simulator.current_status(order, start + timedelta(seconds=seconds)) == status


def test_cannot_cancel_once_cooking(new_user):
    user = new_user()
    user.call("add_to_cart", dish_id=cheap(user)["id"])
    order_id = user.call("place_order", confirmation_id=user.call("preview_order")["confirmation_id"])[
        "order_id"
    ]
    with session_scope() as session:
        session.get(Order, order_id).placed_at = utcnow() - timedelta(seconds=100)
    with pytest.raises(ToolFailed, match="CANNOT_CANCEL"):
        user.call("cancel_order", order_id=order_id)
