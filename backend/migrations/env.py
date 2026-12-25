from alembic import context
from sqlalchemy import create_engine, inspect, text

from app.core.config import settings
from app.models.v1 import metadata

settings.validate_database()
with create_engine(
    settings.database_url.get_secret_value(), hide_parameters=True, connect_args={"connect_timeout": 8}
).begin() as conn:
    tables = inspect(conn).get_table_names(schema="twiggy")
    if tables and "alembic_version" not in tables:
        raise RuntimeError("Unmanaged twiggy tables. Review before proceeding.")
    print("Preflight: existing twiggy table count", len(tables))
    conn.execute(text("CREATE SCHEMA IF NOT EXISTS twiggy"))
    context.configure(
        connection=conn, target_metadata=metadata, version_table_schema="twiggy", include_schemas=True
    )
    with context.begin_transaction():
        context.run_migrations()
