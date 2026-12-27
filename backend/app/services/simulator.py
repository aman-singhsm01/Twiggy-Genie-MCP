"""Background order lifecycle simulator and in-memory SSE pub-sub broker."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import settings
from app.db.models import Order
from app.db.session import AsyncSessionLocal

ORDER_PROGRESSION: tuple[str, ...] = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
)

TERMINAL_STATUSES: frozenset[str] = frozenset({"DELIVERED", "CANCELLED"})


class OrderEventBroker:
    """In-memory per-user asyncio.Queue pub-sub for live SSE order updates."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    def subscribe(self, user_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers[user_id].add(queue)
        return queue

    def unsubscribe(self, user_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        queues = self._subscribers.get(user_id)
        if not queues:
            return
        queues.discard(queue)
        if not queues:
            self._subscribers.pop(user_id, None)

    def publish(self, user_id: str, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(user_id, ())):
            queue.put_nowait(event)


class OrderSimulator:
    """Manages async background tasks that advance orders through lifecycle states."""

    def __init__(self, broker: OrderEventBroker) -> None:
        self._broker = broker
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def start_order_simulation(
        self,
        order_id: str,
        user_id: str,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        step_seconds: float | None = None,
    ) -> asyncio.Task[None]:
        """Launch a background task advancing an order every `step_seconds`."""
        self.cancel_simulation(order_id)
        factory = session_factory or AsyncSessionLocal
        default_interval = settings.SIMULATOR_STEP_SECONDS if step_seconds is None else step_seconds
        cancellable_interval = (
            settings.SIMULATOR_CANCELLABLE_STEP_SECONDS if step_seconds is None else step_seconds
        )

        task = asyncio.create_task(
            self._run_progression(order_id, user_id, factory, default_interval, cancellable_interval),
            name=f"order-sim-{order_id}",
        )
        self._tasks[order_id] = task
        task.add_done_callback(lambda _t: self._tasks.pop(order_id, None))
        return task

    def cancel_simulation(self, order_id: str) -> None:
        task = self._tasks.pop(order_id, None)
        if task is not None and not task.done():
            task.cancel()

    async def cancel_all(self) -> None:
        tasks = list(self._tasks.values())
        self._tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _run_progression(
        self,
        order_id: str,
        user_id: str,
        session_factory: async_sessionmaker[AsyncSession],
        step_seconds: float,
        cancellable_step_seconds: float,
    ) -> None:
        # Cancellable transitions: PLACED -> ACCEPTED (15s), ACCEPTED -> PREPARING (15s)
        # Remaining transitions: PREPARING -> OUT_FOR_DELIVERY (10s), OUT_FOR_DELIVERY -> DELIVERED (10s)
        cancellable_targets = {"ACCEPTED", "PREPARING"}
        try:
            for next_status in ORDER_PROGRESSION[1:]:
                wait_time = (
                    cancellable_step_seconds
                    if next_status in cancellable_targets
                    else step_seconds
                )
                await asyncio.sleep(wait_time)
                async with session_factory() as session:
                    result = await session.execute(select(Order).where(Order.id == order_id))
                    order = result.scalar_one_or_none()
                    if order is None or order.status in TERMINAL_STATUSES:
                        return

                    # Only advance forward along ORDER_PROGRESSION.
                    if order.status in ORDER_PROGRESSION:
                        current_idx = ORDER_PROGRESSION.index(order.status)
                        target_idx = ORDER_PROGRESSION.index(next_status)
                        if target_idx <= current_idx:
                            continue

                    now = datetime.now(timezone.utc)
                    order.status = next_status
                    order.updated_at = now
                    await session.commit()

                    self._broker.publish(
                        user_id,
                        {
                            "order_id": order.id,
                            "restaurant_id": order.restaurant_id,
                            "status": order.status,
                            "eta_minutes": order.eta_minutes,
                            "updated_at": now.isoformat(),
                        },
                    )
        except asyncio.CancelledError:
            return


event_broker = OrderEventBroker()
order_simulator = OrderSimulator(event_broker)
