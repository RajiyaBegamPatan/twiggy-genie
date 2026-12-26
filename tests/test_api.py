"""Accounts, isolation between users, search filters and the MCP contract."""

import json
from datetime import datetime

import pytest

from app.services import moments
from tests.conftest import ToolFailed

REQUIRED_TOOLS = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
}  # fmt: skip


def signup(client, email, **extra):
    data = {"email": email, "password": "correct horse", "name": "Test", "address": "12 MG Road", **extra}
    return client.post("/api/auth/signup", json=data)


def test_sign_up_log_in_and_log_out(client):
    assert signup(client, "asha@example.com", diet="non-veg", city="bangalore").status_code == 201
    me = client.get("/api/me").json()
    assert (me["diet"], me["city"]) == ("nonveg", "Bengaluru")
    assert signup(client, "ASHA@example.com").json()["error"]["code"] == "EMAIL_TAKEN"

    client.post("/api/auth/logout")
    assert client.get("/api/me").status_code == 401
    wrong = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "wrong"})
    assert wrong.status_code == 401
    right = client.post("/api/auth/login", json={"email": "asha@example.com", "password": "correct horse"})
    assert right.status_code == 200 and client.get("/api/me").status_code == 200
    client.cookies.clear()


def test_login_cookie_is_protected(client):
    cookie = signup(client, "cookie@example.com").headers["set-cookie"].lower()
    client.cookies.clear()
    assert "httponly" in cookie and "samesite=lax" in cookie


@pytest.mark.parametrize("bad", [{"diet": "keto"}, {"city": "Paris"}, {"budget": -5}])
def test_bad_profiles_are_rejected(client, bad):
    assert client.post("/api/eval/token", json=bad).status_code == 422


def test_eval_users_cannot_log_in(client):
    for password in ("", "password"):
        body = {"email": "eval-x@eval.invalid", "password": password}
        assert client.post("/api/auth/login", json=body).status_code == 401


@pytest.mark.parametrize("header", [None, "Bearer wrong", "Bearer ", "Basic abc"])
def test_mcp_needs_a_valid_token(client, header):
    headers = {"Authorization": header} if header else {}
    response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers)
    assert response.status_code == 401 and "www-authenticate" in response.headers


def test_users_cannot_see_each_other(new_user, client):
    alice, bob = new_user(), new_user()
    alice.call("add_to_cart", dish_id="D0001")
    assert bob.call("view_cart")["items"] == []
    order = alice.call("place_order", confirmation_id=alice.call("preview_order")["confirmation_id"])
    for tool in ("track_order", "cancel_order"):
        with pytest.raises(ToolFailed, match="ORDER_NOT_FOUND"):
            bob.call(tool, order_id=order["order_id"])
    assert client.get(f"/api/orders/{order['order_id']}", headers=bob.headers).status_code == 404


def test_tools_have_the_required_names_and_schemas(new_user):
    tools = {tool["name"]: tool for tool in new_user().rpc("tools/list")["tools"]}
    assert REQUIRED_TOOLS <= set(tools)
    for tool in tools.values():
        assert tool["description"] and tool["inputSchema"]["type"] == "object"
        assert tool["outputSchema"]["type"] == "object"
    assert "confirmation_id" in tools["place_order"]["inputSchema"]["required"]


def test_search_filters(new_user):
    user = new_user()
    found = user.call(
        "search_restaurants", max_price=300, min_spice=3, max_eta_minutes=35, min_rating=4, limit=20
    )
    assert found["results"]
    for restaurant in found["results"]:
        assert restaurant["rating"] >= 4
        for dish in restaurant["dishes"]:
            assert dish["price"] <= 300 and dish["spice_level"] >= 3 and dish["eta_minutes"] <= 35
            assert dish["eta_minutes"] == dish["prep_minutes"] + restaurant["travel_minutes"]


def test_search_understands_plurals_and_filler_words(new_user):
    found = new_user(city="Chennai").call("search_restaurants", query="some Paneer Biryanis")
    names = [d["name"] for r in found["results"] for d in r["dishes"]]
    assert names and all("Paneer Biryani" in name for name in names)


def test_search_says_what_the_city_has_when_a_dish_is_missing(new_user):
    """No open restaurant in Pune sells biryani, although a sample request asks for it."""
    found = new_user(city="Pune").call("search_restaurants", query="paneer biryani")
    assert found["results"] == [] and found["hidden_for_safety"] == {}
    assert any("Cuisines open in Pune" in note and "Biryani" not in note for note in found["notes"])


