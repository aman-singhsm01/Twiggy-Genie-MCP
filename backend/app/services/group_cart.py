"""Lightweight in-memory Group Cart service with shareable invite codes."""

from __future__ import annotations

import secrets
import string
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import CartItem, Dish, Restaurant, User
from app.services import commerce
from app.services.commerce import DELIVERY_FEE
from app.services.guardrails import (
    GuardrailViolationError,
    validate_allergens,
    validate_diet,
    validate_restaurant_open,
)

_CODE_ALPHABET = string.ascii_uppercase + string.digits


@dataclass
class GroupCartEntry:
    user_id: str
    user_name: str
    dish_id: str
    dish_name: str
    price: int
    quantity: int


@dataclass
class GroupCart:
    code: str
    restaurant_id: str
    restaurant_name: str
    host_user_id: str
    members: dict[str, str] = field(default_factory=dict)  # user_id -> user_name
    ready_user_ids: set[str] = field(default_factory=set)
    items: list[GroupCartEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        subtotal = sum(entry.price * entry.quantity for entry in self.items)
        delivery_fee = DELIVERY_FEE if self.items else 0
        per_member: dict[str, dict[str, Any]] = {
            uid: {"user_id": uid, "name": uname, "subtotal": 0, "items": []}
            for uid, uname in self.members.items()
        }
        for entry in self.items:
            bucket = per_member.setdefault(
                entry.user_id,
                {"user_id": entry.user_id, "name": entry.user_name, "subtotal": 0, "items": []},
            )
            line_total = entry.price * entry.quantity
            bucket["subtotal"] += line_total
            bucket["items"].append(
                {
                    "dish_id": entry.dish_id,
                    "name": entry.dish_name,
                    "price": entry.price,
                    "quantity": entry.quantity,
                    "line_total": line_total,
                }
            )

        return {
            "code": self.code,
            "restaurant_id": self.restaurant_id,
            "restaurant_name": self.restaurant_name,
            "host_user_id": self.host_user_id,
            "members": [
                {
                    "user_id": uid,
                    "name": uname,
                    "is_ready": uid in self.ready_user_ids,
                }
                for uid, uname in self.members.items()
            ],
            "all_ready": (
                len(self.members) > 0
                and all(uid in self.ready_user_ids for uid in self.members)
            ),
            "items": [
                {
                    "user_id": e.user_id,
                    "user_name": e.user_name,
                    "dish_id": e.dish_id,
                    "name": e.dish_name,
                    "price": e.price,
                    "quantity": e.quantity,
                    "line_total": e.price * e.quantity,
                }
                for e in self.items
            ],
            "per_member": list(per_member.values()),
            "subtotal": subtotal,
            "delivery_fee": delivery_fee,
            "total_amount": subtotal + delivery_fee,
        }


class GroupCartStore:
    """In-memory store for lightweight collaborative group carts."""

    def __init__(self) -> None:
        self._carts: dict[str, GroupCart] = {}

    def _generate_code(self) -> str:
        for _ in range(10):
            code = "GRP-" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
            if code not in self._carts:
                return code
        return "GRP-" + secrets.token_hex(4).upper()

    async def create(self, db: AsyncSession, user: User, restaurant_id: str) -> dict[str, Any]:
        result = await db.execute(select(Restaurant).where(Restaurant.id == restaurant_id))
        restaurant = result.scalar_one_or_none()
        if restaurant is None:
            raise LookupError(f"Restaurant '{restaurant_id}' not found.")
        validate_restaurant_open(restaurant)

        code = self._generate_code()
        cart = GroupCart(
            code=code,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            host_user_id=user.id,
            members={user.id: user.name},
        )
        self._carts[code] = cart
        return cart.to_dict()

    def get(self, code: str) -> dict[str, Any]:
        cart = self._carts.get(code.strip().upper())
        if cart is None:
            raise LookupError(f"Group cart '{code}' not found.")
        return cart.to_dict()

    def join(self, user: User, code: str) -> dict[str, Any]:
        cart = self._carts.get(code.strip().upper())
        if cart is None:
            raise LookupError(f"Group cart '{code}' not found.")
        cart.members[user.id] = user.name
        return cart.to_dict()

    async def add_item(
        self,
        db: AsyncSession,
        user: User,
        code: str,
        dish_id: str,
        quantity: int = 1,
    ) -> dict[str, Any]:
        cart = self._carts.get(code.strip().upper())
        if cart is None:
            raise LookupError(f"Group cart '{code}' not found.")

        result = await db.execute(
            select(Dish).options(selectinload(Dish.restaurant)).where(Dish.id == dish_id)
        )
        dish = result.scalar_one_or_none()
        if dish is None:
            raise LookupError(f"Dish '{dish_id}' not found.")

        if dish.restaurant_id != cart.restaurant_id:
            raise GuardrailViolationError(
                f"Dish '{dish.name}' belongs to restaurant '{dish.restaurant_id}', "
                f"not group cart restaurant '{cart.restaurant_id}'.",
                code="MIXED_RESTAURANT_CART",
            )

        cart.members[user.id] = user.name

        if quantity <= 0:
            cart.items = [
                e for e in cart.items if not (e.user_id == user.id and e.dish_id == dish.id)
            ]
            return cart.to_dict()

        validate_restaurant_open(dish.restaurant)
        validate_diet(user.diet, dish)
        validate_allergens(user.allergens, dish)

        for entry in cart.items:
            if entry.user_id == user.id and entry.dish_id == dish.id:
                entry.quantity += int(quantity)
                return cart.to_dict()

        cart.items.append(
            GroupCartEntry(
                user_id=user.id,
                user_name=user.name,
                dish_id=dish.id,
                dish_name=dish.name,
                price=int(dish.price),
                quantity=int(quantity),
            )
        )
        return cart.to_dict()

    def set_ready(self, user: User, code: str, ready: bool = True) -> dict[str, Any]:
        cart = self._carts.get(code.strip().upper())
        if cart is None:
            raise LookupError(f"Group cart '{code}' not found.")
        cart.members[user.id] = user.name
        if ready:
            cart.ready_user_ids.add(user.id)
        else:
            cart.ready_user_ids.discard(user.id)
        return cart.to_dict()

    async def sync_to_host_cart(
        self,
        db: AsyncSession,
        user: User,
        code: str,
    ) -> dict[str, Any]:
        """Copy all group cart items into the caller's DB cart so Genie previews & places the exact group order."""
        cart = self._carts.get(code.strip().upper())
        if cart is None:
            raise LookupError(f"Group cart '{code}' not found.")
        if not cart.items:
            raise GuardrailViolationError(
                "Group cart is empty — add at least one dish before syncing.",
                code="EMPTY_CART",
            )

        # Aggregate quantities per dish across all group members
        qty_by_dish: dict[str, int] = {}
        for entry in cart.items:
            qty_by_dish[entry.dish_id] = qty_by_dish.get(entry.dish_id, 0) + int(entry.quantity)

        await db.execute(delete(CartItem).where(CartItem.user_id == user.id))
        await db.flush()

        for dish_id, qty in qty_by_dish.items():
            if qty > 0:
                db.add(
                    CartItem(
                        user_id=user.id,
                        dish_id=dish_id,
                        restaurant_id=cart.restaurant_id,
                        quantity=qty,
                    )
                )
        await db.commit()
        return await commerce.view_cart(db, user)


group_cart_store = GroupCartStore()