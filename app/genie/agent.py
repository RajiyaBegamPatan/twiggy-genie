"""Genie: turns one user message into tool calls and an answer.

Genie is an ordinary MCP client. It uses the user's own token, so it can do exactly what that
user can do and nothing more.

Some decisions are made here in code, not by the AI:
1. The AI is never given the place_order tool. Only _place_order() below calls it, and only when
   the user's very next message after a preview is a clear yes.
2. Allergens and diets mentioned in the chat are added to every search, add and preview.
3. If a message doesn't say what food they want ("I'm hungry"), we ask one question. Only once:
   if the answer is vague too, the AI picks something. "Make it two" as a first message, with an
   empty cart, gets a question too. "What do you suggest?" gets ideas right away.
4. A cart holds one restaurant. Dishes in it are only dropped for another restaurant if the user said
   so ("swap", "instead"), or says yes when we ask.
5. If the AI says an order was placed when it wasn't, we take that back and show the real preview.
"""

import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.genie import understand
from app.genie.llm import Llm, LlmUnavailable
from app.genie.prompt import system_prompt
from app.genie.say import ENGLISH, reasons_text, say
from app.genie.trace import for_ai, plain, refusal_summary, suggested, summarise
from app.schemas import CartOut, OrderOut, ProfileOut
from app.services.guardrails import mentioned_allergens

log = logging.getLogger(__name__)

MAX_STEPS = 8
FULL_TURNS = 2  # recent turns kept with tool results; older ones keep only the words
MAX_TURNS = 12
TAKES_RESTRICTIONS = {"search_restaurants", "add_to_cart", "preview_order"}

Emit = Callable[[dict], Awaitable[None]]


@dataclass
class Chat:
    """What we remember between messages."""

    turns: list[list[dict]] = field(default_factory=list)
    allergens: list[str] = field(default_factory=list)
    diet: str | None = None
    # The preview the user was just shown: {"confirmation_id", "reasons", "second_yes"}
    pending: dict | None = None
    replacing: bool = False  # our last message asked if the cart may be emptied for another restaurant
    asked: bool = False  # our last message was the "what are you in the mood for" question
    language: str = ENGLISH

    def history(self) -> list[dict]:
        older, recent = self.turns[:-FULL_TURNS], self.turns[-FULL_TURNS:]
        words = [
            {"role": m["role"], "content": m["content"]}
            for turn in older
            for m in turn
            if m["role"] in ("user", "assistant") and m.get("content")
        ]
        return words + [m for turn in recent for m in turn]


