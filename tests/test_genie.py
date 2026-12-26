"""Genie's own rules, tested with a scripted AI so the results are always the same."""

import asyncio
import json

import httpx2
import pytest

from app.config import Settings
from app.genie import agent, llm
from app.genie.llm import LlmUnavailable, Reply
from app.genie.understand import (
    claims_an_order,
    is_almost_yes,
    is_change_only,
    is_clear_no,
    is_clear_yes,
    is_vague,
    language,
    mentioned_diet,
    wants_suggestion,
    wants_to_replace,
)
from app.services.guardrails import mentioned_allergens
from tests.test_guardrails import find_dish


@pytest.mark.parametrize(
    "text",
    ["yes", "Yes!", "yes please", "ok", "go ahead", "yes, place the order", "confirm", "haan ji",
     "sure, do it", "place it", "haan kar do", "haan bhai order kar do", "kar do", "bilkul", "theek hai",
     "haan ji mangwa do", "yes do it", "हाँ", "हां कर दो", "जी हाँ", "ठीक है", "हाँ ऑर्डर कर दो", "यस"],
)  # fmt: skip
def test_clear_yes(text):
    assert is_clear_yes(text)


@pytest.mark.parametrize(
    "text",
    ["no", "yes but make it two", "not yet", "don't order it", "yes?", "is it spicy", "ok 2 of them", "",
     "cancel the order", "place an order for pizza", "yes and add a dosa", "please order", "👍",
     "do not do it", "ha ha", "haha", "ha", "done", "ok thanks",
     "haan do", "haan do kar do", "theek hai do", "nahi", "ji nahi", "mat karo", "rehne do", "cancel kar do",
     "haan lekin teekha kam", "accha", "नहीं", "हाँ दो", "हाँ लेकिन कम तीखा", "yes लेकिन दो", "yes ఒకటి",
     "मत करो", "रहने दो"],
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
        ("anda nahi khati", ["egg"]),
        ("doodh wali cheez nahi chahiye", ["dairy"]),
        ("dairy se problem hai", ["dairy"]),
        ("mujhe kaju aur badam se allergy hai", ["tree_nut"]),
        ("dosa mein peanuts na ho", ["peanut"]),
        ("मुझे मूंगफली से एलर्जी है", ["peanut"]),
        ("मूँगफली मत डालना", ["peanut"]),
        ("बिना दूध के कुछ", ["dairy"]),
        ("अंडा नहीं खाता", ["egg"]),
        ("काजू और झींगा से एलर्जी", ["shellfish", "tree_nut"]),
        ("मसाला डोसा चाहिए", []),
        ("paneer wali dish chahiye", []),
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
        ("main shakahari hoon", "veg"),
        ("hum jain hain", "jain"),
        ("non veg nahi khata", "veg"),
        ("sirf veg khati hoon", "veg"),
        ("मैं शाकाहारी हूँ", "veg"),
        ("हम जैन हैं", "jain"),
        ("main non veg khata hoon", None),
        ("non veg hoon", None),
        ("veg biryani chahiye", None),
    ],
)
def test_diet_is_read_from_the_message(text, diet):
    assert mentioned_diet(text) == diet


@pytest.mark.parametrize(
    "text",
    ["I'm hungry", "get me something nice", "something nice", "order something good for me", "order dinner",
     "kuch accha khana chahiye", "bhook lagi hai", "kya khau aaj", "मुझे भूख लगी है", "कुछ अच्छा खाना है"],
)  # fmt: skip
def test_vague_requests_get_a_question(text):
    assert is_vague(text)


@pytest.mark.parametrize(
    "text",
    ["hi", "something spicy", "make it two", "get my usual", "a light dinner", "surprise me", "a dosa",
     "kuch teekha", "कुछ तीखा"],
)  # fmt: skip
def test_other_requests_go_to_the_ai(text):
    assert not is_vague(text)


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
    assert "nothing is ordered yet" in text_of(say("ha ha"))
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


def test_language_follows_the_person():
    assert language("kuch teekha chahiye") == "hinglish"
    assert language("कुछ तीखा") == "hinglish"
    assert language("I want something spicy", "hinglish") == "en"
    # Short answers and the page's own buttons keep the language we were using.
    for text in (
        "yes",
        "masala dosa",
        "Preview my order",
        "Order the Masala Dosa from Sweet Corner 85, ₹272",
    ):
        assert language(text, "hinglish") == "hinglish" and language(text) == "en"


def test_a_whole_order_in_hinglish(genie):
    say = genie()
    preview = text_of(say("mysore dosa mangwao", ADD, PREVIEW))
    assert "Order kar doon?" in preview and "₹343" in preview
    done = say("haan do")  # could mean "yes, two", so we show the preview again
    assert "Abhi order nahi hua" in text_of(done) and "Order kar doon?" in text_of(done)
    assert say.orders() == [] and done[-1]["language"] == "hinglish"
    assert "order ho gaya" in text_of(say("हाँ कर दो"))
    assert len(say.orders()) == 1


