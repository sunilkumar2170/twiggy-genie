import asyncio
import os
import secrets
import sys

import pytest
from sqlalchemy.engine import make_url

url = os.environ.get("TEST_DATABASE_URL", "")
if url:
    parsed = make_url(url)
    if (
        parsed.host not in ("localhost", "127.0.0.1")
        or parsed.database not in ("twiggy_test", "twiggy_verify")
        or (parsed.database == "twiggy_test" and parsed.port == 55432)
        or parsed.query
    ):
        raise RuntimeError(
            "Use a separate local twiggy_verify database, never the demo cluster's twiggy_test"
        )
os.environ.update(
    DATABASE_URL=url or "postgresql+psycopg://postgres@localhost:1/twiggy_test",
    EVAL_TOKEN_SECRET=secrets.token_urlsafe(48),
    LANGSMITH_TRACING="false",
    SUPABASE_URL="https://example.invalid",
    SUPABASE_PUBLISHABLE_KEY="test",
    EMBEDDING_PROVIDER="off",
)
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@pytest.fixture(scope="session")
def seeded():
    if not url:
        pytest.skip("Set TEST_DATABASE_URL for PostgreSQL integration")
    from scripts.seed import seed

    return seed(url)
