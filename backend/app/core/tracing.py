"""Explicit metadata-only runs. No automatic capture of graph state or tool arguments."""

import hmac
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import lru_cache
from threading import BoundedSemaphore, Lock
from uuid import uuid4

from app.core.config import settings as cfg

ENDPOINT = "https://aws.api.smith.langchain.com"
TOOLS = frozenset(
    "search_restaurants get_menu add_to_cart view_cart preview_order place_order track_order cancel_order".split()
)
CHAINS = frozenset(
    "guardrail agent connectivity eval.intent http.request graph.context graph.recommend graph.commerce graph.persist graph.parse graph.retrieve gemini.fallback".split()
)
NUMERIC = frozenset(
    "input_tokens output_tokens total_tokens input_cost output_cost estimated_usd allowed hits fallback intent_id attempt status_code passed violation_count error_count high_value over_budget embedding_ms sql_ms".split()
)
LABELS = {
    "mode": {"filters", "hybrid", "full_text"},
    "decision": {"eligibility", "budget", "approval", "conversation"},
    "outcome": set(
        "blocked suggest cart placed preview clarify declined unavailable track cancel".split()
    ),
    "area": {"agent", "catalogue", "cart", "orders", "groups", "mcp", "other"},
    "failure": {"provider", "timeout", "validation", "tool", "internal", "cooldown"},
}
parent = ContextVar("trace_parent", default=None)
pool = ThreadPoolExecutor(2, thread_name_prefix="twiggy-trace")
slots = BoundedSemaphore(64)
pending = set()
lock = Lock()
log = logging.getLogger("twiggy")
for name in ("langsmith", "urllib3", "httpx", "httpcore", "google_genai", "langsmith_api"):
    logging.getLogger(name).setLevel(logging.CRITICAL)


def enabled():
    return (
        cfg.langsmith_tracing
        and cfg.langsmith_endpoint.rstrip("/") == ENDPOINT
        and cfg.langsmith_api_key.get_secret_value().strip() not in ("", "YOUR_NEW_TRACING_KEY")
        and cfg.trace_environment in ("local", "development", "staging", "production")
        and (cfg.trace_environment != "production" or cfg.app_env == "production")
        and cfg.langsmith_agent_id == "twiggy-genie"
    )


def export_failed(_error):
    log.warning("trace_export_failed")


@lru_cache
def client():
    from langsmith import Client

    if not enabled():
        raise RuntimeError("Check LangSmith settings")
    return Client(
        api_url=ENDPOINT,
        api_key=cfg.langsmith_api_key.get_secret_value(),
        hide_inputs=True,
        hide_outputs=True,
        omit_traced_runtime_info=True,
        auto_batch_tracing=False,
        tracing_mode="langsmith",
        timeout_ms=3000,
        tracing_error_callback=export_failed,
    )


def send(runs):
    try:
        from langsmith import agent_address

        address = agent_address(cfg.langsmith_agent_id, cfg.trace_environment)
        for run in runs:
            run["address"] = address
        if len(runs) == 1:
            client().create_run(**runs[0])
        else:
            client().batch_ingest_runs(create=runs)
    except Exception:
        log.warning("trace_export_failed")
    finally:
        slots.release()


def finished(future):
    with lock:
        pending.discard(future)


def flush(timeout=10):
    """Only for command-line verification and evaluation, never the checkout path."""
    with lock:
        work = set(pending)
    return not wait(work, timeout=timeout).not_done


def enqueue(runs):
    if not slots.acquire(False):
        log.warning("trace_queue_full")
        return
    try:
        future = pool.submit(send, runs)
    except Exception:
        slots.release()
        log.warning("telemetry_unavailable")
        return
    with lock:
        pending.add(future)
    future.add_done_callback(finished)


