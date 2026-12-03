# Claude Phone Connector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the fork's recipe tools save fully parsed Mealie recipes,
with ingredient headings, step-to-ingredient links, notes and tags. Then ship
it to the owner's Unraid as a Claude custom connector.

**Architecture:** The new logic lives in two modules that `server.py` calls:
`ingredients.py` (parse, link, create foods and units, merge) and `recipes.py`
(the create, update and parse flows, plus tags). Both depend only on a
`MealieClient`-shaped object, so tests use an in-memory fake. A live test runs
against a throwaway Mealie nightly container. The login code (`auth.py`) is
not touched.

**Tech Stack:** Python 3.12, `mcp==2.2.0` (MCPServer), httpx, pydantic 2,
pytest with pytest-asyncio, and Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-01-claude-phone-connector-design.md`

## Global Constraints

- The parser is Mealie's own: `POST /api/parser/ingredients` with
  `{"parser": "nlp", "ingredients": [...]}`. One call per recipe.
- Unknown foods and units are created (`POST /api/foods`, `POST /api/units`),
  and every tool result that changes ingredients lists them in `new_foods` and
  `new_units`.
- Nothing is lost. A line with no parsed food, or any parser failure, is
  stored as a plain-text line: `note` = the original text, with `quantity`,
  `unit` and `food` all `None`.
- Headings go in the ingredient `title` field. Step links go in
  `recipeInstructions[].ingredientReferences[].referenceId`, which points at
  the ingredient's `referenceId`.
- Exact duplicates are merged only within one heading, and only when the
  food id, the unit id (or both none) and the note are all the same.
  Quantities are summed.
- `auth.py` stays unchanged. `MCP_ALLOWED_REDIRECT_URIS` is set to
  `https://claude.ai/api/mcp/auth_callback,https://claude.com/api/mcp/auth_callback`
  in the deploy `.env`.
- Delete tools are off unless `MCP_ENABLE_DELETE_TOOLS=true` (my call; it
  replaces "switch them off in the app", which needs no app setting to
  exist).
- Container data lives on the mounted `./data` path. The host port is
  `MCP_HOST_PORT` (default 8000), `MEALIE_URL=http://<unraid-ip>:<mealie-port>`, and the public URL is
  `https://mealie-mcp.example.com`.
- Dependencies are pinned to the versions verified in the 2026-12-01 build:
  mcp==2.2.0, httpx==0.29.0, uvicorn==0.55.0, pydantic==2.14.4,
  pydantic-settings==2.16.3, python-multipart==0.0.34.
- Commits use `michael@platypus-solutions.nl`. Push the branch after every
  task.

## Review Focus

1. **Two lines that create the same new food** (e.g. "boter" under two
   headings). The food must be created once, both lines must link to it, and
   `new_foods` must list it once. The test goes in Task 1.
2. **A step referencing an unknown key** (a typo by Claude). The step must
   still be saved, with the bad key left out and named in `warnings`, and the
   call must not fail. The test goes in Task 2.
3. **Replacing ingredients on an existing recipe without passing steps.** The
   old step links point at ingredients that no longer exist. The steps keep
   their text, their links are cleared, and a warning says so. The test goes
   in Task 3.
4. **The parser endpoint failing** (Mealie down mid-call, or a 500). The
   recipe must still save with plain-text lines, and the warning must say
   parsing failed. The test goes in Task 1.
5. **Tags that differ only in case from existing ones** ("Pasta" vs "pasta").
   They must reuse the existing tag, not create a duplicate. The test goes in
   Task 2.

---

### Task 1: Ingredient pipeline

**Files:**
- Create: `mealie_mcp/models.py`, `mealie_mcp/ingredients.py`
- Create: `tests/__init__.py`, `tests/fakes.py`, `tests/test_ingredients.py`
- Modify: `pyproject.toml`. Pin the dependencies (Global Constraints). Add
  `[project.optional-dependencies] dev = ["pytest==8.*", "pytest-asyncio==0.*"]`
  and `[tool.pytest.ini_options] asyncio_mode = "auto"`, with `testpaths =
  ["tests"]`.

Dev setup, done once: `python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'`.
`.venv/` goes into `.gitignore`.

**Interfaces:**
- Produces, in `models.py` (pydantic `BaseModel`s, also used as tool
  parameters):
  - `IngredientItem(text: str, key: str | None = None)`
  - `IngredientGroup(title: str | None = None, items: list[IngredientItem])`
  - `Step(text: str, title: str | None = None, uses: list[str] = [])`
  - `Note(title: str = "", text: str)`
