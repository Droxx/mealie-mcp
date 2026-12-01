"""Turn ingredients that Claude has already split into linked Mealie ingredients.

Each item comes as quantity, unit, food and note. Foods and units are matched to
the instance's lists (name, plural name, abbreviation, aliases, and simple
singular/plural variants); only genuinely missing ones are created. Brackets,
commas and semicolons never reach a food or unit name: the name is cut there and
the rest moves to the note. A line without a food, or one that can't be linked,
is kept as a plain-text line, so no text is ever lost.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from .mealie import MealieError
from .models import IngredientGroup, IngredientItem


@dataclass
class IngredientBuild:
    ingredients: list[dict] = field(default_factory=list)
    key_to_ref: dict[str, str] = field(default_factory=dict)
    new_foods: list[str] = field(default_factory=list)
    new_units: list[str] = field(default_factory=list)
    plain_text: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    food_matches: list[dict] = field(default_factory=list)


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def name_variants(name: str) -> set[str]:
    """The name plus simple English singular/plural forms of its last word."""
    n = _norm(name)
    out = {n}
    if n.endswith("ies"):
        out.add(n[:-3] + "y")
    if n.endswith("es"):
        out.add(n[:-2])
    if n.endswith("s"):
        out.add(n[:-1])
    if n.endswith("y"):
        out.add(n[:-1] + "ies")
    out.update({n + "s", n + "es"})
    return {v for v in out if v}


def clean_name(name: str) -> tuple[str, str]:
    """Cut a food or unit name at the first bracket, comma or semicolon.
    Returns (clean name, the cut-off text for the note)."""
    m = re.search(r"[(,;]", name)
    if not m:
        return name.strip(), ""
    clean = name[: m.start()].strip()
    rest = name[m.start():].strip().lstrip(",;").strip()
    if rest.startswith("(") and rest.endswith(")") and rest.count("(") == 1:
        rest = rest[1:-1].strip()
    return clean, rest


def _names(item: dict, fields: tuple[str, ...]) -> set[str]:
    names = {_norm(item.get(f) or "") for f in fields}
    names.update(_norm(a.get("name") or "") for a in item.get("aliases") or [])
    names.discard("")
    return names


class FoodUnitCache:
    """Mealie's foods and units, loaded once per tool call; records what it creates."""

    FOOD_FIELDS = ("name", "pluralName")
    UNIT_FIELDS = ("name", "pluralName", "abbreviation", "pluralAbbreviation")

    def __init__(self, client: Any):
        self._client = client
        self._foods: list[dict] | None = None
        self._units: list[dict] | None = None
        self.new_foods: list[str] = []
        self.new_units: list[str] = []

    @staticmethod
    def _find(items: list[dict], name: str, fields: tuple[str, ...]) -> dict | None:
        exact = _norm(name)
        for it in items:  # exact names first, so "pea" never beats "peas" when both exist
            if exact in _names(it, fields):
                return it
        variants = name_variants(name)
        for it in items:
            if variants & _names(it, fields):
                return it
        return None

    async def get_or_create_food(self, name: str) -> tuple[dict, bool]:
        if self._foods is None:
            self._foods = (await self._client.get("/api/foods", {"perPage": -1})).get("items", [])
        found = self._find(self._foods, name, self.FOOD_FIELDS)
        if found:
            return found, False
        food = await self._client.post("/api/foods", {"name": name.strip()})
        self._foods.append(food)
        self.new_foods.append(food["name"])
        return food, True

    async def get_or_create_unit(self, name: str) -> tuple[dict, bool]:
        if self._units is None:
            self._units = (await self._client.get("/api/units", {"perPage": -1})).get("items", [])
        found = self._find(self._units, name, self.UNIT_FIELDS)
        if found:
            return found, False
        unit = await self._client.post("/api/units", {"name": name.strip()})
        self._units.append(unit)
        self.new_units.append(unit["name"])
        return unit, True


def plain_text_line(text: str) -> dict:
    return {"quantity": None, "unit": None, "food": None, "note": text, "originalText": text, "display": ""}


def is_plain_text(payload: dict) -> bool:
    return payload.get("food") is None and payload.get("unit") is None


def compose_text(item: IngredientItem) -> str:
    parts = []
    if item.quantity:
        parts.append(f"{item.quantity:g}")
    if item.unit:
        parts.append(item.unit.strip())
    if item.food:
        parts.append(item.food.strip())
    line = " ".join(parts)
    if item.note.strip():
        line = f"{line}, {item.note.strip()}" if line else item.note.strip()
    return line


async def link_item(item: IngredientItem, cache: FoodUnitCache) -> tuple[dict, dict | None, list[str]]:
    """Link one split ingredient. Returns (payload without title/referenceId, food match or None, warnings)."""
    text = (item.text or "").strip() or compose_text(item)
    if not (item.food or "").strip():
        return plain_text_line(text), None, []

    food_name, food_extra = clean_name(item.food)
    unit_name, unit_extra = clean_name(item.unit or "")
    note = ", ".join(p for p in (item.note.strip(), unit_extra, food_extra) if p)
    if not food_name:
        return plain_text_line(text), None, []
    try:
        food, created = await cache.get_or_create_food(food_name)
        unit = (await cache.get_or_create_unit(unit_name))[0] if unit_name else None
    except MealieError as e:
        return plain_text_line(text), None, [f"Could not link {text!r}; saved as plain text: {e}"]
    payload = {
        "quantity": item.quantity or 0,
        "unit": unit,
        "food": food,
        "note": note,
        "originalText": text,
        "display": "",
    }
    return payload, {"given": item.food.strip(), "mealie": food["name"], "new": created}, []


def _merge_key(payload: dict) -> tuple | None:
    if is_plain_text(payload):
        return None
    return (payload["food"].get("id"), (payload.get("unit") or {}).get("id"), payload.get("note") or "")


async def build_ingredients(client: Any, groups: list[IngredientGroup], cache: FoodUnitCache | None = None) -> IngredientBuild:
    build = IngredientBuild()
    cache = cache or FoodUnitCache(client)
    seen: dict[tuple, dict] = {}  # (group index, merge key) -> kept payload
    for gi, grp in enumerate(groups):
        first = True
        for item in grp.items:
            payload, match, warnings = await link_item(item, cache)
            build.warnings.extend(warnings)
            if match:
                build.food_matches.append(match)
            mk = _merge_key(payload)
            if mk is not None and (gi, mk) in seen:
                kept = seen[(gi, mk)]
                kept["quantity"] = (kept.get("quantity") or 0) + (payload.get("quantity") or 0)
                kept["originalText"] = f'{kept["originalText"]}; {payload["originalText"]}'
                if item.key:
                    build.key_to_ref[item.key] = kept["referenceId"]
                continue
            payload["referenceId"] = str(uuid.uuid4())
            payload["title"] = (grp.title or "") if first else ""
            first = False
            if mk is not None:
                seen[(gi, mk)] = payload
            if is_plain_text(payload):
                build.plain_text.append(payload["note"])
            if item.key:
                build.key_to_ref[item.key] = payload["referenceId"]
            build.ingredients.append(payload)
    build.new_foods = list(cache.new_foods)
    build.new_units = list(cache.new_units)
    return build
