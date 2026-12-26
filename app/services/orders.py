"""Preview, place, track and cancel orders.

An order can only be placed with a confirmation id from preview_order. The id belongs to
one user and one exact cart, expires, and works once.
"""

import hashlib
import json
import secrets
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from app.config import get_settings
from app.db import utcnow
from app.errors import TwiggyError
from app.models import Cart, Order, OrderItem, OrderPreview, User
from app.schemas import CartLine, OrderOut, PreviewOut, StageOut
from app.services import simulator
from app.services.cart import cart_out, cart_times, cart_total, load_cart
from app.services.guardrails import (
    Extra,
    require_dish_allowed,
    require_restaurant_can_deliver,
    second_yes_reasons,
)


def cart_fingerprint(user: User, cart: Cart) -> str:
    """Changes if any dish, quantity, price or the delivery address changes."""
    items = sorted((i.dish_id, i.quantity, i.dish.price) for i in cart.items)
    return hashlib.sha256(json.dumps([items, user.address, user.city]).encode()).hexdigest()


def _check_cart(user: User, cart: Cart, extra: Extra | None = None) -> None:
    if not cart.items:
        raise TwiggyError("CART_EMPTY", "The cart is empty. Add a dish first.", 409)
    require_restaurant_can_deliver(user, cart.items[0].dish.restaurant)
    for item in cart.items:  # the profile may have changed since the dish was added
        require_dish_allowed(user, item.dish, extra)


def preview_order(session: Session, user: User, extra: Extra | None = None) -> PreviewOut:
    cart = load_cart(session, user)
    _check_cart(user, cart, extra)
    total = cart_total(cart)
    cart.replace_asked = False  # they moved on with this cart, so an earlier refusal no longer counts
    reasons = second_yes_reasons(user, total)
    preview = OrderPreview(
        id="conf_" + secrets.token_urlsafe(18),
        user_id=user.id,
        cart_fingerprint=cart_fingerprint(user, cart),
        total=total,
        needs_second_yes=bool(reasons),
        expires_at=utcnow() + timedelta(minutes=get_settings().confirmation_minutes),
    )
    session.add(preview)
    session.flush()

    next_step = "Show this preview to the user and wait for a clear yes. Only then call place_order."
    if reasons:
        next_step += (
            " " + " ".join(reasons) + " Point this out, because the user has to confirm it separately."
        )
    return PreviewOut(
        confirmation_id=preview.id,
        expires_at=preview.expires_at,
        cart=cart_out(user, cart),
        address=user.address,
        total=total,
        needs_second_yes=bool(reasons),
        second_yes_reasons=reasons,
        next_step=next_step,
    )


def place_order(session: Session, user: User, confirmation_id: str, second_yes: bool = False) -> OrderOut:
    cart = load_cart(session, user, lock=True)
    # Looking up by id AND user means someone else's id looks the same as a made-up one.
    preview = session.scalar(
        select(OrderPreview).where(
            OrderPreview.id == confirmation_id.strip(), OrderPreview.user_id == user.id
        )
    )
    if not preview:
        raise TwiggyError(
            "CONFIRMATION_INVALID", "That confirmation id is not valid. Call preview_order first.", 409
        )
    if preview.used_at:
        raise TwiggyError("CONFIRMATION_USED", "That confirmation id was already used for an order.", 409)
    if preview.expires_at <= utcnow():
        raise TwiggyError("CONFIRMATION_EXPIRED", "That confirmation id expired. Show a new preview.", 409)
    if not cart.items or preview.cart_fingerprint != cart_fingerprint(user, cart):
        raise TwiggyError("CART_CHANGED", "The cart or address changed. Show the user a new preview.", 409)
    _check_cart(user, cart)

    if preview.needs_second_yes and not (second_yes and preview.second_yes_asked_at):
        # second_yes only counts after we have refused once. An assistant can't skip the
        # extra question by sending second_yes=true on its first try.
        preview.second_yes_asked_at = utcnow()
        session.commit()  # keep this even though we raise an error next
        raise TwiggyError(
            "SECOND_YES_REQUIRED",
            " ".join(second_yes_reasons(user, preview.total))
            + " The order was NOT placed. Ask the user again. Only if they say yes, call place_order with "
            "the same confirmation_id and second_yes=true.",
            409,
        )

    # Use up the id. If two requests race, only one of them can change this row.
    used = session.execute(
        update(OrderPreview)
        .where(OrderPreview.id == preview.id, OrderPreview.used_at.is_(None))
        .values(used_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    if used.rowcount != 1:
        raise TwiggyError("CONFIRMATION_USED", "That confirmation id was already used for an order.", 409)

    prep, travel = cart_times(user, cart)
    order = Order(
        id="ORD-" + secrets.token_hex(5).upper(),
        user_id=user.id,
        confirmation_id=preview.id,
        restaurant=cart.items[0].dish.restaurant,
        address=user.address,
        total=cart_total(cart),
        prep_minutes=prep,
        travel_minutes=travel,
        simulator_speed=get_settings().simulator_speed,
        placed_at=utcnow(),
        items=[
            OrderItem(dish_id=i.dish_id, name=i.dish.name, unit_price=i.dish.price, quantity=i.quantity)
            for i in cart.items
        ],
    )
    session.add(order)
    cart.items.clear()
    session.flush()
    return order_out(order)


def order_out(order: Order) -> OrderOut:
    now = utcnow()
    status = simulator.current_status(order, now)
    stages = [
        StageOut(status=stage, at=at, reached=at <= now)
        for stage, at in simulator.timeline(order)
        if not order.cancelled_at or at <= order.cancelled_at
    ]
    if order.cancelled_at:
        stages.append(StageOut(status="CANCELLED", at=order.cancelled_at, reached=True))
    return OrderOut(
        order_id=order.id,
        status=status,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name,
        items=[
            CartLine(
                dish_id=i.dish_id,
                name=i.name,
                unit_price=i.unit_price,
                quantity=i.quantity,
                line_total=i.unit_price * i.quantity,
            )
            for i in order.items
        ],
        total=order.total,
        address=order.address,
        eta_minutes=order.prep_minutes + order.travel_minutes,
        placed_at=order.placed_at,
        can_cancel=status in simulator.CANCELLABLE,
        timeline=stages,
    )


def _orders(user: User):
    return (
        select(Order)
        .where(Order.user_id == user.id)
        .options(joinedload(Order.restaurant), selectinload(Order.items))
        .order_by(Order.placed_at.desc())
    )


def list_orders(session: Session, user: User, limit: int = 20) -> list[OrderOut]:
    return [order_out(o) for o in session.scalars(_orders(user).limit(limit))]


def _find(session: Session, user: User, order_id: str | None) -> Order:
    stmt = _orders(user)
    if order_id:
        stmt = stmt.where(Order.id == order_id.strip().upper())
    order = session.scalars(stmt.limit(1)).first()
    if not order:
        message = f"You have no order {order_id}." if order_id else "You have no orders yet."
        raise TwiggyError("ORDER_NOT_FOUND", message, 404)
    return order


def track_order(session: Session, user: User, order_id: str | None = None) -> OrderOut:
    """Without an id, returns the latest order."""
    return order_out(_find(session, user, order_id))


def cancel_order(session: Session, user: User, order_id: str) -> OrderOut:
    order = _find(session, user, order_id)
    status = simulator.current_status(order)
    if status not in simulator.CANCELLABLE:
        raise TwiggyError("CANNOT_CANCEL", f"This order is {status}, so it can't be cancelled.", 409)
    order.cancelled_at = utcnow()
    session.flush()
    return order_out(order)
