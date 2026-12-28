# Twiggy Genie MCP — System Architecture

## 1. System Architecture Diagram

```mermaid
flowchart LR
    subgraph Clients["Client Layer"]
        UI["React + TS Web App (Chat, Voice, Live Cart, Group Cart, Order Tracker)"]
        EXT["External MCP Clients (MCP Inspector, Claude Desktop, Cursor, Eval Harness)"]
    end

    subgraph Edge["API & Protocol Layer (FastAPI)"]
        REST["REST & SSE Endpoints (/api/auth/*, /api/chat/stream, /api/group-cart/*, /api/orders/*/stream)"]
        MCP["Streamable HTTP MCP Server (/mcp + Bearer JWT Auth)"]
    end

    subgraph Intelligence["Agent Layer"]
        AGENT["LangGraph Genie Agent (StateGraph + MemorySaver)"]
        LLM["Gemini LLM (gemini-3.5-flash-lite)"]
    end

    subgraph Core["Shared Domain & Safety Layer"]
        GUARD["Deterministic Guardrails (guardrails.py)"]
        COMMERCE["Async Commerce Service (commerce.py)"]
        GROUP["Group Cart Service (group_cart.py)"]
    end

    subgraph State["Persistence & Live Lifecycle"]
        DB["Async SQLite (twiggy.db, Auto-Seeded on Startup)"]
        SIM["Order Lifecycle Simulator + SSE Pub-Sub Broker"]
    end

    UI -->|"HTTPS + SSE + 3s Poll"| REST
    EXT -->|"Streamable HTTP + Bearer JWT"| MCP
    REST --> AGENT
    REST --> COMMERCE
    REST --> GROUP
    AGENT <--> LLM
    AGENT --> COMMERCE
    MCP --> COMMERCE
    COMMERCE --> GUARD
    GUARD --> DB
    COMMERCE --> SIM
    GROUP -->|"Host Sync & Preview"| COMMERCE
    SIM -.->|"Live Status SSE"| UI
```

### Request Lifecycle Highlights
- **Single Source of Truth:** Both the internal LangGraph agent and external `/mcp` clients call the exact same `commerce.py` + `guardrails.py` service layer. There is no bypass path around safety checks.
- **Vercel Deployment Routing (`vercel.json`):** Rewrites `/api/*` and `/mcp` directly to the FastAPI backend while falling back all SPA routes (such as `/group/GRP-XXXXXX`) to `index.html`.
- **Per-User Isolation:** Every `/api/*` and `/mcp` call authenticates a signed JWT Bearer token and scopes all database queries (`cart_items`, `order_previews`, `orders`) strictly to `user.id`.

---

## 2. Data Model

```mermaid
erDiagram
    USERS ||--o{ CART_ITEMS : owns
    USERS ||--o{ ORDER_PREVIEWS : creates
    USERS ||--o{ ORDERS : places
    RESTAURANTS ||--o{ DISHES : serves
    DISHES ||--o{ CART_ITEMS : referenced_by
    RESTAURANTS ||--o{ ORDERS : fulfills

    USERS {
        string id PK
        string email UK
        string password_hash
        string name
        string city
        string address
        float lat
        float lng
        string diet
        json allergens
        int default_budget
    }
    RESTAURANTS {
        string id PK
        string name
        string city
        string cuisine
        string description
        float lat
        float lng
        float rating
        string open_hours
        bool is_open
        int price_band
    }
    DISHES {
        string id PK
        string restaurant_id FK
        string name
        string veg_type
        bool jain_friendly
        int spice_level
        json allergens
        int price
        int prep_minutes
        float rating
    }
    CART_ITEMS {
        int id PK
        string user_id FK
        string dish_id FK
        int quantity
    }
    ORDER_PREVIEWS {
        string confirmation_id PK
        string user_id FK
        string restaurant_id FK
        json items_snapshot
        int subtotal
        int delivery_fee
        int total_amount
        bool requires_high_value_confirm
        datetime expires_at
        bool used
    }
    ORDERS {
        string order_id PK
        string user_id FK
        string restaurant_id FK
        json items
        int total_amount
        string delivery_address
        int eta_minutes
        string status
        datetime created_at
        datetime updated_at
    }
```

