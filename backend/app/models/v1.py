"""Immutable baseline shared with Alembic 0001. Add changes in a new revision."""

from uuid import uuid4

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

metadata = sa.MetaData(schema="twiggy")
T = sa.Text
Int = sa.Integer
U = sa.Uuid
Z = sa.DateTime(timezone=True)
check = sa.CheckConstraint
unique = sa.UniqueConstraint


def col(name, kind=T, *args, **kw):
    return sa.Column(name, kind, *args, nullable=kw.pop("nullable", False), **kw)


def fk(name, target, kind=U):
    return col(name, kind, sa.ForeignKey("twiggy." + target + ".id"), index=True)


def table(name, *fields, external=False):
    return sa.Table(
        name,
        metadata,
        col("id", T if external else U, primary_key=True, default=None if external else uuid4),
        col("created_at", Z, server_default=sa.func.now()),
        *fields,
    )


users = table(
    "profiles",
    col("provider"),
    col("subject", U),
    col("email", nullable=True),
    col("full_name", default=""),
    unique("provider", "subject"),
    check("provider IN ('supabase','eval')"),
)


def owner():
    return fk("user_id", "profiles")


addresses = table(
    "addresses",
    owner(),
    unique("user_id"),
    col("address", default=""),
    col("city"),
    col("lat", sa.Float, nullable=True),
    col("lng", sa.Float, nullable=True),
    check("(lat IS NULL)=(lng IS NULL) AND lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180"),
)
prefs = table(
    "preferences",
    owner(),
    unique("user_id"),
    col("diet"),
    col("allergens", ARRAY(T)),
    col("budget", Int, nullable=True),
    col("preferred_cuisines", ARRAY(T)),
    col("spice_preference", Int, nullable=True),
    check(
        "diet IN ('veg','jain','nonveg','eggetarian') AND budget>0 AND spice_preference BETWEEN 1 AND 5"
    ),
)
memory = table("preference_history", owner(), col("preferences", JSONB))
restaurants = table(
    "restaurants",
    col("name"),
    col("city", index=True),
    col("cuisine", index=True),
    col("description"),
    col("lat", sa.Float),
    col("lng", sa.Float),
    col("rating", sa.Float),
    col("open_hours"),
    col("is_open", sa.Boolean),
    col("price_band", Int),
    check(
        "rating BETWEEN 0 AND 5 AND price_band BETWEEN 1 AND 4 AND lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180"
    ),
    external=True,
)
dishes = table(
    "dishes",
    fk("restaurant_id", "restaurants", T),
    col("name"),
    col("veg_type"),
    col("jain_friendly", sa.Boolean),
    col("spice_level", Int),
    col("allergens", ARRAY(T)),
    col("price", Int, index=True),
    col("prep_minutes", Int),
    col("rating", sa.Float),
    col("document", sa.dialects.postgresql.TSVECTOR),
    check(
        "veg_type IN ('veg','egg','nonveg') AND price>0 AND prep_minutes>0 AND rating BETWEEN 0 AND 5 AND spice_level BETWEEN 0 AND 5"
    ),
    external=True,
)
sa.Index("dish_search", dishes.c.document, postgresql_using="gin")
sa.Index("dish_allergens", dishes.c.allergens, postgresql_using="gin")
vectors = table(
    "dish_embeddings",
    fk("dish_id", "dishes", T),
    col("model"),
    col("content_hash"),
    col("embedding", Vector()),
    unique("dish_id", "model"),
)
carts = table("carts", owner(), unique("user_id"), col("revision", Int, default=0), check("revision>=0"))
lines = table(
    "cart_items",
    fk("cart_id", "carts"),
    fk("dish_id", "dishes", T),
    col("quantity", Int),
    unique("cart_id", "dish_id"),
    check("quantity BETWEEN 1 AND 50"),
)
confirmations = table(
    "order_confirmations",
    owner(),
    fk("cart_id", "carts"),
    col("revision", Int),
    col("digest", unique=True),
    col("snapshot", JSONB),
    col("expires_at", Z, index=True),
    col("used", sa.Boolean, default=False),
)
states = "status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')"
orders = table(
    "orders",
    owner(),
    fk("restaurant_id", "restaurants", T),
    fk("confirmation_id", "order_confirmations"),
    unique("confirmation_id"),
    col("request_key", U),
    unique("user_id", "request_key"),
    col("status", index=True),
    check(states),
    col("total", Int),
    check("total>0"),
    col("snapshot", JSONB),
)
sa.Index("user_orders", orders.c.user_id, orders.c.created_at)
items = table(
    "order_items",
    fk("order_id", "orders"),
    fk("dish_id", "dishes", T),
    col("quantity", Int),
    col("price", Int),
    check("price>0 AND quantity BETWEEN 1 AND 50"),
    unique("order_id", "dish_id"),
)
history = table(
    "order_status_history",
    fk("order_id", "orders"),
    col("status"),
    check(states),
    unique("order_id", "status"),
)
sessions = table("conversation_sessions", owner())
messages = table(
    "chat_messages",
    fk("session_id", "conversation_sessions"),
    col("role"),
    col("body"),
    check("role IN ('user','assistant','tool')"),
)
limits = table(
    "rate_limits", col("bucket", unique=True), col("hits", Int), col("expires_at", Z, index=True)
)
