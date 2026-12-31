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


def test_the_first_screen_is_the_game_not_a_system_prompt():
    """The desktop game opens on its own first screen (picture, name, the two
    games) in the game window. It used to be a native dialog box in front of
    the window. The chooser reads only static files, so it needs no save."""
    from http.client import HTTPConnection
    import contextlib
    import desktop_game
    assert not hasattr(desktop_game, "choose_mode")
    with desktop_game.picker(port=47859) as (url, pick):
        with contextlib.closing(HTTPConnection("127.0.0.1", 47859, timeout=20)) as conn:
            def get(path, **headers):
                conn.request("GET", path, headers=headers)
                r = conn.getresponse()
                return r.status, r.read().decode("utf-8", "replace")
            status, body = get("/")
            assert status == 200 and "College tennis" in body and "High school tennis" in body
            assert get("/static/assets/logo-mark-white.svg")[0] == 200
            assert get("/static/css/tokens/fonts.css")[0] == 200
            assert get("/static/../../desktop_game.py")[0] == 404       # stays inside static
            assert get("/", Host="example.com")[0] == 403               # local game only
            assert pick.mode is None and not pick.chosen.is_set()
            assert get("/pick/lab")[0] == 200
            assert pick.mode == "lab" and pick.chosen.is_set()


def test_the_first_screen_serves_files_through_a_symlinked_bundle(tmp_path, monkeypatch):
    """A Mac .app keeps its data in Resources and symlinks it from Frameworks.
    The chooser must serve static files reached through that link; it once
    answered 404 for every one of them, which the packaged smoke test caught."""
    from http.client import HTTPConnection
    import contextlib
    import desktop_game
    real = Path(desktop_game.__file__).resolve().parent
    fake = tmp_path / "Frameworks"
    (fake / "app" / "web").mkdir(parents=True)
    (fake / "app" / "web" / "static").symlink_to(real / "app" / "web" / "static", target_is_directory=True)
    monkeypatch.setattr(desktop_game, "__file__", str(fake / "desktop_game.py"))
    with desktop_game.picker(port=47858):
        with contextlib.closing(HTTPConnection("127.0.0.1", 47858, timeout=20)) as conn:
            conn.request("GET", "/static/css/tokens/fonts.css")
            r = conn.getresponse()
            assert r.status == 200 and b"font-face" in r.read()


def test_about_details_come_from_one_file(tmp_path, monkeypatch):
    """about.json feeds the credits page, the Mac About panel and the Windows
    file details. A Mac app with no version set shows 0.0.0, which it did."""
    import importlib.util
    import json
    import plistlib
    spec = importlib.util.spec_from_file_location(
        "about_tool", Path(__file__).resolve().parents[1] / "desktop" / "about.py")
    about = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(about)
    monkeypatch.setenv("GITHUB_RUN_NUMBER", "41")
    made = about.write(str(tmp_path))
    info = made["info"]
    assert info["build"] == 41 and info["version"].count(".") == 2 and info["version"] != "0.0.0"
    assert json.loads(Path(made["paths"]["info"]).read_text())["version"] == info["version"]
    for block in made["about"]["credits"]:
        assert block["title"] in Path(made["paths"]["credits"]).read_text()
    assert info["version"] in Path(made["paths"]["winver"]).read_text(encoding="utf-8")
    plist = tmp_path / "Info.plist"
    plist.write_bytes(plistlib.dumps({"CFBundleShortVersionString": "0.0.0"}))
    about.stamp_plist(str(plist), made["about"], info)
    assert plistlib.loads(plist.read_bytes())["CFBundleShortVersionString"] == info["version"]
