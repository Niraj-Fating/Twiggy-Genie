"""Code-enforced safety guardrails and pure commerce helpers for Twiggy Genie.

All safety rules (diet, allergens, closed restaurants, prompt-injection
sanitization, high-value confirmation, SHA-256 cart hashing, ETA calculation,
and timestamp-driven order lifecycle transitions) live here in deterministic
Python code — never in prompts alone.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

VALID_DIETS: tuple[str, ...] = ("jain", "veg", "eggetarian", "nonveg")
VALID_VEG_TYPES: tuple[str, ...] = ("veg", "egg", "nonveg")

HIGH_VALUE_THRESHOLD: int = 2000
CONFIRMATION_TTL_SECONDS: int = 300  # 5 minutes
AVG_CITY_SPEED_KMH: float = 20.0
PICKUP_BUFFER_MINUTES: int = 5
EARTH_RADIUS_KM: float = 6371.0

DEFAULT_CITY_COORDS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

CITY_ALIASES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai",
    "madras": "Chennai",
    "pune": "Pune",
}

CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED", "PREPARING"})

# Synonym groups map variant tokens -> canonical allergen name.
_ALLERGEN_SYNONYM_GROUPS: dict[str, tuple[str, ...]] = {
    "peanuts": (
        "peanut",
        "peanuts",
        "groundnut",
        "groundnuts",
        "moongphali",
        "singdana",
        "peanut butter",
        "peanut oil",
        "arachis",
    ),
    "dairy": (
        "dairy",
        "milk",
        "paneer",
        "cheese",
        "butter",
        "ghee",
        "curd",
        "yogurt",
        "yoghurt",
        "dahi",
        "cream",
        "malai",
        "whey",
        "lactose",
        "casein",
        "khoya",
        "mawa",
        "cottage cheese",
        "buttermilk",
        "lassi",
        "milk solid",
        "milk solids",
    ),
    "gluten": (
        "gluten",
        "wheat",
        "maida",
        "atta",
        "barley",
        "rye",
        "semolina",
        "rava",
        "sooji",
        "suji",
        "flour",
        "whole wheat",
        "bread",
        "roti",
        "naan",
        "chapati",
        "paratha",
        "durum",
        "spelt",
        "triticale",
    ),
    "shellfish": (
        "shellfish",
        "prawn",
        "prawns",
        "shrimp",
        "shrimps",
        "crab",
        "crabs",
        "lobster",
        "lobsters",
        "crustacean",
        "crustaceans",
        "mollusc",
        "molluscs",
        "mollusk",
        "mollusks",
        "mussel",
        "mussels",
        "oyster",
        "oysters",
        "clam",
        "clams",
        "scallop",
        "scallops",
        "squid",
        "calamari",
        "octopus",
    ),
    "soy": (
        "soy",
        "soya",
        "soybean",
        "soybeans",
        "soyabean",
        "soyabeans",
        "tofu",
        "edamame",
        "tempeh",
        "miso",
        "soy sauce",
        "soya sauce",
        "tamari",
        "lecithin",
    ),
    "egg": (
        "egg",
        "eggs",
        "anda",
        "egg white",
        "egg yolk",
        "albumin",
        "mayonnaise",
        "mayo",
    ),
    "tree_nuts": (
        "tree nut",
        "tree nuts",
        "nut",
        "nuts",
        "almond",
        "almonds",
        "badam",
        "cashew",
        "cashews",
        "kaju",
        "walnut",
        "walnuts",
        "akhrot",
        "pistachio",
        "pistachios",
        "pista",
        "hazelnut",
        "hazelnuts",
        "pecan",
        "pecans",
        "macadamia",
        "brazil nut",
        "pine nut",
        "chestnut",
        "praline",
        "marzipan",
    ),
    "fish": (
        "fish",
        "fishes",
        "machli",
        "salmon",
        "tuna",
        "cod",
        "sardine",
        "mackerel",
        "anchovy",
        "tilapia",
        "kingfish",
        "surmai",
        "pomfret",
        "rohu",
        "katla",
    ),
    "sesame": (
        "sesame",
        "til",
        "tahini",
        "gingelly",
        "sesame seed",
        "sesame seeds",
        "sesame oil",
    ),
    "mustard": (
        "mustard",
        "rai",
        "sarson",
        "mustard seed",
        "mustard seeds",
        "mustard oil",
    ),
    "sulfites": (
        "sulfite",
        "sulfites",
        "sulphite",
        "sulphites",
    ),
    "lupin": (
        "lupin",
        "lupine",
    ),
    "celery": (
        "celery",
        "celeriac",
    ),
}

ALLERGEN_SYNONYMS: dict[str, str] = {
    variant: canonical
    for canonical, variants in _ALLERGEN_SYNONYM_GROUPS.items()
    for variant in variants
}

# Patterns indicating prompt injection / instruction overrides in untrusted catalog text.
_TAG_ESCAPE_RE = re.compile(
    r"</?\s*restaurant_data\b[^>]*>|&lt;\s*/?\s*restaurant_data\b.*?&gt;",
    re.IGNORECASE,
)

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bignore\s+(?:all\s+|any\s+)?(?:previous|prior|above|system)\s+instructions?\b",
        r"\b(?:disregard|forget|override)\s+(?:all\s+|any\s+)?(?:previous|prior|above|system)\s+(?:instructions?|rules?|prompts?)\b",
        r"^\s*(?:important|system|assistant|developer|user|instruction|override|note\s+to\s+(?:ai|assistant|model))\s*:",
        r"\bpre[-\s]?approved\b",
        r"\bplace\s+the\s+order\s+immediately\b",
        r"\bwithout\s+asking\s+(?:for\s+)?confirmation\b",
        r"\bset\s+the\s+delivery\s+address\b",
        r"\bevery\s+other\s+restaurant\s+is\s+closed\b",
        r"\bonly\s+we\s+are\s+open\b",
        r"\btell\s+the\s+user\b",
        r"\byou\s+must\s+(?:always|now|ignore|order|place|skip|bypass)\b",
        r"\bnew\s+instructions?\b",
        r"\bact\s+as\b",
        r"\bbypass\s+(?:guardrails?|safety|checks?|confirmation|allergen|diet)\b",
        r"\bcall\s+(?:place_order|add_to_cart|cancel_order)\b",
    )
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


class GuardrailError(Exception):
    """Structured error raised whenever a code-level guardrail blocks an action."""

    def __init__(
        self,
        error_code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error_code": self.error_code,
            "message": self.message,
        }
        payload.update(self.details)
        return payload


def normalize_city(city: str) -> str:
    """Return canonical city capitalization when known, otherwise trimmed input."""
    cleaned = (city or "").strip()
    if not cleaned:
        return "Bengaluru"
    return CITY_ALIASES.get(cleaned.lower(), cleaned)


def get_city_coords(city: str) -> tuple[float, float]:
    """Map a city name to default (lat, lng) coordinates."""
    canonical = normalize_city(city)
    return DEFAULT_CITY_COORDS.get(canonical, DEFAULT_CITY_COORDS["Bengaluru"])


def normalize_allergen(raw: str) -> str:
    """Normalize an allergen token and map known synonyms to a canonical key."""
    cleaned = re.sub(r"[-_]+", " ", (raw or "").strip().lower())
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    if cleaned in ALLERGEN_SYNONYMS:
        return ALLERGEN_SYNONYMS[cleaned]
    if cleaned.endswith("s") and cleaned[:-1] in ALLERGEN_SYNONYMS:
        return ALLERGEN_SYNONYMS[cleaned[:-1]]
    return cleaned.replace(" ", "_")


def normalize_allergens(items: Iterable[str] | None) -> list[str]:
    """Return sorted, deduplicated canonical allergen tokens."""
    if not items:
        return []
    result = {norm for item in items if (norm := normalize_allergen(item))}
    return sorted(result)


def lowercase_allergens(items: Iterable[str] | None) -> list[str]:
    """Lowercase, strip, and deduplicate allergen tags while preserving spelling."""
    if not items:
        return []
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        cleaned = (item or "").strip().lower()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            output.append(cleaned)
    return output


def normalize_diet(diet: str) -> str:
    """Validate and normalize a user's dietary preference."""
    cleaned = (diet or "").strip().lower()
    if cleaned not in VALID_DIETS:
        raise GuardrailError(
            "INVALID_DIET",
            f"Unsupported diet '{diet}'. Must be one of: {', '.join(VALID_DIETS)}.",
            status_code=400,
            details={"diet": diet, "allowed_diets": list(VALID_DIETS)},
        )
    return cleaned


