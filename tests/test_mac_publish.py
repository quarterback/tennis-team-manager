"""Run the Mac release step offline with two builds finishing in reverse order."""
from pathlib import Path
import shutil
import subprocess
from textwrap import dedent

import pytest


@pytest.mark.skipif(not shutil.which("bash"), reason="The release step runs in Bash")
def test_mac_downloads_do_not_regress(tmp_path):
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/desktop-mac.yml"
    publish = workflow.read_text(encoding="utf-8").split("\n  publish:\n", 1)[1]
    assert "group: mac-beta-1" in publish
    assert "cancel-in-progress: false" in publish
    assert "queue: max" in publish
    step = dedent(publish.split("        run: |\n", 1)[1])
    stub = """
    gh() {
      if [[ "$1" == api ]]; then
        [[ "$2" == repos/test/game/git/ref/heads/desktop-mac ]] || return 1
        [[ "$HEAD_SHA" != unavailable ]] || return 1
        echo "$HEAD_SHA"
      else
        echo "$GITHUB_SHA $1 $2" >> ../calls
      fi
    }
    """
    for sha, head in [("new", "new"), ("old", "new"), ("retry", "unavailable")]:
        work = tmp_path / sha
        for chip in ("Apple-Silicon", "Intel"):
            folder = work / "zips" / f"Play-to-Clinch-{chip}"
            folder.mkdir(parents=True)
            (folder / "build.zip").touch()
        result = subprocess.run(
            ["bash", "-c", dedent(stub) + step], cwd=work,
            env={"GH_REPO": "test/game", "GITHUB_SHA": sha, "HEAD_SHA": head},
            capture_output=True, text=True,
        )
        assert (result.returncode == 0) == (head != "unavailable"), result.stderr

    assert (tmp_path / "calls").read_text().splitlines() == [
        "new release view", "new release upload", "new release edit"
    ]
