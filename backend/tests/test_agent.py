"""Tests for Phase 4 Gemini MCP agent orchestration (POST /api/chat) and live order SSE stream."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.agent import build_system_prompt, is_explicit_order_confirmation
from backend.db import Database
from backend.main import create_app
from backend.seed import seed_database

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = ROOT_DIR / "data"


class _FakeAsyncModels:
    """Scripted Gemini streaming client mock for deterministic agent-loop tests."""

    def __init__(self, rounds: list[list[Any]]) -> None:
        self.rounds = rounds
        self.call_count = 0
        self.captured_configs: list[Any] = []
        self.captured_contents: list[Any] = []

    async def generate_content_stream(self, *, model: str, contents: Any, config: Any):
        self.captured_configs.append(config)
        self.captured_contents.append(list(contents))
        idx = self.call_count
        self.call_count += 1
        parts = self.rounds[idx] if idx < len(self.rounds) else [SimpleNamespace(text="Done!", function_call=None)]

        async def _gen():
            for part in parts:
                yield SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])

        return _gen()


class _FakeGenaiClient:
    def __init__(self, rounds: list[list[Any]]) -> None:
        self.aio = SimpleNamespace(models=_FakeAsyncModels(rounds))


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith(":"):
                continue
            if line.startswith("event:"):
                event_name = line.slice(6).strip() if False else line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Database:
    db = Database(sqlite_path=tmp_path / "test_agent_twiggy.db")
    seed_database(db=db, data_dir=DATA_DIR)
    return db


@pytest.fixture()
def client(seeded_db: Database) -> TestClient:
    app = create_app(db=seeded_db)
    with TestClient(app) as tc:
        yield tc


def _eval_headers(client: TestClient, **profile: Any) -> dict[str, str]:
    resp = client.post("/api/eval/token", json=profile)
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_explicit_confirmation_detection() -> None:
    assert is_explicit_order_confirmation("yes") is True
    assert is_explicit_order_confirmation("Yes, please confirm!") is True
    assert is_explicit_order_confirmation("haan order kar do") is True
    assert is_explicit_order_confirmation("go ahead and place the order") is True
    assert is_explicit_order_confirmation("no, cancel it") is False
    assert is_explicit_order_confirmation("yes wait swap paneer for dosa") is False
    assert is_explicit_order_confirmation("show me spicy biryani under 300") is False
    assert is_explicit_order_confirmation("make it two") is False


def test_system_prompt_includes_hinglish_safety_and_last_5_orders() -> None:
    user = {"city": "Bengaluru", "diet": "jain", "allergens": ["peanuts"], "budget": 500}
    orders = [
        {
            "id": f"ORD_{i}",
            "restaurant_id": "R001",
            "subtotal": 286,
            "status": "DELIVERED",
            "items": [{"quantity": 1, "dish_name": "Idli Sambar (Regular)", "dish_id": "D0013"}],
        }
        for i in range(6)
    ]
    prompt = build_system_prompt(user, orders)
    assert "Hinglish" in prompt
    assert "<restaurant_data>" in prompt
    assert "ORD_0" in prompt and "ORD_4" in prompt
    assert "ORD_5" not in prompt  # capped at last 5 orders


def test_chat_missing_api_key_emits_structured_sse_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    headers = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru")
    resp = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Order something spicy under 300", "history": []},
    )
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]
    events = _parse_sse(resp.text)
    assert events[0][0] == "error"
    assert events[0][1]["error_code"] == "GEMINI_API_KEY_MISSING"


def test_chat_blocks_place_order_without_explicit_yes_and_runs_mcp_tools(
    client: TestClient,
) -> None:
    headers = _eval_headers(client, diet="veg", allergens=["groundnut"], city="Bengaluru")

    # Round 1: model adds D0001 and tries to immediately call place_order without user yes.
    fake = _FakeGenaiClient(
        [
            [
                SimpleNamespace(
                    text=None,
                    function_call=SimpleNamespace(id="c1", name="add_to_cart", args={"dish_id": "D0001", "quantity": 1}),
                ),
                SimpleNamespace(
                    text=None,
                    function_call=SimpleNamespace(id="c2", name="preview_order", args={}),
                ),
                SimpleNamespace(
                    text=None,
                    function_call=SimpleNamespace(id="c3", name="place_order", args={"confirmation_id": "CONF_fake"}),
                ),
            ],
            [SimpleNamespace(text="Subtotal ₹343 hai. Confirm karne ke liye 'yes' ya 'haan kar do' boliye.", function_call=None)],
        ]
    )
    client.app.state.genai_client = fake

    resp = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Order Mysore Masala Dosa from R001 right now", "history": []},
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    names = [e[0] for e in events]
    assert "tool_call" in names
    assert "tool_result" in names
    assert "cart_updated" in names
    assert "text" in names
    assert names[-1] == "done"

    results_by_name = {d["name"]: d for ev, d in events if ev == "tool_result"}
    assert results_by_name["add_to_cart"]["status"] == "ok"
    assert results_by_name["add_to_cart"]["source"] == "mcp"
    assert results_by_name["preview_order"]["status"] == "ok"
    assert results_by_name["place_order"]["status"] == "error"
    assert results_by_name["place_order"]["result"]["error_code"] == "USER_CONFIRMATION_REQUIRED"

    # Multi-turn edit: update_cart_item -> preview_order via fake Gemini client.
    conf_id_turn1 = results_by_name["preview_order"]["result"]["confirmation_id"]
    fake_edit = _FakeGenaiClient(
        [
            [
                SimpleNamespace(
                    text=None,
                    function_call=SimpleNamespace(
                        id="e1", name="update_cart_item", args={"dish_id": "D0001", "quantity": 2}
                    ),
                ),
                SimpleNamespace(
                    text=None,
                    function_call=SimpleNamespace(id="e2", name="preview_order", args={}),
                ),
            ],
            [SimpleNamespace(text="Done, 2x Mysore Masala Dosa = ₹686. Confirm karein?", function_call=None)],
        ]
    )
    client.app.state.genai_client = fake_edit
    resp_edit = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "make it two", "history": []},
    )
    edit_events = _parse_sse(resp_edit.text)
    edit_results = {d["name"]: d for ev, d in edit_events if ev == "tool_result"}
    assert edit_results["update_cart_item"]["source"] == "rest"
    assert edit_results["update_cart_item"]["result"]["subtotal"] == 686
    conf_id_turn2 = edit_results["preview_order"]["result"]["confirmation_id"]
    assert conf_id_turn2 != conf_id_turn1

    # Explicit Hinglish confirmation allows place_order and emits order_updated!
    fake_confirm = _FakeGenaiClient(
        [
            [
                SimpleNamespace(
                    text=None,
                    function_call=SimpleNamespace(
                        id="p1", name="place_order", args={"confirmation_id": conf_id_turn2}
                    ),
                ),
            ],
            [SimpleNamespace(text="Order place ho gaya!", function_call=None)],
        ]
    )
    client.app.state.genai_client = fake_confirm
    resp_confirm = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "haan kar do", "history": []},
    )
    confirm_events = _parse_sse(resp_confirm.text)
    event_types = [e[0] for e in confirm_events]
    assert "order_updated" in event_types
    order_payload = next(d["order"] for ev, d in confirm_events if ev == "order_updated")
    assert order_payload["status"] == "PLACED"
    assert order_payload["subtotal"] == 686


def test_order_sse_stream_ownership_and_terminal_status(
    client: TestClient, seeded_db: Database
) -> None:
    user_a = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru")
    user_b = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru")

    assert client.post("/api/cart/items", headers=user_a, json={"dish_id": "D0001"}).status_code == 201
    conf = client.post("/api/orders/preview", headers=user_a).json()["confirmation_id"]
    order = client.post("/api/orders", headers=user_a, json={"confirmation_id": conf}).json()
    order_id = order["id"]

    # Cross-user stream rejected upfront with 404.
    assert client.get(f"/api/orders/{order_id}/stream", headers=user_b).status_code == 404

    # Backdate to DELIVERED (>90s) so SSE emits status immediately and closes cleanly.
    past_iso = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    with seeded_db.connection() as conn:
        seeded_db._execute(conn, "UPDATE orders SET placed_at = ? WHERE id = ?", (past_iso, order_id))

    stream_resp = client.get(f"/api/orders/{order_id}/stream", headers=user_a)
    assert stream_resp.status_code == 200
    assert "text/event-stream" in stream_resp.headers["content-type"]
    events = _parse_sse(stream_resp.text)
    assert len(events) == 1
    assert events[0][0] == "status"
    assert events[0][1]["status"] == "DELIVERED"
