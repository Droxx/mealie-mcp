import uuid

from mealie_mcp.ingredients import build_ingredients
from mealie_mcp.models import IngredientGroup, IngredientItem
from tests.fakes import FakeMealie


def group(title, *lines):
    items = []
    for line in lines:
        if isinstance(line, tuple):
            items.append(IngredientItem(key=line[0], text=line[1]))
        else:
            items.append(IngredientItem(text=line))
    return IngredientGroup(title=title, items=items)


async def test_known_food_and_unit_are_linked_by_id():
    m = FakeMealie(foods=["olijfolie"], units=[("eetlepel", "el")])
    b = await build_ingredients(m, [group(None, "2 el olijfolie")])
    ing = b.ingredients[0]
    assert ing["quantity"] == 2
    assert ing["unit"]["id"] == "unit-eetlepel"
    assert ing["food"]["id"] == "food-olijfolie"
    assert b.new_foods == []
    assert m.posts_to("/api/foods") == []


async def test_unknown_food_is_created_once_across_groups():
    m = FakeMealie(units=[("gram", "g")])
    b = await build_ingredients(m, [group("Voor het deeg", "25 g boter"), group("Voor de saus", "25 g boter")])
    assert len(m.posts_to("/api/foods")) == 1
    assert b.ingredients[0]["food"]["id"] == b.ingredients[1]["food"]["id"]
    assert b.ingredients[0]["food"]["id"] is not None
    assert b.new_foods == ["boter"]


async def test_unknown_unit_is_created():
    m = FakeMealie(foods=["peterselie"])
    b = await build_ingredients(m, [group(None, "2 bosjes peterselie")])
    assert b.new_units == ["bosjes"]
    assert b.ingredients[0]["unit"]["id"] is not None
    assert b.ingredients[0]["food"]["id"] == "food-peterselie"


async def test_line_without_food_is_plain_text():
    m = FakeMealie()
    m.parser = lambda line: {"quantity": 0, "unit": None, "food": None, "note": ""}
    b = await build_ingredients(m, [group(None, "een beetje liefde")])
    ing = b.ingredients[0]
    assert ing["note"] == "een beetje liefde"
    assert ing["quantity"] is None and ing["food"] is None and ing["unit"] is None
    assert b.plain_text == ["een beetje liefde"]


async def test_parser_failure_saves_all_lines_as_plain_text():
    m = FakeMealie()
    m.fail_parser = True
    b = await build_ingredients(m, [group(None, "2 el olijfolie", "1 ui")])
    assert [i["note"] for i in b.ingredients] == ["2 el olijfolie", "1 ui"]
    assert all(i["food"] is None and i["unit"] is None and i["quantity"] is None for i in b.ingredients)
    assert len(b.warnings) == 1 and "parsing failed" in b.warnings[0]
    assert m.posts_to("/api/foods") == [] and m.posts_to("/api/units") == []


async def test_group_title_on_first_item_only():
    m = FakeMealie()
    b = await build_ingredients(m, [group("Voor het deeg", "1 a", "2 b"), group("Voor de saus", "3 c")])
    assert [i["title"] for i in b.ingredients] == ["Voor het deeg", "", "Voor de saus"]


async def test_keys_map_to_reference_ids():
    m = FakeMealie()
    b = await build_ingredients(m, [group(None, ("boter", "1 boter"), "2 suiker")])
    assert b.key_to_ref["boter"] == b.ingredients[0]["referenceId"]
    for ing in b.ingredients:
        assert uuid.UUID(ing["referenceId"]).version == 4
    assert len(b.key_to_ref) == 1


async def test_exact_duplicates_merge_within_group():
    m = FakeMealie(foods=["boter"], units=[("eetlepel", "el")])
    b = await build_ingredients(m, [group("Saus", ("a", "1 el boter"), ("b", "2 el boter"))])
    assert len(b.ingredients) == 1
    assert b.ingredients[0]["quantity"] == 3
    assert b.ingredients[0]["title"] == "Saus"
    assert b.key_to_ref["a"] == b.key_to_ref["b"] == b.ingredients[0]["referenceId"]


async def test_duplicates_not_merged_across_groups_or_different_notes():
    m = FakeMealie(foods=["boter", "ui"], units=[("gram", "g")])
    b = await build_ingredients(m, [group("Deeg", "25 g boter"), group("Saus", "25 g boter")])
    assert len(b.ingredients) == 2
    b = await build_ingredients(m, [group(None, "1 ui, gesnipperd", "1 ui")])
    assert len(b.ingredients) == 2


async def test_plain_text_lines_never_merge():
    m = FakeMealie()
    m.fail_parser = True
    b = await build_ingredients(m, [group(None, "zout", "zout")])
    assert len(b.ingredients) == 2


async def test_failed_food_create_keeps_line_as_plain_text_with_warning():
    from mealie_mcp.mealie import MealieError
    m = FakeMealie(foods=["bloem"], units=[("gram", "g")])
    real_post = m.post

    async def post(path, json=None, params=None):
        if path == "/api/foods":
            raise MealieError("Mealie POST /api/foods -> 403: forbidden")
        return await real_post(path, json, params)

    m.post = post
    b = await build_ingredients(m, [group(None, "200 g bloem", "25 g boter")])
    assert b.ingredients[0]["food"]["id"] == "food-bloem"
    assert b.ingredients[1]["note"] == "25 g boter" and b.ingredients[1]["food"] is None
    assert b.plain_text == ["25 g boter"]
    assert any("25 g boter" in w and "403" in w for w in b.warnings)


async def test_short_parser_reply_keeps_every_line_as_plain_text():
    m = FakeMealie(foods=["boter"], units=[("gram", "g")])
    real_post = m.post

    async def post(path, json=None, params=None):
        res = await real_post(path, json, params)
        return res[:1] if path == "/api/parser/ingredients" else res

    m.post = post
    b = await build_ingredients(m, [group(None, "25 g boter", "200 g bloem")])
    assert [i["note"] for i in b.ingredients] == ["25 g boter", "200 g bloem"]
    assert b.plain_text == ["25 g boter", "200 g bloem"]
    assert any("parsing failed" in w for w in b.warnings)
