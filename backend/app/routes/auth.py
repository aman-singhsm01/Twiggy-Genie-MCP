"""Authentication, user profile, and evaluation token routes."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import (
    create_access_token,
    get_city_coordinates,
    get_current_user,
    hash_password,
    verify_password,
)
from app.db.models import User
from app.db.session import get_db

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]

router = APIRouter(prefix="/api/auth", tags=["auth"])
eval_router = APIRouter(prefix="/api/eval", tags=["eval"])


class UserProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: str
    city: str
    address: str
    lat: float
    lng: float
    diet: DietType
    allergens: list[str]
    default_budget: int
    created_at: datetime


class AuthResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    user: UserProfileResponse


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(default="Bengaluru", min_length=1, max_length=80)
    address: str = Field(default="", max_length=500)
    lat: float | None = None
    lng: float | None = None
    diet: DietType = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    default_budget: int = Field(default=500, gt=0)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    city: str | None = Field(default=None, min_length=1, max_length=80)
    address: str | None = Field(default=None, max_length=500)
    lat: float | None = None
    lng: float | None = None
    diet: DietType | None = None
    allergens: list[str] | None = None
    default_budget: int | None = Field(default=None, gt=0)


class EvalTokenRequest(BaseModel):
    diet: DietType = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru", min_length=1, max_length=80)
    budget: int = Field(default=500, gt=0)


class EvalTokenResponse(BaseModel):
    token: str


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    payload: SignupRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    normalized_email = payload.email.strip().lower()
    existing = await db.execute(select(User).where(User.email == normalized_email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    default_lat, default_lng = get_city_coordinates(payload.city)
    lat = payload.lat if payload.lat is not None else default_lat
    lng = payload.lng if payload.lng is not None else default_lng

    user = User(
        email=normalized_email,
        password_hash=hash_password(payload.password),
        name=payload.name.strip(),
        city=payload.city.strip(),
        address=payload.address.strip() or f"{payload.city.strip()} City Center",
        lat=lat,
        lng=lng,
        diet=payload.diet,
        allergens=[a.strip().lower() for a in payload.allergens if a.strip()],
        default_budget=payload.default_budget,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(user.id)
    return AuthResponse(token=token, user=UserProfileResponse.model_validate(user))


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    normalized_email = payload.email.strip().lower()
    result = await db.execute(select(User).where(User.email == normalized_email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    token = create_access_token(user.id)
    return AuthResponse(token=token, user=UserProfileResponse.model_validate(user))


@router.get("/me", response_model=UserProfileResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> UserProfileResponse:
    return UserProfileResponse.model_validate(current_user)


@router.put("/profile", response_model=UserProfileResponse)
async def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfileResponse:
    updates = payload.model_dump(exclude_unset=True)

    if "name" in updates and updates["name"] is not None:
        current_user.name = updates["name"].strip()
    if "city" in updates and updates["city"] is not None:
        new_city = updates["city"].strip()
        current_user.city = new_city
        if "lat" not in updates and "lng" not in updates:
            current_user.lat, current_user.lng = get_city_coordinates(new_city)
    if "address" in updates and updates["address"] is not None:
        current_user.address = updates["address"].strip()
    if "lat" in updates and updates["lat"] is not None:
        current_user.lat = updates["lat"]
    if "lng" in updates and updates["lng"] is not None:
        current_user.lng = updates["lng"]
    if "diet" in updates and updates["diet"] is not None:
        current_user.diet = updates["diet"]
    if "allergens" in updates and updates["allergens"] is not None:
        current_user.allergens = [
            a.strip().lower() for a in updates["allergens"] if a.strip()
        ]
    if "default_budget" in updates and updates["default_budget"] is not None:
        current_user.default_budget = updates["default_budget"]

    await db.commit()
    await db.refresh(current_user)
    return UserProfileResponse.model_validate(current_user)


@eval_router.post("/token", response_model=EvalTokenResponse, status_code=status.HTTP_201_CREATED)
async def create_eval_token(
    payload: EvalTokenRequest,
    db: AsyncSession = Depends(get_db),
) -> EvalTokenResponse:
    """Create a fresh isolated eval user with city-center coordinates and return a JWT."""
    city = payload.city.strip()
    lat, lng = get_city_coordinates(city)
    unique_suffix = uuid.uuid4().hex[:12]

    user = User(
        email=f"eval-{unique_suffix}@twiggy-eval.local",
        password_hash=hash_password(secrets.token_urlsafe(24)),
        name=f"Eval User {unique_suffix[:6]}",
        city=city,
        address=f"{city} City Center",
        lat=lat,
        lng=lng,
        diet=payload.diet,
        allergens=[a.strip().lower() for a in payload.allergens if a.strip()],
        default_budget=payload.budget,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(user.id)
    return EvalTokenResponse(token=token)
