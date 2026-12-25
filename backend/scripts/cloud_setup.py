"""Explicit first installation only. Never run at application startup."""

import os
import secrets
from pathlib import Path

from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from scripts.cloud_check import project
from scripts.seed import seed


def install():
    url = make_url(dotenv_values(".env")["DATABASE_URL"].removeprefix("DATABASE_URL="))
    if (
        not url.host.endswith(".pooler.supabase.com")
        or url.username != "postgres." + project()
        or url.database != "postgres"
        or url.port != 5432
        or dict(url.query) != {"sslmode": "require"}
    ):
        raise ValueError("Wrong target")
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    engine = create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 12})
    with engine.begin() as db:
        if (
            db.scalar(
                text(
                    "select to_regnamespace('twiggy') is not null or to_regrole('twiggy_runtime') is not null"
                )
            )
            or Path(".env.cloud").exists()
        ):
            raise RuntimeError("Already configured or conflict")
        db.execute(text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions"))
    print("Vector enabled")
    command.upgrade(Config("alembic.ini"), "head")
    print("Migration applied")
    seed(url)
    configure_role(engine, url)


def configure_role(engine, url):
    password = secrets.token_urlsafe(40)
    runtime = url.set(username="twiggy_runtime." + project(), password=password)
    with engine.begin() as db:
        db.exec_driver_sql(
            Path("scripts/runtime_role.sql").read_text(), execution_options={"no_parameters": True}
        )
        db.execute(text("GRANT USAGE ON SCHEMA extensions TO twiggy_runtime"))
        db.execute(text("ALTER ROLE twiggy_runtime SET search_path TO pg_catalog, extensions, public"))
        db.exec_driver_sql("ALTER ROLE twiggy_runtime LOGIN PASSWORD '" + password + "'")
        with Path(".env.cloud").open("x", encoding="utf8") as out:
            out.write("DATABASE_URL=" + runtime.render_as_string(hide_password=False) + "\n")
    print("Restricted runtime configured")


if __name__ == "__main__":
    try:
        install()
    except Exception as e:
        print(type(e).__name__, getattr(getattr(e, "orig", None), "sqlstate", None))
        raise SystemExit(1) from None
