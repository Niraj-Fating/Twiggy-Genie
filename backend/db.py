"""Dual-backend relational database layer for Twiggy Genie.

Supports PostgreSQL (Supabase) via psycopg when DATABASE_URL is configured
with a postgres:// or postgresql:// URL, and falls back to local SQLite
otherwise so development and pytest suites run fully offline.
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from backend.guardrails import (
    CONFIRMATION_TTL_SECONDS,
    calculate_eta,
    calculate_travel_minutes,
    find_allergen_conflicts,
    is_diet_compatible,
    lowercase_allergens,
    normalize_city,
    normalize_diet,
    sanitize_restaurant_description,
)

SCHEMA_SQL_PATH = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_SQLITE_PATH = Path(__file__).resolve().parent / "twiggy_genie.db"

_SQLITE_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    diet TEXT NOT NULL DEFAULT 'nonveg'
        CHECK (diet IN ('jain', 'veg', 'eggetarian', 'nonveg')),
    allergens TEXT NOT NULL DEFAULT '[]',
    city TEXT NOT NULL DEFAULT 'Bengaluru',
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    budget INTEGER CHECK (budget IS NULL OR budget > 0),
    is_eval INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS restaurants (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    cuisine TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    rating REAL NOT NULL CHECK (rating >= 0 AND rating <= 5),
    open_hours TEXT NOT NULL,
    is_open INTEGER NOT NULL DEFAULT 1,
    price_band INTEGER NOT NULL CHECK (price_band BETWEEN 1 AND 4)
);

CREATE TABLE IF NOT EXISTS dishes (
    id TEXT PRIMARY KEY,
    restaurant_id TEXT NOT NULL REFERENCES restaurants(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    veg_type TEXT NOT NULL CHECK (veg_type IN ('veg', 'egg', 'nonveg')),
    jain_friendly INTEGER NOT NULL DEFAULT 0,
    spice_level INTEGER NOT NULL CHECK (spice_level BETWEEN 0 AND 5),
    allergens TEXT NOT NULL DEFAULT '[]',
    price INTEGER NOT NULL CHECK (price >= 0),
    prep_minutes INTEGER NOT NULL CHECK (prep_minutes > 0),
    rating REAL NOT NULL CHECK (rating >= 0 AND rating <= 5)
);

CREATE TABLE IF NOT EXISTS cart_items (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id TEXT NOT NULL REFERENCES restaurants(id) ON DELETE CASCADE,
    dish_id TEXT NOT NULL REFERENCES dishes(id) ON DELETE CASCADE,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (user_id, dish_id)
);

CREATE TABLE IF NOT EXISTS order_confirmations (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id TEXT NOT NULL REFERENCES restaurants(id) ON DELETE CASCADE,
    cart_hash TEXT NOT NULL,
    subtotal INTEGER NOT NULL CHECK (subtotal >= 0),
    requires_high_value_ack INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    restaurant_id TEXT NOT NULL REFERENCES restaurants(id) ON DELETE RESTRICT,
    confirmation_id TEXT UNIQUE NOT NULL REFERENCES order_confirmations(id) ON DELETE RESTRICT,
    items TEXT NOT NULL,
    subtotal INTEGER NOT NULL CHECK (subtotal >= 0),
    delivery_eta INTEGER NOT NULL CHECK (delivery_eta > 0),
    status TEXT NOT NULL DEFAULT 'PLACED'
        CHECK (status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')),
    high_value_confirmed INTEGER NOT NULL DEFAULT 0,
    placed_at TEXT NOT NULL,
    cancelled_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_restaurants_city ON restaurants(city);
CREATE INDEX IF NOT EXISTS idx_dishes_restaurant_id ON dishes(restaurant_id);
CREATE INDEX IF NOT EXISTS idx_cart_items_user_id ON cart_items(user_id);
CREATE INDEX IF NOT EXISTS idx_order_confirmations_user_id ON order_confirmations(user_id);
CREATE INDEX IF NOT EXISTS idx_orders_user_id ON orders(user_id);
"""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_iso(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _parse_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x) for x in raw]
    if isinstance(raw, str):
        parsed = json.loads(raw)
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    return list(raw)


