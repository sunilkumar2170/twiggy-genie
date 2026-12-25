import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.api.dependencies.auth import current
from app.database.db import Session, database
from app.models.v1 import orders
from app.schemas.requests import Add, Place, Preview, Quantity
from app.schemas.responses import Cart, Order, Quote
from app.services import commerce as service

router = APIRouter()


@router.get("/cart", response_model=Cart)
async def cart(uid=Depends(current), db=Depends(database, scope="function")):
    return await service.view_cart(db, uid)


@router.post("/cart/add", response_model=Cart)
async def add(data: Add, uid=Depends(current), db=Depends(database, scope="function")):
    return await service.add_to_cart(db, uid, data)


@router.patch("/cart/items/{item_id}", response_model=Cart)
async def change(
    item_id: UUID, data: Quantity, uid=Depends(current), db=Depends(database, scope="function")
):
    return await service.edit(db, uid, item_id, data.quantity)


@router.delete("/cart/items/{item_id}", response_model=Cart)
async def remove(item_id: UUID, uid=Depends(current), db=Depends(database, scope="function")):
    return await service.edit(db, uid, item_id)


@router.delete("/cart/clear", response_model=Cart)
async def clear(uid=Depends(current), db=Depends(database, scope="function")):
    return await service.edit(db, uid)


@router.post("/orders/preview", response_model=Quote)
async def preview(
    data: Preview = Preview(), uid=Depends(current), db=Depends(database, scope="function")
):
    return await service.preview_order(db, uid, data)


@router.post("/orders/place", response_model=Order)
async def place(data: Place, uid=Depends(current), db=Depends(database, scope="function")):
    return await service.place_order(db, uid, data)


@router.get("/orders", response_model=list[Order])
async def listing(uid=Depends(current), db=Depends(database, scope="function")):
    rows = (
        await db.execute(
            select(orders).where(orders.c.user_id == uid).order_by(orders.c.created_at.desc())
        )
    ).mappings()
    return [
        x["snapshot"] | dict(id=x["id"], status=x["status"], created_at=x["created_at"]) for x in rows
    ]


@router.get("/orders/{oid}", response_model=Order)
async def detail(oid: UUID, uid=Depends(current), db=Depends(database, scope="function")):
    return await service.track_order(db, uid, oid)


@router.post("/orders/{oid}/cancel", response_model=Order)
async def cancel(oid: UUID, uid=Depends(current), db=Depends(database, scope="function")):
    return await service.cancel_order(db, uid, oid)


@router.post("/orders/{oid}/reorder", response_model=Cart)
async def reorder(oid: UUID, uid=Depends(current), db=Depends(database, scope="function")):
    order = await service.track_order(db, uid, oid)
    service.require(not (await service.view_cart(db, uid))["items"], "Clear your cart first")
    for x in order["items"]:
        await service.add_to_cart(db, uid, Add(dish_id=x["dish_id"], quantity=x["quantity"]))
    return await service.view_cart(db, uid)


@router.get("/orders/{oid}/stream")
async def stream(
    oid: UUID, uid=Depends(current, scope="function"), db=Depends(database, scope="function")
):
    await service.track_order(db, uid, oid)

    async def events():
        previous = None
        for _ in range(120):
            async with Session() as session:
                order = await service.track_order(session, uid, oid)
            if previous != order["status"]:
                yield "data: " + json.dumps(jsonable_encoder(order)) + "\n\n"
                previous = order["status"]
            else:
                yield ": heartbeat\n\n"
            if previous in ("DELIVERED", "CANCELLED"):
                break
            await asyncio.sleep(2)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
