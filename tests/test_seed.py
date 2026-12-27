"""Tests for idempotent restaurant and dish seeding."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db import seed as seed_module
from app.db.models import Base, Dish, Restaurant


@pytest.mark.asyncio
async def test_seed_is_idempotent_and_preserves_ids_and_zero_spice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "dataset"
    data_dir.mkdir()

    (data_dir / "restaurants.json").write_text(
        json.dumps(
            [
                {
                    "id": "R001",
                    "name": "Spice Route",
                    "city": "Bengaluru",
                    "cuisine": "South Indian",
                    "description": "Classic dosas",
                    "lat": 12.9716,
                    "lng": 77.5946,
                    "rating": 4.5,
                    "open_hours": "08:00-22:00",
                    "is_open": True,
                    "price_band": 2,
                }
            ]
        ),
        encoding="utf-8",
    )
    (data_dir / "dishes.json").write_text(
        json.dumps(
            [
                {
                    "id": "D0001",
                    "restaurant_id": "R001",
                    "name": "Plain Idli",
                    "veg_type": "veg",
                    "jain_friendly": True,
                    "spice_level": 0,
                    "allergens": [],
                    "price": 90,
                    "prep_minutes": 10,
                    "rating": 4.6,
                }
            ]
        ),
        encoding="utf-8",
    )

    db_file = tmp_path / "seed_test.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    test_session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async def _test_init_db() -> None:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    monkeypatch.setattr(seed_module, "AsyncSessionLocal", test_session_factory)
    monkeypatch.setattr(seed_module, "init_db", _test_init_db)

    r_count_1, d_count_1 = await seed_module.seed_database(data_dir=data_dir)
    r_count_2, d_count_2 = await seed_module.seed_database(data_dir=data_dir)

    assert (r_count_1, d_count_1) == (1, 1)
    assert (r_count_2, d_count_2) == (1, 1)

    async with test_session_factory() as session:
        restaurant = (
            await session.execute(select(Restaurant).where(Restaurant.id == "R001"))
        ).scalar_one()
        dish = (await session.execute(select(Dish).where(Dish.id == "D0001"))).scalar_one()
        assert restaurant.id == "R001"
        assert dish.id == "D0001"
        assert dish.spice_level == 0
        assert dish.jain_friendly is True

    await test_engine.dispose()
