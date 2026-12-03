"""Structured recipe input for the recipe tools (also their MCP parameter schemas)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class IngredientItem(BaseModel):
    """One ingredient, already split into its parts."""

    food: str | None = Field(default=None, description=(
        'The plain food, as named in the user\'s Mealie food list, usually singular: "potato", "chicken thigh", '
        '"olive oil". No brackets, brands, varieties, shop names or preparation here; those go in `note`. '
        "Leave null only for a line that is not a food (it is then kept as plain text)."))
    quantity: float | None = Field(default=None, description='Amount as a number (0.5 for "½"); null for "to taste".')
    unit: str | None = Field(default=None, description='Unit: "g", "ml", "tbsp", "tsp", "clove", "pinch"...; null for "2 eggs".')
    note: str = Field(default="", description='Everything else: preparation, variety, local/shop name, brand ("waxy, vastkokend").')
    text: str | None = Field(default=None, description="The line as written in the recipe (kept as the original text).")
    key: str | None = Field(default=None, description="Short unique id for this line, used by steps' `uses`.")


class IngredientGroup(BaseModel):
    title: str | None = Field(default=None, description='Heading for this group, e.g. "Voor de saus". None for no heading.')
    items: list[IngredientItem]


class Step(BaseModel):
    text: str
    title: str | None = Field(default=None, description="Optional section heading shown above this step.")
    uses: list[str] = Field(default_factory=list, description="Keys of the ingredient lines this step uses.")


class Note(BaseModel):
    title: str = ""
    text: str