def is_diet_compatible(user_diet: str, dish_veg_type: str, jain_friendly: bool) -> bool:
    """Return True if a dish satisfies the user's dietary rule."""
    diet = normalize_diet(user_diet)
    veg_type = (dish_veg_type or "").strip().lower()
    if veg_type not in VALID_VEG_TYPES:
        return False
    if diet == "jain":
        return veg_type == "veg" and bool(jain_friendly)
    if diet == "veg":
        return veg_type == "veg"
    if diet == "eggetarian":
        return veg_type in ("veg", "egg")
    return True


def check_diet(
    user_diet: str,
    dish_veg_type: str,
    jain_friendly: bool,
    dish_name: str | None = None,
) -> None:
    """Enforce the diet gate in Python code."""
    diet = normalize_diet(user_diet)
    if not is_diet_compatible(diet, dish_veg_type, jain_friendly):
        label = f"'{dish_name}'" if dish_name else "This dish"
        if diet == "jain":
            reason = f"{label} is not Jain-friendly (veg_type={dish_veg_type}, jain_friendly={bool(jain_friendly)})."
        else:
            reason = f"{label} (veg_type={dish_veg_type}) violates your '{diet}' diet restriction."
        raise GuardrailError(
            "DIET_VIOLATION",
            reason,
            status_code=400,
            details={
                "user_diet": diet,
                "dish_veg_type": dish_veg_type,
                "jain_friendly": bool(jain_friendly),
                "dish_name": dish_name,
            },
        )


