"""Order-status simulator.

An order's status is worked out from how long ago it was placed. There is no background
job to crash or fall behind, and it works on serverless hosting where nothing runs
between requests.
"""

from datetime import datetime, timedelta

from app.db import utcnow
from app.models import Order

STAGES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = ("PLACED", "ACCEPTED")

# Real seconds, not sped up, so there's always time to cancel.
ACCEPT_AFTER = 30
PREPARE_AFTER = 90


def timeline(order: Order) -> list[tuple[str, datetime]]:
    """When the order reaches each stage."""
    prep = order.prep_minutes * 60 / order.simulator_speed
    travel = order.travel_minutes * 60 / order.simulator_speed
    seconds = (0, ACCEPT_AFTER, PREPARE_AFTER, PREPARE_AFTER + prep, PREPARE_AFTER + prep + travel)
    return [(stage, order.placed_at + timedelta(seconds=s)) for stage, s in zip(STAGES, seconds, strict=True)]


def current_status(order: Order, now: datetime | None = None) -> str:
    if order.cancelled_at:
        return "CANCELLED"
    now = now or utcnow()
    return [stage for stage, at in timeline(order) if at <= now or stage == "PLACED"][-1]
