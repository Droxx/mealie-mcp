"""Live checks against a real Mealie nightly and the connector container.

Skipped unless LIVE_MEALIE_URL is set; see tests/live/README.md.
"""

import base64
import hashlib
import json
import os
import secrets
import uuid
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from mealie_mcp.mealie import MealieClient
from mealie_mcp.models import IngredientGroup, IngredientItem, Note, Step
from mealie_mcp.recipes import create_recipe_flow, parse_existing_flow, update_recipe_flow

pytestmark = pytest.mark.skipif(not os.environ.get("LIVE_MEALIE_URL"), reason="LIVE_MEALIE_URL not set")

CB = "https://claude.ai/api/mcp/auth_callback"
PUBLIC = "https://mealie-mcp.example.test"


@pytest.fixture
async def admin():
    c = MealieClient(os.environ["LIVE_MEALIE_URL"], os.environ["LIVE_ADMIN_TOKEN"])
    yield c
    await c.aclose()


@pytest.fixture
async def claude():
    c = MealieClient(os.environ["LIVE_MEALIE_URL"], os.environ["LIVE_CLAUDE_TOKEN"])
    yield c
    await c.aclose()


def item(key, text):
    return IngredientItem(key=key, text=text)


async def food_names(client) -> set[str]:
    return {f["name"].lower() for f in (await client.get("/api/foods", {"perPage": -1}))["items"]}


async def test_live_create_parsed_recipe(admin, claude):
    before = await food_names(admin)
    name = f"Live uientaart {uuid.uuid4().hex[:6]}"
    out = await create_recipe_flow(
        claude, name=name, servings=4,
        ingredient_groups=[
            IngredientGroup(title="Voor het deeg", items=[
                item("deeg-boter", "100 g boter, koud"), item("bloem", "200 g bloem"), item("zout", "1 tl zout")]),
            IngredientGroup(title="Voor de vulling", items=[
                item("vul-boter", "25 g boter"), item("ui", "2 uien, in ringen"), item("tijm", "1 el verse tijm")]),
        ],
        steps=[
            Step(text="Wrijf de boter met het zout door de bloem.", uses=["deeg-boter", "bloem", "zout"]),
            Step(text="Fruit de uien zacht in de boter met de tijm.", uses=["vul-boter", "ui", "tijm"]),
        ],
        notes=[Note(title="Waarom het werkt", text="Koude boter geeft een bros deeg.")],
        tags=["Live test"],
        public_base="http://localhost:9925",
    )
    r = await admin.get(f"/api/recipes/{out['slug']}")
    ings = r["recipeIngredient"]
    assert len(ings) == 6
    assert all(i["food"] and i["food"]["id"] for i in ings), [i["originalText"] for i in ings if not i["food"]]
    assert all(i["quantity"] for i in ings)
    assert [i["title"] for i in ings if i["title"]] == ["Voor het deeg", "Voor de vulling"]
    ref = {i["originalText"]: i["referenceId"] for i in ings}
    steps = r["recipeInstructions"]
    assert [x["referenceId"] for x in steps[0]["ingredientReferences"]] == [
        ref["100 g boter, koud"], ref["200 g bloem"], ref["1 tl zout"]]
    assert [x["referenceId"] for x in steps[1]["ingredientReferences"]] == [
        ref["25 g boter"], ref["2 uien, in ringen"], ref["1 el verse tijm"]]
    assert r["notes"][0]["text"] == "Koude boter geeft een bros deeg."
    assert [t["name"] for t in r["tags"]] == ["Live test"]
    assert all(f.lower() not in before for f in out["new_foods"])
    assert set(f.lower() for f in out["new_foods"]) == (await food_names(admin)) - before
    assert out["url"].startswith("http://localhost:9925/g/") and out["url"].endswith(f"/r/{out['slug']}")
    print("\nnew foods:", out["new_foods"], "| new units:", out["new_units"], "| url:", out["url"])


async def test_live_parse_existing(admin, claude):
    slug = await admin.post("/api/recipes", {"name": f"Live ongeparst {uuid.uuid4().hex[:6]}"})
    refs = [str(uuid.uuid4()), str(uuid.uuid4())]
    await admin.patch(f"/api/recipes/{slug}", {
        "recipeIngredient": [
            {"title": "Saus", "note": "2 el olijfolie", "referenceId": refs[0], "quantity": None, "unit": None, "food": None},
            {"title": "", "note": "500 gram kipfilet, in blokjes", "referenceId": refs[1], "quantity": None, "unit": None, "food": None},
        ],
        "recipeInstructions": [{"text": "Bak.", "ingredientReferences": [{"referenceId": refs[1]}]}],
    })
    out = await parse_existing_flow(claude, slug)
    assert out["parsed_count"] == 2
    r = await admin.get(f"/api/recipes/{slug}")
    ings = r["recipeIngredient"]
    assert [i["referenceId"] for i in ings] == refs
    assert ings[0]["title"] == "Saus"
    assert ings[0]["food"]["name"] == "olijfolie" and ings[0]["unit"]["name"] == "eetlepel"
    assert ings[1]["quantity"] == 500 and ings[1]["food"]["name"] == "kipfilet"
    assert r["recipeInstructions"][0]["ingredientReferences"][0]["referenceId"] == refs[1]


