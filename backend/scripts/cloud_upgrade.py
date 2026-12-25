"""Explicit, forward-only upgrade for an existing managed catalogue.

Only official menu vectors cross the network. Each batch is insert-only.
"""

import hashlib
import json
import os

from alembic import command
from alembic.config import Config
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from scripts.cloud_check import runtime_url
from scripts.seed import validate


def upgrade():
    runtime = runtime_url()
    admin = make_url(dotenv_values(".env")["DATABASE_URL"].removeprefix("DATABASE_URL="))
    if not (
        admin.host == runtime.host
        and admin.host.endswith(".pooler.supabase.com")
        and admin.username.startswith("postgres.")
        and runtime.username == "twiggy_runtime." + admin.username.split(".", 1)[1]
        and admin.port == runtime.port == 5432
        and admin.database == runtime.database == "postgres"
        and dict(admin.query) == dict(runtime.query) == {"sslmode": "require"}
    ):
        raise ValueError("Unexpected target")
    os.environ["DATABASE_URL"] = admin.render_as_string(hide_password=False)
    from sqlalchemy.dialects.postgresql import insert

    from app.models.v1 import vectors
    from app.search.embedding import content, version

    engine = create_engine(
        admin, hide_parameters=True, connect_args={"connect_timeout": 10, "prepare_threshold": None}
    )
    restaurants, dishes = validate()
    cuisines = {r["id"]: r["cuisine"] for r in restaurants}
    expected = {
        d["id"]: hashlib.sha256(
            content(d | {"cuisine": cuisines[d["restaurant_id"]]}).encode()
        ).hexdigest()
        for d in dishes
    }
    local = create_engine("postgresql+psycopg://postgres@127.0.0.1:55432/twiggy_test")
    with local.connect() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        rows = (
            db.execute(
                text(
                    "SELECT dish_id,model,content_hash,embedding::text FROM twiggy.dish_embeddings WHERE model=:v"
                ),
                {"v": version},
            )
            .mappings()
            .all()
        )
    if len(rows) != 3000 or any(expected.get(r["dish_id"]) != r["content_hash"] for r in rows):
        raise RuntimeError("Unexpected source vectors")
    with engine.connect() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        if not db.connection.driver_connection.info.get_parameters().get("sslmode") == "require":
            raise RuntimeError("TLS required")
        if db.scalar(text("select version_num from twiggy.alembic_version")) not in ("0001", "0002"):
            raise RuntimeError("Unexpected revision")
        remote = (
            db.execute(
                text("""SELECT d.id,d.name,d.veg_type,d.spice_level,d.jain_friendly,d.allergens,r.cuisine
            FROM twiggy.dishes d join twiggy.restaurants r on r.id=d.restaurant_id""")
            )
            .mappings()
            .all()
        )
        if len(remote) != 3000 or any(
            expected.get(r["id"]) != hashlib.sha256(content(r).encode()).hexdigest() for r in remote
        ):
            raise RuntimeError("Catalogue drift")
    print("Verified project, catalogue hashes and required TLS mode", flush=True)
    command.upgrade(Config("alembic.ini"), "0002")
    print("Schema 0002", flush=True)
    with engine.begin() as db:
        db.execute(text("SET LOCAL search_path TO pg_catalog, extensions, public"))
        for i in range(0, len(rows), 200):
            stmt = (
                insert(vectors)
                .values([dict(r) | {"embedding": json.loads(r["embedding"])} for r in rows[i : i + 200]])
                .on_conflict_do_nothing(index_elements=["dish_id", "model"])
            )
            db.execute(stmt)
        if (
            db.scalar(
                text(
                    "SELECT count(*) FROM twiggy.dish_embeddings WHERE model=:v and vector_dims(embedding)=384"
                ),
                {"v": version},
            )
            != 3000
        ):
            raise RuntimeError("Incomplete vectors")
    print("Verified 3000 versioned 384-dimensional vectors")


if __name__ == "__main__":
    try:
        upgrade()
    except Exception as exc:
        print(type(exc).__name__, getattr(getattr(exc, "orig", None), "sqlstate", None))
        raise SystemExit(1) from None
