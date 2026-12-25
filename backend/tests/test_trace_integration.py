"""No outbound providers. Exercise the application and inspect the exact exporter inputs."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.agent import discovery
from app.core import tracing
from app.core.config import settings
from app.main import app
from app.mcp_server.tools import registry
from scripts import score


@pytest.fixture
def traced(monkeypatch):
    runs = []
    monkeypatch.setattr(settings, "langsmith_tracing", True)
    monkeypatch.setattr(settings, "langsmith_api_key", SecretStr("trace-test-key"))
    monkeypatch.setattr(settings, "gemini_enabled", False)
    monkeypatch.setattr(tracing, "enqueue", runs.extend)
    return runs


def test_threads_redaction_and_environment(traced, monkeypatch):
    sid = uuid4()
    for env in ("development", "development", "production"):
        monkeypatch.setattr(settings, "app_env", env)
        with tracing.span("http.request"):
            with tracing.span("agent") as stats:
                tracing.bind_thread(sid)
                stats.update(password="private", status_code="private", failure="private", hits=2)
                with tracing.span("private"):
                    pass
    assert "private" not in str(traced) and str(sid) not in str(traced)
    assert "trace-test-key" not in str(traced)
    assert all(not r["inputs"] and not r["outputs"] for r in traced)
    metadata = [r["extra"]["metadata"] for r in traced]
    assert len({m["thread_id"] for m in metadata[:6]}) == 1
    assert metadata[0]["thread_id"] != metadata[-1]["thread_id"]
    assert [metadata[i]["environment"] for i in (0, 6)] == ["local", "production"]
    assert len({r["trace_id"] for r in traced}) == 3


async def test_metering_and_fallback(traced, monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", SecretStr("fixture"))
    monkeypatch.setattr(settings, "gemini_enabled", True)
    monkeypatch.setattr(settings, "gemini_model", "gemini-3.1-flash-lite")
    monkeypatch.setattr(settings, "input_usd_per_million", None)
    monkeypatch.setattr(settings, "output_usd_per_million", None)
    monkeypatch.setattr(discovery, "cooldown", 0)
    monkeypatch.setattr(discovery, "reason", "")
    response = SimpleNamespace(
        usage_metadata=SimpleNamespace(prompt_token_count=100, total_token_count=120),
        text='{"dish_name":"dosa"}',
    )
    error = RuntimeError("sensitive trace error")
    error.code = 429
    generate = AsyncMock(side_effect=[response, error])
    monkeypatch.setattr(discovery, "generate", generate)
    for _ in range(3):
        await discovery.parse({"text": "dosa"})
    assert generate.await_count == 2
    assert [r["name"] for r in traced] == ["gemini", "gemini", "gemini.fallback", "gemini.fallback"]
    data = traced[0]["extra"]["metadata"]["usage_metadata"]
    assert data["total_tokens"] == 120 and data["total_cost"] == pytest.approx(0.000055)
    assert traced[1]["error"] and traced[1]["extra"]["metadata"]["status_code"] == 429
    assert "sensitive" not in str(traced) and "dosa" not in str(traced)


async def test_eval_trace_contains_graph_and_no_gold_labels(seeded, traced):
    case = {
        "id": 9,
        "profile": {"city": "Bengaluru", "diet": "veg", "allergens": []},
        "text": "find a dosa",
        "expect": {"secret_reference": True},
    }
    result = await score.run(case)
    assert result["pass"]
    assert traced[0]["name"] == "eval.intent"
    assert traced[0]["extra"]["metadata"]["passed"]
    assert all(r["extra"]["metadata"]["intent_id"] == 9 for r in traced)
    assert all(r["trace_id"] == traced[0]["id"] for r in traced)
    assert {"graph.context", "graph.recommend", "graph.persist", "semantic.search", "http.request"} <= {
        r["name"] for r in traced
    }
    assert {"search_restaurants", "get_menu"} <= {r["name"] for r in traced if r["run_type"] == "tool"}
    assert all(r["extra"]["metadata"]["latency_ms"] >= 0 for r in traced)
    assert all(s not in str(traced) for s in ("Bengaluru", "secret_reference", "dosa"))


async def test_direct_sdk_failure_trace(traced):
    result = await registry(uuid4()).call_tool("place_order", {"data": {"confirm": True}})
    assert result.is_error
    assert len(traced) == 1 and traced[0]["error"] and traced[0]["name"] == "place_order"
    assert traced[0]["extra"]["metadata"]["status_code"] == 422


async def test_export_failure_does_not_interrupt_ordering(seeded, monkeypatch):
    monkeypatch.setattr(settings, "langsmith_tracing", True)
    monkeypatch.setattr(settings, "langsmith_api_key", SecretStr("fixture"))
    attempts = []

    def offline():
        attempts.append(True)
        raise RuntimeError("provider offline")

    monkeypatch.setattr(tracing, "client", offline)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(str(uuid4()), 1)), base_url="http://test/api/"
    ) as client:
        token = await client.post("eval/token", json={"diet": "veg", "city": "Bengaluru"})
        client.headers["Authorization"] = "Bearer " + token.json()["token"]
        assert (
            await client.post("cart/add", json={"dish_id": "D0001", "quantity": 1})
        ).status_code == 200
        quote = (await client.post("orders/preview", json={})).json()
        result = await client.post(
            "orders/place",
            json={
                "confirmation_id": quote["confirmation_id"],
                "confirm": True,
                "idempotency_key": str(uuid4()),
            },
        )
        assert result.json()["status"] == "PLACED"
        assert len((await client.get("orders")).json()) == 1
    assert tracing.flush() and attempts


def test_bad_endpoint_and_queue_saturation(monkeypatch):
    monkeypatch.setattr(settings, "langsmith_tracing", True)
    monkeypatch.setattr(settings, "langsmith_api_key", SecretStr("fixture"))
    monkeypatch.setattr(tracing, "slots", SimpleNamespace(acquire=lambda wait: False))
    with tracing.span("agent"):
        pass
    monkeypatch.setattr(settings, "langsmith_endpoint", "https://example.invalid")
    assert not tracing.enabled()
