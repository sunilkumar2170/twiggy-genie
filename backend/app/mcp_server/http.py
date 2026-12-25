"""A stateless SDK request owns its registry. Never reuse a principal across clients."""

from fastapi import Depends, Response
from mcp.server.transport_security import TransportSecuritySettings

from app.api.dependencies.auth import current
from app.core.config import settings
from app.mcp_server.tools import registry


class ToolResponse(Response):
    def __init__(self, uid):
        super().__init__()
        self.uid = uid

    async def __call__(self, scope, receive, send):
        security = None
        if settings.mcp_public_host:
            security = TransportSecuritySettings(
                allowed_hosts=[settings.mcp_public_host],
                allowed_origins=[settings.frontend_url, "https://" + settings.mcp_public_host],
            )
        transport = registry(self.uid).streamable_http_app(
            stateless_http=True, transport_security=security, max_request_body_size=65536
        )
        async with transport.router.lifespan_context(transport):
            await transport(scope, receive, send)


async def mcp(uid=Depends(current, scope="function")):
    # The dependency transaction must commit before any tool opens its own session.
    return ToolResponse(uid)
