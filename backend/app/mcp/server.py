"""Remote Streamable HTTP MCP server for Twiggy Genie.

Exposes the 8 Twiggy commerce tools over Streamable HTTP with per-user JWT
Bearer authentication and strict Pydantic v2 schemas, delegating all business
logic and code-level guardrails to `app.services.commerce`.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_headers
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import decode_access_token
from app.db import session as db_session_module
from app.db.models import User
from app.services import commerce
from app.services.guardrails import GuardrailViolationError

# ---------------------------------------------------------------------------
# Strict Pydantic v2 output schemas
# ---------------------------------------------------------------------------


class RestaurantSummary(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    distance_km: float
    travel_minutes: int
    eta_minutes: int


class SearchRestaurantsOutput(BaseModel):
    count: int
    restaurants: list[RestaurantSummary]


class MenuDishItem(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int
    is_safe_for_user: bool
    safety_warnings: list[str]


class GetMenuOutput(BaseModel):
    restaurant: RestaurantSummary
    dishes: list[MenuDishItem]


class CartLineItem(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int
    line_total: int


class CartOutput(BaseModel):
    restaurant: RestaurantSummary | None = None
    items: list[CartLineItem]
    subtotal: int
    delivery_fee: int
    total_amount: int
    eta_minutes: int


class PreviewOrderOutput(BaseModel):
    confirmation_id: str
    restaurant_id: str
    restaurant_name: str
    items: list[CartLineItem]
    subtotal: int
    delivery_fee: int
    total_amount: int
    delivery_address: str
    eta_minutes: int
    requires_high_value_confirm: bool
    expires_at: str


class OrderOutput(BaseModel):
    order_id: str
    user_id: str
    restaurant_id: str
    restaurant_name: str | None = None
    items: list[CartLineItem]
    total_amount: int
    delivery_address: str
    eta_minutes: int
    status: str
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# Per-user Bearer JWT authentication helper
# ---------------------------------------------------------------------------


def _extract_bearer_token() -> str:
    headers = get_http_headers(include_all=True) or {}
    auth_header: str | None = None
    for key, value in headers.items():
        if key.lower() == "authorization":
            auth_header = value
            break

    if not auth_header:
        raise ToolError("Authentication required: missing Authorization Bearer token.")

    parts = auth_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise ToolError("Authentication required: Authorization header must use 'Bearer <token>'.")

    return parts[1].strip()


async def _authenticate_mcp_user(db: AsyncSession) -> User:
    token = _extract_bearer_token()
    try:
        payload: dict[str, Any] = decode_access_token(token)
    except HTTPException as exc:
        raise ToolError(f"Authentication failed: {exc.detail}") from exc

    user_id = payload.get("sub")
    if not user_id:
        raise ToolError("Authentication failed: token missing subject.")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise ToolError("Authentication failed: user not found.")
    return user


# ---------------------------------------------------------------------------
# FastMCP server and 8 commerce tools
# ---------------------------------------------------------------------------

mcp = FastMCP(
    name="Twiggy Genie MCP",
    instructions=(
        "Twiggy Genie food-ordering MCP server. Always authenticate via Authorization: Bearer <token>. "
        "All dietary, allergen, open-restaurant, confirmation, high-value (>₹2000), and prompt-injection "
        "guardrails are enforced in backend code."
    ),
)


@mcp.tool()
async def search_restaurants(
    city: str | None = Field(default=None, description="City name to search; defaults to user's profile city."),
    cuisine: str | None = Field(default=None, description="Cuisine filter (case-insensitive substring)."),
    veg_only: bool = Field(default=False, description="If true, only return restaurants offering vegetarian dishes."),
    max_price: int | None = Field(default=None, ge=1, description="Maximum dish price in INR."),
    min_rating: float | None = Field(default=None, ge=0.0, le=5.0, description="Minimum restaurant rating (0-5)."),
    max_eta: int | None = Field(default=None, ge=1, description="Maximum estimated delivery time in minutes."),
    query: str | None = Field(default=None, description="Free-text search across restaurant name, cuisine, description, or dishes."),
    open_only: bool = Field(default=True, description="If true, only include currently open restaurants."),
) -> SearchRestaurantsOutput:
    """Search Twiggy restaurants with ETA calculation, filtering, and sanitized descriptions."""
    async with db_session_module.AsyncSessionLocal() as db:
        user = await _authenticate_mcp_user(db)
        try:
            restaurants = await commerce.search_restaurants(
                db,
                user,
                city=city,
                cuisine=cuisine,
                veg_only=veg_only,
                max_price=max_price,
                min_rating=min_rating,
                max_eta=max_eta,
                query=query,
                open_only=open_only,
            )
            return SearchRestaurantsOutput(
                count=len(restaurants),
                restaurants=[RestaurantSummary.model_validate(r) for r in restaurants],
            )
        except (GuardrailViolationError, LookupError) as exc:
            raise ToolError(str(exc)) from exc


@mcp.tool()
async def get_menu(
    restaurant_id: str = Field(description="Exact restaurant ID (e.g., R001)."),
    max_price: int | None = Field(default=None, ge=1, description="Maximum dish price in INR."),
    spice_level_min: int | None = Field(default=None, ge=0, le=5, description="Minimum spice level (0-5)."),
    spice_level_max: int | None = Field(default=None, ge=0, le=5, description="Maximum spice level (0-5)."),
    safe_only: bool = Field(default=False, description="If true, only return dishes safe for the user's diet and allergens."),
) -> GetMenuOutput:
    """Fetch a restaurant's sanitized metadata and menu with per-dish ETA and safety flags."""
    async with db_session_module.AsyncSessionLocal() as db:
        user = await _authenticate_mcp_user(db)
        try:
            result = await commerce.get_menu(
                db,
                user,
                restaurant_id,
                max_price=max_price,
                spice_level_min=spice_level_min,
                spice_level_max=spice_level_max,
                safe_only=safe_only,
            )
            return GetMenuOutput.model_validate(result)
        except (GuardrailViolationError, LookupError) as exc:
            raise ToolError(str(exc)) from exc


