"""Read-only preflight before switching off a working local API."""

from urllib.parse import urlparse

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def project():
    host = urlparse(dotenv_values(".env").get("SUPABASE_URL", "")).hostname
    if not host or not host.endswith(".supabase.co"):
        raise ValueError("Missing Supabase project")
    return host.split(".")[0]


def runtime_url():
    target = make_url(dotenv_values(".env.cloud").get("DATABASE_URL", ""))
    if not (
        target.username == "twiggy_runtime." + project()
        and target.host
        and target.host.endswith(".pooler.supabase.com")
        and target.port == 5432
        and target.database == "postgres"
        and target.drivername == "postgresql+psycopg"
        and dict(target.query) == {"sslmode": "require"}
    ):
        raise ValueError("Invalid cloud runtime configuration")
    return target


def check():
    engine = create_engine(runtime_url(), hide_parameters=True, connect_args={"connect_timeout": 10})
    with engine.connect() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        row = db.execute(
            text("""SELECT current_user='twiggy_runtime',
             (select count(*) from twiggy.restaurants),(select count(*) from twiggy.dishes),
             (select count(distinct city) from twiggy.restaurants),
             (select count(*) from twiggy.dish_embeddings),
             (select count(*) from pg_class where relnamespace='twiggy'::regnamespace and relrowsecurity),
             (select count(*) from pg_constraint where connamespace='twiggy'::regnamespace and contype='f' and convalidated),
             has_schema_privilege('anon','twiggy','USAGE'),has_schema_privilege('authenticated','twiggy','USAGE'),
             exists(select from pg_extension where extname='vector'),
             to_regclass('twiggy.cart_rules') is not null and to_regclass('twiggy.group_rooms') is not null,
             (select rolbypassrls from pg_roles where rolname=current_user)""")
        ).one()
        print(
            "Cloud runtime, venues, dishes, cities, vectors, RLS, FKs, anon, authenticated, vector extension, v2, bypass",
            tuple(row),
        )
        if not (
            tuple(row[:4]) == (True, 120, 3000, 6)
            and row[5] >= 18
            and row[6] >= 21
            and not row[7]
            and not row[8]
            and row[9]
            and row[10]
            and not row[11]
        ):
            raise SystemExit("Cloud schema or permissions need review. Keep local mode active.")
        for name in ("cart_rules", "group_rooms"):
            if not db.scalar(
                text(
                    "select has_table_privilege(current_user,:name,'INSERT') and has_table_privilege(current_user,:name,'UPDATE')"
                ),
                {"name": "twiggy." + name},
            ):
                raise SystemExit("Cloud runtime permissions incomplete")


if __name__ == "__main__":
    try:
        check()
    except Exception as exc:
        print("Cloud check failed", type(exc).__name__)
        raise SystemExit(1) from None