def test_menu_shows_all_dishes_and_marks_blocked_ones(new_user):
    menu = new_user(diet="veg").call("get_menu", restaurant_id="R001")
    assert len(menu["dishes"]) == 25
    assert all(d["allowed"] == (d["veg_type"] == "veg") for d in menu["dishes"])


def test_unknown_ids(new_user):
    user = new_user()
    with pytest.raises(ToolFailed, match="RESTAURANT_NOT_FOUND"):
        user.call("get_menu", restaurant_id="R999")
    with pytest.raises(ToolFailed, match="DISH_NOT_FOUND"):
        user.call("add_to_cart", dish_id="D9999")


@pytest.mark.parametrize("quantity", [0, -1, 51])
def test_bad_quantities(new_user, quantity):
    with pytest.raises(ToolFailed):
        new_user().call("add_to_cart", dish_id="D0001", quantity=quantity)


@pytest.mark.parametrize("query", ["paneer dish", "any paneer dishes please"])
def test_search_ignores_words_that_are_not_food(new_user, query):
    found = new_user(diet="veg", city="Pune").call("search_restaurants", query=query)
    assert found["total_dishes"] > 0
    assert all("Paneer" in d["name"] for r in found["results"] for d in r["dishes"])


@pytest.mark.parametrize(
    ("query", "avoiding"),
    [
        ("vegetarian dinner dairy free", ["dairy"]),
        ("vegan dinner", ["dairy", "egg"]),
        ("food without peanuts or soy", ["peanut", "soy"]),
    ],
)
def test_search_turns_restrictions_in_the_query_into_filters(new_user, query, avoiding):
    found = new_user(diet="nonveg", city="Pune").call("search_restaurants", query=query)
    dishes = [d for r in found["results"] for d in r["dishes"]]
    assert dishes and found["applied"]["avoiding_allergens"] == avoiding
    assert not any(set(d["allergens"]) & set(avoiding) for d in dishes)
    if "veg" in query:
        assert {d["veg_type"] for d in dishes} == {"veg"}


def test_jain_and_spicy_in_the_query_become_filters(new_user):
    found = new_user(diet="nonveg", city="Delhi").call("search_restaurants", query="spicy jain food")
    dishes = [d for r in found["results"] for d in r["dishes"]]
    assert dishes and all(d["jain_friendly"] and d["spice_level"] >= 3 for d in dishes)


def test_safe_count_goes_down_with_more_restrictions(client):
    def count(**profile):
        return client.post("/api/safe-count", json={"city": "Delhi", **profile}).json()

    everything = count(diet="nonveg")
    assert everything["safe"] == everything["total"] > 0
    assert everything["safe"] > count(diet="veg")["safe"] > count(diet="veg", allergens=["dairy"])["safe"] > 0


@pytest.mark.parametrize("query", ["butter chicken and jeera rice", "2 butter chicken jeera rice"])
def test_two_dishes_are_found_at_one_restaurant(new_user, query):
    results = new_user().call("search_restaurants", query=query)["results"]
    assert results
    for r in results:
        first, second = (d["name"] for d in r["dishes"][:2])
        assert first.startswith("Butter Chicken") and second.startswith("Jeera Rice")


def test_a_missing_second_dish_is_reported(new_user):
    found = new_user().call("search_restaurants", query="butter chicken and pizza")
    assert found["results"] and any("Nothing matched: pizza" in n for n in found["notes"])


@pytest.mark.parametrize(
    ("typed", "dish"),
    [
        ("chiken biriyani", "Chicken Biryani"),
        ("panner biryani", "Paneer Biryani"),
        ("veg manchuria", "Manchurian"),
    ],
)
def test_misspelled_dishes_are_found(new_user, typed, dish):
    found = [
        d["name"]
        for city in ("Mumbai", "Hyderabad", "Chennai", "Delhi")
        for r in new_user(city=city).call("search_restaurants", query=typed)["results"]
        for d in r["dishes"]
    ]
    assert found and all(dish in name for name in found)


def test_a_restaurant_called_biryani_is_not_a_biryani(new_user):
    results = new_user(city="Delhi").call("search_restaurants", query="chicken biryani")["results"]
    assert all("Biryani" in d["name"] for r in results for d in r["dishes"])


def test_wrong_passwords_are_slowed_down(client):
    signup(client, "guess@example.com")
    client.cookies.clear()

    def log_in(email, password):
        return client.post("/api/auth/login", json={"email": email, "password": password}).status_code

    assert [log_in("guess@example.com", "wrong") for _ in range(6)] == [401] * 5 + [429]
    assert log_in("guess@example.com", "correct horse") == 429  # even the right one has to wait
    signup(client, "other@example.com")
    assert log_in("other@example.com", "correct horse") == 200  # other people aren't affected
    client.cookies.clear()


