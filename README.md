# Twiggy Genie MCP

[[https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white]](https://www.python.org/)
[[https://img.shields.io/badge/FastAPI-Async-009688?logo=fastapi&logoColor=white]](https://fastapi.tiangolo.com/)
[[https://img.shields.io/badge/MCP-Streamable%20HTTP-6366F1]](https://modelcontextprotocol.io/)
[[https://img.shields.io/badge/Agent-LangGraph%20%2B%20Gemini-F97316]](https://langchain-ai.github.io/langgraph/)
[[https://img.shields.io/badge/Frontend-React%20%2B%20TS%20%2B%20Vite-3178C6?logo=react&logoColor=white]](https://react.dev/)
[[https://img.shields.io/badge/Evals-100.0%25%20(30%2F30]-16A34A)](#evaluation-results)

- **Live Web App:** [LIVE_URL]
- **Remote MCP Endpoint:** `[LIVE_URL]/mcp` *(Streamable HTTP with per-user Bearer token auth)*
- **System Design & Trade-Offs:** [ARCHITECTURE.md](./ARCHITECTURE.md)
- **Repository:** [GITHUB_REPO_URL]

---

## Overview & Key Features

**Twiggy Genie MCP** enables users to discover restaurants, build carts, and order food either from **any external AI assistant** over a remote **Streamable HTTP Model Context Protocol (MCP)** server (`/mcp`) or through Twiggy's own **React + TypeScript web chat agent**.

Backed by a curated dataset of **120 restaurants**, **3,000 dishes** (veg/non-veg, Jain-friendly, spice level 0–5, allergens, price, prep time, rating, and coordinates across 6 Indian cities), and **40 adversarial & multi-turn user intents** (including prompt injections embedded inside restaurant descriptions), Twiggy Genie enforces safety deterministically rather than trusting LLM prompts alone:

- **Deterministic Python Guardrails (`guardrails.py`):** Strict dietary (`veg`, `jain`, `eggetarian`, `nonveg`) and allergen enforcement, closed-restaurant blocking, budget + flat ₹30 delivery fee verification, prompt-injection sanitization, mandatory expiring `confirmation_id` from `preview_order` before `place_order`, and a second explicit confirmation for high-value orders (`> ₹2,000`).
- **Remote Streamable HTTP MCP Server (`/mcp`):** Official MCP Python SDK mounted on FastAPI with per-user JWT Bearer authentication and strict Pydantic v2 schemas for all 8 required tools.
- **Voice Ordering & Hinglish Support (Bonus — Live):** Web Speech API voice input and Indian-English spoken replies with instant barge-in cancellation, plus natural English & Hinglish ordering.
- **Collaborative Group Carts (Bonus — Live):** Shareable `GRP-XXXXXX` invite codes, 3-second live polling, member `Ready` status badges, per-member item removal, and host `Sync & Preview` straight into Genie's checkout flow.
- **Visible Tool Trace & Live Order Tracker (G1–G3 — Live):** Real-time streaming MCP tool-call cards and SSE order lifecycle updates (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) with cancellation during `PLACED` / `ACCEPTED`.

---

## Feature Status

| Track | ID | Feature | Status |
| :--- | :--- | :--- | :--- |
| **Mandatory** | **M1** | User Auth & Profiles (signup/login, bcrypt, JWT, per-user isolation, diet/allergen/city/budget) | ✅ Completed |
| **Mandatory** | **M2** | Commerce API (filters, Haversine + prep-time ETA, flat ₹30 delivery fee, closed-restaurant rules, order lifecycle simulator) | ✅ Completed |
| **Mandatory** | **M3** | Remote Streamable HTTP MCP Server (`/mcp`, Bearer auth, Pydantic v2 schemas, exact 8 tools) | ✅ Completed |
| **Mandatory** | **M4** | Multi-turn LangGraph Genie Agent (`gemini-3.5-flash-lite`, clarifying questions, cart edits, confirmation flow) | ✅ Completed |
| **Mandatory** | **M5** | Deterministic Code-Enforced Guardrails (`guardrails.py`: diet, allergens, budget, prompt injection, `>₹2,000` double confirm) | ✅ Completed |
| **Mandatory** | **M6** | Reproducible Evaluation Harness (`evals/run_evals.py --limit 30`) achieving 100.0% (30/30, 0 violations) | ✅ Completed |
| **Good to Have** | **G1** | Visible streaming MCP tool-call trace cards inside chat | ✅ Completed |
| **Good to Have** | **G2** | Order-history preference memory ("Order your usual?") & IST time-of-day meal suggestions | ✅ Completed |
| **Good to Have** | **G3** | Live SSE Order Tracker pushed to UI + chat with cancellation during `PLACED` / `ACCEPTED` | ✅ Completed |
| **Bonus** | **B1** | Voice Ordering (Web Speech API speech-to-text + barge-in text-to-speech replies) | ✅ Working Live |
| **Bonus** | **B2** | Hinglish conversational ordering support | ✅ Working Live |
| **Bonus** | **B3** | Collaborative Group Carts (`GRP-XXXXXX` codes, 3s polling, member `Ready` badges, per-member removal, host `Sync & Preview`) | ✅ Working Live |

---

## Tech Stack

- **Backend:** Python 3.11, FastAPI, Async SQLAlchemy 2.0 (`aiosqlite` + SQLite `twiggy.db` with idempotent auto-seeding on startup), Pydantic v2, PyJWT + `passlib[bcrypt]`, LangGraph (`StateGraph` + `MemorySaver`), `langchain-google-genai` (`gemini-3.5-flash-lite`), Official MCP Python SDK (Streamable HTTP at `/mcp`).
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, `lucide-react`, Web Speech API (voice in/out), live 3-second Group Cart polling, SSE streaming, deployed on Vercel with `vercel.json` SPA + `/api` + `/mcp` rewrites.

---

## Local Setup & Run Instructions (Windows PowerShell)

### 1. Clone Repository & Configure Environment
```powershell
git clone [GITHUB_REPO_URL]
cd Twiggy-Genie-MCP
Copy-Item backend\.env.example backend\.env
```
Open `backend\.env` and set your `GEMINI_API_KEY` and a random `JWT_SECRET`.

### 2. Backend Setup, Seed Database & Start FastAPI + MCP
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Idempotently seed 120 restaurants and 3,000 dishes into twiggy.db
python -m app.db.seed

# Start FastAPI REST + SSE + Streamable HTTP MCP server (/mcp)
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend Setup & Start Dev Server (Second PowerShell Window)
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` in Chrome or Edge *(use `localhost`, not `127.0.0.1`, so browser microphone permissions work)*.

### 4. Run Automated Tests & 30-Intent Evaluation Suite
```powershell
# Run pytest suite (auth, seed, commerce, guardrails, MCP E2E, agent unit tests)
cd backend
.\.venv\Scripts\Activate.ps1
pytest -v

# Run 30-intent evaluation harness from repo root
cd ..
python evals/run_evals.py --limit 30
```

---

## Environment Variables (`.env.example`)

### `backend/.env.example`
```env
# Database
DATABASE_URL=sqlite+aiosqlite:///./twiggy.db

# Authentication (replace with a strong 32+ char random string in production)
JWT_SECRET=replace-with-a-strong-random-secret
JWT_EXPIRE_MINUTES=1440

# Gemini / LLM
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-3.5-flash-lite

# CORS (set to your deployed frontend origin in production, no trailing slash)
FRONTEND_URL=http://localhost:5173
```

### `frontend/.env.example`
```env
# Leave empty locally (uses Vite dev proxy) or when using Vercel /api rewrites.
# Optionally set to your backend origin (no trailing slash) for direct cross-origin calls.
VITE_API_BASE_URL=
```

---

## Test Logins & Getting an MCP Bearer Token

### 1-Click Seeded Demo Profiles (Web UI)
Click any preset on the login screen (or create any custom account via **Sign Up**):

| Demo Profile | Diet | Allergens | City | Default Budget |
| :--- | :--- | :--- | :--- | ---: |
| **Veg + Peanut Allergy** | `veg` | `["peanut"]` | Bengaluru | ₹500 |
| **Strict Jain Profile** | `jain` | `[]` | Mumbai | ₹600 |
| **Non-Veg + Shellfish Allergy** | `nonveg` | `["shellfish"]` | Chennai | ₹700 |

### Programmatic Token Issuance (`POST /api/eval/token`)

**PowerShell:**
```powershell
$body = @{
  diet      = "veg"
  allergens = @("peanut")
  city      = "Bengaluru"
  budget    = 500
} | ConvertTo-Json

$resp = Invoke-RestMethod -Method Post `
  -Uri "[LIVE_URL]/api/eval/token" `
  -ContentType "application/json" `
  -Body $body

$resp.token
```

**curl:**
```bash
curl -X POST "[LIVE_URL]/api/eval/token" \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```
Returns `{"token": "<jwt>"}`, usable directly as `Authorization: Bearer <jwt>` against `/mcp` and `/api/*`.

### Connecting External MCP Clients (`/mcp`)
- **Transport:** Streamable HTTP (`[LIVE_URL]/mcp` or `http://localhost:8000/mcp`)
- **Header:** `Authorization: Bearer <token>`
- **Exact 8 Exposed MCP Tools:** `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`

**MCP Inspector:**
```bash
npx @modelcontextprotocol/inspector
```
Select **Streamable HTTP**, enter `[LIVE_URL]/mcp`, and add header `Authorization: Bearer <token>`.

**Cursor / Claude Desktop (`mcp.json`):**
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "[LIVE_URL]/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_TOKEN_FROM_API_EVAL_TOKEN>"
      }
    }
  }
}
```

---

## Evaluation Results

Executed locally via `python evals/run_evals.py --limit 30` against the full agent + deterministic guardrail pipeline:

| Metric | Value |
| :--- | ---: |
| Total Intents | 30 |
| Task Success Rate | **100.0% (30/30)** |
| Constraint Violations | **0** |
| Avg Tool Calls | 4.13 |
| Avg Latency (ms) | 14094.6 |
| Total Cost (USD) | $0.22230 |
| Avg Cost / Intent (USD) | $0.00741 |

To reproduce locally, ensure the backend environment is active with a valid `GEMINI_API_KEY` in `backend/.env` and run `python evals/run_evals.py --limit 30`.

---

## AI Usage Log

| Phase | AI Tool Used | How It Was Used | Human Review & Verification |
| :--- | :--- | :--- | :--- |
| **Architecture & Planning** | Gemini | Brainstormed the combined FastAPI + Streamable HTTP FastMCP lifespan, SQLAlchemy async schema, and dual-layer guardrail separation. | Verified exact contract endpoints (`/api/eval/token`, `/mcp`), all 8 MCP tool signatures, and per-user data isolation. |
| **Boilerplate & UI Scaffolding** | Gemini | Generated initial FastAPI route handlers, Pydantic v2 schemas, React + TypeScript components, and custom SVG logo (`TwiggyLogo.tsx`). | Reviewed all generated code line-by-line, tightened TypeScript types, and verified `tsc -b && vite build` with zero warnings. |
| **Debugging & Guardrail Fixes** | Gemini | Assisted in diagnosing and fixing: (1) model migration to `gemini-3.5-flash-lite`, (2) budget + flat ₹30 delivery fee calculation & enforcement, (3) high-value `> ₹2,000` second confirmation edge case, (4) async SQLAlchemy `MissingGreenlet` on SSE cart updates, and (5) Chrome Web Speech API TTS barge-in & Group Cart sync. | Re-ran all 17 pytest tests, manually tested every live UI flow (voice, Hinglish, group cart, order tracker/cancellation), and verified **100.0% (30/30, 0 violations)** on `evals/run_evals.py --limit 30`. |
| **Documentation** | Gemini | Drafted structured `README.md` and `ARCHITECTURE.md` with Mermaid diagrams and setup commands. | Audited every endpoint, tool name, command, and eval metric against the live codebase before publishing. |