"""Genie: turns one user message into tool calls and an answer.

Genie is an ordinary MCP client. It uses the user's own token, so it can do exactly what that
user can do and nothing more.

Three decisions are made here in code, not by the AI:
1. The AI is never given the place_order tool. Only _place_order() below calls it, and only when
   the user's very next message after a preview is a clear yes.
2. Allergens and diets mentioned in the chat are added to every search, add and preview.
3. If a message doesn't say what food they want ("I'm hungry"), we ask one question. Only once:
   if the answer is vague too, the AI picks something.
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
    asked: bool = False  # our last message was the "what are you in the mood for" question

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
        self.found: list[dict] = []  # dishes seen in this message's searches
        self.stats = {"tool_calls": 0, "ai_calls": 0, "tokens_in": 0, "tokens_out": 0, "model": None}

    async def handle(self, text: str) -> None:
        started = time.monotonic()
        self.turn = [{"role": "user", "content": text}]
        self._note_restrictions(text)
        # A preview can only be confirmed by the very next message. Otherwise a "yes" meant for
        # some later question could place an order.
        pending, self.chat.pending = self.chat.pending, None
        asked, self.chat.asked = self.chat.asked, False
        question = None if pending or asked else understand.vague_question(text)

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
                elif question:
                    self.chat.asked = True
                    await self._say(question)
                else:
                    await self._think()
            except LlmUnavailable as exc:
                log.warning("Genie could not answer: %s", exc)
                await self._say("I can't reach my AI model right now, so I stopped. Try again in a minute.")
        self.chat.turns = [*self.chat.turns, self.turn][-MAX_TURNS:]
        elapsed = round((time.monotonic() - started) * 1000)
        await self.emit(
            {"type": "done", **self.stats, "awaiting_yes": self.chat.pending is not None, "ms": elapsed}
        )

    def _note_restrictions(self, text: str) -> None:
        vegan = {"dairy", "egg"} if understand.is_vegan(text) else set()
        self.chat.allergens = sorted({*self.chat.allergens, *mentioned_allergens(text), *vegan})
        self.chat.diet = understand.stricter_diet(self.chat.diet, understand.mentioned_diet(text))

    async def _say(self, text: str) -> None:
        """A message written by our code, not by the AI."""
        self.turn.append({"role": "assistant", "content": text})
        await self.emit({"type": "text", "text": text})

    # ---------- the AI loop ----------
    async def _think(self) -> None:
        cart = CartOut.model_validate((await self._call("view_cart", {}, show=False))[1])
        system = system_prompt(self.profile, cart, self.recent_orders, self.chat.allergens, self.chat.diet)
        messages = [{"role": "system", "content": system}, *self.chat.history(), *self.turn]
        tools = [_as_function(t) for t in (await self.mcp.list_tools()).tools if t.name != "place_order"]
        allowed = {t["function"]["name"] for t in tools}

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
                    ok, result = await self._call(name, arguments)
                message = {"role": "tool", "tool_call_id": call["id"], "content": for_ai(name, ok, result)}
                messages.append(message)
                self.turn.append(message)
                preview = result if ok and name == "preview_order" else None
            if preview:  # the last thing it did was a preview, so now it's the user's turn
                await self._ask_for_yes(preview)
                return
        await self._say("That took too many steps, so I stopped. Could you ask for it in a simpler way?")

    # ---------- preview and order ----------
    async def _ask_for_yes(self, preview: dict, intro: str = "") -> None:
        reasons = [r.replace("the user's", "your") for r in preview["second_yes_reasons"]]
        self.chat.pending = {
            "confirmation_id": preview["confirmation_id"],
            "reasons": reasons,
            "second_yes": False,
        }
        items = ", ".join(f"{i['quantity']} x {i['name']}" for i in preview["cart"]["items"])
        text = (
            f"{intro}{items} from {preview['cart']['restaurant_name']}. ₹{preview['total']}, "
            f"arriving in about {preview['cart']['eta_minutes']} minutes. "
        )
        if reasons:
            text += " ".join(reasons) + " "
        await self._say(text + "Shall I place this order? Reply yes, or tell me what to change.")

    async def _place_order(self, pending: dict) -> None:
        ok, result = await self._call(
            "place_order",
            {"confirmation_id": pending["confirmation_id"], "second_yes": pending["second_yes"]},
        )
        if ok:
            await self._say(
                f"Order placed with {result['restaurant_name']}. It should arrive in about "
                f"{result['eta_minutes']} minutes. You can cancel until they start cooking."
            )
        elif "SECOND_YES_REQUIRED" in result:
            self.chat.pending = pending | {"second_yes": True}
            reasons = " ".join(pending["reasons"])
            await self._say(
                f"Just checking, because it's a bigger order. {reasons} Do you still want it? Reply yes."
            )
        else:  # it expired, or the cart changed in another tab: show a fresh preview
            ok, preview = await self._call("preview_order", {})
            if ok:
                await self._ask_for_yes(
                    preview, "Something changed since that preview, so here it is again. "
                )
            else:
                await self._say(f"I couldn't place that order. {plain(result)}")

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
