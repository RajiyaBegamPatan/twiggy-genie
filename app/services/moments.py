"""Which dishes suit the time of day or the weather.

The dataset doesn't say when a dish is usually eaten, so these lists are our own choice.
Every city has at least one open restaurant for each of them.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from app.db import utcnow

INDIA = timezone(timedelta(hours=5, minutes=30))  # the whole country, all year

GoodFor = Literal["now", "breakfast", "lunch", "snack", "dinner", "late_night", "rainy_day", "hot_day"]

DISHES = {
    "breakfast": [
        "Idli Sambar", "Medu Vada", "Masala Dosa", "Mysore Masala Dosa", "Rava Upma",
        "Aloo Paratha",
    ],
    "lunch": [
        "Veg Thali", "Lemon Rice", "Jeera Rice", "Chole Bhature", "Dal Makhani",
        "Paneer Butter Masala", "Butter Chicken", "Rogan Josh", "Prawn Curry",
        "Grilled Chicken Bowl", "Paneer Tikka Salad", "Veg Dum Biryani", "Paneer Biryani",
        "Egg Biryani", "Hyderabadi Chicken Biryani", "Mutton Biryani",
    ],
    "snack": [
        "Vada Pav", "Pani Puri", "Bhel Puri", "Dabeli", "Pav Bhaji", "Sprouts Chaat", "Medu Vada",
        "Chicken Kathi Roll", "Veg Manchurian",
    ],
    "dinner": [
        "Paneer Butter Masala", "Kadai Paneer", "Dal Makhani", "Butter Chicken", "Rogan Josh",
        "Crab Masala", "Chettinad Chicken", "Kung Pao Chicken", "Veg Hakka Noodles",
        "Chilli Paneer", "Masala Dosa", "Millet Khichdi", "Veg Thali", "Veg Dum Biryani",
        "Paneer Biryani", "Egg Biryani", "Hyderabadi Chicken Biryani", "Mutton Biryani",
    ],
    "late_night": [
        "Millet Khichdi", "Idli Sambar", "Veg Hakka Noodles", "Egg Fried Rice",
        "Chicken Kathi Roll", "Pav Bhaji",
    ],
    "rainy_day": [
        "Pav Bhaji", "Vada Pav", "Medu Vada", "Veg Manchurian", "Chilli Paneer", "Chole Bhature",
        "Masala Dosa", "Millet Khichdi", "Chicken Kathi Roll", "Fish Fry",
    ],
    "hot_day": [
        "Fruit Custard", "Rasmalai", "Quinoa Salad", "Sprouts Chaat", "Paneer Tikka Salad",
        "Bhel Puri", "Lemon Rice",
    ],
}  # fmt: skip

# From this hour, in India
MEALS = [
    (0, "late_night"),
    (5, "breakfast"),
    (11, "lunch"),
    (16, "snack"),
    (19, "dinner"),
    (23, "late_night"),
]


def meal_at(moment: datetime | None = None) -> str:
    hour = (moment or utcnow()).astimezone(INDIA).hour
    return [meal for start, meal in MEALS if start <= hour][-1]


def clock(moment: datetime | None = None) -> str:
    """'8:15 PM'"""
    return (moment or utcnow()).astimezone(INDIA).strftime("%I:%M %p").lstrip("0")


def suits(dish_name: str, occasion: str) -> bool:
    """'Masala Dosa (Large)' suits breakfast, because Masala Dosa does."""
    return re.sub(r" \(.*\)$", "", dish_name) in DISHES[occasion]
