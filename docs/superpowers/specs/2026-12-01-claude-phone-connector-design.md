# Mealie connector for the Claude phone app: design

Date: 2026-12-01. Repo: Droxx/mealie-mcp, a fork of retr083/mealie-mcp at
`5d97372`.

## Intent

The owner develops recipes with Claude, mostly in the phone app, using a
recipe skill they built ("recipe-brainstorming"). They keep their recipes in
Mealie on Unraid and love that Mealie parses ingredients into amount, unit and
food, so it can scale servings. Claude should be able to save a finished recipe
into Mealie straight from the chat, fully parsed and scalable, and read what is
already there.

## Goals, non-goals, anti-goals

- Goal: a custom connector in the Claude app (phone first) that creates, reads
  and searches Mealie recipes.
- Goal: saved recipes are fully parsed. Ingredients are linked to the owner's
  Mealie foods and units so servings scaling works.
- Goal: ingredients keep the skill's per-component grouping as Mealie
  ingredient headings ("Voor de saus"). Each step is linked to the
  ingredients it uses, so Mealie shows the scaled amounts under the step.
- Non-goal: changing or forking Mealie itself.
- Anti-goal: a public endpoint that lets anyone read or change the recipes.
- Anti-goal: Claude deleting recipes. Editing the owner's recipes is fine
  (owner, 2026-12-01).
- Anti-goal: lines that silently lose text. Anything the parser cannot handle
  stays as a plain-text line.

## Approaches

Connector:
- **A. Fork retr083/mealie-mcp (picked).** It was built for Claude custom
  connectors, with its own OAuth server, dynamic client registration and a
  one-password login page. It is about 40 KB of Python and was read in full.
  The fork adds parsing and structure to the recipe tools and leaves the login
  code alone.
- B. LouisTrinczek/mealie-oauth-mcp logs in with the Mealie account itself.
  It describes itself as early-stage and has no other users.
- C. Our own server gives full control, but we would own the OAuth code.
- Dropped: rldiao/mealie-mcp-server (no login) and kanylbullen/mealie-mcp
  (needs an external OIDC provider).

Parsing:
- **Mealie's own parser (picked).** `POST /api/parser/ingredients` with the
  `nlp` parser is what Mealie's Parse button uses. With Dutch seed data it
  matched units and foods well on a test (eetlepel, gram, theelepel,
  olijfolie, kipfilet, komijn).
- Claude splits each ingredient itself, and the connector matches names. This
  is better on odd lines, but we would own the matching and the results would
  differ from the Parse button. Revisit only if testing shows the parser is
  not good enough.