### Persistence & In-Memory Structures
- **SQLite / Async SQLAlchemy (`twiggy.db`):**
  - `users`: Stores hashed credentials, location (`city`, `address`, `lat`, `lng`), and immutable safety preferences (`diet`, `allergens`, `default_budget`).
  - `restaurants` & `dishes`: Auto-seeded idempotently on startup from `twiggy_genie_v1/` (120 restaurants `R001`–`R120`, 3,000 dishes `D0001`–`D3000`).
  - `cart_items`: Per-user active cart enforcing single-restaurant cart integrity (`replace_cart=True` required to switch restaurants).
  - `order_previews` *(implemented in SQLAlchemy as `order_confirmations`)*: Stores the server-issued `confirmation_id` with a 5-minute TTL, immutable item snapshot, exact `subtotal + ₹30 = total_amount`, `requires_high_value_confirm` flag, and single-use `used` bit.
  - `orders`: Persists placed orders and tracks live transitions (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, or `CANCELLED`).
- **In-Memory Collaborative Group Cart (`group_cart.py`):**
  - `GroupCart`: Keyed by `code` (`GRP-XXXXXX`), stores `host_user_id`, `restaurant_id`, `restaurant_name`, `members` (map of `user_id → {name, is_ready}`), `all_ready`, and `entries: list[GroupCartEntry]`.
  - `GroupCartEntry`: Stores `entry_id`, `dish_id`, `dish_name`, `price`, `quantity`, `added_by_user_id`, and `added_by_name` (enabling per-member item removal). When the host clicks **Sync & Preview**, all entries merge atomically into the host's SQLite `cart_items` table and trigger `view_cart` + `preview_order`.

---

## 3. Safety, Guardrails & Agent Design

### Why `confirmation_id` Is Generated & Validated in Backend Code
An LLM can hallucinate confirmation strings, skip showing the user a total, or be coerced by prompt injection into calling `place_order` prematurely. To eliminate this class of failure:
1. `preview_order` validates the cart against all guardrails, computes `subtotal + ₹30 delivery_fee = total_amount`, writes a signed server-side record with a 5-minute `expires_at` TTL, and returns `confirmation_id`.
2. `place_order` refuses to execute unless the supplied `confirmation_id` exists in the database, belongs to the authenticated `user.id`, is unused, and has not expired.
3. Because `place_order` also checks `requires_high_value_confirm`, any order strictly above ₹2,000 is rejected with `HIGH_VALUE_CONFIRMATION_REQUIRED` unless `confirm_high_value=True` is explicitly passed after a second user confirmation.

### Deterministic Python Guardrails (`guardrails.py`)
Every rule is enforced in **two layers** — guided in the system prompt (`graph.py`) and strictly enforced in Python (`guardrails.py` + `commerce.py`):

| Guardrail | Deterministic Code Enforcement |
| :--- | :--- |
| **Dietary Restrictions** | `add_to_cart` & `preview_order` enforce `jain` (`jain_friendly=True`), `veg` (`veg_type == "veg"`), and `eggetarian` (`veg`/`egg`), raising `DIET_VIOLATION`. |
| **Allergen Blocking** | Case-insensitive intersection between `user.allergens` and `dish.allergens` blocks unsafe additions with `ALLERGEN_VIOLATION` and surfaces `safety_warnings` in `get_menu`. |
| **Closed Restaurants** | `add_to_cart` & `preview_order` check `restaurant.is_open` and reject closed kitchens with `RESTAURANT_CLOSED`. |
| **Budget & ₹30 Delivery Fee** | Flat ₹30 delivery fee is always added server-side in `view_cart` and `preview_order`; the agent verifies `subtotal + 30 <= budget` before recommending or previewing. |
| **High-Value (`> ₹2,000`)** | `HIGH_VALUE_THRESHOLD = 2000` sets `requires_high_value_confirm=True` in `preview_order` and blocks `place_order` until `confirm_high_value=True`. |
| **Prompt-Injection Defense** | `sanitize_restaurant_text()` strips adversarial instruction patterns from restaurant descriptions before returning data to the LLM or MCP clients; the agent additionally wraps external text inside `<untrusted_restaurant_data>` tags. |
| **Cancellation Window** | `cancel_order` only permits cancellation while status is `PLACED` or `ACCEPTED`, rejecting later stages with `CANCELLATION_NOT_ALLOWED`. |

