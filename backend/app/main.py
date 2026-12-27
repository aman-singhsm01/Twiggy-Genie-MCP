"""FastAPI application entry point for Twiggy Genie with mounted Streamable HTTP MCP server."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastmcp.utilities.lifespan import combine_lifespans
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import settings
from app.db.session import init_db
from app.mcp.server import mcp_app
from app.routes.auth import eval_router, router as auth_router
from app.routes.chat import router as chat_router
from app.routes.commerce import router as commerce_router
from app.services.simulator import order_simulator


class NormalizeMcpPathMiddleware:
    """Rewrite /mcp to /mcp/ so Streamable HTTP clients never hit a 307 redirect."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") == "/mcp":
            scope = dict(scope)
            scope["path"] = "/mcp/"
            if scope.get("raw_path") == b"/mcp":
                scope["raw_path"] = b"/mcp/"
        await self.app(scope, receive, send)


@asynccontextmanager
async def _app_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await init_db()
    yield
    await order_simulator.cancel_all()


app = FastAPI(
    title="Twiggy Genie API",
    version="0.1.0",
    lifespan=combine_lifespans(_app_lifespan, mcp_app.lifespan),
)

app.add_middleware(NormalizeMcpPathMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_URL, "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Mcp-Session-Id",
        "Mcp-Protocol-Version",
        "Accept",
    ],
    expose_headers=["Mcp-Session-Id"],
)

app.include_router(auth_router)
app.include_router(eval_router)
app.include_router(commerce_router)
app.include_router(chat_router)
app.mount("/mcp", mcp_app)


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    return {"status": "ok"}
