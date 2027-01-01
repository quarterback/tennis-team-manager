"""The menu bar is the only way around the desktop game (no address bar, no
browser buttons), so a page that no menu reaches, or a shell pushed off the
top of the window, is a player who is stuck. See docs/information-architecture.md.
"""
import os
import re
from pathlib import Path

import pytest

from app.web import create_app
from app.web.server import NAV_GROUPS, LAB_NAV_GROUPS, NO_GAME_NAV_GROUPS


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("PTC_NO_BOOT_WARM", "1")
    return create_app()


@pytest.fixture(scope="module")
def client(app):
    return app.test_client()

TEMPLATES = Path(__file__).resolve().parents[1] / "app" / "web" / "templates"


def _items(groups):
    return [it for _label, items in groups for it in items if not it.get("sep")]


def test_every_menu_entry_opens_a_real_page(app):
    endpoints = {rule.endpoint for rule in app.url_map.iter_rules()}
    for groups in (NAV_GROUPS, LAB_NAV_GROUPS, NO_GAME_NAV_GROUPS):
        for it in _items(groups):
            assert it["endpoint"] in endpoints, it


def test_menu_ids_are_unique_within_the_college_bar():
    ids = [it["id"] for it in _items(NAV_GROUPS)]
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)


def test_screens_that_once_had_no_way_in_are_in_a_menu():
    """Each of these was unreachable in the 1220px desktop window: search was a
    field the bar shed under 1240px, and the rest were linked only from a page
    in one state (or from nowhere)."""
    endpoints = {it["endpoint"] for it in _items(NAV_GROUPS)}
    for ep in ("search", "fall_portal", "preseason_portal", "polls_page", "my_offers",
               "my_schedule", "my_report", "world_cups", "onboarding", "title"):
        assert ep in endpoints, ep


def test_a_page_title_is_words_only():
    """The fall portal's pro free agent table was once pasted inside its
    `{% block title %}`. base.html prints the title into <title> and into two
    social-card attributes, so the table rendered twice ABOVE the menu bar and
    pushed the bar and the Commit button 1,800px down the page: the season
    could not be moved on from the first screen. A title holds text only."""
    block = re.compile(r"{%-?\s*block title\s*-?%}(.*?){%-?\s*endblock", re.S)
    for path in sorted(TEMPLATES.glob("*.html")):
        for body in block.findall(path.read_text(encoding="utf-8")):
            assert "<" not in body and len(body) < 400, path.name


def test_the_bar_has_back_and_forward_and_no_arrows():
    shell = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    assert 'id="hist-back"' in shell and 'id="hist-fwd"' in shell
    bar = shell[shell.index('<header class="fm-topbar">'):shell.index("</header>")]
    bar = re.sub(r"{#.*?#}", "", bar, flags=re.S)           # comments are not on screen
    assert not re.search(r"[\u2190-\u21ff\u25b2-\u25c5\u203a\u00bb]|fa-arrow|fa-forward|fa-bars|fa-chevron|fa-caret", bar)


def test_an_unknown_page_keeps_the_bar(client, monkeypatch):
    # With no league there is nothing to warm, so the page itself answers (a
    # cold league from another test module would answer with the loader).
    from app.web import server
    monkeypatch.setattr(server.wd, "exists", lambda *a, **k: False)
    resp = client.get("/no-such-page")
    assert resp.status_code == 404
    html = resp.get_data(as_text=True)
    assert 'id="hist-back"' in html and "This page is not in the game" in html


def test_a_paged_table_draws_its_page_not_the_whole_list():
    """Transfer targets built a pager and looped every target beside it, so the
    page ran 34,000px with "Showing 1-50" printed under 600 rows."""
    page = (TEMPLATES / "intel_my_targets.html").read_text(encoding="utf-8")
    assert "{% for t in p.items %}" in page and "in tg.targets %}" not in page


def test_the_high_school_tab_row_stays_at_eleven():
    """Fifteen tabs wrapped to a second line in the 1220px desktop window. The
    four player pages share one tab and a sub-rail; Realism is on the Rankings
    rail. A twelfth tab needs the row measured again, not added."""
    head = (TEMPLATES / "_jhsaa.html").read_text(encoding="utf-8")
    tabs = head[head.index('<div class="jh-tabs">'):head.index("{# The championship's views.")]
    tabs = re.sub(r"{#.*?#}", "", tabs, flags=re.S)
    assert tabs.count("<a class=") == 11
    for label in (">Mismatches</a>", ">Lineup Lab</a>", ">Cohorts</a>", ">Scoreline realism</a>"):
        assert label not in tabs and label in head          # moved to a sub-rail, not dropped
