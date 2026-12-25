"""Manual cloud acceptance probe. All operations share a rolled-back transaction."""

import asyncio
import sys
from uuid import uuid4

from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import async_sessionmaker


async def run():
    load_dotenv(".env.cloud", override=True)
    from app.agent import history
    from app.api.dependencies.auth import profile, provision, save
    from app.api.routes.orders import listing
    from app.database.db import engine
    from app.mcp_server import tools
    from app.schemas.requests import Profile

    async with engine.connect() as conn:
        outer = await conn.begin()
        original, storage = tools.Session, history.Session
        try:
            tools.Session = async_sessionmaker(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            )
            history.Session = tools.Session
            async with tools.Session.begin() as db:
                uid, other = [
                    await provision(
                        db,
                        "eval",
                        uuid4(),
                        None,
                        Profile(city="Bengaluru", diet="veg", allergens=["peanut"]),
                    )
                    for _ in range(2)
                ]
                await save(
                    db,
                    uid,
                    Profile(
                        city="Bengaluru",
                        diet="veg",
                        allergens=["peanut"],
                        budget=500,
                        address="Verification only",
                    ),
                )
            async with tools.Session() as db:
                person = await profile(db, uid)
                assert person["budget"] == 500 and person["address"] == "Verification only"
                assert (await profile(db, other))["address"] != person["address"]
            sid = await history.thread(uid)
            await history.save_turn(uid, sid, "Hello", {"text": "Welcome"})
            assert len(await history.transcript(uid, sid)) == 2
            assert not await history.threads(other)
            print("Profile, address, preferences and private chat read-back OK")
            server = tools.registry(uid)

            async def call(name, **kw):
                res = await tools.call(server, name, kw)
                assert not res.is_error and res.structured_content is not None
                print(name, "OK", flush=True)
                return res.structured_content

            restaurant = (await call("search_restaurants", filters={"is_open": True}))["items"][0]
            dish = (await call("get_menu", restaurant_id=restaurant["id"], filters={}))["items"][0]
            await call("add_to_cart", data={"dish_id": dish["id"], "quantity": 1})
            assert (await call("view_cart"))["total"] == dish["price"]
            assert not (await tools.call(tools.registry(other), "view_cart", {})).structured_content[
                "items"
            ]
            quote = await call("preview_order", data={})
            order = await call(
                "place_order",
                data={
                    "confirmation_id": quote["confirmation_id"],
                    "confirm": True,
                    "idempotency_key": str(uuid4()),
                },
            )
            assert (await call("track_order", order_id=order["id"]))["status"] == "PLACED"
            async with tools.Session() as db:
                assert str((await listing(uid, db))[0]["id"]) == order["id"]
                assert not await listing(other, db)
            assert (
                await tools.call(tools.registry(other), "track_order", {"order_id": order["id"]})
            ).is_error
            print("Private order history OK")
            assert (await call("cancel_order", order_id=order["id"]))["status"] == "CANCELLED"
        finally:
            tools.Session = original
            history.Session = storage
            await outer.rollback()
            print("Rolled back cloud probe")
    await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(run(), loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None)
    except Exception as exc:
        while exc:
            print(type(exc).__name__, getattr(exc, "sqlstate", None))
            exc = exc.__cause__
        raise SystemExit(1) from None
