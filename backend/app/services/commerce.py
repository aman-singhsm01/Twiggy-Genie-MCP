"""Shared async commerce service layer for Twiggy Genie.

Reused by both REST routes and the FastMCP server so all business logic,
ETA calculations, and code-level guardrails have a single source of truth.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.db.models import CartItem, Dish, Order, OrderConfirmation, Restaurant, User
from app.services.guardrails import (
    HIGH_VALUE_THRESHOLD,
    GuardrailViolationError,
    check_dish_safety,
    sanitize_restaurant_text,
    validate_allergens,
    validate_diet,
    validate_restaurant_open,
)
from app.services.simulator import event_broker, order_simulator

DELIVERY_FEE = 30
CONFIRMATION_TTL_MINUTES = 5
CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED"})


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calculate great-circle distance in kilometers between two WGS84 coordinates."""
    earth_radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return earth_radius_km * c


def compute_travel_minutes(
    user_lat: float, user_lng: float, rest_lat: float, rest_lng: float
) -> int:
    """Compute travel time in minutes: max(5, round(distance_km * 3.5))."""
    distance_km = haversine_km(user_lat, user_lng, rest_lat, rest_lng)
    return max(5, round(distance_km * 3.5))


def compute_delivery_eta(
    prep_minutes: int,
    user_lat: float,
    user_lng: float,
    rest_lat: float,
    rest_lng: float,
) -> int:
    """Compute total delivery ETA = prep_minutes + travel_minutes."""
    return int(prep_minutes) + compute_travel_minutes(user_lat, user_lng, rest_lat, rest_lng)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _effective_delivery_address(user: User) -> str:
    """Always derive delivery address from the authenticated user's profile."""
    address = (user.address or "").strip()
    if address:
        return address
    city = (user.city or "Bengaluru").strip()
    return f"{city} City Center"


def _serialize_restaurant(
    restaurant: Restaurant,
    user: User,
    *,
    prep_minutes: int | None = None,
) -> dict[str, Any]:
    distance_km = round(haversine_km(user.lat, user.lng, restaurant.lat, restaurant.lng), 2)
    travel_minutes = max(5, round(distance_km * 3.5))
    avg_prep = prep_minutes if prep_minutes is not None else 20
    return {
        "id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        "description": sanitize_restaurant_text(restaurant.description),
        "lat": restaurant.lat,
        "lng": restaurant.lng,
        "rating": restaurant.rating,
        "open_hours": restaurant.open_hours,
        "is_open": bool(restaurant.is_open),
        "price_band": restaurant.price_band,
        "distance_km": distance_km,
        "travel_minutes": travel_minutes,
        "eta_minutes": int(avg_prep) + travel_minutes,
    }


def _serialize_order(
    order: Order,
    restaurant_name: str | None = None,
    *,
    is_group_order: bool = False,
) -> dict[str, Any]:
    return {
        "order_id": order.id,
        "user_id": order.user_id,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": restaurant_name,
        "items": order.items,
        "total_amount": order.total_amount,
        "delivery_address": order.delivery_address,
        "eta_minutes": order.eta_minutes,
        "status": order.status,
        "is_group_order": is_group_order,
        "created_at": _as_utc(order.created_at).isoformat(),
        "updated_at": _as_utc(order.updated_at).isoformat(),
    }