def usage(stats, inp, out):
    if not all(type(n) is int and n >= 0 for n in (inp, out)):
        return
    stats.update(input_tokens=inp, output_tokens=out, total_tokens=inp + out)
    rates = cfg.input_usd_per_million, cfg.output_usd_per_million
    if rates == (None, None) and cfg.gemini_model == "gemini-3.1-flash-lite":
        # Standard text list price, excluding discounts and free quota.
        rates = 0.25, 1.50
    if None not in rates:
        a, b = inp * rates[0] / 1e6, out * rates[1] / 1e6
        stats.update(input_cost=a, output_cost=b, estimated_usd=(inp * rates[0] + out * rates[1]) / 1e6)


def metadata(name, stats):
    data = {
        k: v
        for k, v in stats.items()
        if k in NUMERIC and type(v) in (bool, int, float) and math.isfinite(v)
    }
    for key, choices in LABELS.items():
        if type(stats.get(key)) is str and stats[key] in choices:
            data[key] = stats[key]
    if name == "gemini":
        data["ls_provider"] = "google_genai"
        if re.fullmatch(r"gemini-[a-z0-9.-]{1,60}", cfg.gemini_model):
            data["ls_model_name"] = cfg.gemini_model
        if "total_tokens" in data:
            usage_data = {
                k: data[k]
                for k in ("input_tokens", "output_tokens", "total_tokens", "input_cost", "output_cost")
                if k in data
            }
            if "estimated_usd" in data:
                usage_data["total_cost"] = data["estimated_usd"]
            data["usage_metadata"] = usage_data
    return data


def bind_thread(sid):
    """Share one pseudonym across all spans of the turn, including its HTTP root."""
    if current := parent.get():
        digest = hmac.digest(
            cfg.eval_token_secret.get_secret_value().encode(),
            f"langsmith-thread/{cfg.trace_environment}/{sid}".encode(),
            "sha256",
        )
        current[3]["thread_id"] = digest.hex()[:32]


def node(name, function):
    async def execute(state):
        with span("graph." + name):
            return await function(state)

    return execute


@contextmanager
def span(name, *, run_id=None):
    stats = {}
    if not enabled():
        yield stats
        return
    if name in TOOLS:
        kind = "tool"
    elif name in ("semantic.search", "catalogue"):
        kind = "retriever"
    elif name == "gemini":
        kind = "llm"
    else:
        name = name if name in CHAINS or name.removeprefix("commerce.") in TOOLS else "operation"
        kind = "chain"
    uid = run_id or uuid4()
    start = datetime.now(UTC)
    clock = time.perf_counter()
    previous = parent.get()
    if previous:
        trace_id, prefix, parent_id, shared, runs = previous
    else:
        trace_id, prefix, parent_id, shared, runs = uid, "", None, {}, []
    order = prefix + start.strftime("%Y%m%dT%H%M%S%fZ") + str(uid)
    reset = parent.set((trace_id, order + ".", uid, shared, runs))
    failed = False
    try:
        yield stats
    except BaseException as exc:
        failed = True
        log.warning("operation_failed_" + name)
        if isinstance(exc, TimeoutError):
            stats["failure"] = "timeout"
        raise
    finally:
        parent.reset(reset)
        try:
            data = metadata(name, stats)
            data.update(
                agent_id=cfg.langsmith_agent_id,
                environment=cfg.trace_environment,
                latency_ms=round((time.perf_counter() - clock) * 1000, 3),
            )
            if name == "eval.intent" and "intent_id" in data:
                shared["intent_id"] = data["intent_id"]
            runs.append(
                dict(
                    name=name,
                    inputs={},
                    outputs={},
                    run_type=kind,
                    id=uid,
                    start_time=start,
                    end_time=datetime.now(UTC),
                    trace_id=trace_id,
                    dotted_order=order,
                    parent_run_id=parent_id,
                    extra={"metadata": data},
                    error="operation_failed" if failed or "failure" in data else None,
                )
            )
            if previous is None:
                for item in runs:
                    item["extra"]["metadata"].update(shared)
                enqueue(sorted(runs, key=lambda r: r["dotted_order"]))
        except Exception:
            log.warning("telemetry_unavailable")
