from alembic import op
from sqlalchemy import text

from app.models.v1 import metadata

revision = "0001"
down_revision = None


def upgrade():
    conn = op.get_bind()
    conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    schema = conn.scalar(
        text(
            "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='vector'"
        )
    )
    conn.execute(
        text("SELECT set_config('search_path', 'pg_catalog,' || quote_ident(:schema),true)"),
        {"schema": schema},
    )
    metadata.create_all(conn, checkfirst=False)
    conn.execute(text("REVOKE ALL ON SCHEMA twiggy FROM PUBLIC"))
    for t in metadata.sorted_tables:
        conn.execute(text(f"ALTER TABLE twiggy.{t.name} ENABLE ROW LEVEL SECURITY"))
        conn.execute(text(f"REVOKE ALL ON twiggy.{t.name} FROM PUBLIC"))
    for role in ("anon", "authenticated", "service_role"):
        if conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname=:r"), {"r": role}):
            conn.execute(text(f"REVOKE ALL ON SCHEMA twiggy FROM {role}"))
            conn.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA twiggy FROM {role}"))


def downgrade():
    raise RuntimeError("Forward-only. Prepare a reviewed repair migration.")
