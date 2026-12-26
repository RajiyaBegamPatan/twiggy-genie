"""Creating users and changing profiles."""

import secrets

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import TwiggyError
from app.models import Cart, User
from app.schemas import ProfileIn, ProfileOut, ProfileUpdate, SignupIn
from app.security import DUMMY_HASH, hash_password, verify_password
from app.services.geo import CITY_CENTRES


def _apply_profile(user: User, profile: ProfileIn) -> None:
    user.diet = profile.diet
    user.allergens = profile.allergens
    user.city = profile.city
    user.budget = profile.budget
    user.lat, user.lng = CITY_CENTRES[profile.city]


def _create(session: Session, user: User) -> User:
    session.add(user)
    try:
        session.flush()
    except IntegrityError as exc:  # the unique email rule, enforced by the database
        session.rollback()
        raise TwiggyError("EMAIL_TAKEN", "An account with this email already exists.", 409) from exc
    session.add(Cart(user_id=user.id))
    session.flush()
    return user


def sign_up(session: Session, data: SignupIn) -> User:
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


def log_in(session: Session, email: str, password: str) -> User:
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    stored = user.password_hash if user and user.password_hash else DUMMY_HASH
    if not verify_password(password, stored) or not user:
        raise TwiggyError("BAD_LOGIN", "Wrong email or password.", 401)
    return user


def update_profile(session: Session, user: User, data: ProfileUpdate) -> User:
    user.name = data.name
    user.address = data.address
    _apply_profile(user, data)
    session.flush()
    return user


def profile_out(user: User) -> ProfileOut:
    return ProfileOut.model_validate(user, from_attributes=True)
