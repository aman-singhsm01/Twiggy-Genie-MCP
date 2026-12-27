"""Chat REST and SSE streaming endpoints for Twiggy Genie."""

from __future__ import annotations
from app.db import session as db_session_module
import json
import uuid
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import (
    build_genie_graph,
    extract_text_content,
    extract_usage_from_messages,
)
from app.auth.security import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.services import commerce

router = APIRouter(prefix="/api/chat", tags=["chat"])

CART_TOOLS = frozenset({"add_to_cart", "view_cart", "place_order"})
ORDER_TOOLS = frozenset({"place_order", "track_order", "cancel_order"})


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, max_length=128)


def _format_sse(event_name: str, data: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _parse_tool_output(raw_output: Any) -> Any:
    if isinstance(raw_output, ToolMessage):
        content = raw_output.content
    else:
        content = raw_output
    if isinstance(content, str):
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return content
    return content


def _slice_current_turn_messages(messages: list[BaseMessage]) -> list[BaseMessage]:
    """Return messages belonging to the most recent user turn."""
    last_human_idx = -1
    for idx in range(len(messages) - 1, -1, -1):
        if isinstance(messages[idx], HumanMessage):
            last_human_idx = idx
            break
    if last_human_idx == -1:
        return messages
    return messages[last_human_idx + 1 :]


@router.post("")
async def chat_endpoint(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Non-streaming Bearer-authenticated chat endpoint for UI fallback and eval harness."""
    thread_id = (payload.thread_id or "").strip() or str(uuid.uuid4())
    scoped_thread_id = f"{current_user.id}:{thread_id}"

    recent_orders = (await commerce.list_orders(db, current_user))[:5]
    graph = build_genie_graph(current_user, recent_orders)

    result = await graph.ainvoke(
        {"messages": [HumanMessage(content=payload.message)]},
        config={"configurable": {"thread_id": scoped_thread_id}},
    )

    all_messages: list[BaseMessage] = list(result.get("messages", []))
    turn_messages = _slice_current_turn_messages(all_messages)

    tool_calls_summary: list[dict[str, Any]] = []
    tool_outputs_by_id: dict[str, Any] = {}
    for msg in turn_messages:
        if isinstance(msg, ToolMessage):
            tool_outputs_by_id[msg.tool_call_id] = _parse_tool_output(msg)

    for msg in turn_messages:
        if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
            for tc in msg.tool_calls:
                tc_id = tc.get("id", "")
                tool_calls_summary.append(
                    {
                        "id": tc_id,
                        "name": tc.get("name", ""),
                        "args": tc.get("args", {}),
                        "output": tool_outputs_by_id.get(tc_id),
                    }
                )

    reply = ""
    for msg in reversed(turn_messages):
        if isinstance(msg, AIMessage):
            text = extract_text_content(msg.content).strip()
            if text:
                reply = text
                break

    usage = extract_usage_from_messages(turn_messages)
    cart = await commerce.view_cart(db, current_user)

    return {
        "reply": reply,
        "tool_calls": tool_calls_summary,
        "cart": cart,
        "thread_id": thread_id,
        "usage": usage,
    }


@router.post("/stream")
async def chat_stream_endpoint(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Bearer-authenticated SSE endpoint streaming LangGraph v2 events."""
    thread_id = (payload.thread_id or "").strip() or str(uuid.uuid4())
    scoped_thread_id = f"{current_user.id}:{thread_id}"

    recent_orders = (await commerce.list_orders(db, current_user))[:5]
    graph = build_genie_graph(current_user, recent_orders)

    async def _event_generator() -> AsyncGenerator[str, None]:
        full_reply_parts: list[str] = []
        input_tokens = 0
        output_tokens = 0

        try:
            async for event in graph.astream_events(
                {"messages": [HumanMessage(content=payload.message)]},
                config={"configurable": {"thread_id": scoped_thread_id}},
                version="v2",
            ):
                kind = event.get("event")
                name = event.get("name", "")
                data = event.get("data", {}) or {}

                if kind == "on_tool_start":
                    yield _format_sse(
                        "tool_start",
                        {"tool": name, "input": data.get("input", {})},
                    )

                elif kind == "on_tool_end":
                    parsed = _parse_tool_output(data.get("output"))
                    yield _format_sse(
                        "tool_end",
                        {"tool": name, "output": parsed},
                    )
                    if name in CART_TOOLS:
                        async with db_session_module.AsyncSessionLocal() as fresh_db:
                            cart = await commerce.view_cart(fresh_db, current_user)
                        yield _format_sse("cart_update", cart)

                    if name in ORDER_TOOLS and isinstance(parsed, dict) and not parsed.get("error"):
                        yield _format_sse("order_update", parsed)

                elif kind == "on_chat_model_stream":
                    chunk = data.get("chunk")
                    if chunk is not None:
                        text = extract_text_content(getattr(chunk, "content", None))
                        if text:
                            full_reply_parts.append(text)
                            yield _format_sse("token", {"text": text})

                elif kind == "on_chat_model_end":
                    output = data.get("output")
                    if isinstance(output, AIMessage):
                        usage = extract_usage_from_messages([output])
                        input_tokens += usage["input_tokens"]
                        output_tokens += usage["output_tokens"]
                        # If a non-streaming or mocked LLM emitted content only on end, emit token once.
                        if not full_reply_parts:
                            end_text = extract_text_content(output.content)
                            if end_text and not getattr(output, "tool_calls", None):
                                full_reply_parts.append(end_text)
                                yield _format_sse("token", {"text": end_text})

            yield _format_sse(
                "done",
                {
                    "thread_id": thread_id,
                    "reply": "".join(full_reply_parts),
                    "usage": {
                        "input_tokens": input_tokens,
                        "output_tokens": output_tokens,
                    },
                },
            )
        except Exception as exc:
            yield _format_sse("error", {"message": str(exc)})

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