def test_the_second_yes_in_hinglish_names_the_real_limit(genie):
    say = genie(budget=300)
    assert "₹343, aapke ₹300 ke budget se zyada hai" in text_of(say("mysore dosa chahiye", ADD, PREVIEW))
    assert "Phir bhi order karna hai?" in text_of(say("haan"))
    assert say.orders() == []
    say("haan")
    assert len(say.orders()) == 1


def test_an_allergy_in_hindi_script_blocks_the_dish(genie):
    say = genie(city="Delhi")
    peanut_dish = find_dish(city="Delhi", allergen="peanut")["id"]
    say("मुझे मूंगफली से एलर्जी है, लेमन राइस मंगवा दो", ("add_to_cart", {"dish_id": peanut_dish}), "Nahi.")
    assert say.cart()["items"] == []


@pytest.mark.parametrize("text", ["haan do", "ok thanks", "ha ha", "accha", "हाँ दो"])
def test_almost_a_yes(text):
    assert is_almost_yes(text)


@pytest.mark.parametrize(
    "text", ["yes", "no", "is it spicy?", "make it two", "yes but no onion", "nahi", "yes लेकिन"]
)
def test_not_almost_a_yes(text):
    assert not is_almost_yes(text)


@pytest.mark.parametrize(
    "text",
    ["Your order has been placed!", "Great, I've placed your order.", "Aapka order confirm ho gaya hai!",
     "Order pehle hi confirm ho chuka hai!", "Your order is on its way.", "Sure! Order confirmed. Enjoy."],
)  # fmt: skip
def test_claims_of_an_order_are_noticed(text):
    assert claims_an_order(text)


@pytest.mark.parametrize(
    "text",
    ["Shall I place this order?", "Your order hasn't been placed yet.", "Order abhi confirm nahi hua hai.",
     "Once the order is placed, you can track it.", "Would you like to order one of these?",
     "I found a dosa for \u20b9272.", "Inmein se kuch order karun?"],
)  # fmt: skip
def test_ordinary_answers_are_not_claims(text):
    assert not claims_an_order(text)


def test_a_false_claim_is_replaced_by_the_real_preview(genie):
    say = genie()
    say("mysore dosa", ADD, PREVIEW)
    events = say("hmm looks tasty", "Your order is confirmed!")
    kinds = [e["type"] for e in events]
    assert kinds.index("retract") < kinds.index("preview")
    assert "nothing is ordered yet" in text_of(events) and say.orders() == []
    say("yes")  # the preview is real, so this yes counts
    assert len(say.orders()) == 1
    # Now it's true, so it stays.
    assert "retract" not in [e["type"] for e in say("great", "Your order is on its way.")]


def test_models_without_a_key_are_skipped(monkeypatch):
    settings = Settings(_env_file=None, openai_api_key="a", gemini_api_key="", groq_api_key="c")
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    assert [provider for provider, _, _ in llm.configured_models()] == ["openai", "groq", "groq"]


def test_the_next_model_answers_when_openai_fails(monkeypatch):
    """No credit left, for example. The free models take over in the same message."""
    asked = []

    def answer(request):
        body = json.loads(request.content)
        asked.append((request.url.host, body.get("reasoning_effort")))
        if request.url.host == "api.openai.com":
            return httpx2.Response(429, json={"error": {"code": "insufficient_quota"}})
        return httpx2.Response(200, text='data: {"choices":[{"delta":{"content":"Hi"}}]}\n\ndata: [DONE]\n\n')

    settings = Settings(_env_file=None, openai_api_key="a", gemini_api_key="b", groq_api_key="")
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    real = httpx2.AsyncClient
    monkeypatch.setattr(
        llm.httpx2, "AsyncClient", lambda **kw: real(transport=httpx2.MockTransport(answer), **kw)
    )

    async def ask():
        async def on_text(_):
            pass

        return await llm.Llm(on_text).ask([{"role": "user", "content": "hi"}], [])

    assert asyncio.run(ask()).model == "gemini:gemini-3.5-flash-lite"
    assert asked == [("api.openai.com", "none"), ("generativelanguage.googleapis.com", None)]


@pytest.mark.parametrize(
    "text", ["make it two", "Make it 3 please", "remove it", "change that", "isko do kar do", "isko hatao"]
)
def test_change_only_messages(text):
    assert is_change_only(text)


@pytest.mark.parametrize(
    "text", ["make it two masala dosas", "make me a dosa", "remove the onion", "two dosas", "cancel my order"]
)
def test_messages_that_say_what_to_change_or_order(text):
    assert not is_change_only(text)


def test_make_it_two_asks_when_there_is_nothing_to_change(genie):
    say = genie()
    events = say("make it two", "AI answer")
    assert text_of(events).count("?") == 1 and not ScriptedAi.seen and say.cart()["items"] == []
    say("mysore dosa", ADD, PREVIEW)
    say("make it two", ("update_cart_item", {"dish_id": "D0001", "quantity": 2}), PREVIEW)
    assert say.cart()["items"][0]["quantity"] == 2


