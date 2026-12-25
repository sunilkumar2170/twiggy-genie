from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from scripts import release_scan


@pytest.fixture
def sample_repo(monkeypatch):
    with TemporaryDirectory(prefix="twiggy-scan-") as directory:
        root = Path(directory)
        monkeypatch.setattr(release_scan, "root", root)
        release_scan.git("init", "-q")
        yield root


def test_scan_checks_index_and_builds_without_printing_values(sample_repo, capsys):
    git = release_scan.git
    (sample_repo / ".gitignore").write_text(
        ".env*\n.venv/\nnode_modules/\n.local/\n*.tmp\n*.key\n.next*/\n"
    )
    sample = "sample-only-" + "a" * 24
    (sample_repo / ".env").write_text("EXAMPLE_SECRET=" + sample)
    source = sample_repo / "example.txt"
    source.write_text(sample)
    git("add", "example.txt")
    source.write_text("clean working copy")
    verify = sample_repo / "frontend/.next-verify/static"
    verify.mkdir(parents=True)
    (verify / "chunk.js").write_text(sample)
    with pytest.raises(SystemExit, match="1"):
        release_scan.scan(require_build=True)
    output = capsys.readouterr().out
    assert "staged example.txt" in output
    assert "chunk.js" in output
    assert "Missing frontend/.next/static" in output
    assert sample not in output

    git("add", "example.txt")
    (verify / "chunk.js").write_text("clean")
    production = sample_repo / "frontend/.next/static"
    production.mkdir(parents=True)
    (production / "chunk.js").write_text("clean")
    release_scan.scan(require_build=True)
    assert "possible matches 0" in capsys.readouterr().out
