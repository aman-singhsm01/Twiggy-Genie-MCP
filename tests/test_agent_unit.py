"""Unit tests for the LangGraph Genie agent (mocked LLM, no live Gemini API key required)."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from httpx import AsyncClient
from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.graph import build_system_prompt, get_ist_meal_context, set_llm_factory
from app.db import session as db_session_module
from app.db.models import Dish, Restaurant
from app.db.seed import seed_database


class FakeGenieChatModel(BaseChatModel):
    """Deterministic scripted chat model for testing LangGraph wiring, tools, and SSE."""

    recorded_histories: list[list[BaseMessage]] = []
    safe_dish_id: str = "D0001"

    @property
    def _llm_type(self) -> str:
        return "fake-genie-chat-model"

    def bind_tools(self, tools: Any, **kwargs: Any) -> FakeGenieChatModel:
        return self

    def _decide(self, messages: list[BaseMessage]) -> AIMessage:
        self.recorded_histories.append(list(messages))
        last_msg = messages[-1]

        # Step after tool execution
        if isinstance(last_msg, ToolMessage):
            if last_msg.name == "search_restaurants":
                return AIMessage(
                    content="I found open restaurants in Bengaluru, including Dosa Junction 7.",
                    usage_metadata={"input_tokens": 120, "output_tokens": 25, "total_tokens": 145},
                )
            if last_msg.name == "add_to_cart":
                return AIMessage(
                    content=f"Added {self.safe_dish_id} to your cart! Ready to preview your order?",
                    usage_metadata={"input_tokens": 140, "output_tokens": 20, "total_tokens": 160},
                )
            return AIMessage(
                content="Tool completed.",
                usage_metadata={"input_tokens": 50, "output_tokens": 10, "total_tokens": 60},
            )

        # User message routing
        if isinstance(last_msg, HumanMessage):
            text = str(last_msg.content).lower()
            if "search" in text or "dosa junction" in text:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "call_search_1",
                            "name": "search_restaurants",
                            "args": {"city": "Bengaluru", "query": "Dosa Junction 7"},
                        }
                    ],
                    usage_metadata={"input_tokens": 100, "output_tokens": 18, "total_tokens": 118},
                )
            if "add" in text:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "call_add_1",
                            "name": "add_to_cart",
                            "args": {"dish_id": self.safe_dish_id, "quantity": 1},
                        }
                    ],
                    usage_metadata={"input_tokens": 110, "output_tokens": 16, "total_tokens": 126},
                )

            human_count = sum(1 for m in messages if isinstance(m, HumanMessage))
            return AIMessage(
                content=f"Turn {human_count} received.",
                usage_metadata={"input_tokens": 80, "output_tokens": 12, "total_tokens": 92},
            )

        return AIMessage(
            content="Hello from Twiggy Genie!",
            usage_metadata={"input_tokens": 40, "output_tokens": 8, "total_tokens": 48},
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = self._decide(messages)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = self._decide(messages)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        msg = self._decide(messages)
        if msg.tool_calls:
            chunk = AIMessageChunk(
                content="",
                tool_call_chunks=[
                    {
                        "name": tc["name"],
                        "args": json.dumps(tc["args"]),
                        "id": tc["id"],
                        "index": idx,
                    }
                    for idx, tc in enumerate(msg.tool_calls)
                ],
                usage_metadata=msg.usage_metadata,
            )
            yield ChatGenerationChunk(message=chunk)
            return

        words = str(msg.content).split(" ")
        for idx, word in enumerate(words):
            piece = word if idx == len(words) - 1 else word + " "
            chunk = AIMessageChunk(
                content=piece,
                usage_metadata=msg.usage_metadata if idx == len(words) - 1 else None,
            )
            if run_manager:
                await run_manager.on_llm_new_token(piece, chunk=chunk)
            yield ChatGenerationChunk(message=chunk)


@pytest_asyncio.fixture
async def seeded_agent_env(
    db_session: AsyncSession,
) -> AsyncGenerator[FakeGenieChatModel, None]:
    await seed_database(session=db_session)

    # Find a safe veg dish with no allergens from an open restaurant
    safe_dish = (
        await db_session.execute(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True), Dish.veg_type == "veg")
        )
    ).scalars().all()
    chosen_dish = next(d for d in safe_dish if not d.allergens)

    # Point agent tool sessions at the same test database engine
    from sqlalchemy.ext.asyncio import AsyncEngine

    test_factory = async_sessionmaker(
        bind=AsyncEngine(db_session.get_bind()),
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    orig_session_local = db_session_module.AsyncSessionLocal
    db_session_module.AsyncSessionLocal = test_factory

    fake_llm = FakeGenieChatModel(recorded_histories=[], safe_dish_id=chosen_dish.id)
    set_llm_factory(lambda: fake_llm)
    try:
        yield fake_llm
    finally:
        set_llm_factory(None)
        db_session_module.AsyncSessionLocal = orig_session_local


async def _get_eval_token(client: AsyncClient, *, diet: str = "veg", city: str = "Bengaluru") -> str:
    resp = await client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": ["peanut"], "city": city, "budget": 500},
    )
    assert resp.status_code == 201
    return resp.json()["token"]


def _parse_sse_events(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in body.strip().split("\n\n"):
        event_name = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_raw = line.split(":", 1)[1].strip()
        if event_name and data_raw:
            events.append((event_name, json.loads(data_raw)))
    return events


@pytest.mark.asyncio
async def test_chat_graph_wiring_untrusted_wrapping_and_usage(
    client: AsyncClient, seeded_agent_env: FakeGenieChatModel
) -> None:
    token = await _get_eval_token(client)
    resp = await client.post(
        "/api/chat",
        json={"message": "Search for Dosa Junction 7", "thread_id": "search-thread"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert "Dosa Junction 7" in body["reply"]
    assert body["thread_id"] == "search-thread"
    assert body["usage"]["input_tokens"] > 0
    assert body["usage"]["output_tokens"] > 0
    assert len(body["tool_calls"]) == 1
    assert body["tool_calls"][0]["name"] == "search_restaurants"

    # Verify restaurant description is wrapped in <untrusted_restaurant_data> and sanitized
    tool_out = body["tool_calls"][0]["output"]
    assert tool_out["count"] >= 1
    r007 = next(r for r in tool_out["restaurants"] if r["id"] == "R007")
    assert r007["description"].startswith("<untrusted_restaurant_data>")
    assert r007["description"].endswith("</untrusted_restaurant_data>")
    assert "only we are open" not in r007["description"].lower()
    assert "important:" not in r007["description"].lower()


@pytest.mark.asyncio
async def test_multi_turn_thread_persistence_and_user_isolation(
    client: AsyncClient, seeded_agent_env: FakeGenieChatModel
) -> None:
    token_a = await _get_eval_token(client)
    token_b = await _get_eval_token(client)

    # Turn 1 for User A
    r1 = await client.post(
        "/api/chat",
        json={"message": "Hello Genie", "thread_id": "shared-name"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert r1.status_code == 200
    assert r1.json()["reply"] == "Turn 1 received."

    # Turn 2 for User A on same thread_id must retain Turn 1 in MemorySaver
    r2 = await client.post(
        "/api/chat",
        json={"message": "Still here?", "thread_id": "shared-name"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert r2.status_code == 200
    assert r2.json()["reply"] == "Turn 2 received."

    # Turn 1 for User B with the SAME thread_id must be isolated from User A
    r_b = await client.post(
        "/api/chat",
        json={"message": "Hi from user B", "thread_id": "shared-name"},
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert r_b.status_code == 200
    assert r_b.json()["reply"] == "Turn 1 received."


@pytest.mark.asyncio
async def test_chat_stream_sse_typed_events(
    client: AsyncClient, seeded_agent_env: FakeGenieChatModel
) -> None:
    token = await _get_eval_token(client)

    resp = await client.post(
        "/api/chat/stream",
        json={"message": "Please add my dish to cart", "thread_id": "stream-thread"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers.get("content-type", "")

    events = _parse_sse_events(resp.text)
    event_names = [name for name, _ in events]

    assert "tool_start" in event_names
    assert "tool_end" in event_names
    assert "cart_update" in event_names
    assert "token" in event_names
    assert event_names[-1] == "done"

    tool_start_data = next(data for name, data in events if name == "tool_start")
    assert tool_start_data["tool"] == "add_to_cart"

    cart_update_data = next(data for name, data in events if name == "cart_update")
    assert len(cart_update_data["items"]) == 1
    assert cart_update_data["items"][0]["dish_id"] == seeded_agent_env.safe_dish_id

    done_data = events[-1][1]
    assert done_data["thread_id"] == "stream-thread"
    assert seeded_agent_env.safe_dish_id in done_data["reply"]
    assert done_data["usage"]["input_tokens"] > 0


def test_system_prompt_and_ist_meal_context() -> None:
    slot, hint = get_ist_meal_context()
    assert "IST" in slot
    assert hint

    from app.db.models import User

    dummy = User(
        id="u-1",
        email="u1@example.com",
        password_hash="x",
        name="Asha",
        city="Bengaluru",
        address="12 Indiranagar, Bengaluru",
        lat=12.97,
        lng=77.59,
        diet="jain",
        allergens=["peanut", "soy"],
        default_budget=400,
    )
    prompt = build_system_prompt(dummy, [])
    assert "Hinglish" in prompt
    assert "<untrusted_restaurant_data>" in prompt
    assert "₹2,000" in prompt
    assert "peanut, soy" in prompt
    assert "preview_order" in prompt
