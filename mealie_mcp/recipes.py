"""Recipe flows behind the MCP tools: create, update and parse-in-place."""

from __future__ import annotations

from typing import Any

from .ingredients import FoodUnitCache, build_ingredients, link_item
from .mealie import MealieError, recipe_full
from .models import IngredientGroup, IngredientItem, Note, Step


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


async def _resolve_organizers(client: Any, kind: str, names: list[str]) -> tuple[list[dict], list[str]]:
    """Match names to existing tags or categories (case-insensitive) and create missing ones."""
    path = f"/api/organizers/{kind}"
    existing = (await client.get(path, {"perPage": -1})).get("items", [])
    found, created = [], []
    for name in names:
        name = name.strip()
        if not name:
            continue
        item = next((t for t in existing if t["name"].strip().lower() == name.lower()), None)
        if item is None:
            item = await client.post(path, {"name": name})
            existing.append(item)
            created.append(name)
        payload = {"id": item["id"], "name": item["name"], "slug": item["slug"]}
        if payload not in found:
            found.append(payload)
    return found, created


async def resolve_tags(client: Any, names: list[str]) -> tuple[list[dict], list[str]]:
    return await _resolve_organizers(client, "tags", names)


async def resolve_categories(client: Any, names: list[str]) -> tuple[list[dict], list[str]]:
    return await _resolve_organizers(client, "categories", names)


