import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, insert, select, text, update

from app.api.dependencies.auth import profile
from app.core.config import settings
from app.core.tracing import span
from app.guardrails.policy import approvals, enforce, permits
from app.models.v1 import carts, confirmations, dishes, history, items, lines, orders, restaurants
from app.schemas.requests import Add, Place, Preview
from app.services.delivery import eta


def require(ok, message):
    if not ok:
        raise HTTPException(409, message)


async def lock(db, uid):
    return (
        (await db.execute(select(carts).where(carts.c.user_id == uid).with_for_update()))
        .mappings()
        .one()
    )


def menu():
    return (
        select(
            dishes.c.id.label("dish_id"),
            dishes.c.name,
            dishes.c.price,
            dishes.c.allergens,
            dishes.c.veg_type,
            dishes.c.jain_friendly,
            dishes.c.prep_minutes,
            dishes.c.restaurant_id,
            restaurants.c.name.label("restaurant_name"),
            restaurants.c.city,
            restaurants.c.lat,
            restaurants.c.lng,
            restaurants.c.is_open,
        )
        .select_from(dishes.join(restaurants))
        .with_for_update(read=True)
    )


async def contents(db, cart):
    stmt = (
        menu()
        .add_columns(lines.c.id, lines.c.quantity)
        .join(lines, lines.c.dish_id == dishes.c.id)
        .where(lines.c.cart_id == cart["id"])
        .order_by(dishes.c.id)
    )
    return (await db.execute(stmt)).mappings().all()


async def bump(db, cart):
    await db.execute(update(carts).where(carts.c.id == cart["id"]).values(revision=carts.c.revision + 1))


async def rules(db, cart):
    return (
        await db.scalar(
            text("SELECT rules FROM twiggy.cart_rules WHERE cart_id=:id"), {"id": cart["id"]}
        )
        or {}
    )


async def restrict(db, cart, limits=None, reset=False):
    import json

    old = await rules(db, cart)
    new = {} if reset else dict(old)
    if limits:
        for key in ("budget", "max_eta"):
            value = getattr(limits, key)
            if value is not None:
                new[key] = min(value, new.get(key, value))
        if limits.diet:
            new["diets"] = sorted(set(new.get("diets", [])) | {limits.diet})
        if limits.allergens:
            new["allergens"] = sorted(set(new.get("allergens", [])) | set(limits.allergens))
    if new != old:
        await db.execute(
            text("""INSERT INTO twiggy.cart_rules(cart_id,rules) VALUES (:id,CAST(:rules AS jsonb))
            ON CONFLICT(cart_id) DO UPDATE SET rules=excluded.rules"""),
            {"id": cart["id"], "rules": json.dumps(new)},
        )
        await bump(db, cart)


async def summary(db, uid, cart, checkout=False, explicit=None, validate=False):
    p = await profile(db, uid)
    rows = await contents(db, cart)
    total = sum(x["quantity"] * x["price"] for x in rows) // 100
    limits = await rules(db, cart)
    if limits.get("group") and (checkout or validate):
        from app.api.routes.groups import details

        require(checkout, "Group basket is locked. Clear it to start over.")
        room = (
            (
                await db.execute(
                    text(
                        "SELECT * FROM twiggy.group_rooms WHERE id=:rid AND owner_id=:uid AND finalized"
                    ),
                    {"rid": UUID(limits["group"]), "uid": uid},
                )
            )
            .mappings()
            .one()
        )
        await details(db, uid, room, True)
    hard = limits.get("budget")
    if hard and (checkout or validate):
        explicit = min(hard, explicit or hard)
    if checkout:
        require(rows, "Your cart is empty")
        require(p["address"] or p["provider"] == "eval", "Add a delivery address")
    if checkout or validate:
        for x in rows:
            enforce(x, p)
            for diet in limits.get("diets") or ["nonveg"]:
                require(permits(x, diet, limits.get("allergens", [])), "Chat diet or allergy conflict")
            require(
                eta(x, p, x["prep_minutes"], settings.delivery_kmh) <= limits.get("max_eta", 1440),
                "Delivery time exceeded",
            )
            require(x["restaurant_id"] == rows[0]["restaurant_id"], "Single restaurant only")
    result = dict(
        items=[
            dict(
                id=str(x["id"]),
                dish_id=x["dish_id"],
                quantity=x["quantity"],
                name=x["name"],
                price=x["price"] // 100,
            )
            for x in rows
        ],
        group=bool(limits.get("group")),
        subtotal=total,
        charges=0,
        total=total,
        **approvals(total, p["budget"], explicit),
        budget=p["budget"],
        explicit_budget=explicit or hard,
    )
    if rows:
        first = rows[0]
        result.update(
            restaurant_id=first["restaurant_id"],
            restaurant_name=first["restaurant_name"],
            eta=eta(first, p, max(x["prep_minutes"] for x in rows), settings.delivery_kmh),
            address=p["address"] or p["city"] + " centre",
            city=p["city"],
        )
    return result


