"""Local ASGI profiling on seeded twiggy_verify. No prompts, SQL or credentials logged."""

import asyncio
import json
import logging
import math
import sys
import time
from collections import Counter
from uuid import uuid4

import httpx
from sqlalchemy import event

from app.core import tracing
from app.core.config import settings
from app.database.db import engine
from app.main import app


def summary(values):
    warm = sorted(values[1:])
    return [
        round(x, 2)
        for x in [values[0], warm[math.ceil(0.5 * len(warm)) - 1], warm[math.ceil(0.95 * len(warm)) - 1]]
    ]


async def main():
    if (
        settings.database_url.get_secret_value()
        != "postgresql+psycopg://postgres@127.0.0.1:55432/twiggy_verify"
    ):
        raise SystemExit("Use isolated twiggy_verify on loopback")
    logging.getLogger("twiggy").setLevel(logging.ERROR)
    elapsed = []
    runs = []
    # Capture only allowlisted timing fields in this benchmark process.
    tracing.enqueue = runs.extend
    settings.langsmith_tracing = True
    from pydantic import SecretStr

    settings.langsmith_api_key = SecretStr("local-benchmark")

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def before(conn, cursor, stmt, params, ctx, many):
        ctx.started = time.perf_counter()

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def after(conn, cursor, stmt, params, ctx, many):
        elapsed.append((time.perf_counter() - ctx.started) * 1000)

    events = {}

    async def measured(scope, receive, send):
        async def capture(message):
            if message["type"] == "http.response.body" and message.get("body", b"").startswith(
                b"data: "
            ):
                e = json.loads(message["body"][6:])
                for key in ("progress", "tool", "choice", "message"):
                    if key in e:
                        events.setdefault(key, round((time.perf_counter() - start) * 1000, 1))
            await send(message)

        await app(scope, receive, capture)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=measured, client=(str(uuid4()), 1)),
        base_url="http://test/api/",
    ) as client:
        token = (
            await client.post("eval/token", json={"diet": "veg", "city": "Bengaluru"})
        ).raise_for_status()
        client.headers["Authorization"] = "Bearer " + token.json()["token"]
        (await client.post("cart/add", json={"dish_id": "D0001", "quantity": 1})).raise_for_status()
        print("first / warm p50 / p95 ms, queries per request, SQL p50 ms")
        for path in (
            "restaurants?city=Bengaluru&page=1",
            "restaurants/R001/menu?city=Bengaluru&page=1",
            "cart",
            "profile",
            "search?city=Bengaluru&q=dosa",
        ):
            times, counts, sql = [], [], []
            for _ in range(21):
                elapsed.clear()
                start = time.perf_counter()
                (await client.get(path)).raise_for_status()
                times.append((time.perf_counter() - start) * 1000)
                counts.append(len(elapsed))
                sql.append(sum(elapsed))
            print(path, summary(times), dict(Counter(counts)), summary(sql)[1], flush=True)
        for n, prompt in enumerate(
            (
                "Hi",
                "I am hungry",
                "I want dosa",
                "Something under 200",
                "Make it two",
                "Change it to something less spicy",
                "Mujhe 250 ke andar kuch spicy chahiye",
                "i want done",
            )
        ):
            events.clear()
            runs.clear()
            start = time.perf_counter()
            result = (await client.post("agent/chat", json={"text": prompt})).raise_for_status()
            msg = json.loads(result.text.strip().split("data: ")[-1])["message"]
            print(
                n + 1,
                msg["kind"],
                msg["provider"],
                events,
                "ms total",
                round((time.perf_counter() - start) * 1000, 1),
                [
                    (run["name"], round(run["extra"]["metadata"]["latency_ms"], 1))
                    for run in runs
                    if run["run_type"] in ("llm", "tool")
                ],
                flush=True,
            )
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None)
