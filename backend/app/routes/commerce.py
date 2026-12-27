"""REST API routes for restaurants, menus, cart, orders, SSE tracking, and group carts."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.services import commerce
from app.services.group_cart import group_cart_store
from app.services.guardrails import GuardrailViolationError
from app.services.simulator import TERMINAL_STATUSES, event_broker

router = APIRouter(prefix="/api", tags=["commerce"])


class AddToCartRequest(BaseModel):
    dish_id: str
    quantity: int = 1
    replace_cart: bool = False


class PlaceOrderRequest(BaseModel):
    confirmation_id: str
    confirm_high_value: bool = False


class CreateGroupCartRequest(BaseModel):
    restaurant_id: str


class GroupCartItemRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1)

class GroupCartReadyRequest(BaseModel):
    ready: bool = True

def _handle_service_error(exc: Exception) -> HTTPException:
    if isinstance(exc, GuardrailViolationError):
        return HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        )
    if isinstance(exc, LookupError):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": str(exc)},
        )
    raise exc


@router.get("/restaurants")
async def list_restaurants_route(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    max_price: int | None = Query(default=None, ge=1),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_eta: int | None = Query(default=None, ge=1),
    query: str | None = Query(default=None),
    open_only: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    restaurants = await commerce.search_restaurants(
        db,
        current_user,
        city=city,
        cuisine=cuisine,
        veg_only=veg_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta=max_eta,
        query=query,
        open_only=open_only,
    )
    return {"count": len(restaurants), "restaurants": restaurants}


@router.get("/restaurants/{restaurant_id}/menu")
async def get_menu_route(
    restaurant_id: str,
    max_price: int | None = Query(default=None, ge=1),
    spice_level_min: int | None = Query(default=None, ge=0, le=5),
    spice_level_max: int | None = Query(default=None, ge=0, le=5),
    safe_only: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await commerce.get_menu(
            db,
            current_user,
            restaurant_id,
            max_price=max_price,
            spice_level_min=spice_level_min,
            spice_level_max=spice_level_max,
            safe_only=safe_only,
        )
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.get("/cart")
async def get_cart_route(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await commerce.view_cart(db, current_user)


@router.post("/cart/items")
async def add_to_cart_route(
    payload: AddToCartRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await commerce.add_to_cart(
            db,
            current_user,
            payload.dish_id,
            quantity=payload.quantity,
            replace_cart=payload.replace_cart,
        )
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.delete("/cart")
async def clear_cart_route(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await commerce.clear_cart(db, current_user)


@router.post("/orders/preview")
async def preview_order_route(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await commerce.preview_order(db, current_user)
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.post("/orders", status_code=status.HTTP_201_CREATED)
async def place_order_route(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await commerce.place_order(
            db,
            current_user,
            payload.confirmation_id,
            confirm_high_value=payload.confirm_high_value,
        )
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.get("/orders")
async def list_orders_route(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    orders = await commerce.list_orders(db, current_user)
    return {"count": len(orders), "orders": orders}


@router.get("/orders/{order_id}")
async def track_order_route(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await commerce.track_order(db, current_user, order_id)
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.post("/orders/{order_id}/cancel")
async def cancel_order_route(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await commerce.cancel_order(db, current_user, order_id)
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.get("/orders/{order_id}/stream")
async def stream_order_status_route(
    order_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Server-Sent Events (SSE) endpoint for real-time order status updates."""
    try:
        initial = await commerce.track_order(db, current_user, order_id)
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc

    async def _event_stream() -> AsyncGenerator[str, None]:
        queue = event_broker.subscribe(current_user.id)
        try:
            initial_payload = {
                "order_id": initial["order_id"],
                "restaurant_id": initial["restaurant_id"],
                "status": initial["status"],
                "eta_minutes": initial["eta_minutes"],
                "updated_at": initial["updated_at"],
            }
            yield f"event: status\ndata: {json.dumps(initial_payload)}\n\n"
            if initial["status"] in TERMINAL_STATUSES:
                return

            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue

                if event.get("order_id") != order_id:
                    continue

                yield f"event: status\ndata: {json.dumps(event)}\n\n"
                if event.get("status") in TERMINAL_STATUSES:
                    break
        finally:
            event_broker.unsubscribe(current_user.id, queue)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/group-cart", status_code=status.HTTP_201_CREATED)
async def create_group_cart_route(
    payload: CreateGroupCartRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await group_cart_store.create(db, current_user, payload.restaurant_id)
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.get("/group-cart/{code}")
async def get_group_cart_route(
    code: str,
    _current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return group_cart_store.get(code)
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.post("/group-cart/{code}/join")
async def join_group_cart_route(
    code: str,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return group_cart_store.join(current_user, code)
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.post("/group-cart/{code}/items")
async def add_group_cart_item_route(
    code: str,
    payload: GroupCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await group_cart_store.add_item(
            db,
            current_user,
            code,
            payload.dish_id,
            quantity=payload.quantity,
        )
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc

@router.post("/group-cart/{code}/ready")
async def set_group_cart_ready_route(
    code: str,
    payload: GroupCartReadyRequest,
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return group_cart_store.set_ready(current_user, code, ready=payload.ready)
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc


@router.post("/group-cart/{code}/sync-to-cart")
async def sync_group_cart_to_cart_route(
    code: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await group_cart_store.sync_to_host_cart(db, current_user, code)
    except (GuardrailViolationError, LookupError) as exc:
        raise _handle_service_error(exc) from exc