async def _recipe_url(client: Any, public_base: str | None, slug: str) -> str | None:
    if not public_base:
        return None
    group_slug = getattr(client, "_group_slug", None)
    if group_slug is None:
        try:
            group_slug = (await client.get("/api/users/self")).get("groupSlug")
        except MealieError:
            return None  # the recipe is saved; only the link is left out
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
                  new_tags=(), new_categories=(), plain_text=(), warnings=(), food_matches=()) -> dict:
    out = recipe_full(recipe)
    out.update({
        "new_foods": list(new_foods),
        "new_units": list(new_units),
        "new_tags": list(new_tags),
        "new_categories": list(new_categories),
        "plain_text": list(plain_text),
        "warnings": list(warnings),
        "food_matches": list(food_matches),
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
    categories: list[str] | None = None,
    public_base: str | None = None,
) -> dict:
    build = await build_ingredients(client, ingredient_groups)
    step_payloads, step_warnings = build_steps(steps, build.key_to_ref)
    tag_payloads, new_tags = await resolve_tags(client, tags or [])
    category_payloads, new_categories = await resolve_categories(client, categories or [])

    slug = await client.post("/api/recipes", {"name": name})
    patch: dict[str, Any] = {
        "description": description,
        "recipeIngredient": build.ingredients,
        "recipeInstructions": step_payloads,
        "notes": [{"title": n.title, "text": n.text} for n in (notes or [])],
        "tags": tag_payloads,
        "recipeCategory": category_payloads,
    }
    _times(patch, servings, prep_time, cook_time, total_time)
    if source_url:
        patch["orgURL"] = source_url
    try:
        recipe = await client.patch(f"/api/recipes/{slug}", patch)
    except MealieError as e:
        try:
            await client.delete(f"/api/recipes/{slug}")
            fate = f"the empty recipe {slug!r} was removed, so it is safe to try again"
        except MealieError:
            fate = f"an empty recipe {slug!r} was left behind; fill it with update_recipe(slug={slug!r})"
        raise MealieError(f"Saving the recipe failed ({e}); {fate}.") from e
    return await _result(client, recipe, public_base, new_foods=build.new_foods, new_units=build.new_units,
                         new_tags=new_tags, new_categories=new_categories, plain_text=build.plain_text,
                         warnings=build.warnings + step_warnings, food_matches=build.food_matches)


STEP_LINKS_CLEARED = "Step ingredient links were cleared because the ingredient list was replaced; pass steps to relink."


async def update_recipe_flow(
    client: Any,
    slug: str,
    *,
    name: str | None = None,
    description: str | None = None,
    ingredient_groups: list[IngredientGroup] | None = None,
    steps: list[Step] | None = None,
    servings: float | None = None,
    prep_time: str | None = None,
    cook_time: str | None = None,
    total_time: str | None = None,
    rating: int | None = None,
    notes: list[Note] | None = None,
    tags: list[str] | None = None,
    categories: list[str] | None = None,
    public_base: str | None = None,
) -> dict:
    patch: dict[str, Any] = {}
    warnings: list[str] = []
    new_foods: list[str] = []
    new_units: list[str] = []
    plain_text: list[str] = []
    food_matches: list[dict] = []
    new_tags: list[str] = []
    new_categories: list[str] = []
    if name is not None:
        patch["name"] = name
    if description is not None:
        patch["description"] = description
    _times(patch, servings, prep_time, cook_time, total_time)
    if rating is not None:
        patch["rating"] = rating
    if notes is not None:
        patch["notes"] = [{"title": n.title, "text": n.text} for n in notes]
    if tags is not None:
        patch["tags"], new_tags = await resolve_tags(client, tags)
    if categories is not None:
        patch["recipeCategory"], new_categories = await resolve_categories(client, categories)

    current = None
    if ingredient_groups is not None:
        build = await build_ingredients(client, ingredient_groups)
        patch["recipeIngredient"] = build.ingredients
        key_to_ref = build.key_to_ref
        new_foods, new_units, plain_text = build.new_foods, build.new_units, build.plain_text
        food_matches = build.food_matches
        warnings.extend(build.warnings)
        if steps is None:
            current = await client.get(f"/api/recipes/{slug}")
            patch["recipeInstructions"] = [
                {**s, "ingredientReferences": []} for s in current.get("recipeInstructions") or []
            ]
            if any(s.get("ingredientReferences") for s in current.get("recipeInstructions") or []):
                warnings.append(STEP_LINKS_CLEARED)
    elif steps is not None:
        current = await client.get(f"/api/recipes/{slug}")
        key_to_ref = {i["referenceId"]: i["referenceId"] for i in current.get("recipeIngredient") or [] if i.get("referenceId")}
    if steps is not None:
        patch["recipeInstructions"], step_warnings = build_steps(steps, key_to_ref)
        warnings.extend(step_warnings)

    if not patch:
        raise ValueError("nothing to update")
    recipe = await client.patch(f"/api/recipes/{slug}", patch)
    return await _result(client, recipe, public_base, new_foods=new_foods, new_units=new_units,
                         new_tags=new_tags, new_categories=new_categories, plain_text=plain_text, warnings=warnings,
                         food_matches=food_matches)


async def parse_existing_flow(client: Any, slug: str, items: list[IngredientItem],
                              public_base: str | None = None) -> dict:
    """Replace existing ingredient lines, picked by `key` (their referenceId), with the
    split versions Claude sends. Heading and referenceId stay, so step links survive."""
    recipe = await client.get(f"/api/recipes/{slug}")
    ingredients = list(recipe.get("recipeIngredient") or [])
    by_ref = {ing.get("referenceId"): i for i, ing in enumerate(ingredients) if ing.get("referenceId")}
    cache = FoodUnitCache(client)
    warnings: list[str] = []
    still_plain: list[str] = []
    matches: list[dict] = []
    parsed_count = 0
    for item in items:
        if not item.key:
            warnings.append(f"Item {item.food or item.text!r} has no key; give the line's key from get_recipe")
            continue
        if item.key not in by_ref:
            warnings.append(f"No ingredient line with key {item.key!r} in this recipe; left out")
            continue
        old = ingredients[by_ref[item.key]]
        if not item.text:
            item = item.model_copy(update={"text": old.get("originalText") or old.get("note") or None})
        payload, match, item_warnings = await link_item(item, cache)
        warnings.extend(item_warnings)
        if match is None:
            still_plain.append(payload["note"])
            continue
        matches.append(match)
        payload["title"] = old.get("title") or ""
        payload["referenceId"] = old["referenceId"]
        ingredients[by_ref[item.key]] = payload
        parsed_count += 1
    if parsed_count:
        recipe = await client.patch(f"/api/recipes/{slug}", {"recipeIngredient": ingredients})
    out = await _result(client, recipe, public_base, new_foods=cache.new_foods, new_units=cache.new_units,
                        plain_text=still_plain, warnings=warnings, food_matches=matches)
    out["parsed_count"] = parsed_count
    return out
