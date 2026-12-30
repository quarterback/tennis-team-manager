"""`world.developed_rosters` steps a private ledger forward one week at a time
instead of replaying the season from week 0 on every advance. These pin that the
stepped result IS the full replay, that the base rosters are never written to,
and that the ledger is dropped when what the replay read has changed."""
import copy
import random

import pytest

from app import world as wd
from app.development import generate_prospect, stagger_scale


def _base(n_schools=6, per=9, seed=11):
    rng = random.Random(seed)
    return {("D1", "men"): {
        f"School {s}": [generate_prospect(rng, f"P{s}-{i}", "US") for i in range(per)]
        for s in range(n_schools)}}


def _replay(base, week, dm_of):
    """The pre-ledger algorithm, verbatim: deep copy, then every week from 0."""
    rosters = {uni: {s: [copy.deepcopy(p) for p in r] for s, r in schools.items()}
               for uni, schools in base.items()}
    for wk in range(week):
        for schools in rosters.values():
            for school, roster in schools.items():
                for p in roster:
                    s = stagger_scale(p.pid, wk, wd.DEV_WEEKS)
                    if s:
                        p.develop(s * dm_of[school])
    return rosters


def _state(rosters):
    return {(uni, s, p.pid): (dict(p.current), p.recruit_stars)
            for uni, schools in rosters.items() for s, r in schools.items() for p in r}


@pytest.fixture
def world(monkeypatch):
    base = _base()
    dm = {s: 0.7 + 0.1 * i for i, s in enumerate(base[("D1", "men")])}
    monkeypatch.setattr(wd, "_base_rosters", lambda w: base)
    import app.coaches as coaches
    monkeypatch.setattr(coaches, "development_multiplier", lambda school: dm[school])
    wd._dev_cache.clear()
    yield base, dm
    wd._dev_cache.clear()


def test_stepping_week_by_week_equals_the_full_replay(world):
    base, dm = world
    for week in range(0, wd.DEV_WEEKS + 1):
        got = wd.developed_rosters({"id": 1, "year": 0, "week": week})
        assert _state(got) == _state(_replay(base, week, dm)), f"week {week}"


def test_a_cold_jump_and_an_earlier_week_both_match_the_replay(world):
    base, dm = world
    assert _state(wd.developed_rosters({"id": 1, "year": 0, "week": 9})) == _state(_replay(base, 9, dm))
    # an earlier week is answered from a replay and must not move the ledger back
    assert _state(wd.developed_rosters({"id": 1, "year": 0, "week": 4})) == _state(_replay(base, 4, dm))
    assert wd._dev_cache[("ledger", 1, 0)]["week"] == 9
    assert _state(wd.developed_rosters({"id": 1, "year": 0, "week": 10})) == _state(_replay(base, 10, dm))


def test_the_base_rosters_are_never_written_to(world):
    base, dm = world
    before = {p.pid: (dict(p.current), p.recruit_stars, len(p.history))
              for r in base[("D1", "men")].values() for p in r}
    for week in range(1, 8):
        out = wd.developed_rosters({"id": 1, "year": 0, "week": week})
    after = {p.pid: (dict(p.current), p.recruit_stars, len(p.history))
             for r in base[("D1", "men")].values() for p in r}
    assert before == after
    # and what is handed out shares no player object with the base or the ledger
    base_ids = {id(p) for r in base[("D1", "men")].values() for p in r}
    ledger_ids = {id(p) for r in wd._dev_cache[("ledger", 1, 0)]["work"][("D1", "men")].values() for p in r}
    out_ids = {id(p) for r in out[("D1", "men")].values() for p in r}
    assert not (out_ids & base_ids) and not (out_ids & ledger_ids)


def test_a_coach_change_mid_season_replays_with_todays_coach(world, monkeypatch):
    """The replay has always applied the CURRENT coach to the whole season so
    far; a ledger stepped under the old coach must not survive the change."""
    base, dm = world
    for week in range(1, 6):
        wd.developed_rosters({"id": 1, "year": 0, "week": week})
    dm2 = {s: v + 0.25 for s, v in dm.items()}
    import app.coaches as coaches
    monkeypatch.setattr(coaches, "development_multiplier", lambda school: dm2[school])
    got = wd.developed_rosters({"id": 1, "year": 0, "week": 6})
    assert _state(got) == _state(_replay(base, 6, dm2))
