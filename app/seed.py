"""Create the tables and load the Twiggy dataset. Safe to run more than once.

Run with:  python -m app.seed
"""

import json
from pathlib import Path

from sqlalchemy import func, insert, select

from app.db import Base, engine, session_scope
from app.models import Dish, Restaurant

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def seed() -> None:
    Base.metadata.create_all(engine)
    with session_scope() as session:
        for model, filename in ((Restaurant, "restaurants.json"), (Dish, "dishes.json")):
            if session.scalar(select(func.count()).select_from(model)):
                continue
            rows = json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))
            session.execute(insert(model), rows)
            print(f"Loaded {len(rows)} {model.__tablename__}")


if __name__ == "__main__":
    seed()
