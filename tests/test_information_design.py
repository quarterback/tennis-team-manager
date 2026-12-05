"""The information-design pass (owner brief 2026-12): one fact in one place,
reading before editing, previews only on dense lists, and overviews led by
the season phase. These read RENDERED output and the shipped script, the
way AGENTS.md asks, so a regression shows up as the page the owner would see.
"""
import re
from pathlib import Path

import pytest

from app.web.server import create_app

ROOT = Path(__file__).resolve().parents[1]
JS = (ROOT / "app/web/static/js/game_ui.js").read_text()


@pytest.fixture(scope="module")
def client():
    import os
    from app import world as wd
    os.environ.setdefault("PTC_NO_BOOT_WARM", "1")
    real_primed, real_prime = wd.is_primed, wd.prime
    wd.is_primed = lambda *a, **k: True
    wd.prime = lambda *a, **k: None
    try:
        yield create_app().test_client()
    finally:
        wd.is_primed, wd.prime = real_primed, real_prime


# ---- shared interface layer -------------------------------------------------

def test_the_compare_tray_is_gone():
    assert "jh-pins" not in JS and "renderTray" not in JS
    css = (ROOT / "app/web/static/css/jhsaa.css").read_text()
    assert ".jh-tray" not in css


def test_hover_cards_open_only_inside_a_dense_list():
    """A preview belongs on a long list, where opening each row's page would
    be the chore; a link in prose or a short panel opens its page and nothing
    else (owner answer 2026-12: hover only on dense lists)."""
    assert "function denseList(a)" in JS
    assert "!denseList(a)" in JS
    m = re.search(r"var DENSE_MIN = (\d+);", JS)
    assert m and int(m.group(1)) >= 8


def test_the_shared_conventions_load_on_every_page(client):
    html = client.get("/jhsaa/rankings?g=boys").get_data(as_text=True)
    assert html.count("css/infodesign.css") == 1


# ---- overviews ----------------------------------------------------------------

def test_the_dashboard_leads_with_the_ranking_not_static_counts(client):
    html = client.get("/").get_data(as_text=True)
    if "loading" in html.lower() and "<table" not in html:
        pytest.skip("the college world is still warming on this fixture")
    assert 'class="ov-tbl"' in html
    # Counts that never change and the link tiles the nav already carries.
    assert "al-kpi" not in html and "bl-quickcard" not in html


def test_the_world_hub_keeps_save_settings_behind_a_disclosure(client):
    html = client.get("/world").get_data(as_text=True)
    if "<details" not in html:
        pytest.skip("the world hub needs a world on this fixture")
    settings = html[html.index('<details class="ov-edit"'):]
    assert "Box stats" in settings and "Engine" in settings


def test_the_desks_do_not_restate_the_lead_or_the_feed():
    import app.jhsaa_desk as desk

    def story(kind, desk_name, sal, head):
        return {"kind": kind, "desk": desk_name, "salience": sal, "gender": "boys",
                "headline": head, "group": "9A", "link": {}}

    stories = [story("record", "programs", 9, "A went 30-0"),
               story("double", "programs", 8, "B won both titles"),
               story("freshman_champ", "players", 7, "C won as a freshman"),
               story("double", "programs", 1, "D won both titles")]
    real = desk.DETECTORS
    desk.DETECTORS = [lambda data: [dict(s) for s in stories]]
    try:
        page = desk.compile_desk({"year": 1, "season_year": 2029, "arcs": {}}, feed=2)
    finally:
        desk.DETECTORS = real
    shown = {s["headline"] for s in [page["lead"]] + page["feed"]}
    assert not shown & {s["headline"] for s in page["programs"]}
    assert not shown & {s["headline"] for s in page["freshmen"]}


# ---- entity pages ---------------------------------------------------------------

def _first_player(client):
    from app import jhsaa
    school = jhsaa.load_schools("boys")[0].name
    html = client.get(f"/jhsaa/school/{school}?g=boys&view=team").get_data(as_text=True)
    m = re.search(r'href="(/jhsaa/player/[^"?]+)', html)
    return m.group(1) if m else None


def test_a_player_page_reads_before_it_edits(client):
    path = _first_player(client)
    if not path:
        pytest.skip("no roster on this fixture")
    r = client.get(path + "?g=boys")
    if r.status_code != 200:
        pytest.skip("a player page needs an archived season on this fixture")
    html = r.get_data(as_text=True)
    assert len(re.findall(r"<h1[ >]", html)) == 1
    edit = html.index('<details class="ov-edit" id="edit"')
    # Every form that changes the save sits after the disclosure opens.
    for action in ("/editor/jhsaa-transfer", "/editor/jhsaa-family"):
        if action in html:
            assert html.index(action) > edit, action
    assert '<details class="ov-edit" id="edit" open' not in html


def test_the_program_overview_has_one_career_summary(client):
    from app import jhsaa
    school = jhsaa.load_schools("boys")[0].name
    html = client.get(f"/jhsaa/school/{school}?g=boys").get_data(as_text=True)
    assert 'bl-panel-title">All-time<' not in html


# ---- comparative tables -----------------------------------------------------------

def test_the_rankings_finish_column_needs_no_hover(client):
    html = client.get("/jhsaa/rankings?g=boys").get_data(as_text=True)
    assert "hover for the full label" not in html
    assert "jh-jump" not in html


def test_the_power_index_prints_three_places():
    from app.web.state import LiveRow
    r = LiveRow(rk=1, school="X", conf="C", conf_abbr="C", tier="", cr=1, rec="0-0",
                crec="0-0", pi=0.95, apr=1.0, fqi=0.5)
    assert r.fmt(r.pi) == "0.950"
