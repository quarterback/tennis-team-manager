"""The point engine resolves everything a point reads off the two players and
the match conditions ONCE per match (`rally._serve_consts`, `doubles._const`)
instead of on every point. These pin that contract: the cached values are the
values the helpers return, and they really are resolved per match."""
import random

from app.development import generate_prospect
from engine import rally
from engine.doubles import DoublesTeam, simulate_doubles
from engine import doubles
from engine.match import simulate_match


def _players(n, seed=3):
    rng = random.Random(seed)
    return [generate_prospect(rng, f"P{i}", "US").engine_player() for i in range(n)]


def test_cached_rally_constants_give_the_identical_probability():
    pl = _players(40)
    rng = random.Random(9)
    for _ in range(400):
        a, b = rng.sample(pl, 2)
        first = rng.random() < 0.5
        bonus, net = rng.uniform(-0.4, 0.4), rng.choice([0.0, rng.uniform(-0.3, 0.3)])
        live = rally._server_rally_win_prob(a, b, first, bonus=bonus, net=net)
        cached = rally._server_rally_win_prob(a, b, first, bonus=bonus, net=net,
                                              consts=rally._rally_consts(a, b))
        assert live == cached          # bitwise: the rng comparison must not move


def test_a_singles_match_resolves_its_constants_once_per_serving_side(monkeypatch):
    calls = []
    real = rally._serve_consts
    monkeypatch.setattr(rally, "_serve_consts",
                        lambda state, s, r: calls.append(id(s)) or real(state, s, r))
    a, b = _players(2)
    res = simulate_match(a, b, seed=5, fidelity="full")
    assert sum(res.games_won) > 6                 # a real match was played
    assert len(calls) == 2 and len(set(calls)) == 2


def test_the_match_result_does_not_depend_on_the_memo(monkeypatch):
    """Recomputing every constant on every point (the old behaviour) plays the
    same match: the memo is a cache of pure values, never state."""
    a, b = _players(2, seed=8)
    want = simulate_match(a, b, seed=21, fidelity="full")
    real = rally.play_point

    seen = []

    def no_memo(state):
        seen.append(1)
        state.memo.clear()
        return real(state)
    monkeypatch.setattr(rally, "play_point", no_memo)
    import engine.match as match
    if hasattr(match, "play_point"):
        monkeypatch.setattr(match, "play_point", no_memo)
    got = simulate_match(a, b, seed=21, fidelity="full")
    assert len(seen) > 40                         # the wrapper really ran every point
    assert (got.winner, got.scoreline, got.games_won) == (want.winner, want.scoreline, want.games_won)
    assert got.stats == want.stats


def test_a_doubles_match_does_not_depend_on_the_memo(monkeypatch):
    p = _players(4, seed=12)
    teams = lambda: (DoublesTeam((p[0], p[1])), DoublesTeam((p[2], p[3])))
    want = simulate_doubles(*teams(), seed=33, fidelity="full")
    real = doubles._play_point

    seen = []

    def no_memo(state):
        seen.append(1)
        state.memo.clear(); state.ratings = None
        return real(state)
    monkeypatch.setattr(doubles, "_play_point", no_memo)
    got = simulate_doubles(*teams(), seed=33, fidelity="full")
    assert len(seen) > 40
    assert (got.winner, got.scoreline) == (want.winner, want.scoreline)
    assert got.stats == want.stats
