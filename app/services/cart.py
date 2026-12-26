"""The cart. One per user, from one restaurant at a time."""

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.errors import TwiggyError
from app.models import Cart, CartItem, Dish, User
from app.schemas import CartLine, CartOut
from app.services.catalog import travel_for
from app.services.guardrails import (
    Extra,
    require_dish_allowed,
    require_restaurant_can_deliver,
    second_yes_reasons,
    unknown_allergen_notes,
)

MAX_PER_DISH = 50


def load_cart(session: Session, user: User, lock: bool = False) -> Cart:
    stmt = (
        select(Cart)
        .where(Cart.user_id == user.id)
        .options(selectinload(Cart.items).joinedload(CartItem.dish).joinedload(Dish.restaurant))
        .execution_options(populate_existing=True)
    )
    # The lock makes two requests for the same cart wait for each other (Postgres).
    return session.scalars(stmt.with_for_update() if lock else stmt).one()


def cart_total(cart: Cart) -> int:
    return sum(item.dish.price * item.quantity for item in cart.items)


def cart_times(user: User, cart: Cart) -> tuple[int, int]:
    """(prep, travel). Dishes are cooked together, so the slowest one sets the prep time."""
    return max(i.dish.prep_minutes for i in cart.items), travel_for(user, cart.items[0].dish.restaurant)[1]


def cart_out(user: User, cart: Cart) -> CartOut:
    if not cart.items:
        return CartOut(notes=["The cart is empty."])
    restaurant = cart.items[0].dish.restaurant
    total = cart_total(cart)
    notes = second_yes_reasons(user, total) + unknown_allergen_notes(user)
    return CartOut(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        items=[
            CartLine(
                dish_id=i.dish_id,
                name=i.dish.name,
                unit_price=i.dish.price,
                quantity=i.quantity,
                line_total=i.dish.price * i.quantity,
            )
            for i in cart.items
        ],
        total=total,
        eta_minutes=sum(cart_times(user, cart)),
        notes=notes,
    )


def view_cart(session: Session, user: User) -> CartOut:
    return cart_out(user, load_cart(session, user))


def add_to_cart(
    session: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    replace_cart: bool = False,
    extra: Extra | None = None,
) -> CartOut:
    dish = session.scalar(
        select(Dish).where(Dish.id == dish_id.strip().upper()).options(joinedload(Dish.restaurant))
    )
    if not dish:
        raise TwiggyError("DISH_NOT_FOUND", f"There is no dish with id {dish_id}.", 404)
    if not 1 <= quantity <= MAX_PER_DISH:
        raise TwiggyError("BAD_QUANTITY", f"Quantity must be between 1 and {MAX_PER_DISH}.", 422)

    # Every check runs before the cart changes, so a refusal leaves it untouched.
    require_restaurant_can_deliver(user, dish.restaurant)
    require_dish_allowed(user, dish, extra)

    cart = load_cart(session, user, lock=True)
    if cart.items and cart.items[0].dish.restaurant_id != dish.restaurant_id:
        if not (replace_cart and cart.replace_asked):
            # Like second_yes: replace_cart only counts after we have refused once, so an assistant
            # can't empty the cart on its first try without the user hearing about it.
            cart.replace_asked = True
            session.commit()  # keep this even though we raise an error next
            in_cart = ", ".join(f"{i.quantity} x {i.dish.name}" for i in cart.items)
            raise TwiggyError(
                "DIFFERENT_RESTAURANT",
                f"{dish.name} is from {dish.restaurant.name}, but the cart has {in_cart} from "
                f"{cart.items[0].dish.restaurant.name}. A cart holds one restaurant. Nothing changed. Ask "
                "the user if they want to lose what is in the cart. Only if they say yes, call again with "
                "replace_cart=true.",
                409,
            )
        cart.items.clear()
        session.flush()

    existing = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing:
        if existing.quantity + quantity > MAX_PER_DISH:
            raise TwiggyError("BAD_QUANTITY", f"You can order at most {MAX_PER_DISH} of one dish.", 422)
        existing.quantity += quantity
    else:
        cart.items.append(CartItem(dish_id=dish.id, dish=dish, quantity=quantity))
    cart.replace_asked = False
    session.flush()
    return cart_out(user, cart)


def set_quantity(session: Session, user: User, dish_id: str, quantity: int) -> CartOut:
    """Change how many of a dish are in the cart. 0 removes it."""
    if not 0 <= quantity <= MAX_PER_DISH:
        raise TwiggyError("BAD_QUANTITY", f"Quantity must be between 0 and {MAX_PER_DISH}.", 422)
    cart = load_cart(session, user, lock=True)
    item = next((i for i in cart.items if i.dish_id == dish_id.strip().upper()), None)
    if not item:
        raise TwiggyError("NOT_IN_CART", f"{dish_id} is not in the cart.", 404)
    if quantity == 0:
        cart.items.remove(item)
    else:
        require_dish_allowed(user, item.dish)
        item.quantity = quantity
    session.flush()
    return cart_out(user, cart)


def clear_cart(session: Session, user: User) -> CartOut:
    cart = load_cart(session, user, lock=True)
    cart.items.clear()
    session.flush()
    return cart_out(user, cart)
