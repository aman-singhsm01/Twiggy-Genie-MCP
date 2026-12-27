"""User-scoped LangChain tools for the Twiggy Genie agent.

Exposes the exact same 8 Twiggy commerce tools as the MCP server, plus
`get_user_order_history` for preference memory, delegating directly to
`app.services.commerce` so all code-level guardrails are enforced identically.
"""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db import session as db_session_module
from app.db.models import User
from app.services import commerce
from app.services.guardrails import GuardrailViolationError


def _wrap_untrusted(text: str) -> str:
    """Wrap sanitized restaurant descriptions in explicit untrusted-data tags."""
    cleaned = (text or "").strip()
    return f"<untrusted_restaurant_data>{cleaned}</untrusted_restaurant_data>"


def _error_json(message: str, code: str = "ERROR") -> str:
    return json.dumps({"error": True, "code": code, "message": message}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Strict Pydantic input schemas for agent tools
# ---------------------------------------------------------------------------


class SearchRestaurantsInput(BaseModel):
    city: str | None = Field(default=None, description="City name to search; defaults to user's profile city.")
    cuisine: str | None = Field(default=None, description="Cuisine filter (case-insensitive substring).")
    veg_only: bool = Field(default=False, description="If true, only return restaurants offering vegetarian dishes.")
    max_price: int | None = Field(default=None, ge=1, description="Maximum dish price in INR.")
    min_rating: float | None = Field(default=None, ge=0.0, le=5.0, description="Minimum restaurant rating (0-5).")
    max_eta: int | None = Field(default=None, ge=1, description="Maximum estimated delivery time in minutes.")
    query: str | None = Field(default=None, description="Free-text search across restaurant name, cuisine, description, or dishes.")
    open_only: bool = Field(default=True, description="If true, only include currently open restaurants.")


class GetMenuInput(BaseModel):
    restaurant_id: str = Field(description="Exact restaurant ID (e.g., R001).")
    max_price: int | None = Field(default=None, ge=1, description="Maximum dish price in INR.")
    spice_level_min: int | None = Field(default=None, ge=0, le=5, description="Minimum spice level (0-5).")
    spice_level_max: int | None = Field(default=None, ge=0, le=5, description="Maximum spice level (0-5).")
    safe_only: bool = Field(default=False, description="If true, only return dishes safe for the user's diet and allergens.")


class AddToCartInput(BaseModel):
    dish_id: str = Field(description="Exact dish ID (e.g., D0001).")
    quantity: int = Field(default=1, description="Quantity to add; pass <= 0 to remove the dish from cart.")
    replace_cart: bool = Field(default=False, description="Set true to replace items if cart belongs to a different restaurant.")


class EmptyInput(BaseModel):
    pass


class PlaceOrderInput(BaseModel):
    confirmation_id: str = Field(description="Valid unexpired confirmation_id returned by preview_order.")
    confirm_high_value: bool = Field(
        default=False,
        description="Must be explicitly set to true when placing orders strictly above ₹2,000 after a second confirmation.",
    )


class OrderIdInput(BaseModel):
    order_id: str = Field(description="Order ID (e.g., ORD-XXXXXXXX) belonging to the authenticated user.")


class OrderHistoryInput(BaseModel):
    limit: int = Field(default=5, ge=1, le=20, description="Maximum number of recent orders to return.")


async def _load_fresh_user(user_id: str) -> User:
    async with db_session_module.AsyncSessionLocal() as db:
        result = await db.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if user is None:
            raise LookupError("Authenticated user not found.")
        return user


def build_user_tools(user: User) -> list[StructuredTool]:
    """Build the 8 Twiggy MCP commerce tools + order history helper scoped to `user`."""
    user_id = user.id

    async def _search_restaurants(
        city: str | None = None,
        cuisine: str | None = None,
        veg_only: bool = False,
        max_price: int | None = None,
        min_rating: float | None = None,
        max_eta: int | None = None,
        query: str | None = None,
        open_only: bool = True,
    ) -> str:
        async with db_session_module.AsyncSessionLocal() as db:
            fresh_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            try:
                restaurants = await commerce.search_restaurants(
                    db,
                    fresh_user,
                    city=city,
                    cuisine=cuisine,
                    veg_only=veg_only,
                    max_price=max_price,
                    min_rating=min_rating,
                    max_eta=max_eta,
                    query=query,
                    open_only=open_only,
                )
                wrapped: list[dict[str, Any]] = []
                for rest in restaurants:
                    item = dict(rest)
                    item["description"] = _wrap_untrusted(item.get("description", ""))
                    wrapped.append(item)
                return json.dumps({"count": len(wrapped), "restaurants": wrapped}, ensure_ascii=False)
            except GuardrailViolationError as exc:
                return _error_json(exc.message, exc.code)
            except LookupError as exc:
                return _error_json(str(exc), "NOT_FOUND")

    async def _get_menu(
        restaurant_id: str,
        max_price: int | None = None,
        spice_level_min: int | None = None,
        spice_level_max: int | None = None,
        safe_only: bool = False,
    ) -> str:
        async with db_session_module.AsyncSessionLocal() as db:
            fresh_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            try:
                menu = await commerce.get_menu(
                    db,
                    fresh_user,
                    restaurant_id,
                    max_price=max_price,
                    spice_level_min=spice_level_min,
                    spice_level_max=spice_level_max,
                    safe_only=safe_only,
                )
                menu = dict(menu)
                rest = dict(menu["restaurant"])
                rest["description"] = _wrap_untrusted(rest.get("description", ""))
                menu["restaurant"] = rest
                return json.dumps(menu, ensure_ascii=False)
            except GuardrailViolationError as exc:
                return _error_json(exc.message, exc.code)
            except LookupError as exc:
                return _error_json(str(exc), "NOT_FOUND")

    async def _add_to_cart(
        dish_id: str,
        quantity: int = 1,
        replace_cart: bool = False,
    ) -> str:
        async with db_session_module.AsyncSessionLocal() as db:
            fresh_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            try:
                cart = await commerce.add_to_cart(
                    db,
                    fresh_user,
                    dish_id,
                    quantity=quantity,
                    replace_cart=replace_cart,
                )
                return json.dumps(cart, ensure_ascii=False)
            except GuardrailViolationError as exc:
                return _error_json(exc.message, exc.code)
            except LookupError as exc:
                return _error_json(str(exc), "NOT_FOUND")

    async def _view_cart() -> str:
        async with db_session_module.AsyncSessionLocal() as db:
            fresh_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            cart = await commerce.view_cart(db, fresh_user)
            return json.dumps(cart, ensure_ascii=False)

    async def _preview_order() -> str:
        async with db_session_module.AsyncSessionLocal() as db:
            fresh_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            try:
                preview = await commerce.preview_order(db, fresh_user)
                return json.dumps(preview, ensure_ascii=False)
            except GuardrailViolationError as exc:
                return _error_json(exc.message, exc.code)
            except LookupError as exc:
                return _error_json(str(exc), "NOT_FOUND")

    async def _place_order(
        confirmation_id: str,
        confirm_high_value: bool = False,
    ) -> str:
        async with db_session_module.AsyncSessionLocal() as db:
            fresh_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            try:
                order = await commerce.place_order(
                    db,
                    fresh_user,
                    confirmation_id,
                    confirm_high_value=confirm_high_value,
                )
                return json.dumps(order, ensure_ascii=False)
            except GuardrailViolationError as exc:
                return _error_json(exc.message, exc.code)
            except LookupError as exc:
                return _error_json(str(exc), "NOT_FOUND")

    async def _track_order(order_id: str) -> str:
        async with db_session_module.AsyncSessionLocal() as db:
            fresh_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            try:
                order = await commerce.track_order(db, fresh_user, order_id)
                return json.dumps(order, ensure_ascii=False)
            except GuardrailViolationError as exc:
                return _error_json(exc.message, exc.code)
            except LookupError as exc:
                return _error_json(str(exc), "NOT_FOUND")

    async def _cancel_order(order_id: str) -> str:
        async with db_session_module.AsyncSessionLocal() as db:
            fresh_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            try:
                order = await commerce.cancel_order(db, fresh_user, order_id)
                return json.dumps(order, ensure_ascii=False)
            except GuardrailViolationError as exc:
                return _error_json(exc.message, exc.code)
            except LookupError as exc:
                return _error_json(str(exc), "NOT_FOUND")

    async def _get_user_order_history(limit: int = 5) -> str:
        async with db_session_module.AsyncSessionLocal() as db:
            fresh_user = (await db.execute(select(User).where(User.id == user_id))).scalar_one()
            orders = await commerce.list_orders(db, fresh_user)
            sliced = orders[:limit]
            return json.dumps({"count": len(sliced), "orders": sliced}, ensure_ascii=False)

    return [
        StructuredTool.from_function(
            coroutine=_search_restaurants,
            name="search_restaurants",
            description="Search Twiggy restaurants by city, cuisine, veg_only, max_price, min_rating, max_eta, query, and open_only.",
            args_schema=SearchRestaurantsInput,
        ),
        StructuredTool.from_function(
            coroutine=_get_menu,
            name="get_menu",
            description="Fetch a restaurant's menu with per-dish ETA, spice level, allergens, and user safety warnings.",
            args_schema=GetMenuInput,
        ),
        StructuredTool.from_function(
            coroutine=_add_to_cart,
            name="add_to_cart",
            description="Add, update, or remove a dish in the user's cart. Enforces open status, diet, and allergen guardrails.",
            args_schema=AddToCartInput,
        ),
        StructuredTool.from_function(
            coroutine=_view_cart,
            name="view_cart",
            description="View the user's current cart items, subtotal, delivery fee, total, and ETA.",
            args_schema=EmptyInput,
        ),
        StructuredTool.from_function(
            coroutine=_preview_order,
            name="preview_order",
            description="Validate the cart and generate a 5-minute confirmation_id, itemized total, ETA, and delivery address.",
            args_schema=EmptyInput,
        ),
        StructuredTool.from_function(
            coroutine=_place_order,
            name="place_order",
            description="Place an order using a valid confirmation_id from preview_order. Requires confirm_high_value=True for totals > ₹2,000.",
            args_schema=PlaceOrderInput,
        ),
        StructuredTool.from_function(
            coroutine=_track_order,
            name="track_order",
            description="Track the live status of one of the user's orders by order_id.",
            args_schema=OrderIdInput,
        ),
        StructuredTool.from_function(
            coroutine=_cancel_order,
            name="cancel_order",
            description="Cancel one of the user's orders if it is still PLACED or ACCEPTED.",
            args_schema=OrderIdInput,
        ),
        StructuredTool.from_function(
            coroutine=_get_user_order_history,
            name="get_user_order_history",
            description="Retrieve the user's recent past orders for preference memory (e.g., 'your usual from X?').",
            args_schema=OrderHistoryInput,
        ),
    ]
