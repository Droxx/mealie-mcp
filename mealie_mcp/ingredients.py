"""Turn free-text ingredient lines into parsed, linked Mealie ingredients.

Lines go through Mealie's own parser (the one behind its "Parse" button). Parsed
units and foods are linked to the instance's lists by id; ones that don't exist
yet are created. Anything the parser can't place is kept as a plain-text line,
so no text is ever lost.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from .mealie import MealieError
from .models import IngredientGroup


@dataclass
class IngredientBuild:
    ingredients: list[dict] = field(default_factory=list)
    key_to_ref: dict[str, str] = field(default_factory=dict)
    new_foods: list[str] = field(default_factory=list)
    new_units: list[str] = field(default_factory=list)
    plain_text: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class FoodUnitCache:
    """Mealie's foods and units, loaded once per tool call; records what it creates."""

    def __init__(self, client: Any):
        self._client = client
        self._foods: list[dict] | None = None
        self._units: list[dict] | None = None
        self.new_foods: list[str] = []
        self.new_units: list[str] = []

    @staticmethod
    def _find(items: list[dict], name: str, fields: tuple[str, ...]) -> dict | None:
        low = name.strip().lower()
        for it in items:
            if any((it.get(f) or "").strip().lower() == low for f in fields):
                return it
        return None

    async def get_or_create_food(self, name: str) -> tuple[dict, bool]:
        if self._foods is None:
            self._foods = (await self._client.get("/api/foods", {"perPage": -1})).get("items", [])
        found = self._find(self._foods, name, ("name", "pluralName"))
        if found:
            return found, False
        food = await self._client.post("/api/foods", {"name": name.strip()})
        self._foods.append(food)
        self.new_foods.append(food["name"])
        return food, True

    async def get_or_create_unit(self, name: str) -> tuple[dict, bool]:
        if self._units is None:
            self._units = (await self._client.get("/api/units", {"perPage": -1})).get("items", [])
        found = self._find(self._units, name, ("name", "pluralName", "abbreviation"))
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


async def link_parsed(client: Any, lines: list[str], cache: FoodUnitCache) -> tuple[list[dict], list[str]]:
    """Parse lines with Mealie's parser and link them. Returns payloads (no title or
    referenceId) in input order, plus warnings."""
    if not lines:
        return [], []
    try:
        parsed = await client.post("/api/parser/ingredients", {"parser": "nlp", "ingredients": lines})
    except MealieError as e:
        return [plain_text_line(l) for l in lines], [f"Ingredient parsing failed; saved as plain text: {e}"]
    if not isinstance(parsed, list) or len(parsed) != len(lines):
        got = len(parsed) if isinstance(parsed, list) else type(parsed).__name__
        return [plain_text_line(l) for l in lines], [
            f"Ingredient parsing failed (Mealie returned {got} results for {len(lines)} lines); saved as plain text"]

    out: list[dict] = []
    warnings: list[str] = []
    for line, result in zip(lines, parsed):
        ing = (result or {}).get("ingredient") or {}
        food_in = ing.get("food") or {}
        food_name = (food_in.get("name") or "").strip()
        if not food_name:
            out.append(plain_text_line(line))
            continue
        unit_in = ing.get("unit") or {}
        unit_name = (unit_in.get("name") or "").strip()
        try:
            food = food_in if food_in.get("id") else (await cache.get_or_create_food(food_name))[0]
            if unit_in.get("id"):
                unit = unit_in
            elif unit_name:
                unit = (await cache.get_or_create_unit(unit_name))[0]
            else:
                unit = None
        except MealieError as e:
            warnings.append(f"Could not link {line!r}; saved as plain text: {e}")
            out.append(plain_text_line(line))
            continue
        out.append({
            "quantity": ing.get("quantity") or 0,
            "unit": unit,
            "food": food,
            "note": (ing.get("note") or "").strip(),
            "originalText": line,
            "display": "",
        })
    return out, warnings


def _merge_key(payload: dict) -> tuple | None:
    if is_plain_text(payload):
        return None
    return (payload["food"].get("id"), (payload.get("unit") or {}).get("id"), payload.get("note") or "")


async def build_ingredients(client: Any, groups: list[IngredientGroup]) -> IngredientBuild:
    build = IngredientBuild()
    cache = FoodUnitCache(client)
    flat = [(gi, item) for gi, g in enumerate(groups) for item in g.items]
    payloads, warnings = await link_parsed(client, [item.text for _, item in flat], cache)
    build.warnings.extend(warnings)

    seen: dict[tuple, dict] = {}  # (group index, merge key) -> kept payload
    first_in_group: set[int] = set()
    for (gi, item), payload in zip(flat, payloads):
        mk = _merge_key(payload)
        if mk is not None and (gi, mk) in seen:
            kept = seen[(gi, mk)]
            kept["quantity"] = (kept.get("quantity") or 0) + (payload.get("quantity") or 0)
            kept["originalText"] = f'{kept["originalText"]}; {payload["originalText"]}'
            if item.key:
                build.key_to_ref[item.key] = kept["referenceId"]
            continue
        payload["referenceId"] = str(uuid.uuid4())
        payload["title"] = ""
        if gi not in first_in_group:
            first_in_group.add(gi)
            payload["title"] = groups[gi].title or ""
        if mk is not None:
            seen[(gi, mk)] = payload
        if is_plain_text(payload):
            build.plain_text.append(item.text)
        if item.key:
            build.key_to_ref[item.key] = payload["referenceId"]
        build.ingredients.append(payload)

    build.new_foods = list(cache.new_foods)
    build.new_units = list(cache.new_units)
    return build
