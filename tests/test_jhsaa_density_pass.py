"""The density pass (owner, 2026-12): compact header, desk, hover cards, search
palette and the word-sized graphics. These read RENDERED output (AGENTS.md):
the routes respond on a save with nothing archived, the graphics draw what
their data says, and an entity page carries its name once.
"""
import re

import pytest

from app.web.server import create_app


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


@pytest.fixture(scope="module")
def a_school():
    from app import jhsaa
    return jhsaa.load_schools("boys")[0].name


def _macro(name):
    app = create_app()
    with app.app_context():
        mod = app.jinja_env.get_template("_jhsaa_graphics.html").module
        return getattr(mod, name), app


@pytest.mark.parametrize("path", ["/jhsaa/desk", "/jhsaa/desk?g=girls"])
def test_the_desk_responds_with_nothing_archived(client, path):
    r = client.get(path)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Coaching" in html and "Transfers" in html
    assert 'data-desk-load="/jhsaa/desk/transfers' in html


def test_the_desk_tab_is_on_every_section_page(client):
    html = client.get("/jhsaa/rankings?g=boys").get_data(as_text=True)
    assert 'href="/jhsaa/desk' in html


def test_the_transfer_panel_is_a_fragment(client):
    r = client.get("/jhsaa/desk/transfers?g=boys")
    assert r.status_code in (200, 202)
    assert "<html" not in r.get_data(as_text=True).lower()


def test_the_palette_finds_a_program_by_part_of_its_name(client, a_school):
    q = a_school[:4]
    data = client.get(f"/jhsaa/palette?g=boys&q={q}").get_json()
    labels = [it["label"] for it in data["items"]]
    assert a_school in labels
    hit = next(it for it in data["items"] if it["label"] == a_school)
    assert hit["url"].startswith("/jhsaa/school/") and hit["card"].startswith("/jhsaa/card/school/")


def test_the_palette_needs_two_characters(client):
    assert client.get("/jhsaa/palette?g=boys&q=a").get_json()["items"] == []


def test_a_school_card_renders_without_an_archive(client, a_school):
    r = client.get(f"/jhsaa/card/school/{a_school}?g=boys")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert a_school in html and 'class="jh-card"' in html
    assert "data-pin" not in html, "the compare tray is gone (owner, 2026-12)"
    assert "<html" not in html.lower()


def test_an_unknown_school_card_is_a_404(client):
    assert client.get("/jhsaa/card/school/No Such Program?g=boys").status_code == 404


def test_the_program_page_prints_its_name_once_as_its_heading(client, a_school):
    r = client.get(f"/jhsaa/school/{a_school}?g=boys")
    if r.status_code != 200:
        pytest.skip("program page needs a season on this fixture")
    html = r.get_data(as_text=True)
    assert len(re.findall(r"<h1[ >]", html)) == 1


@pytest.mark.parametrize("path", ["/jhsaa/rankings?g=boys", "/rankings"])
def test_every_page_loads_the_interface_script_once(client, path):
    """One script for the college game and the JHSAA (owner, 2026-12: "it's the
    same sim"), loaded by the base layout, never again by a section header."""
    html = client.get(path).get_data(as_text=True)
    assert html.count("js/game_ui.js") == 1


def test_the_jhsaa_header_has_the_search_button(client):
    assert 'data-palette' in client.get("/jhsaa/rankings?g=boys").get_data(as_text=True)


def test_the_form_strip_draws_one_square_per_result():
    form_strip, app = _macro("form_strip")
    with app.app_context():
        svg = str(form_strip(["W", "W", "L", "T"]))
    assert svg.count("<rect") == 4
    assert svg.count('class="w"') == 2 and svg.count('class="l"') == 1 and svg.count('class="t"') == 1
    assert "W W L T" in svg      # the accessible label carries the sequence


def test_finish_bars_rank_a_season_by_how_deep_it_went():
    finish_bars, app = _macro("finish_bars")
    trend = [{"played": False},
             {"played": True, "record": "3-9"},
             {"played": True, "record": "12-2", "district_title": True},
             {"played": True, "record": "20-4", "made_state": True},
             {"played": True, "record": "25-1", "made_state": True, "champion": True}]
    with app.app_context():
        svg = str(finish_bars(trend))
    order = re.findall(r'class="lv(\d)"', svg)
    assert order == ["0", "1", "2", "3", "4"]


def test_finish_bars_read_an_archived_season_row_as_played():
    """The program page's History feeds archived rows, which carry no `played`
    key; a row that exists IS a season played."""
    finish_bars, app = _macro("finish_bars")
    with app.app_context():
        svg = str(finish_bars([{"record": "8-8"}, {"record": "9-7", "made_state": True}]))
    assert re.findall(r'class="lv(\d)"', svg) == ["1", "3"]


def test_the_road_path_marks_wins_and_the_state_rounds():
    road_path, app = _macro("road_path")
    rows = [{"kind": "SECTIONALS", "round": "Sectionals", "won": True, "pf": 7, "pa": 2},
            {"kind": "STATE", "round": "Final", "won": False, "pf": 4, "pa": 5}]
    with app.app_context():
        html = str(road_path(rows))
    assert html.count("<li") == 2
    assert 'class="w ' in html and 'class="l state"' in html


def test_the_rows_reader_takes_no_query_for_no_seasons():
    from app import world as wd
    assert wd.jhsaa_rows_for_years(1, "boys", []) == {}


# --- the college side -----------------------------------------------------------

def test_the_college_desk_responds(client):
    r = client.get("/desk")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Coaching" in html and "Misplaced players" in html
    assert 'data-desk-load="/desk/panel/coaching' in html


def test_the_college_desk_moves_panel_posts_one_batch(client):
    import time
    for _ in range(120):
        r = client.get("/desk/panel/moves")
        if r.status_code != 202:
            break
        time.sleep(1)
    assert r.status_code == 200
    assert 'action="/editor/move_batch"' in r.get_data(as_text=True)


def test_the_college_coaching_panel_is_a_fragment(client):
    r = client.get("/desk/panel/coaching")
    assert r.status_code in (200, 202)
    assert "<html" not in r.get_data(as_text=True).lower()


def test_the_college_menu_carries_the_desk(client):
    assert 'href="/desk' in client.get("/rankings").get_data(as_text=True)


def test_the_college_palette_needs_two_characters(client):
    assert client.get("/palette?q=a").get_json()["items"] == []


def test_the_college_palette_finds_a_program(client):
    from app.web.state import ranking_rows
    school = ranking_rows("D1", "men")[0].school
    data = client.get(f"/palette?u=D1-men&q={school[:5]}").get_json()
    assert school in [it["label"] for it in data["items"]]


def test_a_college_team_card_renders(client):
    from app.web.state import ranking_rows
    school = ranking_rows("D1", "men")[0].school
    r = client.get(f"/card/team?u=D1-men&school={school}")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert school in html and 'class="jh-card"' in html and "<html" not in html.lower()
    assert "data-pin" not in html


def test_an_unknown_college_team_card_is_a_404(client):
    assert client.get("/card/team?u=D1-men&school=Nowhere State").status_code == 404