class Genie:
    def __init__(
        self, mcp_app, token: str, chat: Chat, profile: ProfileOut, recent_orders: list[OrderOut], emit: Emit
    ):
        self.mcp_app = mcp_app
        self.token = token
        self.chat = chat
        self.profile = profile
        self.recent_orders = recent_orders
        self.emit = emit
        self.turn: list[dict] = []
        self.used: set[str] = set()  # tools called for this message
        self.found: list[dict] = []  # dishes seen in this message's searches
        self.before = CartOut()  # the cart when this message arrived
        self.may_replace = False  # the user agreed to lose what is in it
        self.suggest = False  # they asked what to eat, so suggest dishes for the time or the weather
        self.agreed = False  # ...by saying yes to our question
        self.other: dict | None = None  # the dish we have to ask about first
        self.stats = {"tool_calls": 0, "ai_calls": 0, "tokens_in": 0, "tokens_out": 0, "model": None}

    async def handle(self, text: str) -> None:
        started = time.monotonic()
        self.turn = [{"role": "user", "content": text}]
        self._note_restrictions(text)
        self.chat.language = understand.language(text, self.chat.language)
        # A preview can only be confirmed by the very next message. Otherwise a "yes" meant for
        # some later question could place an order.
        pending, self.chat.pending = self.chat.pending, None
        asked, self.chat.asked = self.chat.asked, False
        replacing, self.chat.replacing = self.chat.replacing, False
        self.agreed = replacing and understand.is_clear_yes(text)
        self.may_replace = self.agreed or understand.wants_to_replace(text)
        self.suggest = understand.wants_suggestion(text)
        ask = understand.is_vague(text) and not self.suggest and not pending and not asked

        http = httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.mcp_app),
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=30,
        )
        mcp_client = Client(streamable_http_client("http://twiggy/mcp", http_client=http))
        async with http, mcp_client as self.mcp:
            try:
                if pending and understand.is_clear_yes(text):
                    await self._place_order(pending)
                elif pending and understand.is_almost_yes(text):
                    await self._preview_again("not_ordered")
                elif replacing and understand.is_clear_no(text):
                    await self._preview_again("kept")
                elif not self.chat.turns and understand.is_change_only(text) and await self._cart_is_empty():
                    await self._say("nothing_to_change")
                elif ask:
                    self.chat.asked = True
                    await self._say("vague")
                else:
                    await self._think()
            except LlmUnavailable as exc:
                log.warning("Genie could not answer: %s", exc)
                await self._say("no_ai")
        self.chat.turns = [*self.chat.turns, self.turn][-MAX_TURNS:]
        elapsed = round((time.monotonic() - started) * 1000)
        await self.emit(
            {
                "type": "done",
                **self.stats,
                "awaiting_yes": self.chat.pending is not None,
                "asks_to_replace": self.chat.replacing,
                "language": self.chat.language,
                "ms": elapsed,
            }
        )

    def _note_restrictions(self, text: str) -> None:
        vegan = {"dairy", "egg"} if understand.is_vegan(text) else set()
        self.chat.allergens = sorted({*self.chat.allergens, *mentioned_allergens(text), *vegan})
        self.chat.diet = understand.stricter_diet(self.chat.diet, understand.mentioned_diet(text))

    async def _say(self, key: str, intro: str = "", **values) -> None:
        """A message written by our code, not by the AI."""
        text = intro + say(self.chat.language, key, **values)
        self.turn.append({"role": "assistant", "content": text})
        await self.emit({"type": "text", "text": text})

    # ---------- the AI loop ----------
    async def _think(self) -> None:
        self.before = CartOut.model_validate((await self._call("view_cart", {}, show=False))[1])
        system = system_prompt(
            self.profile, self.before, self.recent_orders, self.chat, self.agreed, self.suggest
        )
        messages = [{"role": "system", "content": system}, *self.chat.history(), *self.turn]
        tools = [_as_function(t) for t in (await self.mcp.list_tools()).tools if t.name != "place_order"]
        allowed = {t["function"]["name"] for t in tools}
        if not self.suggest:
            # Offered all the time, the AI used it for "jain food" too, and missed dishes that fit.
            for tool in tools:
                tool["function"]["parameters"].get("properties", {}).pop("good_for", None)

        async def on_text(piece: str) -> None:
            await self.emit({"type": "text", "text": piece})

        llm = Llm(on_text)
        for _ in range(MAX_STEPS):
            reply = await llm.ask(messages, tools)
            self.stats["ai_calls"] += 1
            self.stats["tokens_in"] += reply.tokens_in
            self.stats["tokens_out"] += reply.tokens_out
            self.stats["model"] = reply.model
            messages.append(reply.message)
            self.turn.append(reply.message)
            calls = reply.message.get("tool_calls")
            if not calls and await self._false_claim(reply.message):
                return
            if not calls:
                if dishes := suggested(reply.message["content"], self.found):
                    await self.emit({"type": "suggestions", "dishes": dishes})
                return
            preview = None
            for call in calls:
                name = call["function"]["name"]
                try:
                    arguments = json.loads(call["function"]["arguments"] or "{}")
                    if name not in allowed or not isinstance(arguments, dict):
                        raise ValueError
                except ValueError:
                    ok, result = False, "That tool call is not possible."
                else:
                    if self.other:
                        ok, result = False, "Not done. The app is asking the user about the cart first."
                    elif name == "add_to_cart":
                        ok, result = await self._add(arguments)
                    else:
                        ok, result = await self._call(name, arguments)
                message = {"role": "tool", "tool_call_id": call["id"], "content": for_ai(name, ok, result)}
                messages.append(message)
                self.turn.append(message)
                preview = result if ok and name == "preview_order" else None
            if self.other:
                await self._ask_to_replace()
                return
            if preview:  # the last thing it did was a preview, so now it's the user's turn
                await self._ask_for_yes(preview)
                return
        await self._say("too_long")

    # ---------- one restaurant per cart ----------
    async def _add(self, arguments: dict) -> tuple[bool, dict | str]:
        """add_to_cart, but the AI can't drop what the user already had in the cart."""
        arguments = arguments | {"replace_cart": self.agreed}
        ok, result = await self._call("add_to_cart", arguments)
        if not self.before.items:
            return ok, result
        if self.may_replace:
            if not ok and "DIFFERENT_RESTAURANT" in result:
                return await self._call("add_to_cart", arguments | {"replace_cart": True})
            return ok, result
        if ok and result["restaurant_id"] != self.before.restaurant_id:
            # The AI emptied the cart to make room. Put everything back.
            for line in result["items"]:
                await self._call("update_cart_item", {"dish_id": line["dish_id"], "quantity": 0}, show=False)
            for line in self.before.items:
                await self._call(
                    "add_to_cart", {"dish_id": line.dish_id, "quantity": line.quantity}, show=False
                )
            ok, result = await self._call("add_to_cart", arguments)
        if not ok and "DIFFERENT_RESTAURANT" in result:
            wanted = str(arguments.get("dish_id")).strip().upper()
            self.other = next((d for d in self.found if d["id"] == wanted), {})
            self.other = {"name": self.other.get("name"), "restaurant": self.other.get("restaurant_name")}
        return ok, result

    async def _ask_to_replace(self) -> None:
        self.chat.replacing = True
        language = self.chat.language
        await self._say(
            "replace",
            items=", ".join(f"{i.quantity} x {i.name}" for i in self.before.items),
            restaurant=self.before.restaurant_name,
            dish=self.other["name"] or say(language, "that_dish"),
            other=self.other["restaurant"] or say(language, "another"),
        )

    # ---------- preview and order ----------
    async def _ask_for_yes(self, preview: dict, intro: str = "") -> None:
        reasons = [r.replace("the user's", "your") for r in preview["second_yes_reasons"]]
        self.chat.pending = {
            "confirmation_id": preview["confirmation_id"],
            "reasons": reasons,
            "second_yes": False,
        }
        items = ", ".join(f"{i['quantity']} x {i['name']}" for i in preview["cart"]["items"])
        if self.before.items and preview["cart"]["restaurant_id"] != self.before.restaurant_id:
            gone = ", ".join(i.name for i in self.before.items)
            intro += say(self.chat.language, "took_out", items=gone)
        await self._say(
            "preview",
            intro,
            items=items,
            restaurant=preview["cart"]["restaurant_name"],
            total=preview["total"],
            minutes=preview["cart"]["eta_minutes"],
            reasons=reasons_text(self.chat.language, reasons),
        )

    async def _cart_is_empty(self) -> bool:
        return not (await self._call("view_cart", {}, show=False))[1]["items"]

    async def _preview_again(self, intro: str) -> None:
        ok, preview = await self._call("preview_order", {})
        if ok:
            await self._ask_for_yes(preview, say(self.chat.language, intro))
        else:
            await self._say("failed", why=plain(preview))

    async def _false_claim(self, message: dict) -> bool:
        """If the AI said it ordered what is still in the cart, replace that with the truth."""
        if "track_order" in self.used or not understand.claims_an_order(message["content"]):
            return False
        cart = (await self._call("view_cart", {}, show=False))[1]
        if not cart["items"] and self.recent_orders:
            return False  # it's talking about an order that was really placed
        log.warning("The AI claimed an order that wasn't placed")
        message["content"] = ""
        await self.emit({"type": "retract"})
        if cart["items"]:
            await self._preview_again("not_ordered")
        else:
            await self._say("not_ordered")
        return True

    async def _place_order(self, pending: dict) -> None:
        ok, result = await self._call(
            "place_order",
            {"confirmation_id": pending["confirmation_id"], "second_yes": pending["second_yes"]},
        )
        if ok:
            await self._say("placed", restaurant=result["restaurant_name"], minutes=result["eta_minutes"])
        elif "SECOND_YES_REQUIRED" in result:
            self.chat.pending = pending | {"second_yes": True}
            await self._say("second_yes", reasons=reasons_text(self.chat.language, pending["reasons"]))
        else:  # it expired, or the cart changed in another tab
            await self._preview_again("changed")

    # ---------- tools ----------
    async def _call(self, name: str, arguments: dict, show: bool = True) -> tuple[bool, dict | str]:
        """Call one MCP tool. Returns (True, data) or (False, why it was refused)."""
        if name in TAKES_RESTRICTIONS:
            arguments = arguments | {
                "exclude_allergens": sorted(
                    {*(arguments.get("exclude_allergens") or []), *self.chat.allergens}
                )
            }
            if self.chat.diet:
                arguments["diet"] = self.chat.diet
        if show:
            self.stats["tool_calls"] += 1
            step = self.stats["tool_calls"]
            await self.emit(
                {"type": "tool", "step": step, "name": name, "arguments": arguments, "state": "running"}
            )

        response = await self.mcp.call_tool(name, arguments)
        ok = not response.is_error
        result = response.structured_content if ok else response.content[0].text

        if show:
            await self.emit(
                {
                    "type": "tool",
                    "step": step,
                    "name": name,
                    "arguments": arguments,
                    "state": "done" if ok else "refused",
                    "summary": summarise(name, arguments, result) if ok else refusal_summary(result),
                }
            )
        self.used.add(name)
        if ok and name == "search_restaurants":
            self.found += [d | {"restaurant_name": r["name"]} for r in result["results"] for d in r["dishes"]]
        if ok and name in ("add_to_cart", "update_cart_item"):
            await self.emit({"type": "cart", "cart": result})
        elif ok and name == "preview_order":
            await self.emit({"type": "preview", "preview": result})
        elif ok and name in ("place_order", "track_order", "cancel_order"):
            await self.emit({"type": "order", "order": result})
        return ok, result


def _as_function(tool) -> dict:
    """An MCP tool described the way the AI models expect."""
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": _simple_schema(tool.input_schema),
        },
    }


def _simple_schema(schema: dict) -> dict:
    """Keep only the parts of JSON Schema that every model accepts."""
    options = [o for o in schema.get("anyOf", []) if o.get("type") != "null"]
    if options:
        schema = options[0] | {"description": schema.get("description", "")}
    simple = {k: schema[k] for k in ("type", "description", "enum", "required") if schema.get(k)}
    if "properties" in schema:
        simple["properties"] = {name: _simple_schema(p) for name, p in schema["properties"].items()}
    if "items" in schema:
        simple["items"] = _simple_schema(schema["items"])
    return simple
