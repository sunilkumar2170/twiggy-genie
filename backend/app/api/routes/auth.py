from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update

from app.api.dependencies.auth import bearer, current, issue, profile, provider_request, provision, save
from app.database.db import database
from app.models.v1 import carts
from app.schemas.requests import Credentials, Evaluation, Profile, Refresh
from app.schemas.responses import PublicProfile

router = APIRouter()


@router.post("/eval/token", response_model=dict[str, str])
async def evaluate(p: Evaluation, db=Depends(database, scope="function")):
    subject = uuid4()
    await provision(db, "eval", subject, None, Profile(**p.model_dump()))
    return {"token": issue(subject)}


@router.post("/auth/register")
async def register(data: Credentials):
    return await provider_request(
        "signup", data.model_dump() | {"password": data.password.get_secret_value()}
    )


@router.post("/auth/login")
async def login(data: Credentials):
    return await provider_request(
        "token?grant_type=password", {"email": data.email, "password": data.password.get_secret_value()}
    )


@router.post("/auth/refresh")
async def refresh(data: Refresh):
    return await provider_request(
        "token?grant_type=refresh_token", {"refresh_token": data.refresh_token.get_secret_value()}
    )


@router.post("/auth/logout")
async def logout(uid=Depends(current), auth=Depends(bearer), db=Depends(database, scope="function")):
    if (await profile(db, uid))["provider"] != "supabase":
        raise HTTPException(400, "Evaluation tokens expire automatically")
    await provider_request("logout?scope=local", {}, auth.credentials)
    return {"ok": True}


@router.get("/profile", response_model=PublicProfile)
async def read(uid=Depends(current), db=Depends(database, scope="function")):
    return await profile(db, uid)


@router.put("/profile", response_model=PublicProfile)
async def write(data: Profile, uid=Depends(current), db=Depends(database, scope="function")):
    await db.scalar(select(carts.c.id).where(carts.c.user_id == uid).with_for_update())
    await save(db, uid, data)
    await db.execute(update(carts).where(carts.c.user_id == uid).values(revision=carts.c.revision + 1))
    return await profile(db, uid)
