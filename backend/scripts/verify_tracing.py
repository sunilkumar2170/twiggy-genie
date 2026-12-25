"""Check actual AWS ingest responses for synthetic local chat or all official intents."""

import argparse
import asyncio
import json
import logging
import sys
from collections import Counter
from uuid import uuid4

import httpx

from app.core import tracing
from app.core.config import settings
from app.database.db import engine


async def conversation():
    from app.main import app

    logging.getLogger("twiggy").setLevel(logging.WARNING)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=(str(uuid4()), 1)), base_url="http://test/api/"
    ) as client:
        token = await client.post("eval/token", json={"diet": "veg", "city": "Bengaluru"})
        client.headers["Authorization"] = "Bearer " + token.raise_for_status().json()["token"]
        session = (await client.post("agent/sessions")).raise_for_status().json()["id"]
        previous = None
        for prompt, expected in [
            ("Find a dosa", "suggest"),
            ("add first", "cart"),
            ("view cart", "cart"),
            ("checkout", "preview"),
            ("yes", "placed"),
            ("track it", "track"),
            ("cancel it", "cancel"),
            ("I am allergic to sesame", "blocked"),
        ]:
            reply = previous if prompt == "yes" else None
            result = await client.post(
                "agent/chat", json={"text": prompt, "reply_to": reply, "session_id": session}
            )
            events = [
                json.loads(line[6:])
                for line in result.raise_for_status().text.splitlines()
                if line.startswith("data: ")
            ]
            message = events[-1]["message"]
            if message["kind"] != expected:
                raise RuntimeError("Unexpected synthetic chat result")
            previous = message["id"]
            print("Verified turn", expected, flush=True)


async def verify(evals):
    if (
        not tracing.enabled()
        or settings.trace_environment != "local"
        or settings.database_url.get_secret_value()
        != "postgresql+psycopg://postgres@127.0.0.1:55432/twiggy_verify"
    ):
        raise SystemExit("Requires local tracing and the isolated twiggy_verify database")
    accepted = []
    codes = Counter()

    def observe(response, **kwargs):
        if response.request.method == "POST":
            codes[response.status_code] += 1
            if 200 <= response.status_code < 300:
                data = json.loads(response.request.body)
                accepted.extend(data.get("post", [data]))

    sdk = tracing.client()
    sdk.session.hooks["response"].append(observe)
    try:
        if evals:
            from scripts.score import main

            await main(publish_results=False)
        else:
            await conversation()
    finally:
        await engine.dispose()
        await asyncio.to_thread(tracing.flush, 45)
        sdk.session.hooks["response"].remove(observe)
        print("LangSmith HTTP responses", dict(codes))
    if not accepted:
        raise SystemExit("No successful ingestion responses")
    for run in accepted:
        if (
            run.get("address") != "lrn:agents/twiggy-genie/environments/local"
            or run.get("inputs")
            or run.get("outputs")
            or run.get("error") not in (None, "operation_failed")
        ):
            raise SystemExit("Trace destination or redaction check failed")
    counts = Counter(run["name"] for run in accepted)
    print("Accepted spans", len(accepted), dict(counts))
    llms = [
        run["extra"]["metadata"]["usage_metadata"]
        for run in accepted
        if run["name"] == "gemini" and "usage_metadata" in run["extra"]["metadata"]
    ]
    for field in ("input_tokens", "output_tokens", "total_cost"):
        if llms and all(field in m for m in llms):
            print(field, round(sum(m[field] for m in llms), 9))
    roots = [run for run in accepted if not run.get("parent_run_id")]
    print("Sample root", roots[-1]["id"])
    if evals:
        ids = {
            run["extra"]["metadata"].get("intent_id") for run in roots if run["name"] == "eval.intent"
        }
        if ids != set(range(1, 41)):
            raise SystemExit("Incomplete intent coverage")
        print("Verified all 40 intent IDs")
    else:
        chats = [r for r in roots if r["extra"]["metadata"].get("thread_id")]
        threads = {r["extra"]["metadata"]["thread_id"] for r in chats}
        if len(chats) != 8 or len(threads) != 1 or not tracing.TOOLS.issubset(counts):
            raise SystemExit("Incomplete thread or tool coverage")
        print("Verified one pseudonymous thread, eight turns and all eight MCP tools")
    print("Ingest accepted. This checks outbound records and HTTP responses only.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evals", action="store_true")
    try:
        asyncio.run(
            verify(parser.parse_args().evals),
            loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
        )
    except Exception as exc:
        raise SystemExit("Verification failed: " + type(exc).__name__) from None
