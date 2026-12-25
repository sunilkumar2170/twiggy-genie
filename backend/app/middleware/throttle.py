import hashlib
import logging
import time
from collections import Counter

from fastapi import HTTPException, Request
from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.database.db import Session
from app.models.v1 import limits

fallback = Counter()


async def throttle(request: Request):
    path = request.url.path
    sensitive = "/auth/" in path or path.endswith("/eval/token")
    category = (
        "agent"
        if path.endswith(("/agent", "/agent/chat")) and request.method == "POST"
        else "identity"
        if sensitive
        else "ordinary"
    )
    cap = 20 if sensitive or category == "agent" else 240
    now = int(time.time())
    bucket = hashlib.sha256(
        f"{request.client.host if request.client else 'unknown'}:{category}:{now // 60}".encode()
    ).hexdigest()
    try:
        async with Session.begin() as db:
            q = insert(limits).values(bucket=bucket, hits=1, expires_at=func.to_timestamp(now + 120))
            hits = await db.scalar(
                q.on_conflict_do_update(
                    index_elements=["bucket"], set_={"hits": limits.c.hits + 1}
                ).returning(limits.c.hits)
            )
            if hits == 1:
                await db.execute(delete(limits).where(limits.c.expires_at < func.now()))
    except SQLAlchemyError as exc:
        if sensitive:
            logging.getLogger("twiggy").error(
                "throttle_database_error", extra={"fields": {"error": type(exc).__name__}}
            )
            raise HTTPException(503, "Sign-in needs the database. Check /health/db and retry.") from None
        if len(fallback) > 4096:
            fallback.clear()
        fallback[bucket] += 1
        hits = fallback[bucket]
    if hits > cap:
        raise HTTPException(429, "Too many requests. Try again next minute.")
