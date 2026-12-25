"""Launch and clean up only isolated local browser verification servers."""

import os
import socket
import subprocess
import sys
import time

import httpx

from app.core.config import ROOT, settings
from scripts.check_persistence import start, stop


def run():
    if (
        settings.database_url.get_secret_value()
        != "postgresql+psycopg://postgres@127.0.0.1:55432/twiggy_verify"
    ):
        raise RuntimeError("Only local twiggy_verify permitted")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 3100))
    frontend = ROOT.parent / "frontend"
    origin = "http://localhost:3100"
    os.environ.update(
        SITE_ORIGIN=origin,
        TWIGGY_LOCAL="1",
        FRONTEND_URL=origin,
        TWIGGY_VERIFY=os.environ.get("TWIGGY_VERIFY", "1"),
        INTERNAL_API_URL="http://127.0.0.1:8100",
        PLAYWRIGHT_BASE_URL=origin,
        GEMINI_ENABLED="false",
        EMBEDDING_PROVIDER="off",
        NEXT_TELEMETRY_DISABLED="1",
    )
    (ROOT.parent / ".local").mkdir(exist_ok=True)
    with (ROOT.parent / ".local" / "browser-services.log").open("a") as log:
        ui = subprocess.Popen(
            ["node", "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", "3100"],
            cwd=frontend,
            stdout=log,
            stderr=log,
        )
        try:
            for _ in range(75):
                if ui.poll() is not None:
                    raise RuntimeError("Test UI stopped")
                try:
                    if httpx.get(origin, timeout=4).is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(1)
            else:
                raise RuntimeError("UI not ready")
            if "--persistence" in sys.argv:
                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "scripts.check_persistence",
                        *(["--account"] if "--account" in sys.argv else []),
                    ],
                    check=True,
                )
                return
            api = start(log)
            try:
                if "--benchmark" in sys.argv:
                    subprocess.run(["node", "tests/benchmark.mjs"], cwd=frontend, check=True)
                    return
                subprocess.run(
                    ["node", "node_modules/@playwright/test/cli.js", "test", *sys.argv[1:]],
                    cwd=frontend,
                    check=True,
                )
            finally:
                stop(api)
        finally:
            stop(ui)


if __name__ == "__main__":
    run()
