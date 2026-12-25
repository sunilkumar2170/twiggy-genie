"""Scan reachable Git history, staged changes, working files and browser bundles.
Only print filenames and counts. This heuristic does not certify a repository as secret-free.
"""

import argparse
import re
import subprocess
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

root = Path(__file__).resolve().parents[2]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=root)


def scan(*, require_build=False):
    patterns = [
        rb"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----",
        rb"AIza[A-Za-z0-9_-]{35}",
        rb"(?:gh[pousr]_|github_pat_|sk-proj-|lsv2_pt_|sb_secret_|sbp_|rnd_|vcp_|vercel_)[a-zA-Z0-9_-]{20,}",
        rb"eyJ[\w-]{15,}\.eyJ[\w-]{15,}\.[\w-]{15,}",
        rb"postgres(?:ql)?(?:\+psycopg)?://[^:\s/]+:(?!YOUR_|%LOCAL_DB_PASSWORD%@|\$\{)[^@/\s]{8,}@",
        b"AKIA[A-Z0-9]{16}",
    ]
    signatures = [re.compile(p) for p in patterns]
    values = set()
    for file in (
        root / ".env",
        root / "frontend/.env.local",
        root / "backend/.env",
        root / "backend/.env.local",
        root / "backend/.env.cloud",
    ):
        for key, value in dotenv_values(file).items():
            if key == "DATABASE_URL" and value:
                value = make_url(value.removeprefix("DATABASE_URL=")).password
            if (
                value
                and len(value) >= 8
                and not value.startswith("YOUR_")
                and any(s in key for s in ("KEY", "SECRET", "PASSWORD", "TEST_EMAIL", "DATABASE_URL"))
            ):
                values.add(value.encode())
    issues = []

    def inspect(name, data):
        if any(x in data for x in values) or any(p.search(data) for p in signatures):
            issues.append(name)

    files = git("ls-files", "--cached", "--others", "--exclude-standard", "-z").decode().split("\0")[:-1]
    for name in files:
        if (root / name).is_file() and not (root / name).is_symlink():
            inspect(name, (root / name).read_bytes())
    # An unstaged fix can hide a credential that would still be committed.
    staged = git("diff", "--cached", "--name-only", "--no-renames", "--diff-filter=AMT", "-z")
    staged = staged.decode().split("\0")[:-1]
    for name in staged:
        inspect("staged " + name, git("cat-file", "blob", ":" + name))
    commits = git("rev-list", "--all").decode().splitlines()
    for commit in commits:
        inspect(commit[:7], git("cat-file", "commit", commit))
    # Scan unique blobs directly, including binary files and merge-only changes.
    objects = git("rev-list", "--objects", "--all", "--reflog", "--no-object-names")
    stream = subprocess.check_output(["git", "cat-file", "--batch"], input=objects, cwd=root)
    offset = 0
    while offset < len(stream):
        end = stream.index(b"\n", offset)
        oid, kind, size = stream[offset:end].split()
        offset = end + 1
        if kind in (b"blob", b"commit", b"tag"):
            inspect(oid[:10].decode(), stream[offset : offset + int(size)])
        offset += int(size) + 1
    assets = list((root / "frontend" / ".next" / "static").rglob("*.js"))
    if require_build and not assets:
        issues.append("Missing frontend/.next/static JavaScript bundles")
    assets.extend((root / "frontend" / ".next-verify" / "static").rglob("*.js"))
    for f in assets:
        inspect(str(f.relative_to(root)), f.read_bytes())
    for name in [
        "backend/.env",
        "backend/.env.cloud",
        "backend/.env.local",
        "frontend/.env.local",
        "backend/.venv/pyvenv.cfg",
        "frontend/node_modules/react/package.json",
        ".local/test-data/PG_VERSION",
        ".local/test.log",
        "tmp.tmp",
        "private.key",
    ]:
        check = subprocess.run(["git", "check-ignore", "--quiet", name], cwd=root)
        if check.returncode == 1:
            issues.append(name)
        else:
            check.check_returncode()
    print(
        "Candidates",
        len(files),
        "staged",
        len(staged),
        "commits",
        len(commits),
        "browser bundles",
        len(assets),
        "possible matches",
        len(issues),
    )
    if issues:
        print(*issues, sep="\n")
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--require-build", action="store_true", help="Require production browser bundles"
    )
    scan(**vars(parser.parse_args()))
