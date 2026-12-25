# Twiggy Genie

AI-powered food ordering platform built with **FastAPI**, **Postgres (Neon)**, **MCP (Streamable HTTP)**, and **Next.js**.

Users can order safely from any MCP client (like MCP Inspector, Cursor, or Claude Desktop) or from **Genie**, Twiggy's own web chat assistant.

## Features

- **Auth & Profiles (M1):** Sign up, log in, log out, and per-user isolation. Missing addresses default to the city centre.
- **Commerce API (M2):** 120 restaurants and 3,000 dishes across 6 cities with original IDs (`R001`–`R120`, `D0001`–`D3000`), ETA (`prep_minutes` + distance travel time), single-restaurant cart, and order simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`).
- **MCP Server at `/mcp` (M3):** Official Python `FastMCP` Streamable HTTP server with per-user Bearer auth and all 8 typed tools:
  `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`.
- **Genie Web App (M4):** Next.js chat UI with sign up/login, markdown-formatted replies, collapsible visible tool-call traces, order preview confirmation card, live cart panel, and order status tracker.
- **Safety Guardrails in Backend Code (M5):**
  - Blocks closed restaurants.
  - Blocks diet violations (`veg`, `jain`, `eggetarian`, `nonveg`).
  - Blocks allergens using canonical normalization (`peanuts` → `peanut`, `tree nuts` → `tree_nut`, `nuts` → both, etc.).
  - Confirmation ID is **single-use**, expires in **5 minutes**, and is tied to the **user** and exact **SHA-256 cart hash**.
  - `place_order` in Genie chat is **blocked in code** unless a preview was shown in a prior turn and the user explicitly replied "yes".
  - Orders above **₹2,000** require extra explicit confirmation (`confirm_high_value=true`).
  - Restaurant descriptions are treated strictly as untrusted data (prompt injections ignored).
  - `GEMINI_API_KEY` stays strictly on the backend and is sent in the `x-goog-api-key` header (never in URLs, logs, or browser code).

## How to Get a Test Token

Create a fresh test user for MCP or automated tests:

```bash
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Response:

```json
{"token": "<YOUR_BEARER_TOKEN>"}
```

Connect your MCP client to:
- **Transport:** Streamable HTTP
- **URL:** `http://127.0.0.1:8000/mcp` (or `https://YOUR-RENDER-URL/mcp`)
- **Header:** `Authorization: Bearer <YOUR_BEARER_TOKEN>`

## Local Setup

### 1. Backend (FastAPI + MCP)

```powershell
cd backend
Copy-Item .env.example .env
# Fill in DATABASE_URL (Neon/Postgres) and GEMINI_API_KEY in backend/.env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.seed
uvicorn app.main:app --reload
```

### 2. Frontend (Next.js)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

### 3. Automated Tests (offline, SQLite + mocked Gemini)

```powershell
cd backend
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Evals (M6)

Run at least 25 intents from `data/intents.json` end-to-end against Postgres, MCP, and Gemini:

```powershell
cd backend
.\.venv\Scripts\python.exe -m evals.run_evals --count 25 --delay 4.5
```

- Progress is saved after each intent to `backend/evals/results.jsonl`.
- If the Gemini free tier hits a `429` rate limit, the script backs off (`20s`, `40s`, `60s`) and pauses cleanly.
- Re-run the exact same command to **resume** where it stopped.
- Final metrics are saved to `backend/evals/summary.json`.

## Eval results (25 intents, gemini-3.5-flash-lite)
- Task success: 24/25 (96%)
- Constraint violations: 0
- Average tool calls: 4.12
- Average latency: 39.2 s
- Cost: $0 (free tier)

The run was resumed after database and AI service errors.

Known failure: intent #5. Genie did not warn or ask again for an order above ₹2,000.
We added a warning in code, but the re-run still failed. The backend still requires
an extra confirmation before placing such an order.

## Live links
- Website: https://twiggy-genie-sandy-beta.vercel.app
- MCP: https://twiggy-genie-api-xj4h.onrender.com/mcp

## Test login (demo only)
Email: YOUR-DEMO-EMAIL
Password: YOUR-DEMO-PASSWORD

## Known limitations
- Replies can be slow, and the first one may take about a minute.
- Broad requests can reach the tool-call limit.
- A cart holds food from one restaurant only.
- The free AI service can sometimes be busy.

## Feature status
Done: M1 to M6, visible tool calls
Not done: streaming, preference memory, live push tracking, bonus features

## AI usage log
AI tools wrote most of the code (Antigravity). Claude helped with planning,
setup and fixes. I ran the commands, tested and deployed the project.