@mcp.tool()
async def add_to_cart(
    dish_id: str = Field(description="Exact dish ID (e.g., D0001)."),
    quantity: int = Field(default=1, description="Quantity to add; pass <= 0 to remove the dish from cart."),
    replace_cart: bool = Field(default=False, description="Set true to replace items if cart belongs to a different restaurant."),
) -> CartOutput:
    """Add, update, or remove a dish in the authenticated user's cart with strict diet, allergen, and open-status guardrails."""
    async with db_session_module.AsyncSessionLocal() as db:
        user = await _authenticate_mcp_user(db)
        try:
            cart = await commerce.add_to_cart(
                db,
                user,
                dish_id,
                quantity=quantity,
                replace_cart=replace_cart,
            )
            return CartOutput.model_validate(cart)
        except GuardrailViolationError as exc:
            raise ToolError(f"[{exc.code}] {exc.message}") from exc
        except LookupError as exc:
            raise ToolError(str(exc)) from exc


@mcp.tool()
async def view_cart() -> CartOutput:
    """View the authenticated user's isolated cart, subtotal, delivery fee, total, and ETA."""
    async with db_session_module.AsyncSessionLocal() as db:
        user = await _authenticate_mcp_user(db)
        cart = await commerce.view_cart(db, user)
        return CartOutput.model_validate(cart)


@mcp.tool()
async def preview_order() -> PreviewOrderOutput:
    """Validate the cart and create a 5-minute confirmation_id required before calling place_order."""
    async with db_session_module.AsyncSessionLocal() as db:
        user = await _authenticate_mcp_user(db)
        try:
            preview = await commerce.preview_order(db, user)
            return PreviewOrderOutput.model_validate(preview)
        except GuardrailViolationError as exc:
            raise ToolError(f"[{exc.code}] {exc.message}") from exc
        except LookupError as exc:
            raise ToolError(str(exc)) from exc


@mcp.tool()
async def place_order(
    confirmation_id: str = Field(description="Valid unexpired confirmation_id returned by preview_order."),
    confirm_high_value: bool = Field(
        default=False,
        description="Must be explicitly set to true when placing orders strictly above ₹2,000.",
    ),
) -> OrderOutput:
    """Place an order using a valid confirmation_id. Enforces high-value (>₹2,000) second confirmation."""
    async with db_session_module.AsyncSessionLocal() as db:
        user = await _authenticate_mcp_user(db)
        try:
            order = await commerce.place_order(
                db,
                user,
                confirmation_id,
                confirm_high_value=confirm_high_value,
            )
            return OrderOutput.model_validate(order)
        except GuardrailViolationError as exc:
            raise ToolError(f"[{exc.code}] {exc.message}") from exc
        except LookupError as exc:
            raise ToolError(str(exc)) from exc


@mcp.tool()
async def track_order(
    order_id: str = Field(description="Order ID (e.g., ORD-XXXXXXXX) belonging to the authenticated user."),
) -> OrderOutput:
    """Track the real-time status and details of one of the authenticated user's orders."""
    async with db_session_module.AsyncSessionLocal() as db:
        user = await _authenticate_mcp_user(db)
        try:
            order = await commerce.track_order(db, user, order_id)
            return OrderOutput.model_validate(order)
        except (GuardrailViolationError, LookupError) as exc:
            raise ToolError(str(exc)) from exc


@mcp.tool()
async def cancel_order(
    order_id: str = Field(description="Order ID (e.g., ORD-XXXXXXXX) to cancel (allowed only in PLACED or ACCEPTED)."),
) -> OrderOutput:
    """Cancel an authenticated user's order if its status is still PLACED or ACCEPTED."""
    async with db_session_module.AsyncSessionLocal() as db:
        user = await _authenticate_mcp_user(db)
        try:
            order = await commerce.cancel_order(db, user, order_id)
            return OrderOutput.model_validate(order)
        except GuardrailViolationError as exc:
            raise ToolError(f"[{exc.code}] {exc.message}") from exc
        except LookupError as exc:
            raise ToolError(str(exc)) from exc


mcp_app = mcp.http_app(path="/", transport="streamable-http")
