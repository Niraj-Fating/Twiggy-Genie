"""Shared commerce and guardrail service layer for REST API and MCP tools.

Both FastAPI routes and FastMCP tool handlers call these exact functions so
diet, allergen, closed-restaurant, high-value, SHA-256 confirmation, and
order-lifecycle rules are enforced identically with zero drift.
"""

from __future__ import annotations

import hmac
from datetime import datetime, timezone
from typing import Any

from backend.db import Database
from backend.guardrails import (
    CONFIRMATION_TTL_SECONDS,
    HIGH_VALUE_THRESHOLD,
    GuardrailError,
    calculate_eta,
    can_cancel_order,
    check_allergens,
    check_can_cancel,
    check_diet,
    check_high_value,
    check_restaurant_open,
    compute_cart_hash,
    compute_order_status,
    ensure_utc,
    requires_high_value_ack,
)


def enrich_order(order: dict[str, Any]) -> dict[str, Any]:
    """Attach live timestamp-driven status, elapsed time, and cancel eligibility."""
    live_status, elapsed_seconds = compute_order_status(
        order["placed_at"], cancelled_at=order["cancelled_at"]
    )
    return {
        **order,
        "status": live_status,
        "elapsed_seconds": elapsed_seconds,
        "can_cancel": can_cancel_order(live_status),
    }


def _validate_cart_guardrails(user: dict[str, Any], items: list[dict[str, Any]]) -> None:
    restaurant = items[0]["restaurant"]
    check_restaurant_open(restaurant["is_open"], restaurant["id"], restaurant["name"])
    for item in items:
        check_diet(user["diet"], item["veg_type"], item["jain_friendly"], item["dish_name"])
        check_allergens(user["allergens"], item["allergens"], item["dish_name"])


