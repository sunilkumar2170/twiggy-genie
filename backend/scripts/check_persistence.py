"""Run against a dedicated test UI on 3100 pointing at 8100. Own the test API process."""

import json
import os
import socket
import subprocess
import sys
import time
from uuid import UUID

import httpx
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import ROOT, settings


def start(log):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 8100))
    child = subprocess.Popen(
        [sys.executable, "-m", "scripts.serve"],
        cwd=ROOT,
        env={**os.environ, "PORT": "8100", "LANGSMITH_TRACING": "false"},
        stdout=log,
        stderr=log,
    )
    try:
        for _ in range(60):
            if child.poll() is not None:
                break
            try:
                if httpx.get("http://127.0.0.1:8100/health/db", timeout=3).is_success:
                    return child
            except httpx.HTTPError:
                pass
            time.sleep(1)
        raise RuntimeError("Test server did not become ready")
    except BaseException:
        stop(child)
        raise


def stop(child):
    if child.poll() is None:
        # The Windows venv launcher owns a child interpreter.
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill.exe", "/T", "/F", "/PID", str(child.pid)],
                check=True,
                stdout=subprocess.DEVNULL,
            )
        else:
            child.terminate()
        child.wait(timeout=15)


def main():
    url = make_url(settings.database_url.get_secret_value())
    if url.host != "127.0.0.1" or url.database != "twiggy_verify" or url.query or url.port != 55432:
        raise RuntimeError("Use local twiggy_verify on 55432")
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "EVAL_TOKEN_SECRET")}
    if "--account" in sys.argv:
        config = dotenv_values(ROOT / ".env.local")
        for key in ("TWIGGY_TEST_EMAIL", "TWIGGY_TEST_PASSWORD"):
            if not config.get(key):
                raise RuntimeError("Missing " + key)
            env[key] = config[key]
    else:
        env.pop("TWIGGY_TEST_EMAIL", None)
        env.pop("TWIGGY_TEST_PASSWORD", None)
    engine = create_engine(url, hide_parameters=True)
    with (ROOT.parent / ".local" / "persistence.log").open("a") as log:
        api = start(log)
        try:
            with subprocess.Popen(
                ["node", "tests/persistence.mjs"],
                cwd=ROOT.parent / "frontend",
                env=env,
                text=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            ) as browser:
                try:
                    for message in browser.stdout:
                        data = json.loads(message)
                        with engine.connect() as conn:
                            row = conn.execute(
                                text("""
                            SELECT current_database(), p.provider, i.dish_id, i.quantity
                            FROM twiggy.profiles p JOIN twiggy.carts c ON c.user_id=p.id
                            JOIN twiggy.cart_items i ON i.cart_id=c.id
                            WHERE p.id=:user AND i.id=:line
                            """),
                                {"user": UUID(data["user"]), "line": UUID(data["line"])},
                            ).one()
                            assert row.dish_id == data["dish"] and row.quantity == 1
                            print(data["action"], tuple(row), flush=True)
                        if data["action"] == "restart":
                            stop(api)
                            api = start(log)
                        browser.stdin.write("ok\n")
                        browser.stdin.flush()
                finally:
                    browser.stdin.close()
                if browser.wait(timeout=20):
                    raise RuntimeError("Browser persistence check failed")
        finally:
            stop(api)
            engine.dispose()


if __name__ == "__main__":
    main()
