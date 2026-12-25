"""In-process SDK registry. Bind to one verified principal, never a global user."""

from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.types import CallToolResult, TextContent
from pydantic import Field

from app.api.dependencies.auth import profile
from app.core.tracing import span
from app.database.db import Session
from app.repositories.catalogue import Filters, catalogue
from app.schemas.requests import Add, CartChange, Place, Preview, Restrictions
from app.schemas.responses import Cart, Dish, Order, Page, Quote, Restaurant
from app.services import commerce


class ToolCart(Cart):
    address: None = Field(None, exclude=True)


class ToolQuote(Quote):
    address: None = Field(None, exclude=True)


class ToolOrder(Order):
    address: None = Field(None, exclude=True)


class ProtectedServer(MCPServer):
    async def call_tool(self, name, arguments, context=None):
        with span(name) as stats:
            result = await self._execute(name, arguments, context)
            if isinstance(result, CallToolResult) and result.is_error:
                stats["failure"] = "tool"
                stats["status_code"] = (result.structured_content or {}).get("error", {}).get("status")
            return result

    async def _execute(self, name, arguments, context):
        try:
            return await super().call_tool(name, arguments, context)
        except Exception as exc:
            error = exc
            while error.__cause__ and not isinstance(error, HTTPException):
                error = error.__cause__
            status, message = 503, "Tool unavailable. Check the current state before retrying."
            if isinstance(error, HTTPException):
                status, message = error.status_code, error.detail
            elif isinstance(exc, ToolError) and not isinstance(exc, UnexpectedToolError):
                status, message = 422, "Invalid tool or arguments"
            return CallToolResult(
                is_error=True,
                structured_content={"error": {"status": status, "message": message}},
                content=[TextContent(type="text", text=message)],
            )


def registry(uid: UUID):
    server = ProtectedServer("Twiggy Genie", log_level=None)

    @server.tool(structured_output=True)
    async def search_restaurants(filters: Filters) -> Page[Restaurant]:
        """Find restaurants in the caller's city with dishes matching profile and requested filters. Prices in INR."""
        async with Session() as db:
            return await catalogue(
                db, await profile(db, uid), filters, group=True, search=bool(filters.q)
            )

    @server.tool(structured_output=True)
    async def get_menu(
        restaurant_id: Annotated[str, Field(pattern=r"^R\d{3}$")], filters: Filters
    ) -> Page[Dish]:
        """List matching menu items with current price, diet, allergens and estimated delivery minutes."""
        async with Session() as db:
            return await catalogue(
                db, await profile(db, uid), filters, rid=restaurant_id, search=bool(filters.q)
            )

    async def invoke(service, *args):
        async with Session.begin() as db:
            value = jsonable_encoder(await service(db, uid, *args))
            value.pop("address", None)
            return value

    @server.tool(structured_output=True)
    async def add_to_cart(data: Add | CartChange, restrictions: Restrictions | None = None) -> ToolCart:
        """Add dish_id and quantity, or set, replace, remove, clear, reorder or restrict this user's basket atomically."""
        return await invoke(commerce.change_cart, data, restrictions)

    @server.tool(structured_output=True)
    async def view_cart() -> ToolCart:
        """Return the caller's basket, item IDs, totals, budget flags and ETA."""
        return await invoke(commerce.view_cart)

    @server.tool(structured_output=True)
    async def preview_order(data: Preview) -> ToolQuote:
        """Validate this basket and issue a short-lived preview. Show the quote and request human confirmation."""
        return await invoke(commerce.preview_order, data)

    @server.tool(structured_output=True)
    async def place_order(data: Place) -> ToolOrder:
        """Submit a previously displayed quote only on explicit approval. Reuse the same idempotency key for retries."""
        return await invoke(commerce.place_order, data)

    @server.tool(structured_output=True)
    async def track_order(order_id: UUID) -> ToolOrder:
        """Read one of the caller's orders and its actual status history."""
        return await invoke(commerce.track_order, order_id)

    @server.tool(structured_output=True)
    async def cancel_order(order_id: UUID) -> ToolOrder:
        """Cancel the caller's order only before preparation has started."""
        return await invoke(commerce.cancel_order, order_id)

    return server


async def call(server, name: str, arguments: dict):
    return await server.call_tool(name, arguments)