@pytest.mark.parametrize(
    "query", ["popular vegetarian dishes", "recommended dishes", "Dosa Junction 7 recommended"]
)
def test_words_like_popular_are_not_dish_names(new_user, query):
    assert new_user().call("search_restaurants", query=query)["results"]


@pytest.mark.parametrize(
    ("utc", "meal"),
    [("02:00", "breakfast"), ("07:00", "lunch"), ("11:00", "snack"), ("14:30", "dinner"),
     ("17:29", "dinner"), ("17:30", "late_night"), ("20:00", "late_night"), ("23:29", "late_night"),
     ("23:30", "breakfast")],
)  # fmt: skip
def test_the_meal_goes_by_the_clock_in_india(utc, meal):
    assert moments.meal_at(datetime.fromisoformat(f"2026-12-26T{utc}+00:00")) == meal


@pytest.mark.parametrize("city", ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"])
def test_every_occasion_has_safe_dishes_in_every_city(new_user, city):
    user = new_user(city=city, diet="veg", allergens=["peanut"], budget=500)
    for occasion in moments.DISHES:
        found = user.call("search_restaurants", good_for=occasion)
        dishes = [d for r in found["results"] for d in r["dishes"]]
        assert dishes, occasion
        for dish in dishes:
            assert moments.suits(dish["name"], occasion) and dish["allowed"]
            assert "peanut" not in dish["allergens"] and dish["price"] <= 500


def test_occasions_only_name_real_dishes():
    names = {d["name"].split(" (")[0] for d in json.loads(open("data/dishes.json", encoding="utf8").read())}
    assert {name for dishes in moments.DISHES.values() for name in dishes} <= names


def test_good_for_now_says_the_time(new_user):
    found = new_user().call("search_restaurants", good_for="now")
    assert found["applied"]["good_for"] in moments.DISHES and "in India" in " ".join(found["notes"])


def test_other_dishes_are_shown_when_none_suit_the_occasion(new_user):
    user = new_user(city="Bengaluru")
    found = user.call("search_restaurants", query="gulab jamun", good_for="breakfast")
    assert "Gulab Jamun" in found["results"][0]["dishes"][0]["name"]
    assert "Nothing here suits breakfast" in found["notes"][0]


def test_a_guest_who_signs_up_keeps_the_cart_and_orders(client):
    client.post("/api/auth/guest", json={"diet": "veg", "city": "Bengaluru", "budget": 500})
    guest_cookie = client.cookies["twiggy_session"]
    client.post("/api/cart/items", json={"dish_id": "D0001"})
    preview = client.post("/api/orders/preview").json()
    order = client.post("/api/orders", json={"confirmation_id": preview["confirmation_id"]}).json()
    client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 2})

    response = signup(client, "guest-no-more@example.com", diet="veg", city="Bengaluru")
    assert response.status_code == 201 and response.json()["address"] == "12 MG Road"
    assert client.get("/api/cart").json()["items"][0]["quantity"] == 2
    assert client.get("/api/orders").json()[0]["order_id"] == order["order_id"]

    client.cookies.clear()  # the guest's old cookie stops working, and the password works
    assert client.get("/api/me", headers={"Authorization": f"Bearer {guest_cookie}"}).status_code == 401
    login = {"email": "guest-no-more@example.com", "password": "correct horse"}
    assert client.post("/api/auth/login", json=login).status_code == 200
    assert client.get("/api/cart").json()["items"][0]["quantity"] == 2


def test_signing_up_never_changes_an_existing_account(client):
    signup(client, "first@example.com")
    client.post("/api/cart/items", json={"dish_id": "D0001"})
    assert signup(client, "second@example.com").status_code == 201  # while logged in as the first
    assert client.get("/api/cart").json()["items"] == []
    client.cookies.clear()
    login = {"email": "first@example.com", "password": "correct horse"}
    assert client.post("/api/auth/login", json=login).status_code == 200
    assert len(client.get("/api/cart").json()["items"]) == 1


def test_a_guest_who_picks_a_taken_email_stays_a_guest(client):
    signup(client, "taken@example.com")
    client.cookies.clear()
    client.post("/api/auth/guest", json={"city": "Bengaluru"})
    client.post("/api/cart/items", json={"dish_id": "D0001"})
    assert signup(client, "taken@example.com").json()["error"]["code"] == "EMAIL_TAKEN"
    assert client.get("/api/me").json()["name"] == "Guest"
    assert len(client.get("/api/cart").json()["items"]) == 1