async def test_live_oauth_and_tools_e2e():
    base = os.environ["LIVE_MCP_URL"]
    async with httpx.AsyncClient(base_url=base, timeout=60, follow_redirects=False) as c:
        meta = (await c.get("/.well-known/oauth-authorization-server")).json()
        assert meta["registration_endpoint"] == f"{PUBLIC}/register"
        r = await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                         headers={"Accept": "application/json, text/event-stream"})
        assert r.status_code == 401

        reg = {"token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"],
               "response_types": ["code"]}
        r = await c.post("/register", json={**reg, "client_name": "Evil",
                                            "redirect_uris": ["https://agent.meta.ai/api/hatch/oauth/callback"]})
        assert r.status_code == 400
        r = await c.post("/register", json={**reg, "client_name": "Claude",
                                            "redirect_uris": [CB, "https://claude.com/api/mcp/auth_callback"]})
        assert r.status_code == 201
        cid = r.json()["client_id"]

        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        r = await c.get("/authorize?" + urlencode({
            "response_type": "code", "client_id": cid, "redirect_uri": CB, "state": "xyz",
            "code_challenge": challenge, "code_challenge_method": "S256", "scope": "mealie",
            "resource": f"{PUBLIC}/mcp"}))
        assert r.status_code == 302
        state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]

        r = await c.post("/login", data={"state": state, "password": "wrong-password-123"})
        assert "Wrong password" in r.text
        r = await c.post("/login", data={"state": state, "password": os.environ["LIVE_MCP_PASSWORD"]})
        assert r.status_code == 302 and r.headers["location"].startswith(CB)
        code = parse_qs(urlsplit(r.headers["location"]).query)["code"][0]

        r = await c.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": CB,
                                         "client_id": cid, "code_verifier": verifier, "resource": f"{PUBLIC}/mcp"})
        assert r.status_code == 200
        tok = r.json()
        r = await c.post("/token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                         "client_id": cid})
        assert r.status_code == 200
        h = {"Authorization": f"Bearer {r.json()['access_token']}", "Accept": "application/json, text/event-stream"}

        async def rpc(n, method, params=None):
            r = await c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": n, "method": method, "params": params or {}})
            assert r.status_code == 200, r.text
            return r.json()["result"]

        await rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "live-test", "version": "0"}})
        names = {t["name"] for t in (await rpc(2, "tools/list"))["tools"]}
        assert not names & {"delete_recipe", "delete_shopping_items", "delete_meal_plan_entry"}
        assert {"create_recipe", "update_recipe", "parse_recipe_ingredients"} <= names

        res = await rpc(3, "tools/call", {"name": "create_recipe", "arguments": {
            "name": f"Live via MCP {uuid.uuid4().hex[:6]}",
            "ingredient_groups": [{"title": None, "items": [{"key": "s", "text": "1 tl saffraandraadjes"}]}],
            "steps": [{"text": "Week de saffraan.", "uses": ["s"]}],
        }})
        assert not res.get("isError"), res
        data = res.get("structuredContent") or json.loads(res["content"][0]["text"])
        assert "new_foods" in data and data["instructions"][0]["uses"] == [data["ingredients"][0]["key"]]


async def test_live_update_categories_on_existing_recipe(admin, claude):
    slug = await admin.post("/api/recipes", {"name": f"Live categories {uuid.uuid4().hex[:6]}"})
    cat = await admin.post("/api/organizers/categories", {"name": f"Dinner {uuid.uuid4().hex[:4]}"})
    await admin.patch(f"/api/recipes/{slug}", {"recipeCategory": [{"id": cat["id"], "name": cat["name"], "slug": cat["slug"]}]})
    new_name = f"Baking {uuid.uuid4().hex[:4]}"
    out = await update_recipe_flow(claude, slug, categories=[cat["name"].upper(), new_name])
    r = await admin.get(f"/api/recipes/{slug}")
    assert [c["name"] for c in r["recipeCategory"]] == [cat["name"], new_name]
    assert out["new_categories"] == [new_name]
    assert sorted(out["categories"]) == sorted([cat["name"], new_name])
