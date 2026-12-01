import uuid

from mealie_mcp.ingredients import build_ingredients
from mealie_mcp.mealie import MealieError
from mealie_mcp.models import IngredientGroup, IngredientItem
from tests.fakes import FakeMealie


def it(food=None, quantity=None, unit=None, note="", key=None, text=None):
    return IngredientItem(food=food, quantity=quantity, unit=unit, note=note, key=key, text=text)


def group(title, *items):
    return IngredientGroup(title=title, items=list(items))


async def test_known_food_and_unit_are_linked_by_id():
    m = FakeMealie(foods=["olive oil"], units=[("tablespoon", "tbsp")])
    b = await build_ingredients(m, [group(None, it("olive oil", 2, "tbsp"))])
    ing = b.ingredients[0]
    assert ing["quantity"] == 2
    assert ing["unit"]["id"] == "unit-tablespoon"
    assert ing["food"]["id"] == "food-olive oil"
    assert b.new_foods == [] and b.new_units == []
    assert m.posts_to("/api/foods") == [] and m.posts_to("/api/parser/ingredients") == []


async def test_plural_food_matches_existing_singular_and_is_reported():
    m = FakeMealie(foods=["potato", "tomato", "cherry"])
    b = await build_ingredients(m, [group(None, it("potatoes", 1), it("Tomatoes", 2), it("cherries", 3))])
    assert [i["food"]["id"] for i in b.ingredients] == ["food-potato", "food-tomato", "food-cherry"]
    assert b.new_foods == []
    assert b.food_matches[0] == {"given": "potatoes", "mealie": "potato", "new": False}


async def test_food_matches_on_plural_name_and_aliases():
    m = FakeMealie(foods=[{"name": "leaf", "pluralName": "leaves"}, {"name": "spring onion", "aliases": ["scallion"]}])
    b = await build_ingredients(m, [group(None, it("leaves", 4), it("scallions", 2))])
    assert [i["food"]["id"] for i in b.ingredients] == ["food-leaf", "food-spring onion"]


async def test_unknown_food_is_created_once_across_groups():
    m = FakeMealie(units=[("gram", "g")])
    b = await build_ingredients(m, [group("For the dough", it("butter", 25, "g")), group("For the sauce", it("butter", 25, "g"))])
    assert len(m.posts_to("/api/foods")) == 1
    assert b.ingredients[0]["food"]["id"] == b.ingredients[1]["food"]["id"] is not None
    assert b.new_foods == ["butter"]
    assert b.food_matches[0] == {"given": "butter", "mealie": "butter", "new": True}


async def test_brackets_and_commas_never_reach_a_food_name():
    m = FakeMealie(foods=["potato"], units=[("gram", "g"), ("kilogram", "kg")])
    b = await build_ingredients(m, [group(None,
        it("chicken thighs (kippendijfilet)", 800, "g", note="boneless"),
        it("potato, waxy (vastkokend)", 1, "kg"),
    )])
    chicken, potato = b.ingredients
    assert chicken["food"]["name"] == "chicken thighs"
    assert chicken["note"] == "boneless, kippendijfilet"
    assert potato["food"]["id"] == "food-potato"
    assert potato["note"] == "waxy (vastkokend)"
    assert b.new_foods == ["chicken thighs"]
    assert all("(" not in body["name"] and "," not in body["name"] for body in m.posts_to("/api/foods"))


async def test_unit_matches_plural_and_unknown_unit_is_created():
    m = FakeMealie(foods=["garlic", "parsley"], units=[{"name": "clove", "pluralName": "cloves"}])
    b = await build_ingredients(m, [group(None, it("garlic", 2, "cloves"), it("parsley", 1, "bunch"))])
    assert b.ingredients[0]["unit"]["id"] == "unit-clove"
    assert b.new_units == ["bunch"]


async def test_line_without_food_is_plain_text():
    m = FakeMealie()
    b = await build_ingredients(m, [group(None, it(text="a little love"))])
    ing = b.ingredients[0]
    assert ing["note"] == "a little love"
    assert ing["quantity"] is None and ing["food"] is None and ing["unit"] is None
    assert b.plain_text == ["a little love"]


async def test_food_without_quantity_is_linked_with_zero():
    m = FakeMealie(foods=["salt"])
    b = await build_ingredients(m, [group(None, it("salt", note="to taste"))])
    assert b.ingredients[0]["quantity"] == 0 and b.ingredients[0]["food"]["id"] == "food-salt"


async def test_original_text_kept_or_composed():
    m = FakeMealie(foods=["butter"], units=[("gram", "g")])
    b = await build_ingredients(m, [group(None, it("butter", 25, "g", note="cold", text="25 g cold butter"),
                                          it("butter", 0.5, "g", note="soft"))])
    assert b.ingredients[0]["originalText"] == "25 g cold butter"
    assert b.ingredients[1]["originalText"] == "0.5 g butter, soft"


async def test_failed_food_create_keeps_line_as_plain_text_with_warning():
    m = FakeMealie(foods=["flour"], units=[("gram", "g")])
    real_post = m.post

    async def post(path, json=None, params=None):
        if path == "/api/foods":
            raise MealieError("Mealie POST /api/foods -> 403: forbidden")
        return await real_post(path, json, params)

    m.post = post
    b = await build_ingredients(m, [group(None, it("flour", 200, "g"), it("butter", 25, "g"))])
    assert b.ingredients[0]["food"]["id"] == "food-flour"
    assert b.ingredients[1]["note"] == "25 g butter" and b.ingredients[1]["food"] is None
    assert b.plain_text == ["25 g butter"]
    assert any("25 g butter" in w and "403" in w for w in b.warnings)


async def test_group_title_on_first_item_only():
    m = FakeMealie()
    b = await build_ingredients(m, [group("For the dough", it("a", 1), it("b", 2)), group("For the sauce", it("c", 3))])
    assert [i["title"] for i in b.ingredients] == ["For the dough", "", "For the sauce"]


async def test_keys_map_to_reference_ids():
    m = FakeMealie()
    b = await build_ingredients(m, [group(None, it("butter", 1, key="butter"), it("sugar", 2))])
    assert b.key_to_ref["butter"] == b.ingredients[0]["referenceId"]
    for ing in b.ingredients:
        assert uuid.UUID(ing["referenceId"]).version == 4
    assert len(b.key_to_ref) == 1


async def test_exact_duplicates_merge_within_group():
    m = FakeMealie(foods=["butter"], units=[("tablespoon", "tbsp")])
    b = await build_ingredients(m, [group("Sauce", it("butter", 1, "tbsp", key="a"), it("butter", 2, "tbsp", key="b"))])
    assert len(b.ingredients) == 1
    assert b.ingredients[0]["quantity"] == 3
    assert b.key_to_ref["a"] == b.key_to_ref["b"] == b.ingredients[0]["referenceId"]


async def test_duplicates_not_merged_across_groups_or_different_notes():
    m = FakeMealie(foods=["butter", "onion"], units=[("gram", "g")])
    b = await build_ingredients(m, [group("Dough", it("butter", 25, "g")), group("Sauce", it("butter", 25, "g"))])
    assert len(b.ingredients) == 2
    b = await build_ingredients(m, [group(None, it("onion", 1, note="chopped"), it("onion", 1))])
    assert len(b.ingredients) == 2


async def test_plain_text_lines_never_merge():
    m = FakeMealie()
    b = await build_ingredients(m, [group(None, it(text="love"), it(text="love"))])
    assert len(b.ingredients) == 2