- Produces, in `ingredients.py`:
  - `@dataclass IngredientBuild`, with these fields:
    - `ingredients: list[dict]`, Mealie `RecipeIngredient` payloads
    - `key_to_ref: dict[str, str]`
    - `new_foods: list[str]`
    - `new_units: list[str]`
    - `plain_text: list[str]`
    - `warnings: list[str]`
  - `async def build_ingredients(client, groups: list[IngredientGroup]) -> IngredientBuild`
  - `async def link_parsed(client, lines: list[str], cache: FoodUnitCache) -> tuple[list[dict], list[str]]`.
    It returns the payloads without title or referenceId, plus warnings.
    Task 3 reuses it.
  - `class FoodUnitCache`. It loads `GET /api/foods?perPage=-1` and
    `GET /api/units?perPage=-1` lazily, once. It has
    `async get_or_create_food(name) -> (dict, created: bool)` and
    `async get_or_create_unit(name) -> (dict, created: bool)`. Matching is
    case-insensitive on `name`, `pluralName` and `abbreviation` (units).
- Produces, in `tests/fakes.py`: `FakeMealie`, with async `get`, `post`,
  `patch` and `put`, the same as `MealieClient`. It holds `foods`, `units`,
  `tags` and `recipes` in memory, plus a `parser` callable that maps a line
  to a parsed-ingredient dict, and it records every call in `calls`.
  Setting `fail_parser = True` makes the parser path raise `MealieError`.

The parser's response, as seen on Mealie nightly:
`[{"input": str, "confidence": {...}, "ingredient": {"quantity": float, "unit": {"id": str|None, "name": str, ...}|None, "food": {"id": str|None, "name": str, ...}|None, "note": str}}]`.
An `id` of `None` means Mealie has no matching food or unit.

