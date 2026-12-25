import json
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import Field

from app.agent.chat import turn
from app.agent.discovery import discover
from app.agent.history import forget, habits, thread, threads, transcript
from app.api.dependencies.auth import bearer, current, optional
from app.core.config import settings
from app.database.db import Session
from app.mcp_server.tools import registry
from app.schemas.requests import Input
from app.schemas.responses import Page, Restaurant

router = APIRouter()


class Prompt(Input):
    text: str = Field(min_length=1, max_length=1000)


async def agent_user(auth=Depends(bearer)):
    # Commit first-login provisioning and release the pool slot before model I/O.
    async with Session.begin() as db:
        return await current(await optional(auth, db))


class Chat(Prompt):
    session_id: UUID | None = None
    reply_to: UUID | None = None


@router.post("/agent/sessions")
async def create(uid=Depends(agent_user)):
    return {"id": await thread(uid, new=True)}


@router.get("/agent/sessions")
async def conversations(uid=Depends(agent_user)):
    return await threads(uid)


@router.get("/agent/memory")
async def preferences(uid=Depends(agent_user)):
    return await habits(uid)


@router.delete("/agent/memory")
async def clear_memory(uid=Depends(agent_user)):
    return await forget(uid)


@router.get("/agent/chat")
async def history(session_id: UUID | None = None, uid=Depends(agent_user)):
    return await transcript(uid, session_id)


@router.post("/agent/chat")
async def chat(data: Chat, uid=Depends(agent_user)):
    sid = await thread(uid, data.session_id)

    async def events():
        try:
            async for entry in turn(uid, data.text, sid, data.reply_to):
                yield "data: " + json.dumps(entry) + "\n\n"
        except Exception as exc:
            logging.getLogger("twiggy").warning(
                "chat_failed", extra={"fields": {"error": type(exc).__name__}}
            )
            yield 'data: {"error":"Could not complete the request. Check your cart and preferences before retrying."}\n\n'

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"}
    )


@router.post("/agent", response_model=Page[Restaurant])
async def agent(data: Prompt, uid=Depends(agent_user)):
    if not settings.gemini_api_key.get_secret_value():
        raise HTTPException(503, "Genie needs GEMINI_API_KEY. Catalogue search is available.")
    try:
        return await discover(registry(uid), data.text)
    except Exception as exc:
        code = getattr(exc, "code", None)
        logging.getLogger("twiggy").warning(
            "discovery_failed",
            extra={
                "fields": {
                    "error": type(exc).__name__,
                    "provider_status": code if isinstance(code, int) else None,
                }
            },
        )
        if code == 429:
            raise HTTPException(
                429, "Gemini quota reached. Use catalogue search or retry later."
            ) from None
        raise HTTPException(503, "Genie is temporarily unavailable. Try catalogue search.") from None
