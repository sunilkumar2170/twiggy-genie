"""Exercise the deployment grants without committing a role or changing hosted data."""

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.agent import history
from app.api.dependencies.auth import provision
from app.api.routes import groups
from app.core.config import ROOT
from app.database.db import engine
from app.mcp_server import tools
from app.schemas.requests import Profile


async def test_restricted_runtime(seeded, monkeypatch):
    role = "twiggy_test_" + uuid4().hex
    grants = (ROOT / "scripts/runtime_role.sql").read_text(encoding="utf8")
    async with engine.connect() as conn:
        # All DDL, grants and tool writes belong to one rollback-only transaction.
        outer = await conn.begin()
        try:
            if not await conn.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")):
                pytest.skip("The role rehearsal needs an isolated local PostgreSQL administrator")
            await conn.execute(text("SET LOCAL lock_timeout = '4s'"))
            await conn.exec_driver_sql(
                grants.replace("twiggy_runtime", role), execution_options={"no_parameters": True}
            )
            await conn.execute(text(f"SET LOCAL ROLE {role}"))
            assert await conn.scalar(text("SELECT current_user")) == role
            assert await conn.scalar(text("SELECT row_security_active('twiggy.profiles')"))
            assert not await conn.scalar(
                text("SELECT has_column_privilege('twiggy.dishes', 'price', 'UPDATE')")
            )
            assert not await conn.scalar(text("SELECT has_table_privilege('twiggy.orders', 'DELETE')"))
            session = async_sessionmaker(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            )
            monkeypatch.setattr(tools, "Session", session)
            monkeypatch.setattr(history, "Session", session)
            async with session.begin() as db:
                host, guest = [
                    await provision(db, "eval", uuid4(), None, Profile(city="Bengaluru", diet="veg"))
                    for _ in range(2)
                ]
            sid = await history.thread(host, new=True)
            await history.save_turn(host, sid, "Show my basket", {"text": "Empty"})
            assert (await history.transcript(host, sid))[-1]["text"] == "Empty"
            assert await history.threads(guest) == []

            server = tools.registry(host)

            async def call(name, **kwargs):
                result = await tools.call(server, name, kwargs)
                assert not result.is_error, name
                return result.structured_content

            found = await call("search_restaurants", filters={"is_open": True})
            menu = await call("get_menu", restaurant_id=found["items"][0]["id"], filters={})
            dish = menu["items"][0]
            await call("add_to_cart", data={"dish_id": dish["id"], "quantity": 1})
            assert (await call("view_cart"))["total"] == dish["price"]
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
            assert (await call("cancel_order", order_id=order["id"]))["status"] == "CANCELLED"
            async with session.begin() as db:
                room = await groups.create(host, db)
                await groups.join(groups.Invitation(invite=room["invite"]), guest, db)
                pick = groups.Pick(dish_id=dish["id"], quantity=1)
                await groups.set_item(room["id"], pick, guest, db)
                await groups.finalize(room["id"], host, db)
            assert (await call("preview_order", data={}))["total"] == dish["price"]
        finally:
            await outer.rollback()
        assert await conn.scalar(text("SELECT to_regrole(:role)"), {"role": role}) is None
        assert not await conn.scalar(text("SELECT 1 FROM twiggy.profiles WHERE id=:id"), {"id": host})
