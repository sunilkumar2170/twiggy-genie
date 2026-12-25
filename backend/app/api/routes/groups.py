"""Short-lived invitation rooms. Finalization only stages a checked personal basket."""

import json
import secrets
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import text

from app.api.dependencies.auth import current, profile
from app.database.db import database
from app.guardrails.policy import enforce
from app.schemas.requests import Add, Input
from app.services import commerce

router = APIRouter(prefix="/groups")
db_dep = Depends(database, scope="function")
account = Depends(current)


class Invitation(Input):
    invite: str = Field(min_length=40, max_length=64, pattern=r"^[\w-]+$")


class Pick(Input):
    dish_id: str = Field(pattern=r"^D\d{4}$")
    quantity: int = Field(ge=0, le=50, strict=True)


async def room(db, uid, rid=None, invite=None):
    row = (
        (
            await db.execute(
                text("""SELECT * FROM twiggy.group_rooms WHERE expires_at>now() AND NOT finalized
         AND (id=:rid OR invite_hash=:digest) FOR UPDATE"""),
                {"rid": rid, "digest": commerce.digest(invite) if invite else None},
            )
        )
        .mappings()
        .first()
    )
    if not row or (not invite and str(uid) not in row["participants"]):
        raise HTTPException(404, "Group unavailable or invitation expired")
    return dict(row)


async def store(db, r):
    await db.execute(
        text("""UPDATE twiggy.group_rooms SET participants=cast(:p as jsonb),restaurant_id=:rid,
        finalized=:done WHERE id=:id"""),
        dict(p=json.dumps(r["participants"]), rid=r["restaurant_id"], done=r["finalized"], id=r["id"]),
    )


async def details(db, uid, r, validate=False):
    p = r["participants"]
    ids = {k for person in p.values() for k in person["items"]}
    menu = {
        d["dish_id"]: d
        for d in (await db.execute(commerce.menu().where(commerce.dishes.c.id.in_(ids)))).mappings()
    }
    people = []
    for member, data in p.items():
        person = await profile(db, UUID(member)) if validate else None
        choices = []
        for did, n in data["items"].items():
            dish = menu[did]
            if validate:
                enforce(dish, person)
            choices.append(dict(id=did, name=dish["name"], quantity=n, amount=n * dish["price"] // 100))
        total = sum(item["amount"] for item in choices)
        if validate:
            commerce.require(
                not person["budget"] or total <= person["budget"], "A member is over budget"
            )
        people.append(dict(label=data["label"], mine=member == str(uid), items=choices, total=total))
    return dict(
        id=r["id"],
        organizer=uid == r["owner_id"],
        restaurant=r["restaurant_id"],
        expires=r["expires_at"],
        people=people,
    )


@router.post("")
async def create(uid=account, db=db_dep):
    token = secrets.token_urlsafe(32)
    rid = uuid4()
    await db.execute(
        text("""INSERT INTO twiggy.group_rooms(id,owner_id,invite_hash,expires_at,participants)
        VALUES(:id,:owner,:digest,now()+interval '45 minutes',cast(:p as jsonb))"""),
        dict(
            id=rid,
            owner=uid,
            digest=commerce.digest(token),
            p=json.dumps({str(uid): {"label": "Host", "items": {}}}),
        ),
    )
    return {"id": rid, "invite": token}


@router.post("/join")
async def join(data: Invitation, uid=account, db=db_dep):
    r = await room(db, uid, invite=data.invite)
    members = r["participants"]
    if str(uid) not in members:
        commerce.require(len(members) < 12, "Group full")
        commerce.require(
            (await profile(db, uid))["city"] == (await profile(db, r["owner_id"]))["city"],
            "Select the host city first",
        )
        members[str(uid)] = {"label": f"Guest {len(members)}", "items": {}}
        await store(db, r)
    return {"id": r["id"]}


@router.get("/{rid}")
async def read(rid: UUID, uid=account, db=db_dep):
    return await details(db, uid, await room(db, uid, rid))


@router.put("/{rid}/items")
async def set_item(rid: UUID, data: Pick, uid=account, db=db_dep):
    r = await room(db, uid, rid)
    items = r["participants"][str(uid)]["items"]
    if data.quantity:
        dish = (
            (await db.execute(commerce.menu().where(commerce.dishes.c.id == data.dish_id)))
            .mappings()
            .first()
        )
        commerce.require(dish, "Dish unavailable")
        enforce(dish, await profile(db, uid))
        commerce.require(
            r["restaurant_id"] in (None, dish["restaurant_id"]), "Use the group's restaurant"
        )
        r["restaurant_id"] = dish["restaurant_id"]
        items[data.dish_id] = data.quantity
    else:
        items.pop(data.dish_id, None)
        if not any(m["items"] for m in r["participants"].values()):
            r["restaurant_id"] = None
    await store(db, r)
    return await details(db, uid, r)


@router.post("/{rid}/finalize")
async def finalize(rid: UUID, uid=account, db=db_dep):
    r = await room(db, uid, rid)
    if uid != r["owner_id"]:
        raise HTTPException(403, "Only the host can finalize")
    cart = await commerce.lock(db, uid)
    commerce.require(not await commerce.contents(db, cart), "Clear your personal basket first")
    data = await details(db, uid, r, True)
    commerce.require(any(p["items"] for p in data["people"]), "Empty group")
    for p in data["people"]:
        for choice in p["items"]:
            await commerce.add_to_cart(db, uid, Add(dish_id=choice["id"], quantity=choice["quantity"]))
    r["finalized"] = True
    await store(db, r)
    await db.execute(
        text("""INSERT INTO twiggy.cart_rules(cart_id,rules) VALUES (:id,cast(:rules as jsonb))
        ON CONFLICT(cart_id) DO UPDATE SET rules=twiggy.cart_rules.rules || excluded.rules"""),
        dict(id=cart["id"], rules=json.dumps({"group": str(rid)})),
    )
    return {"ready": True}
