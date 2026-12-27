"""Idempotent database seeder for Twiggy Genie restaurants and dishes."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import REPO_ROOT
from app.db.models import Dish, Restaurant
from app.db.session import AsyncSessionLocal, init_db


def _resolve_dataset_dir(data_dir: Path | str | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir).resolve()
    env_dir = os.environ.get("TWIGGY_DATA_DIR")
    if env_dir:
        return Path(env_dir).resolve()
    return (REPO_ROOT / "twiggy_genie_v1").resolve()


def _load_records(path: Path, wrapper_key: str) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(
            f"Dataset file not found: {path}. "
            f"Place restaurants.json and dishes.json inside {path.parent}."
        )
    with path.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict) and isinstance(payload.get(wrapper_key), list):
        return payload[wrapper_key]
    raise ValueError(f"Unexpected JSON structure in {path}")


def _to_restaurant(row: dict[str, Any]) -> Restaurant:
    return Restaurant(
        id=str(row["id"]),
        name=str(row["name"]),
        city=str(row["city"]),
        cuisine=str(row["cuisine"]),
        description=str(row.get("description", "")),
        lat=float(row["lat"]),
        lng=float(row["lng"]),
        rating=float(row["rating"]),
        open_hours=str(row.get("open_hours", row.get("opening_hours", ""))),
        is_open=bool(row.get("is_open", True)),
        price_band=int(row.get("price_band", 2)),
    )


def _to_dish(row: dict[str, Any]) -> Dish:
    raw_spice = row.get("spice_level")
    spice_level = int(raw_spice) if raw_spice is not None else 0
    raw_allergens = row.get("allergens")
    allergens = list(raw_allergens) if isinstance(raw_allergens, list) else []

    return Dish(
        id=str(row["id"]),
        restaurant_id=str(row["restaurant_id"]),
        name=str(row["name"]),
        veg_type=str(row["veg_type"]),
        jain_friendly=bool(row.get("jain_friendly", False)),
        spice_level=spice_level,
        allergens=allergens,
        price=int(row["price"]),
        prep_minutes=int(row.get("prep_minutes", 20)),
        rating=float(row.get("rating", 4.0)),
    )


async def _seed_with_session(
    session: AsyncSession,
    restaurants_raw: list[dict[str, Any]],
    dishes_raw: list[dict[str, Any]],
) -> tuple[int, int]:
    existing_restaurants = int(
        (await session.execute(select(func.count(Restaurant.id)))).scalar_one()
    )
    existing_dishes = int(
        (await session.execute(select(func.count(Dish.id)))).scalar_one()
    )

    if existing_restaurants == 0 and existing_dishes == 0:
        session.add_all([_to_restaurant(row) for row in restaurants_raw])
        await session.flush()
        session.add_all([_to_dish(row) for row in dishes_raw])
        await session.commit()
    else:
        for row in restaurants_raw:
            await session.merge(_to_restaurant(row))
        await session.flush()

        for row in dishes_raw:
            await session.merge(_to_dish(row))
        await session.commit()

    restaurant_count = int(
        (await session.execute(select(func.count(Restaurant.id)))).scalar_one()
    )
    dish_count = int(
        (await session.execute(select(func.count(Dish.id)))).scalar_one()
    )
    return restaurant_count, dish_count


async def seed_database(
    data_dir: Path | str | None = None,
    *,
    session: AsyncSession | None = None,
) -> tuple[int, int]:
    """Idempotently seed restaurants and dishes, returning (restaurant_count, dish_count)."""
    dataset_dir = _resolve_dataset_dir(data_dir)
    restaurants_raw = _load_records(dataset_dir / "restaurants.json", "restaurants")
    dishes_raw = _load_records(dataset_dir / "dishes.json", "dishes")

    if session is not None:
        return await _seed_with_session(session, restaurants_raw, dishes_raw)

    await init_db()
    async with AsyncSessionLocal() as own_session:
        return await _seed_with_session(own_session, restaurants_raw, dishes_raw)


async def _main() -> None:
    restaurant_count, dish_count = await seed_database()
    print(f"Seeded {restaurant_count} restaurants and {dish_count} dishes successfully.")


if __name__ == "__main__":
    asyncio.run(_main())