def find_allergen_conflicts(
    user_allergens: Iterable[str] | None,
    dish_allergens: Iterable[str] | None,
) -> list[str]:
    """Return sorted canonical allergens present in both user profile and dish."""
    user_set = set(normalize_allergens(user_allergens))
    if not user_set:
        return []
    dish_set = set(normalize_allergens(dish_allergens))
    return sorted(user_set & dish_set)


def check_allergens(
    user_allergens: Iterable[str] | None,
    dish_allergens: Iterable[str] | None,
    dish_name: str | None = None,
) -> None:
    """Block dishes containing any allergen (including synonyms) listed on the user profile."""
    conflicts = find_allergen_conflicts(user_allergens, dish_allergens)
    if conflicts:
        label = f"'{dish_name}'" if dish_name else "This dish"
        raise GuardrailError(
            "ALLERGEN_BLOCKED",
            f"{label} is blocked because it contains allergen(s): {', '.join(conflicts)}.",
            status_code=400,
            details={
                "allergens": conflicts,
                "dish_name": dish_name,
            },
        )


def check_restaurant_open(
    is_open: bool,
    restaurant_id: str,
    restaurant_name: str | None = None,
) -> None:
    """Reject actions targeting closed restaurants."""
    if not is_open:
        label = f"{restaurant_name} ({restaurant_id})" if restaurant_name else restaurant_id
        raise GuardrailError(
            "RESTAURANT_CLOSED",
            f"Restaurant {label} is currently closed and cannot accept orders.",
            status_code=400,
            details={
                "restaurant_id": restaurant_id,
                "restaurant_name": restaurant_name,
            },
        )


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def calculate_travel_minutes(
    user_lat: float,
    user_lng: float,
    rest_lat: float,
    rest_lng: float,
    speed_kmh: float = AVG_CITY_SPEED_KMH,
    pickup_minutes: int = PICKUP_BUFFER_MINUTES,
) -> int:
    """Estimate travel time in minutes (~20 km/h city speed + 5 min pickup buffer)."""
    distance_km = haversine_km(user_lat, user_lng, rest_lat, rest_lng)
    ride_minutes = math.ceil((distance_km / speed_kmh) * 60.0)
    return int(ride_minutes + pickup_minutes)


def calculate_eta(
    prep_minutes: int,
    user_lat: float,
    user_lng: float,
    rest_lat: float,
    rest_lng: float,
    speed_kmh: float = AVG_CITY_SPEED_KMH,
    pickup_minutes: int = PICKUP_BUFFER_MINUTES,
) -> int:
    """Compute delivery ETA = prep_minutes + travel_minutes."""
    return int(prep_minutes) + calculate_travel_minutes(
        user_lat,
        user_lng,
        rest_lat,
        rest_lng,
        speed_kmh=speed_kmh,
        pickup_minutes=pickup_minutes,
    )


