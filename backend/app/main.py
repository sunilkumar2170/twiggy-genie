import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteError

from app.api.routes import agent, auth, catalogue, groups, orders
from app.core.config import settings
from app.core.tracing import span
from app.database.db import Session, engine
from app.mcp_server.http import mcp
from app.middleware.throttle import throttle
from app.simulator.worker import run

logger = logging.getLogger("twiggy")
logger.setLevel(logging.INFO)
logger.propagate = False
handler = logging.StreamHandler()


class Formatter(logging.Formatter):
    def format(self, record):
        return json.dumps(
            dict(
                level=record.levelname,
                env=settings.app_env,
                event=record.getMessage(),
                **getattr(record, "fields", {}),
            )
        )


handler.setFormatter(Formatter())
logger.addHandler(handler)
logging.getLogger("uvicorn.access").disabled = True


@asynccontextmanager
async def lifespan(app):
    worker = asyncio.create_task(run())
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
        await engine.dispose()


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_api_route(
    "/mcp",
    mcp,
    methods=["GET", "POST", "DELETE"],
    dependencies=[Depends(throttle)],
    include_in_schema=False,
)
for routes in (auth, catalogue, orders, agent, groups):
    app.include_router(routes.router, prefix=settings.api_prefix, dependencies=[Depends(throttle)])


def error(req, status, message):
    return JSONResponse(status_code=status, content={"detail": message, "request_id": req.state.cid})


@app.exception_handler(StarletteError)
async def known(req, exc):
    return error(req, exc.status_code, exc.detail)


@app.exception_handler(RequestValidationError)
async def invalid(req, exc):
    fields = ", ".join(
        str(e["loc"][1])
        for e in exc.errors()[:4]
        if len(e["loc"]) > 1 and e["type"] != "extra_forbidden"
    )
    return error(req, 422, "Check your request" + (" (" + fields + ")" if fields else ""))


@app.middleware("http")
async def observe(req, call_next):
    start = time.perf_counter()
    req.state.cid = uuid4().hex
    try:
        response = await call_next(req)
    except SQLAlchemyError as exc:
        logger.error(
            "database_error",
            extra={
                "fields": {
                    "request_id": req.state.cid,
                    "error": type(exc).__name__,
                    "sqlstate": getattr(getattr(exc, "orig", None), "sqlstate", None),
                }
            },
        )
        response = error(req, 503, "Database temporarily unavailable")
    except Exception as exc:
        logger.error(type(exc).__name__, extra={"fields": {"request_id": req.state.cid}})
        response = error(req, 500, "Unexpected server error")
    response.headers["X-Request-ID"] = req.state.cid
    response.headers["Cache-Control"] = "no-store"
    logger.info(
        "request",
        extra={
            "fields": dict(
                request_id=req.state.cid,
                route=getattr(req.scope.get("route"), "path", "unknown"),
                status=response.status_code,
                ms=round(1000 * (time.perf_counter() - start), 2),
            )
        },
    )
    return response


class RequestTracing:
    """Keep the request span open through the final SSE body chunk."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith((settings.api_prefix + "/", "/mcp")):
            return await self.app(scope, receive, send)
        with span("http.request") as stats:
            area = scope["path"].removeprefix(settings.api_prefix).lstrip("/").partition("/")[0]
            if area in {"restaurants", "dishes", "search"}:
                area = "catalogue"
            stats["area"] = (
                area if area in {"agent", "cart", "orders", "mcp", "catalogue", "groups"} else "other"
            )

            async def observe_status(message):
                if message["type"] == "http.response.start":
                    stats["status_code"] = message["status"]
                    if message["status"] >= 500:
                        stats["failure"] = "internal"
                await send(message)

            await self.app(scope, receive, observe_status)


app.add_middleware(RequestTracing)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "storage": "cloud" if engine.url.host and engine.url.host.endswith(".supabase.com") else "local",
    }


@app.get("/health/db")
@app.get("/health/ready")
async def ready():
    async with Session() as db:
        if not await db.scalar(
            text(
                "SELECT to_regclass('twiggy.orders') IS NOT NULL AND to_regclass('twiggy.cart_rules') IS NOT NULL AND to_regclass('twiggy.group_rooms') IS NOT NULL AND EXISTS(SELECT FROM pg_extension WHERE extname='vector')"
            )
        ):
            raise HTTPException(503, "Database not ready")
    return {"status": "ok"}
