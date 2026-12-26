"""Creating users and changing profiles."""

import secrets
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import utcnow
from app.errors import TwiggyError
from app.models import Cart, LoginFailure, User
from app.schemas import ProfileIn, ProfileOut, ProfileUpdate, SignupIn
from app.security import DUMMY_HASH, hash_password, verify_password
from app.services.geo import CITY_CENTRES


def _apply_profile(user: User, profile: ProfileIn) -> None:
    user.diet = profile.diet
    user.allergens = profile.allergens
    user.city = profile.city
    user.budget = profile.budget
    user.lat, user.lng = CITY_CENTRES[profile.city]


def _save(session: Session, user: User) -> None:
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:  # the unique email rule, enforced by the database
        session.rollback()
        raise TwiggyError("EMAIL_TAKEN", "An account with this email already exists.", 409) from exc


def _create(session: Session, user: User) -> User:
    _save(session, user)
    session.add(Cart(user_id=user.id))
    session.flush()
    return user


def is_guest(user: User) -> bool:
    return user.password_hash is None and user.email.endswith("@guest.invalid")


def sign_up(session: Session, data: SignupIn, current: User | None = None) -> User:
    if current and is_guest(current):
        # The guest becomes the account, so their cart, orders and chats stay.
        current.email = data.email.lower()
        current.password_hash = hash_password(data.password)
        current.name = data.name
        current.address = data.address
        _apply_profile(current, data)
        _save(session, current)
        return current
    user = User(
        email=data.email.lower(),
        password_hash=hash_password(data.password),
        name=data.name,
        address=data.address,
    )
    _apply_profile(user, data)
    return _create(session, user)


def create_eval_user(session: Session, profile: ProfileIn) -> User:
    """A fresh user for automated tests."""
    return _create_without_password(session, profile, "eval", "Eval User")


def create_guest(session: Session, profile: ProfileIn) -> User:
    return _create_without_password(session, profile, "guest", "Guest")


def _create_without_password(session: Session, profile: ProfileIn, kind: str, name: str) -> User:
    """No password means nobody can log in as this user. Only the token works."""
    user = User(
        email=f"{kind}-{secrets.token_hex(8)}@{kind}.invalid",
        password_hash=None,
        name=name,
        address=f"City centre, {profile.city}",
    )
    _apply_profile(user, profile)
    return _create(session, user)


LOGIN_WAIT = timedelta(minutes=15)
TRIES_PER_ACCOUNT = 5  # from one address, so a stranger can't lock the real owner out
TRIES_PER_IP = 30  # across all accounts


def _too_many_failures(session: Session, email: str, ip: str) -> bool:
    recent = select(func.count()).where(LoginFailure.ip == ip, LoginFailure.at > utcnow() - LOGIN_WAIT)
    return (
        session.scalar(recent.where(LoginFailure.email == email)) >= TRIES_PER_ACCOUNT
        or session.scalar(recent) >= TRIES_PER_IP
    )


def log_in(session: Session, email: str, password: str, ip: str) -> User:
    email = email.strip().lower()
    if _too_many_failures(session, email, ip):
        raise TwiggyError("TOO_MANY_TRIES", "Too many wrong tries. Wait 15 minutes, then try again.", 429)
    user = session.scalar(select(User).where(User.email == email))
    stored = user.password_hash if user and user.password_hash else DUMMY_HASH
    if not verify_password(password, stored) or not user:
        session.execute(delete(LoginFailure).where(LoginFailure.at < utcnow() - LOGIN_WAIT))
        session.add(LoginFailure(email=email, ip=ip))
        session.commit()  # keep this even though we raise an error next
        raise TwiggyError("BAD_LOGIN", "Wrong email or password.", 401)
    session.execute(delete(LoginFailure).where(LoginFailure.email == email, LoginFailure.ip == ip))
    return user


def update_profile(session: Session, user: User, data: ProfileUpdate) -> User:
    user.name = data.name
    user.address = data.address
    _apply_profile(user, data)
    session.flush()
    return user


def profile_out(user: User) -> ProfileOut:
    return ProfileOut.model_validate(user, from_attributes=True)
