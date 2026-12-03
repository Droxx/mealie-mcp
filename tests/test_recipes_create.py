from mealie_mcp.mealie import recipe_full
from mealie_mcp.models import IngredientGroup, IngredientItem, Note, Step
from mealie_mcp.recipes import build_steps, create_recipe_flow, resolve_tags
from tests.fakes import FakeMealie


def groups():
    return [
        IngredientGroup(title="Voor het deeg", items=[
            IngredientItem(key="boter-deeg", food="boter", quantity=25, unit="g", note="koud", text="25 g boter, koud"),
            IngredientItem(key="bloem", food="bloem", quantity=200, unit="g", text="200 g bloem"),
        ]),
        IngredientGroup(title="Voor de saus", items=[
            IngredientItem(key="boter-saus", food="boter", quantity=25, unit="g", text="25 g boter")]),
    ]


def last_patch(m):
    return [body for (meth, _p, body) in m.calls if meth == "PATCH"][-1]


async def test_create_sends_one_patch_with_everything():
    m = FakeMealie(foods=["boter", "bloem"], units=[("gram", "g")])
    await create_recipe_flow(
        m, name="Taart", ingredient_groups=groups(), steps=[Step(text="Meng.", uses=["bloem"])],
        description="Lekker", servings=4, prep_time="10 min", cook_time="30 min", total_time="40 min",
        source_url="https://example.test/taart", notes=[Note(title="Waarom", text="Koude boter.")], tags=["Bakken"],
    )
    patches = [c for c in m.calls if c[0] == "PATCH"]
    assert len(patches) == 1
    body = patches[0][2]
    for k in ("recipeIngredient", "recipeInstructions", "notes", "tags", "recipeServings", "prepTime",
              "performTime", "totalTime", "orgURL", "description"):
        assert k in body, k
    assert body["performTime"] == "30 min"
    assert body["notes"] == [{"title": "Waarom", "text": "Koude boter."}]


async def test_steps_link_to_their_ingredients():
    m = FakeMealie(foods=["boter", "bloem"], units=[("gram", "g")])
    await create_recipe_flow(m, name="Taart", ingredient_groups=groups(),
                             steps=[Step(text="Wrijf de boter door de bloem.", uses=["boter-deeg", "bloem"])])
    body = last_patch(m)
    refs = {i["originalText"]: i["referenceId"] for i in body["recipeIngredient"]}
    step = body["recipeInstructions"][0]
    assert step["ingredientReferences"] == [{"referenceId": refs["25 g boter, koud"]}, {"referenceId": refs["200 g bloem"]}]


async def test_unknown_step_key_is_dropped_with_warning():
    steps, warnings = build_steps([Step(text="Smelt.", uses=["botter"])], {"boter": "r1"})
    assert steps == [{"text": "Smelt.", "title": "", "ingredientReferences": []}]
    assert any("botter" in w for w in warnings)


async def test_tags_reuse_existing_case_insensitively():
    m = FakeMealie(tags=["pasta"])
    tags, created = await resolve_tags(m, ["Pasta"])
    assert m.posts_to("/api/organizers/tags") == []
    assert created == []
    assert tags == [{"id": "tag-pasta", "name": "pasta", "slug": "pasta"}]


async def test_new_tag_created():
    m = FakeMealie()
    tags, created = await resolve_tags(m, ["Weeknight"])
    assert created == ["Weeknight"]
    assert tags[0]["name"] == "Weeknight" and tags[0]["id"]


async def test_result_reports_new_foods_and_url():
    m = FakeMealie(units=[("gram", "g")])
    out = await create_recipe_flow(m, name="Taart", ingredient_groups=groups(), steps=[],
                                   public_base="https://cooking.example")
    assert out["url"] == "https://cooking.example/g/home/r/taart"
    assert out["new_foods"] == ["boter", "bloem"]
    for k in ("new_units", "new_tags", "plain_text", "warnings"):
        assert out[k] == []


async def test_result_has_no_url_without_public_base():
    m = FakeMealie(foods=["boter", "bloem"], units=[("gram", "g")])
    out = await create_recipe_flow(m, name="Taart", ingredient_groups=groups(), steps=[])
    assert "url" not in out


def test_recipe_full_shape():
    r = {
        "id": "x", "slug": "s", "name": "n",
        "recipeIngredient": [
            {"title": "Voor het deeg", "display": "25 gram boter", "note": "", "referenceId": "ref1"},
            {"title": "", "display": "", "note": "snufje zout", "referenceId": "ref2"},
        ],
        "recipeInstructions": [
            {"title": "", "text": "Meng.", "ingredientReferences": [{"referenceId": "ref1"}, {"referenceId": "ref2"}]},
        ],
    }
    out = recipe_full(r)
    assert out["ingredients"][0] == {"key": "ref1", "section": "Voor het deeg", "text": "25 gram boter"}
    assert out["ingredients"][1] == {"key": "ref2", "section": None, "text": "snufje zout"}
    assert out["instructions"][0] == {"n": 1, "section": None, "text": "Meng.", "uses": ["ref1", "ref2"]}


async def test_failed_patch_removes_stub_and_says_so():
    import pytest
    from mealie_mcp.mealie import MealieError
    m = FakeMealie(foods=["boter", "bloem"], units=[("gram", "g")])

    async def patch(path, json=None):
        raise MealieError("Mealie PATCH -> 422: bad")

    m.patch = patch
    with pytest.raises(MealieError) as e:
        await create_recipe_flow(m, name="Taart", ingredient_groups=groups(), steps=[])
    assert "taart" not in m.recipes
    assert "422" in str(e.value) and "removed" in str(e.value)


async def test_url_lookup_failure_still_returns_saved_recipe():
    from mealie_mcp.mealie import MealieError
    m = FakeMealie(foods=["boter", "bloem"], units=[("gram", "g")])
    real_get = m.get

    async def get(path, params=None):
        if path == "/api/users/self":
            raise MealieError("Mealie GET /api/users/self -> 500")
        return await real_get(path, params)

    m.get = get
    out = await create_recipe_flow(m, name="Taart", ingredient_groups=groups(), steps=[],
                                   public_base="https://cooking.example")
    assert out["slug"] == "taart" and "url" not in out


async def test_create_sets_categories_reusing_existing():
    m = FakeMealie(foods=["boter", "bloem"], units=[("gram", "g")], categories=["dinner"])
    out = await create_recipe_flow(m, name="Taart", ingredient_groups=groups(), steps=[],
                                   categories=["Dinner", "Baking"])
    assert last_patch(m)["recipeCategory"] == [
        {"id": "cat-dinner", "name": "dinner", "slug": "dinner"},
        {"id": "cat-new-1", "name": "Baking", "slug": "baking"},
    ]
    assert out["new_categories"] == ["Baking"]
