import json

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.config import PROJECT_ROOT
from app.database import Base, SessionLocal, engine
from app.models import Dish, Restaurant

BATCH_SIZE = 500


def seed() -> None:
    data_dir = PROJECT_ROOT / "data"
    restaurants_path = data_dir / "restaurants.json"
    dishes_path = data_dir / "dishes.json"

    with restaurants_path.open("r", encoding="utf-8") as f:
        restaurants_data = json.load(f)

    with dishes_path.open("r", encoding="utf-8") as f:
        dishes_data = json.load(f)

    restaurant_rows = [
        {
            "id": row["id"],
            "name": row["name"],
            "city": row["city"],
            "cuisine": row["cuisine"],
            "description": row.get("description", ""),
            "lat": row["lat"],
            "lng": row["lng"],
            "rating": row["rating"],
            "open_hours": row["open_hours"],
            "is_open": bool(row["is_open"]),
            "price_band": row["price_band"],
        }
        for row in restaurants_data
    ]

    dish_rows = [
        {
            "id": row["id"],
            "restaurant_id": row["restaurant_id"],
            "name": row["name"],
            "veg_type": row["veg_type"],
            "jain_friendly": bool(row["jain_friendly"]),
            "spice_level": row["spice_level"],
            "allergens": list(row.get("allergens", [])),
            "price": row["price"],
            "prep_minutes": row["prep_minutes"],
            "rating": row["rating"],
        }
        for row in dishes_data
    ]

    print("Creating tables if they do not exist...")
    Base.metadata.create_all(bind=engine)

    with SessionLocal() as db:
        print(f"Seeding {len(restaurant_rows)} restaurants...")
        r_stmt = insert(Restaurant).values(restaurant_rows)
        r_update_cols = {
            col: getattr(r_stmt.excluded, col)
            for col in restaurant_rows[0]
            if col != "id"
        }
        db.execute(
            r_stmt.on_conflict_do_update(index_elements=["id"], set_=r_update_cols)
        )
        db.commit()

        print(f"Seeding {len(dish_rows)} dishes in batches of {BATCH_SIZE}...")
        for start in range(0, len(dish_rows), BATCH_SIZE):
            batch = dish_rows[start : start + BATCH_SIZE]
            d_stmt = insert(Dish).values(batch)
            d_update_cols = {
                col: getattr(d_stmt.excluded, col)
                for col in batch[0]
                if col != "id"
            }
            db.execute(
                d_stmt.on_conflict_do_update(index_elements=["id"], set_=d_update_cols)
            )
            db.commit()
            print(f"  Seeded {start + len(batch)} / {len(dish_rows)} dishes")

        r_count = db.scalar(select(func.count()).select_from(Restaurant)) or 0
        d_count = db.scalar(select(func.count()).select_from(Dish)) or 0
        print(f"Done! Database now has {r_count} restaurants and {d_count} dishes.")


if __name__ == "__main__":
    seed()
