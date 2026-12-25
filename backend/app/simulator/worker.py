import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import insert, select, update

from app.core.config import settings
from app.database.db import Session
from app.models.v1 import history, orders

STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


async def advance(db, row):
    status = row["status"]
    if status not in STAGES:
        return status
    for index in range(STAGES.index(status) + 1, len(STAGES)):
        due = row["created_at"] + timedelta(seconds=settings.status_seconds[index - 1])
        if due > datetime.now(UTC):
            break
        status = STAGES[index]
        await db.execute(insert(history).values(order_id=row["id"], status=status, created_at=due))
    if status != row["status"]:
        await db.execute(update(orders).where(orders.c.id == row["id"]).values(status=status))
    return status


async def tick():
    async with Session.begin() as db:
        rows = await db.execute(
            select(orders)
            .where(orders.c.status.in_(STAGES[:-1]))
            .order_by(orders.c.created_at)
            .with_for_update(skip_locked=True)
        )
        for row in rows.mappings():
            await advance(db, row)


async def run():
    log = logging.getLogger("twiggy")
    failures = 0
    while True:
        try:
            await tick()
        except Exception as exc:
            failures += 1
            delay = min(60, 2 ** min(failures, 6))
            if failures <= 4 or failures % 10 == 0:
                cause = getattr(exc, "orig", exc)
                log.warning(
                    "simulator_unavailable",
                    extra={
                        "fields": {
                            "error": type(exc).__name__,
                            "cause": type(cause).__name__,
                            "sqlstate": getattr(cause, "sqlstate", None),
                            "failures": failures,
                            "retry_seconds": delay,
                        }
                    },
                )
            await asyncio.sleep(delay)
            continue
        if failures:
            log.info("simulator_recovered", extra={"fields": {"failures": failures}})
            failures = 0
        await asyncio.sleep(2)
