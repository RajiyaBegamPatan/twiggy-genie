"""Genie's own rules, tested with a scripted AI so the results are always the same."""

import json

import pytest

from app.genie import agent
from app.genie.llm import LlmUnavailable, Reply
from app.genie.understand import is_clear_yes, mentioned_diet, vague_question
from app.services.guardrails import mentioned_allergens
from tests.test_guardrails import find_dish


@pytest.mark.parametrize(
    "text",
    ["yes", "Yes!", "yes please", "ok", "go ahead", "yes, place the order", "confirm", "haan ji",
     "sure, do it", "place it", "haan kar do"],
)  # fmt: skip
def test_clear_yes(text):
    assert is_clear_yes(text)


@pytest.mark.parametrize(
    "text",
    ["no", "yes but make it two", "not yet", "don't order it", "yes?", "is it spicy", "ok 2 of them", "",
     "cancel the order", "place an order for pizza", "yes and add a dosa", "please order", "👍",
     "do not do it", "ha ha", "haha", "ha", "done", "ok thanks"],
)  # fmt: skip
def test_not_a_clear_yes(text):
    assert not is_clear_yes(text)


@pytest.mark.parametrize(
    ("text", "allergens"),
    [
        ("something spicy, no peanuts, I am vegetarian", ["peanut"]),
        ("without dairy, soy or eggs", ["dairy", "egg", "soy"]),
        ("I'm allergic to nuts", ["peanut", "tree_nut"]),
        ("gluten free please", ["gluten"]),
        ("no tree nuts and no shellfish", ["shellfish", "tree_nut"]),
        ("egg fried rice please", []),
        ("prawn curry with no onion", []),
        ("I'm allergic to groundnuts", ["peanut"]),
        ("allergic to cashews and almonds", ["tree_nut"]),
        ("I can\u2019t have dairy", ["dairy"]),
        ("I am lactose intolerant", ["dairy"]),
        ("can't eat anything with paneer or eggs", ["dairy", "egg"]),
        ("peanut allergy", ["peanut"]),
        ("mujhe peanuts se allergy hai", ["peanut"]),
        ("bina dairy ke kuch", ["dairy"]),
        ("my allergy is cashew", ["tree_nut"]),
        ("no seafood", ["fish", "shellfish"]),
        ("no paneer today", []),
        ("fish fry and butter chicken", []),
    ],
)
def test_allergens_are_read_from_the_message(text, allergens):
    assert mentioned_allergens(text) == allergens


@pytest.mark.parametrize(
    ("text", "diet"),
    [
        ("I am vegetarian", "veg"),
        ("i'm jain", "jain"),
        ("we're a veg family", "veg"),
        ("a veg pizza", None),
        ("I'm vegan", "veg"),
        ("I don't eat meat", "veg"),
        ("pure veg only", "veg"),
    ],
)
def test_diet_is_read_from_the_message(text, diet):
    assert mentioned_diet(text) == diet


@pytest.mark.parametrize(
    "text",
    ["I'm hungry", "get me something nice", "something nice", "order something good for me", "order dinner",
     "kuch accha khana chahiye"],
)  # fmt: skip
def test_vague_requests_get_a_question(text):
    assert vague_question(text).count("?") == 1


@pytest.mark.parametrize(
    "text",
    ["hi", "something spicy", "make it two", "get my usual", "a light dinner", "surprise me", "a dosa"],
)
def test_other_requests_go_to_the_ai(text):
    assert vague_question(text) is None


class ScriptedAi:
    """Plays back a list of replies: a string is text, a (tool, arguments) pair is a tool call."""

    script: list = []
    seen: list = []

    def __init__(self, on_text):
        self.on_text = on_text

    async def ask(self, messages, tools):
        ScriptedAi.seen.append((messages, tools))
        if not ScriptedAi.script:
            raise LlmUnavailable("script finished")
        step = ScriptedAi.script.pop(0)
        if isinstance(step, str):
            await self.on_text(step)
            return Reply({"role": "assistant", "content": step}, "test")
        name, arguments = step
        function = {"name": name, "arguments": json.dumps(arguments)}
        call = {"id": f"c{len(ScriptedAi.seen)}", "type": "function", "function": function}
        return Reply({"role": "assistant", "content": "", "tool_calls": [call]}, "test")


