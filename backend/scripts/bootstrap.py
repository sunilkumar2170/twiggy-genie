"""Create a local development configuration exclusively. Never overwrite an existing file."""

import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
path = root / ".env"
if not path.exists():
    with path.open("x", encoding="utf-8") as file:
        file.write(
            (root / ".env.example")
            .read_text()
            .replace("EVAL_TOKEN_SECRET=", "EVAL_TOKEN_SECRET=" + secrets.token_urlsafe(48))
        )
print("Local configuration present. Review backend/.env before starting.")