### Clarifying Questions vs. Immediate Action
The LangGraph Genie agent follows a clear decision boundary:
- **Act immediately** when the user's request is actionable and unambiguous (e.g., *"Show me spicy veg dishes in Bengaluru under ₹400"* or *"Add 2 Paneer Tikka from R001"*): call `search_restaurants` / `get_menu` / `add_to_cart` right away.
- **Ask a concise clarifying question first** when key parameters are missing or ambiguous (e.g., *"Order something nice for dinner"* with no cuisine/dish preference, switching restaurants when a cart already has items, or offering safe alternatives when a requested dish violates diet/allergens or isn't available open in that city).
- **Always pause for confirmation** after `preview_order` (showing itemized subtotal, ₹30 delivery fee, total, ETA, and address) before calling `place_order`, and pause a **second** time whenever `total_amount > ₹2,000`.

---

## 4. Engineering Trade-Offs

| Decision | Choice Made | Alternative Considered | Rationale & Trade-Off |
| :--- | :--- | :--- | :--- |
| **Database** | **Async SQLite (`aiosqlite`) with idempotent startup auto-seeding** | Managed PostgreSQL (Neon / Supabase / RDS) | Zero-cost, zero external connection failures, instant cold-start seeding of 3,000 dishes, and guaranteed uptime through Jan 31 without DB sleep/pause limits. Trade-off: ephemeral local disk on free-tier restarts (mitigated by idempotent auto-seeding; SQLAlchemy 2.0 async allows 1-line migration to Postgres via `DATABASE_URL`). |
| **Group Cart Sync** | **In-memory `GroupCart` store + 3-second client polling** | Redis + WebSockets | Zero external broker dependencies and immune to WebSocket proxy timeouts on free-tier hosts while feeling near-real-time for 2–8 person group orders. Trade-off: active unplaced group sessions reset on server restart; SSE is reserved for chat streaming and live order tracking. |
| **Safety Enforcement** | **Dual-layer: System Prompt + Deterministic Python (`guardrails.py`)** | Prompt-only guardrails | Prompt-only safety degrades under multi-turn drift and adversarial menu injections, and offers zero protection when external MCP clients call `/mcp` directly. Deterministic code enforcement guarantees **0 constraint violations** across all 30 intents and hidden MCP tests. |
| **LLM Selection** | **`gemini-3.5-flash-lite`** | Heavier reasoning models (Pro / frontier models) | Delivers low per-intent cost (**$0.00741/intent**, **$0.22230** total across 30 intents) and fast multi-step tool calling (**4.13 avg tool calls**, **100.0% 30/30** pass rate) because safety and math are offloaded to deterministic Python schemas and guardrails rather than expensive reasoning tokens. |
| **MCP Hosting** | **Single-process FastAPI + mounted Streamable HTTP FastMCP (`/mcp`)** | Separate MCP microservice | Shares one SQLAlchemy engine, JWT auth verifier, and `OrderSimulator` SSE broker in a single deployable container, cutting latency and deployment complexity in half. |

## End-to-End Project Methodology

Twiggy Genie follows a linear, safety-enforced workflow from dataset ingestion to live delivery:

1. **Data Modeling & Idempotent Seeding:** Defined 6 async SQLAlchemy models (`users`, `restaurants`, `dishes`, `cart_items`, `order_confirmations`, `orders`) with DB-level constraints (`CHECK`, `UNIQUE`, cascading FKs) and auto-seeded 120 restaurants and 3,000 dishes into SQLite on startup.
2. **Authentication & Per-User Isolation:** Implemented password hashing with Bcrypt and stateless JWT auth via PyJWT. Every REST route, LangGraph tool, and MCP call resolves the authenticated `User` from `Authorization: Bearer <token>`, isolating carts, orders, and profiles per user.
3. **Unified Commerce & Guardrail Layer:** Built core logic once in `backend/app/services/` (search with ETA = prep + distance travel, menu filtering, cart management, and group carts). Enforced diet, allergen, closed-restaurant, prompt-injection sanitization, 5-minute single-use `confirmation_id`, and `> ₹2,000` double-confirmation rules deterministically in Python.
4. **Dual AI Interface (MCP + LangGraph Agent):** Exposed 8 Pydantic-typed tools over Streamable HTTP at `/mcp` via FastMCP for external AI clients, and built a stateful LangGraph (`StateGraph` + `MemorySaver`) agent powered by Gemini with IST meal context, order-history memory, Hinglish support, and visible SSE tool-call traces.
5. **Real-Time Tracking & Collaborative Ordering:** Added an `asyncio` order-status simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) broadcasting over an in-memory SSE broker. Extended with live group carts (copyable `GRP-XXXXXX` code, searchable safe menu, member Ready toggles, host-only checkout, real-time cancel/delivery sync, and shared order history with reorder).
6. **Accessible Voice-First Frontend:** Built a responsive React + TypeScript + Vite + Tailwind CSS interface with live cart sync, order tracker, and zero-cost browser Web Speech API support for STT voice input (clean reset on send) and TTS spoken replies (single locked voice, stripped markdown/emojis).
7. **Testing, Evals & Cloud Deployment:** Verified all layers with `pytest` (17/17 passing) and an end-to-end 30-intent eval harness (`30/30` success, `0` violations, avg `4.13` tool calls, `14.1s` latency). Deployed frontend on Vercel and backend on Render via GitHub auto-deploy with scheduled `/health` keep-alive pings.
