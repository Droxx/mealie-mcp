"""Structured recipe input for the recipe tools (also their MCP parameter schemas)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class IngredientItem(BaseModel):
    text: str = Field(description='One ingredient, one food: "amount unit food, note", e.g. "25 g boter, koud".')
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