async def search_restaurants(
    db: AsyncSession,
    user: User,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: int | None = None,
    query: str | None = None,
    open_only: bool = True,
) -> list[dict[str, Any]]:
    """Search restaurants with accurate filters, ETA computation, and text sanitization."""
    stmt = select(Restaurant).options(selectinload(Restaurant.dishes))

    effective_city = user.city if city is None else city
    if effective_city and effective_city.strip().lower() not in ("", "all"):
        stmt = stmt.where(func.lower(Restaurant.city) == effective_city.strip().lower())

    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))

    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= float(min_rating))

    if cuisine and cuisine.strip():
        stmt = stmt.where(func.lower(Restaurant.cuisine).contains(cuisine.strip().lower()))

    result = await db.execute(stmt)
    restaurants = list(result.scalars().all())

    q_norm = query.strip().lower() if query and query.strip() else None
    matched: list[dict[str, Any]] = []

    for rest in restaurants:
        dishes = list(rest.dishes)
        sanitized_desc = sanitize_restaurant_text(rest.description)

        # Dish-level constraints for veg_only and max_price.
        qualifying_dishes = dishes
        if veg_only:
            qualifying_dishes = [d for d in qualifying_dishes if d.veg_type == "veg"]
        if max_price is not None:
            qualifying_dishes = [d for d in qualifying_dishes if d.price <= int(max_price)]
        if (veg_only or max_price is not None) and not qualifying_dishes:
            continue

        if q_norm:
            in_rest = (
                q_norm in rest.name.lower()
                or q_norm in rest.cuisine.lower()
                or q_norm in sanitized_desc.lower()
                or q_norm == rest.id.lower()
            )
            in_dishes = any(q_norm in d.name.lower() for d in qualifying_dishes)
            if not (in_rest or in_dishes):
                continue

        prep_pool = qualifying_dishes or dishes
        avg_prep = round(sum(d.prep_minutes for d in prep_pool) / len(prep_pool)) if prep_pool else 20
        serialized = _serialize_restaurant(rest, user, prep_minutes=avg_prep)

        if max_eta is not None and serialized["eta_minutes"] > int(max_eta):
            continue

        matched.append(serialized)

    matched.sort(key=lambda item: (-item["rating"], item["eta_minutes"], item["id"]))
    return matched


async def get_menu(
    db: AsyncSession,
    user: User,
    restaurant_id: str,
    *,
    max_price: int | None = None,
    spice_level_min: int | None = None,
    spice_level_max: int | None = None,
    safe_only: bool = False,
) -> dict[str, Any]:
    """Return sanitized restaurant metadata and filtered menu with per-dish ETA and safety info."""
    stmt = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id)
    )
    result = await db.execute(stmt)
    restaurant = result.scalar_one_or_none()
    if restaurant is None:
        raise LookupError(f"Restaurant '{restaurant_id}' not found.")

    travel_minutes = compute_travel_minutes(user.lat, user.lng, restaurant.lat, restaurant.lng)
    dishes_sorted = sorted(restaurant.dishes, key=lambda d: d.id)
    avg_prep = (
        round(sum(d.prep_minutes for d in dishes_sorted) / len(dishes_sorted))
        if dishes_sorted
        else 20
    )

    menu_items: list[dict[str, Any]] = []
    for dish in dishes_sorted:
        if max_price is not None and dish.price > int(max_price):
            continue
        if spice_level_min is not None and dish.spice_level < int(spice_level_min):
            continue
        if spice_level_max is not None and dish.spice_level > int(spice_level_max):
            continue

        is_safe, warnings = check_dish_safety(user, dish)
        if safe_only and not is_safe:
            continue

        menu_items.append(
            {
                "id": dish.id,
                "restaurant_id": dish.restaurant_id,
                "name": dish.name,
                "veg_type": dish.veg_type,
                "jain_friendly": bool(dish.jain_friendly),
                "spice_level": dish.spice_level,
                "allergens": list(dish.allergens or []),
                "price": dish.price,
                "prep_minutes": dish.prep_minutes,
                "rating": dish.rating,
                "eta_minutes": dish.prep_minutes + travel_minutes,
                "is_safe_for_user": is_safe,
                "safety_warnings": warnings,
            }
        )

    return {
        "restaurant": _serialize_restaurant(restaurant, user, prep_minutes=avg_prep),
        "dishes": menu_items,
    }


