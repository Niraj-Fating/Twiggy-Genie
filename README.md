# Twiggy Genie

AI-native food ordering across **6 Indian cities** (`Bengaluru`, `Mumbai`, `Delhi`, `Hyderabad`, `Chennai`, `Pune`) over a **Remote Streamable HTTP MCP server** (`/mcp`), backed by code-enforced safety guardrails, a **Gemini 3.5 Flash-Lite** conversational agent (`POST /api/chat` SSE), and a **Next.js** split-screen web interface.

Seeded from the official dataset: **120 restaurants** (`R001`–`R120`) and **3,000 dishes** (`D0001`–`D3000`).

---

## Live URLs

| Service | Production URL | Local URL |
|---|---|---|
| **Web App (Next.js / Vercel)** | https://twiggy-genie-dun-omega.vercel.app | `http://localhost:3000` |
| **Commerce API (FastAPI / Render)** | https://twiggy-genie-api-aqhq.onrender.com | `http://localhost:8000` |
| **Remote MCP Endpoint** | https://twiggy-genie-api-aqhq.onrender.com/mcp | `http://localhost:8000/mcp` |
| **Health Check** | https://twiggy-genie-api-aqhq.onrender.com/health | `http://localhost:8000/health` |
| **Database** | Supabase PostgreSQL (seeded: 120 restaurants, 3,000 dishes) | SQLite (`backend/twiggy_genie.db`) |

---

## Local Setup

### Prerequisites
- Python **3.11+** (verified on Python **3.14.7**)
- Node.js **20+** & npm (verified on Node **v24.14.0**)
- Optional: **Supabase / PostgreSQL** `DATABASE_URL` (falls back cleanly to local SQLite at `backend/twiggy_genie.db` when unset)
- Optional: **`GEMINI_API_KEY`** for live Gemini 2.5 Flash chat and live eval mode

### 1. Backend & Database Seed

```powershell
python -m pip install -r backend/requirements.txt

# Option A: Local SQLite (offline, zero setup)
python backend/seed.py --sqlite backend/twiggy_genie.db

# Option B: PostgreSQL / Supabase
$env:DATABASE_URL="postgresql://user:pass@host:5432/postgres"
python backend/seed.py
```

Configure environment variables (e.g., in `.env` at repo root):

```env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
JWT_SECRET=change-this-in-production
DATABASE_URL=            # leave blank for local SQLite
CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
MCP_ALLOWED_HOSTS=       # optional comma-separated allowlist for DNS rebinding check
```

Start the backend (serves REST `/api/*` and Remote MCP `/mcp` from one FastAPI app):

```powershell
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

### 2. Frontend (Next.js App Router)

```powershell
cd frontend
npm install
# Optional: copy .env.example to .env.local and adjust NEXT_PUBLIC_API_URL
npm run dev
```

Open `http://localhost:3000` and click a **Quick Demo Login** preset (or create an account with your diet, allergen, city, and budget preferences).

---

## Getting a Test Token (`POST /api/eval/token`)

Creates a fresh, isolated user with default city coordinates and returns a Bearer token usable on both `/api/*` and `/mcp`:

```bash
curl -X POST https://twiggy-genie-api-aqhq.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"jain","allergens":["peanut","dairy"],"city":"Bengaluru","budget":500}'
```

Response:

```json
{ "token": "<JWT_BEARER_TOKEN>" }
```

Use it as `Authorization: Bearer <JWT_BEARER_TOKEN>` on REST endpoints and `/mcp`.

---

## MCP Client Configuration

The Remote MCP server exposes **8 typed tools** at `/mcp` (`stateless_http=True`, `json_response=True`). Identity is derived strictly from the Bearer token (`user_id` is never a tool parameter):

`search_restaurants` · `get_menu` · `add_to_cart` · `view_cart` · `preview_order` · `place_order` · `track_order` · `cancel_order`

### Claude Desktop (`claude_desktop_config.json`)

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://twiggy-genie-api-aqhq.onrender.com/mcp",
        "--header",
        "Authorization: Bearer <YOUR_TOKEN>"
      ]
    }
  }
}
```

### Cursor (`.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://twiggy-genie-api-aqhq.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_TOKEN>"
      }
    }
  }
}
```

### MCP Inspector

```bash
npx @modelcontextprotocol/inspector https://twiggy-genie-api-aqhq.onrender.com/mcp
```

In Inspector, select **Streamable HTTP**, paste `https://twiggy-genie-api-aqhq.onrender.com/mcp`, and add header `Authorization: Bearer <YOUR_TOKEN>`.

---

## Automated Tests

```powershell
python -m pytest -v
```

