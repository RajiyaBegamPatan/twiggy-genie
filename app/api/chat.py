"""The chat endpoint, live order tracking, and guest accounts."""

import asyncio
import json
import logging
import secrets
from collections.abc import AsyncIterator
from dataclasses import asdict

import anyio.to_thread
from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.auth import set_cookie
from app.api.deps import SESSION_COOKIE, SessionDep, UserDep
from app.db import session_scope
from app.errors import TwiggyError
from app.genie.agent import Chat, Genie
from app.models import ChatSession, User
from app.schemas import ProfileIn, ProfileOut
from app.security import bearer_token, create_token
from app.services import orders, users

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api")
# no-transform and no buffering, so each piece reaches the browser straight away
SSE = {"media_type": "text/event-stream", "headers": {"Cache-Control": "no-cache, no-transform"}}
TRACK_SECONDS = 50  # less than Vercel's limit; the browser reconnects by itself


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    chat_id: str | None = Field(default=None, max_length=32)


def _load(user_id: int, chat_id: str | None):
    with session_scope() as session:
        user = session.get_one(User, user_id)
        row = session.get(ChatSession, chat_id) if chat_id else None
        if chat_id and (not row or row.user_id != user_id):
            raise TwiggyError("CHAT_NOT_FOUND", "This chat doesn't exist. Start a new one.", 404)
        chat = Chat(**row.state) if row else Chat()
        return chat, users.profile_out(user), orders.list_orders(session, user, limit=3)


def _save(user_id: int, chat_id: str, chat: Chat) -> None:
    with session_scope() as session:
        session.merge(ChatSession(id=chat_id, user_id=user_id, state=asdict(chat)))


def _event(data: dict) -> str:
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/chat")
async def chat(data: ChatIn, request: Request, user: UserDep) -> StreamingResponse:
    """Streams what Genie is doing: text, tool calls, cart, preview, order, then 'done'."""
    token = bearer_token(request.headers.get("authorization")) or request.cookies[SESSION_COOKIE]
    chat_id = data.chat_id or secrets.token_hex(12)
    state, profile, recent = await anyio.to_thread.run_sync(_load, user.id, data.chat_id)
    events: asyncio.Queue[dict | None] = asyncio.Queue()

    async def work() -> None:
        try:
            await events.put({"type": "start", "chat_id": chat_id})
            await Genie(request.app.state.mcp, token, state, profile, recent, events.put).handle(data.message)
        except Exception:
            log.exception("Genie crashed")
            await events.put({"type": "error", "text": "Something went wrong on our side. Please try again."})
        finally:
            # Saved even if the browser has gone, so a placed order is never forgotten.
            await anyio.to_thread.run_sync(_save, user.id, chat_id, state)
            await events.put(None)

    task = asyncio.create_task(work())

    async def stream() -> AsyncIterator[str]:
        while (event := await events.get()) is not None:
            yield _event(event)
        await task

    return StreamingResponse(stream(), **SSE)


@router.get("/orders/{order_id}/live")
async def live_order(order_id: str, user: UserDep) -> StreamingResponse:
    """Pushes the order each time its status changes."""

    def read():
        with session_scope() as session:
            return orders.track_order(session, session.get_one(User, user.id), order_id)

    first = await anyio.to_thread.run_sync(read)

    async def stream() -> AsyncIterator[str]:
        order, last = first, None
        for _ in range(TRACK_SECONDS // 2):
            if order.status != last:
                last = order.status
                yield _event(order.model_dump(mode="json"))
            if last in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(2)
            order = await anyio.to_thread.run_sync(read)

    return StreamingResponse(stream(), **SSE)


@router.post("/auth/guest", status_code=201)
def guest(profile: ProfileIn, response: Response, session: SessionDep) -> ProfileOut:
    """Try Twiggy without signing up. Makes a temporary user with this profile."""
    user = users.create_guest(session, profile)
    set_cookie(response, create_token(session, user, "web"))
    return users.profile_out(user)
