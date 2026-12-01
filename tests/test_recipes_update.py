from mealie_mcp.models import IngredientGroup, IngredientItem, Step
from mealie_mcp.recipes import parse_existing_flow, update_recipe_flow
from tests.fakes import FakeMealie


def seeded():
    m = FakeMealie(foods=["boter", "melk"], units=[("gram", "g"), ("milliliter", "ml")])
    m.recipes["saus"] = {
        "id": "recipe-saus", "slug": "saus", "name": "Saus",
        "recipeIngredient": [
            {"title": "Voor de saus", "quantity": None, "unit": None, "food": None,
             "note": "25 g boter", "originalText": None, "referenceId": "R1", "display": "25 g boter"},
            {"title": "", "quantity": 250, "unit": {"id": "unit-milliliter", "name": "milliliter"},
             "food": {"id": "food-melk", "name": "melk"}, "note": "", "referenceId": "R2", "display": "250 ml melk"},
        ],
        "recipeInstructions": [
            {"title": "", "text": "Smelt de boter.", "ingredientReferences": [{"referenceId": "R1"}]},
            {"title": "", "text": "Klop de melk erdoor.", "ingredientReferences": [{"referenceId": "R2"}]},
        ],
        "notes": [], "tags": [],
    }
    return m


def patches(m):
    return [body for (meth, _p, body) in m.calls if meth == "PATCH"]


async def test_update_only_patches_given_fields():
    m = seeded()
    await update_recipe_flow(m, "saus", rating=4)
    assert patches(m) == [{"rating": 4}]


async def test_replacing_ingredients_without_steps_clears_links_with_warning():
    m = seeded()
    out = await update_recipe_flow(m, "saus", ingredient_groups=[
        IngredientGroup(items=[IngredientItem(text="30 g boter")])])
    body = patches(m)[0]
    assert [s["text"] for s in body["recipeInstructions"]] == ["Smelt de boter.", "Klop de melk erdoor."]
    assert all(s["ingredientReferences"] == [] for s in body["recipeInstructions"])
    assert any("Step ingredient links were cleared" in w for w in out["warnings"])


async def test_steps_alone_can_use_existing_reference_ids():
    m = seeded()
    await update_recipe_flow(m, "saus", steps=[Step(text="Alles in de pan.", uses=["R1", "R2"])])
    body = patches(m)[0]
    assert "recipeIngredient" not in body
    assert body["recipeInstructions"][0]["ingredientReferences"] == [{"referenceId": "R1"}, {"referenceId": "R2"}]


async def test_update_with_ingredients_and_steps_links_new_keys():
    m = seeded()
    await update_recipe_flow(
        m, "saus",
        ingredient_groups=[IngredientGroup(items=[IngredientItem(key="b", text="30 g boter")])],
        steps=[Step(text="Smelt.", uses=["b"])],
    )
    body = patches(m)[0]
    assert body["recipeInstructions"][0]["ingredientReferences"] == [
        {"referenceId": body["recipeIngredient"][0]["referenceId"]}]


async def test_update_reports_new_foods():
    m = seeded()
    out = await update_recipe_flow(m, "saus", ingredient_groups=[
        IngredientGroup(items=[IngredientItem(text="1 g saffraan")])], steps=[])
    assert out["new_foods"] == ["saffraan"]


async def test_parse_existing_keeps_title_and_reference_id():
    m = seeded()
    out = await parse_existing_flow(m, "saus")
    first = patches(m)[0]["recipeIngredient"][0]
    assert first["food"]["id"] == "food-boter"
    assert first["quantity"] == 25
    assert first["title"] == "Voor de saus"
    assert first["referenceId"] == "R1"
    assert out["parsed_count"] == 1


async def test_parse_existing_leaves_parsed_lines_alone():
    m = seeded()
    await parse_existing_flow(m, "saus")
    second = patches(m)[0]["recipeIngredient"][1]
    assert second == m.recipes["saus"]["recipeIngredient"][1]
    assert [b["ingredients"] for b in m.posts_to("/api/parser/ingredients")] == [["25 g boter"]]


async def test_parse_existing_noop_when_nothing_unparsed():
    m = seeded()
    m.recipes["saus"]["recipeIngredient"] = m.recipes["saus"]["recipeIngredient"][1:]
    out = await parse_existing_flow(m, "saus")
    assert patches(m) == []
    assert out["parsed_count"] == 0


async def test_parse_existing_gives_missing_reference_id_a_uuid():
    m = seeded()
    m.recipes["saus"]["recipeIngredient"][0]["referenceId"] = None
    await parse_existing_flow(m, "saus")
    assert patches(m)[0]["recipeIngredient"][0]["referenceId"]


async def test_parse_existing_keeps_stored_quantity():
    m = seeded()
    m.recipes["saus"]["recipeIngredient"][0].update({"quantity": 2, "note": "eieren", "display": "2 eieren"})
    await parse_existing_flow(m, "saus")
    assert [b["ingredients"] for b in m.posts_to("/api/parser/ingredients")] == [["2 eieren"]]
    assert patches(m)[0]["recipeIngredient"][0]["quantity"] == 2


async def test_parse_existing_builds_amount_when_display_missing():
    m = seeded()
    m.recipes["saus"]["recipeIngredient"][0].update({"quantity": 2, "note": "eieren", "display": ""})
    await parse_existing_flow(m, "saus")
    assert [b["ingredients"] for b in m.posts_to("/api/parser/ingredients")] == [["2 eieren"]]


async def test_update_categories_only():
    m = seeded()
    m.categories = [{"id": "cat-1", "name": "Sauces", "slug": "sauces"}]
    out = await update_recipe_flow(m, "saus", categories=["sauces", "Quick"])
    assert patches(m) == [{"recipeCategory": [
        {"id": "cat-1", "name": "Sauces", "slug": "sauces"},
        {"id": "cat-new-1", "name": "Quick", "slug": "quick"},
    ]}]
    assert out["new_categories"] == ["Quick"]


async def test_update_empty_categories_clears_them():
    m = seeded()
    await update_recipe_flow(m, "saus", categories=[])
    assert patches(m) == [{"recipeCategory": []}]
