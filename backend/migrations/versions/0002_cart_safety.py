"""Additional private state. No existing rows or baseline models are rewritten."""

from alembic import op
from sqlalchemy import text

revision = "0002"
down_revision = "0001"


def upgrade():
    db = op.get_bind()
    db.execute(text("SET LOCAL lock_timeout = '4s'"))
    db.execute(
        text("""CREATE TABLE twiggy.cart_rules (
        cart_id uuid PRIMARY KEY REFERENCES twiggy.carts(id), rules jsonb NOT NULL DEFAULT '{}')""")
    )
    db.execute(
        text("""CREATE TABLE twiggy.group_rooms (
        id uuid PRIMARY KEY, owner_id uuid NOT NULL REFERENCES twiggy.profiles(id),
        invite_hash text NOT NULL UNIQUE, expires_at timestamptz NOT NULL,
        restaurant_id text REFERENCES twiggy.restaurants(id),
        participants jsonb NOT NULL, finalized boolean NOT NULL DEFAULT false)""")
    )
    for name in ("cart_rules", "group_rooms"):
        db.execute(text(f"ALTER TABLE twiggy.{name} ENABLE ROW LEVEL SECURITY"))
        db.execute(text(f"REVOKE ALL ON twiggy.{name} FROM PUBLIC"))
        for role in ("anon", "authenticated", "service_role"):
            if db.scalar(text("SELECT 1 FROM pg_roles WHERE rolname=:name"), {"name": role}):
                db.execute(text(f"REVOKE ALL ON twiggy.{name} FROM {role}"))
        if db.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='twiggy_runtime'")):
            db.execute(text(f"GRANT SELECT, INSERT, UPDATE ON twiggy.{name} TO twiggy_runtime"))
            db.execute(
                text(
                    f"CREATE POLICY backend_access ON twiggy.{name} TO twiggy_runtime USING (true) WITH CHECK (true)"
                )
            )
    db.execute(text("CREATE INDEX chat_turns ON twiggy.chat_messages(session_id,created_at DESC)"))
    db.execute(text("CREATE INDEX room_owner ON twiggy.group_rooms(owner_id)"))
    # Resolve the name PostgreSQL assigned to the inline constraint on the original schema.
    name = db.scalar(
        text(
            """SELECT quote_ident(conname) FROM pg_constraint WHERE conrelid='twiggy.preferences'::regclass AND contype='c' AND pg_get_constraintdef(oid) LIKE '%spice_preference%'"""
        )
    )
    if name:
        db.execute(
            text(
                f"ALTER TABLE twiggy.preferences DROP CONSTRAINT {name}, ADD CONSTRAINT preference_ranges CHECK (diet IN ('veg','jain','nonveg','eggetarian') AND budget>0 AND spice_preference BETWEEN 0 AND 5)"
            )
        )


def downgrade():
    raise RuntimeError("Forward-only migration")
