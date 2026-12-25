import asyncio
import time
from uuid import UUID, uuid4

import httpx
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings as cfg
from app.database.db import database
from app.models.v1 import addresses, carts, memory, prefs, users
from app.schemas.requests import Profile

issuer = cfg.supabase_url.rstrip("/") + "/auth/v1"
jwks = jwt.PyJWKClient(issuer + "/.well-known/jwks.json", timeout=4) if cfg.supabase_url else None
bearer = HTTPBearer(auto_error=False)
evaluation = "twiggy-eval"


def issue(subject):
    now = int(time.time())
    return jwt.encode(
        dict(sub=str(subject), iss=evaluation, aud="twiggy", iat=now, exp=now + 3600, jti=str(uuid4())),
        cfg.eval_token_secret.get_secret_value(),
        algorithm="HS256",
    )


def verify(token):
    try:
        untrusted = jwt.decode(token, options={"verify_signature": False})
        alg = jwt.get_unverified_header(token)["alg"]
        is_eval = untrusted.get("iss") == evaluation
        if is_eval:
            if alg != "HS256":
                raise ValueError
            key = cfg.eval_token_secret.get_secret_value()
        elif untrusted.get("iss") != issuer or not cfg.supabase_url:
            raise ValueError
        elif alg in ("ES256", "RS256") and jwks:
            key = jwks.get_signing_key_from_jwt(token).key
        elif (
            alg == "HS256"
            and len(cfg.supabase_jwt_secret.get_secret_value()) >= 32
            and cfg.supabase_jwt_secret != cfg.supabase_publishable_key
        ):
            key = cfg.supabase_jwt_secret.get_secret_value()
        else:
            raise ValueError
        data = jwt.decode(
            token,
            key,
            algorithms=[alg],
            issuer=evaluation if is_eval else issuer,
            audience="twiggy" if is_eval else "authenticated",
            options={"require": ["sub", "iat", "exp"] + (["jti"] if is_eval else [])},
        )
        if is_eval and data["exp"] - data["iat"] > 3600:
            raise ValueError
        if not is_eval and (data.get("role") != "authenticated" or data.get("is_anonymous")):
            raise ValueError
        return ("eval" if is_eval else "supabase", UUID(data["sub"]), data.get("email"))
    except jwt.exceptions.PyJWKClientConnectionError:
        raise HTTPException(503, "Unable to reach the identity verification service") from None
    except Exception:
        raise HTTPException(401, "Invalid or expired token") from None


async def provision(db, provider, subject, email, p):
    uid = await db.scalar(
        insert(users)
        .values(provider=provider, subject=subject, email=email)
        .on_conflict_do_nothing()
        .returning(users.c.id)
    )
    if uid:
        await db.execute(insert(carts).values(user_id=uid))
        await save(db, uid, p)
    return uid


async def save(db, uid, p):
    await db.execute(update(users).where(users.c.id == uid).values(full_name=p.full_name))
    for table, keys in [
        (addresses, ["address", "city", "lat", "lng"]),
        (prefs, ["budget", "diet", "allergens", "preferred_cuisines", "spice_preference"]),
    ]:
        values = p.model_dump(include=set(keys))
        if values.get("budget"):
            values["budget"] *= 100
        await db.execute(
            insert(table)
            .values(user_id=uid, **values)
            .on_conflict_do_update(index_elements=["user_id"], set_=values)
        )
    await db.execute(insert(memory).values(user_id=uid, preferences=values))


async def profile(db, uid):
    q = (
        select(
            users.c.id,
            users.c.provider,
            users.c.email,
            users.c.full_name,
            *[
                c
                for t in (addresses, prefs)
                for c in t.c
                if c.name not in ("user_id", "id", "created_at")
            ],
        )
        .select_from(users.join(addresses).join(prefs, users.c.id == prefs.c.user_id))
        .where(users.c.id == uid)
    )
    row = dict((await db.execute(q)).mappings().one())
    if row["budget"]:
        row["budget"] //= 100
    return row


async def optional(
    auth: HTTPAuthorizationCredentials | None = Depends(bearer), db=Depends(database, scope="function")
):
    if not auth:
        return None
    provider, subject, email = await asyncio.to_thread(verify, auth.credentials)
    uid = await db.scalar(
        select(users.c.id).where(users.c.provider == provider, users.c.subject == subject)
    )
    if not uid and provider == "supabase":
        await provision(db, provider, subject, email, Profile(diet="veg", city="Bengaluru"))
        uid = await db.scalar(
            select(users.c.id).where(users.c.provider == provider, users.c.subject == subject)
        )
    if not uid:
        raise HTTPException(401, "Unknown identity")
    return uid


async def current(uid=Depends(optional)):
    if not uid:
        raise HTTPException(401, "Sign in required")
    return uid


async def provider_request(path, data, token=None):
    key = cfg.supabase_publishable_key.get_secret_value()
    if not key or not cfg.supabase_url:
        raise HTTPException(503, "Supabase Auth is not configured")
    headers = {"apikey": key}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            if path == "signup" and cfg.app_env == "production":
                response = await client.post(
                    issuer + "/" + path,
                    json=data,
                    headers=headers,
                    params={"redirect_to": cfg.frontend_url + "/login"},
                )
            else:
                response = await client.post(issuer + "/" + path, json=data, headers=headers)
        if response.status_code == 429:
            raise HTTPException(429, "Too many authentication requests. Please try again later.")
        if response.status_code >= 500:
            raise HTTPException(503, "Authentication unavailable")
        if response.is_error:
            error = response.json() if response.content else {}
            if error.get("error_code") == "email_not_confirmed":
                raise HTTPException(403, "Verify your email before signing in.")
            if error.get("error_code") == "weak_password":
                raise HTTPException(422, "Choose a stronger password.")
            if error.get("message") == "Invalid API key":
                raise HTTPException(503, "Check the Supabase project and publishable key.")
            raise HTTPException(401, "Authentication failed. Check credentials or email verification.")
        body = response.json() if response.content else {}
        if path == "signup" and not body.get("access_token") and body.get("id"):
            return {"confirmation_required": True}
        if not path.startswith("logout") and not body.get("access_token"):
            raise HTTPException(503, "Authentication provider returned an incomplete session")
        return {k: body[k] for k in ("access_token", "refresh_token", "expires_in") if k in body}
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "Authentication unavailable") from None
