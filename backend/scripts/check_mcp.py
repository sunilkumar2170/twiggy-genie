"""Live SDK smoke test, loopback by default. Creates and cancels a simulated order."""

import asyncio
import os
from uuid import uuid4

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

BASE = os.getenv("MCP_PROBE_ORIGIN", "http://127.0.0.1:8100").rstrip("/")
if not BASE.startswith("https://") and BASE != "http://127.0.0.1:8100":
    raise ValueError("Use HTTPS outside the local test service")


async def main():
    async with httpx2.AsyncClient(base_url=BASE, timeout=20) as http:
        assert (await http.post("/mcp", json={})).status_code == 401
        assert (
            await http.post("/mcp", json={}, headers={"Authorization": "Bearer invalid"})
        ).status_code == 401
        result = await http.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        )
        assert result.status_code == 200 and list(result.json()) == ["token"]
        http.headers["Authorization"] = "Bearer " + result.json()["token"]
        async with (
            streamable_http_client(BASE + "/mcp", http_client=http) as streams,
            ClientSession(*streams, read_timeout_seconds=20) as session,
        ):
            await session.initialize()
            tools = (await session.list_tools()).tools
            assert len(tools) == 8 and all(
                t.input_schema and t.output_schema and t.description for t in tools
            )
            invalid = await session.call_tool("place_order", {"data": {"confirm": True}})
            assert invalid.is_error and invalid.structured_content["error"]["status"] == 422
            print("initialize, list, schema validation OK")

            async def tool(name, **kwargs):
                response = await session.call_tool(name, kwargs)
                assert not response.is_error and response.structured_content is not None, name
                print(name, "OK")
                return response.structured_content

            found = await tool("search_restaurants", filters={"is_open": True, "max_price": 500})
            menu = await tool(
                "get_menu", restaurant_id=found["items"][0]["id"], filters={"max_price": 500}
            )
            dish = menu["items"][0]
            assert dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]
            await tool("add_to_cart", data={"dish_id": dish["id"], "quantity": 1})
            assert (await tool("view_cart"))["total"] == dish["price"]
            quote = await tool("preview_order", data={"budget": 500})
            assert quote["total"] == dish["price"] and "address" not in quote
            order = await tool(
                "place_order",
                data={
                    "confirmation_id": quote["confirmation_id"],
                    "idempotency_key": str(uuid4()),
                    "confirm": True,
                },
            )
            assert (await tool("track_order", order_id=order["id"]))["status"] == "PLACED"
            assert (await tool("cancel_order", order_id=order["id"]))["status"] == "CANCELLED"


if __name__ == "__main__":
    asyncio.run(main())
