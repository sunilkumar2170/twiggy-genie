from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.dependencies.auth import optional, profile
from app.database.db import database
from app.repositories.catalogue import Filters, catalogue
from app.schemas.responses import Dish, Page, Restaurant

router = APIRouter()


async def context(db=Depends(database, scope="function"), uid=Depends(optional)):
    return (db, await profile(db, uid) if uid else {})


FilterQuery = Annotated[Filters, Query()]


@router.get("/restaurants", response_model=Page[Restaurant])
async def search_restaurants(f: FilterQuery, c=Depends(context)):
    return await catalogue(*c, f, group=True)


@router.get("/restaurants/{rid}", response_model=Restaurant)
async def restaurant(rid: str, c=Depends(context)):
    result = await catalogue(*c, Filters(), group=True, rid=rid)
    if not result["items"]:
        raise HTTPException(404, "Restaurant unavailable")
    return result["items"][0]


@router.get("/restaurants/{rid}/menu", response_model=Page[Dish])
async def get_menu(rid: str, f: FilterQuery, c=Depends(context)):
    return await catalogue(*c, f, rid=rid)


@router.get("/dishes", response_model=Page[Dish])
async def dishes(f: FilterQuery, c=Depends(context)):
    return await catalogue(*c, f)


@router.get("/dishes/{did}", response_model=Dish)
async def dish(did: str, c=Depends(context)):
    return await catalogue(*c, Filters(), did=did)


@router.get("/search", response_model=Page[Dish])
@router.get("/search/semantic", response_model=Page[Dish])
async def search(f: FilterQuery, c=Depends(context)):
    return await catalogue(*c, f, search=True)


@router.get("/search/suggestions", response_model=Page[Dish])
async def suggestions(f: FilterQuery, c=Depends(context)):
    # Match incomplete names without launching an embedding job for each keystroke.
    return await catalogue(
        *c, f.model_copy(update={"dish_name": f.q or f.dish_name, "q": "", "is_open": True})
    )
