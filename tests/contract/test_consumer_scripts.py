from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from paper_crawler.legacy.importer import emit_from_legacy

PAPERS_REPO = Path(os.environ.get("PAPERS_REPO", "/Users/ajeetkumar/Desktop/GitHub/papers"))
SCRIPTS = PAPERS_REPO / "scripts"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.skipif(not (SCRIPTS / "build-index.mjs").exists(), reason="consumer scripts not found")
def test_consumer_prebuild_scripts_accept_emitted_data(legacy_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "public" / "data"
    emit_from_legacy(legacy_dir, out)
    (tmp_path / "public").mkdir(exist_ok=True)

    for script in ("build-index.mjs", "build-feed.mjs", "build-seo.mjs"):
        result = subprocess.run(
            ["node", str(SCRIPTS / script)],
            cwd=tmp_path,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"{script} failed:\n{result.stderr}"

    assert (tmp_path / "public" / "data" / "index.json").exists()
    assert (tmp_path / "public" / "feed.xml").exists()
    assert (tmp_path / "public" / "sitemap.xml").exists()
