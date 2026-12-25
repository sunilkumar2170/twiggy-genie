"""psycopg async on Windows requires a SelectorEventLoop."""

import asyncio
import os
import sys

import uvicorn

if __name__ == "__main__":
    if os.getenv("TWIGGY_CLOUD") == "1":
        from scripts.cloud_check import runtime_url

        try:
            os.environ["DATABASE_URL"] = runtime_url().render_as_string(hide_password=False)
        except Exception:
            raise SystemExit("Invalid cloud runtime configuration") from None
    config = uvicorn.Config(
        "app.main:app", host="127.0.0.1", port=int(os.getenv("PORT", "8000")), access_log=False
    )
    asyncio.run(
        uvicorn.Server(config).serve(),
        loop_factory=asyncio.SelectorEventLoop if sys.platform == "win32" else None,
    )