def test_make_it_two_works_after_a_suggestion(genie):
    say = genie()
    say("show me a dosa", "How about the Mysore Masala Dosa?")
    say("make it two", ("add_to_cart", {"dish_id": "D0001", "quantity": 2}), PREVIEW)
    assert say.cart()["items"][0]["quantity"] == 2


# ---------- one restaurant per cart ----------
DOSA, OTHER = "D0001", find_dish(restaurant_id="R007")["id"]
ADD_OTHER = ("add_to_cart", {"dish_id": OTHER, "replace_cart": True})
PREVIEW = ("preview_order", {})


def in_cart(say):
    return [i["dish_id"] for i in say.cart()["items"]]


def words(events):
    return "".join(e["text"] for e in events if e["type"] == "text")


@pytest.mark.parametrize(
    "script",
    [
        [ADD_OTHER, PREVIEW],  # the AI uses replace_cart
        [("update_cart_item", {"dish_id": DOSA, "quantity": 0}), ADD_OTHER, PREVIEW],  # or empties it first
    ],
)
def test_the_ai_cannot_drop_a_dish_without_asking(genie, script):
    say = genie()
    say("mysore dosa", ("add_to_cart", {"dish_id": DOSA, "quantity": 2}), PREVIEW)
    events = say("i want something else too", *script)
    assert in_cart(say) == [DOSA] and say.cart()["items"][0]["quantity"] == 2
    assert "2 x Mysore Masala Dosa from Chaat Hub 1" in words(events) and "Reply yes or no" in words(events)
    assert events[-1]["asks_to_replace"] and not events[-1]["awaiting_yes"]

    events = say("yes", ADD_OTHER, PREVIEW)  # this yes is for the cart, not for an order
    assert in_cart(say) == [OTHER] and say.orders() == []
    assert "I took out Mysore Masala Dosa" in words(events) and events[-1]["awaiting_yes"]
    say("yes")
    assert len(say.orders()) == 1


def test_no_keeps_the_cart(genie):
    say = genie()
    say("mysore dosa", ("add_to_cart", {"dish_id": DOSA}), PREVIEW)
    say("something else too", ADD_OTHER)
    events = say("No, keep my cart")
    assert in_cart(say) == [DOSA] and "I kept your cart" in words(events) and events[-1]["awaiting_yes"]


def test_asking_for_a_swap_is_permission(genie):
    say = genie()
    say("mysore dosa", ("add_to_cart", {"dish_id": DOSA}), PREVIEW)
    events = say("swap the dosa for something else", ADD_OTHER, PREVIEW)
    assert in_cart(say) == [OTHER] and "I took out Mysore Masala Dosa" in words(events)
    assert not events[-1]["asks_to_replace"]


def test_replacing_is_asked_in_hinglish(genie):
    say = genie()
    say("mysore dosa chahiye", ("add_to_cart", {"dish_id": DOSA}), PREVIEW)
    assert "Haan ya nahi bolo" in words(say("aur kuch chahiye", ADD_OTHER))


@pytest.mark.parametrize("text", ["no", "No, keep my cart", "nahi, rehne do", "nope", "नहीं", "don't"])
def test_clear_no(text):
    assert is_clear_no(text)


@pytest.mark.parametrize("text", ["no, get the biryani", "yes", "thanks", "no peanuts", "not spicy", ""])
def test_not_a_clear_no(text):
    assert not is_clear_no(text)


@pytest.mark.parametrize(
    ("text", "result"),
    [("swap the paneer for something less spicy", True), ("biryani instead", True), ("dosa hatao", True),
     ("dosa ki jagah idli", True), ("start over", True), ("i want to eat biryani", False),
     ("also get me a veg biryani", False), ("mujhe noodles bhi chahiye", False), ("biryani", False)],
)  # fmt: skip
def test_wants_to_replace(text, result):
    assert wants_to_replace(text) == result


@pytest.mark.parametrize(
    ("text", "result"),
    [("what do you suggest?", True), ("it's raining, what should I eat", True), ("kya khau", True),
     ("What\u2019s good for dinner now?", True), ("bahut garmi hai", True), ("suggest something", True),
     ("order from Spice House 7, whatever they recommend", False), ("jain food, gluten free", False),
     ("get me a light jain lunch", False), ("a vegetarian dinner without dairy under 350", False)],
)  # fmt: skip
def test_wants_suggestion(text, result):
    assert wants_suggestion(text) == result


def test_good_for_is_only_offered_for_suggestions(genie):
    def offered(message):
        ScriptedAi.seen = []
        genie()(message, "Try a dosa.")
        messages, tools = ScriptedAi.seen[0]
        search = next(t["function"] for t in tools if t["function"]["name"] == "search_restaurants")
        return "good_for" in search["parameters"]["properties"], "asking for a suggestion" in messages[0][
            "content"
        ]

    assert offered("what do you suggest?") == (True, True)
    assert offered("kya khau aaj raat?") == (True, True)  # not answered with a question
    assert offered("jain food, gluten free") == (False, False)
