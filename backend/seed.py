"""Idempotent seed script for Twiggy Genie (120 restaurants, 3,000 dishes).

Preserves exact dataset string IDs (R001–R120, D0001–D3000) and lowercases
allergen tags. Uses PostgreSQL when DATABASE_URL is set, or SQLite when
--sqlite is passed or DATABASE_URL is absent.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# Support direct execution (`python backend/seed.py`).
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.db import Database
from backend.guardrails import lowercase_allergens

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = ROOT_DIR / "data"


def load_dataset(data_dir: Path = DEFAULT_DATA_DIR) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    restaurants_path = data_dir / "restaurants.json"
    dishes_path = data_dir / "dishes.json"

    if not restaurants_path.exists():
        raise FileNotFoundError(f"Missing restaurants dataset: {restaurants_path}")
    if not dishes_path.exists():
        raise FileNotFoundError(f"Missing dishes dataset: {dishes_path}")

    restaurants = json.loads(restaurants_path.read_text(encoding="utf-8"))
    dishes = json.loads(dishes_path.read_text(encoding="utf-8"))

    for dish in dishes:
        dish["allergens"] = lowercase_allergens(dish.get("allergens"))

    return restaurants, dishes


def seed_database(
    db: Database | None = None,
    data_dir: Path = DEFAULT_DATA_DIR,
) -> tuple[int, int]:
    """Initialize schema and idempotently upsert restaurants and dishes."""
    target_db = db if db is not None else Database()
    restaurants, dishes = load_dataset(data_dir)
    target_db.init_db()
    return target_db.upsert_catalog(restaurants, dishes)


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Seed Twiggy Genie catalog database.")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Path containing restaurants.json and dishes.json (default: data/).",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="PostgreSQL connection string (overrides DATABASE_URL env var).",
    )
    parser.add_argument(
        "--sqlite",
        type=Path,
        default=None,
        help="SQLite file path for local offline seeding.",
    )
    args = parser.parse_args()

    db = Database(database_url=args.database_url, sqlite_path=args.sqlite)
    r_upserted, d_upserted = seed_database(db=db, data_dir=args.data_dir)
    r_total, d_total = db.count_catalog()
    target = args.sqlite if args.sqlite is not None else (db.database_url or db.sqlite_path)
    print(
        f"Seeded ({db.backend}: {target}) -> upserted {r_upserted} restaurants, "
        f"{d_upserted} dishes | totals in DB: {r_total} restaurants, {d_total} dishes"
    )


if __name__ == "__main__":
    main()