Duplicates (owner's call): **keep both lines under headings**. Butter used for
the dough and for the sauce stays two lines, under "Voor het deeg" and "Voor
de saus", and each step links to its own line. Exact duplicates within one
heading (same food and same unit) are merged into one line with the summed
amount. That last rule is my call.

## Decisions

Code (the fork):
- `create_recipe` takes ingredients grouped under optional headings, steps
  with references to the ingredients each one uses, notes (title and text) and
  tags. Each ingredient is one free-text line, as Claude writes it.
- The connector parses all lines in one parser call and links matched units
  and foods by id. It creates missing foods and units in Mealie, as the Parse
  dialog offers, and reports what it created in the tool result. Claude always
  tells the owner which new foods and units it added (owner's call). The skill
  keeps lines clean, one food per line, so new foods are real foods. A line the
  parser cannot place (no food found, or an error) is stored as a plain-text
  line. If the parser call fails, the recipe is still saved, with plain-text
  lines.
- Headings use the ingredient `title` field. Steps link ingredients through
  `ingredientReferences` → ingredient `referenceId`. Both were verified on
  Mealie nightly (2026-12-01): they are stored and read back.
- Tags are matched by name and created when missing.
- `update_recipe` uses the same ingredient and step handling, on any recipe,
  the owner's included (owner's call: they will also use Claude to clean up
  their Mealie). Only the fields passed change. Ingredients and steps replace
  the whole list when given, and are parsed and linked like a new recipe.
- New tool `parse_recipe_ingredients(slug)` (my call, for cleanup sessions):
  it runs an existing recipe's plain-text ingredient lines through the same
  pipeline in place. Lines that are already parsed are kept as they are.
- Mealie keeps no recipe history, so the owner takes a Mealie backup before
  a cleanup session.
- The login code (`auth.py`) is unchanged.
- Tests: unit tests for the ingredient pipeline with a mocked Mealie, plus a
  live check against a throwaway Mealie nightly container.

Deployment:
- Who does what: the owner does every step on Unraid, in Nginx Proxy Manager,
  in Cloudflare, in Mealie (the Claude user, its token, the backup) and in the
  Claude app, following exact steps we write. This laptop has no SSH access to
  Unraid. We write and test the code and push it to the fork.
- Unraid, Docker Compose at `/mnt/user/appdata/mealie-mcp`, built on Unraid
  from the fork's release tag, using the tag's source tarball (my call: no
  registry needed, and the code that runs is the tagged code). `./data` (tokens, a few KB) is mounted, so nothing is
  written inside the container. Host port: a free one, set as `MCP_HOST_PORT`.
- `MEALIE_URL=http://<unraid-ip>:<mealie-port>`, Mealie's address on the home network.
- Public hostname `mealie-mcp.example.com`: a Cloudflare DNS record
  (proxied), then a Nginx Proxy Manager proxy host to `<unraid-ip>:<connector-port>`.
  The connector URL in Claude is `https://mealie-mcp.example.com/mcp`.
- Cloudflare: any WAF rules on the zone must let Anthropic's servers
  (`160.79.104.0/21`) reach the new hostname, and let the owner's phone reach
  the login page, which opens in the phone's browser.
- `MCP_ALLOWED_REDIRECT_URIS` is set to the claude.ai and claude.com callbacks
  only.
- `MCP_LOGIN_PASSWORD` is a long random string, 40 or more characters. The
  login lockout trusts a spoofable header (upstream issue #2), so the password
  length is the real protection.
- The Mealie API token belongs to a dedicated non-admin Mealie user ("Claude")
  in the owner's household. The `mealie_get` tool can read any `/api/` GET the
  token can reach, including admin endpoints with an admin token (verified).
  That user gets "can organize" (tested: enough to edit any household recipe
  and to create foods, units and tags). If testing hits a 403, we widen it
  then. Admin stays off.
- The three delete tools are off unless `MCP_ENABLE_DELETE_TOOLS=true`
  (refined while planning: this needs no per-tool setting in the app).
- Tool results include a link to the recipe on the public Mealie
  (`MEALIE_PUBLIC_URL=https://mealie.example.com`), so it opens
  straight from the phone (my call, while planning).
- A Mealie backup is taken before the first write test.

Skill:
- The owner edits their own skill in claude.ai. We supply a short "Save to
  Mealie" section to paste in. It offers to save after the cook-ready check,
  and it covers:
  - one clean ingredient per line ("25 g boter, koud");
  - component groups as headings;
  - which ingredients each step uses;
  - the "why it works" lines as notes;
  - a few tags.

## Verified on the laptop (2026-12-01)

Upstream `5d97372` was run against a throwaway Mealie nightly, with these
results:
- The OAuth metadata advertises a registration endpoint.
- An unauthenticated `/mcp` returns 401, and off-list callbacks are refused.
- Registration with both Claude callbacks, login, the PKCE token exchange and
  token refresh work.
- `create_recipe` and `search_recipes` work.
- The parser API, headings and step references behave as described above.

## Open, to check during the build

- Whether Mealie's recipe page shows the step-linked ingredients with scaled
  amounts. Confirm in the test Mealie UI and on the owner's Mealie.
- Settled 2026-12-01 on Mealie nightly: a non-admin user needs **"can
  organize"** to create foods, units and tags; without it they get 403. With
  it, admin endpoints still return 403. The parser and recipe create/edit work
  without extra permissions. Any household member, this user included, can
  edit the owner's recipes, which is what the owner wants.

## Left to the builder

The tool parameter shapes and the exact tool descriptions, the test layout,
and the order of the work.

## Change, 2026-12-01: Claude splits ingredients (owner's call)

Use on the phone showed Mealie's nlp parser folding brackets and comma parts
into food names ("chicken thighs (kippendijfilet)", "potato, waxy (vastkokend)",
"turkey carcass, from a roast"). That created stray foods on every recipe, and
the re-saves left orphans. The owner picked approach A:

- Claude sends each ingredient as `quantity`, `unit`, `food` and `note`, plus
  the line as written (`text`). Mealie's parser is no longer used on save.
- The connector matches `food` against Mealie's foods on name, plural name and
  aliases, case-insensitively, with simple singular/plural variants
  (potatoes ↔ potato). It matches `unit` on name, plural, abbreviation and
  aliases. Only a genuinely missing food or unit is created.
- Safety net: a food or unit name containing brackets, a comma or a semicolon
  is cut at that point; the rest moves to the note. Such a name is never
  created whole.
- A line without `food` is stored as a plain-text line (its `text`).
- Results include `food_matches` (given name → Mealie food, new or existing),
  so the owner can see each link.
- `parse_recipe_ingredients(slug, items)` works the same way. Claude reads the
  recipe, splits the plain-text lines itself and sends them by `key`
  (the line's `referenceId`). Those lines are replaced in place, keeping
  heading and step links.