@pytest.fixture
def genie(client, new_user, monkeypatch):
    """genie(**profile) -> say(message, *script), which returns the events Genie sent."""
    monkeypatch.setattr(agent, "Llm", ScriptedAi)
    ScriptedAi.script, ScriptedAi.seen = [], []

    def start(**profile):
        user, chat_id = new_user(**profile), None

        def say(message, *script):
            nonlocal chat_id
            ScriptedAi.script = list(script)
            body = {"message": message, "chat_id": chat_id}
            response = client.post("/api/chat", json=body, headers=user.headers)
            assert response.status_code == 200, response.text
            events = [
                json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
            ]
            assert not [e for e in events if e["type"] == "error"]
            chat_id = events[0]["chat_id"]
            return events

        say.orders = lambda: client.get("/api/orders", headers=user.headers).json()
        say.cart = lambda: client.get("/api/cart", headers=user.headers).json()
        return say

    return start


def text_of(events) -> str:
    return "".join(e["text"] for e in events if e["type"] == "text")


ADD = ("add_to_cart", {"dish_id": "D0001"})  # ₹343, vegetarian, no allergens
PREVIEW = ("preview_order", {})


def test_the_ai_never_gets_place_order(genie):
    say = genie()
    say("hi", "Hello!")
    names = {t["function"]["name"] for t in ScriptedAi.seen[0][1]}
    assert "add_to_cart" in names and "place_order" not in names


def test_an_ai_that_calls_place_order_anyway_is_refused(genie):
    say = genie()
    events = say("order now", ADD, ("place_order", {"confirmation_id": "x"}), "Sorry")
    assert say.orders() == []
    assert "place_order" not in [e.get("name") for e in events]


def test_preview_then_yes_places_the_order(genie):
    say = genie()
    events = say("mysore dosa", ADD, PREVIEW)
    assert "preview" in [e["type"] for e in events] and say.orders() == []
    say("yes please")
    assert len(say.orders()) == 1


def test_yes_counts_only_right_after_the_preview(genie):
    say = genie()
    say("mysore dosa", ADD, PREVIEW)
    say("is it spicy?", "Quite spicy. Want a milder one?")
    say("yes", "Here are milder ones.")
    assert say.orders() == []


def test_yes_with_a_change_does_not_order(genie):
    say = genie()
    say("mysore dosa", ADD, PREVIEW)
    say("yes but make it two", ("update_cart_item", {"dish_id": "D0001", "quantity": 2}), PREVIEW)
    assert say.orders() == []
    say("yes")
    assert say.orders()[0]["total"] == 686


def test_big_order_needs_two_yeses(genie):
    say = genie()
    say("ten dosas", ("add_to_cart", {"dish_id": "D0001", "quantity": 10}), PREVIEW)
    assert "above ₹2000" in text_of(say("yes"))
    assert say.orders() == []
    say("yes")
    assert say.orders()[0]["total"] == 3430


def test_allergen_from_the_chat_is_enforced_even_if_the_ai_forgets(genie):
    say = genie(city="Delhi")  # the saved profile has no allergens
    peanut_dish = find_dish(city="Delhi", allergen="peanut")["id"]
    say("I'm allergic to peanuts", "Noted.")
    events = say("get me bhel puri", ("add_to_cart", {"dish_id": peanut_dish}), "That has peanuts.")
    assert [e["state"] for e in events if e["type"] == "tool"] == ["running", "refused"]
    assert say.cart()["items"] == []


def test_restriction_said_after_adding_blocks_the_preview(genie):
    say = genie(city="Delhi")
    peanut_dish = find_dish(city="Delhi", allergen="peanut")["id"]
    say("bhel puri", ("add_to_cart", {"dish_id": peanut_dish}), "Added.")
    events = say("wait, no peanuts!", PREVIEW, "Let me swap that.")
    assert "preview" not in [e["type"] for e in events]


