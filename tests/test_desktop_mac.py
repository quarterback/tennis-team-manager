"""Each mode needs its own process. Never import the game with a real save."""
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("mode", ["college", "lab"])
def test_desktop_game(tmp_path, mode):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path), HOME=str(tmp_path),
               USERPROFILE=str(tmp_path), LOCALAPPDATA=str(tmp_path / "Local"), TENNIS_DB_PATH="/invalid/ignore.db",
               JHSAA_LAB_MODE="1", JHSAA_LAB_DEV_OVERRIDE="1", PTC_NO_BOOT_WARM="1")
    subprocess.run([sys.executable, "-c", PROBE, mode], env=env, check=True,
                   cwd=Path(__file__).resolve().parents[1], timeout=90)


PROBE = """
import os, sys
from pathlib import Path
from desktop_game import game_app, support
mode = sys.argv[1]
app = game_app(mode)
from app import world, clinch
assert 'JHSAA_LAB_DEV_OVERRIDE' not in os.environ
assert os.environ['GEN_WORKERS'] == '1'
assert clinch.SITE.is_relative_to(support())
lab = mode == 'lab'
db = Path.home()/'.tennis-team-manager/jhsaa_lab.db' if lab else support()/'tennis.db'
assert db.is_file() and Path(world.WORLD_DB) == db
client = app.test_client()
r = client.get('/jhsaa-lab' if lab else '/', follow_redirects=True)
assert r.status_code == 200
assert (b'<h1>High school tennis</h1>' if lab else b'Start your league') in r.data
assert b'<svg' in client.get('/static/assets/logo-mark.svg').data
if lab:
    assert b'/world/advance' not in r.data and b'/world/new' not in r.data
    assert client.post('/world/new').status_code == 403
    assert client.post('/world/advance').status_code == 403
    assert client.get('/start').location == '/jhsaa-lab'
else:
    assert b'/world/new' in r.data and b'/world/advance' not in r.data
assert len(list(Path.home().rglob('*.db'))) == 1
"""
