# Live tests

Run against a throwaway Mealie nightly plus the connector built from this repo.
The unit tests skip these unless `LIVE_MEALIE_URL` is set.

```bash
cd tests/live
docker compose up -d mealie
../../.venv/bin/python setup_mealie.py > /tmp/live.env   # seeds nl-NL foods/units, user "claude" (can organize), tokens
set -a; . <(sed 's/^export //' /tmp/live.env); set +a
docker compose up -d --build mcp                         # needs LIVE_CLAUDE_TOKEN from the step above
cd ../.. && .venv/bin/pytest tests/live -v -s
cd tests/live && docker compose down -v
```

## Visual check, 2026-12-01 (Mealie nightly)

The recipe from `test_live_create_parsed_recipe` was made public and opened at
`/g/home/r/<slug>`.

- **Recipe page:** both ingredient headings ("Voor het deeg", "Voor de
  vulling") show, each line has its food in bold, and the notes and the tag show.
- **Cook Mode** (`?cook=true`): each step shows its own linked ingredients
  under its heading, with **scaled amounts**. At 4 → 5 servings, 100 g boter
  became 125 g, 25 g boter became 31¼ g, and 2 uien became 2½.
- **Normal recipe view:** the steps show text only. The linked ingredients
  appear in Cook Mode.
- **Parser note:** "1 el verse tijm" became the new food "verse tijm". Words
  like "vers" belong after the comma ("1 el tijm, vers"). The skill text says
  so.
