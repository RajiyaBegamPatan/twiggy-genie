"""Sign up, log in, profile and tokens."""

from fastapi import APIRouter, Request, Response
from sqlalchemy import delete

from app.api.deps import SESSION_COOKIE, SessionDep, UserDep
from app.config import get_settings
from app.models import AuthToken
from app.schemas import LoginIn, ProfileIn, ProfileOut, ProfileUpdate, SignupIn, TokenOut
from app.security import create_token, hash_token, user_for_token
from app.services import users

router = APIRouter(prefix="/api")


def set_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.token_days * 86400,
        httponly=True,  # page scripts can't read it
        secure=settings.cookie_secure,
        samesite="lax",  # other websites can't send it with their requests
    )


def _ip(request: Request) -> str:
    """The visitor's address. Behind Vercel the connection comes from Vercel, which puts the real one here."""
    if get_settings().vercel and (forwarded := request.headers.get("x-forwarded-for")):
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request.client else "unknown"


@router.post("/auth/signup", status_code=201)
def signup(data: SignupIn, request: Request, response: Response, session: SessionDep) -> ProfileOut:
    """Make an account. A guest who signs up on our website keeps their cart and orders."""
    old_token = request.cookies.get(SESSION_COOKIE)
    user = users.sign_up(session, data, user_for_token(session, old_token) if old_token else None)
    if old_token:
        session.execute(delete(AuthToken).where(AuthToken.token_hash == hash_token(old_token)))
    set_cookie(response, create_token(session, user, "web"))
    return users.profile_out(user)


@router.post("/auth/login")
def login(data: LoginIn, request: Request, response: Response, session: SessionDep) -> ProfileOut:
    user = users.log_in(session, data.email, data.password, _ip(request))
    set_cookie(response, create_token(session, user, "web"))
    return users.profile_out(user)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, session: SessionDep) -> None:
    if token := request.cookies.get(SESSION_COOKIE):
        session.execute(delete(AuthToken).where(AuthToken.token_hash == hash_token(token)))
    response.delete_cookie(SESSION_COOKIE)


@router.get("/me")
def me(user: UserDep) -> ProfileOut:
    return users.profile_out(user)


@router.put("/me")
def update_me(data: ProfileUpdate, user: UserDep, session: SessionDep) -> ProfileOut:
    return users.profile_out(users.update_profile(session, user, data))


@router.post("/me/mcp-token", status_code=201)
def new_mcp_token(user: UserDep, session: SessionDep) -> TokenOut:
    """A token to paste into Claude Desktop, Cursor or MCP Inspector. Shown only once."""
    return TokenOut(token=create_token(session, user, "mcp"))


@router.post("/eval/token")
def eval_token(profile: ProfileIn, session: SessionDep) -> TokenOut:
    """Required by the contest: a fresh user with this profile, and a token for /mcp."""
    user = users.create_eval_user(session, profile)
    return TokenOut(token=create_token(session, user, "eval"))
