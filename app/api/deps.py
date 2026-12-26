"""Things every endpoint needs: a database session and the logged-in user."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db import session_scope
from app.errors import TwiggyError
from app.models import User
from app.security import bearer_token, user_for_token

SESSION_COOKIE = "twiggy_session"


def get_session() -> Iterator[Session]:
    with session_scope() as session:
        yield session


# scope="function": commit before the response is sent, so the next request sees the change.
SessionDep = Annotated[Session, Depends(get_session, scope="function")]


def get_current_user(request: Request, session: SessionDep) -> User:
    """Accepts a bearer token (API clients) or the login cookie (our website)."""
    token = bearer_token(request.headers.get("authorization")) or request.cookies.get(SESSION_COOKIE)
    user = user_for_token(session, token) if token else None
    if not user:
        raise TwiggyError("NOT_LOGGED_IN", "Log in, or send a valid bearer token.", 401)
    return user


UserDep = Annotated[User, Depends(get_current_user)]
