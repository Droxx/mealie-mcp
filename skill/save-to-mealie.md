# "Save to Mealie" section for the recipe-brainstorming skill

Where to put it: in claude.ai, open your recipe-brainstorming skill.
- Paste the section below, from "### 5b" down, right after step **5. Write the
  recipe**, before "### 6. Game plan".
- In step 5, change point 4 to:
  `4. **Cook-ready check.** Ask them to look it over before they shop, and offer to save it to Mealie (see 5b), or as a doc if Mealie isn't connected.`
- In step 7 (debrief), add at the end:
  `If v1 is in Mealie, save v2 over it with update_recipe (see 5b).`

---

### 5b. Save to Mealie

When the Mealie connector is available and the cook says yes, save the agreed
recipe with `create_recipe`. Mealie parses every line into amount, unit and food
so it can scale servings, so write for the parser, not for reading:

- **One food per line, as "amount unit food, note".** Examples: "25 g butter,
  cold", "1 tsp salt", "½ tsp black pepper, freshly ground".
  - Never "salt and pepper": make it two lines.
  - Descriptions go after the comma: "1 tbsp thyme, fresh", not "1 tbsp fresh
    thyme". Otherwise "fresh thyme" becomes its own food.
  - Use metric, and the amount the method actually uses. "To taste" lines get
    a starting amount, as in the recipe.
- **Headings per component**, the same groups as the recipe card ("For the
  dough", "For the sauce"). The same food may appear under two headings; don't
  merge those. Use one group without a title for a recipe with no components.
- **Link steps to ingredients.** Give every line a short `key` ("butter-dough",
  "onion"). For each step, list in `uses` the keys of the lines that step uses.
  Mealie's Cook Mode then shows the scaled amounts next to each step.
- **Steps** are the method steps, with their sensory cues and temperatures.
  Keep the numbers in the text too.
- **Notes:** the "why it works" lines, as one note titled "Why it works" (in
  the recipe's language), plus any make-ahead or advance-prep warning as its
  own note.
- **Language:** write ingredient lines in the language of the cook's Mealie
  food list, so they match existing foods instead of creating new ones. If
  unsure, check a recipe with `get_recipe` first.
- **Tags:** 2–4 short ones (cuisine, main ingredient, occasion).
- **Categories:** pick from the cook's existing categories where they fit
  (`list_tags_and_categories`); only add a new one when nothing fits.
- **Also send:** servings, and prep, cook and total time.

After saving:
- Tell the cook which **new foods and units** were added to Mealie (`new_foods`,
  `new_units`), and any new tags or categories. Say "none" if there were none.
- Mention any `plain_text` lines that couldn't be parsed.
- Share the `url`.

For a recipe that is already in Mealie (a v2 after a debrief, or a fix), use
`update_recipe` on its slug instead of creating a duplicate. Send
`ingredient_groups` and `steps` together, so the step links stay right.