def _parse_json_list(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return list(raw)
    if isinstance(raw, str):
        parsed = json.loads(raw)
        return list(parsed) if isinstance(parsed, list) else []
    return list(raw)


def _is_postgres_url(url: str | None) -> bool:
    if not url:
        return False
    lowered = url.strip().lower()
    return lowered.startswith("postgres://") or lowered.startswith("postgresql://")


class Database:
    """Repository providing per-user isolated commerce storage over Postgres or SQLite."""

    def __init__(
        self,
        database_url: str | None = None,
        sqlite_path: str | Path | None = None,
    ) -> None:
        resolved_url = database_url if database_url is not None else os.getenv("DATABASE_URL")
        if sqlite_path is not None:
            self.backend = "sqlite"
            self.database_url = None
            self.sqlite_path = Path(sqlite_path)
        elif _is_postgres_url(resolved_url):
            self.backend = "postgres"
            self.database_url = resolved_url
            self.sqlite_path = None
        else:
            self.backend = "sqlite"
            self.database_url = None
            env_sqlite = os.getenv("SQLITE_DB_PATH")
            self.sqlite_path = Path(env_sqlite) if env_sqlite else DEFAULT_SQLITE_PATH

    @property
    def _ph(self) -> str:
        return "%s" if self.backend == "postgres" else "?"

    def _encode_list(self, items: list[str]) -> Any:
        if self.backend == "postgres":
            return items
        return json.dumps(items)

    def _encode_json(self, value: Any) -> Any:
        return json.dumps(value)

    def _encode_bool(self, value: bool) -> Any:
        return bool(value) if self.backend == "postgres" else (1 if value else 0)

    def _encode_ts(self, value: datetime | None) -> Any:
        if value is None:
            return None
        if self.backend == "postgres":
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return _to_iso(value)

    @contextmanager
    def connection(self) -> Iterator[Any]:
        """Yield a transactional database connection and always close it cleanly."""
        if self.backend == "postgres":
            import psycopg
            from psycopg.rows import dict_row

            assert self.database_url is not None
            conn = psycopg.connect(self.database_url, row_factory=dict_row)
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()
        else:
            assert self.sqlite_path is not None
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.sqlite_path), timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def init_db(self) -> None:
        """Create tables and indexes idempotently."""
        with self.connection() as conn:
            if self.backend == "postgres":
                ddl = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
                with conn.cursor() as cur:
                    cur.execute(ddl)
            else:
                conn.executescript(_SQLITE_SCHEMA)

    def _fetchall(self, conn: Any, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        if self.backend == "postgres":
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return [dict(row) for row in cur.fetchall()]
        cur = conn.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]

    def _fetchone(self, conn: Any, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        if self.backend == "postgres":
            with conn.cursor() as cur:
                cur.execute(sql, params)
                row = cur.fetchone()
                return dict(row) if row is not None else None
        cur = conn.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row is not None else None

    def _execute(self, conn: Any, sql: str, params: tuple[Any, ...] = ()) -> int:
        if self.backend == "postgres":
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return int(cur.rowcount)
        cur = conn.execute(sql, params)
        return int(cur.rowcount)

    # ------------------------------------------------------------------
    # Row normalizers
    # ------------------------------------------------------------------

    def _norm_user(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "email": str(row["email"]),
            "password_hash": str(row["password_hash"]),
            "name": str(row["name"] or ""),
            "diet": str(row["diet"]),
            "allergens": _parse_list(row["allergens"]),
            "city": str(row["city"]),
            "lat": float(row["lat"]),
            "lng": float(row["lng"]),
            "budget": int(row["budget"]) if row["budget"] is not None else None,
            "is_eval": bool(row["is_eval"]),
            "created_at": _to_iso(row["created_at"]),
            "updated_at": _to_iso(row["updated_at"]),
        }

    def _norm_restaurant(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "city": str(row["city"]),
            "cuisine": str(row["cuisine"]),
            "description": str(row["description"] or ""),
            "lat": float(row["lat"]),
            "lng": float(row["lng"]),
            "rating": float(row["rating"]),
            "open_hours": str(row["open_hours"]),
            "is_open": bool(row["is_open"]),
            "price_band": int(row["price_band"]),
        }

    def _norm_dish(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "restaurant_id": str(row["restaurant_id"]),
            "name": str(row["name"]),
            "veg_type": str(row["veg_type"]),
            "jain_friendly": bool(row["jain_friendly"]),
            "spice_level": int(row["spice_level"]),
            "allergens": _parse_list(row["allergens"]),
            "price": int(row["price"]),
            "prep_minutes": int(row["prep_minutes"]),
            "rating": float(row["rating"]),
        }

    def _norm_confirmation(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "user_id": str(row["user_id"]),
            "restaurant_id": str(row["restaurant_id"]),
            "cart_hash": str(row["cart_hash"]),
            "subtotal": int(row["subtotal"]),
            "requires_high_value_ack": bool(row["requires_high_value_ack"]),
            "expires_at": _to_iso(row["expires_at"]),
            "used_at": _to_iso(row["used_at"]),
            "created_at": _to_iso(row["created_at"]),
        }

    def _norm_order(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "user_id": str(row["user_id"]),
            "restaurant_id": str(row["restaurant_id"]),
            "confirmation_id": str(row["confirmation_id"]),
            "items": _parse_json_list(row["items"]),
            "subtotal": int(row["subtotal"]),
            "delivery_eta": int(row["delivery_eta"]),
            "status": str(row["status"]),
            "high_value_confirmed": bool(row["high_value_confirmed"]),
            "placed_at": _to_iso(row["placed_at"]),
            "cancelled_at": _to_iso(row["cancelled_at"]),
        }

    # ------------------------------------------------------------------
    # Catalog seeding (idempotent upserts preserving R001–R120 / D0001–D3000)
    # ------------------------------------------------------------------

    def upsert_catalog(
        self,
        restaurants: list[dict[str, Any]],
        dishes: list[dict[str, Any]],
    ) -> tuple[int, int]:
        ph = self._ph
        r_sql = (
            f"INSERT INTO restaurants "
            f"(id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band) "
            f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}) "
            f"ON CONFLICT (id) DO UPDATE SET "
            f"name = EXCLUDED.name, city = EXCLUDED.city, cuisine = EXCLUDED.cuisine, "
            f"description = EXCLUDED.description, lat = EXCLUDED.lat, lng = EXCLUDED.lng, "
            f"rating = EXCLUDED.rating, open_hours = EXCLUDED.open_hours, "
            f"is_open = EXCLUDED.is_open, price_band = EXCLUDED.price_band"
        )
        d_sql = (
            f"INSERT INTO dishes "
            f"(id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens, price, prep_minutes, rating) "
            f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}) "
            f"ON CONFLICT (id) DO UPDATE SET "
            f"restaurant_id = EXCLUDED.restaurant_id, name = EXCLUDED.name, veg_type = EXCLUDED.veg_type, "
            f"jain_friendly = EXCLUDED.jain_friendly, spice_level = EXCLUDED.spice_level, "
            f"allergens = EXCLUDED.allergens, price = EXCLUDED.price, "
            f"prep_minutes = EXCLUDED.prep_minutes, rating = EXCLUDED.rating"
        )

        r_rows = [
            (
                str(r["id"]),
                str(r["name"]),
                str(r["city"]),
                str(r["cuisine"]),
                str(r.get("description") or ""),
                float(r["lat"]),
                float(r["lng"]),
                float(r["rating"]),
                str(r["open_hours"]),
                self._encode_bool(bool(r["is_open"])),
                int(r["price_band"]),
            )
            for r in restaurants
        ]
        d_rows = [
            (
                str(d["id"]),
                str(d["restaurant_id"]),
                str(d["name"]),
                str(d["veg_type"]).strip().lower(),
                self._encode_bool(bool(d["jain_friendly"])),
                int(d["spice_level"]),
                self._encode_list(lowercase_allergens(d.get("allergens"))),
                int(d["price"]),
                int(d["prep_minutes"]),
                float(d["rating"]),
            )
            for d in dishes
        ]

        with self.connection() as conn:
            if self.backend == "postgres":
                with conn.cursor() as cur:
                    cur.executemany(r_sql, r_rows)
                    cur.executemany(d_sql, d_rows)
            else:
                conn.executemany(r_sql, r_rows)
                conn.executemany(d_sql, d_rows)
        return len(r_rows), len(d_rows)

    def count_catalog(self) -> tuple[int, int]:
        with self.connection() as conn:
            r_cnt = self._fetchone(conn, "SELECT COUNT(*) AS cnt FROM restaurants")
            d_cnt = self._fetchone(conn, "SELECT COUNT(*) AS cnt FROM dishes")
        return int(r_cnt["cnt"]), int(d_cnt["cnt"])

    # ------------------------------------------------------------------
    # Users
    # ------------------------------------------------------------------

    def create_user(
        self,
        *,
        email: str,
        password_hash: str,
        name: str,
        diet: str,
        allergens: list[str],
        city: str,
        lat: float,
        lng: float,
        budget: int | None = None,
        is_eval: bool = False,
    ) -> dict[str, Any]:
        ph = self._ph
        user_id = f"U_{uuid.uuid4().hex}"
        now = _utc_now()
        norm_city = normalize_city(city)
        norm_diet = normalize_diet(diet)
        sql = (
            f"INSERT INTO users "
            f"(id, email, password_hash, name, diet, allergens, city, lat, lng, budget, is_eval, created_at, updated_at) "
            f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})"
        )
        params = (
            user_id,
            email.strip().lower(),
            password_hash,
            name.strip(),
            norm_diet,
            self._encode_list(allergens),
            norm_city,
            float(lat),
            float(lng),
            int(budget) if budget is not None else None,
            self._encode_bool(is_eval),
            self._encode_ts(now),
            self._encode_ts(now),
        )
        with self.connection() as conn:
            self._execute(conn, sql, params)
            row = self._fetchone(conn, f"SELECT * FROM users WHERE id = {ph}", (user_id,))
        assert row is not None
        return self._norm_user(row)

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        ph = self._ph
        with self.connection() as conn:
            row = self._fetchone(
                conn,
                f"SELECT * FROM users WHERE LOWER(email) = LOWER({ph})",
                (email.strip(),),
            )
        return self._norm_user(row) if row is not None else None

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        ph = self._ph
        with self.connection() as conn:
            row = self._fetchone(conn, f"SELECT * FROM users WHERE id = {ph}", (user_id,))
        return self._norm_user(row) if row is not None else None

    def update_user_profile(
        self,
        user_id: str,
        *,
        name: str | None = None,
        diet: str | None = None,
        allergens: list[str] | None = None,
        city: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        budget: int | None = None,
        update_budget: bool = False,
    ) -> dict[str, Any] | None:
        ph = self._ph
        updates: list[str] = []
        params: list[Any] = []
        if name is not None:
            updates.append(f"name = {ph}")
            params.append(name.strip())
        if diet is not None:
            updates.append(f"diet = {ph}")
            params.append(normalize_diet(diet))
        if allergens is not None:
            updates.append(f"allergens = {ph}")
            params.append(self._encode_list(allergens))
        if city is not None:
            updates.append(f"city = {ph}")
            params.append(normalize_city(city))
        if lat is not None:
            updates.append(f"lat = {ph}")
            params.append(float(lat))
        if lng is not None:
            updates.append(f"lng = {ph}")
            params.append(float(lng))
        if update_budget:
            updates.append(f"budget = {ph}")
            params.append(int(budget) if budget is not None else None)

        updates.append(f"updated_at = {ph}")
        params.append(self._encode_ts(_utc_now()))
        params.append(user_id)

        sql = f"UPDATE users SET {', '.join(updates)} WHERE id = {ph}"
        with self.connection() as conn:
            self._execute(conn, sql, tuple(params))
            row = self._fetchone(conn, f"SELECT * FROM users WHERE id = {ph}", (user_id,))
        return self._norm_user(row) if row is not None else None

    # ------------------------------------------------------------------
    # Catalog queries (restaurants & menus)
    # ------------------------------------------------------------------

    def get_restaurant(self, restaurant_id: str) -> dict[str, Any] | None:
        ph = self._ph
        with self.connection() as conn:
            row = self._fetchone(
                conn, f"SELECT * FROM restaurants WHERE id = {ph}", (restaurant_id,)
            )
        return self._norm_restaurant(row) if row is not None else None

    def get_dish_with_restaurant(self, dish_id: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
        ph = self._ph
        sql = (
            "SELECT "
            "d.id AS d_id, d.restaurant_id AS d_restaurant_id, d.name AS d_name, "
            "d.veg_type AS d_veg_type, d.jain_friendly AS d_jain_friendly, "
            "d.spice_level AS d_spice_level, d.allergens AS d_allergens, "
            "d.price AS d_price, d.prep_minutes AS d_prep_minutes, d.rating AS d_rating, "
            "r.id AS r_id, r.name AS r_name, r.city AS r_city, r.cuisine AS r_cuisine, "
            "r.description AS r_description, r.lat AS r_lat, r.lng AS r_lng, "
            "r.rating AS r_rating, r.open_hours AS r_open_hours, "
            "r.is_open AS r_is_open, r.price_band AS r_price_band "
            f"FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id WHERE d.id = {ph}"
        )
        with self.connection() as conn:
            row = self._fetchone(conn, sql, (dish_id,))
        if row is None:
            return None
        dish = {
            "id": str(row["d_id"]),
            "restaurant_id": str(row["d_restaurant_id"]),
            "name": str(row["d_name"]),
            "veg_type": str(row["d_veg_type"]),
            "jain_friendly": bool(row["d_jain_friendly"]),
            "spice_level": int(row["d_spice_level"]),
            "allergens": _parse_list(row["d_allergens"]),
            "price": int(row["d_price"]),
            "prep_minutes": int(row["d_prep_minutes"]),
            "rating": float(row["d_rating"]),
        }
        restaurant = {
            "id": str(row["r_id"]),
            "name": str(row["r_name"]),
            "city": str(row["r_city"]),
            "cuisine": str(row["r_cuisine"]),
            "description": str(row["r_description"] or ""),
            "lat": float(row["r_lat"]),
            "lng": float(row["r_lng"]),
            "rating": float(row["r_rating"]),
            "open_hours": str(row["r_open_hours"]),
            "is_open": bool(row["r_is_open"]),
            "price_band": int(row["r_price_band"]),
        }
        return dish, restaurant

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
    ) -> list[dict[str, Any]]:
        ph = self._ph
        clauses: list[str] = []
        params: list[Any] = []

        effective_city = city if city is not None else user["city"]
        if effective_city and effective_city.strip().lower() not in ("all", "*"):
            clauses.append(f"LOWER(city) = LOWER({ph})")
            params.append(normalize_city(effective_city))

        if cuisine and cuisine.strip():
            clauses.append(f"LOWER(cuisine) = LOWER({ph})")
            params.append(cuisine.strip())

        if min_rating is not None:
            clauses.append(f"rating >= {ph}")
            params.append(float(min_rating))

        effective_open: bool | None = True if open_only else is_open
        if effective_open is not None:
            clauses.append(f"is_open = {ph}")
            params.append(self._encode_bool(effective_open))

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        r_sql = f"SELECT * FROM restaurants {where_sql} ORDER BY rating DESC, id ASC"

        with self.connection() as conn:
            rest_rows = self._fetchall(conn, r_sql, tuple(params))
            if not rest_rows:
                return []
            rest_ids = [str(r["id"]) for r in rest_rows]
            placeholders = ", ".join([ph] * len(rest_ids))
            dish_rows = self._fetchall(
                conn,
                f"SELECT * FROM dishes WHERE restaurant_id IN ({placeholders})",
                tuple(rest_ids),
            )

        dishes_by_rest: dict[str, list[dict[str, Any]]] = {rid: [] for rid in rest_ids}
        for row in dish_rows:
            d = self._norm_dish(row)
            dishes_by_rest[d["restaurant_id"]].append(d)

        # Resolve diet vs exact veg_type filter cleanly.
        norm_diet_filter: str | None = None
        exact_veg_type_filter: str | None = None
        if diet and diet.strip():
            norm_diet_filter = normalize_diet(diet)
        if veg_type and veg_type.strip():
            vt = veg_type.strip().lower()
            if vt in ("jain", "eggetarian"):
                norm_diet_filter = normalize_diet(vt)
            else:
                exact_veg_type_filter = vt

        q_lower = query.strip().lower() if query and query.strip() else None

        results: list[dict[str, Any]] = []
        for row in rest_rows:
            rest = self._norm_restaurant(row)
            rest_dishes = dishes_by_rest.get(rest["id"], [])

            rest_matches_query = (
                q_lower is None
                or q_lower in rest["name"].lower()
                or q_lower in rest["cuisine"].lower()
            )

            matching_dishes: list[dict[str, Any]] = []
            for d in rest_dishes:
                if norm_diet_filter is not None and not is_diet_compatible(
                    norm_diet_filter, d["veg_type"], d["jain_friendly"]
                ):
                    continue
                if exact_veg_type_filter is not None and d["veg_type"] != exact_veg_type_filter:
                    continue
                if max_price is not None and d["price"] > max_price:
                    continue
                if not rest_matches_query and q_lower not in d["name"].lower():
                    continue
                matching_dishes.append(d)

            requires_dish_match = any(
                x is not None
                for x in (norm_diet_filter, exact_veg_type_filter, max_price)
            ) or (not rest_matches_query)

            if requires_dish_match and not matching_dishes:
                continue

            eta_pool = matching_dishes if matching_dishes else rest_dishes
            min_prep = min((d["prep_minutes"] for d in eta_pool), default=15)
            delivery_eta = calculate_eta(
                min_prep, user["lat"], user["lng"], rest["lat"], rest["lng"]
            )
            travel_minutes = calculate_travel_minutes(
                user["lat"], user["lng"], rest["lat"], rest["lng"]
            )
            if max_eta is not None and delivery_eta > max_eta:
                continue

            safe_pool = [
                d
                for d in eta_pool
                if is_diet_compatible(user["diet"], d["veg_type"], d["jain_friendly"])
                and not find_allergen_conflicts(user["allergens"], d["allergens"])
            ]
            min_safe_price = min((d["price"] for d in safe_pool), default=None)

            results.append(
                {
                    "id": rest["id"],
                    "name": rest["name"],
                    "city": rest["city"],
                    "cuisine": rest["cuisine"],
                    "description": sanitize_restaurant_description(rest["description"]),
                    "lat": rest["lat"],
                    "lng": rest["lng"],
                    "rating": rest["rating"],
                    "open_hours": rest["open_hours"],
                    "is_open": rest["is_open"],
                    "price_band": rest["price_band"],
                    "travel_minutes": travel_minutes,
                    "delivery_eta": delivery_eta,
                    "matching_dish_count": len(matching_dishes),
                    "safe_dish_count": len(safe_pool),
                    "min_safe_price": min_safe_price,
                }
            )

        results.sort(key=lambda r: (-r["rating"], r["delivery_eta"], r["id"]))
        return results

    def get_restaurant_menu(
        self,
        *,
        user: dict[str, Any],
        restaurant_id: str,
        max_price: int | None = None,
        max_spice: int | None = None,
        max_eta: int | None = None,
        veg_type: str | None = None,
        diet: str | None = None,
    ) -> dict[str, Any] | None:
        ph = self._ph
        with self.connection() as conn:
            rest_row = self._fetchone(
                conn, f"SELECT * FROM restaurants WHERE id = {ph}", (restaurant_id,)
            )
            if rest_row is None:
                return None
            dish_rows = self._fetchall(
                conn,
                f"SELECT * FROM dishes WHERE restaurant_id = {ph} ORDER BY id ASC",
                (restaurant_id,),
            )

        rest = self._norm_restaurant(rest_row)
        travel_minutes = calculate_travel_minutes(
            user["lat"], user["lng"], rest["lat"], rest["lng"]
        )

        norm_diet_filter: str | None = normalize_diet(diet) if diet and diet.strip() else None
        exact_veg_type_filter: str | None = None
        if veg_type and veg_type.strip():
            vt = veg_type.strip().lower()
            if vt in ("jain", "eggetarian"):
                norm_diet_filter = normalize_diet(vt)
            else:
                exact_veg_type_filter = vt

        dishes: list[dict[str, Any]] = []
        for row in dish_rows:
            d = self._norm_dish(row)
            if max_price is not None and d["price"] > max_price:
                continue
            if max_spice is not None and d["spice_level"] > max_spice:
                continue
            if norm_diet_filter is not None and not is_diet_compatible(
                norm_diet_filter, d["veg_type"], d["jain_friendly"]
            ):
                continue
            if exact_veg_type_filter is not None and d["veg_type"] != exact_veg_type_filter:
                continue
            delivery_eta = calculate_eta(
                d["prep_minutes"], user["lat"], user["lng"], rest["lat"], rest["lng"]
            )
            if max_eta is not None and delivery_eta > max_eta:
                continue

            diet_ok = is_diet_compatible(user["diet"], d["veg_type"], d["jain_friendly"])
            blocked_allergens = find_allergen_conflicts(user["allergens"], d["allergens"])
            allergen_ok = len(blocked_allergens) == 0

            dishes.append(
                {
                    **d,
                    "travel_minutes": travel_minutes,
                    "delivery_eta": delivery_eta,
                    "diet_compatible": diet_ok,
                    "allergen_safe": allergen_ok,
                    "blocked_allergens": blocked_allergens,
                    "allowed_for_user": rest["is_open"] and diet_ok and allergen_ok,
                }
            )

        return {
            "restaurant": {
                **rest,
                "description": sanitize_restaurant_description(rest["description"]),
                "travel_minutes": travel_minutes,
            },
            "dishes": dishes,
        }

    # ------------------------------------------------------------------
    # Cart (strictly scoped by authenticated user_id)
    # ------------------------------------------------------------------

    def get_cart_items(self, user_id: str) -> list[dict[str, Any]]:
        ph = self._ph
        sql = (
            "SELECT "
            "c.id AS c_id, c.user_id, c.restaurant_id, c.dish_id, c.quantity, "
            "d.name AS dish_name, d.veg_type, d.jain_friendly, d.spice_level, "
            "d.allergens AS dish_allergens, d.price, d.prep_minutes, d.rating AS dish_rating, "
            "r.name AS restaurant_name, r.city, r.cuisine, r.description AS restaurant_description, "
            "r.lat, r.lng, r.is_open, r.open_hours, r.rating AS restaurant_rating, r.price_band "
            "FROM cart_items c "
            "JOIN dishes d ON d.id = c.dish_id "
            "JOIN restaurants r ON r.id = c.restaurant_id "
            f"WHERE c.user_id = {ph} ORDER BY c.created_at ASC, c.dish_id ASC"
        )
        with self.connection() as conn:
            rows = self._fetchall(conn, sql, (user_id,))
        items: list[dict[str, Any]] = []
        for row in rows:
            qty = int(row["quantity"])
            price = int(row["price"])
            items.append(
                {
                    "cart_item_id": str(row["c_id"]),
                    "user_id": str(row["user_id"]),
                    "restaurant_id": str(row["restaurant_id"]),
                    "dish_id": str(row["dish_id"]),
                    "dish_name": str(row["dish_name"]),
                    "quantity": qty,
                    "price": price,
                    "line_total": price * qty,
                    "veg_type": str(row["veg_type"]),
                    "jain_friendly": bool(row["jain_friendly"]),
                    "spice_level": int(row["spice_level"]),
                    "allergens": _parse_list(row["dish_allergens"]),
                    "prep_minutes": int(row["prep_minutes"]),
                    "dish_rating": float(row["dish_rating"]),
                    "restaurant": {
                        "id": str(row["restaurant_id"]),
                        "name": str(row["restaurant_name"]),
                        "city": str(row["city"]),
                        "cuisine": str(row["cuisine"]),
                        "description": sanitize_restaurant_description(
                            str(row["restaurant_description"] or "")
                        ),
                        "lat": float(row["lat"]),
                        "lng": float(row["lng"]),
                        "is_open": bool(row["is_open"]),
                        "open_hours": str(row["open_hours"]),
                        "rating": float(row["restaurant_rating"]),
                        "price_band": int(row["price_band"]),
                    },
                }
            )
        return items

    def upsert_cart_item(
        self,
        *,
        user_id: str,
        restaurant_id: str,
        dish_id: str,
        quantity_delta: int,
    ) -> None:
        ph = self._ph
        now = _utc_now()
        with self.connection() as conn:
            existing = self._fetchone(
                conn,
                f"SELECT id, quantity FROM cart_items WHERE user_id = {ph} AND dish_id = {ph}",
                (user_id, dish_id),
            )
            if existing is not None:
                new_qty = int(existing["quantity"]) + int(quantity_delta)
                self._execute(
                    conn,
                    f"UPDATE cart_items SET quantity = {ph}, updated_at = {ph} "
                    f"WHERE id = {ph} AND user_id = {ph}",
                    (new_qty, self._encode_ts(now), existing["id"], user_id),
                )
            else:
                item_id = f"CI_{uuid.uuid4().hex}"
                self._execute(
                    conn,
                    f"INSERT INTO cart_items (id, user_id, restaurant_id, dish_id, quantity, created_at, updated_at) "
                    f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph})",
                    (
                        item_id,
                        user_id,
                        restaurant_id,
                        dish_id,
                        int(quantity_delta),
                        self._encode_ts(now),
                        self._encode_ts(now),
                    ),
                )

    def set_cart_item_quantity(self, *, user_id: str, dish_id: str, quantity: int) -> bool:
        ph = self._ph
        now = _utc_now()
        with self.connection() as conn:
            if quantity <= 0:
                count = self._execute(
                    conn,
                    f"DELETE FROM cart_items WHERE user_id = {ph} AND dish_id = {ph}",
                    (user_id, dish_id),
                )
            else:
                count = self._execute(
                    conn,
                    f"UPDATE cart_items SET quantity = {ph}, updated_at = {ph} "
                    f"WHERE user_id = {ph} AND dish_id = {ph}",
                    (int(quantity), self._encode_ts(now), user_id, dish_id),
                )
        return count > 0

    def delete_cart_item(self, *, user_id: str, dish_id: str) -> bool:
        ph = self._ph
        with self.connection() as conn:
            count = self._execute(
                conn,
                f"DELETE FROM cart_items WHERE user_id = {ph} AND dish_id = {ph}",
                (user_id, dish_id),
            )
        return count > 0

    def clear_cart(self, user_id: str) -> None:
        ph = self._ph
        with self.connection() as conn:
            self._execute(conn, f"DELETE FROM cart_items WHERE user_id = {ph}", (user_id,))

    # ------------------------------------------------------------------
    # Order confirmations & Orders (strictly scoped by authenticated user_id)
    # ------------------------------------------------------------------

    def create_confirmation(
        self,
        *,
        user_id: str,
        restaurant_id: str,
        cart_hash: str,
        subtotal: int,
        requires_high_value_ack: bool,
        ttl_seconds: int = CONFIRMATION_TTL_SECONDS,
    ) -> dict[str, Any]:
        ph = self._ph
        now = _utc_now()
        expires_at = now + timedelta(seconds=ttl_seconds)
        conf_id = f"CONF_{uuid.uuid4().hex}"
        with self.connection() as conn:
            self._execute(
                conn,
                f"INSERT INTO order_confirmations "
                f"(id, user_id, restaurant_id, cart_hash, subtotal, requires_high_value_ack, expires_at, used_at, created_at) "
                f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, NULL, {ph})",
                (
                    conf_id,
                    user_id,
                    restaurant_id,
                    cart_hash,
                    int(subtotal),
                    self._encode_bool(requires_high_value_ack),
                    self._encode_ts(expires_at),
                    self._encode_ts(now),
                ),
            )
            row = self._fetchone(
                conn,
                f"SELECT * FROM order_confirmations WHERE id = {ph} AND user_id = {ph}",
                (conf_id, user_id),
            )
        assert row is not None
        return self._norm_confirmation(row)

    def get_confirmation(self, *, confirmation_id: str, user_id: str) -> dict[str, Any] | None:
        ph = self._ph
        with self.connection() as conn:
            row = self._fetchone(
                conn,
                f"SELECT * FROM order_confirmations WHERE id = {ph} AND user_id = {ph}",
                (confirmation_id, user_id),
            )
        return self._norm_confirmation(row) if row is not None else None

    def finalize_order(
        self,
        *,
        user_id: str,
        restaurant_id: str,
        confirmation_id: str,
        items: list[dict[str, Any]],
        subtotal: int,
        delivery_eta: int,
        high_value_confirmed: bool,
    ) -> dict[str, Any] | None:
        """Atomically consume confirmation_id, insert order, and clear user's cart.

        Returns None if confirmation_id was already consumed concurrently.
        """
        ph = self._ph
        now = _utc_now()
        order_id = f"ORD_{uuid.uuid4().hex}"
        with self.connection() as conn:
            updated = self._execute(
                conn,
                f"UPDATE order_confirmations SET used_at = {ph} "
                f"WHERE id = {ph} AND user_id = {ph} AND used_at IS NULL",
                (self._encode_ts(now), confirmation_id, user_id),
            )
            if updated != 1:
                return None

            self._execute(
                conn,
                f"INSERT INTO orders "
                f"(id, user_id, restaurant_id, confirmation_id, items, subtotal, delivery_eta, status, high_value_confirmed, placed_at, cancelled_at) "
                f"VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph}, {ph}, 'PLACED', {ph}, {ph}, NULL)",
                (
                    order_id,
                    user_id,
                    restaurant_id,
                    confirmation_id,
                    self._encode_json(items),
                    int(subtotal),
                    int(delivery_eta),
                    self._encode_bool(high_value_confirmed),
                    self._encode_ts(now),
                ),
            )
            self._execute(conn, f"DELETE FROM cart_items WHERE user_id = {ph}", (user_id,))
            row = self._fetchone(
                conn,
                f"SELECT * FROM orders WHERE id = {ph} AND user_id = {ph}",
                (order_id, user_id),
            )
        assert row is not None
        return self._norm_order(row)

    def get_order(self, *, order_id: str, user_id: str) -> dict[str, Any] | None:
        ph = self._ph
        with self.connection() as conn:
            row = self._fetchone(
                conn,
                f"SELECT * FROM orders WHERE id = {ph} AND user_id = {ph}",
                (order_id, user_id),
            )
        return self._norm_order(row) if row is not None else None

    def list_orders(self, user_id: str) -> list[dict[str, Any]]:
        ph = self._ph
        with self.connection() as conn:
            rows = self._fetchall(
                conn,
                f"SELECT * FROM orders WHERE user_id = {ph} ORDER BY placed_at DESC, id DESC",
                (user_id,),
            )
        return [self._norm_order(row) for row in rows]

    def mark_order_cancelled(self, *, order_id: str, user_id: str) -> dict[str, Any] | None:
        ph = self._ph
        now = _utc_now()
        with self.connection() as conn:
            self._execute(
                conn,
                f"UPDATE orders SET status = 'CANCELLED', cancelled_at = {ph} "
                f"WHERE id = {ph} AND user_id = {ph}",
                (self._encode_ts(now), order_id, user_id),
            )
            row = self._fetchone(
                conn,
                f"SELECT * FROM orders WHERE id = {ph} AND user_id = {ph}",
                (order_id, user_id),
            )
        return self._norm_order(row) if row is not None else None
