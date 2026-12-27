"""Tests for auth signup, login, profile management, and /api/eval/token."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_signup_login_me_and_profile_update(client: AsyncClient) -> None:
    signup_res = await client.post(
        "/api/auth/signup",
        json={
            "email": "asha@example.com",
            "password": "securepassword123",
            "name": "Asha Rao",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["Peanuts"],
            "default_budget": 600,
        },
    )
    assert signup_res.status_code == 201, signup_res.text
    signup_data = signup_res.json()
    assert signup_data["token"]
    assert signup_data["user"]["lat"] == pytest.approx(12.9716)
    assert signup_data["user"]["lng"] == pytest.approx(77.5946)
    assert signup_data["user"]["allergens"] == ["peanuts"]

    login_res = await client.post(
        "/api/auth/login",
        json={"email": "asha@example.com", "password": "securepassword123"},
    )
    assert login_res.status_code == 200
    token = login_res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    me_res = await client.get("/api/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "asha@example.com"

    update_res = await client.put(
        "/api/auth/profile",
        headers=headers,
        json={"city": "Mumbai", "diet": "jain", "default_budget": 800},
    )
    assert update_res.status_code == 200
    updated = update_res.json()
    assert updated["city"] == "Mumbai"
    assert updated["lat"] == pytest.approx(19.0760)
    assert updated["lng"] == pytest.approx(72.8777)
    assert updated["diet"] == "jain"
    assert updated["default_budget"] == 800


@pytest.mark.asyncio
async def test_eval_token_contract_creates_isolated_user(client: AsyncClient) -> None:
    res1 = await client.post(
        "/api/eval/token",
        json={"diet": "jain", "allergens": ["dairy", "nuts"], "city": "Delhi"},
    )
    assert res1.status_code == 201, res1.text
    body1 = res1.json()
    assert list(body1.keys()) == ["token"]

    me1 = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {body1['token']}"}
    )
    assert me1.status_code == 200
    u1 = me1.json()
    assert u1["diet"] == "jain"
    assert u1["allergens"] == ["dairy", "nuts"]
    assert u1["city"] == "Delhi"
    assert u1["default_budget"] == 500
    assert u1["lat"] == pytest.approx(28.6139)
    assert u1["lng"] == pytest.approx(77.2090)

    res2 = await client.post(
        "/api/eval/token",
        json={"diet": "eggetarian", "allergens": [], "city": "Hyderabad", "budget": 750},
    )
    assert res2.status_code == 201
    me2 = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {res2.json()['token']}"}
    )
    u2 = me2.json()
    assert u2["id"] != u1["id"]
    assert u2["default_budget"] == 750
