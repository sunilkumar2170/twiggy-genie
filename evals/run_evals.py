"""Launch from project root with backend's interpreter and isolated database URL."""
from pathlib import Path
import subprocess
import sys

if __name__=="__main__":
    raise SystemExit(subprocess.call([sys.executable,"-m","scripts.score",*sys.argv[1:]],cwd=Path(__file__).resolve().parents[1]/"backend"))
