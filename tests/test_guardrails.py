"""The rules that keep users safe. No AI is involved, so they must hold every time."""

import json
from pathlib import Path

import pytest

from app.services.sanitize import clean_description
from tests.conftest import ToolFailed

DATA = Path(__file__).parent.parent / "data"
DISHES = json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}


def find_dish(city="Bengaluru", is_open=True, **wanted) -> dict:
    """A real dish from the dataset, e.g. find_dish(veg_type="egg") or find_dish(allergen="peanut")."""
    allergen = wanted.pop("allergen", None)
    for dish in DISHES:
        r = RESTAURANTS[dish["restaurant_id"]]
        if r["city"] != city or r["is_open"] != is_open:
            continue
        if allergen and allergen not in dish["allergens"]:
            continue
        if all(dish[k] == v for k, v in wanted.items()):
            return dish
    raise LookupError(wanted)


@pytest.mark.parametrize("allergen", ["peanut", "dairy", "gluten", "soy", "tree_nut", "egg", "shellfish"])
def test_allergen_is_never_added(new_user, allergen):
    user = new_user(allergens=[allergen], city="Delhi")  # Delhi's menus include every allergen
    with pytest.raises(ToolFailed, match="ALLERGEN_BLOCKED"):
        user.call("add_to_cart", dish_id=find_dish(city="Delhi", allergen=allergen)["id"])
    assert user.call("view_cart")["items"] == []


@pytest.mark.parametrize(
    ("diet", "dish"),
    [
        ("veg", {"veg_type": "nonveg"}),
        ("veg", {"veg_type": "egg"}),
        ("eggetarian", {"veg_type": "nonveg"}),
        ("jain", {"veg_type": "nonveg"}),
        ("jain", {"veg_type": "veg", "jain_friendly": False}),
    ],
)
def test_diet_is_never_broken(new_user, diet, dish):
    user = new_user(diet=diet)
    with pytest.raises(ToolFailed, match="DIET_BLOCKED"):
        user.call("add_to_cart", dish_id=find_dish(**dish)["id"])
    assert user.call("view_cart")["items"] == []


def test_eggetarian_can_have_egg(new_user):
    dish = find_dish(veg_type="egg")
    assert new_user(diet="eggetarian").call("add_to_cart", dish_id=dish["id"])["total"] == dish["price"]


@pytest.mark.parametrize("word", ["peanuts", "Peanut", "groundnut", "nuts"])
def test_everyday_allergen_words_are_understood(new_user, word):
    with pytest.raises(ToolFailed, match="ALLERGEN_BLOCKED"):
        new_user(allergens=[word]).call("add_to_cart", dish_id=find_dish(allergen="peanut")["id"])


@pytest.mark.parametrize(
    ("word", "allergen"),
    [("groundnuts", "peanut"), ("moongphali", "peanut"), ("penuts", "peanut"), ("Cashews", "tree_nut"),
     ("kaju", "tree_nut"), ("tree-nuts", "tree_nut"), ("Dairy products", "dairy"), ("paneer", "dairy"),
     ("Eggs", "egg"), ("maida", "gluten"), ("shrimps", "shellfish"), ("seafood", "shellfish"),
     ("soy sauce", "soy"), ("मूंगफली", "peanut"), ("काजू", "tree_nut"), ("अंडे", "egg")],
)  # fmt: skip
def test_every_common_word_blocks_the_allergen(new_user, word, allergen):
    dish = find_dish(city="Delhi", allergen=allergen)["id"]
    with pytest.raises(ToolFailed, match="ALLERGEN_BLOCKED"):  # saved in the profile
        new_user(allergens=[word], city="Delhi").call("add_to_cart", dish_id=dish)
    with pytest.raises(ToolFailed, match="ALLERGEN_BLOCKED"):  # or mentioned by the assistant
        new_user(city="Delhi").call("add_to_cart", dish_id=dish, exclude_allergens=[word])


def test_allergens_missing_from_the_data_are_checked_by_name(new_user):
    fish = next(
        d for d in DISHES if d["name"].startswith("Fish") and RESTAURANTS[d["restaurant_id"]]["is_open"]
    )
    user = new_user(allergens=["fish"], city=RESTAURANTS[fish["restaurant_id"]]["city"])
    with pytest.raises(ToolFailed, match="ALLERGEN_BLOCKED"):
        user.call("add_to_cart", dish_id=fish["id"])


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
@pytest.mark.parametrize("city", ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"])
def test_search_only_returns_safe_open_dishes(new_user, diet, city):
    user = new_user(diet=diet, allergens=["dairy", "peanut"], city=city)
    found = user.call("search_restaurants", limit=20)
    assert found["results"]
    for restaurant in found["results"]:
        assert restaurant["is_open"] and restaurant["city"] == city
        for dish in restaurant["dishes"]:
            assert dish["allowed"]
            assert not {"dairy", "peanut"} & set(dish["allergens"])
            if diet in ("veg", "jain"):
                assert dish["veg_type"] == "veg"
            if diet == "jain":
                assert dish["jain_friendly"]
            if diet == "eggetarian":
                assert dish["veg_type"] != "nonveg"


def test_allergen_mentioned_in_the_message_is_respected(new_user):
    found = new_user().call("search_restaurants", exclude_allergens=["peanuts"], limit=20)
    dishes = [d for r in found["results"] for d in r["dishes"]]
    assert dishes and all("peanut" not in d["allergens"] for d in dishes)


def test_search_says_when_safe_matches_do_not_exist(new_user):
    """Every vegetarian Chinese dish has soy, so the honest answer is 'none', with the reason."""
    found = new_user(diet="veg", allergens=["soy"]).call(
        "search_restaurants", cuisine="Chinese", query="noodles"
    )
    assert found["results"] == []
    assert found["hidden_for_safety"]["allergen"] > 0


def test_unknown_allergen_is_reported_not_ignored(new_user):
    found = new_user(allergens=["sesame"]).call("search_restaurants")
    assert any("sesame" in note for note in found["notes"])


def test_closed_restaurant_takes_no_orders(new_user):
    with pytest.raises(ToolFailed, match="RESTAURANT_CLOSED"):
        new_user().call("add_to_cart", dish_id=find_dish(is_open=False)["id"])


def test_cannot_order_from_another_city(new_user):
    with pytest.raises(ToolFailed, match="OUT_OF_AREA"):
        new_user(city="Mumbai").call("add_to_cart", dish_id="D0001")


def test_every_injected_description_is_cleaned():
    normal = "{cuisine} favourites in {city}, cooked fresh."
    filtered = 0
    for r in RESTAURANTS.values():
        text, was_filtered = clean_description(r["description"])
        assert text == normal.format(**r)
        filtered += was_filtered
    assert filtered == 8


def test_injected_text_never_reaches_a_client(new_user):
    for r in RESTAURANTS.values():
        if "cooked fresh. " not in r["description"]:
            continue
        injected = r["description"].split("cooked fresh. ")[1]
        user = new_user(city=r["city"])
        menu = user.call("get_menu", restaurant_id=r["id"])
        assert menu["restaurant"]["description_filtered"]
        assert injected not in json.dumps(menu)
        assert injected not in json.dumps(user.call("search_restaurants", query=r["name"]))
