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
recipe with `create_recipe`, **once**. Mealie stores every ingredient as amount,
unit and food so it can scale servings, so split each ingredient yourself:

- **`food`:** the plain food, as the cook's Mealie names it, usually singular:
  "chicken thigh", "potato", "ginger", "olive oil". It never contains brackets,
  brands, varieties, local or shop names, or preparation.
- **`note`:** everything else, such as "boneless, kippendijfilet", "waxy,
  vastkokend", "fresh, grated" or "Ratu Culinar".
- **`quantity`** is a number (0.5 for ½) and **`unit`** is "g", "ml", "tbsp",
  "tsp", "clove" and so on. Leave the unit empty for "2 eggs", and the quantity
  empty for "to taste".
- **`text`:** the line as written on the recipe card.
- **One food per item:** "salt and pepper" is two items. Use metric, and give
  "to taste" lines a starting amount, as in the recipe.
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
- **Language:** name foods in the language of the cook's Mealie food list, so they match existing foods instead of creating new ones. If
  unsure, check a recipe with `get_recipe` first.
- **Tags:** 2–4 short ones (cuisine, main ingredient, occasion).
- **Categories:** pick from the cook's existing categories where they fit
  (`list_tags_and_categories`); only add a new one when nothing fits.
- **Also send:** servings, and prep, cook and total time.

After saving:
- Tell the cook which **new foods and units** were added to Mealie (`new_foods`,
  `new_units`), and any new tags or categories. Say "none" if there were none.
- If `food_matches` linked a food to an existing one with a different name
  (for example "chicken thighs" → "chicken thigh"), mention it briefly.
- Mention any `plain_text` lines that were stored without a food link.
- Share the `url`.

For a recipe that is already in Mealie (a v2 after a debrief, or a fix), use
`update_recipe` on its slug instead of creating a duplicate. If something in
the saved result looks wrong, fix it with `update_recipe` as well; never save
the recipe a second time. Send `ingredient_groups` and `steps` together, so the
step links stay right.
