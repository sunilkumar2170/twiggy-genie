import pytest
from pydantic import SecretStr

from app.core import tracing
from app.core.config import settings


def test_redaction(monkeypatch):
    sent = []
    monkeypatch.setattr(settings, "langsmith_tracing", True)
    monkeypatch.setattr(settings, "langsmith_api_key", SecretStr("unit"))

    monkeypatch.setattr(tracing, "enqueue", sent.extend)
    with tracing.span("agent"):
        with pytest.raises(RuntimeError), tracing.span("gemini") as stats:
            stats.update(address="private", allowed=True, input_tokens=7)
            raise RuntimeError("private")
    assert "private" not in str(sent)
    assert sent[1]["error"] == "operation_failed" and sent[1]["inputs"] == sent[1]["outputs"] == {}
    assert sent[1]["parent_run_id"] == sent[0]["id"]
    assert sent[1]["extra"]["metadata"]["input_tokens"] == 7


async def test_graph_uses_sdk(monkeypatch):
    from mcp.server.mcpserver import MCPServer

    from app.agent import discovery

    server = MCPServer("Test")

    @server.tool(structured_output=True)
    async def search_restaurants(filters: dict) -> dict[str, object]:
        return {"requested": filters}

    async def fake_parse(state):
        return {"filters": {"max_price": 300}}

    monkeypatch.setattr(discovery, "parse", fake_parse)
    result = await discovery.discover(server, "private")
    assert result["requested"] == {"max_price": 300, "is_open": True}


async def test_agent_without_model(monkeypatch):
    from uuid import uuid4

    from mcp.server.mcpserver import MCPServer

    from app.api.routes import agent

    monkeypatch.setattr(settings, "gemini_enabled", False)
    monkeypatch.setattr(settings, "gemini_api_key", SecretStr(""))
    server = MCPServer("Test")
    monkeypatch.setattr(agent, "registry", lambda uid: server)

    @server.tool(structured_output=True)
    async def search_restaurants(filters: dict) -> dict[str, object]:
        return {"requested": filters}

    response = await agent.agent(agent.Prompt(text="quick veg dosa under 250 without peanuts"), uuid4())
    filters = response["requested"]
    assert filters["dish_name"] == "dosa" and filters["max_price"] == 250
    assert filters["diet"] == "veg" and "peanut" in filters["allergens"]
    assert filters["sort"] == "eta" and filters["is_open"]


async def test_registry():
    from uuid import uuid4

    from app.mcp_server.tools import registry

    server = registry(uuid4())
    assert {tool.name for tool in await server.list_tools()} == set(
        "search_restaurants get_menu add_to_cart view_cart preview_order place_order track_order cancel_order".split()
    )
