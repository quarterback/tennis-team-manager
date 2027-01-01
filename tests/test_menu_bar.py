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


def test_an_unknown_page_keeps_the_bar(client):
    resp = client.get("/no-such-page")
    assert resp.status_code == 404
    html = resp.get_data(as_text=True)
    assert 'id="hist-back"' in html and "This page is not in the game" in html