async def view_cart(db, uid: UUID):
    with span("commerce.view_cart"):
        return await summary(db, uid, await lock(db, uid))


async def add_to_cart(db, uid: UUID, data: Add):
    with span("commerce.add_to_cart"):
        cart = await lock(db, uid)
        rows = await contents(db, cart)
        dish = (await db.execute(menu().where(dishes.c.id == data.dish_id))).mappings().first()
        if not dish:
            raise HTTPException(404, "Dish not found")
        p = await profile(db, uid)
        enforce(dish, p)
        if rows:
            require(
                rows[0]["restaurant_id"] == dish["restaurant_id"], "Clear the cart to change restaurants"
            )
        old = next((row for row in rows if row["dish_id"] == data.dish_id), None)
        if old:
            qty = old["quantity"] + data.quantity
            require(qty <= 50, "Maximum 50 per dish")
            await db.execute(update(lines).where(lines.c.id == old["id"]).values(quantity=qty))
        else:
            await db.execute(insert(lines).values(cart_id=cart["id"], **data.model_dump()))
        await bump(db, cart)
        return await summary(db, uid, cart, validate=True)


async def edit(db, uid, item_id=None, qty=0):
    cart = await lock(db, uid)
    clause = lines.c.cart_id == cart["id"]
    if item_id:
        require(not (await rules(db, cart)).get("group"), "Clear the whole group basket to start over")
        clause = clause & (lines.c.id == item_id)
    if qty:
        p = await profile(db, uid)
        for row in await contents(db, cart):
            if row["id"] == item_id:
                enforce(row, p)
    result = await db.execute(
        (update(lines).values(quantity=qty) if qty else delete(lines)).where(clause)
    )
    if item_id and not result.rowcount:
        raise HTTPException(404, "Item not found")
    if not item_id or not await contents(db, cart):
        await restrict(db, cart, reset=True)
    await bump(db, cart)
    return await summary(db, uid, cart, validate=bool(qty))


async def change_cart(db, uid, data, limits=None):
    cart = await lock(db, uid)
    if limits:
        await restrict(db, cart, limits)
    if isinstance(data, Add):
        return await add_to_cart(db, uid, data)
    if data.action == "restrict":
        return await summary(db, uid, cart)
    if data.action == "clear":
        return await edit(db, uid)
    if data.action == "reorder":
        order = await track_order(db, uid, data.order_id)
        require(not await contents(db, cart), "Clear your cart first")
        for x in order["items"]:
            await add_to_cart(db, uid, Add(dish_id=x["dish_id"], quantity=x["quantity"]))
        return await summary(db, uid, cart, validate=True)
    if data.action == "replace":
        result = await db.execute(
            delete(lines).where(lines.c.cart_id == cart["id"], lines.c.id == data.item_id)
        )
        require(result.rowcount, "Item no longer in cart")
        return await add_to_cart(db, uid, Add(dish_id=data.dish_id, quantity=data.quantity))
    return await edit(db, uid, data.item_id, data.quantity if data.action == "set" else 0)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


async def preview_order(db, uid: UUID, data: Preview):
    with span("commerce.preview_order"):
        cart = await lock(db, uid)
        snapshot = await summary(db, uid, cart, True, data.budget)
        token = secrets.token_urlsafe(32)
        expiry = datetime.now(UTC) + timedelta(seconds=settings.order_confirmation_ttl_seconds)
        await db.execute(
            insert(confirmations).values(
                user_id=uid,
                cart_id=cart["id"],
                revision=cart["revision"],
                snapshot=snapshot,
                digest=digest(token),
                expires_at=expiry,
            )
        )
        return snapshot | {"confirmation_id": token, "expires_at": expiry}