async def _load_user_cart_rows(db: AsyncSession, user_id: str) -> list[CartItem]:
    stmt = (
        select(CartItem)
        .options(selectinload(CartItem.dish), selectinload(CartItem.restaurant))
        .where(CartItem.user_id == user_id)
        .order_by(CartItem.dish_id.asc())
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


def _build_cart_snapshot(cart_rows: list[CartItem]) -> list[dict[str, Any]]:
    snapshot: list[dict[str, Any]] = []
    for row in sorted(cart_rows, key=lambda r: r.dish_id):
        snapshot.append(
            {
                "dish_id": row.dish_id,
                "name": row.dish.name,
                "price": int(row.dish.price),
                "quantity": int(row.quantity),
                "line_total": int(row.dish.price) * int(row.quantity),
            }
        )
    return snapshot


async def view_cart(db: AsyncSession, user: User) -> dict[str, Any]:
    """Return the authenticated user's isolated cart with totals and ETA."""
    cart_rows = await _load_user_cart_rows(db, user.id)
    if not cart_rows:
        return {
            "restaurant": None,
            "items": [],
            "subtotal": 0,
            "delivery_fee": 0,
            "total_amount": 0,
            "eta_minutes": 0,
        }

    restaurant = cart_rows[0].restaurant
    max_prep = max(row.dish.prep_minutes for row in cart_rows)
    eta_minutes = compute_delivery_eta(max_prep, user.lat, user.lng, restaurant.lat, restaurant.lng)
    items = _build_cart_snapshot(cart_rows)
    subtotal = sum(item["line_total"] for item in items)
    delivery_fee = DELIVERY_FEE
    total_amount = subtotal + delivery_fee

    return {
        "restaurant": _serialize_restaurant(restaurant, user, prep_minutes=max_prep),
        "items": items,
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "total_amount": total_amount,
        "eta_minutes": eta_minutes,
    }


async def clear_cart(db: AsyncSession, user: User) -> dict[str, Any]:
    """Remove all items from the authenticated user's cart."""
    await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    await db.commit()
    return await view_cart(db, user)


async def add_to_cart(
    db: AsyncSession,
    user: User,
    dish_id: str,
    *,
    quantity: int = 1,
    replace_cart: bool = False,
) -> dict[str, Any]:
    """Add, update, or remove a dish in the user's cart with strict code-level guardrails."""
    stmt = select(Dish).options(selectinload(Dish.restaurant)).where(Dish.id == dish_id)
    result = await db.execute(stmt)
    dish = result.scalar_one_or_none()
    if dish is None:
        raise LookupError(f"Dish '{dish_id}' not found.")

    if quantity <= 0:
        await db.execute(
            delete(CartItem).where(CartItem.user_id == user.id, CartItem.dish_id == dish_id)
        )
        await db.commit()
        return await view_cart(db, user)

    # Code-level safety guardrails — always enforced before mutating the cart.
    validate_restaurant_open(dish.restaurant)
    validate_diet(user.diet, dish)
    validate_allergens(user.allergens, dish)

    existing_rows = await _load_user_cart_rows(db, user.id)
    if existing_rows and existing_rows[0].restaurant_id != dish.restaurant_id:
        if replace_cart:
            await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
            await db.flush()
            existing_rows = []
        else:
            existing_rest = existing_rows[0].restaurant
            raise GuardrailViolationError(
                f"Your cart currently contains items from '{existing_rest.name}' ({existing_rest.id}). "
                "Pass replace_cart=True to clear your cart and start an order from a different restaurant.",
                code="MIXED_RESTAURANT_CART",
            )

    existing_item = next((row for row in existing_rows if row.dish_id == dish.id), None)
    if existing_item is not None:
        existing_item.quantity += int(quantity)
    else:
        db.add(
            CartItem(
                user_id=user.id,
                dish_id=dish.id,
                restaurant_id=dish.restaurant_id,
                quantity=int(quantity),
            )
        )

    await db.commit()
    return await view_cart(db, user)


async def preview_order(db: AsyncSession, user: User) -> dict[str, Any]:
    """Validate cart and create a 5-minute OrderConfirmation snapshot."""
    cart_rows = await _load_user_cart_rows(db, user.id)
    if not cart_rows:
        raise GuardrailViolationError(
            "Cannot preview order: your cart is empty.",
            code="EMPTY_CART",
        )

    restaurant = cart_rows[0].restaurant
    validate_restaurant_open(restaurant)

    # Re-validate every item in case the user updated diet/allergens after adding to cart.
    for row in cart_rows:
        validate_diet(user.diet, row.dish)
        validate_allergens(user.allergens, row.dish)

    snapshot = _build_cart_snapshot(cart_rows)
    subtotal = sum(item["line_total"] for item in snapshot)
    delivery_fee = DELIVERY_FEE
    total_amount = subtotal + delivery_fee
    max_prep = max(row.dish.prep_minutes for row in cart_rows)
    eta_minutes = compute_delivery_eta(max_prep, user.lat, user.lng, restaurant.lat, restaurant.lng)
    requires_high_value_confirm = total_amount > HIGH_VALUE_THRESHOLD
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=CONFIRMATION_TTL_MINUTES)

    confirmation = OrderConfirmation(
        user_id=user.id,
        restaurant_id=restaurant.id,
        cart_snapshot=snapshot,
        total_amount=total_amount,
        requires_high_value_confirm=requires_high_value_confirm,
        expires_at=expires_at,
        used=False,
    )
    db.add(confirmation)
    await db.commit()
    await db.refresh(confirmation)

    return {
        "confirmation_id": confirmation.id,
        "restaurant_id": restaurant.id,
        "restaurant_name": restaurant.name,
        "items": snapshot,
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "total_amount": total_amount,
        "delivery_address": _effective_delivery_address(user),
        "eta_minutes": eta_minutes,
        "requires_high_value_confirm": requires_high_value_confirm,
        "expires_at": _as_utc(confirmation.expires_at).isoformat(),
    }


