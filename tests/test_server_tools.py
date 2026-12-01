import importlib
import sys

import pytest

DELETE_TOOLS = {"delete_recipe", "delete_shopping_items", "delete_meal_plan_entry"}


def load_server(monkeypatch, tmp_path, **extra):
    env = {
        "MEALIE_URL": "http://mealie.test:9000",
        "MEALIE_API_TOKEN": "token",
        "PUBLIC_URL": "https://mcp.test",
        "MCP_LOGIN_PASSWORD": "a-long-enough-password",
        "MCP_DATA_DIR": str(tmp_path),
        **extra,
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("MCP_ENABLE_DELETE_TOOLS", raising=False) if "MCP_ENABLE_DELETE_TOOLS" not in extra else None
    monkeypatch.chdir(tmp_path)  # keep a developer's .env out of it
    sys.modules.pop("mealie_mcp.server", None)
    return importlib.import_module("mealie_mcp.server")


async def tool_names(server):
    return {t.name for t in await server.mcp.list_tools()}


async def test_delete_tools_hidden_by_default(monkeypatch, tmp_path):
    server = load_server(monkeypatch, tmp_path)
    names = await tool_names(server)
    assert not (names & DELETE_TOOLS)
    assert {"create_recipe", "update_recipe", "parse_recipe_ingredients"} <= names


async def test_delete_tools_listed_when_enabled(monkeypatch, tmp_path):
    server = load_server(monkeypatch, tmp_path, MCP_ENABLE_DELETE_TOOLS="true")
    assert DELETE_TOOLS <= await tool_names(server)
