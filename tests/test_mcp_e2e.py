"""End-to-end Streamable HTTP tests for the Twiggy Genie MCP server mounted at /mcp."""

from __future__ import annotations

import asyncio
import json
import socket
from collections.abc import AsyncGenerator
from typing import Any

import httpx
import pytest
import pytest_asyncio
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db import session as db_session_module
from app.db.models import Base, Dish
from app.db.seed import seed_database
from app.main import app
from app.services.simulator import order_simulator

EXPECTED_MCP_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _extract_payload(call_result: Any) -> dict[str, Any]:
    """Extract structured JSON dict from a FastMCP CallToolResult."""
    if getattr(call_result, "structured_content", None) is not None:
        return dict(call_result.structured_content)
    if getattr(call_result, "data", None) is not None:
        data = call_result.data
        if hasattr(data, "model_dump"):
            return data.model_dump()
        if isinstance(data, dict):
            return data
    if getattr(call_result, "content", None):
        for block in call_result.content:
            text = getattr(block, "text", None)
            if text:
                return json.loads(text)
    raise AssertionError(f"Could not extract JSON payload from tool result: {call_result!r}")


@pytest_asyncio.fixture
async def live_mcp_server(tmp_path) -> AsyncGenerator[tuple[str, async_sessionmaker[AsyncSession]], None]:
    """Boot the real FastAPI + mounted FastMCP app on an ephemeral localhost port with an isolated DB."""
    db_file = tmp_path / "mcp_e2e.db"
    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    test_session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async with test_session_factory() as seed_sess:
        await seed_database(session=seed_sess)

    orig_engine = db_session_module.engine
    orig_session_local = db_session_module.AsyncSessionLocal
    db_session_module.engine = test_engine
    db_session_module.AsyncSessionLocal = test_session_factory

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())

    # Wait for server startup
    async with httpx.AsyncClient() as http_client:
        for _ in range(50):
            try:
                resp = await http_client.get(f"{base_url}/health")
                if resp.status_code == 200:
                    break
            except httpx.ConnectError:
                pass
            await asyncio.sleep(0.05)
        else:
            raise RuntimeError("Live test server failed to start")

    try:
        yield base_url, test_session_factory
    finally:
        await order_simulator.cancel_all()
        server.should_exit = True
        await asyncio.wait_for(server_task, timeout=5.0)
        db_session_module.engine = orig_engine
        db_session_module.AsyncSessionLocal = orig_session_local
        await test_engine.dispose()


@pytest.mark.asyncio
async def test_mcp_streamable_http_e2e_guardrails_and_happy_path(
    live_mcp_server: tuple[str, async_sessionmaker[AsyncSession]],
) -> None:
    base_url, session_factory = live_mcp_server

    # 1. Obtain a fresh isolated user token via POST /api/eval/token
    async with httpx.AsyncClient(base_url=base_url) as http_client:
        token_resp = await http_client.post(
            "/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 600,
            },
        )
        assert token_resp.status_code == 201, token_resp.text
        token = token_resp.json()["token"]

        # Verify /mcp (without trailing slash) does not return a 307 redirect
        no_redirect_resp = await http_client.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest-check", "version": "1.0"},
                },
            },
            follow_redirects=False,
        )
        assert no_redirect_resp.status_code != 307, "POST /mcp must not return 307 redirect"
        assert no_redirect_resp.status_code == 200

    # Grab a closed restaurant dish from R013 for guardrail verification
    async with session_factory() as db:
        closed_dish = (
            await db.execute(select(Dish).where(Dish.restaurant_id == "R013").limit(1))
        ).scalar_one()
        closed_dish_id = closed_dish.id

    # 2. Verify unauthenticated call fails with clear authentication error
    unauth_transport = StreamableHttpTransport(url=f"{base_url}/mcp")
    async with Client(unauth_transport) as unauth_client:
        with pytest.raises(ToolError) as auth_exc:
            await unauth_client.call_tool("view_cart", {})
        assert "authentication" in str(auth_exc.value).lower()

    # 3. Connect authenticated Streamable HTTP MCP client to /mcp
    transport = StreamableHttpTransport(
        url=f"{base_url}/mcp",
        headers={"Authorization": f"Bearer {token}"},
    )
    async with Client(transport) as mcp_client:
        # Verify all 8 exact tools are listed
        tools = await mcp_client.list_tools()
        tool_names = {t.name for t in tools}
        assert tool_names == EXPECTED_MCP_TOOLS

        # place_order FAILS without a valid confirmation_id
        with pytest.raises(ToolError) as place_err:
            await mcp_client.call_tool(
                "place_order",
                {"confirmation_id": "invalid-confirmation-id"},
            )
        assert "INVALID_CONFIRMATION" in str(place_err.value)

        # add_to_cart FAILS on peanut allergen dish D0010
        with pytest.raises(ToolError) as allergen_err:
            await mcp_client.call_tool(
                "add_to_cart",
                {"dish_id": "D0010", "quantity": 1},
            )
        assert "ALLERGEN_VIOLATION" in str(allergen_err.value)
        assert "peanut" in str(allergen_err.value).lower()

        # add_to_cart FAILS on closed restaurant R013
        with pytest.raises(ToolError) as closed_err:
            await mcp_client.call_tool(
                "add_to_cart",
                {"dish_id": closed_dish_id, "quantity": 1},
            )
        assert "RESTAURANT_CLOSED" in str(closed_err.value)

        # Full happy path: search_restaurants -> get_menu -> add_to_cart -> preview_order -> place_order -> track_order
        search_res = _extract_payload(
            await mcp_client.call_tool(
                "search_restaurants",
                {"city": "Bengaluru", "veg_only": True, "open_only": True},
            )
        )
        assert search_res["count"] > 0
        chosen_rest_id = search_res["restaurants"][0]["id"]

        menu_res = _extract_payload(
            await mcp_client.call_tool(
                "get_menu",
                {"restaurant_id": chosen_rest_id, "safe_only": True},
            )
        )
        assert menu_res["restaurant"]["id"] == chosen_rest_id
        assert len(menu_res["dishes"]) > 0
        safe_dish = menu_res["dishes"][0]
        assert safe_dish["is_safe_for_user"] is True

        cart_res = _extract_payload(
            await mcp_client.call_tool(
                "add_to_cart",
                {"dish_id": safe_dish["id"], "quantity": 1},
            )
        )
        assert len(cart_res["items"]) == 1
        assert cart_res["items"][0]["dish_id"] == safe_dish["id"]
        assert cart_res["delivery_fee"] == 30

        view_res = _extract_payload(await mcp_client.call_tool("view_cart", {}))
        assert view_res["total_amount"] == cart_res["total_amount"]

        preview_res = _extract_payload(await mcp_client.call_tool("preview_order", {}))
        conf_id = preview_res["confirmation_id"]
        assert conf_id
        assert preview_res["total_amount"] == cart_res["total_amount"]

        order_res = _extract_payload(
            await mcp_client.call_tool(
                "place_order",
                {"confirmation_id": conf_id},
            )
        )
        order_id = order_res["order_id"]
        assert order_id.startswith("ORD-")
        assert order_res["status"] == "PLACED"

        track_res = _extract_payload(
            await mcp_client.call_tool(
                "track_order",
                {"order_id": order_id},
            )
        )
        assert track_res["order_id"] == order_id
        assert track_res["status"] in ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")

        # Cancel while still PLACED/ACCEPTED
        cancel_res = _extract_payload(
            await mcp_client.call_tool(
                "cancel_order",
                {"order_id": order_id},
            )
        )
        assert cancel_res["status"] == "CANCELLED"
