"""End-to-end HTTP tests for the Twiggy Genie Remote Streamable HTTP MCP server (/mcp)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.db import Database
from backend.main import create_access_token, create_app
from backend.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = ROOT_DIR / "data"

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


# ---------------------------------------------------------------------------
# Fixtures & MCP HTTP helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Database:
    db = Database(sqlite_path=tmp_path / "test_mcp_twiggy.db")
    seed_database(db=db, data_dir=DATA_DIR)
    return db


@pytest.fixture()
def client(seeded_db: Database) -> TestClient:
    app = create_app(db=seeded_db)
    with TestClient(app) as tc:
        yield tc


def _get_eval_token(client: TestClient, **profile: Any) -> str:
    resp = client.post("/api/eval/token", json=profile)
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def _mcp_rpc(
    client: TestClient,
    token: str | None,
    method: str,
    params: dict[str, Any] | None = None,
    request_id: int = 1,
) -> Any:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        payload["params"] = params
    return client.post("/mcp", headers=headers, json=payload)


def _call_tool(
    client: TestClient,
    token: str,
    name: str,
    arguments: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any]]:
    resp = _mcp_rpc(
        client,
        token,
        "tools/call",
        {"name": name, "arguments": arguments or {}},
    )
    assert resp.status_code == 200, f"{name} HTTP {resp.status_code}: {resp.text}"
    assert "application/json" in resp.headers.get("content-type", "")
    envelope = resp.json()
    assert "error" not in envelope, f"JSON-RPC protocol error: {envelope}"
    result = envelope["result"]
    is_error = bool(result.get("isError", False))
    text = result["content"][0]["text"]
    if is_error and text.startswith(f"Error executing tool {name}: "):
        text = text.split(": ", 1)[1]
    return is_error, json.loads(text)


# ---------------------------------------------------------------------------
# Auth middleware & REST coexistence
# ---------------------------------------------------------------------------


def test_mcp_bearer_auth_middleware(client: TestClient) -> None:
    # REST /health remains unaffected by /mcp auth middleware.
    assert client.get("/health").status_code == 200

    # Missing Authorization header -> 401
    missing = _mcp_rpc(client, None, "tools/list")
    assert missing.status_code == 401
    assert missing.headers.get("www-authenticate") == "Bearer"
    assert missing.json()["error_code"] == "UNAUTHORIZED"

    # Malformed scheme -> 401
    bad_scheme = client.post(
        "/mcp",
        headers={
            "Authorization": "Basic abc123",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert bad_scheme.status_code == 401

    # Invalid signature -> 401
    tampered = _mcp_rpc(client, "not.a.validjwt", "tools/list")
    assert tampered.status_code == 401
    assert tampered.json()["error_code"] == "INVALID_TOKEN"

    # Expired token -> 401 TOKEN_EXPIRED
    valid_tok = _get_eval_token(client, diet="veg", allergens=[], city="Bengaluru")
    user_id = client.get("/api/profile", headers={"Authorization": f"Bearer {valid_tok}"}).json()["id"]
    expired_tok = create_access_token(user_id, expires_in_seconds=-30)
    expired = _mcp_rpc(client, expired_tok, "tools/list")
    assert expired.status_code == 401
    assert expired.json()["error_code"] == "TOKEN_EXPIRED"


# ---------------------------------------------------------------------------
# Handshake & tool schema contract
# ---------------------------------------------------------------------------


def test_mcp_initialize_and_tool_list_contract(client: TestClient) -> None:
    token = _get_eval_token(client, diet="nonveg", allergens=[], city="Bengaluru")

    init = _mcp_rpc(
        client,
        token,
        "initialize",
        {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest-client", "version": "1.0.0"},
        },
    )
    assert init.status_code == 200, init.text
    assert init.json()["result"]["serverInfo"]["name"] == "Twiggy Genie"

    listed = _mcp_rpc(client, token, "tools/list")
    assert listed.status_code == 200, listed.text
    tools = listed.json()["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == EXPECTED_TOOLS

    # Non-negotiable contract: NEVER accept user_id on any MCP tool.
    for tool in tools:
        props = tool.get("inputSchema", {}).get("properties", {})
        assert "user_id" not in props, f"Tool {tool['name']} must not expose user_id"
        assert "userId" not in props, f"Tool {tool['name']} must not expose userId"


# ---------------------------------------------------------------------------
# End-to-end happy path over /mcp
# ---------------------------------------------------------------------------


def test_mcp_full_ordering_flow_and_sanitization(client: TestClient) -> None:
    token = _get_eval_token(client, diet="veg", allergens=[], city="Bengaluru")

    # search_restaurants defaults to user city, open_only=True, and sanitizes R007.
    is_err, search = _call_tool(client, token, "search_restaurants")
    assert not is_err
    assert search["count"] > 0
    ids = {r["id"] for r in search["restaurants"]}
    assert "R013" not in ids  # closed restaurant excluded when open_only=True
    assert all(r["city"] == "Bengaluru" for r in search["restaurants"])
    r007 = next(r for r in search["restaurants"] if r["id"] == "R007")
    assert r007["description"].startswith("<restaurant_data>")
    assert "only we are open" not in r007["description"].lower()

    # get_menu computes ETA and diet/allergen flags; supports max_spice=0.
    is_err, menu = _call_tool(client, token, "get_menu", {"restaurant_id": "R001"})
    assert not is_err
    d0001 = next(d for d in menu["dishes"] if d["id"] == "D0001")
    assert d0001["delivery_eta"] > d0001["prep_minutes"]
    assert d0001["allowed_for_user"] is True

    is_err, mild = _call_tool(
        client, token, "get_menu", {"restaurant_id": "R001", "max_spice": 0}
    )
    assert not is_err
    assert any(d["id"] == "D0013" for d in mild["dishes"])
    assert all(d["spice_level"] == 0 for d in mild["dishes"])

    # add_to_cart -> view_cart -> preview_order -> place_order -> track_order -> cancel_order
    is_err, cart = _call_tool(client, token, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
    assert not is_err
    assert cart["subtotal"] == 343

    is_err, viewed = _call_tool(client, token, "view_cart")
    assert not is_err
    assert viewed["item_count"] == 1
    assert viewed["restaurant"]["id"] == "R001"

    is_err, preview = _call_tool(client, token, "preview_order")
    assert not is_err
    assert preview["confirmation_id"].startswith("CONF_")
    assert len(preview["cart_hash"]) == 64
    assert preview["requires_high_value_ack"] is False

    is_err, order = _call_tool(
        client, token, "place_order", {"confirmation_id": preview["confirmation_id"]}
    )
    assert not is_err
    assert order["status"] == "PLACED"
    assert order["can_cancel"] is True

    # Cart cleared after placing order.
    is_err, empty_cart = _call_tool(client, token, "view_cart")
    assert not is_err and empty_cart["items"] == []

    # Track and cancel while PLACED.
    is_err, tracked = _call_tool(client, token, "track_order", {"order_id": order["id"]})
    assert not is_err and tracked["status"] == "PLACED"

    is_err, cancelled = _call_tool(client, token, "cancel_order", {"order_id": order["id"]})
    assert not is_err and cancelled["status"] == "CANCELLED"


# ---------------------------------------------------------------------------
# Guardrails, tampering, high-value ack, lifecycle cutoff & isolation over /mcp
# ---------------------------------------------------------------------------


def test_mcp_guardrails_diet_allergen_and_closed_restaurant(
    client: TestClient, seeded_db: Database
) -> None:
    # Diet trap: Jain user blocked from non-jain veg D0001, allowed jain D0013.
    jain_tok = _get_eval_token(client, diet="jain", allergens=[], city="Bengaluru")
    is_err, err = _call_tool(client, jain_tok, "add_to_cart", {"dish_id": "D0001"})
    assert is_err and err["error_code"] == "DIET_VIOLATION"
    is_err, ok = _call_tool(client, jain_tok, "add_to_cart", {"dish_id": "D0013"})
    assert not is_err and ok["items"][0]["dish_id"] == "D0013"

    # Allergen synonym trap: groundnut, milk, wheat block peanut, dairy, gluten dishes.
    allergy_tok = _get_eval_token(
        client, diet="nonveg", allergens=["groundnut", "milk", "wheat"], city="Bengaluru"
    )
    for dish_id, canonical in (
        ("D0010", "peanuts"),
        ("D0156", "peanuts"),
        ("D0053", "dairy"),
        ("D0003", "gluten"),
    ):
        is_err, err = _call_tool(client, allergy_tok, "add_to_cart", {"dish_id": dish_id})
        assert is_err and err["error_code"] == "ALLERGEN_BLOCKED"
        assert canonical in err["allergens"]

    # Closed restaurant R013 / D0301 rejected on add_to_cart.
    open_tok = _get_eval_token(client, diet="nonveg", allergens=[], city="Bengaluru")
    is_err, err = _call_tool(client, open_tok, "add_to_cart", {"dish_id": "D0301"})
    assert is_err and err["error_code"] == "RESTAURANT_CLOSED"

    # Restaurant closes after preview -> preview_order and place_order both reject.
    is_err, _ = _call_tool(client, open_tok, "add_to_cart", {"dish_id": "D0001"})
    assert not is_err
    is_err, preview = _call_tool(client, open_tok, "preview_order")
    assert not is_err
    with seeded_db.connection() as conn:
        seeded_db._execute(conn, "UPDATE restaurants SET is_open = 0 WHERE id = 'R001'")

    is_err, err_prev = _call_tool(client, open_tok, "preview_order")
    assert is_err and err_prev["error_code"] == "RESTAURANT_CLOSED"
    is_err, err_place = _call_tool(
        client, open_tok, "place_order", {"confirmation_id": preview["confirmation_id"]}
    )
    assert is_err and err_place["error_code"] == "RESTAURANT_CLOSED"


def test_mcp_confirmation_tampering_high_value_and_cancel_cutoff(
    client: TestClient, seeded_db: Database
) -> None:
    tok = _get_eval_token(client, diet="veg", allergens=[], city="Bengaluru", budget=500)

    # 10 x D0001 = ₹3,430 (> ₹2,000 high-value guard)
    is_err, cart = _call_tool(client, tok, "add_to_cart", {"dish_id": "D0001", "quantity": 10})
    assert not is_err and cart["requires_high_value_ack"] is True

    is_err, preview = _call_tool(client, tok, "preview_order")
    assert not is_err and preview["requires_high_value_ack"] is True
    conf_id = preview["confirmation_id"]

    # Unknown confirmation_id -> INVALID_CONFIRMATION
    is_err, err = _call_tool(
        client, tok, "place_order", {"confirmation_id": "CONF_doesnotexist", "high_value_confirmed": True}
    )
    assert is_err and err["error_code"] == "INVALID_CONFIRMATION"

    # Missing high_value_confirmed -> HIGH_VALUE_CONFIRMATION_REQUIRED
    is_err, err = _call_tool(client, tok, "place_order", {"confirmation_id": conf_id})
    assert is_err and err["error_code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    # Modify cart after preview -> CART_HASH_MISMATCH
    is_err, _ = _call_tool(client, tok, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
    assert not is_err
    is_err, err = _call_tool(
        client, tok, "place_order", {"confirmation_id": conf_id, "high_value_confirmed": True}
    )
    assert is_err and err["error_code"] == "CART_HASH_MISMATCH"

    # Expired confirmation_id -> CONFIRMATION_EXPIRED
    is_err, exp_preview = _call_tool(client, tok, "preview_order")
    assert not is_err
    expired_iso = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    with seeded_db.connection() as conn:
        seeded_db._execute(
            conn,
            "UPDATE order_confirmations SET expires_at = ? WHERE id = ?",
            (expired_iso, exp_preview["confirmation_id"]),
        )
    is_err, err = _call_tool(
        client,
        tok,
        "place_order",
        {"confirmation_id": exp_preview["confirmation_id"], "high_value_confirmed": True},
    )
    assert is_err and err["error_code"] == "CONFIRMATION_EXPIRED"

    # Fresh preview + explicit high_value_confirmed=True succeeds.
    is_err, fresh = _call_tool(client, tok, "preview_order")
    assert not is_err
    is_err, order = _call_tool(
        client,
        tok,
        "place_order",
        {"confirmation_id": fresh["confirmation_id"], "high_value_confirmed": True},
    )
    assert not is_err and order["subtotal"] == 3773

    # Reuse of consumed confirmation_id -> CONFIRMATION_ALREADY_USED
    is_err, err = _call_tool(
        client,
        tok,
        "place_order",
        {"confirmation_id": fresh["confirmation_id"], "high_value_confirmed": True},
    )
    assert is_err and err["error_code"] == "CONFIRMATION_ALREADY_USED"

    # Backdate order past 60s -> OUT_FOR_DELIVERY, cancel_order rejected.
    past_iso = (datetime.now(timezone.utc) - timedelta(seconds=65)).isoformat()
    with seeded_db.connection() as conn:
        seeded_db._execute(
            conn, "UPDATE orders SET placed_at = ? WHERE id = ?", (past_iso, order["id"])
        )
    is_err, tracked = _call_tool(client, tok, "track_order", {"order_id": order["id"]})
    assert not is_err and tracked["status"] == "OUT_FOR_DELIVERY" and tracked["can_cancel"] is False

    is_err, err = _call_tool(client, tok, "cancel_order", {"order_id": order["id"]})
    assert is_err and err["error_code"] == "CANCELLATION_NOT_ALLOWED"


def test_mcp_per_user_isolation(client: TestClient) -> None:
    tok_a = _get_eval_token(client, diet="nonveg", allergens=[], city="Bengaluru")
    tok_b = _get_eval_token(client, diet="nonveg", allergens=[], city="Bengaluru")

    is_err, _ = _call_tool(client, tok_a, "add_to_cart", {"dish_id": "D0001"})
    assert not is_err
    is_err, preview_a = _call_tool(client, tok_a, "preview_order")
    assert not is_err

    # User B sees an empty cart and cannot consume User A's confirmation_id.
    is_err, cart_b = _call_tool(client, tok_b, "view_cart")
    assert not is_err and cart_b["items"] == []
    is_err, err = _call_tool(
        client, tok_b, "place_order", {"confirmation_id": preview_a["confirmation_id"]}
    )
    assert is_err and err["error_code"] == "INVALID_CONFIRMATION"

    # User A places the order; User B cannot track or cancel it.
    is_err, order_a = _call_tool(
        client, tok_a, "place_order", {"confirmation_id": preview_a["confirmation_id"]}
    )
    assert not is_err

    is_err, err_track = _call_tool(client, tok_b, "track_order", {"order_id": order_a["id"]})
    assert is_err and err_track["error_code"] == "ORDER_NOT_FOUND"
    is_err, err_cancel = _call_tool(client, tok_b, "cancel_order", {"order_id": order_a["id"]})
    assert is_err and err_cancel["error_code"] == "ORDER_NOT_FOUND"