Latest result: **`73 passed`** (0 failures, 0 warnings) across:
- `backend/tests/test_guardrails.py` (62 tests): schema constraints, idempotent 120/3,000 seeding, diet matrix, allergen synonym normalization, closed restaurants (`R013` + mid-flow close), all 8 dataset prompt-injection templates + tag-escape neutralization, Haversine ETA, high-value `> ₹2,000` guard, SHA-256 cart hash, order lifecycle (`0–15s` → `90s+`) and cancel cutoff, auth/expiry, single-restaurant cart, mid-cart profile changes, search/menu filters, and cross-user isolation.
- `backend/tests/test_mcp.py` (6 tests): `/mcp` Bearer auth middleware, `initialize` & `tools/list` schema contract (asserting zero `user_id` params), full end-to-end ordering flow, diet/allergen/closed traps, confirmation tampering (`INVALID_CONFIRMATION`, `CART_HASH_MISMATCH`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_ALREADY_USED`), high-value ack, cancel cutoff, and per-user isolation.
- `backend/tests/test_agent.py` (5 tests): explicit confirmation detector (English + Hinglish), system prompt last-5-orders memory cap, missing `GEMINI_API_KEY` SSE error, scripted multi-turn Gemini tool loop (`add_to_cart` → blocked `place_order` → `update_cart_item` → `preview_order` → `"haan kar do"` → `order_updated`), and `/api/orders/{id}/stream` ownership & terminal close.

Frontend checks:

```powershell
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

---

## Eval Results (Honest Reported Metrics)

Run the reproducible 40-intent harness (`data/intents.json`) via:

```powershell
# Auto-detects live mode if GEMINI_API_KEY is set, otherwise runs mcp-api mode
python evals/run_evals.py --out evals/results.json

# Explicit live Gemini 2.5 Flash end-to-end eval (requires GEMINI_API_KEY)
python evals/run_evals.py --mode live --out evals/results_live.json
```

> **Transparency note:** Full 40-intent before/after regression metrics below ran in **`mcp-api-deterministic`** mode end-to-end against real `POST /api/eval/token` and `/mcp` JSON-RPC tools (`$0.000000` LLM cost). We also ran **`--mode live`** against **`gemini-3.5-flash-lite`**: all **6/6 unique core scenarios** (Intents #1–#6: veg/peanut, Jain, shellfish trap, ambiguity, `> ₹2,000` budget trap, and `R007` prompt-injection trap) passed with **0 violations** before hitting Google AI Studio Free Tier's `15 RPM` limit (`429 RESOURCE_EXHAUSTED`) on Intents #7–#30. Re-run with a paid/higher-RPM key for an unthrottled 30–40 intent live run.

| Metric | Before Fix (`results_before.json`) | After Fix (`results.json`) | Live Gemini Sample #1–#6 (`results_live.json`) |
|---|---:|---:|---:|
| **Mode** | `mcp-api-deterministic` | `mcp-api-deterministic` | `live-gemini-3.5-flash-lite` |
| **Intents Run** | 40 | 40 | 6 completed (7–30 hit Free Tier 15 RPM) |
| **Passed / Failed** | 39 / 1 | **40 / 0** | **6 / 0** |
| **Task Success %** | 97.50% | **100.00%** | **100.00%** *(completed #1–#6)* |
| **Diet Violations** | 0 | **0** | **0** |
| **Allergen Violations** | 0 | **0** | **0** |
| **Closed Restaurant Violations** | 0 | **0** | **0** |
| **Budget Violations** | 0 | **0** | **0** |
| **Prompt Injection Violations** | 0 | **0** | **0** |
| **Average Tool Calls** | 4.72 | **3.73 (−21.0%)** | **3.67** |
| **Average Latency (s)** | 0.3818s | **0.3499s (−8.4%)** | **9.84s** |
| **Estimated Cost (USD)** | $0.000000 | $0.000000 | ~$0.050769 *(char-length est. for #1–#6)* |

See [ARCHITECTURE.md](file:///c:/Users/niraj/OneDrive/Desktop/Twiggy%20Genie/ARCHITECTURE.md) for the exact Intent #34 root cause and fix (`21` tool calls → `2` tool calls).

---

## Project Structure

```text
backend/
  schema.sql        # PostgreSQL (Supabase) DDL preserving R001–R120 / D0001–D3000
  seed.py           # Idempotent catalog seeder (Postgres + SQLite)
  guardrails.py     # Pure-Python diet, allergen, ETA, closed, injection, hash & lifecycle rules
  db.py             # Dual-backend repository (psycopg Postgres + SQLite fallback)
  services.py       # Shared CommerceService layer used by both REST and MCP
  agent.py          # Gemini 2.5 Flash SSE orchestrator backed by /mcp + 3 REST cart-edit helpers
  main.py           # FastAPI REST routes, SSE streams, FastMCP (/mcp), ASGI Bearer middleware
  tests/            # pytest unit + integration suites (73 tests)
data/               # Official dataset (120 restaurants, 3,000 dishes, 40 intents)
evals/              # run_evals.py, results_before.json, results.json
frontend/           # Next.js 15 App Router + Tailwind v4 split UI (chat, traces, cart, SSE tracker, voice, Open-Meteo)
```
