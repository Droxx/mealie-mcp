"""Recipe flows behind the MCP tools: create, update and parse-in-place."""

from __future__ import annotations

from typing import Any

from .ingredients import build_ingredients
from .mealie import recipe_full
from .models import IngredientGroup, Note, Step


def build_steps(steps: list[Step], key_to_ref: dict[str, str]) -> tuple[list[dict], list[str]]:
    payloads, warnings = [], []
    for n, step in enumerate(steps, start=1):
        refs = []
        for key in step.uses:
            ref = key_to_ref.get(key)
            if ref is None:
                warnings.append(f"Step {n}: unknown ingredient key {key!r}, link left out")
            elif {"referenceId": ref} not in refs:
                refs.append({"referenceId": ref})
        payloads.append({"text": step.text, "title": step.title or "", "ingredientReferences": refs})
    return payloads, warnings


async def resolve_tags(client: Any, names: list[str]) -> tuple[list[dict], list[str]]:
    existing = (await client.get("/api/organizers/tags", {"perPage": -1})).get("items", [])
    tags, created = [], []
    for name in names:
        name = name.strip()
        if not name:
            continue
        tag = next((t for t in existing if t["name"].strip().lower() == name.lower()), None)
        if tag is None:
            tag = await client.post("/api/organizers/tags", {"name": name})
            existing.append(tag)
            created.append(name)
        payload = {"id": tag["id"], "name": tag["name"], "slug": tag["slug"]}
        if payload not in tags:
            tags.append(payload)
    return tags, created


async def _recipe_url(client: Any, public_base: str | None, slug: str) -> str | None:
    if not public_base:
        return None
    group_slug = getattr(client, "_group_slug", None)
    if group_slug is None:
        group_slug = (await client.get("/api/users/self")).get("groupSlug")
        try:
            client._group_slug = group_slug
        except AttributeError:
            pass
    base = public_base.rstrip("/")
    return f"{base}/g/{group_slug}/r/{slug}" if group_slug else f"{base}/r/{slug}"


def _times(patch: dict, servings, prep_time, cook_time, total_time) -> None:
    if servings is not None:
        patch["recipeServings"] = servings
    if prep_time is not None:
        patch["prepTime"] = prep_time
    if cook_time is not None:
        patch["performTime"] = cook_time
    if total_time is not None:
        patch["totalTime"] = total_time


async def _result(client: Any, recipe: dict, public_base: str | None, *, new_foods=(), new_units=(),
                  new_tags=(), plain_text=(), warnings=()) -> dict:
    out = recipe_full(recipe)
    out.update({
        "new_foods": list(new_foods),
        "new_units": list(new_units),
        "new_tags": list(new_tags),
        "plain_text": list(plain_text),
        "warnings": list(warnings),
    })
    url = await _recipe_url(client, public_base, recipe["slug"])
    if url:
        out["url"] = url
    return out


async def create_recipe_flow(
    client: Any,
    *,
    name: str,
    ingredient_groups: list[IngredientGroup],
    steps: list[Step],
    description: str = "",
    servings: float | None = None,
    prep_time: str | None = None,
    cook_time: str | None = None,
    total_time: str | None = None,
    source_url: str | None = None,
    notes: list[Note] | None = None,
    tags: list[str] | None = None,
    public_base: str | None = None,
) -> dict:
    build = await build_ingredients(client, ingredient_groups)
    step_payloads, step_warnings = build_steps(steps, build.key_to_ref)
    tag_payloads, new_tags = await resolve_tags(client, tags or [])

    slug = await client.post("/api/recipes", {"name": name})
    patch: dict[str, Any] = {
        "description": description,
        "recipeIngredient": build.ingredients,
        "recipeInstructions": step_payloads,
        "notes": [{"title": n.title, "text": n.text} for n in (notes or [])],
        "tags": tag_payloads,
    }
    _times(patch, servings, prep_time, cook_time, total_time)
    if source_url:
        patch["orgURL"] = source_url
    recipe = await client.patch(f"/api/recipes/{slug}", patch)
    return await _result(client, recipe, public_base, new_foods=build.new_foods, new_units=build.new_units,
                         new_tags=new_tags, plain_text=build.plain_text, warnings=build.warnings + step_warnings)