async def place_order(
    db: AsyncSession,
    user: User,
    confirmation_id: str,
    *,
    confirm_high_value: bool = False,
    start_simulator: bool = True,
    simulator_step_seconds: float | None = None,
) -> dict[str, Any]:
    """Validate an OrderConfirmation token, enforce high-value confirmation, and place the order."""
    if not confirmation_id or not confirmation_id.strip():
        raise GuardrailViolationError(
            "A valid confirmation_id from preview_order is required before placing an order.",
            code="INVALID_CONFIRMATION",
        )

    result = await db.execute(
        select(OrderConfirmation).where(OrderConfirmation.id == confirmation_id.strip())
    )
    confirmation = result.scalar_one_or_none()
    if confirmation is None or confirmation.user_id != user.id:
        raise GuardrailViolationError(
            "Invalid confirmation_id: confirmation not found for this user.",
            code="INVALID_CONFIRMATION",
        )

    if confirmation.used:
        raise GuardrailViolationError(
            "This confirmation_id has already been used. Please call preview_order again.",
            code="INVALID_CONFIRMATION",
        )

    now = datetime.now(timezone.utc)
    if _as_utc(confirmation.expires_at) <= now:
        raise GuardrailViolationError(
            "This confirmation_id has expired. Please call preview_order to generate a fresh confirmation.",
            code="CONFIRMATION_EXPIRED",
        )

    cart_rows = await _load_user_cart_rows(db, user.id)
    if not cart_rows:
        raise GuardrailViolationError(
            "Cannot place order: your cart is empty.",
            code="EMPTY_CART",
        )

    restaurant = cart_rows[0].restaurant
    validate_restaurant_open(restaurant)
    for row in cart_rows:
        validate_diet(user.diet, row.dish)
        validate_allergens(user.allergens, row.dish)

    current_snapshot = _build_cart_snapshot(cart_rows)
    current_total = sum(item["line_total"] for item in current_snapshot) + DELIVERY_FEE

    if (
        restaurant.id != confirmation.restaurant_id
        or current_snapshot != confirmation.cart_snapshot
        or current_total != confirmation.total_amount
    ):
        raise GuardrailViolationError(
            "Your cart has changed since preview_order was called. Please preview the order again.",
            code="CART_CHANGED",
        )

    if confirmation.total_amount > HIGH_VALUE_THRESHOLD and not confirm_high_value:
        raise GuardrailViolationError(
            f"High-value order confirmation required: this order totals ₹{confirmation.total_amount}, "
            f"which exceeds ₹{HIGH_VALUE_THRESHOLD}. Please explicitly re-confirm with confirm_high_value=True.",
            code="HIGH_VALUE_CONFIRMATION_REQUIRED",
        )

    max_prep = max(row.dish.prep_minutes for row in cart_rows)
    eta_minutes = compute_delivery_eta(max_prep, user.lat, user.lng, restaurant.lat, restaurant.lng)
    order_id = f"ORD-{uuid.uuid4().hex[:8].upper()}"

    confirmation.used = True
    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=restaurant.id,
        items=current_snapshot,
        total_amount=current_total,
        delivery_address=_effective_delivery_address(user),
        eta_minutes=eta_minutes,
        status="PLACED",
        created_at=now,
        updated_at=now,
    )
    db.add(order)
    await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    await db.commit()
    await db.refresh(order)

    # Lock any active group cart hosted by this user for this restaurant as ORDERED
    from app.services.group_cart import group_cart_store

    locked_group = group_cart_store.mark_ordered_for_host(user.id, restaurant.id, order.id)

    event_broker.publish(
        user.id,
        {
            "order_id": order.id,
            "restaurant_id": order.restaurant_id,
            "status": order.status,
            "eta_minutes": order.eta_minutes,
            "updated_at": _as_utc(order.updated_at).isoformat(),
        },
    )

    if start_simulator:
        bound_factory = async_sessionmaker(
            bind=AsyncEngine(db.get_bind()),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        order_simulator.start_order_simulation(
            order.id,
            user.id,
            session_factory=bound_factory,
            step_seconds=simulator_step_seconds,
        )

    return _serialize_order(
        order,
        restaurant_name=restaurant.name,
        is_group_order=locked_group is not None,
    )


async def list_orders(db: AsyncSession, user: User) -> list[dict[str, Any]]:
    """List personal orders and any group orders where the user was a member."""
    from app.services.group_cart import group_cart_store

    member_order_ids = group_cart_store.get_member_order_ids(user.id)
    if member_order_ids:
        condition = or_(Order.user_id == user.id, Order.id.in_(member_order_ids))
    else:
        condition = Order.user_id == user.id

    stmt = (
        select(Order)
        .options(selectinload(Order.restaurant))
        .where(condition)
        .order_by(Order.created_at.desc())
    )
    result = await db.execute(stmt)
    orders = list(result.scalars().all())

    serialized: list[dict[str, Any]] = []
    for o in orders:
        if o.status == "DELIVERED":
            group_cart_store.remove_by_order_id(o.id)
        serialized.append(
            _serialize_order(
                o,
                restaurant_name=o.restaurant.name if o.restaurant else None,
                is_group_order=group_cart_store.is_group_order(o.id),
            )
        )
    return serialized


async def track_order(db: AsyncSession, user: User, order_id: str) -> dict[str, Any]:
    """Return the latest status and details for a user's personal or group order."""
    from app.services.group_cart import group_cart_store

    member_order_ids = group_cart_store.get_member_order_ids(user.id)
    stmt = (
        select(Order)
        .options(selectinload(Order.restaurant))
        .where(Order.id == order_id)
    )
    result = await db.execute(stmt)
    order = result.scalar_one_or_none()
    if order is None or (order.user_id != user.id and order.id not in member_order_ids):
        raise LookupError(f"Order '{order_id}' not found.")

    if order.status == "DELIVERED":
        group_cart_store.remove_by_order_id(order.id)

    return _serialize_order(
        order,
        restaurant_name=order.restaurant.name if order.restaurant else None,
        is_group_order=group_cart_store.is_group_order(order.id),
    )


async def cancel_order(db: AsyncSession, user: User, order_id: str) -> dict[str, Any]:
    """Cancel a user's order if it is still in PLACED or ACCEPTED status."""
    stmt = (
        select(Order)
        .options(selectinload(Order.restaurant))
        .where(Order.id == order_id, Order.user_id == user.id)
    )
    result = await db.execute(stmt)
    order = result.scalar_one_or_none()
    if order is None:
        raise LookupError(f"Order '{order_id}' not found.")

    if order.status not in CANCELLABLE_STATUSES:
        raise GuardrailViolationError(
            f"Order '{order.id}' cannot be cancelled because its status is '{order.status}'. "
            "Orders can only be cancelled while PLACED or ACCEPTED.",
            code="ORDER_NOT_CANCELLABLE",
        )

    now = datetime.now(timezone.utc)
    order.status = "CANCELLED"
    order.updated_at = now
    await db.commit()
    await db.refresh(order)

    from app.services.group_cart import group_cart_store

    group_cart_store.remove_by_order_id(order.id)

    order_simulator.cancel_simulation(order.id)
    event_broker.publish(
        user.id,
        {
            "order_id": order.id,
            "restaurant_id": order.restaurant_id,
            "status": order.status,
            "eta_minutes": order.eta_minutes,
            "updated_at": _as_utc(order.updated_at).isoformat(),
        },
    )

    return _serialize_order(
        order,
        restaurant_name=order.restaurant.name if order.restaurant else None,
        is_group_order=group_cart_store.is_group_order(order.id),
    )