class CommerceService:
    """User-scoped commerce operations backed by Database + guardrails."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def search_restaurants(
        self,
        *,
        user: dict[str, Any],
        city: str | None = None,
        cuisine: str | None = None,
        diet: str | None = None,
        veg_type: str | None = None,
        max_price: int | None = None,
        min_rating: float | None = None,
        max_eta: int | None = None,
        is_open: bool | None = None,
        open_only: bool | None = None,
        query: str | None = None,
    ) -> dict[str, Any]:
        restaurants = self.db.search_restaurants(
            user=user,
            city=city,
            cuisine=cuisine,
            diet=diet,
            veg_type=veg_type,
            max_price=max_price,
            min_rating=min_rating,
            max_eta=max_eta,
            is_open=is_open,
            open_only=open_only,
            query=query,
        )
        safe_alternatives: list[dict[str, Any]] = []
        if not restaurants and (cuisine or max_price is not None or max_eta is not None or query):
            broad = self.db.search_restaurants(
                user=user,
                city=city,
                open_only=True,
            )
            candidates = [r for r in broad if r.get("safe_dish_count", 0) > 0 and r.get("min_safe_price") is not None]
            candidates.sort(key=lambda r: (r["min_safe_price"], -r["rating"], r["id"]))
            safe_alternatives = candidates[:3]
        return {
            "count": len(restaurants),
            "restaurants": restaurants,
            "safe_alternatives": safe_alternatives,
        }

    def get_menu(
        self,
        *,
        user: dict[str, Any],
        restaurant_id: str,
        max_price: int | None = None,
        max_spice: int | None = None,
        max_eta: int | None = None,
        veg_type: str | None = None,
        diet: str | None = None,
    ) -> dict[str, Any]:
        menu = self.db.get_restaurant_menu(
            user=user,
            restaurant_id=restaurant_id,
            max_price=max_price,
            max_spice=max_spice,
            max_eta=max_eta,
            veg_type=veg_type,
            diet=diet,
        )
        if menu is None:
            raise GuardrailError(
                "RESTAURANT_NOT_FOUND",
                f"Restaurant '{restaurant_id}' was not found.",
                status_code=404,
            )
        return menu

    def view_cart(self, *, user: dict[str, Any]) -> dict[str, Any]:
        items = self.db.get_cart_items(user["id"])
        if not items:
            return {
                "restaurant": None,
                "items": [],
                "item_count": 0,
                "subtotal": 0,
                "delivery_eta": None,
                "high_value_threshold": HIGH_VALUE_THRESHOLD,
                "requires_high_value_ack": False,
                "cart_hash": None,
            }
        restaurant = items[0]["restaurant"]
        subtotal = sum(item["line_total"] for item in items)
        max_prep = max(item["prep_minutes"] for item in items)
        delivery_eta = calculate_eta(
            max_prep, user["lat"], user["lng"], restaurant["lat"], restaurant["lng"]
        )
        cart_hash = compute_cart_hash(user["id"], restaurant["id"], items)
        return {
            "restaurant": restaurant,
            "items": [
                {
                    "dish_id": item["dish_id"],
                    "dish_name": item["dish_name"],
                    "quantity": item["quantity"],
                    "price": item["price"],
                    "line_total": item["line_total"],
                    "veg_type": item["veg_type"],
                    "jain_friendly": item["jain_friendly"],
                    "spice_level": item["spice_level"],
                    "allergens": item["allergens"],
                    "prep_minutes": item["prep_minutes"],
                }
                for item in items
            ],
            "item_count": sum(item["quantity"] for item in items),
            "subtotal": subtotal,
            "delivery_eta": delivery_eta,
            "high_value_threshold": HIGH_VALUE_THRESHOLD,
            "requires_high_value_ack": requires_high_value_ack(subtotal),
            "cart_hash": cart_hash,
        }

    def add_to_cart(
        self,
        *,
        user: dict[str, Any],
        dish_id: str,
        quantity: int = 1,
    ) -> dict[str, Any]:
        if quantity < 1 or quantity > 50:
            raise GuardrailError(
                "INVALID_QUANTITY",
                "Quantity must be between 1 and 50.",
                status_code=400,
                details={"quantity": quantity},
            )
        found = self.db.get_dish_with_restaurant(dish_id)
        if found is None:
            raise GuardrailError(
                "DISH_NOT_FOUND",
                f"Dish '{dish_id}' was not found.",
                status_code=404,
            )
        dish, restaurant = found

        # Code-level safety guardrails
        check_restaurant_open(restaurant["is_open"], restaurant["id"], restaurant["name"])
        check_diet(user["diet"], dish["veg_type"], dish["jain_friendly"], dish["name"])
        check_allergens(user["allergens"], dish["allergens"], dish["name"])

        existing_items = self.db.get_cart_items(user["id"])
        if existing_items and existing_items[0]["restaurant_id"] != restaurant["id"]:
            raise GuardrailError(
                "DIFFERENT_RESTAURANT",
                "Your cart already contains items from another restaurant. Clear the cart before switching restaurants.",
                status_code=409,
                details={
                    "current_restaurant_id": existing_items[0]["restaurant_id"],
                    "requested_restaurant_id": restaurant["id"],
                },
            )

        self.db.upsert_cart_item(
            user_id=user["id"],
            restaurant_id=restaurant["id"],
            dish_id=dish["id"],
            quantity_delta=quantity,
        )
        return self.view_cart(user=user)

    def update_cart_item(
        self,
        *,
        user: dict[str, Any],
        dish_id: str,
        quantity: int,
    ) -> dict[str, Any]:
        if quantity < 0 or quantity > 50:
            raise GuardrailError(
                "INVALID_QUANTITY",
                "Quantity must be between 0 and 50.",
                status_code=400,
                details={"quantity": quantity},
            )
        if quantity > 0:
            found = self.db.get_dish_with_restaurant(dish_id)
            if found is None:
                raise GuardrailError(
                    "DISH_NOT_FOUND",
                    f"Dish '{dish_id}' was not found.",
                    status_code=404,
                )
            dish, restaurant = found
            check_restaurant_open(restaurant["is_open"], restaurant["id"], restaurant["name"])
            check_diet(user["diet"], dish["veg_type"], dish["jain_friendly"], dish["name"])
            check_allergens(user["allergens"], dish["allergens"], dish["name"])

        updated = self.db.set_cart_item_quantity(
            user_id=user["id"],
            dish_id=dish_id,
            quantity=quantity,
        )
        if not updated:
            raise GuardrailError(
                "CART_ITEM_NOT_FOUND",
                f"Dish '{dish_id}' is not in your cart.",
                status_code=404,
            )
        return self.view_cart(user=user)

    def remove_cart_item(self, *, user: dict[str, Any], dish_id: str) -> dict[str, Any]:
        deleted = self.db.delete_cart_item(user_id=user["id"], dish_id=dish_id)
        if not deleted:
            raise GuardrailError(
                "CART_ITEM_NOT_FOUND",
                f"Dish '{dish_id}' is not in your cart.",
                status_code=404,
            )
        return self.view_cart(user=user)

    def clear_cart(self, *, user: dict[str, Any]) -> dict[str, Any]:
        self.db.clear_cart(user["id"])
        return self.view_cart(user=user)

    def preview_order(self, *, user: dict[str, Any]) -> dict[str, Any]:
        items = self.db.get_cart_items(user["id"])
        if not items:
            raise GuardrailError("EMPTY_CART", "Cannot preview an empty cart.", status_code=400)

        _validate_cart_guardrails(user, items)
        snapshot = self.view_cart(user=user)
        assert snapshot["restaurant"] is not None
        assert snapshot["cart_hash"] is not None

        confirmation = self.db.create_confirmation(
            user_id=user["id"],
            restaurant_id=snapshot["restaurant"]["id"],
            cart_hash=snapshot["cart_hash"],
            subtotal=snapshot["subtotal"],
            requires_high_value_ack=snapshot["requires_high_value_ack"],
            ttl_seconds=CONFIRMATION_TTL_SECONDS,
        )
        return {
            "confirmation_id": confirmation["id"],
            "expires_at": confirmation["expires_at"],
            **snapshot,
        }

    def place_order(
        self,
        *,
        user: dict[str, Any],
        confirmation_id: str,
        high_value_confirmed: bool = False,
    ) -> dict[str, Any]:
        confirmation = self.db.get_confirmation(
            confirmation_id=confirmation_id,
            user_id=user["id"],
        )
        if confirmation is None:
            raise GuardrailError(
                "INVALID_CONFIRMATION",
                "Confirmation ID was not found for this user.",
                status_code=404,
            )
        if confirmation["used_at"] is not None:
            raise GuardrailError(
                "CONFIRMATION_ALREADY_USED",
                "This confirmation ID has already been used.",
                status_code=409,
            )
        if ensure_utc(confirmation["expires_at"]) <= datetime.now(timezone.utc):
            raise GuardrailError(
                "CONFIRMATION_EXPIRED",
                "This confirmation ID has expired. Generate a fresh order preview.",
                status_code=400,
            )

        items = self.db.get_cart_items(user["id"])
        if not items:
            raise GuardrailError(
                "EMPTY_CART", "Cannot place an order with an empty cart.", status_code=400
            )

        # Re-run all code-level guardrails at order placement time.
        _validate_cart_guardrails(user, items)

        restaurant = items[0]["restaurant"]
        live_hash = compute_cart_hash(user["id"], restaurant["id"], items)
        if not hmac.compare_digest(live_hash, confirmation["cart_hash"]):
            raise GuardrailError(
                "CART_HASH_MISMATCH",
                "Your cart changed after the preview was created. Please preview the order again.",
                status_code=409,
            )

        subtotal = sum(item["line_total"] for item in items)
        check_high_value(subtotal, high_value_confirmed)

        max_prep = max(item["prep_minutes"] for item in items)
        delivery_eta = calculate_eta(
            max_prep, user["lat"], user["lng"], restaurant["lat"], restaurant["lng"]
        )
        order_items = [
            {
                "dish_id": item["dish_id"],
                "dish_name": item["dish_name"],
                "quantity": item["quantity"],
                "price": item["price"],
                "line_total": item["line_total"],
                "veg_type": item["veg_type"],
                "jain_friendly": item["jain_friendly"],
                "allergens": item["allergens"],
            }
            for item in items
        ]

        order = self.db.finalize_order(
            user_id=user["id"],
            restaurant_id=restaurant["id"],
            confirmation_id=confirmation["id"],
            items=order_items,
            subtotal=subtotal,
            delivery_eta=delivery_eta,
            high_value_confirmed=bool(high_value_confirmed),
        )
        if order is None:
            raise GuardrailError(
                "CONFIRMATION_ALREADY_USED",
                "This confirmation ID has already been used.",
                status_code=409,
            )
        return enrich_order(order)

    def list_orders(self, *, user: dict[str, Any]) -> dict[str, Any]:
        orders = [enrich_order(o) for o in self.db.list_orders(user["id"])]
        return {"count": len(orders), "orders": orders}

    def track_order(self, *, user: dict[str, Any], order_id: str) -> dict[str, Any]:
        order = self.db.get_order(order_id=order_id, user_id=user["id"])
        if order is None:
            raise GuardrailError(
                "ORDER_NOT_FOUND",
                f"Order '{order_id}' was not found.",
                status_code=404,
            )
        return enrich_order(order)

    def cancel_order(self, *, user: dict[str, Any], order_id: str) -> dict[str, Any]:
        order = self.db.get_order(order_id=order_id, user_id=user["id"])
        if order is None:
            raise GuardrailError(
                "ORDER_NOT_FOUND",
                f"Order '{order_id}' was not found.",
                status_code=404,
            )
        live_status, _ = compute_order_status(
            order["placed_at"], cancelled_at=order["cancelled_at"]
        )
        check_can_cancel(live_status)

        cancelled = self.db.mark_order_cancelled(order_id=order_id, user_id=user["id"])
        assert cancelled is not None
        return enrich_order(cancelled)