- [ ] **Step 1: Write the failing tests** in `tests/test_ingredients.py`:
  - `test_known_food_and_unit_are_linked_by_id`: "2 el olijfolie" with seeded
    food olijfolie and unit eetlepel. The payload has `quantity == 2`, both
    ids match, and `new_foods == []`.
  - `test_unknown_food_is_created_once_across_groups`: groups "Voor het deeg"
    and "Voor de saus" each have "25 g boter", and no boter is seeded. There
    is exactly one `POST /api/foods` call, both payloads have the same food
    id, and `new_foods == ["boter"]`.
  - `test_unknown_unit_is_created`: "2 bosjes peterselie", with no unit
    bosje. `new_units == ["bosjes"]` (the parser's name, as given).
  - `test_line_without_food_is_plain_text`: the parser returns `food: None`.
    The payload has `note == text`, `quantity is None`, `food is None` and
    `unit is None`. The text is in `plain_text`.
  - `test_parser_failure_saves_all_lines_as_plain_text`: with
    `fail_parser = True`, every line is plain text, `warnings` has one entry
    containing "parsing failed", and no food or unit is created.
  - `test_group_title_on_first_item_only`: the first item of each group has
    `title == group.title`, and every other item has `title == ""`.
  - `test_keys_map_to_reference_ids`: items with keys get a
    `key_to_ref[key]` equal to their payload `referenceId`, which is a UUID4
    string, and items without keys get one too.
  - `test_exact_duplicates_merge_within_group`: two items, "1 el boter" and
    "2 el boter", under one heading, with keys a and b. The result is one
    payload with `quantity == 3`, and `key_to_ref["a"] == key_to_ref["b"]`.
  - `test_duplicates_not_merged_across_groups_or_different_notes`: "25 g
    boter" under two headings stays two lines. "1 ui, gesnipperd" and "1 ui"
    under one heading stay two lines.

- [ ] **Step 2: Run them to verify they fail**
  Run: `.venv/bin/pytest tests/test_ingredients.py -v`
  Expected: FAIL (ImportError: `mealie_mcp.ingredients`).

- [ ] **Step 3: Implement `models.py`, `FoodUnitCache`, `link_parsed` and `build_ingredients`**
  - Flatten the groups in order, then make one parser call for all lines.
  - On `MealieError` from the parser, add the warning "Ingredient parsing
    failed; saved as plain text: <error>" and make every line plain text.
  - Payloads: `{"title", "quantity", "unit", "food", "note", "originalText": line, "referenceId": str(uuid4()), "display": ""}`.
    Mealie computes `display`.
  - Merge after linking, in one pass per heading.

- [ ] **Step 4: Run the tests to verify they pass**
  Run: `.venv/bin/pytest -v`
  Expected: all PASS.

- [ ] **Step 5: Commit and push**
  `git add pyproject.toml .gitignore mealie_mcp/models.py mealie_mcp/ingredients.py tests/`
  `git commit -m "feat: parse and link recipe ingredients through Mealie's parser"`, then `git push`.

### Task 2: Create flow with steps, notes, tags and readable output

**Files:**
- Create: `mealie_mcp/recipes.py`, `tests/test_recipes_create.py`
- Modify: `mealie_mcp/mealie.py` (`recipe_full`), `mealie_mcp/server.py`
  (`create_recipe`, `get_recipe` and `import_recipe_from_url` use the new
  output), `mealie_mcp/config.py` (`mealie_public_url: AnyHttpUrl | None = None`,
  the public Mealie base used for links)

**Interfaces:**
- Consumes: Task 1's `build_ingredients`, `IngredientBuild`,
  `IngredientGroup`, `Step` and `Note`.
- Produces, in `recipes.py`:
  - `def build_steps(steps: list[Step], key_to_ref: dict[str, str]) -> tuple[list[dict], list[str]]`.
    It returns the payloads `{"text", "title": title or "", "ingredientReferences": [{"referenceId"}]}`
    plus warnings for unknown keys.
  - `async def resolve_tags(client, names: list[str]) -> tuple[list[dict], list[str]]`.
    It returns the tag payloads `{"id", "name", "slug"}` and the names it
    created. Existing tags come from `GET /api/organizers/tags?perPage=-1`
    and are matched case-insensitively on `name`; new ones come from
    `POST /api/organizers/tags {"name"}`.
  - `async def create_recipe_flow(client, *, name, ingredient_groups, steps, description="", servings=None, prep_time=None, cook_time=None, total_time=None, source_url=None, notes=None, tags=None, public_base=None) -> dict`.
    It does `POST /api/recipes {"name"}`, then one `PATCH`, then returns
    `recipe_full(...)` with these keys added:
    - `new_foods`, `new_units`, `new_tags`, `plain_text`, `warnings`;
    - `url`, when `public_base` is set:
      `{public_base}/g/{groupSlug}/r/{slug}`, with `groupSlug` from
      `GET /api/users/self`, cached.
- Produces, in `mealie.py`, a new `recipe_full` output shape:
  - `ingredients: list[{"key": referenceId, "section": title or None, "text": display or note}]`
  - `instructions: list[{"n": int, "section": title or None, "text": str, "uses": [referenceId, ...]}]`

  The other fields stay as they are.

The `create_recipe` tool's parameters mirror `create_recipe_flow`:
`ingredient_groups: list[IngredientGroup]`, `steps: list[Step]`,
`notes: list[Note] = []` and `tags: list[str] = []`. Its docstring is the
model's whole manual, so it must say five things:
- one food per ingredient line, written "amount unit food, note" ("25 g
  boter, koud");
- group lines under headings per component;
- give each item a short `key` and list a step's keys in `uses`;
- the result's `new_foods` and `new_units` are always reported to the user;
- `url` is a link to share.

- [ ] **Step 1: Write the failing tests** in `tests/test_recipes_create.py`:
  - `test_create_sends_one_patch_with_everything`: the `PATCH` body has
    `recipeIngredient`, `recipeInstructions`, `notes`, `tags`,
    `recipeServings`, `prepTime`, `performTime` (= cook_time), `totalTime`,
    `orgURL` and `description`.
  - `test_steps_link_to_their_ingredients`: the step with
    `uses=["boter-deeg", "bloem"]` has `ingredientReferences` equal to
    those two `referenceId`s.
  - `test_unknown_step_key_is_dropped_with_warning`:
    `uses=["botter"]` saves the step with `ingredientReferences == []`, and
    `warnings` contains "botter".
  - `test_tags_reuse_existing_case_insensitively`: "Pasta" with an existing
    tag "pasta" makes no `POST` to tags, and `new_tags == []`.
  - `test_new_tag_created`: "Weeknight" with no existing tag gives
    `new_tags == ["Weeknight"]`.
  - `test_result_reports_new_foods_and_url`: with `public_base` set to
    `"https://cooking.example"` and `groupSlug` set to `"home"`, the result
    has `url == "https://cooking.example/g/home/r/<slug>"`, and `new_foods`
    is passed through.
  - `test_recipe_full_shape`: a recipe with a title on the first ingredient
    and a step linking two refs gives `ingredients[0]["section"] == "Voor het deeg"`,
    `ingredients[1]["section"] is None`, and
    `instructions[0]["uses"] == [ref1, ref2]`.

- [ ] **Step 2: Run them to verify they fail**
  Run: `.venv/bin/pytest tests/test_recipes_create.py -v`
  Expected: FAIL (ImportError: `mealie_mcp.recipes`).

- [ ] **Step 3: Implement `build_steps`, `resolve_tags`, `create_recipe_flow`, the new `recipe_full`, the config field, and the `create_recipe` tool wiring**

- [ ] **Step 4: Run all tests**
  Run: `.venv/bin/pytest -v`
  Expected: all PASS.

- [ ] **Step 5: Commit and push**
  `git commit -m "feat: create parsed recipes with headings, step links, notes and tags"`, then `git push`.

### Task 3: Update and parse-in-place flows

**Files:**
- Modify: `mealie_mcp/recipes.py`, `mealie_mcp/server.py` (`update_recipe`
  and the new `parse_recipe_ingredients` tool)
- Create: `tests/test_recipes_update.py`

**Interfaces:**
- Consumes: `build_ingredients`, `link_parsed`, `FoodUnitCache`,
  `build_steps`, `resolve_tags`, `recipe_full`.
- Produces, in `recipes.py`:
  - `async def update_recipe_flow(client, slug, *, name=None, description=None, ingredient_groups=None, steps=None, servings=None, prep_time=None, cook_time=None, total_time=None, rating=None, notes=None, tags=None, public_base=None) -> dict`.
    Only the given fields go in the `PATCH`. The result has the same extra
    keys as the create flow.
  - `async def parse_existing_flow(client, slug, public_base=None) -> dict`.
    The result has the same extra keys, plus `parsed_count: int`.

Rules:
- **Ingredients without steps:** when `ingredient_groups` is given and
  `steps` is not, the existing steps are re-sent with
  `ingredientReferences: []`. A warning says "Step ingredient links were
  cleared because the ingredient list was replaced; pass steps to relink."
- **Steps without ingredients:** when `steps` is given and `ingredient_groups`
  is not, `key_to_ref` comes from the recipe's current ingredients. Each
  `referenceId` maps to itself, so `uses` can name the `key`s that
  `get_recipe` shows.
- **Parse in place:** a line counts as unparsed when it has no `food`, no
  `unit` and a non-empty `note`. Only those lines go through `link_parsed`.
  Each keeps its `title` and `referenceId`, so step links survive. Parsed
  lines are untouched. With no unparsed lines there is no `PATCH`, and the
  result has `parsed_count == 0`.

- [ ] **Step 1: Write the failing tests** in `tests/test_recipes_update.py`:
  - `test_update_only_patches_given_fields`: with `rating=4` only, the
    `PATCH` body is exactly `{"rating": 4}`.
  - `test_replacing_ingredients_without_steps_clears_links_with_warning`
  - `test_steps_alone_can_use_existing_reference_ids`
  - `test_parse_existing_keeps_title_and_reference_id`: an unparsed line
    with title "Voor de saus" and refId R becomes linked to a food and
    keeps title "Voor de saus" and refId R.
  - `test_parse_existing_leaves_parsed_lines_alone`
  - `test_parse_existing_noop_when_nothing_unparsed`: there is no `PATCH`,
    and `parsed_count == 0`.

- [ ] **Step 2: Run them to verify they fail**
  Run: `.venv/bin/pytest tests/test_recipes_update.py -v`
  Expected: FAIL (`update_recipe_flow` is not defined).

- [ ] **Step 3: Implement both flows and wire `update_recipe` and `parse_recipe_ingredients` in `server.py`**
  The `parse_recipe_ingredients` docstring says to report `new_foods` and
  `new_units` to the user.

- [ ] **Step 4: Run all tests**
  Run: `.venv/bin/pytest -v`
  Expected: all PASS.

- [ ] **Step 5: Commit and push**
  `git commit -m "feat: update recipes and parse existing ingredient lines in place"`, then `git push`.

### Task 4: Delete-tools switch

**Files:**
- Modify: `mealie_mcp/config.py` (`mcp_enable_delete_tools: bool = False`),
  `mealie_mcp/server.py`, `.env.example`, `README.md` (the Tools table and
  the new env vars)
- Create: `tests/test_server_tools.py`

**Interfaces:**
- Produces: `delete_recipe`, `delete_shopping_items` and
  `delete_meal_plan_entry` are registered only when
  `settings.mcp_enable_delete_tools` is true.

- [ ] **Step 1: Write the failing test** `test_delete_tools_hidden_by_default`.
  Set the minimum env (`MEALIE_URL`, `MEALIE_API_TOKEN`, `PUBLIC_URL`, a
  12+ char `MCP_LOGIN_PASSWORD`, `MCP_DATA_DIR=tmp_path`) with
  `monkeypatch`, then import `mealie_mcp.server` fresh with
  `importlib.reload`. The listed tool names must not contain any of the
  three delete tools. With `MCP_ENABLE_DELETE_TOOLS=true`, all three are
  listed.
- [ ] **Step 2: Run it to verify it fails**
  Run: `.venv/bin/pytest tests/test_server_tools.py -v`
  Expected: FAIL (the delete tools are present).
- [ ] **Step 3: Implement it.** Register the three tools with
  `mcp.add_tool` (or the decorator) inside `if settings.mcp_enable_delete_tools:`.
  Document `MCP_ENABLE_DELETE_TOOLS` and `MEALIE_PUBLIC_URL` in
  `.env.example` and the README.
- [ ] **Step 4: Run all tests**
  Run: `.venv/bin/pytest -v`
  Expected: all PASS.
- [ ] **Step 5: Commit and push**
  `git commit -m "feat: hide delete tools unless MCP_ENABLE_DELETE_TOOLS is set"`, then `git push`.

### Task 5: Live check against a real Mealie nightly

**Files:**
- Create: `tests/live/compose.yml` (Mealie nightly on `127.0.0.1:9925` and
  the connector built from `../..` on `127.0.0.1:8001`),
  `tests/live/setup_mealie.py`, `tests/live/test_live.py` and
  `tests/live/README.md`

**Interfaces:**
- `setup_mealie.py` does the following, then prints `export` lines for
  `LIVE_MEALIE_URL`, `LIVE_ADMIN_TOKEN`, `LIVE_CLAUDE_TOKEN` and
  `LIVE_MCP_URL`:
  - logs in as `changeme@example.com` / `MyPassword`;
  - seeds `nl-NL` foods and units (`POST /api/groups/seeders/foods` and
    `.../units`);
  - creates the non-admin user `claude` with `canOrganize=true`;
  - makes an API token for that user.
- `test_live.py` skips unless `LIVE_MEALIE_URL` is set. The pipeline tests
  call `recipes.py` with a real `MealieClient` on the claude token. The e2e
  test drives the connector container over HTTP.

- [ ] **Step 1: Write the live tests**
  - `test_live_create_parsed_recipe`: a Dutch recipe with two headings,
    butter under each, and steps that use keys. Read it back with the
    admin token and check:
    - every line except "zout en peper" has a food id;
    - quantities are set;
    - both titles are present;
    - each step's `ingredientReferences` match its keys;
    - `new_foods` lists only foods that did not exist before.
  - `test_live_parse_existing`: create a recipe with plain-text lines through
    the API, run `parse_existing_flow`, and check that the foods are linked
    and the refIds are kept.
  - `test_live_oauth_and_tools_e2e`: the full flow from
    `/tmp/claude-1000/-home-michael-platypus/75cb3388-bc4d-499b-a861-4e78bf3b9b8b/scratchpad/flowtest.py` (a throwaway script; if it is gone, the list here is the spec), ported here:
    - the metadata advertises a registration endpoint, and `/mcp` without a
      token returns 401;
    - registration with an off-list callback is refused, and registration
      with both Claude callbacks works;
    - a wrong password is refused, and the right one returns a code;
    - the PKCE token exchange and the refresh both work;
    - `tools/list` does not contain the delete tools;
    - `create_recipe` through MCP returns `new_foods`.
- [ ] **Step 2: Run it**
  Run: `cd tests/live && docker compose up -d --build && eval "$(../../.venv/bin/python setup_mealie.py)" && cd ../.. && .venv/bin/pytest tests/live -v`
  Expected: all PASS.
- [ ] **Step 3: Look at it.** Open `http://localhost:9925`, log in, set the
  test recipe to 4 servings, and screenshot the page. Check two things: the
  headings show, and the step-linked ingredients under each step show the
  scaled amounts. Record the result in `tests/live/README.md`. If the
  amounts do not scale under the steps, tell the owner before going on.
- [ ] **Step 4: Tear down and commit**
  Run `docker compose down -v` in `tests/live`. Then
  `git commit -m "test: live checks against Mealie nightly and the OAuth flow"`
  and `git push`.

### Task 6: Deployment kit and skill section

**Files:**
- Create: `deploy/unraid/docker-compose.yml`, which builds from `../..`, maps
  port `${MCP_HOST_PORT:-8000}:8000`, mounts `./data:/data` and sets `restart: unless-stopped`
- Create: `deploy/unraid/.env.example`, filled with the owner's values from
  Global Constraints, a password placeholder, and
  `MEALIE_PUBLIC_URL=https://mealie.example.com`
- Create: `deploy/unraid/GUIDE.md`, the owner's step-by-step guide
- Create: `skill/save-to-mealie.md`, the section to paste into the owner's
  recipe-brainstorming skill

`GUIDE.md` covers these steps, in order, each with the exact clicks or
commands:
1. Take a Mealie backup (Admin → Backups → Create).
2. Create the Mealie user "Claude": not an admin, with "can organize" on,
   in the owner's household. Log in as that user and create an API token.
3. On Unraid, download the release tag's tarball to
   `/mnt/user/appdata/mealie-mcp`. Copy `.env.example` to `.env` and fill it
   in. The password comes from `openssl rand -base64 36`. Then run
   `docker compose up -d --build` and
   `curl -s localhost:8000/healthz` → `{"ok": true, "mealie": "reachable"}`.
   The build adds about 250 MB to Unraid's Docker image.
4. In Cloudflare, add a proxied DNS record `mealie-mcp`, the same kind as
   the Mealie record. Check that the WAF rules let Anthropic's IP range
   reach the new hostname.
5. In Nginx Proxy Manager, add a proxy host `mealie-mcp.example.com`
   → `http://<unraid-ip>:<connector-port>`, using the same SSL set-up as the Mealie host. In
   the Advanced field, put
   `proxy_buffering off; proxy_read_timeout 300s;`.
6. Check `https://mealie-mcp.example.com/healthz` from the phone.
7. In the Claude app, go to Settings → Connectors → Add custom connector,
   with URL `https://mealie-mcp.example.com/mcp` and the client ID and
   secret left empty. Enter the password on the login page. This must be
   done from an allowed country.
8. Troubleshooting: what the logs say (`docker compose logs -f`) for a
   refused callback, a 401 and a 403 from Mealie.

`skill/save-to-mealie.md` is written in the skill's own voice. It is a new
step after "Cook-ready check" that offers to save to Mealie, and it says to:
- use the `create_recipe` tool;
- write one food per line as "amount unit food, note" in metric;
- group lines under component headings, matching the recipe card;
- give each line a short key and list the keys each step uses;
- send the "why it works" lines as notes, and 2–4 tags;
- tell the cook which new foods and units were added, then share the `url`;
- for a recipe already saved, update it with `update_recipe` instead of
  creating a duplicate.

- [ ] **Step 1: Write the files.**
- [ ] **Step 2: Dry-run the kit locally.** Copy `deploy/unraid` to a scratch
  folder with a test `.env` that points at the Task 5 Mealie. Run
  `docker compose up -d --build`, then `curl localhost:8000/healthz`.
  Expected: `{"ok": true, "mealie": "reachable"}`. Then tear it down.
- [ ] **Step 3: Commit, push, and open a PR** from
  `feat/claude-phone-connector` into the fork's `main`. The owner merges it.
  After the merge, ask the owner before creating the tag `v0.2.0` on
  `main`; it is the one GUIDE.md downloads.

### Task 7: Owner deployment and phone test (with the owner)

No code. Walk the owner through `GUIDE.md` one step at a time and check each
result with them. Then test in the phone app:
- save two or three dishes from their Claude chats;
- open each in Mealie;
- check the headings, the parsed lines and servings scaling (in the list and
  under the steps);
- check that the new foods were reported.

Anything that breaks becomes a fix task on a new branch, run through the
same TDD steps.
