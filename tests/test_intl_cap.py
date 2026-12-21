"""International roster cap (owner request 2026-12, worldconfig.intl_cap_*).

A per-save switch, off by default, with an adjustable size. These pin the limit
arithmetic, the setting, the rollover compliance pass (no grandfathering), the
walk-on fills and the World-page route."""
import copy

import pytest

from app import ncaa, world, worldconfig
from app.ncaa import intl_limit, intl_count, cap_admits, is_domestic_player


@pytest.fixture
def cap_off():
    worldconfig.set_intl_cap(False)
    worldconfig.set_intl_cap_share(0.20)
    yield
    worldconfig.set_intl_cap(False)
    worldconfig.set_intl_cap_share(0.20)


def test_limit_rounds_down_but_never_below_one():
    assert intl_limit(12, 0.20) == 2          # D1 roster cap
    assert intl_limit(10, 0.20) == 2          # D2
    assert intl_limit(16, 0.20) == 3          # D3/D4
    assert intl_limit(9, 0.20) == 1           # "fewer than 10 → one"
    assert intl_limit(3, 0.20) == 1
    assert intl_limit(12, 0.0) == 0           # a zero cap is a ban
    assert intl_limit(12, 1.0) == 12
    assert intl_limit(12, None) > 10 ** 5     # cap off: no limit


def test_setting_defaults_off_and_accepts_a_percentage(cap_off):
    assert worldconfig.active_intl_cap() is None
    worldconfig.set_intl_cap(True)
    assert worldconfig.active_intl_cap() == pytest.approx(0.20)
    worldconfig.set_intl_cap_share("35")
    assert worldconfig.intl_cap_share() == pytest.approx(0.35)
    worldconfig.set_intl_cap_share("0.1")
    assert worldconfig.intl_cap_share() == pytest.approx(0.10)
    worldconfig.set_intl_cap_share("nonsense")          # ignored, keeps the last value
    assert worldconfig.intl_cap_share() == pytest.approx(0.10)


def _rosters(n_d1=8, n_d2=8):
    """Real base rosters for a handful of D1 and D2 men's programs (deep-copied:
    the base roster cache is shared)."""
    out = {}
    for div, n in (("D1", n_d1), ("D2", n_d2)):
        progs = ncaa.load_division(div, "men").programs[:n]
        out[(div, "men")] = {p.school: copy.deepcopy(ncaa.build_roster(p)) for p in progs}
    return out


def test_enforce_is_a_noop_with_the_cap_off(cap_off):
    rosters = _rosters()
    before = {s: [p.pid for p in r] for u in rosters.values() for s, r in u.items()}
    rep = world.enforce_intl_cap(rosters)
    after = {s: [p.pid for p in r] for u in rosters.values() for s, r in u.items()}
    assert rep["released"] == 0 and before == after


def test_enforce_brings_every_roster_under_the_cap_and_keeps_the_best(cap_off):
    rosters = _rosters()
    all_intl = sum(intl_count(r) for u in rosters.values() for r in u.values())
    assert all_intl > 0                      # D1 men's rosters start well over 20%
    ranked = {}
    for u in rosters.values():
        for s, r in u.items():
            ranked[s] = [p.pid for p in sorted((p for p in r if not is_domestic_player(p)),
                                               key=lambda p: p.current_overall(), reverse=True)]
    worldconfig.set_intl_cap(True)
    rep = world.enforce_intl_cap(rosters)
    assert rep["released"] > 0
    assert rep["released"] == rep["relocated"] + rep["departed"]
    for (div, _g), u in rosters.items():
        for s, r in u.items():
            size = max(len(r), ncaa.lineup_size(div))     # after the walk-on floor fill
            assert intl_count(r) <= intl_limit(size, 0.20), s
    # After the rollover's floor fill every roster is compliant on its real size.
    world.refill_walkons(rosters, 1, 1)
    for u in rosters.values():
        for s, r in u.items():
            assert intl_count(r) <= intl_limit(len(r), 0.20), s
    # No player is duplicated or lost track of beyond the reported departures.
    pids = [p.pid for u in rosters.values() for r in u.values() for p in r]
    assert len(pids) == len(set(pids))
    # Each program kept its BEST internationals: the ones still there are the top
    # of its own original ranking.
    for u in rosters.values():
        for s, r in u.items():
            here = {p.pid for p in r}
            kept = [pid for pid in ranked[s] if pid in here]
            assert kept == ranked[s][:len(kept)], s


def test_cap_admits_only_gates_internationals(cap_off):
    roster = next(iter(_rosters(1, 0)[("D1", "men")].values()))
    us = next((p for p in roster if is_domestic_player(p)), None)
    if us is not None:
        assert cap_admits(roster, us, 0.0)
    intl = next((p for p in roster if not is_domestic_player(p)), None)
    if intl is not None:
        assert not cap_admits(roster, intl, 0.0)
        assert cap_admits(roster, intl, None)


def test_refill_walkons_respects_the_cap_and_draws_americans(cap_off):
    progs = ncaa.load_division("D3", "men").programs[:6]
    rosters = {("D3", "men"): {p.school: [] for p in progs}}
    # Uncapped: autogen walk-ons are no longer all international (the old
    # `region_weights()` picker had no `us` weight at all).
    world.refill_walkons(rosters, 1, 1)
    pl = [p for r in rosters[("D3", "men")].values() for p in r]
    assert any(is_domestic_player(p) for p in pl)
    worldconfig.set_intl_cap(True)
    rosters = {("D3", "men"): {p.school: [] for p in progs}}
    world.refill_walkons(rosters, 1, 1)
    for r in rosters[("D3", "men")].values():
        assert intl_count(r) <= intl_limit(len(r), 0.20)


def test_world_route_toggles_and_sets_the_size(cap_off):
    from app.web.server import create_app
    c = create_app().test_client()
    c.post("/world/intl-cap", data={"on": "1"})
    assert worldconfig.intl_cap_enabled()
    c.post("/world/intl-cap", data={"pct": "30"})
    assert worldconfig.intl_cap_enabled()
    assert worldconfig.intl_cap_share() == pytest.approx(0.30)
    c.post("/world/intl-cap", data={"on": "0"})
    assert not worldconfig.intl_cap_enabled()


def test_us_territories_are_not_international():
    """Puerto Rico and the other territories are American for the cap (and for
    the service academies), whether a player carries US + a territory flag or
    the bare territory code some generators still emit."""
    from types import SimpleNamespace as NS
    from app import ncaa
    for code in ("PR", "VI", "GU", "AS", "MP"):
        assert ncaa.is_domestic_player(NS(country=code))
        assert ncaa.is_domestic_player(NS(country="US", secondary_country=code))
        assert ncaa.admits_nationality("Army", NS(country=code))
    assert not ncaa.is_domestic_player(NS(country="DO"))
    roster = [NS(country="PR")] * 4 + [NS(country="FR")] * 2
    assert ncaa.intl_count(roster) == 2


def test_start_page_offers_the_cap(cap_off):
    from app.web.server import create_app
    c = create_app().test_client()
    html = c.get("/start").get_data(as_text=True)
    assert 'name="intl_cap"' in html and 'name="intl_cap_pct"' in html