async def place_order(db, uid: UUID, data: Place):
    with span("commerce.place_order"):
        cart = await lock(db, uid)
        conf = (
            (
                await db.execute(
                    select(confirmations)
                    .where(
                        confirmations.c.user_id == uid,
                        confirmations.c.cart_id == cart["id"],
                        confirmations.c.digest == digest(data.confirmation_id.get_secret_value()),
                    )
                    .with_for_update()
                )
            )
            .mappings()
            .first()
        )
        require(conf, "Invalid confirmation")
        prior = (
            (
                await db.execute(
                    select(orders).where(
                        orders.c.user_id == uid, orders.c.request_key == data.idempotency_key
                    )
                )
            )
            .mappings()
            .first()
        )
        if prior:
            require(prior["confirmation_id"] == conf["id"], "Idempotency key already used")
            return await track_order(db, uid, prior["id"])
        require(
            not conf["used"] and conf["revision"] == cart["revision"],
            "Cart changed or confirmation used",
        )
        snap = await summary(db, uid, cart, True, conf["snapshot"]["explicit_budget"])
        require(snap == conf["snapshot"], "Order details changed. Preview again")
        require(conf["expires_at"] > datetime.now(UTC), "Confirmation expired")
        with span("guardrail") as decision:
            decision.update(decision="approval", allowed=False)
            require(not snap["over_budget"] or data.approve_budget, "Approve the budget override")
            require(
                not snap["high_value"] or data.approve_high_value,
                "Confirm orders above INR 2000 separately",
            )
            decision["allowed"] = True
        oid = await db.scalar(
            insert(orders)
            .values(
                user_id=uid,
                restaurant_id=snap["restaurant_id"],
                confirmation_id=conf["id"],
                request_key=data.idempotency_key,
                status="PLACED",
                total=snap["total"] * 100,
                snapshot=snap,
            )
            .returning(orders.c.id)
        )
        await db.execute(
            insert(items),
            [
                dict(order_id=oid, dish_id=x["dish_id"], quantity=x["quantity"], price=x["price"] * 100)
                for x in snap["items"]
            ],
        )
        await db.execute(insert(history).values(order_id=oid, status="PLACED"))
        await db.execute(update(confirmations).where(confirmations.c.id == conf["id"]).values(used=True))
        await db.execute(delete(lines).where(lines.c.cart_id == cart["id"]))
        await restrict(db, cart, reset=True)
        await bump(db, cart)
        return await track_order(db, uid, oid)


async def track_order(db, uid: UUID, oid: UUID):
    with span("commerce.track_order"):
        row = (
            (await db.execute(select(orders).where(orders.c.id == oid, orders.c.user_id == uid)))
            .mappings()
            .first()
        )
        if not row:
            raise HTTPException(404, "Order not found")
        events = (
            (
                await db.execute(
                    select(history.c.status, history.c.created_at)
                    .where(history.c.order_id == oid)
                    .order_by(history.c.created_at)
                )
            )
            .mappings()
            .all()
        )
        return row["snapshot"] | dict(
            id=oid, status=row["status"], created_at=row["created_at"], history=[dict(x) for x in events]
        )


async def cancel_order(db, uid: UUID, oid: UUID):
    with span("commerce.cancel_order"):
        from app.simulator.worker import advance

        row = (
            (
                await db.execute(
                    select(orders).where(orders.c.id == oid, orders.c.user_id == uid).with_for_update()
                )
            )
            .mappings()
            .first()
        )
        if not row:
            raise HTTPException(404, "Order not found")
        status = await advance(db, row)
        require(status in ("PLACED", "ACCEPTED"), "Too late to cancel")
        await db.execute(update(orders).where(orders.c.id == oid).values(status="CANCELLED"))
        await db.execute(insert(history).values(order_id=oid, status="CANCELLED"))
        return await track_order(db, uid, oid)
