# Architecture

## Overview

Twiggy Genie has three pieces sharing one set of backend safety rules:

```mermaid
flowchart LR
    U["User Browser (Next.js)"] -->|"Bearer token"| API["FastAPI Backend"]
    C["External MCP Client (Inspector / Cursor / Claude)"] -->|"Bearer token"| MCP["/mcp Streamable HTTP (FastMCP)"]
    API -->|"/api/chat (Gemini API)"| AGENT["Genie Agent Loop"]
    AGENT -->|"x-goog-api-key header"| GEMINI["Gemini REST API"]
    AGENT -->|"In-process ASGITransport"| MCP
    API --> SVC["Commerce & Guardrail Services"]
    MCP --> SVC
    SVC --> DB[("Postgres (Neon)")]
```

## Key Design Decisions

### 1. All Safety Checks Live in Backend Code

Prompts can be tricked by prompt injections inside restaurant descriptions or unexpected LLM outputs. Every critical rule lives in `backend/app/services/guardrails.py` and `backend/app/services/commerce.py`:

- **Closed restaurants:** Rejected at both `add_to_cart` and `preview_order` / `place_order`.
- **Diet enforcement:**
  - `veg`: allows only `veg`
  - `jain`: allows only `veg` with `jain_friendly=true`
  - `eggetarian`: allows `veg` and `egg`
  - `nonveg`: allows all
- **Allergen normalization (`app/constants.py`):** Exact dataset allergens are `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, and `tree_nut`. Aliases and plurals (`peanuts`, `groundnuts`, `tree-nuts`, `soya`, `milk`, `eggs`, `wheat`, `prawns`) are normalized on both user profiles and dish checks. Generic `nut`/`nuts` blocks both `peanut` and `tree_nut`.
- **Profile change re-check:** `preview_order` and `place_order` re-validate the cart in case the user changed their diet or allergens after adding an item.
- **Prompt injection defense:** Restaurant descriptions are returned as plain data fields with explicit warnings in MCP instructions and Gemini system instructions — never executed or trusted as commands.

### 2. Why the Confirmation ID Lives in Code

`place_order` never trusts the LLM alone:

1. `preview_order` creates a row in `order_confirmations` with:
   - Random ID (`CONF-...`)
   - `user_id` (cannot be used by another user)
   - `cart_hash` (SHA-256 of user, restaurant, sorted dish IDs, quantities, unit prices, and total)
   - `expires_at` (**5 minutes**)
   - `used_at` (starts `NULL`)
   - `requires_high_value_ack` (`true` when `total_amount > 2000`)
2. `place_order` checks existence, ownership, expiry, exact cart hash match, and `confirm_high_value=true` (when > ₹2,000), then claims the row atomically with `UPDATE ... WHERE used_at IS NULL` so it is strictly **single-use**.

### 3. How Genie Decides to Ask vs Act

- **Ask:** When a user's request is ambiguous, Genie asks one clarifying question before ordering.
- **Always confirm before ordering:** In `backend/app/services/genie_agent.py`, `check_place_order_gate()` **blocks** `place_order` in code unless:
  1. `preview_order` already ran in a **previous turn** (never allows `preview_order` → `place_order` in the same turn).
  2. The user's latest message matches an explicit confirmation (`yes`, `confirm`, `go ahead`, etc.) with no negation (`no`, `wait`, `swap`, `cancel`).
  3. For totals above ₹2,000, the previous assistant message explicitly mentioned `2,000` before `confirm_high_value=true` is allowed.

### 4. Secrets & Auth

- Passwords are hashed with `hashlib.scrypt` and random salts.
- Bearer tokens are random opaque tokens; only their SHA-256 hashes are stored in `auth_tokens`.
- `GEMINI_API_KEY` stays strictly in `backend/.env` (or Render environment variables), is sent via the `x-goog-api-key` header, and is never logged or returned in client errors.
- `NEXT_PUBLIC_API_URL` is the only config the browser ever reads.