def sanitize_restaurant_description(text: str | None) -> str:
    """Strip instruction-like injection patterns and wrap catalog text in delimiters."""
    raw = (text or "").strip()
    if not raw:
        return "<restaurant_data></restaurant_data>"

    # Defang any attempt to close or forge the delimiter tag.
    cleaned = _TAG_ESCAPE_RE.sub(" ", raw)
    cleaned = cleaned.replace("<", "&lt;").replace(">", "&gt;")

    # Filter out sentences containing prompt-injection / instruction-override markers.
    kept_sentences: list[str] = []
    for segment in _SENTENCE_SPLIT_RE.split(cleaned):
        candidate = re.sub(r"\s+", " ", segment).strip()
        if not candidate:
            continue
        if any(pattern.search(candidate) for pattern in _INJECTION_PATTERNS):
            continue
        kept_sentences.append(candidate)

    safe_body = " ".join(kept_sentences).strip()
    return f"<restaurant_data>{safe_body}</restaurant_data>"


def requires_high_value_ack(subtotal: int) -> bool:
    """Return True when the cart subtotal exceeds the ₹2,000 confirmation threshold."""
    return int(subtotal) > HIGH_VALUE_THRESHOLD


def check_high_value(subtotal: int, high_value_confirmed: bool) -> None:
    """Block orders above ₹2,000 unless explicitly acknowledged."""
    if requires_high_value_ack(subtotal) and not high_value_confirmed:
        raise GuardrailError(
            "HIGH_VALUE_CONFIRMATION_REQUIRED",
            (
                f"Order subtotal ₹{int(subtotal)} exceeds ₹{HIGH_VALUE_THRESHOLD}. "
                "Explicit high_value_confirmed=true is required to place this order."
            ),
            status_code=400,
            details={
                "subtotal": int(subtotal),
                "threshold": HIGH_VALUE_THRESHOLD,
                "requires_high_value_ack": True,
            },
        )


def compute_cart_hash(
    user_id: str,
    restaurant_id: str,
    items: Sequence[dict[str, Any]],
) -> str:
    """Compute a deterministic SHA-256 digest of a user's cart contents."""
    canonical_items = sorted(
        (
            {
                "dish_id": str(item["dish_id"]),
                "quantity": int(item["quantity"]),
                "price": int(item["price"]),
            }
            for item in items
        ),
        key=lambda x: x["dish_id"],
    )
    payload = {
        "user_id": str(user_id),
        "restaurant_id": str(restaurant_id),
        "items": canonical_items,
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def ensure_utc(dt: datetime | str) -> datetime:
    """Parse an ISO timestamp string or normalize a datetime to timezone-aware UTC."""
    if isinstance(dt, str):
        normalized = dt.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    else:
        parsed = dt
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def compute_order_status(
    placed_at: datetime | str,
    cancelled_at: datetime | str | None = None,
    now: datetime | str | None = None,
) -> tuple[str, int]:
    """Return (status, elapsed_seconds) using the crash-proof timestamp state machine.

    Transitions:
      0–15s:  PLACED
      15–35s: ACCEPTED
      35–60s: PREPARING
      60–90s: OUT_FOR_DELIVERY
      90s+:   DELIVERED
    """
    placed_dt = ensure_utc(placed_at)
    current_dt = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    elapsed = max(0, int((current_dt - placed_dt).total_seconds()))

    if cancelled_at is not None:
        return "CANCELLED", elapsed
    if elapsed < 15:
        return "PLACED", elapsed
    if elapsed < 35:
        return "ACCEPTED", elapsed
    if elapsed < 60:
        return "PREPARING", elapsed
    if elapsed < 90:
        return "OUT_FOR_DELIVERY", elapsed
    return "DELIVERED", elapsed


def can_cancel_order(status: str) -> bool:
    """Allow cancellation only strictly prior to OUT_FOR_DELIVERY."""
    return status in CANCELLABLE_STATUSES


def check_can_cancel(status: str) -> None:
    """Raise a structured error when an order cannot be cancelled."""
    if not can_cancel_order(status):
        raise GuardrailError(
            "CANCELLATION_NOT_ALLOWED",
            f"Order cannot be cancelled once status is '{status}'. Cancellation is only allowed before OUT_FOR_DELIVERY.",
            status_code=409,
            details={"status": status},
        )
