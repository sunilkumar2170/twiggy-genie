"""Private conversation storage. Never expose pending tool credentials through history."""

import base64
import hmac
import json
from collections import Counter

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import func, insert, select

from app.core.config import settings
from app.database.db import Session
from app.models.v1 import dishes, items, memory, messages, orders, restaurants, sessions


def cipher(uid, sid):
    key = hmac.digest(
        settings.eval_token_secret.get_secret_value().encode(),
        f"chat-approval/{uid}/{sid}".encode(),
        "sha256",
    )
    return Fernet(base64.urlsafe_b64encode(key))


async def thread(uid, sid=None, new=False):
    async with Session.begin() as db:
        if not new:
            stmt = select(sessions.c.id).where(sessions.c.user_id == uid)
            if sid:
                stmt = stmt.where(sessions.c.id == sid)
            found = await db.scalar(stmt.order_by(sessions.c.created_at.desc()).limit(1))
            if found:
                return found
            if sid:
                raise HTTPException(404, "Unknown conversation")
        return await db.scalar(insert(sessions).values(user_id=uid).returning(sessions.c.id))


async def threads(uid):
    async with Session() as db:
        title = (
            select(messages.c.body)
            .where(messages.c.session_id == sessions.c.id, messages.c.role == "user")
            .order_by(messages.c.created_at)
            .limit(1)
            .scalar_subquery()
        )
        rows = await db.execute(
            select(sessions.c.id, func.left(title, 50))
            .where(sessions.c.user_id == uid)
            .order_by(sessions.c.created_at.desc())
            .limit(60)
        )
        return [{"id": str(i), "title": t or "New conversation"} for i, t in rows]


def public(message):
    return {k: v for k, v in message.items() if not k.startswith("_")}


async def transcript(uid, sid=None, internal=False):
    sid = await thread(uid, sid)
    async with Session() as db:
        rows = (
            await db.execute(
                select(messages.c.role, messages.c.body)
                .select_from(messages.join(sessions))
                .where(
                    sessions.c.user_id == uid,
                    sessions.c.id == sid,
                    messages.c.role.in_(["user", "assistant"]),
                )
                .order_by(messages.c.created_at.desc(), messages.c.role.asc())
                .limit(80)
            )
        ).all()
    result = []
    for role, body in reversed(rows):
        data = json.loads(body) if role == "assistant" else {"text": body}
        sealed = data.pop("_sealed", None)
        if sealed and internal:
            try:
                data["_pending"] = json.loads(
                    cipher(uid, sid).decrypt(sealed, ttl=settings.order_confirmation_ttl_seconds)
                )
            except InvalidToken:
                pass
        result.append(dict(role=role, **(data if internal else public(data))))
    return result


async def save_turn(uid, sid, prompt, result):
    result = dict(result)
    if "_pending" in result:
        result["_sealed"] = (
            cipher(uid, sid).encrypt(json.dumps(result.pop("_pending")).encode()).decode()
        )
    async with Session.begin() as db:
        if not await db.scalar(
            select(sessions.c.id).where(sessions.c.id == sid, sessions.c.user_id == uid)
        ):
            raise HTTPException(404, "Unknown conversation")
        await db.execute(
            insert(messages),
            [
                dict(session_id=sid, role="user", body=prompt),
                dict(session_id=sid, role="assistant", body=json.dumps(result)),
            ],
        )


async def forget(uid):
    async with Session.begin() as db:
        await db.execute(insert(memory).values(user_id=uid, preferences={"reset": True}))
    return {"cleared": True}


async def habits(uid):
    async with Session() as db:
        after = await db.scalar(
            select(func.max(memory.c.created_at)).where(
                memory.c.user_id == uid, memory.c.preferences["reset"].as_boolean().is_(True)
            )
        )
        query = (
            select(
                dishes.c.id,
                dishes.c.name,
                restaurants.c.name,
                restaurants.c.cuisine,
                dishes.c.spice_level,
                orders.c.total,
                orders.c.id,
            )
            .select_from(
                orders.join(items)
                .join(dishes)
                .join(restaurants, dishes.c.restaurant_id == restaurants.c.id)
            )
            .where(orders.c.user_id == uid, orders.c.status != "CANCELLED")
        )
        if after:
            query = query.where(orders.c.created_at > after)
        rows = (await db.execute(query.order_by(orders.c.created_at.desc()).limit(100))).all()

    def top(i):
        return [v for v, _ in Counter(row[i] for row in rows).most_common(3)]

    totals = {r[6]: r[5] for r in rows}
    return dict(
        ids=top(0),
        dishes=top(1),
        restaurants=top(2),
        cuisines=top(3),
        spice=top(4),
        average_total=sum(totals.values()) // (100 * len(totals)) if rows else None,
    )
