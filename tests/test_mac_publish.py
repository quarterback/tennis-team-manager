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
      if [[ "$1" == api && "$2" == -X ]]; then
        echo "$GITHUB_SHA tag $4" >> ../calls                 # the entry's tag is moved
      elif [[ "$1" == api ]]; then
        [[ "$2" == repos/test/game/git/ref/heads/main ]] || return 1
        [[ "$HEAD_SHA" != unavailable ]] || return 1
        echo "$HEAD_SHA"
      elif [[ "$1 $2 ${3:-}" == "release view --json" ]]; then
        echo 9.99                                              # the release marked Latest
      elif [[ "$1 $2 ${4:-}" == "release view --json" ]]; then
        echo "$LATEST_HAS"                                     # the files it already holds
      else
        echo "$GITHUB_SHA $1 $2 ${3:-}" >> ../calls
      fi
    }
    """

    def run(sha, head, **extra):
        work = tmp_path / sha
        for chip in ("Apple-Silicon", "Intel"):
            folder = work / "zips" / f"Play-to-Clinch-{chip}"
            folder.mkdir(parents=True)
            (folder / "build.zip").touch()
        env = {"GH_REPO": "test/game", "GITHUB_SHA": sha, "HEAD_SHA": head,
               "GITHUB_REF_NAME": "main", "LATEST_HAS": "", **extra}
        return subprocess.run(["bash", "-c", dedent(stub) + step], cwd=work, env=env,
                              capture_output=True, text=True)

    for sha, head in [("new", "new"), ("old", "new"), ("retry", "unavailable")]:
        result = run(sha, head)
        assert (result.returncode == 0) == (head != "unavailable"), result.stderr
    # A newer build: the release marked Latest already has its files and keeps them.
    assert run("newer", "newer", LATEST_HAS="Play-to-Clinch-Mac-Apple-Silicon.zip Play-to-Clinch-Mac-Intel.zip").returncode == 0
    # A release Ron publishes gets the build made from it, and nothing else changes.
    assert run("tagged", "other", GITHUB_EVENT_NAME="release", RELEASE_TAG="6.00").returncode == 0

    assert (tmp_path / "calls").read_text().splitlines() == [
        "new release view mac-beta-1", "new release upload mac-beta-1", "new release edit mac-beta-1",
        "new tag repos/test/game/git/refs/tags/mac-beta-1", "new release upload 9.99",
        "newer release view mac-beta-1", "newer release upload mac-beta-1", "newer release edit mac-beta-1",
        "newer tag repos/test/game/git/refs/tags/mac-beta-1",
        "tagged release upload 6.00",
    ]
