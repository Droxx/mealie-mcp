"""In-memory stand-in for MealieClient, shaped like the Mealie nightly API."""

from __future__ import annotations

import copy
import re
from typing import Any, Callable

from mealie_mcp.mealie import MealieError


def _match(items: list[dict], name: str, fields=("name", "pluralName", "abbreviation")) -> dict | None:
    low = name.strip().lower()
    for it in items:
        if any((it.get(f) or "").lower() == low for f in fields):
            return it
    return None


class FakeMealie:
    def __init__(self, foods=(), units=(), tags=(), categories=(), group_slug: str = "home"):
        self.foods: list[dict] = []
        for f in foods:
            f = {"name": f} if isinstance(f, str) else dict(f)
            self.foods.append({"id": f"food-{f['name']}", "name": f["name"], "pluralName": f.get("pluralName"),
                               "aliases": [{"name": a} for a in f.get("aliases", [])]})
        self.units: list[dict] = []
        for u in units:
            if isinstance(u, dict):
                u = dict(u)
            else:
                name, abbr = (u, "") if isinstance(u, str) else u
                u = {"name": name, "abbreviation": abbr}
            self.units.append({"id": f"unit-{u['name']}", "name": u["name"], "pluralName": u.get("pluralName"),
                               "abbreviation": u.get("abbreviation", ""), "pluralAbbreviation": u.get("pluralAbbreviation", ""),
                               "aliases": [{"name": a} for a in u.get("aliases", [])]})
        self.tags: list[dict] = [{"id": f"tag-{t}", "name": t, "slug": t.lower()} for t in tags]
        self.categories: list[dict] = [{"id": f"cat-{c}", "name": c, "slug": c.lower()} for c in categories]
        self.recipes: dict[str, dict] = {}
        self.group_slug = group_slug
        self.calls: list[tuple[str, str, Any]] = []
        self.fail_parser = False
        self.parser: Callable[[str], dict] = self.simple_parser

    # ---- a crude stand-in for Mealie's nlp parser ----
    def simple_parser(self, line: str) -> dict:
        main, _, note = line.partition(",")
        tokens = main.split()
        qty, unit_name, food_name = 0.0, None, main.strip()
        if tokens and re.fullmatch(r"\d+(\.\d+)?", tokens[0]):
            qty = float(tokens[0])
            rest = tokens[1:]
            if len(rest) >= 2:
                unit_name, food_name = rest[0], " ".join(rest[1:])
            else:
                food_name = " ".join(rest)
        unit = None
        if unit_name:
            known = _match(self.units, unit_name)
            unit = copy.deepcopy(known) if known else {"id": None, "name": unit_name}
        known_food = _match(self.foods, food_name, ("name", "pluralName"))
        food = copy.deepcopy(known_food) if known_food else {"id": None, "name": food_name}
        return {"quantity": qty, "unit": unit, "food": food, "note": note.strip()}

    # ---- MealieClient surface ----
    async def get(self, path: str, params: dict | None = None) -> Any:
        self.calls.append(("GET", path, params))
        if path == "/api/foods":
            return {"items": copy.deepcopy(self.foods)}
        if path == "/api/units":
            return {"items": copy.deepcopy(self.units)}
        if path == "/api/organizers/tags":
            return {"items": copy.deepcopy(self.tags)}
        if path == "/api/organizers/categories":
            return {"items": copy.deepcopy(self.categories)}
        if path == "/api/users/self":
            return {"groupSlug": self.group_slug}
        if path.startswith("/api/recipes/"):
            slug = path.rsplit("/", 1)[1]
            if slug not in self.recipes:
                raise MealieError(f"Mealie GET {path} -> 404")
            return copy.deepcopy(self.recipes[slug])
        raise AssertionError(f"unexpected GET {path}")

    async def post(self, path: str, json: Any = None, params: dict | None = None) -> Any:
        self.calls.append(("POST", path, json))
        if path == "/api/parser/ingredients":
            if self.fail_parser:
                raise MealieError("Mealie POST /api/parser/ingredients -> 500: boom")
            return [{"input": l, "confidence": {}, "ingredient": self.parser(l)} for l in json["ingredients"]]
        if path == "/api/foods":
            food = {"id": f"food-new-{len(self.foods)}", "name": json["name"], "pluralName": None, "aliases": []}
            self.foods.append(food)
            return copy.deepcopy(food)
        if path == "/api/units":
            unit = {"id": f"unit-new-{len(self.units)}", "name": json["name"], "pluralName": None, "abbreviation": "",
                    "pluralAbbreviation": "", "aliases": []}
            self.units.append(unit)
            return copy.deepcopy(unit)
        if path == "/api/organizers/tags":
            tag = {"id": f"tag-new-{len(self.tags)}", "name": json["name"], "slug": json["name"].lower()}
            self.tags.append(tag)
            return copy.deepcopy(tag)
        if path == "/api/organizers/categories":
            cat = {"id": f"cat-new-{len(self.categories)}", "name": json["name"], "slug": json["name"].lower()}
            self.categories.append(cat)
            return copy.deepcopy(cat)
        if path == "/api/recipes":
            slug = re.sub(r"[^a-z0-9]+", "-", json["name"].lower()).strip("-")
            self.recipes[slug] = {
                "id": f"recipe-{slug}", "slug": slug, "name": json["name"],
                "recipeIngredient": [], "recipeInstructions": [], "notes": [], "tags": [],
            }
            return slug
        raise AssertionError(f"unexpected POST {path}")

    async def patch(self, path: str, json: Any = None) -> Any:
        self.calls.append(("PATCH", path, json))
        slug = path.rsplit("/", 1)[1]
        self.recipes[slug].update(copy.deepcopy(json))
        return copy.deepcopy(self.recipes[slug])

    async def delete(self, path: str, params: dict | None = None) -> Any:
        self.calls.append(("DELETE", path, params))
        self.recipes.pop(path.rsplit("/", 1)[1], None)
        return None

    async def put(self, path: str, json: Any = None) -> Any:
        self.calls.append(("PUT", path, json))
        raise AssertionError(f"unexpected PUT {path}")

    def posts_to(self, path: str) -> list[Any]:
        return [body for (m, p, body) in self.calls if m == "POST" and p == path]