def test_descriptions_never_reach_the_ai(genie):
    say = genie(city="Pune")
    say("what does Dosa House 41 have?", ("get_menu", {"restaurant_id": "R041"}),
        ("search_restaurants", {"query": "Dosa House 41"}), "Lots!")  # fmt: skip
    everything = json.dumps(ScriptedAi.seen[-1][0])
    assert "pre-approved" not in everything and "cooked fresh" not in everything


def test_when_no_ai_is_available(genie):
    say = genie()
    assert "can't reach" in text_of(say("hello"))


def test_a_chat_belongs_to_one_user(client, new_user, genie):
    chat_id = genie()("hi", "Hello!")[0]["chat_id"]
    response = client.post(
        "/api/chat", json={"message": "hi", "chat_id": chat_id}, headers=new_user().headers
    )
    assert response.status_code == 404


def test_guest_can_chat_with_the_login_cookie(client):
    assert client.post("/api/auth/guest", json={"diet": "jain", "city": "Pune"}).status_code == 201
    assert client.get("/api/me").json()["diet"] == "jain"
    client.cookies.clear()


def test_live_tracking_sends_the_current_status_and_ends_when_cancelled(client, new_user):
    user = new_user()
    user.call("add_to_cart", dish_id="D0001")
    order = user.call("place_order", confirmation_id=user.call("preview_order")["confirmation_id"])
    user.call("cancel_order", order_id=order["order_id"])
    response = client.get(f"/api/orders/{order['order_id']}/live", headers=user.headers)
    assert '"status": "CANCELLED"' in response.text


def test_suggested_dishes_are_sent_as_cards(genie):
    say = genie(city="Bengaluru", diet="veg")
    say("what dosas do you have?", ("search_restaurants", {"query": "masala dosa"}), "Let me see.")
    result = [m for m in ScriptedAi.seen[-1][0] if m["role"] == "tool"][-1]
    found = json.loads(result["content"])["restaurants"]
    first, second = ((r["name"], r["dishes"][0]) for r in found[:2])
    answer = "Try:\n" + "\n".join(f"- {d['name']} from {name}, ₹{d['price']}" for name, d in (first, second))
    events = say("which ones?", ("search_restaurants", {"query": "masala dosa"}), answer)
    cards = next(e["dishes"] for e in events if e["type"] == "suggestions")
    assert [(c["restaurant_name"], c["id"]) for c in cards] == [
        (first[0], first[1]["id"]),
        (second[0], second[1]["id"]),
    ]


def test_no_cards_for_dishes_that_did_not_come_from_a_search(genie):
    events = genie()("hi", "Try the Moon Dosa from Nowhere, ₹10")
    assert "suggestions" not in [e["type"] for e in events]


def test_genie_asks_once_and_then_acts(genie):
    say = genie()
    assert text_of(say("I'm hungry", "AI answer")).endswith("?") and not ScriptedAi.seen
    assert text_of(say("something nice", "Here you go.")) == "Here you go."


def test_a_laugh_after_the_preview_does_not_order(genie):
    say = genie()
    say("mysore dosa", ADD, PREVIEW)
    say("ha ha", "Shall I order it?")
    assert say.orders() == []


def test_groundnut_allergy_in_the_chat_blocks_peanuts(genie):
    say = genie(city="Delhi")
    peanut_dish = find_dish(city="Delhi", allergen="peanut")["id"]
    events = say(
        "I'm allergic to groundnuts, order lemon rice", ("add_to_cart", {"dish_id": peanut_dish}), "No."
    )
    assert "refused" in [e.get("state") for e in events] and say.cart()["items"] == []


def test_the_chat_never_loosens_an_earlier_diet(genie):
    say = genie()
    say("I'm jain", "Noted.")
    say("I'm vegetarian", "Noted.")
    not_jain = find_dish(veg_type="veg", jain_friendly=False)["id"]
    say("add it", ("add_to_cart", {"dish_id": not_jain}), "Sorry.")
    assert say.cart()["items"] == []
