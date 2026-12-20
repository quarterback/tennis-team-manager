"""
Web-layer state: run each division×gender season + bracket once and cache it
(a season is ~2s, far too heavy per request). Also shapes ranking rows for
the Power Index table.
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass

from app.season import run_season
from app.bracket import select_field, run_bracket, clamp_field, FIELD_DEFAULT, field_for_division

DEFAULT_SEED = 2026
FIELD_PRESETS = [32, 64, 76, 96]    # offered in the UI; any 16–128 works

# Division×gender universes exposed in the UI (value, division, gender, label).
UNIVERSES = [
    ("D1-men", "D1", "men", "D1 Men"),
    ("D1-women", "D1", "women", "D1 Women"),
    ("D2-men", "D2", "men", "D2 Men"),
    ("D2-women", "D2", "women", "D2 Women"),
    ("D3-men", "D3", "men", "D3 Men"),
    ("D3-women", "D3", "women", "D3 Women"),
    ("D4-men", "D4", "men", "D4 Men"),
    ("D4-women", "D4", "women", "D4 Women"),
]

# Conference → display tier (mirrors the design's P5 / MID / IVY badges).
_P5 = {"ACC", "SEC", "Big Ten", "Big 12", "Pac-16"}

_season_cache: dict = {}
_bracket_cache: dict = {}
_doubles_champ_cache: dict = {}
_singles_champ_cache: dict = {}
_world_cup_cache: dict = {}
_portal_cache: dict = {}
# Historical JHSAA OVR-gap bands are derived from regenerated season rosters.
# Unlike the archived results, those rosters change when a program archetype is
# edited, so this memo must participate in the editor's broad invalidation.
_gapband_cache: dict = {}

# Per-key build locks for the championship draws. Playing a 128-draw singles
# (127 engine matches) or 64-draw doubles is heavy; the memo below collapses
# REPEAT views, but a BURST of first-views for the same complete season (a cold
# boot's first traffic, or a reload-mash on a slow page) can still start N
# concurrent identical builds. On the single gthread worker they all fight for
# the GIL, starve /api/health, and Fly drops the machine. A per-key lock makes
# the first request build while the rest block on the LOCK (which releases the
# GIL while waiting), so the worker stays free to answer health.
import threading as _threading
_champ_build_locks: dict = {}
_champ_build_guard = _threading.Lock()


def _champ_build_lock(key):
    with _champ_build_guard:
        lk = _champ_build_locks.get(key)
        if lk is None:
            lk = _champ_build_locks[key] = _threading.Lock()
        return lk


def get_season(division: str, gender: str, seed: int = DEFAULT_SEED):
    # When a saved world exists, every read surface reflects its CURRENT year:
    # prime the shared roster cache and key the season by the world's year seed.
    import app.world as world
    eff = seed
    if world.exists(seed):
        world.prime(seed)
        eff = world.current_year_seed(seed)
    key = (division, gender, eff)
    if key not in _season_cache:
        _season_cache[key] = run_season(division, gender, seed=eff)
    return _season_cache[key]


def get_bracket(division: str, gender: str, seed: int = DEFAULT_SEED, size: int | None = None):
    """The NCAA field from the live season (conference champions get autobids once
    the conference tournaments have run). None in preseason. Cached by how far the
    season has progressed so it refreshes as results come in."""
    import app.world as world
    import app.seasonmode as sm
    size = clamp_field(size if size is not None else field_for_division(division))
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    s = sm.load_season(sid)
    key = (division, gender, sid, size, s["current_week"], s["phase"])
    if key not in _bracket_cache:
        _bracket_cache[key] = sm.bracket_field(sid, size=size)
    return _bracket_cache[key]


def _hydrate_championship(data):
    """Rebuild a display-ready championship (objects matching the template's
    attribute contract) from a stored/serialized dict — crests resolved by school."""
    if not data:
        return None
    from types import SimpleNamespace
    from .rankings_data import crest

    def ent(d):
        if not d:
            return None
        ab, col = crest(d["school"])
        # per-player {pid, name} list; older snapshots (pre-"players") can recover
        # a singles entry from its pid/label, a doubles pair only as a whole
        players = d.get("players") or ([{"pid": d["pid"], "name": d["label"]}]
                                       if d.get("pid") else [])
        return SimpleNamespace(label=d["label"], pid=d.get("pid"), seed=d.get("seed"),
                               players=players,
                               program=SimpleNamespace(school=d["school"], abbr=ab, color=col,
                                                       conf_abbr=d.get("conf_abbr", "")))
    rounds = [[SimpleNamespace(rnd=m["rnd"], hi_seed=m["hi_seed"], lo_seed=m["lo_seed"],
                               winner_is_hi=m["winner_is_hi"], scoreline=m["scoreline"],
                               upset=m["upset"], hi=ent(m["hi"]), lo=ent(m["lo"]))
               for m in rnd] for rnd in data["rounds"]]
    return SimpleNamespace(event=data["event"], n_seeds=data["n_seeds"],
                           entries=[ent(e) for e in data["entries"]], rounds=rounds,
                           champion=ent(data["champion"]), runner_up=ent(data["runner_up"]),
                           seed_of=(lambda e: e.seed if e else None))


def _cur_cal_year(world, seed):
    return world.display_base_year() + (world.load_world(seed)["year"] if world.exists(seed) else 0)


def championship_years(division: str, gender: str, seed: int = DEFAULT_SEED):
    """Calendar years with a viewable individual championship (stored past years,
    plus the current season if it has concluded), newest first."""
    import app.world as world
    import app.seasonmode as sm
    years = set(world.championship_years(seed, division, gender))
    if world.exists(seed):
        s = sm.load_season(sm.get_or_create(division, gender, seed=world.current_year_seed(seed)))
        if s and s["phase"] == "complete":
            years.add(_cur_cal_year(world, seed))
    return sorted(years, reverse=True)


def past_individual_champions(division: str, gender: str, seed: int = DEFAULT_SEED) -> list[dict]:
    """Year-by-year singles/doubles champions for a universe (newest first), read
    straight from the `world_championship` snapshots — the past-winners record for
    the championship pages and the Hall of Fame."""
    import app.world as world
    return world.past_individual_champions(seed, division, gender)


def get_singles_championship(division: str, gender: str, seed: int = DEFAULT_SEED,
                             size: int = 128, year: int | None = None):
    """The NCAA individual singles championship, played AFTER the team tournament.
    Computed live while the current team season is complete; past seasons (and the
    current one after rollover) are served from the snapshot persisted at finalize.
    `year` (calendar) selects a specific past season."""
    import app.world as world
    import app.seasonmode as sm
    from app.individuals import run_singles_championship, clamp_field, championship_to_dict
    if year is not None and year != _cur_cal_year(world, seed):
        return _hydrate_championship(world.latest_championship(
            seed, division, gender, "Singles", year=year - world.display_base_year()))
    eff = world.current_year_seed(seed)
    sid = sm.get_or_create(division, gender, seed=eff)
    s = sm.load_season(sid)
    if s and s["phase"] == "complete":
        # Playing a 128-draw (127 engine matches) live is far too heavy to run on
        # every request — memoize the serialized result per (season, size). The
        # roster/field is frozen once the season is complete, so the draw is stable.
        # Publish to a LOCAL then return it (never `return cache[key]` — a sibling
        # thread / reset_all() can evict between store and return; read with .get()).
        csize = clamp_field(size)
        ckey = (division, gender, sid, csize)
        data = _singles_champ_cache.get(ckey)
        if data is None:
            with _champ_build_lock(("singles",) + ckey):
                data = _singles_champ_cache.get(ckey)      # re-check under the lock
                if data is None:
                    data = championship_to_dict(
                        run_singles_championship(division, gender, seed=eff, size=csize))
                    _singles_champ_cache[ckey] = data
        return _hydrate_championship(data)
    return _hydrate_championship(world.latest_championship(seed, division, gender, "Singles"))


def get_doubles_championship(division: str, gender: str, seed: int = DEFAULT_SEED,
                             size: int = 64, year: int | None = None):
    """The NCAA individual doubles championship — live while the current team season
    is complete, then served from the finalize snapshot; `year` selects a past one."""
    import app.world as world
    import app.seasonmode as sm
    from app.individuals import run_doubles_championship, clamp_field, championship_to_dict
    if year is not None and year != _cur_cal_year(world, seed):
        return _hydrate_championship(world.latest_championship(
            seed, division, gender, "Doubles", year=year - world.display_base_year()))
    eff = world.current_year_seed(seed)
    sid = sm.get_or_create(division, gender, seed=eff)
    s = sm.load_season(sid)
    if s and s["phase"] == "complete":
        # Same memoization as singles: a 64-draw is 63 live engine matches — cache
        # the serialized result per (season, size); publish to a local, return it.
        csize = clamp_field(size)
        ckey = (division, gender, sid, csize)
        data = _doubles_champ_cache.get(ckey)
        if data is None:
            with _champ_build_lock(("doubles",) + ckey):
                data = _doubles_champ_cache.get(ckey)      # re-check under the lock
                if data is None:
                    data = championship_to_dict(
                        run_doubles_championship(division, gender, seed=eff, size=csize))
                    _doubles_champ_cache[ckey] = data
        return _hydrate_championship(data)
    return _hydrate_championship(world.latest_championship(seed, division, gender, "Doubles"))


def get_world_cup(gender: str, seed: int = DEFAULT_SEED, year: int | None = None):
    """The national-team cup (Davis Cup for men, BJK Cup for women) — always the
    ARCHIVED edition; `year` (calendar) selects a past one. None until a world exists.

    Deliberately never computes live. The cups are their own offseason step
    (`world.run_world_cups`), which archives the result and stamps the honors; a
    second, live-computed view drew from a DIFFERENT roster set (`scan_rosters`,
    which includes dormant divisions rebuilt from the generator) than the archive
    (`developed_rosters`, active only), so the cup you looked at before finalizing
    could crown a different nation than the one that went on the record."""
    import app.world as world
    if not world.exists(seed):
        return None
    if year is not None:
        # An explicit year answers for THAT year or not at all. It used to fall
        # through to "most recent archived" when the requested year was the current
        # one, so a current year with no cup yet rendered the PRIOR year's champion
        # and draw as if they were this year's.
        return world.latest_world_cup(seed, gender, year=year - world.display_base_year())
    return world.latest_world_cup(seed, gender)


def warm_championships(seed: int = DEFAULT_SEED) -> None:
    """Boot-time prewarm for the individual-championship memos: for every universe
    whose current team season is COMPLETE, build the singles + doubles draws now,
    off the request path, so the first post-restart view doesn't run a 127-match
    draw on the gunicorn worker's GIL (which starves /api/health → Fly drops the
    machine). Runs during the boot warm's health grace window, before traffic.
    Best-effort and idempotent; the per-key build lock + lazy path cover the rest."""
    import app.world as world
    import app.seasonmode as sm
    if not world.exists(seed):
        return
    for _val, division, gender, _label in UNIVERSES:
        try:
            sid = sm.find_season(division, gender, seed=world.current_year_seed(seed))
            s = sm.load_season(sid) if sid else None
            if s and s["phase"] == "complete":
                get_singles_championship(division, gender, seed)
                get_doubles_championship(division, gender, seed)
        except Exception:
            pass                                  # lazy build still covers a skipped one


#: Hover-card / compare-tray / search-list memo (density pass, 2026-12). Lives
#: here, not in server.py, so `reset_all()` clears it with every other web cache:
#: a new league, an editor move or a coach move retires every card at once.
#: Written by `server._jh_card_cached` (compute, publish, return the local).
_CARD_MEMO: dict = {}
_CARD_LOCK = _threading.Lock()


def reset_all() -> None:
    """Drop every web-layer cache and the engine roster caches. Called after an
    editor override changes, so rankings / teams / season all re-derive from the
    edited rosters on the next request."""
    from app import ncaa
    from . import awards
    import app.seasonmode as sm
    with _CARD_LOCK:
        _CARD_MEMO.clear()
    _season_cache.clear()
    _bracket_cache.clear()
    _doubles_champ_cache.clear()
    _singles_champ_cache.clear()
    _world_cup_cache.clear()
    _portal_cache.clear()
    _gapband_cache.clear()
    _staff_cache.clear()
    _uni_staff_cache.clear()
    awards.reset_cache()
    for c in (sm._pid_idx_cache, sm._str_cache, sm._pi_cache, sm._forced_cache, sm._prec_cache,
              sm._pline_cache, sm._plrec_cache):
        c.clear()
    ncaa.reset_caches()


def reset_lineup() -> None:
    """Invalidation for a LINEUP / DOUBLES pin — scoped, because a pin only reorders
    one team's ladder. It clears the effective-roster layer (so build_roster
    re-applies the new order, cheaply, off the intact base) and the derived staff
    board, and NOTHING else: the base roster generation, the seasonmode result
    caches (a pin doesn't change past duals), and the world prime all survive. The
    pin reaches the sim via build_roster + the live read in season.coach_lineup.
    Using the full reset_all() here forced the whole world to regenerate rosters on
    the next page — the health-starving lineup-save stall. See
    docs/AAR-cache-invalidation-scope-lineup-stall.md."""
    from app import ncaa
    _staff_cache.clear()
    _uni_staff_cache.clear()
    ncaa.reset_effective()


def _tier(division: str, conf_abbr: str, conf: str) -> str:
    if division != "D1":
        return division   # D2 / D3 — flat tiers, badge shows the division
    if conf == "Ivy League" or conf_abbr == "Ivy":
        return "IVY"
    return "P5" if conf_abbr in _P5 else "MID"


@dataclass
class LiveRow:
    rk: int
    school: str
    conf: str
    conf_abbr: str
    tier: str
    cr: int
    rec: str
    crec: str
    pi: float
    apr: float
    fqi: float
    p6: float = 0.0
    points: float = 0.0
    me: bool = False
    move: int | None = 0        # poll movement: +up / -down / 0 steady / None = NEW to poll

    @property
    def rank_class(self) -> str:
        return "gold" if self.rk == 1 else "bronze" if self.rk <= 3 else ""

    @property
    def move_kind(self) -> str:
        """Poll-movement badge kind for the template: new / up / down / flat."""
        if self.move is None:
            return "new"
        return "up" if self.move > 0 else "down" if self.move < 0 else "flat"

    @property
    def confrk_class(self) -> str:
        return "lead" if self.cr == 1 else "bronze" if self.cr <= 3 else ""

    @property
    def apr_kind(self) -> str:
        return "muted" if self.apr < 0.60 else "good"

    @property
    def fqi_kind(self) -> str:
        return "muted" if self.fqi < 0.72 else "good"

    def fmt(self, v: float) -> str:
        # Three places, the precision the ratings can actually separate teams
        # at (owner brief 2026-12); a fourth digit was noise read as signal.
        return f"{v:.3f}"


def _ability(prog) -> float:
    """A program's preseason strength = mean of its top-6 players' overall, used
    to order surfaces before any results exist (a fresh league has no ratings)."""
    from app.ncaa import build_roster
    ovr = sorted((p.current_overall() for p in build_roster(prog)), reverse=True)[:6]
    return sum(ovr) / len(ovr) if ovr else 0.0


def _power6(prog) -> float:
    """Power 6 — roster strength from the top-6 singles players' STR: their mean,
    doubled, so it reads on an easy, spread-out scale where the strongest rosters
    clear 100. Available even preseason (STR falls back to ability before any
    results)."""
    from app.ncaa import build_roster
    s = sorted((p.str_value() for p in build_roster(prog)), reverse=True)[:6]
    return round(sum(s) / len(s) * 2, 1) if s else 0.0


def attach_power6(division: str, gender: str, table: list[dict]) -> list[dict]:
    """Enrich standings rows with each team's Power 6 (top-6 STR roster strength),
    its rank WITHIN this table, and a 0-100 bar width relative to the table's range —
    so the standings show roster strength (and where a program stacks or needs help)
    even for teams with no national ranking. Returns new row dicts; input untouched."""
    from app.ncaa import load_division
    progs = {p.school: p for p in load_division(division, gender).programs}
    rows = [dict(r, p6=(_power6(progs[r["school"]]) if r["school"] in progs else 0.0))
            for r in table]
    vals = [r["p6"] for r in rows] or [0.0]
    lo, hi = min(vals), max(vals)
    for rank, r in enumerate(sorted(rows, key=lambda r: -r["p6"]), 1):
        r["p6_rank"] = rank
    for r in rows:
        r["p6_pct"] = round(100 * (r["p6"] - lo) / (hi - lo)) if hi > lo else 100
    return rows


def ranking_rows(division: str, gender: str, seed: int = DEFAULT_SEED) -> list[LiveRow]:
    """Power Index table from the live week-by-week season. Before any results
    exist (preseason), programs are ordered by preseason ability so the page still
    renders for a freshly-started league."""
    import app.world as world
    import app.seasonmode as sm
    from app.ncaa import load_division
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    div = load_division(division, gender)
    ratings = sm.power_index(sid)
    cr = sm.conf_rank(sid)
    pts = sm.ita_team_points(sid)                              # ITA-style ranking points

    if pts:
        rated = sorted((p for p in div.programs if p.school in pts),
                       key=lambda p: pts[p.school], reverse=True)
        unrated = sorted((p for p in div.programs if p.school not in pts),
                         key=_ability, reverse=True)            # winless / not yet played → unranked
        ordered = rated + unrated
    else:
        ordered = sorted(div.programs, key=_ability, reverse=True)

    from app import worldconfig
    _prog = worldconfig.user_program()
    _my_school = (_prog["school"] if _prog and _prog["division"] == division
                  and _prog["gender"] == gender else None)
    wk_move = sm.weekly_movers(sid)          # coaches-poll week-to-week movement (top-25)
    rows: list[LiveRow] = []
    for rk, p in enumerate(ordered, 1):
        r = ratings.get(p.school)
        crk, cw, cl = cr.get(p.school, (0, 0, 0))
        # None (key present) = NEW to the poll this week; 0 = steady or outside the poll.
        move = wk_move.get(p.school, 0) if p.school in wk_move else 0
        rows.append(LiveRow(
            rk=rk, school=p.school, conf=p.conf, conf_abbr=p.conf_abbr,
            tier=_tier(division, p.conf_abbr, p.conf), cr=crk,
            rec=r.record if r else "0-0", crec=f"{cw}-{cl}",
            pi=r.pi if r else 0.0, apr=r.apr if r else 0.0, fqi=r.fqi if r else 0.0,
            p6=_power6(p), points=pts.get(p.school, 0.0), me=(p.school == _my_school),
            move=move,
        ))
    return rows


# US state → CTA geographic region for regional rankings (reuses the
# scout_intel census-division map so player-origin and team regions stay
# consistent).
def _program_regions(division: str, gender: str) -> dict:
    """{school: region-name} from each program's home state. Unknown/foreign → ''."""
    from app.ncaa import load_division, location
    from app.scout_intel import US_REGIONS
    out = {}
    for p in load_division(division, gender).programs:
        st = (getattr(p, "state", "") or location(p.school)[1] or "").upper()
        out[p.school] = US_REGIONS.get(st, "")
    return out


def regional_ranking_rows(division: str, gender: str, per_region: int = 10,
                          seed: int = DEFAULT_SEED) -> list[tuple[str, list]]:
    """CTA regional team rankings: the national board split into geographic regions
    (census divisions + Outlying), each showing its top `per_region` teams (with
    national rank + poll movement carried over), so mid-pack teams that never crack
    the national list still surface where they stack regionally. Ordered by
    scout_intel.US_REGION_ORDER; empty regions dropped."""
    from app.scout_intel import US_REGION_ORDER
    region_of = _program_regions(division, gender)
    rows = ranking_rows(division, gender, seed)
    groups: dict[str, list] = {}
    for r in rows:
        reg = region_of.get(r.school, "")
        if reg:
            groups.setdefault(reg, []).append(r)
    return [(reg, groups[reg][:per_region]) for reg in US_REGION_ORDER if groups.get(reg)]


def singles_ranking_rows(division: str, gender: str, seed: int = DEFAULT_SEED,
                         min_matches: int = 3) -> list[dict]:
    """CTA singles player ranking rows (newest-best first). Only players with at
    least `min_matches` singles are ranked."""
    import app.world as world
    import app.seasonmode as sm
    from app.ncaa import load_division
    from app.scout_intel import US_REGIONS
    from .rankings_data import crest
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    pts = sm.ita_singles_points(sid, min_matches)
    pidx = sm._pid_index(division, gender)
    recs = sm.player_records(sid)
    progs = load_division(division, gender).programs
    conf_full = {p.school: p.conf for p in progs}
    conf_abbr = {p.school: p.conf_abbr for p in progs}
    region_of = {p.school: US_REGIONS.get((p.state or "").upper(), "") for p in progs}
    rows = []
    for rk, pid in enumerate(sorted(pts, key=lambda x: pts[x], reverse=True), 1):
        info = pidx.get(pid)
        if not info:
            continue
        w, l = recs.get(pid, (0, 0))
        sch = info["school"]
        abbr, color = crest(sch)
        rows.append({"rk": rk, "pid": pid, "name": info["name"], "school": sch,
                     "conf": conf_full.get(sch, ""), "conf_abbr": conf_abbr.get(sch, ""),
                     "country": info.get("country", ""),
                     "secondary_country": info.get("secondary_country"), "class": info.get("class", ""),
                     "region": region_of.get(sch, ""),
                     "w": w, "l": l, "points": pts[pid], "abbr": abbr, "color": color})
    return rows


def doubles_ranking_rows(division: str, gender: str, seed: int = DEFAULT_SEED,
                         min_matches: int = 3) -> list[dict]:
    """CTA doubles PAIR ranking rows (newest-best first). Only pairs that have
    played together at least `min_matches` times are ranked."""
    import app.world as world
    import app.seasonmode as sm
    from app.ncaa import load_division
    from app.scout_intel import US_REGIONS
    from .rankings_data import crest
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    pts, members, wl = sm.ita_doubles_points(sid, min_matches)
    pidx = sm._pid_index(division, gender)
    progs = load_division(division, gender).programs
    conf_full = {p.school: p.conf for p in progs}
    conf_abbr = {p.school: p.conf_abbr for p in progs}
    region_of = {p.school: US_REGIONS.get((p.state or "").upper(), "") for p in progs}
    rows = []
    for rk, pr in enumerate(sorted(pts, key=lambda x: pts[x], reverse=True), 1):
        m = members.get(pr)
        i1 = pidx.get(m[0]) if m else None
        i2 = pidx.get(m[1]) if m else None
        if not i1 or not i2:
            continue
        w, l = wl.get(pr, [0, 0])
        sch = i1["school"]
        abbr, color = crest(sch)
        rows.append({"rk": rk, "p1": m[0], "p2": m[1], "n1": i1["name"], "n2": i2["name"],
                     "school": sch, "conf": conf_full.get(sch, ""), "conf_abbr": conf_abbr.get(sch, ""),
                     "c1": i1.get("country", ""), "c2": i2.get("country", ""),
                     "sc1": i1.get("secondary_country"), "sc2": i2.get("secondary_country"),
                     "region": region_of.get(sch, ""),
                     "w": w, "l": l, "points": pts[pr], "abbr": abbr, "color": color})
    return rows


def regional_player_rows(division: str, gender: str, view: str = "singles",
                         per_region: int = 10, seed: int = DEFAULT_SEED,
                         min_matches: int = 3) -> list[tuple[str, list]]:
    """CTA regional INDIVIDUAL rankings — the national singles (players) or doubles
    (pairs) board split by each program's home region (census divisions + Outlying),
    each region showing its top `per_region` entries with the national rank carried
    over. Same shape as `regional_ranking_rows` so the region-card template serves
    both. Ordered by scout_intel.US_REGION_ORDER; empty regions dropped."""
    from app.scout_intel import US_REGION_ORDER
    rows = (singles_ranking_rows if view == "singles"
            else doubles_ranking_rows)(division, gender, seed, min_matches)
    groups: dict[str, list] = {}
    for r in rows:
        if r["region"]:
            groups.setdefault(r["region"], []).append(r)
    return [(reg, groups[reg][:per_region]) for reg in US_REGION_ORDER if groups.get(reg)]


def newcomer_ranking_rows(division: str, gender: str, seed: int = DEFAULT_SEED,
                          min_matches: int = 3, limit: int = 50) -> list[dict]:
    """CTA newcomer singles rankings — the national singles board filtered to
    FRESHMEN (base class 'Fr', so a medical-redshirt RS-Fr counts), re-ranked among
    themselves with the national rank kept on the row. D1-only by owner rule (the
    real ITA runs newcomer rankings only for D1); the route enforces that scope —
    this helper just filters whatever universe it's given."""
    from app.world import _base_class
    rows = [r for r in singles_ranking_rows(division, gender, seed, min_matches)
            if _base_class(r.get("class", "") or "") == "Fr"]
    return rows[:limit]


def dashboard_view(division: str, gender: str, seed: int = DEFAULT_SEED) -> dict:
    """Everything the landing dashboard shows for one universe, built from the live
    week-by-week season. Fills in as the world advances (a freshly-started league
    shows preseason ability order, empty leaders/seeds, no champion yet)."""
    from .rankings_data import crest
    import app.world as world
    import app.seasonmode as sm
    from app.ncaa import load_division
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    div = load_division(division, gender)
    rows = ranking_rows(division, gender, seed)

    # Player STR leaders — top of the live STR board, with names from the roster
    # index and W-L from each player's match log (computed only for the top few).
    strmap = sm.season_player_str(sid)
    pidx = sm._pid_index(division, gender)
    board = sorted(((round(s, 1), rel, pid) for pid, (s, rel) in strmap.items()
                    if pid in pidx), reverse=True)[:10]
    recs = sm.player_records(sid)
    leaders = []
    for s, rel, pid in board:
        info = pidx[pid]
        w, l = recs.get(pid, (0, 0))
        abbr, color = crest(info["school"])
        leaders.append({"name": info["name"], "school": info["school"], "abbr": abbr,
                        "color": color, "str": s, "rel": rel, "w": w, "l": l,
                        "pid": pid})

    br = get_bracket(division, gender, seed)
    ratings = sm.power_index(sid)
    top_seeds = []
    if br:
        for p in br.seeds[:8]:
            r = ratings.get(p.school)
            abbr, color = crest(p.school)
            top_seeds.append({"school": p.school, "abbr": abbr, "color": color,
                              "pi": r.pi if r else 0.0, "rec": r.record if r else "0-0",
                              "autobid": p.key in br.autobids})

    s = sm.load_season(sid)
    champion = s["champion"] if s["phase"] == "complete" else None

    top = []
    for r in rows[:15]:
        abbr, color = crest(r.school)
        top.append({"row": r, "abbr": abbr, "color": color})

    # The stage decides what the page leads with (owner brief 2026-12: prominence
    # follows the season phase). Everything below is a fact the sim already
    # recorded, filtered; nothing is scored or ranked by the page itself.
    from app import worldconfig
    w = world.load_world(seed) if world.exists(seed) else None
    stage = (world_stage_key(w, [s["phase"]], [(division, gender)]) if w
             else ("ita" if s["phase"] in ("ita_kickoff", "ita_indoor") else s["phase"]))
    rank = {r.school: r.rk for r in rows}
    POLL = 25

    def _dual(d):
        hw = d.get("winner") == 0
        win, lose = (d["home"], d["away"]) if hw else (d["away"], d["home"])
        wp, lp = ((d["home_points"], d["away_points"]) if hw
                  else (d["away_points"], d["home_points"]))
        wr, lr = rank.get(win, 999), rank.get(lose, 999)
        return {"id": d["id"], "win": win, "lose": lose, "score": f"{wp}-{lp}",
                "wr": wr if wr <= POLL else None, "lr": lr if lr <= POLL else None,
                "upset": lr <= POLL and wr > lr + 10, "conf": bool(d.get("is_conf")),
                "round": d.get("round")}

    # The last slate played: every result with a ranked team in it, ranked
    # meetings and upsets first, the rest by the better team's rank.
    last = [_dual(d) for d in sm.recent_duals(sid) if d.get("status", "final") == "final"]
    last = [x for x in last if x["wr"] or x["lr"]]
    last.sort(key=lambda x: (not x["upset"], not (x["wr"] and x["lr"]),
                             min(x["wr"] or 999, x["lr"] or 999)))
    last_week = max((d["week"] for d in sm.recent_duals(sid)), default=None)

    # What the next click plays: this week's duals with a ranked team in them.
    nxt = []
    if s["phase"] == "regular" and s["current_week"] <= s["total_weeks"]:
        for d in sm.week_duals(sid, s["current_week"]):
            if d["status"] == "final":
                continue
            hr, ar = rank.get(d["home"], 999), rank.get(d["away"], 999)
            if min(hr, ar) <= POLL:
                nxt.append({"id": d["id"], "home": d["home"], "away": d["away"],
                            "hr": hr if hr <= POLL else None, "ar": ar if ar <= POLL else None,
                            "conf": bool(d["is_conf"]), "both": max(hr, ar) <= POLL})
        nxt.sort(key=lambda x: (not x["both"], min(x["hr"] or 999, x["ar"] or 999)))

    # Poll movement: who entered and who moved most, only once there is a week
    # to compare against.
    entered = [r.school for r in rows[:POLL] if r.move is None]
    climbers = sorted((r for r in rows[:POLL] if r.move), key=lambda r: -abs(r.move))[:4]

    bubble = (sm.bubble_watch(sid) if stage in ("regular", "conf_tournaments", "selection")
              and s["current_week"] > s["total_weeks"] // 2 else None)

    return {
        "top_programs": top,
        "leaders": leaders[:8],
        "top_seeds": top_seeds,
        "champion": champion,
        "n_programs": len(rows),
        "n_conferences": len(div.conferences),
        "n_players": len(pidx),
        "phase": s["phase"],
        "stage": stage, "stage_label": STAGE_LABELS.get(
            "offseason" if stage == "pro_offseason" else stage, stage.replace("_", " ").title()),
        "week": s["current_week"], "total_weeks": s["total_weeks"],
        "last": last[:10], "last_n": len(last), "last_week": last_week,
        "next": nxt[:10], "next_n": len(nxt),
        "entered": entered, "climbers": [{"school": r.school, "move": r.move, "rk": r.rk}
                                         for r in climbers],
        "bubble": bubble,
        "user_school": (worldconfig.user_program() or {}).get("school"),
    }


def data_portal_view(division: str, gender: str, seed: int = DEFAULT_SEED) -> dict:
    """ATP/WTA-inspired data portal: one independent surface that wires into the
    live sim and lifts rankings, scores, stat leaders, standings, juniors, and
    recruiting from the deeper pages into a single newsroom/data hub."""
    from .rankings_data import crest
    import app.world as world
    import app.seasonmode as sm
    from app.ncaa import load_division

    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    s = sm.load_season(sid)
    conn = sm._db()
    counts = conn.execute(
        "SELECT COUNT(*) total, SUM(CASE WHEN status='final' THEN 1 ELSE 0 END) final "
        "FROM duals WHERE season_id=?", (sid,)
    ).fetchone()
    conn.close()
    completed = counts["final"] or 0
    total_duals = counts["total"] or 0
    # Include the completed-dual count in the key: during the ITA opener, week and
    # phase stay fixed across several round advances while new finals are written, so
    # without this the portal would serve pre-round results until the phase changed.
    _pkey = (division, gender, sid, s["current_week"], s["phase"], completed)
    _cached = _portal_cache.get(_pkey)
    if _cached is not None:
        return _cached
    div = load_division(division, gender)
    baseline_rows = ranking_rows(division, gender, seed)
    baseline_rank = {r.school: r.rk for r in baseline_rows}
    ratings = sm.power_index(sid)

    wk_move = sm.weekly_movers(sid)                    # week-to-week rank change
    if ratings:
        ranked_programs = sorted(
            (p for p in div.programs if p.school in ratings),
            key=lambda p: ratings[p.school].pi,
            reverse=True,
        )
        live_rankings = []
        for rk, prog in enumerate(ranked_programs[:12], 1):
            r = ratings[prog.school]
            abbr, color = crest(prog.school)
            move = wk_move.get(prog.school) or 0
            live_rankings.append({
                "rk": rk, "school": prog.school, "conf": prog.conf_abbr,
                "rec": r.record, "pi": r.pi, "apr": r.apr, "fqi": r.fqi,
                "move": move, "abbr": abbr, "color": color,
            })
    else:
        live_rankings = []
        for r in baseline_rows[:12]:
            abbr, color = crest(r.school)
            live_rankings.append({
                "rk": r.rk, "school": r.school, "conf": r.conf_abbr,
                "rec": r.rec, "pi": r.pi, "apr": r.apr, "fqi": r.fqi,
                "move": 0, "abbr": abbr, "color": color,
            })

    strmap = sm.season_player_str(sid)
    pidx = sm._pid_index(division, gender)
    recs = sm.player_records(sid)
    player_board = sorted(((round(score, 1), rel, pid) for pid, (score, rel) in strmap.items()
                           if pid in pidx), reverse=True)[:10]
    player_leaders = []
    for score, rel, pid in player_board:
        info = pidx[pid]
        w, l = recs.get(pid, (0, 0))
        abbr, color = crest(info["school"])
        player_leaders.append({
            "pid": pid, "name": info["name"], "school": info["school"],
            "class": info.get("class", ""), "country": info.get("country", ""),
            "secondary_country": info.get("secondary_country"), "w": w, "l": l,
            "str": score, "rel": rel, "abbr": abbr, "color": color,
        })

    standings_leaders = []
    for conf, table in sm.standings(sid).items():
        if not table:
            continue
        leader = table[0]
        abbr, color = crest(leader["school"])
        standings_leaders.append({"conf": conf, "abbr": abbr, "color": color, **leader})
    standings_leaders.sort(key=lambda r: (-r.get("w", 0), r.get("l", 0), r["conf"]))

    recent = []
    for d in sm.recent_duals(sid)[:10]:
        recent.append({
            "id": d["id"], "round": d["round"], "week": d["week"],
            "home": d["home"], "away": d["away"], "winner": d["winner"],
            "home_points": d["home_points"], "away_points": d["away_points"],
            "is_conf": bool(d["is_conf"]),
        })

    upcoming = []
    if s["phase"] == "regular" and s["current_week"] <= s["total_weeks"]:
        for d in sm.week_duals(sid, s["current_week"])[:10]:
            upcoming.append({
                "id": d["id"], "week": d["week"], "home": d["home"], "away": d["away"],
                "is_conf": bool(d["is_conf"]), "conf": d["conf"],
            })

    rg = RECRUIT_GENDERS.get(gender, "male")
    junior_year = world.recruiting_grad_year(seed)
    # The watchlist is six rows. The board behind it is the whole recruiting
    # class run through the junior circuit (full point engine), which on a world
    # whose board has not been built yet held this page — and the one worker
    # thread — for minutes (measured 2026-11: no response in 150 s on a fresh
    # world). So the panel reads the board only when it is already built; the
    # Recruiting pages are where it gets built.
    _klass = world.recruit_class(rg, junior_year, world.active_salt(seed))
    board_ready = bool(getattr(_klass, "circuit_done", False))
    if board_ready:
        juniors = recruiting_hub(rg, junior_year, seed=seed)
    else:                      # the pool's own counts need no junior results
        _rec = _klass.recruits
        juniors = {"top_rows": [], "kpis": {
            "class_size": len(_rec),
            "bluechips": sum(1 for p in _rec if getattr(p, "recruit_stars", 0) >= 5),
            "nations": len({p.country for p in _rec if not p.domestic}),
        }}
    top_prospects = []
    for rk, p, stat, honor in juniors["top_rows"][:6]:
        top_prospects.append({
            "rk": rk, "pid": p.pid, "name": p.name, "country": p.country,
            "secondary_country": p.secondary_country, "grad_year": p.grad_year,
            "stars": p.recruit_stars, "points": p.junior_points, "str": p.junior_str,
        })

    # --- Bracket Watch (bubble) + opener / champion context ---
    bubble = sm.bubble_watch(sid)
    ita_champion = sm.indoor_champion(sid)
    natl_champion = sm.national_champion(sid)

    # --- Form: hot teams (active win streaks), biggest movers, upset flags ---
    hot_teams, movers = [], {"risers": [], "fallers": []}
    if ratings:
        conf_of = {p.school: p.conf_abbr for p in div.programs}
        form = sm.team_form(sid)
        for school, f in form.items():
            if f["streak"] >= 3 and school in ratings:
                ab, co = crest(school)
                hot_teams.append({"school": school, "streak": f["streak"], "last5": f["last5"],
                                  "rec": f"{f['w']}-{f['l']}", "conf": conf_of.get(school, ""),
                                  "abbr": ab, "color": co})
        hot_teams.sort(key=lambda x: -x["streak"])
        hot_teams = hot_teams[:8]
        risers, fallers = [], []
        for rk, p in enumerate(ranked_programs, 1):
            if p.school not in wk_move:                 # only currently-ranked (top-poll) teams
                continue
            m = wk_move[p.school]                       # positions gained/lost, or None = NEW
            ab, co = crest(p.school)
            entry = {"school": p.school, "rk": rk, "conf": p.conf_abbr,
                     "abbr": ab, "color": co, "move": m, "new": m is None}
            if m is None or m > 0:
                risers.append(entry)
            elif m < 0:
                fallers.append(entry)
        movers["risers"] = sorted(risers, key=lambda x: (0 if x["new"] else 1, -(x["move"] or 0)))[:6]
        movers["fallers"] = sorted(fallers, key=lambda x: x["move"])[:6]
    for d in recent:                                   # flag upsets in the score strip
        w_s = d["home"] if d["winner"] == 0 else d["away"]
        l_s = d["away"] if d["winner"] == 0 else d["home"]
        d["upset"] = bool(ratings and w_s in ratings and l_s in ratings
                          and ratings[w_s].pi + 0.03 < ratings[l_s].pi)

    # --- Conference power (average Power Index per league) ---
    from app.ncaa import conf_tier as _conf_tier
    conf_power = []
    if ratings:
        by_conf: dict = {}
        for p in div.programs:
            if p.school in ratings:
                by_conf.setdefault(p.conf_abbr, []).append(ratings[p.school].pi)
        conf_power = sorted(({"conf": c, "avg": sum(v) / len(v), "n": len(v),
                              "tier": _conf_tier(c)}
                             for c, v in by_conf.items()), key=lambda x: -x["avg"])[:8]

    # --- Program prestige board (where every program sits + YoY drift) ----------
    import app.overrides as overrides
    from app.recruit_economy import _prestige_tier
    mom = overrides.get_prestige_momentum()
    prestige_board = []
    for rk, p in enumerate(sorted(div.programs, key=lambda p: p.prestige, reverse=True), 1):
        ab, co = crest(p.school)
        m = mom.get((p.school, gender), 0.0)
        prestige_board.append({
            "rk": rk, "school": p.school, "conf": p.conf_abbr,
            "tier": _conf_tier(p.conf_abbr), "fund_tier": _prestige_tier(p.prestige),
            "base_tier": _prestige_tier(p.prestige - m),
            "prestige": round(p.prestige, 3), "base": round(p.prestige - m, 3),
            "mom": round(m, 3), "abbr": ab, "color": co,
        })
    _nz = [r for r in prestige_board if abs(r["mom"]) >= 0.005]
    prestige_risers = sorted(_nz, key=lambda r: -r["mom"])[:6]
    prestige_fallers = sorted(_nz, key=lambda r: r["mom"])[:6]

    # --- Singles + doubles win leaders ---
    def _win_leaders(rec_map):
        board = []
        for pid, (w, l) in rec_map.items():
            if pid in pidx and w + l >= 3:
                info = pidx[pid]; ab, co = crest(info["school"])
                board.append({"pid": pid, "name": info["name"], "school": info["school"],
                              "country": info.get("country", ""),
                              "secondary_country": info.get("secondary_country"),
                              "w": w, "l": l, "abbr": ab, "color": co})
        return sorted(board, key=lambda x: (-x["w"], x["l"]))[:8]

    singles_leaders = _win_leaders(recs)
    line_recs = sm.player_line_records(sid)
    doubles_map = {pid: (sum(wl[0] for wl in r["doubles"].values()),
                         sum(wl[1] for wl in r["doubles"].values()))
                   for pid, r in line_recs.items()}
    doubles_leaders = _win_leaders(doubles_map)

    _portal_result = {
        "season": s, "phase": s["phase"], "current_week": s["current_week"],
        "total_weeks": s["total_weeks"], "programs": len(div.programs),
        "conferences": len(div.conferences), "players": len(pidx),
        "completed_duals": completed, "total_duals": total_duals,
        "live_rankings": live_rankings, "player_leaders": player_leaders,
        "standings_leaders": standings_leaders[:8], "recent": recent, "upcoming": upcoming,
        "top_prospects": top_prospects, "junior_kpis": juniors["kpis"],
        "grad_year": junior_year, "has_live_results": bool(ratings) or completed > 0,
        "bubble": bubble, "ita_champion": ita_champion, "natl_champion": natl_champion,
        "hot_teams": hot_teams, "movers": movers, "conf_power": conf_power,
        "singles_leaders": singles_leaders, "doubles_leaders": doubles_leaders,
        "prestige_board": prestige_board, "prestige_risers": prestige_risers,
        "prestige_fallers": prestige_fallers,
    }
    if board_ready:            # never memoise the page without its watchlist
        _portal_cache[_pkey] = _portal_result
    return _portal_result


def conferences_for(division: str, gender: str) -> list[str]:
    from app.ncaa import load_division
    return ["All"] + sorted(load_division(division, gender).conferences.keys())


# --------------------------------------------------------------------------
# Recruiting (juniors) — board + profile
# --------------------------------------------------------------------------
from app.juniors import (generate_class, national_rankings, state_rankings,
                         international_rankings, US_STATES,
                         points_rankings, us_points_rankings, nation_points_top)
from app.development import overall_to_str

_recruit_cache: dict = {}
RECRUIT_GENDERS = {"men": "male", "women": "female"}

_RECRUIT_SD = 6.5
_GENDER_VOCAB = {"male": "men", "female": "women"}


RECRUIT_BOARD_N = 1000      # bounded recruiting cadre, all divisions share it


def get_recruits(gender: str, grad_year: int, seed: int = DEFAULT_SEED, division=None):
    """The ONE national recruiting class for the active league — the SAME class the
    simulation signs from and the recruit detail pages resolve against. Generation
    is owned by app.world.recruit_class, keyed by the world's salt, so there is no
    separate web-board universe and pids always match the sim. `division` is
    accepted for caller compatibility but ignored."""
    from app import world
    return world.board_class(gender, grad_year, world.active_salt(seed))


def junior_ranking_rows(gender: str, grad_year: int, scope: str = "world",
                        nation: str = "", sort: str = "rank", desc: bool = True,
                        seed: int = DEFAULT_SEED):
    """Points-ledger junior rankings as (rank, Prospect, stat_line) rows, sortable by
    any almanac column. Scopes: 'world' (everyone), 'us' (all domestic), 'intl' (all
    non-US), 'nation' (one international country)."""
    from app import almanac
    from app.juniors import intl_points_rankings
    klass = get_recruits(gender, grad_year, seed)
    if scope == "us":
        src = us_points_rankings(klass)                 # all domestic (US)
    elif scope == "intl":
        src = intl_points_rankings(klass)               # all non-US
    elif scope == "nation" and nation:
        src = [p for p in points_rankings(klass) if not p.domestic and p.region == nation]
    else:
        src = points_rankings(klass)                    # the whole pool
    stats = {p.pid: almanac.stat_line(p) for p in src}
    src = almanac.sort_recruits(src, stats, sort, desc)
    return [(i, p, stats[p.pid], almanac.honor_chip(p)) for i, p in enumerate(src, 1)]


def junior_leaders(gender: str, grad_year: int, seed: int = DEFAULT_SEED):
    """League-leader mini-boards for the rankings hub (over the whole pool)."""
    from app import almanac
    recruits = get_recruits(gender, grad_year, seed).recruits
    stats = {p.pid: almanac.stat_line(p) for p in recruits}
    return almanac.leaders(recruits, stats)


def junior_feed(gender: str, grad_year: int, seed: int = DEFAULT_SEED) -> dict:
    """The export/wiring contract: a round-trippable JSON bundle of the junior board
    (top 300 by points) — the same compute the live pages use."""
    from app import almanac
    klass = get_recruits(gender, grad_year, seed)
    recruits = points_rankings(klass)
    stats = {p.pid: almanac.stat_line(p) for p in recruits}
    rows = []
    for p in recruits[:300]:
        s = stats[p.pid]
        rows.append({
            "rank": p.points_rank, "pid": p.pid, "name": p.name, "nation": p.country,
            "domestic": p.domestic, "region": p.region, "grad_year": p.grad_year,
            "stars": getattr(p, "recruit_stars", 0), "board_rank": getattr(p, "recruit_rank", None),
            "tenniseye": getattr(p, "tenniseye_stars", 0),
            "points": p.junior_points, "singles_points": p.singles_points,
            "doubles_points": p.doubles_points, "str": p.junior_str,
            "doubles_str": p.junior_doubles_str, "events": p.tournaments_played,
            "doubles_events": p.doubles_played, "w": s["w"], "l": s["l"],
            "win_pct": round(s["pct"], 3), "titles": s["titles"], "finals": s["finals"],
            "honors": getattr(p, "junior_badges", None) or [],
        })
    return {"gender": gender, "grad_year": grad_year, "count": len(recruits), "board": rows}


# --- Class-strength scoring -------------------------------------------------
# A class is judged by its TOP 3 recruits, on two axes at once:
#   • combined STR  (how good they are — rewards depth, three studs > one + filler)
#   • average national rank (how highly regarded — sqrt-softened)
#   ClassScore = 0.1 × Σ STR(top3) × sqrt(1000 / avg rank(top3))
# The 0.1 just lands it on a ~100 scale (a strong class clears 100, e.g. 115.4).
_CLASS_SCORE_SCALE = 0.1
_RANK_SCORE_NUMERATOR = 1000.0


def _top3(recruits: list):
    """A program's three best signees by national rank (only ranked recruits)."""
    ranked = [p for p in recruits if (getattr(p, "recruit_rank", 0) or 0) > 0]
    return sorted(ranked, key=lambda p: p.recruit_rank)[:3]


def _class_score(recruits: list) -> float:
    top = _top3(recruits)
    if not top:
        return 0.0
    sum_str = sum(p.str_value() for p in top)
    avg_rank = sum(p.recruit_rank for p in top) / len(top)
    return _CLASS_SCORE_SCALE * sum_str * (_RANK_SCORE_NUMERATOR / avg_rank) ** 0.5


def _signee_outcomes(pids: list[str], seed: int = DEFAULT_SEED) -> dict:
    """How archived signees turned out, from the persisted world store:
    {pid: {status, school, division, cls, str_now}}. Status: 'Active' (on a
    current-year roster — school shows a transfer), 'Grad' (in world_graduates,
    with their final STR), 'Left' (enrolled once, no longer rostered), or None
    (never appeared on a persisted roster)."""
    import app.world as world
    w = world.load_world(seed)
    if not w or not pids:
        return {}
    latest: dict = {}
    grads: dict = {}
    conn = world._db()
    try:
        for i in range(0, len(pids), 400):          # stay under SQLite's variable cap
            chunk = pids[i:i + 400]
            marks = ",".join("?" * len(chunk))
            for r in conn.execute(
                    f"SELECT pid, year, division, school, data FROM world_roster"
                    f" WHERE world_id=? AND pid IN ({marks}) ORDER BY year",
                    [w["id"], *chunk]).fetchall():
                latest[r["pid"]] = r                # ordered by year → last write = newest
            for r in conn.execute(
                    f"SELECT pid, year, division, str FROM world_graduates"
                    f" WHERE world_id=? AND pid IN ({marks})",
                    [w["id"], *chunk]).fetchall():
                grads[r["pid"]] = r
    finally:
        conn.close()
    out: dict = {}
    for pid in pids:
        if pid in grads:
            g = grads[pid]
            out[pid] = {"status": "Grad", "school": (latest[pid]["school"] if pid in latest else ""),
                        "division": g["division"], "cls": "",
                        "str_now": round(g["str"], 1) if g["str"] else None}
            continue
        r = latest.get(pid)
        if not r:
            out[pid] = None
            continue
        p = world.prospect_from_dict(json.loads(r["data"]))
        out[pid] = {"status": "Active" if r["year"] == w["year"] else "Left",
                    "school": r["school"], "division": r["division"],
                    "cls": getattr(p, "class_year", ""),
                    "str_now": round(p.str_value(), 1)}
    return out


def signing_tracker(gender: str, division: str | None = None,
                    seed: int = DEFAULT_SEED, year: int | None = None) -> dict:
    import app.world as world
    from app.ncaa import load_division
    from .rankings_data import crest
    w = world.load_world(seed)
    cur = w["year"] if w else 0
    # Season picker: the current cycle (even before its first commit) + every
    # archived class — world_signing keeps every year (recruiting-class archive).
    years = sorted(set(world.signing_years(seed)) | {cur}, reverse=True)
    if year is None or year not in years:
        year = cur
    is_archive = year != cur
    by_school = world.signings(seed, year=year).get(gender, {})
    if division:                                    # scope to one classification (D1–D4)
        in_div = {p.school for p in load_division(division, gender).programs}
        by_school = {s: r for s, r in by_school.items() if s in in_div}
    classes = []
    commitments = []
    for school, recruits in by_school.items():
        stars = [getattr(p, "recruit_stars", 0) for p in recruits]
        abbr, color = crest(school)
        commits = sorted(recruits, key=lambda p: getattr(p, "recruit_rank", 1e9))
        classes.append({
            "school": school, "abbr": abbr, "color": color, "n": len(recruits),
            "score": round(_class_score(recruits), 1),         # the ranking metric
            "blue": sum(1 for p in recruits if getattr(p, "recruit_tier", "") == "Blue Chip"),
            "total_stars": sum(stars), "avg_stars": round(sum(stars) / len(stars), 2) if stars else 0.0,
            "five": sum(1 for x in stars if x >= 5), "four": sum(1 for x in stars if x == 4),
            "three": sum(1 for x in stars if x == 3), "two": sum(1 for x in stars if x == 2),
            "one": sum(1 for x in stars if x == 1),
            "breakdown": star_breakdown(stars),
            "commits": commits[:5],
        })
        for p in recruits:
            commitments.append({"p": p, "school": school, "abbr": abbr, "color": color,
                                "stars": getattr(p, "recruit_stars", 0)})
    classes.sort(key=lambda c: (-c["score"], -c["total_stars"], c["school"]))
    for i, c in enumerate(classes, 1):
        c["rank"] = i
    commitments.sort(key=lambda r: getattr(r["p"], "recruit_rank", 1e9))
    # Archived class: enrich every commit with how they turned out (current/last
    # team, status, STR at signing → STR now) so past classes answer "was this
    # class any good, and who panned out?".
    if is_archive:
        outcomes = _signee_outcomes([r["p"].pid for r in commitments], seed)
        for r in commitments:
            r["out"] = outcomes.get(r["p"].pid)
            r["str_sign"] = round(r["p"].str_value(), 1)
            o = r["out"]
            r["delta"] = (round(o["str_now"] - r["str_sign"], 1)
                          if o and o.get("str_now") is not None else None)
    flipped_total = sum(1 for school_pl in by_school.values()
                        for p in school_pl if getattr(p, "flips", 0) > 0)
    return {"classes": classes, "commitments": commitments,
            "total_signed": sum(c["n"] for c in classes), "n_programs": len(classes),
            "n_flipped": flipped_total,
            "year": year, "archive": is_archive,
            "class_of": world.display_base_year() + year + 1,
            "years": [{"val": y, "label": f"Class of {world.display_base_year() + y + 1}"
                       + ("" if y != cur else " (live)")} for y in years]}


def star_breakdown(stars: list[int]) -> list[dict]:
    """Per-tier signed counts, 5★ down to 1★ — the spread a class actually
    pulled in (a powerhouse skews high, a developmental program skews low)."""
    return [{"stars": s, "n": sum(1 for x in stars if x == s)} for s in (5, 4, 3, 2, 1)]


def team_recruiting_class(gender: str, school: str, seed: int = DEFAULT_SEED) -> dict:
    import app.world as world
    from .rankings_data import crest
    recruits = world.signings(seed).get(gender, {}).get(school, [])
    stars = [getattr(p, "recruit_stars", 0) for p in recruits]
    abbr, color = crest(school)
    commits = sorted(recruits, key=lambda p: getattr(p, "recruit_rank", 1e9))
    return {
        "school": school, "abbr": abbr, "color": color, "n": len(recruits),
        "score": round(_class_score(recruits), 1),              # top-3: 0.1 × ΣSTR × sqrt(1000/avgRank)
        "blue": sum(1 for p in recruits if getattr(p, "recruit_tier", "") == "Blue Chip"),
        "five": sum(1 for x in stars if x >= 5), "four": sum(1 for x in stars if x == 4),
        "three": sum(1 for x in stars if x == 3), "two": sum(1 for x in stars if x == 2),
        "one": sum(1 for x in stars if x == 1),
        "breakdown": star_breakdown(stars),
        "total_stars": sum(stars), "avg_stars": round(sum(stars) / len(stars), 2) if stars else 0.0,
        "commits": commits,
    }


# ---- The Wire (every transfer, every year) ------------------------------------
#
# Portal Rankings grades ONE transfer class: which programs got better this window.
# The Wire answers the other question — where has this player been — so it reads the
# whole `world_portal_move` archive at once and puts a career on every row. No new
# table: the archive already stores year, cycle, gender, kind, pid, name, STR and both
# school+division ends of every committed move.
#
# ⚠️ Division is ARCHIVED per move; conference is looked up LIVE, and that asymmetry is
# deliberate. `src_div`/`dest_div` are what the programs were at the time and must stay
# that way — a 2027 dual really was played in D1 even if the program sits in D2 now. A
# conference, though, is how you FIND a program ("show me everything into the SEC"), and
# you search by the league it plays in today, not the one it left. So the lookup indexes
# a school across ALL FOUR division files rather than the division the row recorded: read
# it out of `dest_div` and a realigned program (the JVC went D1 -> D2) would be looked up
# in a file it is no longer in and come back unaffiliated.
_WIRE_KINDS = {
    "riser": ("Rise", "a player moving UP — the portal's whole point"),
    "cascade": ("Depth", "displaced by an incoming riser, cascading down"),
    "pro": ("Pro", "an ex-tour player entering college through the portal"),
}
_DIV_RANK = {"D1": 0, "D2": 1, "D3": 2, "D4": 3, "PRO": -1}
_CYCLE_LABEL = {"preseason": "Preseason", "fall": "Fall"}

_wire_prog_cache: dict = {}


def _wire_programs(gender: str) -> dict:
    """school -> {div, conf, conf_name} across all four divisions, as they stand TODAY.

    Cached for the process: the division JSON is static at runtime (rebuilding it is a
    deploy), and `ncaa.load_division` parses the file and derives prestige on every call,
    which is far too heavy for a page that touches every school in a 10-year archive.
    Computed into a LOCAL and published — never read back out of the dict it just wrote
    (the gthread worker rule; see CLAUDE.md)."""
    from app.ncaa import load_division
    hit = _wire_prog_cache.get(gender)
    if hit is not None:
        return hit
    out: dict = {}
    for division in ("D1", "D2", "D3", "D4"):
        try:
            div = load_division(division, gender)
        except FileNotFoundError:
            continue
        for p in div.programs:
            out[p.school] = {"div": p.division, "conf": p.conf_abbr, "conf_name": p.conf}
    _wire_prog_cache[gender] = out
    return out


def _wire_end(school: str, div: str, progs: dict) -> dict:
    """One end of a move: the school, the division it was in AT THE TIME, and the
    conference it plays in NOW. `Pros` is the synthetic pool ex-tour players arrive
    from — not a program, so it has no conference and never gets a crest link."""
    from .rankings_data import crest
    meta = progs.get(school) or {}
    abbr, color = crest(school) if school and school != "Pros" else ("PRO", "#2f6f4f")
    return {"school": school, "div": div, "abbr": abbr, "color": color,
            "conf": meta.get("conf", ""), "conf_name": meta.get("conf_name", ""),
            "real": bool(school) and school != "Pros"}


def wire_view(seed: int = DEFAULT_SEED, gender: str = "all", division: str = "All",
              conf: str = "All", kind: str = "All", year="all", sort: str = "recent",
              q: str = "") -> dict:
    """The Wire: every archived portal move in the world's history, filterable.

    Filters match EITHER end of a move. "Show me D1" means D1 departures as well as D1
    arrivals — a wire that only matched the destination would hide exactly the story a
    coach is looking for, which is who left.

    Every row carries the player's WHOLE trajectory, and the chain is built from the
    UNFILTERED archive on purpose: narrowing to one conference must not truncate the
    career it is showing you. That is the point of the page — a player who went
    Jefferson State -> UNLV -> Pros reads as one line without opening their profile."""
    import app.world as world
    g = gender if gender in ("men", "women") else "all"
    moves = world.all_portal_moves(seed, g if g != "all" else None)
    if not moves:
        return {"rows": [], "years": [], "confs": [], "kinds": list(_WIRE_KINDS),
                "gender": g, "division": division, "conf": conf, "kind": kind,
                "year": year, "sort": sort, "q": q, "kpis": {}, "total": 0}

    progs = {gg: _wire_programs(gg) for gg in ({"men", "women"} if g == "all" else {g})}

    # --- trajectories, over the FULL archive (before any filter) ---
    chains: dict = {}
    for m in moves:                                   # already chronological
        chains.setdefault(m["pid"], []).append(m)

    def journey(pid: str) -> list[str]:
        hops = chains[pid]
        return [hops[0]["src_school"]] + [h["dest_school"] for h in hops]

    def now_at(pid: str, gender: str) -> str:
        """The division to open a player's profile in — their CURRENT program's, never
        this row's.

        `/player` resolves the live season from the universe in the URL, so an old row
        built from its own `dest_div` sends a transferred player to a universe they left.
        A 2027 D1 -> D3 row would open the D3 season for someone who has since gone back
        up, dropping them onto the persisted-player fallback with none of their current
        records, ranking or stats. Every row of a career therefore points at the same
        place: the last destination in the chain, resolved through TODAY'S division for
        that school (the same live lookup the conference column uses, so a realigned
        program still lands in the universe it actually plays in)."""
        last = chains[pid][-1]
        meta = progs.get(gender, {}).get(last["dest_school"]) or {}
        return meta.get("div") or last["dest_div"]

    # Where THIS move sits in that player's career. A chain of n moves visits n+1
    # schools, so hop i runs journey[i] -> journey[i+1]; the row lights those two so a
    # middle transfer reads as a middle transfer rather than as the whole career.
    # Counted while walking `moves` in the same chronological order the chains were
    # built in, rather than keyed on the dicts themselves.
    hop_no: dict = {}

    rows = []
    for m in moves:
        hop = hop_no.get(m["pid"], 0)
        hop_no[m["pid"]] = hop + 1
        p = progs.get(m["gender"], {})
        src = _wire_end(m["src_school"], m["src_div"], p)
        dst = _wire_end(m["dest_school"], m["dest_div"], p)
        label, why = _WIRE_KINDS.get(m["kind"], (m["kind"].title(), ""))
        d_src, d_dst = _DIV_RANK.get(m["src_div"], 9), _DIV_RANK.get(m["dest_div"], 9)
        rows.append({
            "year": m["year"], "year_label": world.display_base_year() + m["year"],
            "cycle": m["cycle"], "cycle_label": _CYCLE_LABEL.get(m["cycle"], m["cycle"].title()),
            "gender": m["gender"], "pid": m["pid"], "name": m["name"],
            "str": round(m["str"], 1), "kind": m["kind"], "kind_label": label, "why": why,
            # negative = moved UP a division (D2 -> D1), positive = down, 0 = lateral
            "step": d_dst - d_src,
            "src": src, "dest": dst,
            "journey": journey(m["pid"]), "hops": len(chains[m["pid"]]),
            "hop": hop, "now_div": now_at(m["pid"], m["gender"]),
        })

    # --- the dropdowns describe THIS archive, not the whole league. A conference
    # nobody has ever transferred into is noise in the filter. (Same rule as
    # scout_intel.portal_search_states.) ---
    years = sorted({r["year"] for r in rows}, reverse=True)
    confs = sorted({c for r in rows for c in (r["src"]["conf"], r["dest"]["conf"]) if c})

    try:
        yr = int(year)
    except (TypeError, ValueError):
        yr = None
    if yr is not None:
        rows = [r for r in rows if r["year"] == yr]
    if division != "All":
        rows = [r for r in rows if division in (r["src"]["div"], r["dest"]["div"])]
    if conf != "All":
        rows = [r for r in rows if conf in (r["src"]["conf"], r["dest"]["conf"])]
    if kind != "All":
        rows = [r for r in rows if r["kind"] == kind]
    if q:
        needle = q.strip().lower()
        rows = [r for r in rows if needle in r["name"].lower()
                or needle in r["src"]["school"].lower()
                or needle in r["dest"]["school"].lower()]

    order = {
        "recent": lambda r: (-r["year"], -world._CYCLE_ORDER.get(r["cycle"], 9), r["name"]),
        "oldest": lambda r: (r["year"], world._CYCLE_ORDER.get(r["cycle"], 9), r["name"]),
        "str": lambda r: (-r["str"], r["name"]),
        "name": lambda r: (r["name"], r["year"]),
        "journey": lambda r: (-r["hops"], r["name"], r["year"]),
    }
    rows.sort(key=order.get(sort, order["recent"]))

    ups = sum(1 for r in rows if r["step"] < 0)
    # Every KPI counts the ROWS ON SCREEN. `years` is the unfiltered archive because the
    # dropdown has to keep offering seasons you have filtered away — reusing it here read
    # "10 seasons archived" beside a single season's move count, which is two different
    # populations in one sentence.
    kpis = {
        "moves": len(rows), "players": len({r["pid"] for r in rows}),
        "up": ups, "down": sum(1 for r in rows if r["step"] > 0),
        "lateral": len(rows) - ups - sum(1 for r in rows if r["step"] > 0),
        "avg_str": round(sum(r["str"] for r in rows) / len(rows), 1) if rows else 0.0,
        "seasons": len({r["year"] for r in rows}),
        "multi": len({r["pid"] for r in rows if r["hops"] > 1}),
    }
    return {"rows": rows, "years": years, "confs": confs, "kinds": list(_WIRE_KINDS),
            "gender": g, "division": division, "conf": conf, "kind": kind,
            "year": year, "sort": sort, "q": q, "kpis": kpis, "total": len(rows)}


# ---- Portal Rankings (transfer-class board, On3/247 style) ---------------------
_PORTAL_SCORE_SCALE = 0.1   # top-3 STR sum × this → a readable "points" number (~15-18 strong)


def _portal_score(movers: list) -> float:
    """Score a portal class the same TOP-3 shape as recruiting, but on STR — portal movers
    carry a live STR, not a recruit rank. Σ of the three best STRs × scale."""
    top = sorted(movers, key=lambda m: m["str"], reverse=True)[:3]
    return _PORTAL_SCORE_SCALE * sum(m["str"] for m in top) if top else 0.0


def portal_class_rankings(seed: int = DEFAULT_SEED, gender: str = "all",
                          division: str = "All", year=None) -> dict:
    """Transfer-class rankings for a portal year — every program's IN class (risers + pros +
    depth it picked up) vs what it LOST, scored + ranked like recruiting classes. Filterable
    by year / gender / classification (D1–D4 or All), so a lower-division coach can see which
    D3/D4 programs actually got better in the window. Reads the durable `world_portal_move`
    archive, so past years stay available."""
    import app.world as world
    from .rankings_data import crest
    years = world.portal_years(seed)
    year_opts = [{"val": y, "label": world.display_base_year() + y} for y in years]
    if not years:
        return {"year": None, "year_label": None, "years": [], "classes": [], "gender": gender,
                "division": division, "kpis": {}, "n_programs": 0, "total_moves": 0}
    try:
        year = int(year)
    except (TypeError, ValueError):
        year = None
    if year not in years:
        year = years[0]
    g = gender if gender in ("men", "women") else "all"
    moves = world.portal_moves(seed, year, g if g != "all" else None)

    prog: dict = {}

    def _p(school):
        return prog.setdefault(school, {"in": [], "out": [], "div": ""})

    for m in moves:
        pin = _p(m["dest_school"])                      # this school is the destination = a gain
        pin["in"].append(m)
        if not pin["div"]:
            pin["div"] = m["dest_div"]
        # the source lost the player (rose away, or was bumped down). Pros come from the
        # synthetic "Pros" pool — not a real program — so they never count as an OUT.
        if m["src_school"] and m["src_school"] != "Pros":
            pout = _p(m["src_school"])
            pout["out"].append(m)
            if not pout["div"]:
                pout["div"] = m["src_div"]

    classes = []
    for school, d in prog.items():
        div = d["div"]
        if division != "All" and div != division:
            continue
        ins, outs = d["in"], d["out"]
        in_str = [m["str"] for m in ins]
        out_str = [m["str"] for m in outs]
        score = _portal_score(ins)
        abbr, color = crest(school)
        classes.append({
            "school": school, "abbr": abbr, "color": color, "div": div,
            "in_n": len(ins), "in_avg": round(sum(in_str) / len(in_str), 1) if in_str else 0.0,
            "out_n": len(outs), "out_avg": round(sum(out_str) / len(out_str), 1) if out_str else 0.0,
            "risers": sum(1 for m in ins if m["kind"] == "riser"),
            "pros": sum(1 for m in ins if m["kind"] == "pro"),
            "depth": sum(1 for m in ins if m["kind"] == "cascade"),
            "score": round(score, 1),
            "net": round(score - _portal_score(outs), 1),   # improved (+) / maintained / lost (−)
            "best": sorted(ins, key=lambda m: m["str"], reverse=True)[:5],
        })
    classes.sort(key=lambda c: (-c["score"], -c["net"], c["school"]))
    for i, c in enumerate(classes, 1):
        c["rank"] = i

    # KPIs describe the board you're LOOKING at, so scope them to acquisitions that LANDED in
    # the selected classification (by dest_div). A player who came FROM a higher division still
    # counts here — they landed in this division — so a lower program signing a D1-origin player
    # shows on its own board; only pickups landing in OTHER divisions drop off.
    kpi_moves = moves if division == "All" else [m for m in moves if m["dest_div"] == division]
    all_str = [m["str"] for m in kpi_moves]
    kpis = {
        "total_moves": len(kpi_moves),
        "risers": sum(1 for m in kpi_moves if m["kind"] == "riser"),
        "pros": sum(1 for m in kpi_moves if m["kind"] == "pro"),
        "depth": sum(1 for m in kpi_moves if m["kind"] == "cascade"),
        "avg_str": round(sum(all_str) / len(all_str), 1) if all_str else 0.0,
        "programs": len(classes),
        "top_pickup": max(kpi_moves, key=lambda m: m["str"]) if kpi_moves else None,
    }
    return {"year": year, "year_label": world.display_base_year() + year, "years": year_opts,
            "classes": classes, "gender": g, "division": division, "kpis": kpis,
            "n_programs": len(classes), "total_moves": len(kpi_moves)}


def recruiting_hub(gender: str, grad_year: int, seed: int = DEFAULT_SEED) -> dict:
    """The Recruiting HQ landing: class KPIs + top prospects + league leaders — the
    data-portal overview that ties the dense sub-pages together."""
    from app import almanac
    klass = get_recruits(gender, grad_year, seed)
    recruits = points_rankings(klass)
    stats = {p.pid: almanac.stat_line(p) for p in recruits}
    intl = [p for p in recruits if not p.domestic]
    kpis = {
        "class_size": len(recruits),
        "intl_pct": round(100 * len(intl) / max(1, len(recruits))),
        "bluechips": sum(1 for p in recruits if getattr(p, "recruit_stars", 0) >= 5),
        "fourstar": sum(1 for p in recruits if getattr(p, "recruit_stars", 0) == 4),
        "nations": len({p.country for p in intl}),
        "states": len({p.region for p in recruits if p.domestic}),
        "top": recruits[0] if recruits else None,
    }
    top_rows = [(p.points_rank, p, stats[p.pid], almanac.honor_chip(p)) for p in recruits[:12]]
    return {"kpis": kpis, "top_rows": top_rows, "leaders": almanac.leaders(recruits, stats)}


_tour_cache: dict = {}


def _tournament_index(gender, grad_year, seed):
    key = (gender, grad_year, seed)
    if key not in _tour_cache:
        from app import almanac
        _tour_cache[key] = almanac.tournament_index(get_recruits(gender, grad_year, seed).recruits)
    return _tour_cache[key]


def junior_tournaments(gender: str, grad_year: int, tier: str = "", seed: int = DEFAULT_SEED):
    from app import almanac
    tours = list(_tournament_index(gender, grad_year, seed).values())
    if tier and tier != "All":
        tours = [t for t in tours if t["level"] == tier]
    return [{"name": t["name"], "week": t["week"], "level": t["level"],
             "champion": t["champion"], "finalist": t["finalist"],
             "n_entrants": len(t["entrants"])}
            for t in almanac.sort_tournaments(tours)]


def junior_tournament_detail(gender: str, grad_year: int, name: str, seed: int = DEFAULT_SEED):
    from app import almanac
    t = _tournament_index(gender, grad_year, seed).get(name)
    if not t:
        return None
    return {"name": t["name"], "week": t["week"], "level": t["level"],
            "champion": t["champion"], "finalist": t["finalist"],
            "n_entrants": len(t["entrants"]), "rounds": almanac.tournament_rounds(t["matches"])}


def junior_nation_boards(gender: str, grad_year: int, seed: int = DEFAULT_SEED):
    from app import almanac
    klass = get_recruits(gender, grad_year, seed)
    return [(nat, [(i, p, almanac.stat_line(p), almanac.honor_chip(p))
                   for i, p in enumerate(players, 1)])
            for nat, players in nation_points_top(klass)]


# ---- Junior Setup: in-game tuning of the junior-circuit knobs (no code editor) ----
_JR_KEYS = {"jr_season_weeks", "jr_draw_size", "jr_dev_years", "jr_doubles_weight", "jr_bands"}


def junior_setup_view() -> dict:
    from app.junior_circuit import (_jr_config, BANDS, SEASON_WEEKS, DRAW_SIZE,
                                    JUNIOR_DEV_YEARS, DOUBLES_WEIGHT)
    cur = _jr_config()
    return {
        "weeks": cur["weeks"], "draw": cur["draw"], "dev": cur["dev"],
        "doubles_weight": cur["doubles_weight"],
        "bands": [(t, round(f * 100)) for t, f in cur["bands"]],
        "defaults": {"weeks": SEASON_WEEKS, "draw": DRAW_SIZE, "dev": JUNIOR_DEV_YEARS,
                     "doubles_weight": DOUBLES_WEIGHT,
                     "bands": [(t, round(f * 100)) for t, f in BANDS]},
    }


def save_junior_setup(form) -> None:
    import json
    from app import worldconfig
    from app.junior_circuit import BANDS

    def _num(key, default):
        try:
            return float(form.get(key, default))
        except (TypeError, ValueError):
            return default

    worldconfig.set("jr_season_weeks", str(int(_num("season_weeks", 14))))
    worldconfig.set("jr_draw_size", str(int(_num("draw_size", 32))))
    worldconfig.set("jr_dev_years", str(_num("dev_years", 1.0)))
    worldconfig.set("jr_doubles_weight", str(_num("doubles_weight", 0.25)))
    base = dict(BANDS)
    bands = [[tier, max(0.0, min(1.0, _num(f"band_{tier}", base[tier] * 100) / 100.0))]
             for tier, _ in BANDS]
    worldconfig.set("jr_bands", json.dumps(bands))
    _recruit_cache.clear()
    _tour_cache.clear()


def reset_junior_setup() -> None:
    from app import worldconfig
    for k in _JR_KEYS:
        worldconfig.set(k, "")
    _recruit_cache.clear()
    _tour_cache.clear()


def get_recruit(gender: str, grad_year: int, pid: str, seed: int = DEFAULT_SEED, division=None):
    """Resolve a player for /recruit/<pid> in a strict order:
      1. persisted signed/committed/rostered data (anyone tied to a team),
      2. the canonical active-world recruit class,
    and NEVER the old DEFAULT_SEED web-board class."""
    from app import world
    p = world.find_persisted_player(pid, seed)
    if p is not None:
        # A signed player resolves out of world_signing here; stamp where they
        # signed so the profile shows "Signed with X" instead of the open board.
        smap = _signed_school_map(gender, grad_year, seed)
        p.commit_school = smap.get(pid)
        p.committed = p.commit_school is not None
        # The junior circuit now runs lazily (board_class), so a recruit signed
        # before any board view was viewed has an EMPTY junior résumé on its
        # persisted blob. For an active-class signee, re-resolve the résumé live
        # by pid — it's deterministic from the world salt, so it's the SAME data
        # the open board shows. (Junior data is a current-class board concern;
        # rostered/past players never surface it — see get_recruit callers.)
        if pid in smap:
            _overlay_junior_resume(p, gender, grad_year, seed)
        return p
    klass = get_recruits(gender, grad_year, seed)
    _apply_committed_flag(klass, gender, grad_year)
    return next((q for q in klass.recruits if q.pid == pid), None)


# Everything the junior circuit freezes onto a recruit — both the persisted
# dataclass fields (junior_str/results/badges/…) and the dynamic board fields
# (points ledger, doubles, ranks). Overlaid live onto a signed recruit whose
# persisted blob predates the circuit run. Keep in sync with junior_circuit's
# freeze step + juniors.points_rankings.
_JUNIOR_RESUME_FIELDS = (
    "junior_tier", "junior_str", "junior_str_reliability",
    "junior_results", "junior_matches", "ranking_history", "junior_badges",
    "singles_points", "doubles_points", "junior_points",
    "tournaments_played", "doubles_played",
    "junior_doubles_str", "junior_doubles_results", "junior_doubles_matches",
    "points_rank",
    "tenniseye_rank", "tenniseye_tier", "tenniseye_stars",
)


def _overlay_junior_resume(p, gender: str, grad_year: int, seed: int = DEFAULT_SEED) -> None:
    """Copy the live junior-circuit résumé from the active board class onto a
    persisted signed recruit `p` (matched by pid). Triggers the lazy circuit via
    `get_recruits` → `world.board_class`, then mirrors every junior field so the
    signee's profile is identical to the open-board view."""
    klass = get_recruits(gender, grad_year, seed)        # board_class → ensures circuit
    live = next((q for q in klass.recruits if q.pid == p.pid), None)
    if live is None:
        return
    for f in _JUNIOR_RESUME_FIELDS:
        if hasattr(live, f):
            setattr(p, f, getattr(live, f))


_REV_RECRUIT_GENDERS = {v: k for k, v in RECRUIT_GENDERS.items()}


def _signed_school_map(gender: str, grad_year: int, seed: int = DEFAULT_SEED) -> dict:
    """{pid: school} for recruits who have signed in the active class, or {} when
    `grad_year` isn't the class currently being signed. The active signing class
    is `BASE_YEAR + world.year + 1` (see world.recruiting_grad_year), NOT the bare
    world year — the previous `w["year"] != grad_year` guard compared an integer
    season index (0,1,2…) to a calendar year and so always cleared the flag."""
    import app.world as world
    w = world.load_world(seed)
    # Identity compare: `grad_year` is the recruit class KEY (seeds board_class,
    # keys world_signing) and stays a calendar identity year — never display-offset.
    if not w or world.BASE_YEAR + w["year"] + 1 != grad_year:
        return {}
    wgender = _REV_RECRUIT_GENDERS.get(gender, gender)
    return {p.pid: school
            for school, pl in world.signings(seed).get(wgender, {}).items()
            for p in pl}


def _apply_committed_flag(klass, gender: str, grad_year: int) -> None:
    smap = _signed_school_map(gender, grad_year)
    for p in klass.recruits:
        p.commit_school = smap.get(p.pid)
        p.committed = p.commit_school is not None


def recruit_rows(gender: str, grad_year: int, scope: str = "national", state: str = "",
                 division: str = "D1", unsigned_only: bool = False):
    klass = get_recruits(gender, grad_year, division=division)
    _apply_committed_flag(klass, gender, grad_year)
    if scope == "state":
        src = state_rankings(klass, state)
    elif scope == "intl":
        src = international_rankings(klass)
    else:
        src = national_rankings(klass)
    if unsigned_only:
        src = [q for q in src if not getattr(q, "committed", False)]
    from app.juniors import recruit_grade
    n = len(klass.recruits)
    # (board_rank, Prospect, rating100, composite) — grade reflects the *national*
    # board position even on state/intl boards, exactly like a real composite.
    out = []
    for i, p in enumerate(src, 1):
        rating, comp = recruit_grade(getattr(p, "recruit_rank", i) or i, n)
        out.append((i, p, rating, comp))
    return out


SCOUT_ATTRS = [
    ("first_serve_power", "Serve Power"), ("first_serve_accuracy", "Serve Accuracy"),
    ("return_quality", "Return"), ("forehand_power", "Forehand"),
    ("backhand_power", "Backhand"), ("groundstroke_consistency", "Consistency"),
    ("net_play", "Net Play"), ("speed", "Speed"), ("stamina", "Stamina"),
    ("composure", "Composure"), ("clutch", "Clutch"),
]


def scout_bars(p):
    return [(label, p.current_grade(key)) for key, label in SCOUT_ATTRS]


def recruit_profile(p, division: str, gender: str, grad_year: int):
    rg = RECRUIT_GENDERS.get(gender, "male") if gender in RECRUIT_GENDERS else gender
    klass = get_recruits(rg, grad_year, division=division)
    if p.domestic:
        regional = state_rankings(klass, p.region)
        region_rank = next((i for i, q in enumerate(regional, 1) if q.pid == p.pid), None)
        region_label = p.region
    else:
        intl = international_rankings(klass)
        region_rank = next((i for i, q in enumerate(intl, 1) if q.pid == p.pid), None)
        region_label = "International"

    from app.recruiting import build_recruiting, schools_from_programs, academic_sat
    programs = all_gender_programs(gender)
    schools = schools_from_programs(programs)
    rec = build_recruiting(p, schools, seed_salt=f"{grad_year}")

    # Roster fit / playing time: for the schools on the board, show the program's
    # current starting-card OVRs and where this recruit projects to slot — the same
    # signal the sim's recruiting model weighs (see world._pick_school). The card is
    # the division's lineup size (D1/D4 field 10, D2/D3 eight). Only the ~handful
    # of offer schools are built (rosters are cached), so this stays cheap. The
    # `top6`/`sixth` keys are stored names the recruit page reads: the card list,
    # and the LAST STARTER's OVR (the bar a recruit must clear to start).
    from app.ncaa import build_roster, lineup_size
    prog_by_name = {pr.school: pr for pr in programs}
    recruit_ovr = p.current_overall()
    roster_fit = {}
    for o in rec.offers:
        pr = prog_by_name.get(o.school)
        if pr is None:
            continue
        _lu = lineup_size(pr.division)
        ovrs = sorted((pl.current_overall() for pl in build_roster(pr)), reverse=True)
        last = ovrs[_lu - 1] if len(ovrs) >= _lu else None
        if last is None or recruit_ovr >= last:
            slot = "Starter"
        elif len(ovrs) >= _lu + 2 and recruit_ovr >= ovrs[_lu + 1]:
            slot = "Rotation"
        else:
            slot = "Depth"
        roster_fit[o.school] = {
            "slot": slot,
            "top6": [round(x) for x in ovrs[:_lu]],
            "sixth": round(last) if last is not None else None,
            "card": _lu,
        }

    from app.junior_circuit import TIER_LABELS
    from app.juniors import grade_letter

    # Confidence in the commit favourite: a function of how far the StrikePred.
    # leader is clear of the field (HIGH / MED / LOW), mirroring a crystal ball.
    pct = rec.predicted_pct
    runner_up = rec.offers[1].strikeprediction if len(rec.offers) > 1 else 0
    lead = pct - runner_up
    if pct >= 65 or lead >= 30:
        confidence = "HIGH"
    elif pct >= 40 or lead >= 12:
        confidence = "MED"
    else:
        confidence = "LOW"

    return {
        "national_rank": p.recruit_rank,
        "region_rank": region_rank,
        "region_label": region_label,
        "points_rank": getattr(p, "points_rank", None),
        "junior_points": getattr(p, "junior_points", 0),
        "tournaments_played": getattr(p, "tournaments_played", 0),
        "junior_str": getattr(p, "junior_str", None),
        "junior_tier_label": TIER_LABELS.get(p.junior_tier, ""),
        "recruiting": rec,
        "roster_fit": roster_fit,
        "sat": academic_sat(getattr(p, "academic_rating", None)),
        "scout_bars": scout_bars(p),
        # TennisEye's results-based tier, lettered instead of starred so it's
        # never visually confusable with the board's fogged stars — same
        # TIER_CUTOFFS pyramid, just a different alphabet. See
        # docs/DESIGN-recruit-rating-clarity.md.
        "te_grade": grade_letter(getattr(p, "tenniseye_tier", "")),
        "confidence": confidence,
    }


def _acad_year(cal_year: int) -> str:
    return f"{cal_year - 1}-{cal_year % 100:02d}"


def player_career_records(division: str, gender: str, pid: str, seed: int = DEFAULT_SEED):
    """The college-tennis 'career record' boxes: per-line W-L by season for
    singles (lines 1–6) and doubles (1–3), each with Overall, Dual, and a TOTALS
    row. Built from the player's recorded per-line history plus the in-progress
    current season. (Dual == Overall here — every match in the sim is a team
    dual; the columns diverge only once individual events are tracked.)"""
    import app.world as world
    import app.seasonmode as sm

    p = world.find_persisted_player(pid, seed)
    hist = list(getattr(p, "history", []) or []) if p else []
    seasons = []
    for h in hist:
        seasons.append({
            "cal_year": world.display_base_year() + h["year"],
            "singles": {int(k): v for k, v in (h.get("singles_lines") or {}).items()},
            "doubles": {int(k): v for k, v in (h.get("doubles_lines") or {}).items()},
        })
    wld = world.load_world(seed)
    cur = wld["year"] if wld else 0
    if not any(h.get("year") == cur for h in hist):
        sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
        lr = sm.player_line_records(sid).get(pid)
        if lr:
            seasons.append({"cal_year": world.display_base_year() + cur,
                            "singles": lr["singles"], "doubles": lr["doubles"]})
    seasons.sort(key=lambda s: s["cal_year"])

    def _box(kind: str, n_lines: int):
        rows, totals, tov = [], {i: [0, 0] for i in range(1, n_lines + 1)}, [0, 0]
        for s in seasons:
            lines, ov = s[kind], [0, 0]
            cells = {}
            for i in range(1, n_lines + 1):
                wl = lines.get(i)
                cells[i] = (f"{wl[0]}-{wl[1]}" if wl else "–")
                if wl:
                    ov[0] += wl[0]; ov[1] += wl[1]
                    totals[i][0] += wl[0]; totals[i][1] += wl[1]
            tov[0] += ov[0]; tov[1] += ov[1]
            rows.append({"year": _acad_year(s["cal_year"]), "cells": cells,
                         "overall": f"{ov[0]}-{ov[1]}", "dual": f"{ov[0]}-{ov[1]}"})
        tcells = {i: (f"{totals[i][0]}-{totals[i][1]}" if (totals[i][0] or totals[i][1]) else "–")
                  for i in range(1, n_lines + 1)}
        return {"n_lines": n_lines, "rows": rows, "lines": list(range(1, n_lines + 1)),
                "tcells": tcells, "toverall": f"{tov[0]}-{tov[1]}", "tdual": f"{tov[0]}-{tov[1]}",
                "any": bool(rows)}

    # Card width = the player's division's dual shape, widened to any line they
    # actually played (career history can span formats — pre-change seasons and
    # cross-division transfers both live in the same table).
    from app.ncaa import dual_format
    f = dual_format(division)
    n_s = max([f.n_singles] + [max(s["singles"], default=0) for s in seasons])
    n_d = max([f.n_doubles] + [max(s["doubles"], default=0) for s in seasons])
    return {"singles": _box("singles", n_s), "doubles": _box("doubles", n_d)}


def _round_phase(round_: str, conf: str):
    """(group_title, phase_label) for a dual round."""
    if round_ == "CT":
        return (f"{conf} Tournament", "Conference Tournament")
    if round_ == "NCAA":
        return (conf or "NCAA", "NCAA Championship")     # conf holds the round name
    return ("Regular Season", "Regular Season")


_CT_ROUND_NAMES = {0: "Final", 1: "Semifinals", 2: "Quarterfinals",
                   3: "Round of 16", 4: "Round of 32", 5: "Round of 64"}


def _ct_round_name(round_no: int, total_rounds: int) -> str:
    """Name a conference-tournament round from the END — the last round is the
    Final — so it reads correctly for any bracket size (Final, Semifinals,
    Quarterfinals, …) regardless of how many teams the conference seeded."""
    back = max(0, (total_rounds or round_no) - round_no)
    return _CT_ROUND_NAMES.get(back, f"Round {round_no}")


def results_by_week(division: str, gender: str, week=None, seed: int = DEFAULT_SEED):
    """Week-by-week results browser: for the selected week, the duals played
    (regular slate + conference-tournament rounds + NCAA rounds), grouped and
    labelled, each with its score and winner. Also returns the weeks that have
    results so the page can offer a selector."""
    import app.world as world
    import app.seasonmode as sm
    from .rankings_data import crest
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    rows = sm.all_results(sid)
    if not rows:
        return {"weeks": [], "week": None, "groups": [], "phase_label": None}

    order = {"REG": 0, "CT": 1, "NCAA": 2}
    by_week: dict = {}
    ct_rounds: dict = {}                 # conf -> its CT's final round_no (rounds total)
    for r in rows:
        by_week.setdefault(r["week"], []).append(r)
        if r["round"] == "CT":
            ct_rounds[r["conf"]] = max(ct_rounds.get(r["conf"], 0), r["round_no"] or 0)
    weeks = []
    for wk in sorted(by_week):
        top = max(by_week[wk], key=lambda r: order.get(r["round"], 0))
        weeks.append({"week": wk, "phase": _round_phase(top["round"], top["conf"])[1]})

    sel = int(week) if week is not None else weeks[-1]["week"]
    if sel not in by_week:
        sel = weeks[-1]["week"]

    groups_map: dict = {}
    for r in by_week[sel]:
        title, phase = _round_phase(r["round"], r["conf"])
        g = groups_map.setdefault((order.get(r["round"], 0), title),
                                  {"title": title, "phase": phase, "round_label": None,
                                   "duals": []})
        # Conference tournaments label by ROUND (Semifinals, Final, …) instead of a
        # bare dual count — one bracket round is played per week.
        if r["round"] == "CT":
            g["round_label"] = _ct_round_name(r["round_no"] or 0, ct_rounds.get(r["conf"], 0))
        hp, ap = r["home_points"], r["away_points"]
        ha, hc = crest(r["home"])
        aa, ac = crest(r["away"])
        g["duals"].append({
            "home": r["home"], "away": r["away"], "home_abbr": ha, "home_color": hc,
            "away_abbr": aa, "away_color": ac, "hp": hp, "ap": ap,
            "home_won": r["winner"] == 0,
            "score": f"{max(hp, ap)}-{min(hp, ap)}" if hp is not None else "",
        })
    groups = [groups_map[k] for k in sorted(groups_map)]
    sel_phase = next((w["phase"] for w in weeks if w["week"] == sel), None)
    return {"weeks": weeks, "week": sel, "groups": groups, "phase_label": sel_phase}


def transfer_portal_view(division: str, gender: str, seed: int = DEFAULT_SEED, year=None):
    """Every transfer in this universe — where each player started and where they
    went — reconstructed from career history (a school change between seasons is a
    transfer). Newest off-season first. `year` (calendar) filters to one off-season;
    the full set of years is returned for the picker."""
    import app.world as world
    from .rankings_data import crest
    w = world.load_world(seed)
    if not w:
        return {"transfers": [], "n": 0, "current_year": None, "years": [], "year": year}
    rosters = world._base_rosters(w).get((division, gender), {})
    cur_cal = world.display_base_year() + w["year"]
    events = []
    for school, roster in rosters.items():
        for p in roster:
            hist = sorted((getattr(p, "history", []) or []),
                          key=lambda h: (h.get("year", 0), h.get("stint", 0)))
            seq = [(world.display_base_year() + h["year"], h.get("school")) for h in hist]
            seq.append((cur_cal, school))               # current spot closes the timeline
            for i in range(1, len(seq)):
                (_py, ps), (cy, cs) = seq[i - 1], seq[i]
                if ps and cs and ps != cs:
                    fa, fc = crest(ps)
                    ta, tc = crest(cs)
                    events.append({
                        "pid": p.pid, "name": p.name, "country": getattr(p, "country", ""),
                        "year": cy, "from": ps, "to": cs, "from_abbr": fa, "from_color": fc,
                        "to_abbr": ta, "to_color": tc, "str": round(p.str_value(), 1),
                        "class": getattr(p, "class_year", ""),
                    })
    events.sort(key=lambda e: (e["year"], -e["str"], e["name"]), reverse=True)
    years = sorted({e["year"] for e in events}, reverse=True)
    if year is not None:
        events = [e for e in events if e["year"] == year]
    return {"transfers": events, "n": len(events), "current_year": cur_cal,
            "years": years, "year": year}


def _portal_q_filter(rows: list, q: str) -> list:
    """Case-insensitive slate filter: keep rows whose player name, source school or
    destination school contains `q` — so a big slate can be scanned/edited without
    paging through it."""
    needle = (q or "").strip().lower()
    if not needle:
        return rows
    return [r for r in rows
            if needle in (r.get("name") or "").lower()
            or needle in (r.get("src_school") or "").lower()
            or needle in (r.get("dest_school") or "").lower()]


def fall_portal_view(seed: int = DEFAULT_SEED, page: int = 1,
                     per_page: int | None = None, q: str = "") -> dict:
    """The fall-portal slate for the review screen: each kept rider plus the player
    they'd push down the ladder, freshly RESOLVED so the cascade reflects any
    redirects/adds the user has made. Riders carry an editable destination.
    Paginated (the slate can run to hundreds of rows across both genders);
    `per_page` overrides the default page size and `q` filters by player/school."""
    import app.world as world
    from app import overrides as ov
    from .pagination import paginate
    from .rankings_data import crest
    w = world.load_world(seed)
    if not w:
        return {"year": None, "proposals": [], "n": 0, "riders": 0, "committed": 0,
                "destinations": [], "page": 1, "pages": 1, "q": "",
                "pager": paginate([], 1, PRESEASON_PORTAL_PER_PAGE)}
    committed = [r for r in ov.get_proposals(w["year"], status="committed")]
    resolved = world.resolve_fall_portal(seed)        # {gender: [moves]} (riders + cascades)
    recs, lines = world._ita_lookup(seed, w)
    out = []
    for gender, moves in resolved.items():
        for m in moves:
            p = world.find_persisted_player(m["pid"], seed)
            fa, fc = crest(m["src_school"])
            ta, tc = crest(m["dest_school"])
            sd = (m["src_div"], gender)
            ww, ll = recs.get(sd, {}).get(m["pid"], (0, 0))
            out.append({
                **m, "gender": gender,
                "name": getattr(p, "name", m["pid"]),
                "class": getattr(p, "class_year", ""),
                "country": getattr(p, "country", ""),
                "from_abbr": fa, "from_color": fc, "to_abbr": ta, "to_color": tc,
                "is_riser": m["cascade_from"] is None,
                "ita_w": ww, "ita_l": ll, "ita_line": lines.get(sd, {}).get(m["pid"]),
            })
    out.sort(key=lambda r: (0 if r["is_riser"] else 1, -r["str"], r["pid"]))
    # Free-agent pros for the FALL cycle — same manual model as the pre-season portal.
    cyc = f"{w['year']}-fall"
    committed_pros = world.list_pros(seed, cyc)
    _pro_src = committed_pros if committed_pros else world.pro_cohort(seed, cyc)
    pros_in = []
    for pr in _pro_src:
        ta, tc = crest(pr["dest_school"]) if pr.get("dest_school") else ("", "")
        pros_in.append({**pr, "to_abbr": ta, "to_color": tc})
    # Paginate the full combined slate (both genders shown together); riders/n stay
    # totals over the whole slate, proposals is just the current page.
    shown = _portal_q_filter(out, q)
    pg = paginate(shown, page, per_page or PRESEASON_PORTAL_PER_PAGE)
    return {"year": world.display_base_year() + w["year"], "raw_year": w["year"],
            "proposals": pg.items, "n": len(out), "q": (q or "").strip(),
            "riders": sum(1 for r in out if r["is_riser"]),
            "committed": len(committed), "pros": pros_in,
            "pros_committed": bool(committed_pros),
            "page": pg.page, "pages": pg.pages, "pager": pg,
            "destinations": world.fall_portal_destinations(seed)}


def recruit_economy_view() -> dict:
    """Live reference for the scholarship-BUDGET economy: recruit cost by star, the
    budget floor to attract each tier, and the per-program budget bands by conference
    tier. Read straight off `recruit_economy` so the page never drifts from the sim."""
    from app import recruit_economy as re
    from app.recruiting import academic_sat
    off = re._GRADE_OFFSET
    tiers = [{"name": n, "stars": st, "cost": c, "free": c == 0.0,
              "men_grade": round(g + off.get("men", 0.0), 1),
              "women_grade": round(g + off.get("women", 0.0), 1),
              "floor": re._TIER_FLOOR.get(n)}
             for (n, st, c, g) in re.TIERS]
    # what core each band can realistically build (from the design comments)
    _core = {"top": "≈3 blue chips — only the blue-bloods stack them",
             "major": "a 5★/4★ core, the odd blue-chip reach",
             "mid": "4★/3★ core", "low": "3★ core, thin (the D1 floor)"}
    d1 = [{"tier": t, "label": lbl, "lo": re._D1_TIER_BANDS[t][0],
           "hi": re._D1_TIER_BANDS[t][1], "core": _core[t]}
          for t, lbl in (("top", "Blue Blood (top)"), ("major", "High-major (major)"),
                         ("mid", "Mid-major (mid)"), ("low", "Low-major (low)"))]
    from app import pros as _pros
    import app.worldconfig as _wc
    return {
        "tiers": tiers,
        "d1_bands": d1,
        "d2_band": re._D2_BAND,
        "d4_band": re._D4_BAND,
        "d4_gate_lo": academic_sat(round(re.D4_MIN_FLOOR)),
        "d4_gate_hi": academic_sat(round(re.D4_MIN_CEIL)),
        "d3d4_band": re._D3D4_BAND,
        "elite_d2_prestige": re._ELITE_D2_PRESTIGE,
        "d3_top_n": len(re._d3_top_keys("men")),  # max(30, 5% of D3)
        "elite_academics": re._ELITE_D3D4_ACADEMICS,
        "roster_caps": {"D1": "12 (8 core + 4 walk-on)", "D2": "10 (6 + 4)",
                        "D4": "16 (6 funded + walk-ons)", "D3": "16 (3 + 13)"},
        "pros": {"per_cycle": _wc.pros_per_cycle(),
                 "attr_lo": int(_pros.PRO_ATTR[0]), "attr_hi": int(_pros.PRO_ATTR[1]),
                 "cost_lo": _pros.PRO_COST_LO, "cost_hi": _pros.PRO_COST_HI},
    }


PRESEASON_PORTAL_PER_PAGE = 50


def _paginate_portal(rows: list, gender: str, page: int, per_page: int) -> dict:
    """Gender filter + pagination shared by the committed and live portal views. Returns
    the page slice plus the meta the template needs (counts per gender, page nav)."""
    counts = {"all": len(rows), "men": sum(1 for r in rows if r.get("gender") == "men"),
              "women": sum(1 for r in rows if r.get("gender") == "women")}
    g = gender if gender in ("men", "women") else "all"
    filtered = rows if g == "all" else [r for r in rows if r.get("gender") == g]
    total = len(filtered)
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, pages))
    start = (page - 1) * per_page
    from .pagination import Page
    return {"page_rows": filtered[start:start + per_page], "gender": g,
            "gender_counts": counts, "page": page, "pages": pages,
            "per_page": per_page, "total_filtered": total,
            # A Page for the shared numbered pager (_pager.html) — items unused here,
            # it only needs the counts to render the window + prev/next.
            "pager": Page([], page, per_page, total)}


def preseason_portal_view(seed: int = DEFAULT_SEED, gender: str = "all",
                          page: int = 1, per_page: int | None = None,
                          q: str = "") -> dict:
    """The pre-season-portal slate for the week-0 review screen: each kept rider plus
    the player they'd push down the ladder, freshly RESOLVED so the cascade reflects
    any redirects / adds. Riders carry an editable destination. Once committed, the
    rows come back with status='committed' so the screen shows what was applied.
    Gender-filtered + paginated (the slate can run to hundreds of rows); `per_page`
    overrides the default page size and `q` filters by player/school."""
    import app.world as world
    import app.worldconfig as worldconfig
    from app import overrides as ov
    from .rankings_data import crest
    per_page = per_page or PRESEASON_PORTAL_PER_PAGE
    cap = worldconfig.preseason_portal_cap()
    pros_cycle = worldconfig.pros_per_cycle()
    w = world.load_world(seed)
    if not w:
        return {"year": None, "proposals": [], "n": 0, "riders": 0, "committed": 0,
                "destinations": [], "is_preseason": False, "cap": cap, "pros_cycle": pros_cycle,
                "pros": [], "gender": "all", "gender_counts": {"all": 0, "men": 0, "women": 0},
                "q": "", "page": 1, "pages": 1,
                "pager": _paginate_portal([], "all", 1, per_page)["pager"]}
    committed = ov.ps_get_proposals(w["year"], status="committed")
    # Pros are FREE AGENTS out of the synthetic "Pros" pool — pre-commit show the whole cohort
    # (each with an editable, initially-blank destination the user signs to any club); once the
    # slate commits, show the signed pros as persisted. Both carry the green badge + real STR/cost.
    _g = gender if gender in ("men", "women") else "all"
    _pro_src = world.list_pros if committed else world.pro_cohort
    pros_in = []
    for pr in _pro_src(seed, f"{w['year']}-preseason"):
        if _g != "all" and pr["gender"] != _g:
            continue
        ta, tc = crest(pr["dest_school"]) if pr.get("dest_school") else ("", "")
        pros_in.append({**pr, "to_abbr": ta, "to_color": tc})
    if committed:
        # Already applied — show the committed slate as-is (no re-resolve).
        out = []
        for m in committed:
            fa, fc = crest(m["src_school"])
            ta, tc = crest(m["dest_school"])
            p = world.find_persisted_player(m["pid"], seed)
            out.append({
                **m, "name": m.get("name") or getattr(p, "name", m["pid"]),
                "class": getattr(p, "class_year", ""), "country": getattr(p, "country", ""),
                "from_abbr": fa, "from_color": fc, "to_abbr": ta, "to_color": tc,
                "is_riser": m["cascade_from"] is None})
        out.sort(key=lambda r: (0 if r["is_riser"] else 1, -r["str"], r["pid"]))
        pg = _paginate_portal(_portal_q_filter(out, q), gender, page, per_page)
        return {"year": world.display_base_year() + w["year"], "raw_year": w["year"],
                "proposals": pg["page_rows"], "n": len(out), "q": (q or "").strip(),
                "riders": sum(1 for r in out if r["is_riser"]),
                "committed": len(committed), "done": True, "cap": cap, "pros_cycle": pros_cycle,
                "is_preseason": w["week"] == 0, "pros": pros_in,
                "gender": pg["gender"], "gender_counts": pg["gender_counts"],
                "page": pg["page"], "pages": pg["pages"], "pager": pg["pager"],
                "destinations": world.fall_portal_destinations(seed)}
    resolved = world.resolve_preseason_portal(seed)   # {gender: [moves]} (riders + cascades)
    out = []
    for g, moves in resolved.items():
        for m in moves:
            p = world.find_persisted_player(m["pid"], seed)
            fa, fc = crest(m["src_school"])
            ta, tc = crest(m["dest_school"])
            out.append({
                **m, "gender": g,
                "name": getattr(p, "name", m.get("name") or m["pid"]),
                "class": getattr(p, "class_year", ""),
                "country": getattr(p, "country", ""),
                "from_abbr": fa, "from_color": fc, "to_abbr": ta, "to_color": tc,
                "is_riser": m["cascade_from"] is None,
            })
    out.sort(key=lambda r: (0 if r["is_riser"] else 1, -r["str"], r["pid"]))
    # When the slate is empty, surface WHY (scan counts + the per-division bar) so an
    # unexpected 0 is explainable and the user can force a re-scan.
    debug = world.preseason_portal_debug(seed) if not out else None
    pg = _paginate_portal(_portal_q_filter(out, q), gender, page, per_page)
    return {"year": world.display_base_year() + w["year"], "raw_year": w["year"],
            "proposals": pg["page_rows"], "n": len(out), "q": (q or "").strip(),
            "riders": sum(1 for r in out if r["is_riser"]),
            "committed": 0, "done": False, "cap": cap, "pros_cycle": pros_cycle,
            "is_preseason": w["week"] == 0, "debug": debug, "pros": pros_in,
            "gender": pg["gender"], "gender_counts": pg["gender_counts"],
            "page": pg["page"], "pages": pg["pages"], "pager": pg["pager"],
            "destinations": world.fall_portal_destinations(seed)}


def ncaa_bracket_years(division: str, gender: str, seed: int = DEFAULT_SEED):
    """Calendar years (newest first) that have a stored NCAA bracket for this
    universe — every past world-year whose season reached the bracket. Drives the
    season picker on the bracket page; the brackets survive the rollover under
    each year's seed."""
    import app.world as world
    import app.seasonmode as sm
    if not world.exists(seed):
        return []
    cur = world.load_world(seed)["year"]
    years = []
    for idx in range(cur + 1):
        sid = sm.find_season(division, gender, seed=world.year_seed(seed, idx))
        if sid is None:
            continue
        ph = (sm.load_season(sid) or {}).get("phase")
        if ph in ("selection", "ncaa", "complete"):
            years.append(world.display_base_year() + idx)
    return sorted(years, reverse=True)


def ncaa_bracket_view(division: str, gender: str, seed: int = DEFAULT_SEED, year: int | None = None):
    """The ACTUAL played NCAA team bracket reconstructed from results — rounds of
    real matchups with the winner and dual score. None until the tournament has
    begun. (The /bracket page is a projection; this is what the league played.)

    `year` (calendar) selects a PAST world-year's stored bracket; default is the
    current season. Past brackets reconstruct exactly from that season's saved
    duals (seeds included, since the field is seeded from those same results)."""
    import app.world as world
    import app.seasonmode as sm
    from app import regions as _regions
    from .rankings_data import crest

    def _region_map(seeded):
        """({school: cosmetic region name}, [4 names]) for a regional field — 96
        teams (D1) or 64 (D2/D3/D4), both split into four S-curve regions."""
        if len(seeded) not in (64, 96):
            return {}, []
        names = _regions.region_names(sm.load_season(sid)["seed"])
        idx = _regions.region_index_of([p.school for p in seeded])
        return {sch: names[r] for sch, r in idx.items()}, names

    def _group_by_region(entries, region_names):
        """Four {name, teams} groups in MAIN_DRAW_ORDER (adjacent groups meet in
        the national semifinals). Entries arrive in overall-seed order, so each
        group lists its region seeds 1..N top to bottom."""
        by_rgn = {nm: [] for nm in region_names}
        for e in entries:
            by_rgn[e["region"]].append(e)
        return [{"name": region_names[r], "teams": by_rgn[region_names[r]]}
                for r in _regions.MAIN_DRAW_ORDER]
    if year is not None:
        idx = year - world.display_base_year()
        sid = sm.find_season(division, gender, seed=world.year_seed(seed, idx))
        if sid is None:
            return None
    else:
        sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    # Scheduled duals included: the round currently on the board is the answer to
    # "who do they play if they win", so an unplayed cell belongs on the bracket.
    rows = sm.ncaa_duals(sid)
    if not rows:
        # Bracket reveal: the field is locked but no NCAA match has been played.
        phase = sm.load_season(sid).get("phase")
        if phase in ("selection", "ncaa"):
            seeded, autobids, out_board, _r = sm.ncaa_field(sid)
            region_of, region_names = _region_map(seeded)
            field = []
            for i, p in enumerate(seeded, 1):
                ab, col = crest(p.school)
                # Regional fields carry the REGION seed (the S-curve seed line:
                # 1–24 in a 96 field, 1–16 in a 64) — the overall committee rank
                # is only the input to the split, not the displayed seed.
                rseed = (i - 1) // 4 + 1 if region_names else i
                field.append({"seed": rseed, "school": p.school, "abbr": ab, "color": col,
                              "conf": getattr(p, "conf_abbr", ""),
                              "aq": p.key in autobids, "region": region_of.get(p.school)})
            field_regions = _group_by_region(field, region_names) if region_names else []
            snubs = []
            for o in out_board:
                ab, col = crest(o["school"])
                snubs.append({**o, "abbr": ab, "color": col})
            return {"reveal": True, "field": field, "field_regions": field_regions,
                    "size": len(field),
                    "n_aq": len(autobids), "out_board": snubs, "regions": region_names,
                    "rounds": [], "champion": None, "complete": False}
        return None
    # Seed / conference / bid context — the field is locked for the whole
    # postseason, so the same seeding the bracket was drawn from labels every team
    # (so you can see who the seeds were and trace a seed's path round to round).
    seed_map, conf_map, aq_set = {}, {}, set()
    region_of, region_names = {}, []
    top_seeds, seed_regions = [], []
    try:
        seeded, autobids, _out, _r = sm.ncaa_field(sid)
        region_of, region_names = _region_map(seeded)
        for i, p in enumerate(seeded, 1):
            # Region seed (S-curve line) on regional fields; overall rank otherwise.
            seed_map[p.school] = (i - 1) // 4 + 1 if region_names else i
            conf_map[p.school] = getattr(p, "conf_abbr", "")
            if p.key in autobids:
                aq_set.add(p.school)
            if i <= 16:
                ab, col = crest(p.school)
                top_seeds.append({"seed": seed_map[p.school], "school": p.school,
                                  "abbr": ab, "color": col,
                                  "conf": getattr(p, "conf_abbr", ""), "aq": p.key in autobids,
                                  "region": region_of.get(p.school)})
        if region_names:
            seed_regions = _group_by_region(top_seeds, region_names)
    except Exception:
        pass

    def _team(school, abbr, color, won):
        return {"school": school, "abbr": abbr, "color": color, "won": won,
                "seed": seed_map.get(school), "conf": conf_map.get(school, ""),
                "aq": school in aq_set, "region": region_of.get(school)}

    by_round: dict = {}
    for r in rows:
        by_round.setdefault(r["round_no"], []).append(r)
    # Region display order: the same order the main draw is laid out in, so reading
    # the four groups top to bottom follows the halves into the national semifinals.
    draw_order = [region_names[r] for r in _regions.MAIN_DRAW_ORDER] if region_names else []
    rounds = []
    for rno in sorted(by_round):
        matchups = []
        for r in sorted(by_round[rno], key=lambda x: x["bpos"]):
            hp, ap = r["home_points"], r["away_points"]
            played = r["winner"] is not None
            home_won = played and r["winner"] == 0
            ha, hc = crest(r["home"]); aa, ac = crest(r["away"])
            home = _team(r["home"], ha, hc, home_won)
            away = _team(r["away"], aa, ac, played and not home_won)
            matchups.append({
                "home": home, "away": away, "played": played, "bpos": r["bpos"],
                "id": r["id"],
                # A dual belongs to a region until the regions meet: every round
                # through the regional final is inside one, the national semifinals
                # and final are not (both sides carry different region labels).
                "region": home["region"] if home["region"] == away["region"] else None,
                "home_won": home_won,
                "winner": (r["home"] if home_won else r["away"]) if played else None,
                "score": f"{max(hp, ap)}-{min(hp, ap)}" if played and hp is not None else "",
            })
        # A round goes NATIONAL once the regions meet — the semifinals and the final.
        # Every earlier round sits inside one region, and belongs to its tree.
        rounds.append({"name": by_round[rno][0]["conf"], "matchups": matchups,
                       "national": not (draw_order and all(m["region"] for m in matchups))})
    champion = None
    if rounds and len(rounds[-1]["matchups"]) == 1 and rounds[-1]["matchups"][0]["played"]:
        m = rounds[-1]["matchups"][0]
        win = m["home"] if m["home_won"] else m["away"]
        champion = {"school": win["school"], "abbr": win["abbr"], "color": win["color"],
                    "seed": win["seed"]}
    ladders = _region_ladders(rounds, draw_order)
    return {"rounds": rounds, "champion": champion, "top_seeds": top_seeds,
            "seed_regions": seed_regions,
            "region_size": max(seed_map.values(), default=0) if region_names else 0,
            "ladders": ladders,
            "national": _bracket_canvas([r for r in rounds if r["national"]]) if ladders else None,
            "regions": region_names, "complete": champion is not None}


CARD_H = 62           # matchup card height (two team rows)
CARD_W = 216          # matchup card width
GUTTER = 52           # horizontal space between a column and the next — the elbow gutter
LEAF_GAP = 16         # vertical gap between two adjacent first-round cards
PAD_Y = 8


def _bracket_canvas(cols: list, *, card_w: int = CARD_W, card_h: int = CARD_H,
                    gutter: int = GUTTER, leaf_gap: int = LEAF_GAP) -> dict | None:
    """Lay a list of rounds out as an ELIMINATION TREE on one coordinate canvas.

    Positions come from the tree, not from document flow: the widest full round is
    the leaf row (evenly spaced), and every later matchup is centred on the average
    of the two feeders it receives — so a card always sits between the two cards
    that can send it a team. A play-in column (same width as the round it feeds,
    one source per destination) is laid out level with its destination.

    Returns the canvas the template renders: card boxes with x/y, column headers,
    and the SVG elbow paths (source right edge → mid-gutter → target y → target
    left edge) that make the parent-child relationship visible. Cards and paths
    share this one coordinate system, so nothing can drift out of alignment.

    The geometry is overridable so a SMALL tree can use smaller cards (the Preseason
    NIT lays sixteen four-team Kickoff sites side by side); the defaults are the
    NCAA bracket's. Everything scales off these four numbers, so a caller never has
    to touch CSS to change the size — which would break the shared coordinates."""
    cols = [c for c in cols if c["matchups"]]
    if not cols:
        return None
    widest = max(len(c["matchups"]) for c in cols)
    base = max(i for i, c in enumerate(cols) if len(c["matchups"]) == widest)
    stride = card_h + leaf_gap
    centres: list[list[float]] = [[] for _ in cols]
    centres[base] = [PAD_Y + i * stride + card_h / 2 for i in range(widest)]
    for i in range(base + 1, len(cols)):                       # rightwards: average the feeders
        prev, cur = centres[i - 1], cols[i]["matchups"]
        centres[i] = [(prev[2 * k] + prev[2 * k + 1]) / 2 if 2 * k + 1 < len(prev)
                      else prev[min(2 * k, len(prev) - 1)] for k in range(len(cur))]
    for i in range(base - 1, -1, -1):                          # leftwards: play-in sits level
        nxt = centres[i + 1]
        centres[i] = [nxt[k] if k < len(nxt) else PAD_Y + k * stride + card_h / 2
                      for k in range(len(cols[i]["matchups"]))]

    cards, columns, links = [], [], []
    for i, col in enumerate(cols):
        x = i * (card_w + gutter)
        columns.append({"name": col["name"], "x": x, "n": len(col["matchups"]),
                        "playin": i < base})
        for k, m in enumerate(col["matchups"]):
            cards.append({**m, "x": x, "y": centres[i][k] - card_h / 2,
                          "round": col["name"], "col": i, "slot": k, "playin": i < base})
        if i == 0:
            continue
        prev_col, prev_c = cols[i - 1]["matchups"], centres[i - 1]
        px = (i - 1) * (card_w + gutter) + card_w
        mid = px + gutter / 2
        # One source per destination (a play-in feeding its slot) or two (the
        # normal halving); either way the destination is fixed by the tree.
        pairs = ([(k, [k]) for k in range(len(col["matchups"]))]
                 if len(prev_col) == len(col["matchups"])
                 else [(k, [2 * k, 2 * k + 1]) for k in range(len(col["matchups"]))])
        for k, sources in pairs:
            for s in sources:
                if s >= len(prev_col):
                    continue
                src, dst = prev_col[s], col["matchups"][k]
                y0, y1 = prev_c[s], centres[i][k]
                links.append({
                    "d": f"M {px} {y0:.1f} H {mid} V {y1:.1f} H {x}",
                    # A path is live once the feeder has produced a winner that is
                    # standing in the destination card.
                    "won": bool(src["winner"]) and src["winner"] in
                           (dst["home"]["school"], dst["away"]["school"]),
                    "school": src["winner"] or "",
                })
    height = max((c["y"] + card_h for c in cards), default=0) + PAD_Y
    return {"cards": cards, "columns": columns, "links": links,
            "width": len(cols) * (card_w + gutter) - gutter,
            "height": height, "card_w": card_w, "card_h": card_h}


def _region_ladders(rounds: list, draw_order: list) -> list:
    """The played bracket as FOUR REGION LADDERS — a real bracket tree per region:
    `[{name, rounds: [{name, matchups}, …]}]`, each round half the size of the one
    before it, matchups ordered so match `i` of a round feeds match `i // 2` of the
    next. Rendered as columns that halve, that reads as an actual bracket: you can
    see who a winner meets next instead of hunting two columns over.

    The one hop that ISN'T positional is the 96-field opening round into the Round
    of 64 — the bracketer swaps which play-in winner faces which bye to dodge a
    rematch — so that column is reordered by the game its winner actually fed."""
    if not draw_order:
        return []
    ladders = []
    for name in draw_order:
        cols = []
        for rnd in rounds:
            got = [m for m in rnd["matchups"] if m["region"] == name]
            if got:
                cols.append({"name": rnd["name"], "matchups": got})
        if not cols:
            continue
        # Opening round (same width as the round it feeds) → align by who fed whom.
        if len(cols) > 1 and len(cols[0]["matchups"]) == len(cols[1]["matchups"]):
            feeds = {}
            for i, m in enumerate(cols[1]["matchups"]):
                feeds.setdefault(m["home"]["school"], i)
                feeds.setdefault(m["away"]["school"], i)
            cols[0]["matchups"].sort(
                key=lambda m: feeds.get(m["winner"], len(feeds) + m["bpos"]))
        final = cols[-1]["matchups"][0] if len(cols[-1]["matchups"]) == 1 else None
        ladders.append({"name": name, "rounds": cols, "canvas": _bracket_canvas(cols),
                        "champion": (final["home"] if final["home_won"] else final["away"])
                        if final and final["played"] else None})
    return ladders


# --------------------------------------------------------------------------
# Preseason NIT (the ITA opener) — the SAME elimination tree as the NCAAs
# --------------------------------------------------------------------------
# The NIT has exactly the NCAA bracket's shape, one tier down: a four-team Kickoff
# site is a region (a little ladder that sends one team on), and the National Team
# Indoor is the main draw those ladders feed — so it renders through the same
# server-positioned `_bracket_canvas`, the same cards and the same SVG elbows.
#
# Seeds are read back off the DRAW THAT WAS PERSISTED, never re-derived from a live
# ranking: a site's two openers are 1v4 / 2v3 by construction, and the Indoor's
# round-1 slots are the standard seed positions. That's the same rule that keeps the
# NCAA bracket's labels from drifting (docs/AAR-ncaa-bracket-region-drift.md) — the
# ITA seeding input (`_ita_ranking`) is a live Power Index that keeps moving all
# season, so reading it again would relabel a bracket that was drawn in week 1.

NIT_SITE_CARD_W = 232     # a four-team site is a small tree — two sites sit side by side
NIT_SITE_GUTTER = 44      # (2 × card + gutter = the `.brk-grid` column min-width)


def _nit_tbd_match(bpos: int = 0) -> dict:
    """A placeholder card for a round that hasn't been drawn yet. The draw only
    writes a round once its feeders have played, so without these the bracket would
    stop dead at the round on the board — you could never see the shape of the tree
    you're playing into. Carries the same keys as a real matchup so the canvas
    positions it identically; `tbd` tells the template to render it empty."""
    blank = {"school": "", "abbr": "", "color": "", "won": False, "seed": None,
             "conf": "", "aq": False, "tbd": True}
    return {"home": dict(blank), "away": dict(blank), "played": False, "bpos": bpos,
            "id": None, "region": None, "home_won": False, "winner": None,
            "score": "", "tbd": True}


def _nit_pad(cols: list, namer) -> list:
    """Extend a partly-drawn ladder with the rounds it still has to play, as TBD
    cards, so the whole tree is visible from the moment the draw is made."""
    out = list(cols)
    while out and len(out[-1]["matchups"]) > 1:
        alive = len(out[-1]["matchups"])         # feeders → teams alive in the next round
        out.append({"name": namer(alive),
                    "matchups": [_nit_tbd_match(k) for k in range(alive // 2)]})
    return out


def ita_bracket_years(division: str, gender: str, seed: int = DEFAULT_SEED) -> list[int]:
    """Calendar years (newest first) whose Preseason NIT has been drawn — the season
    picker on the NIT page. Past openers reconstruct exactly from that season's saved
    duals, seeds included (the draw itself carries the seeding)."""
    import app.world as world
    import app.seasonmode as sm
    if not world.exists(seed):
        return []
    cur = world.load_world(seed)["year"]
    years = []
    for idx in range(cur + 1):
        sid = sm.find_season(division, gender, seed=world.year_seed(seed, idx))
        if sid is None:
            continue
        if sm.ita_view(sid):
            years.append(world.display_base_year() + idx)
    return sorted(years, reverse=True)


def ita_bracket_view(division: str, gender: str, seed: int = DEFAULT_SEED,
                     year: int | None = None):
    """The Preseason NIT as a real bracket: the Kickoff Weekend sites as four-team
    ladders and the National Team Indoor as the draw they feed, both laid out on the
    NCAA bracket's coordinate canvas. None before the opener is drawn.

    `year` (calendar) selects a past world-year's opener; default is this season."""
    import app.world as world
    import app.seasonmode as sm
    from app import ita as ita_fmt
    from app.bracket import _seed_positions
    from app.ncaa import load_division
    from .rankings_data import crest

    if year is not None:
        sid = sm.find_season(division, gender, seed=world.year_seed(seed, year - world.display_base_year()))
        if sid is None:
            return None
    else:
        sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    view = sm.ita_view(sid)
    if not view:
        return None
    conf_of = {p.school: p.conf_abbr for p in load_division(division, gender).programs}

    def _team(school, won, seeds):
        ab, col = crest(school)
        return {"school": school, "abbr": ab, "color": col, "won": won,
                "seed": seeds.get(school), "conf": conf_of.get(school, ""),
                "aq": False, "tbd": False}

    def _match(r, seeds):
        hp, ap = r["home_points"], r["away_points"]
        played = r["winner"] is not None
        home_won = played and r["winner"] == 0
        return {"home": _team(r["home"], home_won, seeds),
                "away": _team(r["away"], played and not home_won, seeds),
                "played": played, "bpos": r["bpos"], "id": r["id"], "region": None,
                "home_won": home_won, "tbd": False,
                "winner": (r["home"] if home_won else r["away"]) if played else None,
                "score": f"{max(hp, ap)}-{min(hp, ap)}" if played and hp is not None else ""}

    # --- Kickoff sites: a four-team ladder each, seeded 1–4 by the draw ----------
    sites = []
    for site in view["sites"]:
        semis = sorted(site["semis"], key=lambda r: r["bpos"])
        # `ita.site_pairs` draws (1 v 4) then (2 v 3), in bpos order — so the pairing
        # IS the seed line. Read it straight off rather than re-ranking.
        seeds = {}
        for i, r in enumerate(semis):
            seeds.setdefault(r["home"], 1 + i)
            seeds.setdefault(r["away"], 4 - i)
        cols = [{"name": "Site Semifinals", "matchups": [_match(r, seeds) for r in semis]}]
        if site["final"]:
            cols.append({"name": "Site Final", "matchups": [_match(site["final"], seeds)]})
        final = site["final"]
        champ = None
        if final and final["winner"] is not None:
            champ = _team(final["home"] if final["winner"] == 0 else final["away"], True, seeds)
        sites.append({
            "name": site["label"], "host": semis[0]["home"] if semis else "",
            "champion": champ,
            "teams": [_team(s, False, seeds) for s in sorted(seeds, key=seeds.get)],
            "canvas": _bracket_canvas(_nit_pad(cols, lambda _alive: "Site Final"),
                                      card_w=NIT_SITE_CARD_W, gutter=NIT_SITE_GUTTER),
        })

    # --- The Indoor: one seeded single-elim, the NCAA main draw in miniature -----
    size = ita_fmt.indoor_size(division)
    rounds = view["indoor"]
    iseeds: dict = {}
    if rounds:
        r1 = sorted(rounds[0]["duals"], key=lambda r: r["bpos"])
        pos = _seed_positions(2 * len(r1))       # slot i of the round-1 order holds seed pos[i]
        for k, r in enumerate(r1):
            iseeds.setdefault(r["home"], pos[2 * k])
            iseeds.setdefault(r["away"], pos[2 * k + 1])
    icols = [{"name": rnd["name"],
              "matchups": [_match(r, iseeds) for r in sorted(rnd["duals"], key=lambda x: x["bpos"])]}
             for rnd in rounds]
    if not icols:
        # Drawn Kickoff, no Indoor yet: show the empty draw the sites are playing for.
        icols = [{"name": sm._round_name(size),
                  "matchups": [_nit_tbd_match(k) for k in range(size // 2)]}]
    indoor = _bracket_canvas(_nit_pad(icols, sm._round_name))

    champion = None
    if view["indoor_champion"]:
        champion = _team(view["indoor_champion"], True, iseeds)
    field = [_team(s, False, iseeds) for s in sorted(iseeds, key=iseeds.get)]
    return {"phase": view["phase"], "champion": champion, "sites": sites,
            "indoor": indoor, "indoor_field": field, "indoor_size": size,
            "runs_kickoff": ita_fmt.runs_kickoff(division),
            "complete": champion is not None}


def teams_by_conference(division: str, gender: str, conf_filter: str = "All"):
    from .rankings_data import crest
    rows = ranking_rows(division, gender)
    groups: dict[str, list] = {}
    for r in rows:
        if conf_filter != "All" and r.conf != conf_filter:
            continue
        abbr, color = crest(r.school)
        groups.setdefault(r.conf, []).append(
            {"school": r.school, "abbr": abbr, "color": color, "pi": r.pi,
             "rec": r.rec, "tier": r.tier, "rk": r.rk, "crec": r.crec, "cr": r.cr,
             "move": r.move, "move_kind": r.move_kind, "abbr_conf": r.conf_abbr})
    return sorted(groups.items())


_staff_cache: dict = {}


def coaching_staff(division: str, gender: str, school: str):
    from app import coachgen
    import app.coachreg as coachreg
    import app.world as world
    # Key the cache by the coach-registry generation (and the world salt/year), so a
    # world reset / New League — which wipes the registry — invalidates stale staff
    # rather than serving coach ids the registry no longer knows.
    w = world.load_world()
    yr = w["year"] if w else 0
    salt = (w.get("salt") or "") if w else ""
    key = (coachreg.generation(), salt, division, gender, school, yr)
    if key in _staff_cache:
        return _staff_cache[key]
    staff = []
    for role in ("head", "assoc", "asst"):
        r = coachgen.ensure(division, gender, school, role)
        if r is None:                       # retired/empty seat — show it as vacant
            staff.append({"coach_id": None, "name": "Vacant", "vacant": True,
                          "title": coachgen.ROLE_TITLES[role], "role": role,
                          "archetype": "", "tenure": 0, "dev": 0, "rec": 0, "tac": 0})
            continue
        staff.append({"coach_id": r["coach_id"], "name": r["name"], "vacant": False,
                      "title": coachgen.ROLE_TITLES[role], "role": role,
                      "archetype": r["archetype"], "tenure": r["tenure"],
                      "dev": r["dev"], "rec": r["rec"], "tac": r["tac"]})
    _staff_cache[key] = staff
    return staff


def head_coach(division: str, gender: str, school: str) -> dict | None:
    for s in coaching_staff(division, gender, school):
        if s["role"] == "head":
            return s if s.get("coach_id") else None    # None when the seat is vacant
    return None


_STAFF_DIVS = ("D1", "D2", "D3", "D4")
_uni_staff_cache: dict = {}


def coach_overall(dev: int, rec: int, tac: int) -> int:
    """A single 20–80 'current ability' for a coach — the mean of the three
    surfaced pillars (development / recruiting / tactics). Simple and legible; the
    per-pillar columns show the actual profile."""
    return round((dev + rec + tac) / 3.0)


def _universe_staff(division: str, gender: str) -> list[dict]:
    """Every coach seat in one division×gender as flat rows, built with the
    division loaded ONCE (skips the per-seat load_division that dominates a full
    enumeration). Cached per world snapshot / registry generation."""
    from app import coachgen
    import app.coachreg as coachreg
    import app.world as world
    from app.ncaa import load_division
    w = world.load_world()
    yr = w["year"] if w else 0
    salt = (w.get("salt") or "") if w else ""
    key = (coachreg.generation(), salt, division, gender, yr)
    cached = _uni_staff_cache.get(key)
    if cached is not None:
        return cached
    try:
        div = load_division(division, gender)
    except FileNotFoundError:
        _uni_staff_cache[key] = []
        return []
    rows: list[dict] = []
    for prog in div.programs:
        for role in ("head", "assoc", "asst"):
            r = coachgen.ensure(division, gender, prog.school, role, prog=prog)
            if r is None:                       # vacant seat — skip in the search pool
                continue
            dev, rec, tac = r["dev"], r["rec"], r["tac"]
            rows.append({
                "coach_id": r["coach_id"], "name": r["name"], "school": prog.school,
                "division": division, "gender": gender, "role": role,
                "title": coachgen.ROLE_TITLES[role], "archetype": r["archetype"],
                "home_country": r.get("home_country", ""), "tenure": r["tenure"],
                "dev": dev, "rec": rec, "tac": tac, "overall": coach_overall(dev, rec, tac),
            })
    _uni_staff_cache[key] = rows
    return rows


def staff_search(gender: str = "men", division: str = "All", role: str = "both",
                 sort: str = "overall", q: str = "") -> dict:
    """Football-Manager-style staff search across the world's coaching seats.
    `role`: 'head' | 'assistant' (assoc + asst) | 'both'. Sort by overall or any
    pillar (dev/rec/tac) or tenure. `q` matches name / school / country / archetype.

    Returns {rows, hc_bar} where hc_bar is the median HEAD-coach overall in scope —
    an assistant at/above it is flagged 'hc_ready' (ready to run a program), which
    is the whole point: spot assistants primed for a head job.
    """
    divisions = _STAFF_DIVS if division == "All" else (division,)
    genders = ("men", "women") if gender == "all" else (gender,)
    pool: list[dict] = []
    for d in divisions:
        for g in genders:
            pool.extend(_universe_staff(d, g))

    # Head-coach benchmark from the FULL in-scope head pool (before the role filter),
    # so "ready" means "as good as the median sitting head coach at this level".
    head_ovr = sorted(r["overall"] for r in pool if r["role"] == "head")
    hc_bar = head_ovr[len(head_ovr) // 2] if head_ovr else 0

    if role == "head":
        rows = [r for r in pool if r["role"] == "head"]
    elif role == "assistant":
        rows = [r for r in pool if r["role"] in ("assoc", "asst")]
    else:
        rows = list(pool)
    if q:
        ql = q.strip().lower()
        rows = [r for r in rows if ql in r["name"].lower() or ql in r["school"].lower()
                or ql in (r["home_country"] or "").lower() or ql in (r["archetype"] or "").lower()]
    for r in rows:
        r["hc_ready"] = r["role"] in ("assoc", "asst") and r["overall"] >= hc_bar

    keys = {
        "overall": lambda r: (r["overall"], r["dev"] + r["rec"] + r["tac"]),
        "dev": lambda r: r["dev"], "rec": lambda r: r["rec"], "tac": lambda r: r["tac"],
        "tenure": lambda r: r["tenure"],
        "name": lambda r: r["name"].lower(),
    }
    rev = sort != "name"
    rows.sort(key=keys.get(sort, keys["overall"]), reverse=rev)
    return {"rows": rows, "hc_bar": hc_bar}


def get_coach(coach_id: str) -> dict | None:
    import app.coachreg as coachreg
    c = coachreg.get(coach_id)
    if not c or not c.get("school"):
        return c
    c["role_label"] = {"head": "Head Coach", "assoc": "Associate Head Coach",
                       "asst": "Assistant Coach"}.get(c.get("role"), "Coach")
    rec = team_results(c["division"], c["gender"], c["school"])
    c["team_w"], c["team_l"] = rec["wins"], rec["losses"]
    return c


def editor_roster(division: str, gender: str, school: str):
    from app import ncaa, overrides as ov
    from .rankings_data import crest
    div = ncaa.load_division(division, gender)
    prog = div.by_school(school)
    if prog is None:
        return None, None
    roster = ncaa.build_roster(prog)
    base_pids = {pr.pid for pr in ncaa._base_roster(prog)}
    rows = []
    for i, pr in enumerate(roster, 1):
        rows.append({
            "pid": pr.pid, "name": pr.name,
            "class_year": getattr(pr, "class_year", ""),
            "overall": round(pr.current_overall(), 1),
            "str": round(pr.str_value(), 1),
            "line": i if i <= ncaa.lineup_size(division) else None,
            "walk_on": getattr(pr, "walk_on", False),
            "moved_in": pr.pid not in base_pids,
            "hometown": getattr(pr, "hometown", ""),
        })
    abbr, color = crest(school)
    return rows, {"school": school, "abbr": abbr, "color": color}


def all_programs_grouped(gender=None):
    """Programs grouped by universe (label, [schools]) for the editor MOVE picker.

    Pass `gender` ("men"/"women") to restrict to that gender only — a women's
    player must never be movable onto a men's roster, and vice versa. The result
    still spans every division of that gender (cross-division moves are intended),
    so a women's editor sees "D1 Women / D2 Women / …", never any men's program.
    """
    from app import ncaa
    out = []
    for val, division, g, label in UNIVERSES:
        if gender and g != gender:
            continue
        try:
            div = ncaa.load_division(division, g)
        except FileNotFoundError:
            continue
        out.append((label, sorted(p.school for p in div.programs)))
    return out


def all_programs_by_universe():
    """Every program grouped by universe, keeping division + gender — so a coach
    can be moved to ANY program in ANY division/gender. Each entry:
    (division, gender, label, [schools])."""
    from app import ncaa
    out = []
    for _val, division, gender, label in UNIVERSES:
        try:
            div = ncaa.load_division(division, gender)
        except FileNotFoundError:
            continue
        out.append((division, gender, label, sorted(p.school for p in div.programs)))
    return out


def coach_move_tree():
    """Nested {gender: [{div, conf, schools:[...]}, ...]} powering the coach-move
    cascade — pick Gender → Conference → an alphabetical school list, instead of
    one dropdown of every program in the world. Ordered by division then
    conference; schools sorted within a conference."""
    out: dict[str, list] = {"men": [], "women": []}
    for _val, division, gender, _label in UNIVERSES:
        try:
            groups = conference_schools(division, gender)   # [(conf, [schools sorted])]
        except FileNotFoundError:
            continue
        for conf, schools in groups:
            out.setdefault(gender, []).append(
                {"div": division, "conf": conf, "schools": schools})
    return out


def active_overrides():
    from app import ncaa, overrides as ov
    moves = []
    for pid, dest in sorted(ov.get_moves().items(), key=lambda kv: kv[1]):
        pr = ncaa.player_by_pid(pid)
        moves.append({"pid": pid, "name": pr.name if pr else pid,
                      "str": round(pr.str_value(), 1) if pr else "—", "dest": dest})
    lineups = [{"school": s, "n": len(pids)} for s, pids in sorted(ov.get_lineups().items())]
    doubles = [{"school": s, "n": len(pids) // 2} for s, pids in sorted(ov.get_doubles().items())]
    prestige = [{"school": s, "value": round(v * 100)}
                for s, v in sorted(ov.get_prestige().items())]
    academics = [{"school": s, "value": round(v * 100)}
                 for s, v in sorted(ov.get_academics().items())]
    conf_prestige = [{"conf": c, "value": round(v * 100)}
                     for c, v in sorted(ov.get_conf_prestige().items())]
    conf_academics = [{"conf": c, "value": round(v * 100)}
                      for c, v in sorted(ov.get_conf_academics().items())]
    return {"moves": moves, "lineups": lineups, "doubles": doubles, "prestige": prestige,
            "academics": academics, "conf_prestige": conf_prestige,
            "conf_academics": conf_academics,
            "any": bool(moves or lineups or doubles or prestige or academics
                        or conf_prestige or conf_academics)}


def team_results(division: str, gender: str, school: str, seed: int = DEFAULT_SEED):
    from .rankings_data import crest
    import app.world as world
    import app.seasonmode as sm
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    out = []
    wins = losses = 0
    for d in sm.team_schedule(sid, school):
        if d["status"] != "final":
            continue
        is_home = d["home"] == school
        opp = d["away"] if is_home else d["home"]
        won = (d["winner"] == 0) if is_home else (d["winner"] == 1)
        mine = d["home_points"] if is_home else d["away_points"]
        theirs = d["away_points"] if is_home else d["home_points"]
        wins += won
        losses += not won
        abbr, color = crest(opp)
        out.append({"id": d["id"], "opp": opp, "abbr": abbr, "color": color,
                    "home": is_home, "won": won, "mine": mine, "theirs": theirs,
                    "conf": bool(d["is_conf"]), "round": d["round"],
                    "postseason": d["round"] in ("CT", "NCAA")})
    return {"results": out, "wins": wins, "losses": losses}


def program_history(division: str, gender: str, school: str, seed: int = DEFAULT_SEED) -> dict:
    """A program's season-by-season history (newest first) and aggregated program
    honors, across every world-year of this universe that has results."""
    import app.world as world
    import app.seasonmode as sm
    w = world.load_world(seed)
    base = w["seed"] if w else seed
    cur_year = w["year"] if w else 0
    seasons = []
    for y in range(cur_year + 1):
        ysid = sm.find_season(division, gender, seed=world.year_seed(base, y))
        if ysid is None:
            continue
        row = sm.season_program_result(ysid, school)
        if not row:
            continue
        row["year"] = world.display_base_year() + y
        row["season_no"] = y + 1
        seasons.append(row)
    seasons.reverse()                                  # newest first

    def years(pred):
        return [s["year"] for s in seasons if pred(s)]

    honors = {
        "national_titles": years(lambda s: s["national_champ"]),
        "regional_titles": years(lambda s: s.get("regional_champ")),
        "indoor_titles": years(lambda s: s["indoor_champ"]),
        "reg_conf_titles": years(lambda s: s["reg_conf_champ"]),
        "ct_titles": years(lambda s: s["ct_champ"]),
        "ncaa_appearances": [{"year": s["year"], "round": s["ncaa"]} for s in seasons if s["ncaa"]],
        "ita_appearances": [{"year": s["year"], "round": s["ita"]} for s in seasons if s["ita"]],
    }
    honors["division"] = division
    honors["any"] = any(honors[k] for k in honors if k != "division")
    return {"seasons": seasons, "honors": honors}


def player_career(division: str, gender: str, pid: str, seed: int = DEFAULT_SEED):
    import app.world as world
    import app.seasonmode as sm
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    yr = world.load_world(seed)["year"] if world.exists(seed) else 0

    log = sm.player_log(sid, pid)
    w = sum(1 for m in log if m["won"])
    l = len(log) - w
    groups = [{"year": world.display_base_year() + yr, "season_no": yr + 1, "log": log, "w": w, "l": l}] if log else []
    return groups, (w, l)


def _pos_label(line) -> str:
    """Lineup slot shown as stored (e.g. 'S2' / 'D1'); blank -> em dash."""
    return str(line) if line else "—"


def player_career_table(division: str, gender: str, pid: str, seed: int = DEFAULT_SEED):
    """Season-by-season college career, newest first: the team played for that
    year (transfers visible), class, primary singles line, record, STR, and that
    season's accomplishments. Past seasons come from the player's recorded
    history (stamped at each year's end); the in-progress current season is added
    live so the card is current before the year closes."""
    import app.world as world
    import app.seasonmode as sm
    import app.honors as honors
    from .rankings_data import crest

    p = world.find_persisted_player(pid, seed)
    hist = list(getattr(p, "history", []) or []) if p else []
    hbyyear = {g["year"]: [a["label"] for a in g["awards"]]
               for g in honors.career_by_year(pid, "player")}

    rows = []
    for h in hist:
        cal = world.display_base_year() + h["year"]
        rows.append({
            "cal_year": cal, "season_no": h.get("season_no", h["year"] + 1),
            "school": h["school"], "division": h.get("division", division),
            "class": h.get("class", ""), "line": h.get("line"),
            "w": h.get("w", 0), "l": h.get("l", 0), "str": h.get("str"),
            "accolades": hbyyear.get(cal, []), "live": False,
            "stint": h.get("stint", 0), "phase": h.get("phase", "full"),
        })

    # In-progress current season. A fall-portal mover already has their ITA stint
    # (stint 0) recorded for this year; we still want the live destination stint
    # (stint 1) shown, so the guard keys on the destination stint, not the year.
    wld = world.load_world(seed)
    cur = wld["year"] if wld else 0
    if not any(h.get("year") == cur and h.get("stint", 0) == 1 for h in hist):
        sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
        info = sm.player_info(sid, pid)
        if info:
            w_, l_ = sm.player_records(sid).get(pid, (0, 0))
            strv = sm.season_player_str(sid).get(pid, (None, 0.0))[0]
            cal = world.display_base_year() + cur
            rows.append({
                "cal_year": cal, "season_no": cur + 1, "school": info["school"],
                "division": division, "class": info.get("class", ""),
                "line": sm.player_primary_lines(sid).get(pid),
                "w": w_, "l": l_, "str": round(strv, 1) if strv else None,
                "accolades": hbyyear.get(cal, []), "live": True,
                "stint": 1, "phase": "regular_post",
            })
            # If they've MOVED this season (current school != where they started) and
            # it isn't already shown as a fall-portal two-stint, surface the origin
            # school so the transfer is visible now — not just after the year closes.
            already_split = any(h.get("year") == cur and h.get("stint", 0) == 0 for h in hist)
            origin_school, origin_div = world.persisted_team(pid, seed)
            if origin_school and origin_school != info["school"] and not already_split:
                rows.append({
                    "cal_year": cal, "season_no": cur + 1, "school": origin_school,
                    "division": origin_div or division, "class": info.get("class", ""),
                    "line": None, "w": None, "l": None, "str": None,
                    "accolades": [], "live": False, "stint": 0, "phase": "transfer_out",
                    "transferred": True,
                })

    # Newest first, and within a split season the CURRENT school (higher stint) on
    # top with the school they came from below — a transfer reads top-to-bottom.
    rows.sort(key=lambda r: (-r["cal_year"], -r.get("stint", 0)))
    # Final CTA rankings earned each year (stamped when that season's conference
    # tournaments ended) — "#12" singles, "D#5" doubles. The current season fills
    # in the moment its final board is stamped.
    from app import rankings_archive
    finals: dict[int, list[str]] = {}
    for fr in rankings_archive.player_final_ranks(pid):
        tag = f"#{fr['rk']}" if fr["board"] == "singles" else f"D#{fr['rk']}"
        finals.setdefault(fr["year"], []).append(tag)
    for r in rows:
        r["abbr"], r["color"] = crest(r["school"])
        r["pos"] = _pos_label(r["line"])
        r["cta"] = " · ".join(finals.get(r["cal_year"], []))
    return rows


def player_ranks(division: str, gender: str, pid: str, seed: int = DEFAULT_SEED) -> dict | None:
    """The player's STR (results-based, fluctuating) with national / conference /
    team ranks — the at-a-glance header (like the recruiting sites' NATL/POS/ST
    boxes). Ranked on STR, the performance metric. Players with no results yet sit
    at their ability prior (the seed converge_ids blends toward), so early-season
    ranks ≈ talent and shift as matches accrue."""
    import app.seasonmode as sm
    import app.world as world
    from app.ncaa import load_division, build_roster
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    strmap = sm.season_player_str(sid)
    progs = load_division(division, gender).programs
    entries = []                                          # (pid, str, school, conf, conf_abbr)
    for p in progs:
        for pr in build_roster(p):
            s = strmap.get(pr.pid, (pr.str_value(), 0.0))[0]
            entries.append((pr.pid, s, p.school, p.conf, p.conf_abbr))
    if not any(e[0] == pid for e in entries):
        return None
    entries.sort(key=lambda e: (-e[1], e[0]))
    def rank_in(subset):
        return (next(i for i, e in enumerate(subset) if e[0] == pid) + 1, len(subset))
    me = next(e for e in entries if e[0] == pid)
    natl_rk, natl_n = rank_in(entries)
    conf_rk, conf_n = rank_in([e for e in entries if e[3] == me[3]])
    team_rk, team_n = rank_in([e for e in entries if e[2] == me[2]])
    return {"str": round(me[1], 1), "division": division,
            "natl": natl_rk, "natl_total": natl_n,
            "conf": conf_rk, "conf_total": conf_n, "conf_name": me[3], "conf_abbr": me[4],
            "team": team_rk, "team_total": team_n}


def player_journey(division: str, gender: str, pid: str, seed: int = DEFAULT_SEED) -> list[dict]:
    """The player's path (newest first), badged like a recruiting-site 'Journey':
    the current school (CURRENT), every prior program (TRANSFER), and their high
    school (HIGH SCHOOL, carrying the recruit stars). Built from the career table so
    a mid-season move — editor or portal — shows up immediately, not just at year-end.
    Collapses consecutive same-school years into one stop."""
    import app.world as world
    import app.seasonmode as sm
    from .rankings_data import crest
    rows = player_career_table(division, gender, pid, seed)
    chrono = sorted(rows, key=lambda r: (r["cal_year"], r.get("stint", 0)))   # oldest first
    stops: list[dict] = []
    for r in chrono:
        sch = r["school"]
        if stops and stops[-1]["school"] == sch:
            stops[-1]["end"] = r["cal_year"]
        else:
            stops.append({"school": sch, "division": r.get("division", division),
                          "start": r["cal_year"], "end": r["cal_year"]})
    out = []
    for i, st in enumerate(stops):
        abbr, color = crest(st["school"])
        yrs = (str(st["start"]) if st["start"] == st["end"]
               else f"{st['start']}–{st['end']}")
        out.append({"school": st["school"], "division": st["division"],
                    "badge": "current" if i == len(stops) - 1 else "transfer",
                    "years": yrs, "abbr": abbr, "color": color})
    out.reverse()                                        # newest (current) first
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    info = sm.player_info(sid, pid)
    if info and (info.get("high_school") or info.get("hometown")):
        # A Jefferson player came through the JHSAA, so their high-school stop carries
        # the real thing: classification, district, individual record and any honours.
        jh = info.get("jhsaa") or {}
        stop = {"school": info.get("high_school") or "High school",
                "division": jh.get("group", ""), "badge": "high_school",
                "years": info.get("hometown", ""), "abbr": "HS", "color": "#888",
                "stars": info.get("recruit_stars", 0), "tier": info.get("recruit_tier", "")}
        if jh:
            stop["hs_record"] = jh.get("record", "")
            stop["hs_ladder"] = jh.get("ladder", 0)
            stop["hs_district"] = jh.get("district", "")
            stop["hs_honors"] = jh.get("honors", [])
            stop["hs_champion"] = jh.get("state_champion", False)
        out.append(stop)
    return out


def search_players(query: str, seed: int = DEFAULT_SEED, limit: int = 80) -> dict:
    """Name search across the active universes: rostered college players (link to
    their profile) and the current recruiting class (link to the recruit page).
    Matches a case-insensitive substring; reuses the cached pid index, so it's
    cheap once rosters are primed."""
    import app.seasonmode as sm
    import app.world as world
    from app import worldconfig
    q = (query or "").strip().lower()
    if len(q) < 2:
        return {"query": query, "players": [], "recruits": [], "n": 0, "short": True}

    players, seen = [], set()
    for val, division, gender, label in UNIVERSES:
        if not worldconfig.is_active(division, gender):
            continue
        for pid, info in sm._pid_index(division, gender).items():
            if pid in seen or q not in info["name"].lower():
                continue
            seen.add(pid)
            players.append({"pid": pid, "name": info["name"], "school": info["school"],
                            "division": division, "u": val, "label": label,
                            "class": info.get("class", ""), "country": info.get("country", "")})
    players.sort(key=lambda r: r["name"])

    recruits = []
    grad_year = world.recruiting_grad_year(seed) if world.exists(seed) else None
    if grad_year:
        for gender in worldconfig.active_genders():
            rg = RECRUIT_GENDERS.get(gender, gender)
            for p in get_recruits(rg, grad_year, seed).recruits:
                if q in p.name.lower():
                    recruits.append({"pid": p.pid, "name": p.name, "country": p.country,
                                     "hometown": getattr(p, "hometown", ""),
                                     "stars": getattr(p, "recruit_stars", 0),
                                     "tier": getattr(p, "recruit_tier", ""),
                                     "grad_year": grad_year, "u": "D1-" + gender})
        recruits.sort(key=lambda r: (-r["stars"], r["name"]))

    players = players[:limit]
    recruits = recruits[:limit]
    return {"query": query, "players": players, "recruits": recruits,
            "n": len(players) + len(recruits), "short": False}


# ONE reading of "where is the season", shared by the World Hub stepper, the
# Season Hub stepper and the Season Hub's status line. Each page used to name the
# stage from its own if-chain, and they disagreed: in week 6 of a fresh save the
# header said "Review fall portal", the World Hub "regular season in progress"
# and the Season Hub "Season complete" (its chain had no `fall_portal` branch, so
# the open portal fell through to the `else`).
STAGE_ORDER = ["ita", "fall_portal", "regular", "conf_tournaments", "selection", "ncaa",
               "awards", "world_cups", "offseason"]
STAGE_LABELS = {"ita": "Preseason NIT", "fall_portal": "Fall portal",
                "regular": "Regular season", "conf_tournaments": "Conference tournaments",
                "selection": "Bracket reveal", "ncaa": "NCAA championship",
                "awards": "Awards", "world_cups": "World Cups", "offseason": "Offseason"}
_PHASE_RANK = {"ita_kickoff": -2, "ita_indoor": -1, "fall_portal": -0.5, "regular": 0,
               "conf_tournaments": 1, "selection": 2, "ncaa": 3, "complete": 4}


def world_stage_key(w: dict, phases: list[str], active_dg: list[tuple[str, str]]) -> str:
    """The world's stage from the active universes' season phases. The trailing
    universe sets it (the world clock waits for everyone)."""
    import app.world as world
    import app.honors as honors
    year = world.display_base_year() + w["year"]
    complete = bool(phases) and all(p == "complete" for p in phases)
    if not complete:
        raw = min(phases, key=lambda p: _PHASE_RANK.get(p, 0)) if phases else "regular"
        stage = "ita" if raw in ("ita_kickoff", "ita_indoor") else raw
        if w["week"] == 0 and w["year"] > 0 and not world.pros_rolled(w):
            stage = "pro_offseason"
        return stage
    if not all(honors.has_season(year, d, g) for (d, g) in active_dg):
        return "awards"
    if not world.cups_done(w):
        return "world_cups"
    return "offseason"


def stage_steps(stage: str) -> list[dict]:
    """The stepper rows for a stage key. pro_offseason sits at week 0 of the NEW
    year, past the season arc, so it shows as the Offseason step finishing up."""
    ci = STAGE_ORDER.index("offseason" if stage == "pro_offseason" else stage)
    return [{"key": k, "label": STAGE_LABELS[k], "done": i < ci, "current": i == ci}
            for i, k in enumerate(STAGE_ORDER)]


# The season tabs: the season's events in the order they happen, each one a
# page. Conference tournaments live on the standings page and the bracket reveal
# on the bracket page, so those ladder stages share a tab. The offseason has no
# page of its own. The tab for the live stage carries a Now tag.
SEASON_TABS = [("Overview", "season_hub", ()),
               ("Preseason NIT", "season_ita", ("ita",)),
               ("Fall portal", "fall_portal", ("fall_portal",)),
               ("Regular season", "season_standings", ("regular", "conf_tournaments")),
               ("NCAA championship", "ncaa_bracket", ("selection", "ncaa")),
               ("Awards", "awards", ("awards",)),
               ("World Cups", "world_cups", ("world_cups",))]


def season_tabs(stage: str) -> list[dict]:
    return [{"label": lab, "endpoint": ep, "now": stage in keys}
            for lab, ep, keys in SEASON_TABS]


def current_world_stage(seed: int = DEFAULT_SEED) -> dict:
    """Stage + stepper without priming the world: one season row per active
    universe, the same reads the header makes on every page."""
    import app.world as world
    import app.seasonmode as sm
    from app import worldconfig
    if not world.exists():
        return {"stage": "regular", "stages": stage_steps("regular"),
                "tabs": season_tabs("")}
    w = world.load_world()
    active = [(d, g) for (_v, d, g, _l) in UNIVERSES if worldconfig.is_active(d, g)]
    phases = [sm.load_season(world.universe_sid(seed, w, d, g))["phase"] for (d, g) in active]
    stage = world_stage_key(w, phases, active)
    return {"stage": stage, "stages": stage_steps(stage), "tabs": season_tabs(stage)}


def world_hub(seed: int = DEFAULT_SEED):
    import app.world as world
    import app.seasonmode as sm
    from app import worldconfig
    w = world.get_or_create(seed)
    world.prime(seed)
    # Only the universes the player actually runs count toward the world's phase
    # and completion. Dormant universes (e.g. the men's side of a women-only save)
    # are frozen at week 1 in 'regular' — counting them would peg the stage stepper
    # to "Regular season" forever and never let the world read complete.
    active_unis = [(val, division, gender, label)
                   for (val, division, gender, label) in UNIVERSES
                   if worldconfig.is_active(division, gender)]
    divisions = []
    progress = set()
    for val, division, gender, label in active_unis:
        sid = world.universe_sid(seed, w, division, gender)
        s = sm.load_season(sid)
        champ = s["champion"] if s["phase"] == "complete" else None
        progress.add(sm.season_progress(sid))
        divisions.append({
            "u": val, "label": label, "phase": s["phase"],
            "week": s["current_week"], "total": s["total_weeks"],
            # The same ranking the Rankings page and the dashboard show (ITA team
            # points, ability order before any result), so a team holds one rank
            # everywhere; national_top orders by Power Index and disagreed.
            "top": [{"rk": r.rk, "school": r.school, "rec": r.rec, "move": r.move,
                     "move_kind": r.move_kind, "conf": r.conf_abbr}
                    for r in ranking_rows(division, gender, seed)[:5]],
            "champion": champ,
        })
    # Every universe runs on the one world clock. More than one position here means
    # the save desynced (something stepped a universe on its own), which makes the
    # rankings compare fields that have played different numbers of duals.
    in_sync = len(progress) <= 1
    signed = world.signed_counts(seed)
    year = world.display_base_year() + w["year"]
    complete = bool(divisions) and all(d["phase"] == "complete" for d in divisions)

    import app.honors as honors
    # Awards are "done" once every ACTIVE universe's honors are stamped (never wait
    # on a dormant universe, whose honors are never stamped).
    awards_done = complete and all(honors.has_season(year, d, g)
                                   for (_v, d, g, _l) in active_unis)
    # Offseason runs as separate, visible steps: awards → world cups → rollover →
    # pro offseason. Each is one advance click, so nothing important happens inside
    # another step's click.
    stage = world_stage_key(w, [d["phase"] for d in divisions],
                            [(d, g) for (_v, d, g, _l) in active_unis])
    if stage == "fall_portal":
        primary = {"endpoint": "fall_portal", "icon": "fa-solid fa-arrows-rotate", "label": "Review fall portal →", "link": True}
    elif stage == "selection":
        primary = {"endpoint": "world_advance", "label": "Start NCAA championship →"}
    elif stage in ("ita", "regular", "conf_tournaments", "ncaa"):
        if w["week"] == 0 and stage in ("ita", "regular"):
            primary = {"endpoint": "preseason_view", "icon": "fa-solid fa-gear", "label": "Preseason setup →", "link": True}
        else:
            primary = {"endpoint": "world_advance",
                       "label": ("Run Preseason NIT →" if stage == "ita"
                                 else "Advance week →" if stage == "regular"
                                 else "Advance postseason →")}
    elif stage == "awards":
        primary = {"endpoint": "world_awards", "icon": "fa-solid fa-medal", "label": "Run awards →"}
    elif stage == "world_cups":
        primary = {"endpoint": "world_advance", "icon": "fa-solid fa-earth-americas",
                   "label": "Run Davis / BJK Cup →"}
    elif stage == "pro_offseason":
        primary = {"endpoint": "world_advance", "icon": "fa-solid fa-trophy",
                   "label": "Run pro league offseason →"}
    else:
        primary = {"endpoint": "world_advance", "label": f"Begin {year + 1} season →"}
    stages = stage_steps(stage)

    return {
        "year": year, "season_no": w["year"] + 1,
        "week": w["week"], "divisions": divisions, "signed": signed,
        "signed_total": sum(signed.values()), "in_sync": in_sync,
        "complete": complete, "awards_done": awards_done,
        "stage": stage, "primary": primary, "stages": stages,
        "tabs": season_tabs(stage),
    }


def preseason_view(seed: int = DEFAULT_SEED) -> dict:
    import app.world as world
    from app import worldconfig
    w = world.get_or_create(seed)
    year = world.display_base_year() + w["year"]
    active = [lbl for (_v, d, g, lbl) in UNIVERSES if worldconfig.is_active(d, g)]
    dormant = [lbl for (_v, d, g, lbl) in UNIVERSES if not worldconfig.is_active(d, g)]
    steps = [
        {"icon": "fa-solid fa-arrows-rotate", "title": "Pre-season portal",
         "auto": "The sim flags talent that generated into the wrong division.",
         "desc": "Move studs stuck in D3/D4 (and any other misallocated player) up to "
                 "a fitting program before the season opens. Cascades re-balance rosters.",
         "label": "Open pre-season portal →", "endpoint": "preseason_portal", "args": {}},
        {"icon": "fa-solid fa-graduation-cap", "title": "Recruiting",
         "auto": "Your class signs automatically, a slice each week.",
         "desc": "Open the board to track the pool and steer your targets.",
         "label": "Open recruiting →", "endpoint": "recruiting", "args": {}},
        {"icon": "fa-solid fa-calendar-days", "title": "Schedule",
         "auto": "Every team's non-conference + conference slate is already set.",
         "desc": "Review your slate, or edit a team's schedule in the editor.",
         "label": "View schedule →", "endpoint": "season_schedule", "args": {}},
        {"icon": "fa-solid fa-table-tennis-paddle-ball", "title": "Lineups",
         "auto": "Ladders auto-shuffle by player strength.",
         "desc": "Reorder any ladder in the editor to override the auto order.",
         "label": "Open editor →", "endpoint": "editor", "args": {}},
    ]
    return {"year": year, "active": active, "dormant": dormant, "steps": steps,
            "is_preseason": w["week"] == 0}


def my_program_view(seed: int = DEFAULT_SEED) -> dict | None:
    """The coached program's clubhouse: identity, record, lineup, incoming class,
    scholarships and schedule — scoped to worldconfig.user_program(). None in
    spectator mode (no team chosen) or if the saved program no longer exists."""
    from app import worldconfig, overrides as ov
    import app.world as world
    import app.seasonmode as sm
    from app.ncaa import (load_division, build_roster,
                          lineup_size as _lineup_size, dual_format as _dual_format)
    prog = worldconfig.user_program()
    if not prog:
        return None
    division, gender, school = prog["division"], prog["gender"], prog["school"]
    p = load_division(division, gender).by_school(school)
    if not p:
        return None
    w = world.get_or_create(seed)
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    roster = team_roster(division, gender, school)
    # team_roster re-sorts by ability, which would hide a hand-set lineup. Order the
    # rows by build_roster (which honors the lineup pin) so the displayed ladder is
    # exactly what the team fields, and renumber the singles lines to match.
    order = {pr.pid: i for i, pr in enumerate(build_roster(p))}
    roster.sort(key=lambda r: order.get(r["p"].pid, len(order)))
    # The division's singles count (D1/D4 ten, D2/D3 eight) — never 6. This was
    # `i <= 6`, so a D1 Clubhouse numbered six flights and showed courts 7-10 as
    # bench while the dual fielded all ten.
    n_lineup = _lineup_size(division)
    for i, r in enumerate(roster, 1):
        r["line"] = i if i <= n_lineup else None
    lineup_pinned = school in ov.get_lineups()
    doubles_pin = ov.get_doubles().get(school) or []
    rec = team_results(division, gender, school, seed)
    sched = sm.team_schedule(sid, school)
    nxt = next((d for d in sched if d["status"] != "final"), None)
    if nxt:
        opp = nxt["away"] if nxt["home"] == school else nxt["home"]
        nxt = {"week": nxt["week"], "opp": opp, "home": nxt["home"] == school,
               "round": nxt["round"], "conf": bool(nxt["is_conf"])}
    # Power Index and its rank, from the same live ranking the Season Hub lists.
    field = sm.national_top(sid, 10 ** 6)
    mine = next((r for r in field if r["school"] == school), None)
    return {
        "division": division, "gender": gender, "school": school,
        "u": f"{division}-{gender}",
        "conf": p.conf, "conf_abbr": p.conf_abbr,
        "prestige": round(getattr(p, "prestige", 0.0) * 100),
        "year": world.display_base_year() + w["year"], "week": w["week"],
        "is_preseason": w["week"] == 0,
        "season_complete": sm.load_season(sid).get("phase") == "complete",
        "wins": rec["wins"], "losses": rec["losses"], "results": rec["results"][-5:],
        "roster": roster,
        "starters": [r for r in roster if r["line"]],
        "bench": [r for r in roster if not r["line"]],
        "lineup_pinned": lineup_pinned,
        "doubles_pinned": bool(doubles_pin),
        "doubles_pin": doubles_pin,
        # The division's dual shape, so the lineup/doubles editors render the right
        # number of slots (D1/D4 field 10 singles; D1 fields 5 doubles pairs).
        "n_lineup": n_lineup,
        "pi": mine["pi"] if mine else None,
        "pi_rank": mine["rk"] if mine else None,
        "n_rated": len(field),
        "location": getattr(p, "location", ""),
        "n_doubles": _dual_format(division).n_doubles,
        "budget": team_budget(division, gender, school),
        "incoming": team_recruiting_class(gender, school, seed),
        "next": nxt,
        "remaining_duals": sum(1 for d in sched if d["status"] != "final"),
    }


def my_schedule_plan(seed: int = DEFAULT_SEED) -> dict | None:
    """Preseason non-conference planner for the coached program: its editable
    non-conf duals + the pool of eligible opponents. None in spectator mode."""
    from app import worldconfig
    import app.world as world
    import app.seasonmode as sm
    from .rankings_data import crest
    prog = worldconfig.user_program()
    if not prog:
        return None
    division, gender, school = prog["division"], prog["gender"], prog["school"]
    w = world.get_or_create(seed)
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    duals = sm.nonconf_duals(sid, school)
    for d in duals:
        d["abbr"], d["color"] = crest(d["opponent"])
    return {
        "school": school, "division": division, "gender": gender,
        "u": f"{division}-{gender}", "is_preseason": w["week"] == 0,
        "duals": duals,
        "eligible": sm.eligible_nonconf_opponents(sid, division, gender, school),
    }


def _class_grade(avg_stars: float, n: int) -> str:
    if not n:
        return "—"
    return ("A" if avg_stars >= 3.8 else "B" if avg_stars >= 3.0
            else "C" if avg_stars >= 2.2 else "D" if avg_stars >= 1.2 else "F")


def my_season_report(seed: int = DEFAULT_SEED) -> dict | None:
    """End-of-season report card for the coached program. Expectation = preseason
    prestige rank; result = Power-Index rank + a postseason pedigree bonus (same
    over/under-performance the prestige-momentum rollover uses). Read-only; reads
    the live season, never writes momentum. None in spectator mode."""
    from app import worldconfig
    import app.world as world
    import app.seasonmode as sm
    from app.ncaa import load_division
    prog = worldconfig.user_program()
    if not prog:
        return None
    division, gender, school = prog["division"], prog["gender"], prog["school"]
    w = world.get_or_create(seed)
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed(seed))
    div = load_division(division, gender)
    if not div.by_school(school):
        return None
    pi = sm.power_index(sid)
    rec = team_results(division, gender, school, seed)
    played = rec["wins"] + rec["losses"]
    base = {"school": school, "u": f"{division}-{gender}", "conf": div.by_school(school).conf,
            "year": world.display_base_year() + w["year"]}
    progs = [p for p in div.programs if p.school in pi]
    if played == 0 or len(progs) < 2:
        return {**base, "started": False}

    npres = len(div.programs)
    by_pres = sorted(div.programs, key=lambda p: p.prestige, reverse=True)
    pres_rank = next(i for i, p in enumerate(by_pres, 1) if p.school == school)
    by_pi = sorted(progs, key=lambda p: pi[p.school].pi, reverse=True)
    pi_rank = next(i for i, p in enumerate(by_pi, 1) if p.school == school)
    n = len(progs)
    pres_pct = 1 - (pres_rank - 1) / (npres - 1) if npres > 1 else 0.5
    pi_pct = 1 - (pi_rank - 1) / (n - 1)

    champ = sm.national_champion(sid)
    ff = sm.ncaa_semifinalists(sid)
    field = sm.ncaa_participants(sid)
    ct = sm.conf_champions(sid)
    bonus = (0.10 if school == champ else 0.06 if school in ff
             else 0.03 if school in field else 0.0) + (0.02 if school in ct else 0.0)
    delta = (pi_pct + min(0.10, bonus)) - pres_pct
    verdict = "overachieved" if delta > 0.12 else "underachieved" if delta < -0.12 else "met"
    post = ("National champion" if school == champ else "NCAA Final Four" if school in ff
            else "Made the NCAA field" if school in field else "Missed the NCAA field")

    cr = sm.conf_rank(sid).get(school)                 # (rank, w, l) or None
    cls = team_recruiting_class(gender, school, seed)
    pirank = {p.school: i for i, p in enumerate(by_pi, 1)}
    notable = sorted(
        ({"opp": d["opp"], "rank": pirank[d["opp"]], "mine": d["mine"],
          "theirs": d["theirs"], "home": d["home"]}
         for d in rec["results"] if d["won"] and pirank.get(d["opp"], 1e9) < pi_rank),
        key=lambda x: x["rank"])[:4]

    season = sm.load_season(sid)
    return {
        **base, "started": True, "complete": season.get("phase") == "complete",
        "wins": rec["wins"], "losses": rec["losses"],
        "pres_rank": pres_rank, "pi_rank": pi_rank, "field": n, "field_pres": npres,
        "verdict": verdict, "delta": round(delta, 3),
        "conf_rank": cr[0] if cr else None, "conf_w": cr[1] if cr else None,
        "conf_l": cr[2] if cr else None, "ct_champ": school in ct, "post": post,
        "class_score": cls["score"], "class_grade": _class_grade(cls["avg_stars"], cls["n"]),
        "class_n": cls["n"], "class_avg": cls["avg_stars"], "notable": notable,
    }


def _prestige_tier_label(p: float) -> str:
    return ("Blue blood" if p >= 0.78 else "Powerhouse" if p >= 0.62
            else "Established" if p >= 0.45 else "Up-and-comer" if p >= 0.30 else "Rebuild")


def _programs_for_gender(gender: str):
    from app.ncaa import load_division
    out = []
    for d in ("D1", "D2", "D3", "D4"):
        try:
            div = load_division(d, gender)
        except FileNotFoundError:
            continue
        out += [(d, p) for p in div.programs]
    return out


def job_offers(seed: int = DEFAULT_SEED) -> dict | None:
    """Prestige-gated coaching offers for the human coach. Opt-in UPWARD mobility
    only — there is no firing. Offers open once the season is complete; a strong
    season (overperforming expectation) widens the reach to better programs. The
    slate is deterministic per (seed, year, school). None in spectator mode."""
    from app import worldconfig
    import app.world as world
    import app.seasonmode as sm
    import random
    from app.ncaa import load_division
    prog = worldconfig.user_program()
    if not prog:
        return None
    division, gender, school = prog["division"], prog["gender"], prog["school"]
    w = world.get_or_create(seed)
    cur = load_division(division, gender).by_school(school)
    if not cur:
        return None
    cur_prestige = getattr(cur, "prestige", 0.5)
    rep = my_season_report(seed)
    complete = bool(rep and rep.get("complete"))
    delta = rep.get("delta", 0.0) if (rep and rep.get("started")) else 0.0
    head = {"school": school, "division": division, "gender": gender,
            "u": f"{division}-{gender}", "conf": cur.conf,
            "prestige": round(cur_prestige * 100),
            "tier": _prestige_tier_label(cur_prestige),
            "career": worldconfig.get_coach_career(),
            "verdict": rep.get("verdict") if rep else None}
    if not complete:
        return {**head, "available": False, "offers": [],
                "note": "Job offers open once your season is complete."}
    # A good season widens the reach upward; offers are always at least lateral-plus.
    band_lo = cur_prestige + 0.02
    band_hi = cur_prestige + 0.06 + max(0.0, delta) * 0.6
    pool = [(d, p) for (d, p) in _programs_for_gender(gender)
            if p.school != school and band_lo <= getattr(p, "prestige", 0.0) <= band_hi]
    rng = random.Random(f"{seed}|offers|{w['year']}|{school}")
    rng.shuffle(pool)                                    # break prestige ties stably per save
    pool.sort(key=lambda dp: getattr(dp[1], "prestige", 0.0), reverse=True)
    offers = [{"school": p.school, "division": d, "conf": p.conf,
               "prestige": round(getattr(p, "prestige", 0.0) * 100),
               "tier": _prestige_tier_label(getattr(p, "prestige", 0.0))}
              for d, p in pool[:4]]
    return {**head, "available": True, "offers": offers,
            "note": None if offers else "No better jobs opened up this year — keep building."}


def all_gender_programs(gender: str):
    from app import ncaa
    progs = []
    for division in ("D1", "D2", "D3", "D4"):
        try:
            progs.extend(ncaa.load_division(division, gender).programs)
        except FileNotFoundError:
            continue
    return progs


def conference_schools(division: str, gender: str):
    from app import ncaa
    div = ncaa.load_division(division, gender)
    return sorted((conf, sorted(p.school for p in members))
                  for conf, members in div.conferences.items())


def team_conference(division: str, gender: str, school: str) -> str:
    from app import ncaa
    prog = ncaa.load_division(division, gender).by_school(school)
    return prog.conf if prog else ""


def injury_rows(division: str, gender: str, school: str | None = None,
                conf_filter: str = "All", active_only: bool = False) -> list[dict]:
    """The current season's injury log as display rows. For a single program pass
    `school`; for the league-wide list omit it and optionally filter by conference.
    `active_only` keeps just the currently-hurt (out / season-ending). Each row
    carries the player/team, the injury length, status, and crest bits."""
    import app.seasonmode as sm
    from app import world as wd, ncaa
    from .rankings_data import crest
    sid = sm.get_or_create(division, gender, seed=wd.current_year_seed())
    conf_of = {p.school: p.conf for p in ncaa.load_division(division, gender).programs}
    out = []
    for e in sm.injury_log(sid, school):
        if active_only and not e["active"]:
            continue
        c = conf_of.get(e["school"], "")
        if conf_filter and conf_filter != "All" and c != conf_filter:
            continue
        abbr, color = crest(e["school"])
        out.append({**e, "conf": c, "abbr": abbr, "color": color})
    return out


def conference_ratings(division: str, gender: str, conf: str):
    """Current prestige + academic priors (0–100) for a conference, flagged when
    overridden. Returns None for 'All' or an unknown conference."""
    from app import ncaa, overrides as ov
    members = ncaa.load_division(division, gender).conferences.get(conf, [])
    if not members:
        return None
    abbr = members[0].conf_abbr
    cp, ca = ov.get_conf_prestige(), ov.get_conf_academics()
    return {
        "conf": conf,
        "prestige": round(cp.get(conf, ncaa.conf_prestige(abbr, division)) * 100),
        "academics": round(ca.get(conf, ncaa._academic_prior(abbr, division)) * 100),
        "prestige_overridden": conf in cp,
        "academics_overridden": conf in ca,
        "n": len(members),
    }


def team_roster(division: str, gender: str, school: str):
    from app import economy
    import app.world as world
    import app.seasonmode as sm
    from app.ncaa import build_roster, load_division
    sid = sm.get_or_create(division, gender, seed=world.current_year_seed())
    prog = load_division(division, gender).by_school(school)
    roster = build_roster(prog) if prog else []
    strmap = sm.season_player_str(sid)
    recs = sm.player_records(sid)
    injured = {e["pid"]: e for e in sm.injury_log(sid, school) if e["active"]}
    rows = []
    for p in sorted(roster, key=lambda q: q.current_overall(), reverse=True):
        s, rel = strmap.get(p.pid, (p.str_value(), 0.0))
        w, l = recs.get(p.pid, (0, 0))
        rows.append({"p": p, "str": round(s, 1), "rel": rel, "w": w, "l": l,
                     "injury": injured.get(p.pid),
                     "schol": economy.fraction_label(getattr(p, "scholarship", 0.0))})
    from app.ncaa import lineup_size
    _lu = lineup_size(division)
    for i, r in enumerate(rows, 1):
        r["line"] = i if i <= _lu else None     # the division's singles card starts
    return rows


def team_budget(division: str, gender: str, school: str) -> dict:
    from app import economy
    from app.ncaa import build_roster, load_division
    prog = load_division(division, gender).by_school(school)
    roster = build_roster(prog) if prog else []
    return economy.budget_summary(roster, division, gender)


# ---------------------------------------------------------------------------
# JHSAA — Jefferson's high-school association
# ---------------------------------------------------------------------------
# Another layer of the same sports world, so it is shaped like the college one:
# a program has a page, a district is its conference, a classification is the scope
# you browse in, and the state tournament is the postseason everything points at.
#
# EVERY view here READS the archive `world.run_jhsaa` wrote — a season is ~5,100 duals
# per gender and must never be replayed on a request thread. The only thing rebuilt
# live is a ROSTER, which is deterministic from (school, gender, entry year, seat) and
# costs twelve prospect builds; that is also what lets an archived season show the
# players who actually played it.

import datetime as _dt


def _jh_g(gender: str) -> str:
    return "girls" if gender in ("women", "female", "girls") else "boys"


def _jh_schools(gender: str) -> dict:
    import app.jhsaa as jh
    return {s.name: s for s in jh.load_schools(gender)}


def _jh_deco(schools: dict, name: str, size: int = 34) -> dict:
    """A school as it appears anywhere it is referenced: mark, where it is, what
    class it plays in. Every JHSAA surface renders a school through this, so a school
    looks the same on the hub, in a bracket and in a district table."""
    import app.jhsaa as jh
    s = schools.get(name)
    if s is None:
        return {"name": name, "mark": "", "city": "", "county": "", "district": "",
                "group": "", "classification": "", "mascot": "", "state": "",
                "found": False}
    return {"name": name, "mark": jh.mark(s, size), "city": s.city, "county": s.county,
            "district": s.district, "group": s.group, "classification": s.classification,
            "mascot": s.mascot, "enrollment": s.enrollment, "private": s.private,
            # An affiliate's real geography is city/state — see School.state.
            "state": s.state,
            "found": True}


def _jh_dates(sched: list[dict], season_year: int | None,
              cal: dict | None = None) -> list[str]:
    """A DISPLAY calendar for one season's card.

    ‼️ THE DATE BELONGS TO THE MATCH, NOT THE CARD (owner rule 2027-08). This
    used to derive a date from each dual's POSITION in the school's own
    schedule, so the same dual showed two different days on the two schools'
    pages — Lake Esperanza's Super Regional read May 14 and its opponent José
    Martí's read May 17. Each card was internally plausible; only reciprocity
    was wrong, which is why it survived. `world.jhsaa_match_dates` now assigns
    one date per DUAL for the whole gender-season and both cards look it up.

    Still presentation only: there is no clock inside a JHSAA season, nothing
    reads a date back, and no simulation decision depends on one. The fallback
    below keeps a card readable when the calendar cannot be built (an archive
    with no dual rows)."""
    import app.world as world
    if not season_year:
        return ["" for _ in sched]
    cal = cal or {}
    out = []
    for d in sched:
        day = cal.get(world.jh_match_key(d))
        out.append(f"{day:%b} {day.day}" if day else "")
    return out

def _jh_reported_lines(d: dict) -> list[dict]:
    """A dual's lines with every set score WINNER-FIRST — how tennis is actually reported.

    A tennis score is written from the winner's side, always: "6-4, 3-6, 7-5" belongs to
    whoever won the match, and the loser's name appears beside it rather than the loser's
    games. It is NOT a per-viewer perspective, which is the mistake this replaces — an
    earlier pass flipped the numbers for the away team's card, which fixed the visible
    symptom (a pair shown winning with 3-6, 3-6 beside them) by inventing a second wrong
    convention: the home team's card then read the loser's games first on every line the
    away side won.

    The engine already had this right: `MatchResult.scoreline` is documented "from the
    winner's perspective", and the college league stores THAT and un-flips it with
    `home_won` when it needs directional games (`gtt_seasonmode._parse_games`). The JHSAA
    reimplemented the string instead of using it, and reimplemented it home-first.

    ⚠️ The STORED JHSAA string stays home-first, and that divergence is now deliberate
    rather than accidental: seasons are ALREADY ARCHIVED that way, and re-reading them
    under a new convention would silently misreport every line the away side won — the
    same bug, moved into the past where it cannot be seen. `jhsaa._games` also wants the
    directional split for oGS. So storage keeps the record and the report is normalised
    here. Which side is being viewed decides the name order and the d./l. marker; it never
    decides the numbers."""
    return _jh_winner_first(d.get("lines") or ())


def _jh_winner_first(lines) -> list[dict]:
    """`_jh_reported_lines`'s rule on any home-first line list — the deciders
    (`tiebreak`, a `10-7` a row) are stored home-first exactly as `lines` are."""
    out = []
    for ln in lines:
        if ln.get("home_won"):
            out.append(ln)                       # home won: home-first IS winner-first
            continue
        sets = [x.strip() for x in (ln.get("score") or "").split(",") if x.strip()]
        flipped = []
        for st in sets:
            a, _, b = st.partition("-")
            flipped.append(f"{b}-{a}" if b else st)
        out.append({**ln, "score": ", ".join(flipped)})
    return out


def _jh_reported_tiebreak(d: dict) -> list[dict]:
    """The DECIDERS of a level Group 2 postseason dual (JHSAA rule 2026-09 —
    `jhsaa._deciding_tiebreaks`), winner-first like the lines. Empty for every
    dual that was not level, which is every dual outside that one shape."""
    return _jh_winner_first(d.get("tiebreak") or ())


_JH_PHASE_LABEL = {"showcase_pod": "Showcase (Pod)", "showcase_tiered": "Showcase (Tiered)",
                   "toc": "Tournament of Champions", "state": "State Tournament",
                   "toc_qualifier": "Tournament of Champions Qualifier",
                   "state_special": "State Specials",
                   "special_challenger": "Special Challengers",
                   "conference": "Conference",
                   "semi_conference": "Semi-Conference", "divisional": "Divisionals",
                   "semi_state": "Semi-State", "super_regional": "Super Regional",
                   "circuit": "Circuit",
                   "epiregional": "Epiregional",
                   "metastate": "Metastate",
                   "zonal": "Zonal", "regional": "Regional", "ward": "Ward",
                   "sectional": "Sectional"}


def jhsaa_dual_view(dual_id: int) -> dict | None:
    """One JHSAA dual as a Match Center page — the shared macros
    (`_matchcenter.html`) that the college and GTT dual pages use.

    ‼️ NO PLAYER-LEVEL BOX STATS EXIST HERE. `jhsaa.FIDELITY` is always "fast"
    (a full point-level state bracket would stall the request thread — see
    CLAUDE.md), so `stat_groups` is always None and the Statistics tab shows
    "not recorded" rather than fabricating a comparison.

    ‼️ `year` IS A ZERO-BASED ARCHIVE KEY, NOT A CALENDAR SEASON. It stays
    raw in the returned dict (`year`) because `jhsaa_school`'s `year` URL
    param — and every other cross-link in this section (`pin`, per the scope
    rules) — expects that same raw key; `season_year` is the BASE_YEAR-offset
    calendar year (`world.jhsaa_season_year`'s own arithmetic) for DISPLAY
    only. Printing the raw key is why an early draft of this page read
    "Final · 0"."""
    import app.world as world
    row = world.jhsaa_dual_row(dual_id)
    if not row:
        return None
    level = row.get("level") or "v"
    # ‼️ NO MATCH CENTER FOR JV (owner rule 2026-08): "those matches don't
    # even need a match center" — JV isn't tracked as a series at all, so
    # this refuses the whole page rather than rendering one scoped to JV.
    # The existing inline line-score expand on the school's schedule page
    # is untouched and stays the JV box-score view.
    if level != "v":
        return None
    if row["home"]:
        home, away = row["school"], row["opp"]
        home_pts, away_pts = int(row["pf"]), int(row["pa"])
        home_row_id = dual_id
    else:
        home, away = row["opp"], row["school"]
        home_pts, away_pts = int(row["pa"]), int(row["pf"])
        # The page was opened from the AWAY school's schedule: `dual_id` is
        # that `home=0` row, which `jhsaa_prior_meetings` (home=1 rows only)
        # can never match on id. Resolve the sibling home-side row — by the
        # RAW archived names, since that is what's actually stored on it —
        # so exclusion works from either side.
        home_row_id = world.jhsaa_home_row_id(row["world_id"], row["year"], row["gender"],
                                              level, row["opp_raw"], row["school_raw"],
                                              row.get("phase") or "", row.get("district"))
    if home_pts != away_pts:
        winner = 0 if home_pts > away_pts else 1
    elif row.get("tied"):
        winner = None                              # a drawn league dual (JV ladder)
    else:
        # A LEVEL POSTSEASON DUAL settled by the deciders (Group 2's 3S/3D, JHSAA
        # rule 2026-09): the points cannot name the winner, the row's `won` can.
        winner = 0 if bool(row["won"]) == bool(row["home"]) else 1
    # SPLIT SQUADS (rule 2097): the V1 row of a V1-vs-squad dual. The squad side
    # is labelled as the squad, and the page carries no head-to-head series —
    # that series is between the two VARSITIES, which this dual was not.
    osq = row.get("opp_squad") or ""
    home_sq, away_sq = ("", osq) if row["home"] else (osq, "")
    meetings = [] if osq else world.jhsaa_prior_meetings(
        row["world_id"], row["gender"], home, away, level=level, exclude_id=home_row_id)
    import app.matchcenter as mc
    series = mc.summarize_series(meetings, home, away)
    # `phase` is only a special string for postseason/showcase duals (see
    # `jhsaa_school_view`'s `_kind`); an ordinary league-season dual is phase
    # "regular" and is told apart from a non-league one by `district` alone.
    phase_label = (_JH_PHASE_LABEL.get(row["phase"])
                   or ("League Play" if row["district"] else "Invitational"))
    if osq:
        phase_label = f"{phase_label} · {osq}"
    # IDENTITY year into `jhsaa_match_dates` — every caller must feed the same
    # season_year or the two schools' cards disagree on the weekday (the exact
    # reciprocity fault the one-date-per-dual rule exists to stop). Only the
    # RENDERED year is display-offset, below.
    season_year = world.BASE_YEAR + row["year"] + 1
    # This DUAL'S OWN calendar date, off the same display calendar
    # `jhsaa_prior_meetings` reads for the Matches tab (`jhsaa_match_dates`)
    # — the raw archived names, not the aliased ones, since that's how the
    # calendar's own keys are built.
    raw_home, raw_away = ((row["school_raw"], row["opp_raw"]) if row["home"]
                          else (row["opp_raw"], row["school_raw"]))
    cal = world.jhsaa_match_dates(row["world_id"], row["year"], row["gender"], season_year)
    # The SAME key the calendar was built with (`jh_match_key`), so a squad dual
    # finds its "sq"/"School#V2" entry rather than falling back to the year.
    day = cal.get(world.jh_match_key({
        "home": True, "school": raw_home, "opp": raw_away, "level": level,
        "phase": row["phase"] or "", "district": row["district"],
        "squad": home_sq, "opp_squad": away_sq}))
    season_disp = world.display_year(season_year)
    date_label = f"{day:%b} {day.day}, {season_disp}" if day else str(season_disp)
    return {"id": dual_id, "home": home, "away": away,
            "home_label": f"{home} {home_sq}" if home_sq else home,
            "away_label": f"{away} {away_sq}" if away_sq else away,
            "squad": osq,
            "home_points": home_pts, "away_points": away_pts, "winner": winner,
            "phase_label": phase_label, "date_label": date_label,
            "level": level, "year": row["year"],
            "season_year": season_disp, "gender": row["gender"],
            "lines": _jh_reported_lines(row), "stat_groups": None,
            "tiebreak": _jh_reported_tiebreak(row),
            "meetings": meetings, "series": series}


def _jh_line_records(sched: list[dict], level: str = "v") -> dict:
    """Every player's singles and doubles record for a season, off the match-level archive.

    Keyed by NAME because that is what a line carries. A season's individual records
    therefore come from the same duals the team record does — a senior shown at 27-4
    and the school's season are the one simulated season, never two computations.

    ‼️ ONE LEVEL AT A TIME, and the filter lives HERE rather than in the callers. JV
    duals carry per-court lines too now (owner rule 2026-08 — the box score), so nothing
    about the data keeps them apart any more; they are separate competitions and a JV
    court must never land on a varsity record. `state.py`'s player view hands this the
    whole schedule, both levels, and always has. Pass `level="jv"` for the JV side —
    the SAME reader, so a JV court is counted by exactly the rules a varsity one is."""
    rec: dict = {}
    for d in sched:
        if (d.get("level") or "v") != level:
            continue
        side = "home" if d.get("home") else "away"
        for ln in d.get("lines") or ():
            we_won = bool(ln.get("home_won")) if d.get("home") else not ln.get("home_won")
            kind = "s" if (ln.get("slot") or "").startswith("S") else "d"
            for nm in ln.get(side) or ():
                r = rec.setdefault(nm, {"s": [0, 0], "d": [0, 0]})
                r[kind][0 if we_won else 1] += 1
    return rec


def _jh_slot_records(sched: list[dict], level: str = "v") -> dict:
    """Every player's W-L broken out by the actual FLIGHT they played (S1-S5,
    D1-D4 — the union of both league formats, `EARLY_FORMAT_PHASE`'s 5S/2D and the
    regular season's 3S/4D), off the same match-level archive `_jh_line_records`
    reads. This is the college career-record box's per-line breakdown, ported to
    high school — mirrors `player_career_records`'s `_box`.

    ‼️ ONE LEVEL AT A TIME, filtered here — same reason as `_jh_line_records`."""
    rec: dict = {}
    for d in sched:
        if (d.get("level") or "v") != level:
            continue
        side = "home" if d.get("home") else "away"
        for ln in d.get("lines") or ():
            slot = ln.get("slot") or ""
            if not slot:
                continue
            we_won = bool(ln.get("home_won")) if d.get("home") else not ln.get("home_won")
            for nm in ln.get(side) or ():
                r = rec.setdefault(nm, {})
                wl = r.setdefault(slot, [0, 0])
                wl[0 if we_won else 1] += 1
    return rec


def _jh_flight_box(seasons: list[dict], key: str = "slots",
                   min_s: int = 5, min_d: int = 4) -> dict:
    """The player-card flight box: one row per season plus a TOTALS row — same shape as
    `player_career_records`'s `_box`, so the template can share the `.rc-recbox` markup.

    ‼️ THE WIDTH IS DERIVED, NOT HARDCODED. This mirrored `player_career_records`, which
    has flexed since divisions stopped sharing a lineup size — *"widened to any line they
    actually played … career history can span formats"* — and this was a DEGRADED COPY of
    it that pinned `range(1, 6)` / `range(1, 5)`. That was survivable while both league
    formats fitted inside S1-S5/D1-D4, and stopped being the moment the JV box score
    landed: `JV_FORMATS` is uncapped, so a deep JV pairing plays S6, D6 and beyond, and a
    fixed box would have silently dropped those courts while every row still added up.
    Owner: *"the college game has everything i'm asking for … which is why it's all in
    the same repo."*

    `min_s`/`min_d` are the FLOOR, not the width — the varsity box still shows its full
    S1-S5/D1-D4 even in a season nobody reached S5, so the card reads the same from year
    to year. The JV box passes 0 and shows exactly the courts that were played."""
    def _box(kind: str, slots: list[str]):
        rows, totals = [], {s: [0, 0] for s in slots}
        tov = [0, 0]
        for s in seasons:
            cells, ov = {}, [0, 0]
            for slot in slots:
                wl = (s[key] or {}).get(slot)
                cells[slot] = (f"{wl[0]}-{wl[1]}" if wl else "–")
                if wl:
                    ov[0] += wl[0]; ov[1] += wl[1]
                    totals[slot][0] += wl[0]; totals[slot][1] += wl[1]
            tov[0] += ov[0]; tov[1] += ov[1]
            rows.append({"year": s["season_year"], "cells": cells,
                        "overall": f"{ov[0]}-{ov[1]}"})
        tcells = {s: (f"{totals[s][0]}-{totals[s][1]}" if (totals[s][0] or totals[s][1]) else "–")
                  for s in slots}
        # `any` is ROW-based on purpose: a season with no play at this level shows 0-0,
        # which is the answer in the grid's own units. Swapping it for a "No matches
        # yet" line puts prose where the panel is numbers.
        return {"slots": slots, "rows": rows, "tcells": tcells,
                "toverall": f"{tov[0]}-{tov[1]}", "any": bool(rows)}
    def _width(prefix: str, floor: int) -> int:
        seen = [int(sl[1:]) for s in seasons for sl in (s[key] or {})
                if sl.startswith(prefix) and sl[1:].isdigit()]
        return max([floor] + seen)
    singles = [f"S{i}" for i in range(1, _width("S", min_s) + 1)]
    doubles = [f"D{i}" for i in range(1, _width("D", min_d) + 1)]
    return {"singles": _box("singles", singles), "doubles": _box("doubles", doubles)}


def _jh_seeds(bracket: dict) -> dict:
    return {nm: i + 1 for i, nm in enumerate((bracket or {}).get("field") or ())}


def _jh_score(gm: dict) -> str:
    """A state game's score, WINNER-FIRST — the contract `_bracket.html` renders under.

    `brk_row` picks its half of the string by which side WON, so a home-first score is
    swapped on every card the away team won. It looks right on the cards the home team
    won, which is exactly why it survived a design pass and a merge: half the bracket
    was correct, and the wrong half read as a plausible upset."""
    hp, ap = int(gm.get("home_points", 0)), int(gm.get("away_points", 0))
    return f"{max(hp, ap)}-{min(hp, ap)}"


def _jh_tb(gm: dict) -> bool:
    """Was this bracket game DECIDED ON TIEBREAKERS? Derived on read: a level
    score with a named winner can only be Group 2's 3S/3D deciders (JHSAA rule
    2026-09) — every other varsity shape is odd and a bracket never draws. No
    archive marker needed, so every bracket builder stays untouched."""
    return (gm.get("home_points") == gm.get("away_points")
            and bool(gm.get("winner")) and gm.get("home_points") is not None)


def _jh_brk_team(name: str, won: bool, seeds: dict, schools: dict) -> dict:
    """One side of a bracket card, in the shape `_bracket.html` already renders."""
    return {"school": name, "abbr": "", "color": "var(--gray-400)", "won": won,
            "seed": seeds.get(name, ""), "conf": (schools.get(name).district
                                                  if schools.get(name) else ""),
            "aq": False, "tbd": False, "mark": _jh_deco(schools, name, 18)["mark"]}


def _jh_bye_card(name: str, seeds: dict, schools: dict) -> dict:
    """A team advancing WITHOUT playing, as a card of its own.

    `_bracket_canvas` connects a column to the one before it positionally: same width
    means one feeder each, anything else means the standard halving (`2k`, `2k+1`). A
    JHSAA draw pads to the next power of two and the byes collapse unevenly, so a
    24-team field plays rounds of 12 → 6 → 3 → 1 → 1 — and at 3 → 1 the halving rule
    links only the first two winners. The THIRD winner byes straight into the final, so
    its route through the tree was simply missing.

    Making the bye an explicit card restores it without touching the shared geometry:
    the column becomes 3 → 2 → 1, which is exactly what the halving rule already draws
    correctly. The empty side renders as BYE rather than TBD — the slot is not
    undecided, there is genuinely no opponent."""
    return {"home": _jh_brk_team(name, True, seeds, schools),
            "away": {"school": "", "abbr": "", "color": "", "won": False, "seed": None,
                     "conf": "", "aq": False, "tbd": True, "label": "BYE"},
            "played": False, "id": None, "tbd": False, "region": None, "bpos": 0,
            "home_won": True, "winner": name, "score": "", "bye": True}


def jhsaa_toc_view(seed: int, gender: str, year: int | None = None,
                   group: str | None = None) -> dict:
    """The Tournament of Champions bracket — its own event, not a classification's.

    One champion per classification, seeded on the TOSS Power Index rather than on
    classification, so a 4A champion that rated above the 6A one is the higher seed.
    That is the whole reason the event is worth playing, and it is why the seeds are
    read off the archive rather than reconstructed from the group order.

    Renders on the SAME tree as every other bracket in the app — which means handing
    the template a `_bracket_canvas` result, not the raw columns. `brk_canvas` reads
    `cv.width` / `cv.columns` / `cv.cards` / `cv.links`; give it a plain list and Jinja
    resolves every one of them to Undefined, so the page draws a zero-size canvas with
    no cards and no elbows and says nothing about it. That is what shipped: a toolbar,
    a champion and a field list above an empty box."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    # `group` is carried for the SCOPE BAR only — the event itself is class-blind
    # (it fields every classification's champion). Without it the class rail reset to
    # the first class on the way in, so leaving the TOC dropped whatever class you
    # had been browsing.
    scope = _jh_scope(g, group if group in jh.GROUPS else jh.GROUPS[0],
                      list(jh.GROUPS), yr, years, None, None)
    if not arc or not (arc.get("toc") or {}).get("rounds"):
        return {"ready": False, "gender": g, "year": yr, "years": years, "scope": scope}
    toc = arc["toc"]
    schools = _jh_schools(g)
    champ_of = {br.get("champion"): grp
                for grp, br in (arc.get("brackets") or {}).items() if br.get("champion")}
    seeds = toc.get("seeds") or {n: i + 1 for i, n in enumerate(toc.get("field") or ())}
    ru_of = {jh.state_runner_up(br): grp
             for grp, br in (arc.get("brackets") or {}).items() if jh.state_runner_up(br)}
    # A qualifier winner is in the field without being a champion: label it by the
    # class it was runner-up in, so the field list and the cards still say where it
    # came from.
    for n in toc.get("field") or ():
        champ_of.setdefault(n, ru_of.get(n, ""))
    return {
        "ready": True, "gender": g, "year": yr, "years": years, "scope": scope,
        "season_year": arc.get("season_year"),
        "field": [{**_jh_deco(schools, n, 26), "seed": seeds.get(n, i + 1),
                   "group": champ_of.get(n, "")}
                  for i, n in enumerate(toc.get("field") or ())],
        "field_n": len(toc.get("field") or ()),
        # Every round, decorated the way the state bracket's are, so the page can show
        # the draw round by round like every other bracket in the app instead of only
        # naming the winner.
        "rounds": [{**rd, "games": [
            {**gm, "home_deco": _jh_deco(schools, gm["home"], 20),
             "away_deco": _jh_deco(schools, gm["away"], 20),
             "home_seed": seeds.get(gm["home"], 0), "away_seed": seeds.get(gm["away"], 0),
             "home_group": champ_of.get(gm["home"], ""),
             "away_group": champ_of.get(gm["away"], ""),
             "win_points": max(gm["home_points"], gm["away_points"]),
             "lose_points": min(gm["home_points"], gm["away_points"])}
            for gm in rd["games"]]} for rd in world.jhsaa_state_rounds(toc)],
        # A six-team tree is a third the width of a 32-team state draw, so it gets the
        # roomier cards the Preseason NIT's small sites use rather than the NCAA
        # defaults — the geometry is a parameter precisely so this never becomes CSS.
        "canvas": _bracket_canvas(_jh_bracket_cols(toc, schools),
                                  card_w=232, card_h=60, gutter=56, leaf_gap=18),
        **_jh_final_four(toc, schools),
        "champion_group": champ_of.get(toc.get("champion"), ""),
        # THE FINALIST QUALIFIER (JHSAA rule 2026-09): the two duals that filled
        # the last two seats, rendered as their own panel above the draw — four
        # runners-up into two seats is not a column of the tree. Class comes off
        # the archived brackets' runner-up, the way the champions' does.
        "qualifier": [
            {**gm, "home_deco": _jh_deco(schools, gm["home"], 20),
             "away_deco": _jh_deco(schools, gm["away"], 20),
             "home_group": ru_of.get(gm["home"], ""), "away_group": ru_of.get(gm["away"], ""),
             "win_points": max(gm["home_points"], gm["away_points"]),
             "lose_points": min(gm["home_points"], gm["away_points"])}
            for rd in ((toc.get("qualifier") or {}).get("rounds") or []) for gm in rd],
    }


def _jh_split_state(br: dict) -> tuple[dict, dict | None]:
    """An archived State bracket split at the qualifying boundary, for rendering.

    An EXPANDED field's preliminary rounds (`round_names` — the Qualifiers Round
    and the First Round) are a qualifying event feeding a FRESH seeded draw, so
    there is NO bracket path from a Qualies slot to a main-draw slot — exactly as
    a tour event's qualifying feeds its main draw. One positional tree over all
    the rounds would therefore invent links (`_bracket_canvas` connects columns
    by the 2k/2k+1 halving), so the page draws TWO canvases. The split dicts are
    render-shapes only — the archive keeps the one bracket:
      * main: the post-prelim rounds, `field` = the teams alive going into them
        (the double-bye champions + the qualifying survivors), so
        `jhsaa_state_rounds` counts down and derives byes from the right number;
      * qualifying: the prelim rounds over the teams that actually played them.
    Both carry `seed_map` — the TOURNAMENT's own seeds off the full field — so a
    #23 seed that qualifies keeps its 23 chip in the main draw. A 24-team class
    or an old archive returns `(br, None)` untouched."""
    names = br.get("round_names") or ()
    rounds = br.get("rounds") or ()
    if not names or len(rounds) <= len(names):
        return br, None
    k = len(names)
    seed_map = _jh_seeds(br)
    pre, main = list(rounds[:k]), list(rounds[k:])
    # ‼️ EVERY PRELIMINARY ROUND, NOT JUST THE FIRST. A team that byed the opening
    # Qualies round appears only in the SECOND one, so reading `pre[0]` alone filed
    # it with the double-bye champions — the main draw's `field` then over-counted
    # and every round after it was named off a team count that never existed
    # ("Round of 20", then Octofinals twice). It shows up whenever the field is short
    # of its table size, which is exactly when a bracket is already worth checking.
    qual_field = [t for rd in pre for gm in rd for t in (gm["home"], gm["away"])]
    survivors = [gm["winner"] for gm in pre[-1]]
    champs = [t for t in (br.get("field") or ()) if t not in set(qual_field)]
    qual = {"field": qual_field, "rounds": pre, "round_names": list(names),
            "seed_map": seed_map}
    return ({**br, "rounds": main, "round_names": [],
             "field": champs + survivors, "seed_map": seed_map}, qual)


def _jh_bracket_cols(bracket: dict, schools: dict, keep: int = 0) -> list:
    """The state tournament as bracket COLUMNS for the shared canvas.

    Byes are materialised as pass-through cards (`_jh_bye_card`) so every team's route
    through the tree is drawn. Which teams byed is DERIVED from the archive rather than
    assumed: a team alive going into a round that does not appear in any of that
    round's games advanced without playing.

    The cards are then ORDERED BY THEIR REAL FEEDERS, which is what makes the shared
    canvas correct. `_bracket_canvas` links positionally — cards `2k` and `2k+1` feed
    card `k` — and the archive gives no such order: the draw seeds byes onto the top
    seeds' anchors, so they sit INTERLEAVED through the opening round, not conveniently
    at its end. Walking back from the final and placing each card next to its sibling
    (the previous column's card whose winner is standing in this one) makes the
    positional rule true by construction, for any draw shape.

    `keep` trims to the last N rounds — the hub shows the business end of the draw and
    links to the full tree, rather than putting a 32-card ladder above the standings."""
    import app.world as world
    # A split render-shape (`_jh_split_state`) carries the tournament's own seeds;
    # the archived bracket derives them from its field order as always.
    seeds = (bracket or {}).get("seed_map") or _jh_seeds(bracket)
    rounds = world.jhsaa_state_rounds(bracket)
    alive = list((bracket or {}).get("field") or ())
    cols = []
    for rd in rounds:
        ms = []
        playing = set()
        for gm in rd["games"]:
            hw = gm.get("winner") == gm.get("home")
            playing.update((gm.get("home"), gm.get("away")))
            ms.append({"home": _jh_brk_team(gm.get("home", ""), hw, seeds, schools),
                       "away": _jh_brk_team(gm.get("away", ""), not hw, seeds, schools),
                       "played": True, "id": None, "tbd": False, "region": None,
                       "bpos": 0, "home_won": hw, "winner": gm.get("winner"),
                       # WINNER-FIRST: `brk_row` picks its half of this string by which
                       # side won, not by which side is home (see _bracket.html).
                       "score": _jh_score(gm), "tb": _jh_tb(gm)})
        byes = [t for t in alive if t not in playing]
        ms.extend(_jh_bye_card(t, seeds, schools) for t in byes)
        alive = [gm.get("winner") for gm in rd["games"]] + byes
        cols.append({"name": rd["name"], "matchups": ms})
    _order_by_feeders(cols)
    return cols[-keep:] if keep else cols


def _order_by_feeders(cols: list) -> list:
    """Reorder each column so card `2k` and card `2k+1` are the two that feed card `k`.

    `_bracket_canvas` reads the parent-child relationship off POSITION, so the caller
    owes it a positionally-correct list. Walking right to left, each card in column `i`
    claims the cards in column `i-1` whose winners are standing in it; anything
    unclaimed keeps its relative order at the end (a defensive tail — with a complete
    archive there is nothing left over)."""
    for i in range(len(cols) - 1, 0, -1):
        prev = cols[i - 1]["matchups"]
        by_winner = {}
        for m in prev:
            if m.get("winner"):
                by_winner.setdefault(m["winner"], m)
        ordered, claimed = [], set()
        for m in cols[i]["matchups"]:
            for side in ("home", "away"):
                f = by_winner.get(m[side].get("school"))
                if f is not None and id(f) not in claimed:
                    ordered.append(f)
                    claimed.add(id(f))
        ordered += [m for m in prev if id(m) not in claimed]
        cols[i - 1]["matchups"] = ordered
    return cols


def _jh_final_four(bracket: dict, schools: dict) -> dict:
    """Champion, runner-up and the beaten semifinalists of an archived draw — the
    result, as a result reads, rather than as the last two rows of a list of games."""
    import app.world as world
    rounds = world.jhsaa_state_rounds(bracket)
    out = {"champion": None, "runner_up": None, "semifinalists": [], "final": None}
    if not rounds:
        return out
    final = rounds[-1]["games"][-1] if rounds[-1]["games"] else None
    if final:
        win, lose = final["winner"], (final["away"] if final["winner"] == final["home"]
                                      else final["home"])
        out["champion"] = _jh_deco(schools, win, 64)
        out["runner_up"] = _jh_deco(schools, lose, 30)
        # `win_points`/`lose_points` because the summary reads "N-M · final · def.
        # <runner-up>": a home-first pair prints the LOSER's number first whenever the
        # away side won the final, which is the same bug as the bracket card in the one
        # place it is stated in words. `score` stays for the shared card macro.
        wp, lp = max(final["home_points"], final["away_points"]), \
            min(final["home_points"], final["away_points"])
        out["final"] = {**final, "score": _jh_score(final), "tb": _jh_tb(final),
                        "win_points": int(wp), "lose_points": int(lp)}
    if len(rounds) > 1:
        for gm in rounds[-2]["games"]:
            beaten = gm["away"] if gm["winner"] == gm["home"] else gm["home"]
            out["semifinalists"].append(_jh_deco(schools, beaten, 24))
    return out


def _jh_scope(gender: str, group: str, groups: list, year: int, years: list,
              season_year: int | None, arc: dict | None = None) -> dict:
    """The persistent scope the whole section is browsed in: gender, classification,
    season. Every JHSAA page carries the same one so a class stays selected as you move
    state → classification → district → school → player and back.

    `season_years` labels each world-year with its calendar year — the season a world
    index stands for is `jhsaa_season_year`, and a page must never print the bare index
    (a program history reading "Year 0, Year 1, Year 2" is what made the old one
    unreadable)."""
    import app.world as world
    return {"gender": gender, "group": group, "groups": groups, "year": year,
            "years": years,
            # `pin` is the year a link must CARRY to keep the reader where they are.
            # Browsing the latest season it is None, so URLs stay clean and follow the
            # world forward as it advances; browsing an ARCHIVED season it is that year,
            # so drilling into a program shows the roster, schedule, record and finish
            # of the season on screen instead of silently falling back to the newest.
            "pin": year if (years and year != years[0]) else None,
            "season_year": season_year or (world.BASE_YEAR + (year or 0) + 1),
            "season_years": {y: world.display_base_year() + y + 1 for y in years}}


#: A State FINISH, abbreviated for a dense table (owner's set, 2026-08):
#: CHAMP · F · SF · QF · OF · R1 · QUAL. The full label always rides along as a title.
_FINISH_SHORT = {"Champion": "CHAMP", "Finalist": "F",
                 "Semifinalist": "SF", "Quarterfinalist": "QF",
                 "Octofinalist": "OF",
                 # The Parastate groups' opening round (owner spec 2026-09) — its
                 # losers went out in the Parastate, not a "qualifying" round.
                 # The title board still buckets it by PLACE (`_jh_state_col`),
                 # which files 33-48 under QUAL; this is display only.
                 "Parastate": "Paras"}


def _finish_short(label: str) -> str:
    """`label` for a narrow column. Always render the full text as a title beside it.

    The two "Round of N" labels are different ROUNDS: every field converges on the
    same 24-team main draw at the Octofinals, so a team still alive above 24 went out
    in the QUALIFIERS and one out at 24 went out in the First Round. That holds at any
    field size, which is why this needs no field parameter."""
    if not label:
        return ""
    if label in _FINISH_SHORT:
        return _FINISH_SHORT[label]
    if label.startswith("Round of "):
        n = label[9:].strip()
        return "QUAL" if (n.isdigit() and int(n) > 24) else "R1"
    return label


def jhsaa_scope_view(seed: int, gender: str, group: str | None = None,
                     year: int | None = None) -> dict:
    """Just the section scope — for a JHSAA page that edits SETTINGS rather than
    reading a season, so it needs the header's gender/class/season rail and nothing
    archived. Costs one cheap year lookup instead of a whole hub view."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    grp = group if group in jh.GROUPS else jh.GROUPS[0]
    return {"gender": g, "group": grp, "groups": list(jh.GROUPS), "year": yr,
            "years": years,
            "scope": _jh_scope(g, grp, list(jh.GROUPS), yr, years, None, None)}


def jhsaa_front_view(seed: int, gender: str, year: int | None = None) -> dict:
    """The association FRONT PAGE (owner spec 2026-09): the story desk's output for
    one season, both genders, plus the section scope for the header. The class in
    the scope is only the rail's memory — the page itself is class-blind."""
    import app.jhsaa as jh
    import app.jhsaa_desk as desk
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    # Seasons are the union over both genders — the front page shows both, and
    # a lab world may archive them a rung apart.
    years = sorted(set(world.jhsaa_years(w["id"], "girls")) |
                   set(world.jhsaa_years(w["id"], "boys")), reverse=True)
    yr = (years[0] if years else w["year"]) if year is None else year
    page = desk.front_page(w["id"], yr) if years else None
    scope = _jh_scope(g, jh.GROUPS[0], list(jh.GROUPS), yr, years,
                      (page or {}).get("season_year"), None)
    if not page:
        return {"ready": False, "gender": g, "year": yr, "years": years,
                "groups": list(jh.GROUPS), "scope": scope}
    schools = {gg: _jh_schools(gg) for gg in page["genders"]}

    def deco(story):
        """A story's mark: the school it is about, when it is about one."""
        args = (story.get("link") or {}).get("args") or {}
        sch = args.get("school")
        gg = args.get("g") or story["gender"]
        if sch and gg in schools:
            return _jh_deco(schools[gg], sch, 40)["mark"]
        return ""

    for s in [page["lead"]] + page["feed"] + page["programs"] + page["freshmen"]:
        if s:
            s["mark"] = deco(s)
    for r in page["players"]:
        r["mark"] = _jh_deco(schools.get(r["gender"], {}), r["school"], 28)["mark"]
    # One row per class, girls and boys side by side: the same 26 honours in
    # half the height, and the two genders read across instead of down.
    by: dict = {}
    for r in page["players"]:
        by.setdefault(r["group"], {})[r["gender"]] = r
    poy_rows = [{"group": gp, **by[gp]} for gp in jh.GROUPS if gp in by]
    return {"ready": True, "gender": g, "year": yr, "years": years,
            "groups": list(jh.GROUPS), "scope": scope, "poy_rows": poy_rows, **page}


def jhsaa_paper_view(seed: int, gender: str, year: int | None = None,
                     area: str | None = None, edition: int | None = None) -> dict:
    """THE PAPER (`app.jhsaa_paper`): one edition of the area daily's coverage of
    one gender-season, read in date order. The area sticks per save once chosen
    (`worldconfig` key `jhsaa_paper_area`)."""
    import app.jhsaa as jh
    import app.jhsaa_paper as paper
    import app.world as world
    from app import worldconfig
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = sorted(world.jhsaa_years(w["id"], g), reverse=True)
    yr = (years[0] if years else w["year"]) if year is None else year
    season = paper.load_archive(w["id"], yr, g) if years else None
    scope = _jh_scope(g, jh.GROUPS[0], list(jh.GROUPS), yr, years,
                      (season or {}).get("season_year"), None)
    if not season:
        return {"ready": False, "scope": scope}
    known = {t["area"] for t in paper.territories(season)}
    if area and area in known:
        worldconfig.set("jhsaa_paper_area", area)
    else:
        area = worldconfig.get("jhsaa_paper_area")
        if area not in known:
            area = paper.default_area(season)
    stories = paper.load_stories(w["id"], yr, g, area)
    view = paper.edition_view(season, area, edition, stories)
    view.update({"scope": scope, "year": yr, "world_id": w["id"],
                 "can_write": paper.can_write_in_app(),
                 "job": paper.job_status(w["id"], yr, g, area)})
    return view


def jhsaa_view(seed: int, gender: str, group: str | None = None,
               year: int | None = None) -> dict:
    """The JHSAA hub — the state high-school home, organised around the season being
    played rather than around the trophies it handed out.

    The dominant object is the selected classification's STATE TOURNAMENT; the awards
    are compact panels beside it; standings, districts and the program ranking sit
    below. Empty (`{"ready": False}`) until the rung has run for that year."""
    import app.jhsaa as jh
    import app.world as world          # local, matching the rest of this module
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    # ROAD_GROUPS: a 10B/11B hub shows its State draw, its pooled ranking and its
    # champion; the district index is simply empty (no leagues) and the awards
    # panels are blank (All-State is a league-class honour).
    grp = group if group in jh.ROAD_GROUPS else jh.ROAD_GROUPS[0]
    if not arc:
        return {"ready": False, "gender": g, "year": yr, "groups": list(jh.ROAD_GROUPS),
                "group": grp, "years": years,
                "scope": _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years, None, None)}
    schools = _jh_schools(g)
    br = (arc.get("brackets") or {}).get(grp) or {}
    ranking = world.jhsaa_group_ranking(arc, grp)
    seeds = _jh_seeds(br)

    # The hub carries a district INDEX, not nine stacked standings tables. Full
    # standings for ~110 schools is the longest thing on the page and none of it is
    # what the hub is for; it lives one click away on the district's own page, where
    # it sits behind a tab beside the head-to-head grid.
    districts = []
    for d, rows in sorted(((arc.get("standings") or {}).get(grp) or {}).items()):
        table = [{**_jh_deco(schools, r["school"], 26), "record": r.get("record", ""),
                  "drecord": r.get("drecord", ""), "place": r.get("place", 0),
                  "pf": r.get("pf") or 0.0, "pa": r.get("pa") or 0.0,
                  "seed": seeds.get(r["school"], 0)} for r in rows]
        if not table:
            continue
        districts.append({"district": d, "members": len(table),
                          "champion": table[0],
                          "qualifiers": [r for r in table if r["seed"]],
                          "runner_up": table[1] if len(table) > 1 else None})

    rank_by = {r["school"]: r["rank"] for r in ranking}
    return {
        "ready": True, "gender": g, "year": yr, "years": years,
        "season_year": arc.get("season_year", world.jhsaa_season_year(w)),
        "group": grp, "groups": list(jh.ROAD_GROUPS),
        "scope": _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years,
                           arc.get("season_year"), arc),
        # --- the state tournament, the page's dominant object ---
        "state": {**_jh_final_four(br, schools),
                  "field": br.get("field", []), "field_n": len(br.get("field") or ()),
                  "rounds": [{**rd, "games": [
                      {**gm, "home_deco": _jh_deco(schools, gm["home"], 20),
                       "away_deco": _jh_deco(schools, gm["away"], 20),
                       "home_seed": seeds.get(gm["home"], 0),
                       "away_seed": seeds.get(gm["away"], 0)}
                      for gm in rd["games"]]}
                      for rd in world.jhsaa_state_rounds(br)],
                  "canvas": _bracket_canvas(_jh_bracket_cols(br, schools, keep=3),
                                            card_w=196, card_h=54, gutter=40,
                                            leaf_gap=12)},
        # --- awards, as short scannable panels beside it ---
        "poy": (arc.get("awards", {}).get(grp) or {}).get("poy"),
        "all_state": (arc.get("awards", {}).get(grp) or {}).get("all_state", []),
        "all_district": (arc.get("all_district", {}) or {}).get(grp, {}),
        "top": [{**_jh_deco(schools, r["school"], 24), **r} for r in ranking[:12]],
        "districts": districts,
        "rank_by": rank_by,
        "champions": {gp: _jh_deco(schools, nm, 22)
                      for gp, nm in (arc.get("champions") or {}).items() if nm},
    }


def jhsaa_rankings_view(seed: int, gender: str, group: str | None = None,
                        year: int | None = None, sort: str | None = None,
                        dir: str = "desc") -> dict:
    """The whole classification, ranked — the association's own order, top to bottom.

    `jhsaa_group_ranking` already returns EVERY program in the class; the hub simply
    showed the first twelve of it beside the bracket, which is the right length for a
    rail panel and the wrong one for the question "where does my 3-19 program actually
    sit?". Same computation, no cut, on a page of its own — the college league's
    rankings surface, and the one oregontennis.org publishes.

    The index is read back off the archive, never recomputed, so this ranking and the
    seeds drawn from it cannot disagree (`world.jhsaa_group_ranking`)."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    # ROAD_GROUPS, not GROUPS: 10B/11B have no leagues, but their members carry a
    # gender-wide TOSS on their league rows, and `jhsaa_group_ranking` pools those
    # into a Non-Public ranking (owner question 2026-09: "you do have the rankings
    # still be calculated for these classes correct?").
    grp = group if group in jh.ROAD_GROUPS else jh.ROAD_GROUPS[0]
    scope = _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years,
                      (arc or {}).get("season_year"), arc)
    if not arc:
        return {"ready": False, "gender": g, "year": yr, "years": years,
                "group": grp, "groups": list(jh.ROAD_GROUPS), "scope": scope}
    schools = _jh_schools(g)
    br = (arc.get("brackets") or {}).get(grp) or {}
    seeds = _jh_seeds(br)
    toc_field = set((arc.get("toc") or {}).get("field") or ())
    rows = world.jhsaa_group_ranking(arc, grp)
    new_rows = []
    for r in rows:
        result = world.jhsaa_state_result(br, r["school"])
        new_rows.append({**_jh_deco(schools, r["school"], 24), **r,
                         # Suffix dropped for the table, full name on hover and in
                         # the link: the column is narrow and the names run long.
                         "district_short": jh.district_short(r.get("district", "")),
                         "seed": seeds.get(r["school"], 0),
                         "state_finish": result["finish"],
                         # Abbreviated for the table; the full label rides along as a
                         # title so nothing is lost.
                         "state_finish_short": _finish_short(result["finish"]),
                         # Sort key only — negated `place` (1 = champion) so this
                         # column's click-sort shares the generic "desc = best first"
                         # convention every other numeric column uses, without
                         # displaying a negative number anywhere (the template still
                         # renders `state_finish`, the label).
                         "state_finish_rank": -result["place"] if result["place"] else None,
                         "toc": r["school"] in toc_field})
    rows = new_rows
    # ‼️ DISPLAY ORDER ONLY. `r["rank"]` is the archived TOSS position — it is what
    # seeded the postseason, and it never moves, whatever the table is sorted by. A
    # click-sort just reorders the ROWS the page draws; sorting by "Doubles Shift" and
    # seeing #1 sit fourth in the list is correct, not a bug — that program is still
    # TOSS's #1, it just isn't the biggest doubles-shift story this year. Missing
    # values (no showcase duals, a season archived before ATR/format data existed)
    # sort LAST regardless of direction, so an empty column never reads as a zero.
    SORTABLE = {"rank": "rank", "school": "school", "district": "district",
               "record": "pct", "place": "place", "pf": "pf", "pa": "pa",
               "pi": "pi", "atr": "atr", "seed": "seed",
               "state_finish": "state_finish_rank",
               "sc_n": "sc_n", "fmt_pts": "fmt_pts", "dbl_pts": "dbl_pts"}
    key = SORTABLE.get(sort)
    if key:
        # "empty" isn't always `None` — an unqualified team's seed is 0 and a team
        # that missed State has no `state_finish_rank` (place 0), neither of which
        # should sort as though it beat every real value on an ascending click.
        def _empty(r):
            v = r.get(key)
            return v is None or (key == "seed" and not v)
        present = [r for r in rows if not _empty(r)]
        missing = [r for r in rows if _empty(r)]
        present.sort(key=lambda r: r[key], reverse=(dir != "asc"))
        rows = present + missing
    return {
        "ready": True, "gender": g, "year": yr, "years": years,
        "group": grp, "groups": list(jh.ROAD_GROUPS), "scope": scope,
        "season_year": arc.get("season_year", world.jhsaa_season_year(w)),
        # `rated` says whether the order is the archived TOSS index or the pre-TOSS
        # win-rate fallback, so the page can label the column it is actually sorting on
        # instead of printing a blank where a number belongs.
        "rated": all(r.get("pi") is not None for r in rows) if rows else False,
        "qualified": sum(1 for r in rows if seeds.get(r["school"])),
        "sort": sort or "", "dir": dir,
        "rows": rows,
    }


def jhsaa_honors_view(seed: int, gender: str, group: str | None = None,
                      year: int | None = None) -> dict:
    """The classification's postseason AWARDS, on a page of their own.

    Player of the Year, the numbered All-State teams and Honorable Mention, then
    every district's All-District team and District Player of the Year — the
    whole slate `jhsaa_awards.season_awards` selected, read straight back off the
    archive so a past season shows exactly what it awarded at the time.

    It used to be scattered: POY and a six-name All-State list sat in a rail
    panel on the hub, and All-District only ever appeared one school at a time on
    program pages. There was nowhere to see who the association actually
    honoured, and nothing to page back through year over year."""
    import app.jhsaa as jh
    import app.jhsaa_awards as jaw
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g) or {}
    # Every road class: a Non-Public class's slate is All-State like every other
    # class's (owner rule 2026-10), read off the same archive key.
    grp = group if group in jh.ROAD_GROUPS else jh.GROUPS[0]
    scope = _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years,
                      arc.get("season_year"), arc)
    schools = _jh_schools(g)
    aw = (arc.get("awards") or {}).get(grp) or {}
    ad = (arc.get("all_district") or {}).get(grp) or {}

    def deco(r):
        # ‼️ Take the CREST ONLY, never the whole deco. `_jh_deco` describes a
        # SCHOOL and its dict is keyed `name` — splatting it over an award row
        # overwrote every selection's player name with the school's, so the
        # All-State teams rendered as a list of schools. Every other caller
        # splats a deco over a row that IS a school, where `name` colliding is
        # correct; this is the one place the row is a PERSON.
        return {**r, "mark": _jh_deco(schools, r.get("school", ""), 20)["mark"]}

    # Pre-SOP seasons archived a flat six-name `all_state` and no tiers; show it
    # as a single unnamed team rather than an empty page.
    tiers = aw.get("teams") or ([{"name": "All-State", "players": aw["all_state"]}]
                                if aw.get("all_state") else [])
    # COACH OF THE YEAR (owner spec 2026-09) — read back off `jhsaa_coach_award`;
    # the route backfills a season archived before the award existed.
    import app.jhsaa_coy as coy
    ca = coy.season_awards(w["id"], yr, g)
    coy_state = [{**r, "mark": _jh_deco(schools, r["school"], 20)["mark"]}
                 for r in ca["state"].get(grp, [])]
    coy_district = sorted(
        ({"district": d, "rows": [{**r, "mark": _jh_deco(schools, r["school"], 20)["mark"]}
                                  for r in rows]}
         for (gp, d), rows in ca["district"].items() if gp == grp),
        key=lambda x: x["district"])
    return {
        "coy_state": coy_state, "coy_district": coy_district,
        "coy_pending": coy.needs_awards(w["id"], yr, g),
        "world_id": w["id"],
        "ready": bool(arc), "gender": g, "year": yr, "years": years,
        "group": grp, "groups": list(jh.ROAD_GROUPS), "scope": scope,
        "season_year": arc.get("season_year", world.jhsaa_season_year(w)),
        # Sizes come off the awards module so the page cannot state a shape the
        # selector does not use.
        "team_singles": jaw.TEAM_SINGLES, "team_doubles": jaw.TEAM_DOUBLES,
        "ar_tier2_min": jaw.AR_TIER2_MIN_PROGRAMS,
        "ar_hm_min": jaw.AR_HM_MIN_PROGRAMS,
        # The FLIGHT CHECK is archived with the awards, never recomputed — it is
        # the record of what the selector produced, so re-deriving it from a
        # later code version would be a second source of truth for a decision
        # the season already made.
        # The state/district halves are the class's own; the REGION half hangs off
        # the season, because All-Region is class-blind.
        "flight_check": {**(aw.get("flight_check") or {}),
                         **({"region": arc["all_region_flight_check"]}
                            if arc.get("all_region_flight_check") else {})},
        "poy": deco(aw["poy"]) if aw.get("poy") else None,
        "slate_label": jaw.slate_label(grp),
        "teams": [{"name": t["name"], "players": [deco(r) for r in t["players"]]}
                  for t in tiers],
        "honorable_mention": [deco(r) for r in aw.get("honorable_mention") or ()],
        # ‼️ ONE TEAM PER REGION, ACROSS EVERY CLASSIFICATION (owner rule
        # 2027-08) — there is no 7A All-Region team, there is a Gold Valley
        # All-Region team. So it is read off the SEASON and is the same whichever
        # classification is on screen; `aw` is the fallback for seasons archived
        # while it still lived inside a class's slate.
        # A region's value is a LIST OF TIERS — one unnumbered team in a small
        # region, First and Second where the region is big enough to warrant it
        # (`jaw.AR_TIER2_MIN_PROGRAMS`).
        # A region carries its TIERS (one unnumbered team in a small region, a
        # First and a Second where it is big enough — `jaw.AR_TIER2_MIN_PROGRAMS`)
        # and, in the one region big enough to warrant it, an Honorable Mention.
        "regions": sorted(
            ({"region": rn, "programs": reg.get("programs") or 0,
              "tiers": [{"name": t.get("name") or "",
                         "players": [deco(r) for r in t["players"]]}
                        for t in reg["tiers"]],
              "honorable_mention": [deco(r) for r in reg.get("honorable_mention") or ()],
              "n": sum(1 for _ in jaw.region_rows({rn: reg}))}
             for rn, reg in (arc.get("all_region")
                             or aw.get("all_region") or {}).items()),
            key=lambda x: x["region"]),
        "districts": sorted(
            ({"district": d,
              "poy": deco((aw.get("district_poy") or {}).get(d))
                     if (aw.get("district_poy") or {}).get(d) else None,
              "players": [deco(r) for r in rows]}
             for d, rows in ad.items()), key=lambda x: x["district"]),
    }


def _jh_indiv_grade_note(players: list, city: str) -> str:
    """The champion/runner-up's grade and hometown, as a PARENTHETICAL under the
    name (owner, 2026-08: folded into the name itself it "looks like part of
    their name and it's ugly") — "(Grade 12, Valderra, JF)". A doubles pair
    states both grades, de-duped, since both play for the same school and
    hometown. Jefferson is the ONLY state this event is played in, so "JF" is
    never looked up — it is always Jefferson's own abbreviation."""
    grades = [str(p["grade"]) for p in players if p.get("grade")]
    if not grades:
        return ""
    g = " & ".join(dict.fromkeys(grades))
    return f"(Grade {g}, {city}, JF)" if city else f"(Grade {g})"


def _jh_indiv_grade_label(players: list, full: bool = False) -> str:
    """A bracket label with each player's class year appended, IN PARENS —
    "Finn Johnson (12)"; a doubles pair carries each name with its OWN grade,
    "M. Potter (11) / R. Valverde (11)" — never a bare trailing number. `grade`
    is ARCHIVED with the entry (`draw_to_dict`) for exactly this — it is a
    property of the player IN THAT SEASON, so no roster lookup is needed and a
    season archived before grade existed simply omits it (reads back with no
    grade, which is honest).

    `full=True` names every player IN FULL (the champion/runner-up announcement,
    which already reads the full name over the compact one); otherwise doubles
    compress to surnames only, matching the bracket card's existing compact
    `label` — grade is the only thing this adds, never a second naming scheme."""
    parts = []
    for p in players:
        nm = p["name"] if (full or len(players) == 1) else p["name"].split()[-1]
        g = p.get("grade")
        parts.append(f"{nm} ({g})" if g else nm)
    return " / ".join(parts)


def _jh_qual_cols(draw: dict, schools: dict) -> list:
    """A qualifying draw as bracket COLUMNS — N independent sub-brackets stacked.

    ‼️ A QUALIFYING DRAW IS A TREE, IT IS JUST NOT *ONE* TREE. It is N independent
    sub-brackets, one per qualifying place, each ending in a qualifier rather than
    advancing to a single champion — which is exactly how a slam prints qualifying.
    93 entries over rounds of [27, 33] is 33 sub-brackets: 27 of three players (a
    first-round match, then its winner meets the third) and 6 of two. Each halves
    perfectly; what does not halve is 27 feeding 33, i.e. the two rounds handed to
    the canvas as one column list.

    The fix is the one `_jh_bracket_cols` already uses for the team draw: MATERIALISE
    EVERY BYE as a pass-through card, so each sub-bracket is the same depth and the
    column widths halve. Here that turns 27 + 33 into 66 -> 33, and the 66 is 27 real
    first-round matches plus exactly the 39 players who byed into round two.

    Cards are ORDERED BY THEIR REAL FEEDERS, walking back from the last round, for
    the same reason the team draw does it: `_bracket_canvas` links positionally
    (cards `2k` and `2k+1` feed card `k`) and the archive stores each round in draw
    order, not in an order that happens to satisfy that rule.
    """
    rounds = draw["rounds"]
    entries = draw["entries"]
    if not rounds:
        return []

    def card(m):
        hi, lo = entries[m["hi"]], entries[m["lo"]]
        hw = m["winner_is_hi"]
        return {"home": _jh_indiv_card_side(hi, hw, schools),
                "away": _jh_indiv_card_side(lo, not hw, schools),
                "played": True, "id": None, "tbd": False, "region": None,
                "bpos": 0, "home_won": hw, "winner": None,
                "score": m["scoreline"], "score_full": True}

    def bye(idx):
        """An entrant who reached this round without playing. Rendered BYE rather
        than TBD — the slot is not undecided, there was genuinely no opponent."""
        return {"home": _jh_indiv_card_side(entries[idx], True, schools),
                "away": {"school": "", "abbr": "", "color": "", "won": False,
                         "seed": None, "conf": "", "aq": False, "tbd": True,
                         "label": "BYE", "name": "BYE", "sub": "", "pid": ""},
                "played": False, "id": None, "tbd": False, "region": None,
                "bpos": 0, "home_won": True, "winner": None,
                "score": "", "score_full": True, "bye": True}

    def won_by(m):
        return m["hi"] if m["winner_is_hi"] else m["lo"]

    cols = [[card(m) for m in rounds[-1]]]
    for r in range(len(rounds) - 1, 0, -1):
        source = {won_by(m): m for m in rounds[r - 1]}
        layer = []
        for m in rounds[r]:
            for side in (m["hi"], m["lo"]):
                got = source.get(side)
                layer.append(card(got) if got is not None else bye(side))
        cols.insert(0, layer)
    return [{"name": _jhi().round_label(rnd[0]["rnd"]) if rnd else "",
             "matchups": c}
            for rnd, c in zip(rounds, cols)]


def _jhi():
    import app.jhsaa_individuals as ji
    return ji


def _jh_indiv_card_side(e: dict, won: bool, schools: dict) -> dict:
    """One side of an individual bracket card.

    The entrant is a PLAYER or a PAIR, so the card shows a person and links to the
    player page — `name`/`pid`, the two overrides `_bracket.html` grew for exactly
    this. `school` stays the school underneath, which is what the tooltip and the
    card-highlight key off, and it is also half of the player URL.

    A PAIR links to its first member: a partnership has no page of its own and one
    of the two names has to carry the link. Both are named in the label."""
    school = e["school"]
    players = e.get("players") or []
    return {"school": school,
            "name": _jh_indiv_grade_label(players) if players else (e.get("label") or school),
            # ON the card, not only in the tooltip: a crest does not tell a reader
            # which program a person plays for, and every association prints it.
            "sub": school,
            "pid": players[0]["pid"] if players else "",
            "abbr": "", "color": "var(--gray-400)", "won": won,
            "seed": e.get("seed") or "",
            "conf": (schools.get(school).district if schools.get(school) else ""),
            "aq": False, "tbd": False,
            "mark": _jh_deco(schools, school, 18)["mark"]}


def jhsaa_individual_view(seed: int, gender: str, group: str | None = None,
                          flight: str | None = None,
                          year: int | None = None) -> dict:
    """ONE flight of the individual state tournaments, on the shared bracket tree.

    ‼️ ONE FLIGHT AT A TIME, WHICH IS THE POINT OF THE SWITCHER. Six 128-draws down
    one page is six screens of bracket nobody asked for; the flight is a question
    you answer once you are here, which is the section's own rule for sibling views
    (`jh_tabs`, the district `<select>`, the History sub-rail). It is also exactly
    the control a real association puts on the page.

    ‼️ AND IT NEEDS NO BYE CARDS. `_jh_bracket_cols` materialises byes because the
    TEAM archive stores rounds as played and a 24-team field collapses unevenly. An
    individual draw is `engine.run_tournament`'s output, whose rounds already halve
    cleanly from the opening round on — the byes are consumed before round one and
    every later column is exactly half the one before it, which is precisely the
    shape `_bracket_canvas` links positionally. Feed it the rounds as archived."""
    import app.jhsaa as jh
    import app.jhsaa_individuals as ji
    import app.jhsaa_jv_individuals as jvi
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    grp = group if group in jh.ROAD_GROUPS else jh.ROAD_GROUPS[0]
    # The class's slate for THIS season — off the archive when it has one (a season
    # played before the 2026-10 widening crowned six), else the class's current
    # slate (`flights_for`). A flight the class does not crown falls back to S1, so
    # a class switch from 9A No. 4 Singles to 4A lands on a real draw.
    class_flights = (world.jhsaa_individual_flights(w["id"], yr, g, grp)
                     or ji.flights_for(grp))
    fl = (flight if flight in class_flights or flight == "XD"
          or flight in jvi.BRACKETS or flight in jvi.QUAL_BRACKETS
          else class_flights[0])
    # ‼️ THE JV BRACKETS ARE CLASSLESS — the one JHSAA championship that is. The
    # draw lives under `GROUP_KEY` whatever class the rail shows, so a class
    # switch keeps you on the same statewide draw (the TOC's own posture: a
    # class-blind page takes `group` for the rail alone and stays put). The
    # header therefore drops the class from the event's name via `group_label`;
    # everything varsity keeps it, unchanged.
    is_jv = fl in jvi.BRACKETS or fl in jvi.QUAL_BRACKETS
    arc = world.get_jhsaa(w["id"], yr, g)
    scope = _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years,
                      (arc or {}).get("season_year"), arc)
    base = {"gender": g, "year": yr, "years": years, "group": grp,
            "groups": list(jh.ROAD_GROUPS), "flight": fl,
            "flights": [(f, ji.FLIGHT_NAMES[f]) for f in class_flights],
            "flight_name": _jv_name(fl) if is_jv else ji.FLIGHT_NAMES[fl],
            "mixed_flight": "XD", "mixed_name": ji.FLIGHT_NAMES["XD"],
            # The JV brackets sit on the rail set apart, like mixed: a different
            # EVENT (qualified through the districts, statewide), not two more
            # flights of this one.
            # The two state brackets, then their two qualifying draws — one
            # row on the rail, because Regional Qualifying is part of the same
            # event and is where half its field is decided.
            "jv_flights": ([(f, jvi.BRACKET_NAMES[f]) for f in jvi.BRACKETS]
                           + [(f, jvi.QUAL_NAMES[f]) for f in jvi.QUAL_BRACKETS]),
            "jv": is_jv, "group_label": "" if is_jv else grp,
            "qualifying": fl in jvi.QUAL_BRACKETS,
            # ‼️ THE EVENT'S OWN NAME, BUILT ONCE. A JV bracket is just "JV
            # Singles" — no class (it is classless), no gender (the scope bar's
            # boys/girls switch selects which one you are looking at), and no
            # "State" (owner, 2026-08: it is implied here exactly as it is for
            # every other flight on this page). A varsity flight keeps the class
            # it was contested in.
            "event_name": (_jv_name(fl) if is_jv
                           else f"{grp} {ji.FLIGHT_NAMES[fl]}"),
            "heading": (_jv_name(fl) if is_jv
                        else f"{grp} individual State tournament"),
            "season_year": (arc or {}).get("season_year",
                                           world.jhsaa_season_year(w)),
            "scope": scope}
    # Mixed doubles is archived under its own gender: it belongs to neither field.
    draw = world.jhsaa_individual_draw(w["id"], yr,
                                       "mixed" if fl == "XD" else g,
                                       jvi.GROUP_KEY if is_jv else grp, fl)
    if not draw:
        return {**base, "ready": False}
    schools = _jh_schools(g if fl != "XD" else "girls")
    return {**base, **_jh_indiv_drawn(draw, schools,
                                      as_rounds=fl in jvi.QUAL_BRACKETS)}


def jhsaa_jv_state_view(seed: int, gender: str, group: str | None = None,
                        year: int | None = None, region: str | None = None) -> dict:
    """THE JV TEAM STATE TOURNAMENT — the statewide draw, its qualifying round and
    the twenty regional championships that fed it.

    ‼️ CLASS-BLIND, and it still carries `group`. The event has no classifications at
    all — one champion per gender for the whole association — so the class rail does
    not choose what is on screen; it is the scope bar's MEMORY, and dropping it here
    would reset the section to 9A on the way out (the posture `jhsaa_toc_view` settled
    on for the same reason).

    ‼️ THE SAME SERVER-POSITIONED TREE as every other bracket in the app: the event
    archives the varsity state draw's shape on purpose, so `_jh_bracket_cols` reads it
    unchanged and this page needs no bracket code of its own. `brk_canvas` takes a
    `_bracket_canvas` RESULT, never the raw column list.

    ‼️ THE QUALIFYING ROUND IS ITS OWN PANEL, NOT A COLUMN OF THE TREE. Twenty
    champions play down to sixteen, and eight teams feeding four seats is not a
    halving — `_bracket_canvas` links columns positionally, so grafted onto the State
    draw it would elbow together cards with no relationship. It is also not the Round
    of 16: the State draw plays 16 → 8 → 4 → 2 in full, and a play-in winner has
    qualified FOR that draw rather than through its first round.
    """
    import app.jhsaa as jh
    import app.jhsaa_jv_state as jvs
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    scope = _jh_scope(g, group if group in jh.GROUPS else jh.GROUPS[0],
                      list(jh.GROUPS), yr, years, (arc or {}).get("season_year"), arc)
    base = {"gender": g, "year": yr, "years": years, "scope": scope,
            "season_year": ((arc or {}).get("season_year")
                            or world.jhsaa_season_year(w)),
            "from_year": jh.JV_STATE_FROM}
    # ‼️ CAPTURED UNDER ITS OWN NAME: a fold below once reused `region` as a loop
    # variable and silently overwrote the PARAMETER, so the switcher ignored every
    # choice. The fold is gone; the capture stays so it cannot come back.
    requested_region = region
    ev = world.jhsaa_jv_state(w["id"], yr, g)
    if not ev or not (ev.get("state") or {}).get("rounds"):
        return {**base, "ready": False}
    st = ev["state"]
    schools = _jh_schools(g)
    # Seeds are the STATEWIDE ranking of region champions, read off the archive — the
    # order the draw was actually cut from. Never recomputed from a live record: a
    # ranking that drifts from the seeds it produced is the NCAA region-drift bug.
    # ‼️ `ranked` IS THE FULL SEED ORDER: the twenty champions, then — from
    # `jhsaa.jv_parastate_era()` — the sixteen at-larges seeded 21-36 on the
    # selection index, which is also the archived bracket's `field`.
    seeds = {n: i + 1 for i, n in enumerate(ev.get("ranked") or ())}
    at_large = set(ev.get("at_large") or ())
    # ‼️ TWO ARCHIVE SHAPES, ONE MAP. From 2096 a Region crowns nobody and sends FOUR,
    # so the archive carries `region_of` (qualifier -> Region) directly; before that
    # only the single champion of each region was recorded, under `region_champions`.
    # Read the direct map first and fall back, so both eras label their bracket cards.
    region_of = dict(ev.get("region_of") or {})
    for region, champ in (ev.get("region_champions") or {}).items():
        region_of.setdefault(champ, region)

    # ‼️ AN ARCHIVE WRITTEN BY THE PLAY-IN BUILD STILL READS. That version stored the
    # opening duals in a bracket of their own under `play_in` and started `state` at
    # the Round of 16. DERIVED ON READ, never migrated — the same answer a rename gets
    # (`world._relabel`), and for the same reason: the archive is the record of what
    # was played, and the next shape change would need another migration nobody runs.
    legacy_qual = ((ev.get("play_in") or {}).get("rounds") or [[]])[0]
    render_st = st
    if legacy_qual:
        # The old writer split one logical 20-team bracket into an eight-team
        # ``play_in`` stub and a 16-team ``state`` bracket. Rejoin them for every
        # result derived on read: the first column then materialises the twelve
        # byes, halves cleanly into the archived R16, and opening-round losers are
        # members of the field whose finish is correctly recorded as Round of 20.
        legacy_field = list(ev.get("ranked") or ev.get("field") or ())
        render_st = {
            **st,
            "field": legacy_field,
            "rounds": [legacy_qual] + list(st.get("rounds") or ()),
            "round_names": [],
            "seed_map": seeds,
        }

    # ‼️ AND ITS ROUND IS RELABELLED. That build stored the name "State Qualifying",
    # which describes something this event does not have: winning your region IS
    # qualifying, and all twenty champions are the State field (owner, 2026-09). The
    # round is named by its field like every other one — `world.jhsaa_state_rounds`
    # already bands it off the alive count, so the stored name is simply dropped.
    def _rounds(bracket):
        out = []
        for rd in world.jhsaa_state_rounds(bracket or {}):
            # ‼️ NAMED BY WHO WAS ALIVE IN THE EVENT, not by that stub bracket's own
            # field. The legacy play-in bracket holds only the eight who played, so
            # its own alive count is 8 — but twenty champions were in the tournament
            # at that point, and "Round of 20" is what the round was.
            name = (f"Round of {len(ev.get('ranked') or ()) or rd['alive']}"
                    if rd["name"] == jvs.LEGACY_QUALIFYING_NAME else rd["name"])
            out.append({**rd, "name": name, "games": [
                {**gm, "home_deco": _jh_deco(schools, gm["home"], 20),
                 "away_deco": _jh_deco(schools, gm["away"], 20),
                 "home_seed": seeds.get(gm["home"], 0),
                 "away_seed": seeds.get(gm["away"], 0),
                 "home_region": region_of.get(gm["home"], ""),
                 "away_region": region_of.get(gm["away"], ""),
                 "win_points": max(gm["home_points"], gm["away_points"]),
                 "lose_points": min(gm["home_points"], gm["away_points"])}
                for gm in rd["games"]]})
        return out

    # ‼️ NO REGIONAL-CHAMPIONS TABLE (owner, 2026-10). It was built here as one row
    # per region (champion, statewide seed, State finish) when twenty areas each
    # crowned one champion; since JHSAA rule 2096 a Region crowns nobody and sends
    # its qualifiers, so every row read "—". The regional bracket panel below is
    # the one surface a region's draw has.
    # ‼️ THE REGIONAL BRACKETS ARE ARCHIVED AND NOW RENDERED (owner rule 2070 — "make
    # it so I can see the team JV regional bracket somewhere; it's not been preserved
    # year over year"). They always WERE preserved — `run_regionals` archives every
    # region's full draw under `ev["regions"]`, for every season — but nothing ever
    # rendered one, which from the site is indistinguishable from the data being
    # gone. One region on screen at a time through a <select>, the section's own
    # sibling-switcher idiom — never twenty trees down the page.
    # Seeds here are WITHIN-REGION: the archived `field` is the region's own seed
    # order, unrelated to the statewide ranking the State draw is cut from.
    region_names = sorted(ev.get("regions") or {})
    sel = requested_region if requested_region in (ev.get("regions") or {}) else (
        region_of.get(st.get("champion")) or (region_names[0] if region_names else None))
    region_brk = None
    if sel:
        br = ev["regions"][sel]
        r_seeds = {n: i + 1 for i, n in enumerate(br.get("field") or ())}
        r_rounds = []
        for rd in world.jhsaa_state_rounds(br):
            r_rounds.append({**rd, "games": [
                {**gm, "home_deco": _jh_deco(schools, gm["home"], 20),
                 "away_deco": _jh_deco(schools, gm["away"], 20),
                 "home_seed": r_seeds.get(gm["home"], 0),
                 "away_seed": r_seeds.get(gm["away"], 0),
                 "win_points": max(gm["home_points"], gm["away_points"]),
                 "lose_points": min(gm["home_points"], gm["away_points"])}
                for gm in rd["games"]]})
        region_brk = {
            "name": sel, "options": region_names,
            "field_n": len(br.get("field") or ()),
            "champion": br.get("champion") or "",
            "champ_deco": (_jh_deco(schools, br["champion"], 22)
                           if br.get("champion") else None),
            "rounds": r_rounds,
            # ‼️ A REGION OF ONE PLAYS NO ROUNDS — a lone district qualifier is its
            # region's champion unopposed (`run_tournament`'s own rule, and real:
            # `district_berths` sends one even from a district of one). There is no
            # tree to draw: `_jh_bracket_cols` of an empty round list is empty and
            # `_bracket_canvas` returns None, which the template would render as an
            # empty box. The unopposed champion is stated as a fact instead.
            "canvas": (_bracket_canvas(
                _jh_bracket_cols({**br, "seed_map": r_seeds}, schools),
                card_w=232, card_h=60, gutter=56, leaf_gap=18)
                if r_rounds else None),
        }
    # ‼️ THE 36-TEAM SHAPE RENDERS THROUGH THE VARSITY STATE MACHINERY. The at-large
    # Parastate is the bracket's first round, NAMED in `round_names`, and
    # `_jh_split_state` therefore draws it as its own tree feeding a fresh 28-team
    # main draw — the same two canvases `jhsaa_bracket_view` shows a committee class.
    # A twenty-team season (before the era, or a legacy play-in archive) splits to
    # `(br, None)` and renders the one tree it always did.
    main_br, qual_br = _jh_split_state({**render_st, "seed_map": seeds})
    # The at-large selection, audited: who the index picked, on what, and how far
    # each went — the committee page's posture for the varsity bids.
    selection = []
    for row in ev.get("selection") or ():
        if row.get("entry", "at_large") != "at_large":   # the table is the bids
            continue
        res = world.jhsaa_state_result(render_st, row["school"])
        selection.append({**row, "seed": seeds.get(row["school"], 0),
                          "deco": _jh_deco(schools, row["school"], 22),
                          "finish": res.get("finish", ""),
                          "advanced": res.get("finish", "") != jh.PARASTATE_NAME})
    return {
        **base, "ready": True,
        "field_n": len(ev.get("field") or ()),
        "qualifier_n": len(ev.get("qualifiers") or ()),
        "state_field_n": len(st.get("field") or ()),
        "at_large_n": len(at_large),
        "main_field_n": len((main_br or {}).get("field") or ()),
        "selection": selection,
        "index_jv": int(round(jvs.INDEX_JV_WEIGHT * 100)),
        "index_varsity": int(round(jvs.INDEX_VARSITY_WEIGHT * 100)),
        "region_n": len(ev.get("regions") or ()),
        # Legacy opening games are merged back into their State bracket above, so
        # desktop's tree and the mobile round tabs render the same complete event.
        # ‼️ EVERY ROUND, off the FULL bracket — the Parastate included, so the
        # mobile tabs and the fold list read it whether or not a canvas drew it.
        "rounds": _rounds(render_st),
        "prelim_n": max(0, len(render_st.get("rounds") or ())
                        - len((main_br or {}).get("rounds") or ())),
        "canvas": _bracket_canvas(
            _jh_bracket_cols(main_br, schools),
            card_w=232, card_h=60, gutter=56, leaf_gap=18),
        "qual_canvas": (_bracket_canvas(_jh_bracket_cols(qual_br, schools),
                                        card_w=232, card_h=60, gutter=56,
                                        leaf_gap=18) if qual_br else None),
        **_jh_final_four(st, schools),
        "champion_region": region_of.get(st.get("champion"), ""),
        "region_brk": region_brk,
    }


def _jv_name(flight: str) -> str:
    """How a JV event is written out — the two state brackets and their two
    Regional Qualifying draws, from one lookup so a surface showing both cannot
    name one and print the other's bare key."""
    jvi = _jvi()
    return jvi.BRACKET_NAMES.get(flight) or jvi.QUAL_NAMES.get(flight, flight)


def _jvi():
    """The JV individual module. Imported lazily like every other JHSAA import
    in this file — `state` is loaded at app boot and the JHSAA modules pull in
    the school data."""
    import app.jhsaa_jv_individuals as jvi
    return jvi


def _jh_indiv_drawn(draw: dict, schools: dict, as_rounds: bool = False) -> dict:
    """One archived individual draw, rendered — cards, the tree, the champion
    hero, the seed tiers and any play-in pre-round.

    Shared by the statewide individual tournaments and the JV district
    qualifiers, which are the SAME shape (`draw_to_dict`'s output) and must not
    drift into two renderings of it. Everything scoped to a page — its heading,
    its switcher, its class — stays with the caller; this knows only the draw."""
    import app.jhsaa_individuals as ji
    import app.jhsaa_jv_individuals as jvi
    entries = draw["entries"]
    rounds = draw["rounds"]
    # ‼️ THE PLAY-IN IS NOT A CANVAS COLUMN. `_bracket_canvas` links columns
    # positionally on the halving the main draw's rounds already have (see the
    # docstring above); a pigtail pre-round is a handful of matches grafted onto
    # seed LINES, a shape the tree cannot draw and should not — a real
    # association prints play-ins as their own list above the draw. So it is
    # split off and rendered as its own panel, each match naming the seed line
    # its winner fed. At the live association's 95 districts this never fires;
    # it is here so an oversized season renders instead of drawing a wrong tree.
    # ‼️ EVERY LEADING PLAY-IN ROUND, NOT JUST THE FIRST. A field over 192 needs
    # more than one preliminary LAYER (`_prelim_layers`), each stored as its own
    # round; splitting only `rounds[0]` would hand the tree a second one whose
    # size does not halve from the round before it, which is exactly the input
    # `_bracket_canvas` cannot draw.
    # ‼️ QUALIFYING IS RENDERED AS ROUND LISTS, NOT AS ONE TREE — and the reason
    # is NOT that it cannot be a tree. It can: a qualifying draw is N INDEPENDENT
    # sub-brackets, one per qualifying place, exactly as a slam prints them (four
    # players -> two -> a qualifier, stacked N times, with no overall champion).
    # This draw's 93 entries and [27, 33] rounds are 33 sub-brackets — 27 of three
    # players (a first-round match, then the winner meets the third) and 6 of two.
    # Each of those halves perfectly.
    #
    # What CANNOT be drawn is the whole thing as ONE tree: `_bracket_canvas` links
    # columns positionally, and 27 matches feeding 33 is not a halving, so it would
    # elbow together matches with no relationship. That is a fact about feeding the
    # canvas one column list, not about qualifying — an earlier version of this
    # comment drew the wrong conclusion from it and said a qualifying draw "is not a
    # tree". Rendering the sub-brackets is open whenever it is wanted; `as_rounds`
    # is the list presentation, which is also how an association publishes qualifying.
    # ‼️ NO PARALLEL ROUND LIST (owner, 2026-09). Qualifying was rendered as round
    # lists AND then as the tree, on the reasoning that a bracket shows structure and
    # a list carries scores. It does not: these cards carry both names, both schools
    # and the scoreline, so the list restated every field the bracket already shows —
    # "we don't need both if the information is redundant, just the bracket". The
    # rounds are emptied so the flat column loop below cannot also run.
    # ‼️ NO PLAY-IN BRANCH ANY MORE. The JV event used to graft surplus entrants
    # onto top seeds' lines when the field overran a 96 cap; Regional Qualifying
    # fills a 128 field exactly, so no draw carries a pre-round and nothing is
    # ever surplus. The branch that stripped one survived the mechanism's removal
    # by a few lines and referenced a constant that no longer exists — an
    # AttributeError on the FIRST non-empty round of any archived draw, varsity
    # included, which is a 500 on the whole championship route. Deleting a
    # mechanism means grepping its sentinel, not just its implementation.
    # ‼️ QUALIFYING GETS ITS SUB-BRACKETS DRAWN (owner, 2026-09). `as_rounds` empties
    # `rounds` above so the flat loop below builds nothing, and the canvas used to be
    # left empty on the belief that a qualifying draw has no tree. It has N of them —
    # `_jh_qual_cols` materialises the byes and hands the canvas a shape that halves.
    # The round LISTS stay too: a bracket shows the structure, the list carries the
    # scores, and that is how a slam publishes qualifying.
    cols = []
    if as_rounds:
        cols, rounds = _jh_qual_cols(draw, schools), []
    for rnd in rounds:
        ms = []
        for m in rnd:
            hi, lo = entries[m["hi"]], entries[m["lo"]]
            hw = m["winner_is_hi"]
            ms.append({
                "home": _jh_indiv_card_side(hi, hw, schools),
                "away": _jh_indiv_card_side(lo, not hw, schools),
                "played": True, "id": None, "tbd": False, "region": None,
                "bpos": 0, "home_won": hw, "winner": None,
                # ‼️ A SCORELINE, NOT TWO POINT TOTALS — hence `score_full`. Every
                # other card on this surface carries a dual's "5-2" and `brk_row`
                # gives each side its half; "6-1 6-0" has no halves, and splitting
                # it on the hyphen yields "6" and "1 6". A tennis set score is
                # written from the WINNER's side by convention — the string
                # describes the match, not one player's share of it — so it is
                # printed once, in full, on the winner's row. `MatchResult.
                # scoreline` is already winner-oriented, so it passes straight
                # through; there is no home side here to re-orient to anyway.
                "score": m["scoreline"], "score_full": True})
        cols.append({"name": ji.round_label(m["rnd"]), "matchups": ms})
    champ = entries[draw["champion"]] if draw.get("champion") is not None else None
    runner = entries[draw["runner_up"]] if draw.get("runner_up") is not None else None
    champ_sc = schools.get(champ["school"]) if champ else None
    runner_sc = schools.get(runner["school"]) if runner else None
    return {
        "ready": True,
        # What the reader of a qualifying sheet actually wants to know, and what
        # neither DRAW nor SEEDS in the header answers: how many of this field come
        # out of it. Read off the DRAW, not off a render list — the last round is one
        # match per qualifying place, which is true whatever the page chooses to show.
        "qual_advance": len(draw["rounds"][-1]) if draw["rounds"] else 0,
        "n_seeds": draw["n_seeds"], "field_n": len(entries),
        "champion": champ, "runner_up": runner,
        # Grade/hometown sit UNDER the name on the hero announcement, never
        # folded into it — owner, 2026-08: merged into the name it "looks like
        # part of their name and it's ugly". The school comes first (already in
        # the sub line), THEN the parenthetical: "Rogers Park (Grade 12,
        # Valderra, JF)".
        "champion_grade_note": (_jh_indiv_grade_note(champ["players"], champ_sc.city)
                                if champ and champ_sc else ""),
        "runner_up_grade_note": (_jh_indiv_grade_note(runner["players"], runner_sc.city)
                                 if runner and runner_sc else ""),
        "champion_deco": _jh_deco(schools, champ["school"], 34) if champ else None,
        "final_score": (draw["rounds"][-1][0]["scoreline"]
                        if draw["rounds"] and draw["rounds"][-1] else ""),
        # The seeded head of the field, as an association publishes it: real
        # associations print seeds in TIERS (1, 2, 3-4, 5-8, …) because that is how
        # they are PLACED — `engine.tournament.seeded_draw` shuffles inside each
        # tier onto mirror anchors, so a "No. 6 seed" is not a finer ranking than
        # No. 5, it is a member of the 5-8 tier. Listing 1..32 flat would claim a
        # precision the draw does not have.
        "seed_tiers": _jh_seed_tiers(entries, draw["n_seeds"]),
        # ‼️ WIDER CARDS THAN THE TEAM DRAW (206px), and the card holds more. A team
        # card carries a school and one digit; an individual card carries a PERSON, the
        # SCHOOL they play for, and a full scoreline ("7-5 4-6 14-12"). At 206 the
        # scoreline alone truncated "Delilah Ervin" to "Delilah Er…" on every card she
        # won. Geometry is the knob here — never CSS, since the cards and the SVG
        # elbows share `_bracket_canvas`'s one coordinate system.
        "canvas": _bracket_canvas(cols, card_w=380, card_h=56, gutter=40,
                                  leaf_gap=12),
        "rounds": [{"name": c["name"], "games": c["matchups"]} for c in cols],
    }


def jhsaa_district_jv_view(seed: int, gender: str, group: str, district: str,
                           flight: str | None = None,
                           year: int | None = None) -> dict:
    """ONE district's JV qualifying bracket — singles by default, doubles from
    the switcher.

    ‼️ ITS OWN PAGE, REACHED FROM THAT DISTRICT'S STANDINGS (owner, 2026-08).
    Not a panel on the state draw, which it would clutter with ninety-five
    brackets nobody asked for on that screen, and NOT a district dropdown on
    some index either: "it's just not tenable to scroll a 90+ dropdown of
    districts." You are already looking at the district when you want its
    qualifier, so the link lives there and the only switcher here is the two
    brackets.

    Renders through `_jh_indiv_drawn`, the same helper the statewide draws use —
    a qualifier is the same `draw_to_dict` shape and must not grow a second
    rendering of it."""
    import app.jhsaa as jh
    import app.jhsaa_jv_individuals as jvi
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    fl = flight if flight in jvi.BRACKETS else jvi.SINGLES
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    scope = _jh_scope(g, group, list(jh.ROAD_GROUPS), yr, years,
                      (arc or {}).get("season_year"), arc)
    base = {"gender": g, "year": yr, "years": years, "group": group,
            "district": district, "flight": fl,
            "flight_name": jvi.BRACKET_NAMES[fl],
            # The district's full identity, which is what the draw is keyed on
            # and what the heading says — the association reuses its district
            # names at every level, so the class is part of the name.
            "ident": jvi.district_label(group, district),
            "brackets": [(f, jvi.BRACKET_NAMES[f]) for f in jvi.BRACKETS],
            "season_year": (arc or {}).get("season_year",
                                           world.jhsaa_season_year(w)),
            "scope": scope}
    draws = world.jhsaa_jv_district_draws(w["id"], yr, g, group, district)
    draw = draws.get(fl)
    if not draw:
        return {**base, "ready": False,
                # Which brackets this district DID field, so an empty singles
                # page can still point at a doubles draw that exists rather than
                # reading as "this district played nothing".
                "have": [f for f in jvi.BRACKETS if f in draws]}
    return {**base, "have": [f for f in jvi.BRACKETS if f in draws],
            **_jh_indiv_drawn(draw, _jh_schools(g))}


def _jh_seed_tiers(entries: list, n_seeds: int) -> list[dict]:
    """The seeded entrants grouped into the tiers they were PLACED in — [1], [2],
    [3-4], [5-8], [9-16], … — which is how the draw actually treats them and how a
    real association publishes them."""
    out, lo = [], 1
    while lo <= n_seeds:
        hi = min(n_seeds, 1 if lo == 1 else (2 if lo == 2 else lo * 2 - 1))
        # `name` carries the grade the same way the bracket cards do; `label`
        # stays as archived (still read elsewhere) rather than overwritten.
        rows = [{**e, "name": _jh_indiv_grade_label(e.get("players") or [])}
                for e in entries[lo - 1:hi]]
        if rows:
            out.append({"label": str(lo) if lo == hi else f"{lo}-{hi}",
                        "entries": rows})
        lo = hi + 1
    return out


def jhsaa_bracket_view(seed: int, gender: str, group: str | None = None,
                       year: int | None = None) -> dict:
    """The full state draw on its own surface — the same server-positioned tree the
    NCAA bracket and the Preseason NIT use (`_bracket_canvas` + `templates/_bracket.html`),
    never a third bracket implementation."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    grp = group if group in jh.ROAD_GROUPS else jh.ROAD_GROUPS[0]
    if not arc:
        return {"ready": False, "gender": g, "year": yr, "group": grp,
                "groups": list(jh.ROAD_GROUPS), "years": years,
                "scope": _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years, None, None)}
    schools = _jh_schools(g)
    br = (arc.get("brackets") or {}).get(grp) or {}
    seeds = _jh_seeds(br)
    main_br, qual_br = _jh_split_state(br)

    def _deco_rounds(d, sseeds):
        return [{**rd, "games": [
            {**gm, "home_deco": _jh_deco(schools, gm["home"], 20),
             "away_deco": _jh_deco(schools, gm["away"], 20),
             "home_seed": sseeds.get(gm["home"], 0),
             "away_seed": sseeds.get(gm["away"], 0)}
            for gm in rd["games"]]} for rd in world.jhsaa_state_rounds(d)]

    # Road to State: one collapsed fold per pre-state stage, Zonals first (closest
    # to State) down to Sectionals. These duals are visible NOWHERE else — the
    # bracket tree only draws the 16-team State field — while the State bracket's
    # own results are exactly what the tree already shows, so this section carries
    # the pre-state stages instead of repeating them. Seeds come off each stage's
    # OWN field (a team's Sectional, Ward and Regionals seeds are three different
    # numbers). Empty on archives from before the ladder existed.
    stages = []
    # The RECOVERY rounds sit closest to State, so their folds come first
    # (the list is reverse-chronological: the stage that fed State on top) —
    # and the STATE SPECIALS are the road's required final round (owner rule
    # 2026-08: every Conference winner plays a challenger for the berth), so
    # their fold tops the list. Its "byes" are the dry-pool direct admits.
    # (The Special Challengers bridge round is PLAYED before the Specials, so in
    # this reverse-chronological fold it sits just under them.)
    # ‼️ THE METASTATE TOP THE LIST — they are the last duals played before the
    # draw (after the Specials have filled the road's final berths), so in this
    # reverse-chronological fold they sit above everything. They render as a STAGE
    # and not a tree column for the Epiregional's reason: eight duals feeding a
    # separate Parastate field is not a halving, and `_bracket_canvas` links
    # columns on exactly that halving. Absent in 1A/Group 3, which do not play
    # them, and in every season archived before they existed — the key reads None
    # and the fold is skipped.
    for key in (jh.METASTATE_PHASE, "state_special", "special_challenger", "conference",
                "semi_conference", "divisional",
                "semi_state", jh.CIRCUIT_PHASE, "super_regional"):
        d = (arc.get(key) or {}).get(grp) or {}
        if d.get("rounds") and d["rounds"][0]:
            # Recovery rounds are BYELESS BY CONSTRUCTION — each pairs its entire
            # field — so this is empty on every season played since, and kept only
            # because archives from the old cut-shaped rounds still carry byes and
            # a path that showed none was how a lucky loser looked like it jumped
            # from a Regional loss straight into State. A footnote on the stage,
            # not the schedule, and no counters (owner rule 2027-08).
            sseeds = _jh_seeds(d)
            played = {nm for rd in d["rounds"] for gm in rd
                      for nm in (gm["home"], gm["away"])}
            byes = [{"name": nm} for nm in (d.get("field") or ())
                    if nm not in played]
            for rd in _deco_rounds(d, sseeds):
                stages.append({"name": rd["name"], "rounds": [rd], "byes": byes})
    pre = (arc.get("prestate") or {}).get(grp) or {}
    if pre.get("rounds"):
        for rd in reversed(_deco_rounds(pre, _jh_seeds(pre))):
            stages.append({"name": rd["name"], "rounds": [rd]})
    ward = (arc.get("wards") or {}).get(grp) or {}
    # ‼️ THE EPIREGIONAL IS ITS OWN PANEL, NEVER A COLUMN OF THE TREE (owner rule
    # 2026-09). Four duals producing four PLACEMENTS is not a halving, and
    # `_bracket_canvas` links columns on exactly that halving — drawn inside the
    # tree it would connect matches with no relationship, the JV qualifying
    # round's lesson. Rendered above the road folds as the pre-bracket playoff it
    # is: the four named duals, then who holds the eight bye lines and on what.
    epi = (arc.get("epiregional") or {}).get(grp) or {}
    epi_games = [gm for rd in (epi.get("rounds") or ()) for gm in rd]
    epi_seeds = _jh_seeds(epi)
    winners = set(epi.get("survivors") or ())
    field_n = len(br.get("field") or ())
    # The bye a top line carries in THIS shape: none in a power-of-two field,
    # a single bye in a 24, a double bye (the Qualifiers Round) in an expanded 40 —
    # and in the Parastate groups (owner spec 2026-09) a SINGLE bye through the
    # Parastate, held by `field − 2 × bids` lines (sixteen in a 48, twenty-four in
    # a 32-road 40, sixteen in 1A's 24-road 32): 1-4 Epiregional winners, 5-8
    # Epiregional losers (still Zonal
    # champions), then the best non-champion road qualifiers by ATR. The
    # Parastate is a named round, so `round_names` alone no longer implies the
    # 40's double bye. ‼️ The bye count is READ OFF THE ARCHIVE (the field less
    # the Parastate's entrants), never off today's `AT_LARGE_BIDS`: 7A's seasons
    # archived at 16 bids must keep rendering sixteen bye lines.
    para = jh.PARASTATE_NAME in (br.get("round_names") or ())
    bye_kind = ("parastate" if para
                else "none" if field_n and field_n & (field_n - 1) == 0
                else "double" if br.get("round_names") else "single")
    # ‼️ A 32 HAS NO BYES — listing its top eight under "Byes" would describe a
    # draw `run_state` never played. The eight lines still exist there (placement
    # only), so the panel names them as SEED LINES instead.
    para_n = 2 * len((br.get("rounds") or [[]])[0]) if para else 0
    n_lines = (max(0, field_n - para_n) if para
               else jh.STATE_BYES if field_n > jh.STATE_BYES else 0)
    n_byes = n_lines if bye_kind != "none" else 0
    zonal = set(epi.get("field") or ())
    # ‼️ THE 16-TEAM STATE PILOT (JHSAA rule 2099): lines 1-8 are the Zonal
    # champions by rule — Epiregional order, never an ATR claim — exactly as in
    # the Parastate draws. Keyed on the season ON SCREEN, never today's.
    pilot = jh.sixteen_state(grp, arc.get("season_year"))

    def _how(i, nm):
        if nm in winners:
            return "Epiregional"
        if (para or pilot) and nm in zonal:
            return "Zonal champion"
        return "ATR"

    epiregional = {
        "games": [{**gm, "home_deco": _jh_deco(schools, gm["home"], 20),
                   "away_deco": _jh_deco(schools, gm["away"], 20),
                   "home_seed": epi_seeds.get(gm["home"], 0),
                   "away_seed": epi_seeds.get(gm["away"], 0)}
                  for gm in epi_games],
        "bye_lines": [{"seed": i + 1, **_jh_deco(schools, nm, 20),
                       "how": _how(i, nm)}
                      for i, nm in enumerate((br.get("field") or ())[:n_lines])],
        "bye_kind": bye_kind,
        "n_byes": n_byes,
    } if epi_games else None
    if ward.get("rounds"):
        stages.append({"name": "Wards", "rounds": _deco_rounds(ward, _jh_seeds(ward))})
    sec = (arc.get("sectionals") or {}).get(grp) or {}
    if sec.get("rounds"):
        # Sectionals and Areas are separate folds — the last archived round is the
        # one named Sectionals, anything before it is Areas (`jhsaa.run_sectional`).
        deco = _deco_rounds(sec, _jh_seeds(sec))
        stages.append({"name": "Sectionals", "rounds": deco[-1:]})
        if len(deco) > 1:
            stages.append({"name": "Areas", "rounds": deco[:-1]})
    return {
        "ready": True, "gender": g, "year": yr, "years": years, "group": grp,
        "groups": list(jh.ROAD_GROUPS),
        "season_year": arc.get("season_year", world.jhsaa_season_year(w)),
        "scope": _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years, arc.get("season_year"), arc),
        **_jh_final_four(br, schools),
        "field": [{**_jh_deco(schools, nm, 22), "seed": seeds[nm]}
                  for nm in (br.get("field") or ())],
        "field_n": len(br.get("field") or ()),
        # An expanded field renders as TWO trees — the main draw and the
        # qualifying that fed it — because a fresh draw sits between them and a
        # single positional tree would invent links (see `_jh_split_state`).
        "canvas": _bracket_canvas(_jh_bracket_cols(main_br, schools),
                                  card_w=206, card_h=56, gutter=44, leaf_gap=12),
        "qual_canvas": (_bracket_canvas(_jh_bracket_cols(qual_br, schools),
                                        card_w=206, card_h=56, gutter=44,
                                        leaf_gap=12) if qual_br else None),
        # ‼️ EVERY ARCHIVED ROUND, WHATEVER ITS SHAPE — read off the FULL archive
        # (`br`), never the split main tree. The desktop page draws the CANVAS,
        # and a canvas can only show what it can lay out: a preliminary round
        # (Parastate, Qualifiers) appears there only when `_jh_split_state`
        # produced a second tree for it, and the round-by-round list under it
        # lives in `.jh-brk-mobile`, which CSS hides on a desktop. So a past
        # season whose prelim did not split was READABLE NOWHERE on a wide
        # screen — the association's own history, invisible because of a layout
        # rule. This list is rendered unconditionally and is the guarantee that
        # every dual an archive holds can be read back at any field size.
        "rounds": _deco_rounds(br, seeds),
        # How many leading rounds the main tree does NOT draw, so the page can
        # open exactly those folds. 0 when nothing was split off.
        "prelim_n": max(0, len(br.get("rounds") or ())
                        - len((main_br or {}).get("rounds") or ())),
        "stages": stages,
        "epiregional": epiregional,
    }


#: The road's unit KINDS, top rung first — the order the banner hangs them beneath
#: the State rows (owner, 2026-09: "highest level first beneath state, lowest —
#: Section/Areas/Wards — towards the end"). This is `world.jhsaa_title_stages()`
#: REVERSED, written in the words `_unit_honour` puts on a unit ("Regional" ->
#: "Region", "Zonal" -> "Zone"), so the banner and the title board agree on what
#: outranks what. A kind not listed here (a rung added later) sorts after these,
#: alphabetically, rather than vanishing.
_JH_BANNER_LADDER = ("State Special", "Challenge", "Conference", "Semi-Conference",
                     "Division", "Semi-State", "Super Region", "Epiregional",
                     "Zone", "Region", "Ward", "Section", "Area")
_JH_BANNER_RANK = {k: i for i, k in enumerate(_JH_BANNER_LADDER)}


def _jh_trophy_banner(seasons_in: list[dict]) -> list[dict]:
    """One banner row per KIND of team honour, years behind it. See the
    owner note inline; called by `jhsaa_school_view`."""
    # ‼️ TEAM TROPHIES FOLD LIKE A GYM BANNER (owner reference, 2026-09). When a
    # program keeps winning the same thing, the wall lists the YEARS, not a row (or
    # a card) per season: "CONFERENCE — 67 · 68 · 70 · 71 …", "REGIONALS — 66 · 67
    # …". One line per kind of honour, the years run out behind it. A 47-season
    # program's whole team history fits in a dozen lines instead of 47 cards.
    #
    # Rows, in ladder order, biggest first: the TOC title, the state title — ONE
    # row whatever class it was won in (owner, 2026-09: "a state title is a state
    # title"; the class is on the season, a click behind the year), every other
    # State finish by depth, the district title — ONE row,
    # "District" (the association's word for it), however many leagues realignment
    # has moved them through (owner, 2026-09: "it's the same gist and what a real
    # life school would do"; the wall says CONFERENCE CHAMPIONS, not one banner per
    # conference name) — then each tournament unit by
    # KIND. Which region it was is the season's business, one click behind the year.
    #
    # ‼️ THE KIND IS WHICHEVER END OF THE LABEL IS NOT THE NUMBER. `_unit_honour`
    # writes two shapes: "<Kind> <numeral>" for the ladder's counted units — "Region
    # IX", "Zone D", "Semi-State I", "State Special CLXXII" — and "<Name> <Kind>" for
    # the NAMED ones — "Coral Epiregional", "7A-UJ Conference". Dropping the last
    # token blindly turned the epiregionals into "Coral", "Olive" and "Taiga", three
    # one-year banners for the same rung. So: a Roman numeral, a single letter or a
    # digit run on the end means the kind is the head; anything else means it is the
    # tail.
    def _kind(u: str) -> str:
        head, _, tail = u.rpartition(" ")
        if not head:
            return u
        numeric = (tail.isdigit() or (len(tail) == 1 and tail.isalpha())
                   or (tail.isupper() and set(tail) <= set("IVXLCDM")))
        return head if numeric else tail

    def _yr(s):
        return {"year": s["year"], "season_year": s["season_year"]}
    seasons = [s for s in seasons_in if s.get("honoured")]
    banner: dict[tuple, dict] = {}

    def _row(key, label, gold=False):
        return banner.setdefault(key, {"label": label, "gold": gold, "years": []})
    for s in seasons:
        if s.get("toc_champion"):
            _row((0, ""), "Tournament of Champions", gold=True)["years"].append(_yr(s))
        if s.get("champion"):
            _row((1, ""), "State champion", gold=True)["years"].append(_yr(s))
        elif s.get("made_state") and s.get("state_finish"):
            # ‼️ A LOSS BEFORE THE OCTOFINALS IS AN APPEARANCE (owner, 2026-09). The
            # banner names the finishes a wall names — finalist, semis, quarters,
            # octos — and folds everything below into one line, "State tournament
            # appearances": a program does not hang a "Round of 40" banner. The cut
            # is `_finish_label`'s own band (alive <= 16 is the octofinalist), so a
            # field that pads to 40 or 48 lands on the right side of it.
            place = s.get("state_place") or 99
            if place > 16:
                _row((2, 17, ""), "State tournament appearances")["years"].append(_yr(s))
            else:
                fin = s["state_finish"].lower()
                _row((2, place, fin), f"State {fin}")["years"].append(_yr(s))
        # ‼️ A TOC FINAL HANGS; A TOC APPEARANCE DOES NOT (owner, 2026-09). Making
        # that field is already said by the state title that put them in it, so a
        # quarterfinal or semifinal there restates a gold row one line up. The
        # final is the one run worth its own banner. Exact label match, no parsing
        # — `_toc_finish_label` writes "TOC Finalist" and nothing else means it.
        if s.get("toc_finish") == "TOC Finalist":
            _row((0, "finalist"), "Tournament of Champions finalist")["years"].append(_yr(s))
        units = list(s.get("unit_wins") or [])
        if s.get("district_title") and units:
            units.pop(0)                        # `_season_row` leads with the league
            _row((3, ""), "District")["years"].append(_yr(s))
        for u in units:
            kind = _kind(u)
            _row((4, kind), kind)["years"].append(_yr(s))

    # Order within a band: titles and leagues by RECENCY, State finishes by depth,
    # and the road's units by RUNG — `_JH_BANNER_LADDER`, top rung first, so the
    # wall reads down from State the way significance does. (It was "the ladder
    # position each kind was first won at", which put an Area above a Conference
    # because that program happened to win the Area first.)
    def _order(k):
        row = banner[k]
        newest = -max(y["season_year"] for y in row["years"])
        if k[0] in (1, 3):
            return (k[0], newest, row["label"])
        if k[0] == 4:
            return (k[0], _JH_BANNER_RANK.get(k[1], len(_JH_BANNER_LADDER)), row["label"])
        return (k[0],) + tuple(k[1:])
    return [banner[k] for k in sorted(banner, key=_order)]


def _jh_injury_badges(rows: list[dict]) -> dict:
    """Fold archived injury events into the roster's one badge per player.

    `dual_index` is already the one-based team-dual ordinal because injuries are
    rolled after appending that dual's schedule row. A finite `duals_out` is the
    duration assigned at the roll, not proof that that many later duals remained
    to be missed, so the tooltip describes the scheduled absence rather than a
    retrospective appearance count.
    """
    injury_pids = {}
    for r in rows:
        e = injury_pids.setdefault(r["pid"], {"duals_out": 0, "season_ending": False,
                                              "count": 0, "first": r["dual_index"]})
        e["count"] += 1
        e["season_ending"] = e["season_ending"] or bool(r["season_ending"])
        if not r["season_ending"]:
            e["duals_out"] += max(0, int(r["duals_out"] or 0))
    for e in injury_pids.values():
        e["label"] = "OUT" if e["season_ending"] else "INJ"
        e["detail"] = ("Season-ending injury (dual %d)" % e["first"]
                       if e["season_ending"] else
                       "Scheduled out for %d dual%s" % (e["duals_out"],
                                                        "" if e["duals_out"] == 1 else "s"))
    return injury_pids


def _jh_reclass_lines(world_id: int, school: str) -> list[dict]:
    """The program's committed reclassifications as display rows."""
    import app.jhsaa_reclass as rc
    import app.world as world
    out = []
    for m in rc.moves_for(world_id, school):
        out.append({"season_year": world.display_base_year() + m["year"] + 1,
                    "from": m["from_cls"], "to": m["to_cls"], "points": m["points"],
                    "win_rate": m["win_rate"], "reason": m["reason"],
                    "manual": bool(m["manual"]), "league": m["league_after"]})
    return out


def jhsaa_school_view(seed: int, gender: str, school: str,
                      year: int | None = None, hq: str = "overview",
                      page: int = 1) -> dict:
    """One JHSAA program, as a PROGRAM page: who they are, how this season went, the
    card match by match, the roster that played it, and the season ledger underneath.

    `year` selects an archived season; without it you get the latest one. Either way
    the roster is rebuilt for THAT season's year, so an archived page shows the team
    that actually played it rather than today's."""
    import app.jhsaa as jh
    import app.jhsaa_awards as jaw
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    # ‼️ A FORMER PROGRAM STILL HAS A PAGE (owner rule 2026-08). `load_schools`
    # filters on the sponsorship flag, so a school that drops the sport used to 404
    # here — taking its whole ledger, its honours and every player who ever played
    # there with it, while its state title went on standing on the title board with
    # a dead link under it. `former_school` falls back to the data row; None still
    # means a name no row carries, which is a real 404.
    sc = jh.former_school(school, g)
    if sc is None:
        return {"found": False, "school": school, "gender": g}
    former = not jh.sponsors_sport(school, g)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    salt = world.active_salt(seed)
    schools = _jh_schools(g)
    hist = world.jhsaa_school_history(w["id"], g, school)
    # Class year formatting is a view-model concern (`_JH_CLASS_YEAR`, the same
    # table the player page uses) — `world.jhsaa_school_individual_champions`
    # returns the raw grade so the data layer stays free of display strings.
    hist = {**hist, "individual_champions": [
        {**r, "players": [{**p, "class_year": _JH_CLASS_YEAR.get(p.get("grade"), "")}
                          for p in r["players"]]}
        for r in hist["individual_champions"]]}
    # ‼️ AND IT OPENS ON THE LAST SEASON IT PLAYED. The default year is the newest the
    # ASSOCIATION has archived, which a former program has no row in — so the page
    # would render its own header over an empty season and read as a bug rather than
    # as a program that stopped. An explicit `year` is still honoured: that is how you
    # browse an archived season, including one they were not in.
    if former and year is None and hist["seasons"]:
        yr = hist["seasons"][0]["year"]
        arc = world.get_jhsaa(w["id"], yr, g)
    season = next((s for s in hist["seasons"] if s["year"] == yr), None)
    # The season's own year drives the roster identity — the grad year the hand-off
    # uses, never the world index. See world.run_jhsaa.
    season_year = ((arc or {}).get("season_year")
                   or (season or {}).get("season_year") or world.jhsaa_season_year(w))
    # ‼️ SPLIT BY LEVEL BEFORE ANYTHING ELSE TOUCHES IT. `kinds` and `dates` below are
    # built INDEX-PARALLEL to this list, so a JV row left in it does not merely show up
    # on the varsity card — it shifts every tag and date after it by one. The JV season
    # is a separate tab on this page (owner rule 2026-08), never a second kind of row in
    # the varsity one.
    # ‼️ BUILD ONLY WHAT THE SELECTED TAB RENDERS (owner report 2026-10: a
    # school click "takes several minutes" on a long save). `hq` is the tab; the
    # hero and identity block are shared and come off the materialised season
    # rows + the champion index above, which is cheap on any save. The schedule
    # and the gender-season calendar belong to Overview / Roster / Schedule, the
    # roster (with its injuries, captains, family ties and award badges) to
    # Overview / Roster, the all-time wins fold to Records, the coaching
    # history to History, and the staff to Overview / Staff. A tab that does not
    # render a thing gets an empty value, never a stale one.
    want_sched = hq in ("overview", "team", "season")
    want_roster = hq in ("overview", "team")
    if want_sched:
        all_sched = world.jhsaa_schedule(w["id"], yr, g, school)
        cal = world.jhsaa_match_dates(w["id"], yr, g, season_year)
    else:
        all_sched, cal = [], {}
    sched = [d for d in all_sched if (d.get("level") or "v") != "jv"]
    jv_sched = [d for d in all_sched if (d.get("level") or "v") == "jv"]
    dates = _jh_dates(sched, season_year, cal)
    jv_dates = _jh_dates(jv_sched, season_year, cal)
    jv_w, jv_l, jv_t = world.jhsaa_jv_record(all_sched)
    lines = _jh_line_records(sched)
    # THE ROSTER, AS STORED (read-path fix #3): an archived season's roster in
    # coach order comes off `world_jhsaa_preseason_state`, written by the rung
    # that played it. Only a season archived before the store rebuilds it here.
    import app.jhsaa_preseason as _jps
    roster = None
    if want_roster:
        roster = _jps.stored_roster(w["id"], yr, g, school) if yr is not None else None
        if roster is None:
            roster = jh.build_roster(sc, season_year, salt)
    roster = roster or []
    # ‼️ THE ROAD CLASS FOR EVERY POSTSEASON KEY (owner rule 2026-09): a private
    # program's brackets sit under 10B/11B while its standings and awards stay
    # under its league class. Read off the archive's own `road` map, so an
    # archived season resolves to the class it was actually played in.
    road_g = world.jh_road_group(arc or {}, school, sc.group)
    br = (arc or {}).get("brackets", {}).get(road_g) or {}
    seeds = _jh_seeds(br)
    # Every stage is its own draw with its own seed order — a team's Sectional seed,
    # Ward seed, Regionals seed, State seed and TOC seed are five different numbers —
    # so each dual's opponent seed comes off the field of the stage it was played in.
    toc_seeds = _jh_seeds((arc or {}).get("toc") or {})
    sec_arc = (arc or {}).get("sectionals", {}).get(road_g) or {}
    sec_seeds = _jh_seeds(sec_arc)
    ward_seeds = _jh_seeds((arc or {}).get("wards", {}).get(road_g) or {})
    pre_seeds = _jh_seeds((arc or {}).get("prestate", {}).get(road_g) or {})
    epi_seeds = _jh_seeds((arc or {}).get("epiregional", {}).get(road_g) or {})
    sr_seeds = _jh_seeds((arc or {}).get("super_regional", {}).get(road_g) or {})
    ci_seeds = _jh_seeds((arc or {}).get(jh.CIRCUIT_PHASE, {}).get(road_g) or {})
    ss_seeds = _jh_seeds((arc or {}).get("semi_state", {}).get(road_g) or {})
    dv_seeds = _jh_seeds((arc or {}).get("divisional", {}).get(road_g) or {})
    sc_seeds = _jh_seeds((arc or {}).get("semi_conference", {}).get(road_g) or {})
    cf_seeds = _jh_seeds((arc or {}).get("conference", {}).get(road_g) or {})
    sp_seeds = _jh_seeds((arc or {}).get("state_special", {}).get(road_g) or {})
    ch_seeds = _jh_seeds((arc or {}).get("special_challenger", {}).get(road_g) or {})
    # The metas are their own draw (their own phase, their own archive key), so like
    # every stage above they carry their own seed order — within-round, off the arc's
    # own field, never the State seed the entrant brought in.
    meta_seeds = _jh_seeds((arc or {}).get(jh.METASTATE_PHASE, {}).get(road_g) or {})
    # A non-district dual is an INVITATIONAL (owner rule 2027-08) — that is what the
    # association calls the duals a program arranges outside its league, and the card
    # should say what they are rather than what they are not. "Non-district" is still
    # the right word for the SCHEDULING rule (the allowance, the matcher, the district
    # guardrail); it was only ever wrong as a label on a match.
    _KIND = {"showcase_pod": "SHOWCASE", "showcase_tiered": "SHOWCASE",
             "toc": "TOC", "state": "STATE",
             # The finalist qualifier for the last two TOC seats (JHSAA rule
             # 2026-09): its own chip, since a loss there is not a TOC appearance.
             "toc_qualifier": "TOC QUALIFIER",
             # The at-larges' first qualifying layer (owner rule 2026-09), and
             # its own chip because it is its own event: a meta exit is NOT a
             # State appearance, so a STATE chip on the row would say the
             # opposite of what the ledger says.
             "metastate": "META",
             "state_special": "STATE SPECIAL",
             # The bridge round's chip (owner, 2026-08): CHALLENGE on the
             # season-ending doc; "Special Challengers" is the formal heading.
             "special_challenger": "CHALLENGE",
             "conference": "CONFERENCE",
             "semi_conference": "SEMI-CONFERENCE",
             "divisional": "DIVISIONAL", "semi_state": "SEMI-STATE",
             # The Circuit finals (owner rule 2026-10): their own chip. The
             # Circuit semifinals are the Super Regionals, by name and lane.
             "circuit": "CIRCUIT",
             "super_regional": "SUPER REGIONAL", "epiregional": "EPIREGIONAL",
             "zonal": "ZONAL",
             "regional": "REGIONAL", "ward": "WARD", "sectional": "SECTIONAL"}
    # The sectional PHASE holds every cut round, but a multi-round Sectionals
    # OPENS WITH AREAS (owner rule — jhsaa.run_sectional): only the last round is
    # the one named Sectionals. The archive's round_names carry the split, so an
    # Area dual is recognised by its pairing sitting in an "Areas" round — never
    # by position in the schedule. Old archives (round_names all "Sectionals")
    # have no Areas rounds and keep the SECTIONAL tag everywhere.
    sec_names = sec_arc.get("round_names") or ()
    area_pairs = {frozenset((gm.get("home"), gm.get("away")))
                  for i, games in enumerate(sec_arc.get("rounds") or ())
                  if i < len(sec_names) and sec_names[i] == "Areas"
                  for gm in games}

    def _kind(d):
        k = _KIND.get(d["phase"], "DIST" if d["district"] else "INVITE")
        if k == "SECTIONAL" and frozenset((school, d["opp"])) in area_pairs:
            k = "AREA"
        return k
    kinds = [_kind(d) for d in sched]
    # A showcase dual names its event beside the tag, the way a State dual names its
    # bracket round — the two showcases are a different length, a different scoring
    # format and a different weekend, and the phase is what tells them apart.
    # The State/TOC bracket ROUND a dual belongs to, so the card can say "R32"
    # or "SF" beside the STATE tag rather than tagging five different rounds
    # identically. Read off the archived bracket (one appearance per round), not
    # inferred from the schedule's position.
    _SHORT = {"Championship": "Final", "Semifinals": "SF", "Quarterfinals": "QF",
              "Octofinals": "Octas", "Qualifiers Round": "Qualies",
              "First Round": "R1"}

    def _round_of(bracket):
        out = {}
        for rd in world.jhsaa_state_rounds(bracket or {}):
            nm = _SHORT.get(rd["name"]) or (f"R{rd['alive']}" if rd["name"].startswith("Round of")
                                            else rd["name"])
            for gm in rd["games"]:
                if school in (gm.get("home"), gm.get("away")):
                    other = gm["away"] if gm["home"] == school else gm["home"]
                    out[other] = nm
        return out
    state_round = _round_of(br)
    toc_round = _round_of((arc or {}).get("toc") or {})
    # ‼️ THE JV STATE ROUND, ON THE SAME IDEA AND WITH ITS OWN SHORT FORM. A JV card
    # that tagged five different rounds "JV STATE" tells the reader nothing about
    # which one, exactly as the varsity card would if it dropped its R32/QF/SF chip.
    # The labels are the ones the owner wrote (R20 · R16 · QF · SF · F); everything
    # else — reading the ROUND off the archived bracket rather than inferring it from
    # a schedule position — is `_round_of`'s, unchanged. One small row per page.
    _JV_SHORT = {"Championship": "F", "Semifinals": "SF", "Quarterfinals": "QF",
                 "Octofinals": "R16"}
    jv_ev = world.jhsaa_jv_state(w["id"], yr, g) or {}
    jv_round = {}
    for _key, _br in (("state", jv_ev.get("state")),
                      # An archive from the play-in build keeps its qualifying duals
                      # in a bracket of their own — read it too, or those rows lose
                      # their round while every other JV State row keeps one.
                      ("play_in", jv_ev.get("play_in"))):
        for rd in world.jhsaa_state_rounds(_br or {}):
            nm = _JV_SHORT.get(rd["name"]) or (f"R{rd['alive']}"
                                               if rd["name"].startswith("Round of")
                                               else rd["name"])
            for gm in rd["games"]:
                if school in (gm.get("home"), gm.get("away")):
                    other = gm["away"] if gm["home"] == school else gm["home"]
                    jv_round[other] = nm

    _SEEDS = {"TOC": toc_seeds, "STATE": seeds, "META": meta_seeds,
              "TOC QUALIFIER": _jh_seeds(((arc or {}).get("toc") or {}).get("qualifier") or {}),
              "STATE SPECIAL": sp_seeds, "CHALLENGE": ch_seeds,
              "CONFERENCE": cf_seeds,
              "SEMI-CONFERENCE": sc_seeds,
              "DIVISIONAL": dv_seeds,
              "SEMI-STATE": ss_seeds, "CIRCUIT": ci_seeds,
              "SUPER REGIONAL": sr_seeds, "EPIREGIONAL": epi_seeds,
              "ZONAL": pre_seeds,
              "REGIONAL": pre_seeds, "WARD": ward_seeds, "SECTIONAL": sec_seeds,
              "AREA": sec_seeds}

    awards = ((arc or {}).get("awards") or {}).get(sc.group) or {}
    # Family ties for this roster — the fingerprint resolved ONCE per page, never
    # inside the per-player comprehension below (`AAR-jhsaa-playup-fingerprint-
    # query-storm.md`: a memo is only as cheap as its key).
    fam_map = jh.families()
    # This program's codified cross-town rivals — resolved ONCE per page, beside the
    # family fingerprint and for the same reason. Deliberately UNCACHED: it is a pure
    # fold over the school list (measured 5 ms for the whole 912-program association,
    # against the roster builds this page already pays for), and a memo keyed on a
    # version fingerprint is how `AAR-jhsaa-playup-fingerprint-query-storm.md` happened.
    # The greedy cap is global, so there is no cheaper per-school answer to compute.
    rivals = jh.rival_map(list(schools.values()))
    # ‼️ WHO GOT HURT, ON THE ROSTER ITSELF (owner, 2026-09). The injury log was on
    # the player page and nowhere else, so the roster — the one surface where the
    # question is actually asked — could show a 92-OVR senior with five matches and
    # no explanation. That is not a hypothetical: sweeping the owner's 2075 save for
    # top-nine-by-OVR players who dressed for under a quarter of their team's duals
    # found exactly seven, and every one of the seven is a season-ending injury.
    # Without a mark on the row it reads as a lineup-selection fault, and it was
    # reported as one.
    #
    # ‼️ IT IS A SEASON LOG, NOT A LIVE STATUS, and it cannot be anything else: a
    # JHSAA season is simulated whole at the world's week 0, so by the time any page
    # renders it the season is over and nobody is currently hurt (owner: "that's
    # because the season runs and it's done so it would never persist"). So the row
    # says what happened — his assigned absence window, and whether it ended his
    # year — never "OUT" as though he were unavailable now.
    #
    # ONE query per page, folded per pid, beside the family fingerprint and for the
    # same reason: never inside the per-player comprehension below.
    # ‼️ `g` and `sc.name`, never the raw route arguments — `gender` may arrive as
    # "men"/"male" and `school` is the name that was ASKED for. The archive reader
    # expands `sc.name` through `known_names`, so renamed seasons are included.
    # CAPTAINS (owner rule 2026-09) — read off the archive, never re-derived:
    # `jhsaa.pick_captains` reads the ladder as it stood after the individual state
    # tournaments, so recovering it here would mean replaying them on the request
    # thread. One query per page, same as the injuries below.
    captain_pids, injury_pids = set(), {}
    if want_roster:
        captain_pids = set(world.jhsaa_captains(w["id"], yr, g).get(sc.name) or ())
        injury_pids = _jh_injury_badges(
            world.jhsaa_school_injuries(w["id"], yr, g, sc.name))
    honor_pids = {}
    # ‼️ A DOUBLES AWARD ROW HONOURS TWO ATHLETES (owner, 2027-08) — doubles
    # honours go to PAIRINGS. `jaw.row_pids` is the one place that knows how many
    # people a row names; matching on `row["pid"]` badged half of every pairing
    # and silently left the partner's roster line blank.
    def badge(row, label):
        if row and row.get("school") == school:
            for p in jaw.row_pids(row):
                honor_pids.setdefault(p, []).append(label)

    badge(awards.get("poy"), f"{sc.group} Player of the Year")
    for r in awards.get("all_state", ()):
        badge(r, jaw.slate_label(sc.group))
    for _rn, tier, r in jaw.region_rows((arc or {}).get("all_region")
                                        or awards.get("all_region")):
        badge(r, f"All-Region {tier}".strip())
    for dname, rs in (((arc or {}).get("all_district") or {}).get(sc.group) or {}).items():
        for r in rs:
            badge(r, "All-District")

    # The program's all-time top ten by career wins (owner request, 2026-08) —
    # the 4th honours tab. Singles and doubles COMBINED by the owner's explicit
    # rule ("no need to differentiate"); wins earned AT this school, so a
    # transfer appears with the wins they won wearing this shirt.
    #
    # ‼️ SCOPED TO THIS ONE PROGRAM (`jhsaa_program_wins`), not the whole-gender
    # `jhsaa_career_wins` fold the History boards use. This page needs exactly
    # one program's slice of that fold, so pulling the whole thing here meant
    # every school-page view — on ANY school — paid the cost of tallying every
    # archived line for the entire gender across every season. That scan grows
    # with total schools and years, which is why it read as "the school page
    # got slow after new schools were added" rather than a fixed one-time cost.
    career_wins = []
    for r in (world.jhsaa_program_wins(w["id"], g, school, salt) if hq == "records" else ()):
        career_wins.append({**r,
                            "span": (lambda f, l: str(f) if f == l
                                     else f"{f}–{str(l)[2:]}")(
                                world.display_year(r["first"]),
                                world.display_year(r["last"]))})

    trophy_banner = _jh_trophy_banner(hist["seasons"])

    # THE COACHING STAFF (owner spec 2026-09) — today's seats, with the staff's
    # effective value per attribute and who covers it. One read, this program only.
    import app.jhsaa_coaches as jc
    staff, head_coaches, heads_by_year = None, [], {}
    if hq in ("overview", "staff", "history"):
        jc.ensure_seated(w["id"], world.jhsaa_season_year(w), world.active_salt(seed))
    if hq in ("overview", "staff"):
        staff = jc.program_staff(w["id"], sc.ident, g, world.jhsaa_season_year(w))
    if hq == "history":
        # Every varsity HEAD coach in the program's history (owner, 2026-09) — the
        # History tab's coach column and panel. One indexed read each.
        head_coaches = jc.program_head_coaches(w["id"], sc.ident, g,
                                               world.jhsaa_season_year(w))
        heads_by_year = jc.program_heads_by_year(w["id"], sc.ident, g)
        import app.jhsaa_coy as _coy
        for y, labels in _coy.program_awards(w["id"], sc.ident, g).items():
            if y in heads_by_year:
                heads_by_year[y] = {**heads_by_year[y], "coy": labels}
    return {
        "found": True, "school": school, "gender": g, "year": yr, "years": years,
        "season_year": season_year, "is_current": bool(years) and yr == years[0],
        "staff": staff,
        "head_coaches": head_coaches,
        "heads_by_year": heads_by_year,
        # No longer fields a team in this sport — the page is a record, not a roster.
        # `last_season` is the season it is showing, which for a former program is the
        # last one they played.
        "former": former,
        "last_season": (hist["seasons"][0]["season_year"] if hist["seasons"] else None),
        "scope": _jh_scope(g, sc.group, list(jh.ROAD_GROUPS), yr, years, season_year, arc),
        # --- identity ---
        "mark": jh.mark(sc, 76), "city": sc.city, "county": sc.county, "area": sc.area,
        "locality": sc.locality,
        # An affiliate's real geography is `city`/`state`; `county`/`area` on
        # its row are internal district-draw clustering only and must never
        # render — see `School.state`'s docstring.
        "state": sc.state,
        "classification": sc.classification, "group": sc.group, "district": sc.district,
        "mascot": sc.mascot, "enrollment": sc.enrollment, "private": sc.private,
        # The ROAD class (owner rule 2026-09): 10B/11B for a private program from
        # the Non-Public split on, else its league class. The header shows it as a
        # second chip only when it differs.
        "road_group": road_g if arc else jh.road_group(sc, season_year),
        # THE OLD LEAGUE (owner rule 2026-09): the public league a private plays
        # once-each as non-conference duals. Empty on a public program.
        "old_group": sc.old_group, "old_league": sc.old_league,
        "slate_label": __import__("app.jhsaa_awards", fromlist=["slate_label"]).slate_label(sc.group),
        "colors": sc.colors,
        # --- this season ---
        "season": season,
        "record": (season or {}).get("record") or "0-0",
        "district_record": (season or {}).get("district_record") or "0-0",
        "place": (season or {}).get("place", 0),
        "state_rank": (season or {}).get("state_rank", 0),
        "state_seed": seeds.get(school, 0),
        "state_finish": (season or {}).get("state_finish", ""),
        "made_toc": (season or {}).get("made_toc", False),
        "toc_seed": (season or {}).get("toc_seed", 0),
        "toc_finish": (season or {}).get("toc_finish", ""),
        "schedule": [{**d, "date": dates[i], "lines": _jh_reported_lines(d),
                      "tiebreak": _jh_reported_tiebreak(d),
                      "kind": k, "opp_deco": _jh_deco(schools, d["opp"], 22),
                      "opp_seed": _SEEDS.get(k, {}).get(d["opp"], 0),
                      # ‼️ ONLY a BRACKET ROUND earns the second chip (owner, 2026-08).
                      # It carried the showcase KIND (Pod/Tiered) and the early
                      # window's 5S/2D shape too, and both restated what the reader
                      # already knew from the primary tag and the season: "I know what
                      # an invite and a showcase are, and I know all programs' early
                      # season games use 5/2". A chip that repeats its own row is noise.
                      # R32 / QF / SF stay, because which round a State dual was cannot
                      # be read off the row.
                      "round": (state_round if k == "STATE" else
                                toc_round if k == "TOC" else {}).get(d["opp"], ""),
                      # ‼️ A RIVALRY IS DERIVED, NOT ARCHIVED (owner rule 2026-09).
                      # `jh.are_rivals` is a question about the school list, so no
                      # column was added to `world_jhsaa_dual` — a card reads the same
                      # for a season played before the fixtures existed and one played
                      # after. It earns the second chip the bracket-round rule reserves
                      # because, unlike a showcase kind or the early window's shape, it
                      # is the one thing on the row a reader cannot infer from the row.
                      "rival": jh.are_rivals(school, d["opp"], rivals)}
                     for i, (d, k) in enumerate(zip(sched, kinds))],
        # The JV season — schedule and record only, no ranking or finish. `shape` is
        # on the row because the JV format is chosen per dual from what both sides
        # could dress.
        # ‼️ `_jh_reported_lines` HERE TOO. The archived score string is home-first and
        # a tennis set score is always written from the WINNER's side, so a JV box
        # score rendered raw reads backwards on every dual the away team won — the
        # exact fault `AAR-jhsaa-bracket-score-sides.md` records, one surface over.
        "jv_schedule": [{**d, "date": jv_dates[i], "lines": _jh_reported_lines(d),
                         "opp_deco": _jh_deco(schools, d["opp"], 22),
                         # Only a State dual earns the round chip — the same rule the
                         # varsity card follows: a regional or a league dual's round
                         # is already what its own tag says.
                         "round": (jv_round.get(d["opp"], "")
                                   if d.get("phase") == "jv_state" else "")}
                        for i, d in enumerate(jv_sched)],
        "jv_record": (f"{jv_w}-{jv_l}-{jv_t}" if jv_t else f"{jv_w}-{jv_l}") if
                     (jv_w + jv_l + jv_t) else "",
        "jv_wins": jv_w, "jv_losses": jv_l, "jv_ties": jv_t,
        "roster": [{"pid": p.pid, "name": p.name, "grade": p.grade,
                    # ‼️ THE FLAG WAS ALWAYS THERE AND NOTHING RENDERED IT. New-era
                    # cohorts have drawn ~10% non-US since 2026-08 (`_draw_name`'s
                    # Canada + international slices — 1,722 of 17,718 players in the
                    # owner's 2075 boys season), `p.country` is stamped on every
                    # one, and the college/coach/portal/GTT pages have shown flags
                    # all along. The JHSAA simply never passed the field.
                    "country": p.country,
                    "ovr": round(p.current_overall(), 1),
                    # Talent/potential visibility (owner request) — the ceiling and
                    # star rating were already computed by `Prospect` (the same
                    # methods the college recruit board reads), just never surfaced
                    # here. Pure display: no new simulation.
                    "ceiling": round(p.ceiling_estimate if isinstance(p, _jps.StoredPlayer)
                                     else jh.pot_display(p), 1),
                    "stars": p.star_rating(),
                    "str": p.str_value(),
                    "singles": "{}-{}".format(*lines.get(p.name, {}).get("s", (0, 0))),
                    "doubles": "{}-{}".format(*lines.get(p.name, {}).get("d", (0, 0))),
                    "honors": honor_pids.get(p.pid, []),
                    # What injury did to this player's season, if anything — the
                    # chip that explains a short record. See `injury_pids` above.
                    "injury": injury_pids.get(p.pid),
                    # Wore the C this season. From the naming point on, a captain
                    # dresses (`jhsaa._seat_captains`), so this also explains a
                    # lineup that the ladder alone does not.
                    "captain": p.pid in captain_pids,
                    # A recorded family tie, for the roster chip. `fam_map` is
                    # resolved ONCE above, never per player — `families()` reads an
                    # override fingerprint, which is a SQLite round trip.
                    "family": _family_row(fam_map, p.pid, p, roster)}
                   for p in roster],
        "honors": (season or {}).get("honors", []),
        "trophy_banner": trophy_banner,
        "history": hist,
        "career_wins": career_wins,
        # Every reclassification this program has been through (owner spec
        # 2026-09) — one line per committed move, oldest first.
        "reclass": _jh_reclass_lines(w["id"], school) if hq == "history" else [],
        # The program's graduates in college (owner spec 2026-11) — its own tab,
        # one page of careers, read only when that tab is on screen.
        "alumni": jhsaa_school_alumni(w["id"], g, sc, page) if hq == "alumni" else None,
    }


def jhsaa_reclass_view(seed: int, gender: str, group: str | None = None,
                       year: int | None = None) -> dict:
    """The reclassification page's model: the open proposal (if any), the cycle's
    knobs, and the section scope for the header."""
    import app.jhsaa as jh
    import app.jhsaa_reclass as rc
    import app.world as world
    base = jhsaa_scope_view(seed, gender, group, year)
    w = world.get_or_create(seed)
    cfg = rc.config()
    pend = rc.pending(w["id"])
    last = rc.last_cycle_year(w["id"])
    recent = rc.cycle_years(w["id"], cfg["cycle"])
    label = lambda ys: ", ".join(str(world.display_base_year() + y + 1) for y in ys) if ys else "—"
    return {**base,
            "pending": pend, "due": rc.due(w) if not pend else False,
            "config": cfg, "groups": list(rc.ALL_CLASSES),
            "pool_classes": {k: list(v) for k, v in rc.POOLS.items()},
            "all_schools": sorted(r["name"] for r in jh._rows()
                                  if r.get("girls") or r.get("boys")),
            "seasons_archived": len(rc.cycle_years(w["id"], 10_000)),
            "recent_label": label(recent),
            "last_label": (str(world.display_base_year() + last + 1) if last is not None else "never"),
            "cycle_label": (f"{label(pend['data']['years'])}" if pend else
                            f"every {cfg['cycle']} seasons")}


def jhsaa_portal_view(seed: int, gender: str, group: str | None = None,
                      year: int | None = None, district: str | None = None) -> dict:
    """The rising-freshman portal page (JHSAA rule 2100, `app/jhsaa_portal.py`):
    the open proposal — already built WITH the owner's edits — the players who
    had no V1 destination in reach, and the committed history.

    ‼️ SCOPED LIKE THE REST OF THE SECTION (owner review 2026-09): the page shows
    ONE gender and ONE classification, its rows grouped by ORIGIN DISTRICT — the
    classification → district hierarchy every other JHSAA surface reads in — never
    the whole association on one screen. The class rail carries only the three
    gated classes, since only their programs field early participants. The
    proposal itself is still ONE event: the commit button commits the whole
    slate, and the meta line says how much of it is in view.

    ‼️ ONE DISTRICT ON SCREEN (owner, 2026-09: "very long with too many items").
    The class's districts are a `<select>` switcher — the section's sibling-page
    idiom — and only the chosen league's movers and stays render; `district_index`
    carries every league's counts so the switcher reads as an index. The rows
    are the EDITED overlay (`jp.effective`): a drop or a redirect is laid over
    the stored proposal, never a rebuild of it."""
    import app.jhsaa as jh
    import app.jhsaa_portal as jp
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    pend = jp.pending(w["id"])
    moves, stays = [], []
    if pend:
        edits = pend.get("edits") or {}
        eff_moves, eff_stays = jp.effective(pend)
        for m in eff_moves:
            moves.append({**m, "dropped": False, "edited": m["pid"] in edits})
        for st in eff_stays:
            # a drop the last full build baked in has no edit left to undo by
            # overlay; `jp.edit(reset)` rebuilds for it, so it still gets the button
            stays.append({**st, "edited": st["pid"] in edits or bool(st.get("dropped"))})
    hist = jp.applied(w["id"])
    groups = list(jh.EARLY_CLASSES)
    mine = [m for m in moves if m["gender"] == g]
    mine_st = [s for s in stays if s["gender"] == g]
    if group not in groups:
        # the first gated class with anything to show for this gender, else the first
        group = next((c for c in groups
                      if any(r["from_class"] == c for r in mine + mine_st)), groups[0])
    in_view = [m for m in mine if m["from_class"] == group]
    st_view = [s for s in mine_st if s["from_class"] == group]
    districts: dict = {}
    for m in in_view:
        districts.setdefault(m["from_district"], {"district": m["from_district"],
                                                  "moves": [], "stays": []})["moves"].append(m)
    for st in st_view:
        districts.setdefault(st["from_district"], {"district": st["from_district"],
                                                   "moves": [], "stays": []})["stays"].append(st)
    hist_view = [m for m in hist if m["gender"] == g and m.get("from_class") == group]
    seasons = sorted({m["season"] for m in hist}, reverse=True)
    scope = _jh_scope(g, group, groups, yr, years, None, None)
    index = [{"district": k, "moves": len(districts[k]["moves"]),
              "stays": len(districts[k]["stays"])} for k in sorted(districts)]
    if district not in districts:
        district = next((d["district"] for d in index if d["moves"]),
                        index[0]["district"] if index else None)
    return {"gender": g, "group": group, "groups": groups, "year": yr, "years": years,
            "scope": scope, "pending": pend, "moves": moves, "stays": stays,
            "kept": len(moves), "in_view": len(in_view), "stays_in_view": len(st_view),
            "district": districts.get(district), "district_index": index,
            "class_counts": {c: sum(1 for m in mine if m["from_class"] == c) for c in groups},
            "due": (jp.due(w) if not pend else False),
            "season": pend["season"] if pend else jp.upcoming_season(w),
            "history": hist_view[-200:][::-1], "history_seasons": seasons,
            "history_total": len(hist), "history_in_view": len(hist_view),
            "tier_label": {"county": "same county", "area": "same area",
                           "neighbor": "neighbouring area"}}


def jhsaa_realignments_view(seed: int, gender: str, group: str | None = None,
                            cycle: int | None = None) -> dict:
    """The Realignments page: the INDEX of committed cycles (one line each) and
    ONE cycle in full — the one whose season year is `cycle`, else the newest.
    ‼️ Never every cycle's moves at once (owner rule 2026-09): a cycle is ~400
    rows on a real save and the page would grow by that every four seasons.
    `matrix` is the selected cycle's from → to counts, the summary a reader
    gets before opening the move list."""
    import collections
    import os
    import app.jhsaa as jh
    import app.jhsaa_reclass as rc
    import app.world as world
    base = jhsaa_scope_view(seed, gender, group)
    w = world.get_or_create(seed)
    index = rc.cycle_index(w["id"])
    sel = None
    if index:
        pick = next((c for c in index if c["season_year"] == cycle), None) or index[0]
        sel = rc.cycle(w["id"], pick["year"])
    matrix = []
    if sel:
        pairs = collections.Counter((m["from_cls"], m["to_cls"]) for m in sel["moves"])
        order = {g: i for i, g in enumerate(rc.ALL_CLASSES)}
        matrix = [{"from_cls": a, "to_cls": b, "n": n}
                  for (a, b), n in sorted(pairs.items(),
                                          key=lambda kv: (order.get(kv[0][0], 99),
                                                          order.get(kv[0][1], 99)))]
    repo = os.path.dirname(os.path.dirname(os.path.dirname(jh._DATA)))   # data/jhsaa/schools.json
    ledger = os.path.relpath(rc.ledger_dir(), repo)
    return {**base, "cycles": index, "selected": sel, "matrix": matrix,
            "groups": list(jh.GROUPS), "ledger_dir": ledger}


def jhsaa_district_view(seed: int, gender: str, group: str, district: str,
                        year: int | None = None) -> dict:
    """A district — high school's conference. Member schools with their standing, the
    league's own results, its champion, its All-District team, and the way through to
    every program in it.

    A district is identified by (CLASSIFICATION, name) and never by name alone: the
    JHSAA reuses its geographic district names at every level, so "Halbrook Basin
    District" is five different leagues in five different classes. The archive is keyed
    `standings[group][district]` for exactly that reason — key it the same way here or
    a 7A page quietly serves the 3A-1A league of the same name."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    grp = group
    members = [s for s in jh.load_schools(g)
               if s.district == district and s.group == grp]
    if not members:
        return {"found": False, "district": district, "group": grp, "gender": g}
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    schools = _jh_schools(g)
    br = ((arc or {}).get("brackets") or {}).get(grp) or {}
    seeds = _jh_seeds(br)
    rows = (((arc or {}).get("standings") or {}).get(grp) or {}).get(district) or []
    ranking = {r["school"]: r["rank"] for r in world.jhsaa_group_ranking(arc or {}, grp)}
    names = {s.name for s in members}

    standings = [{**_jh_deco(schools, r["school"], 26), "record": r.get("record", ""),
                  "drecord": r.get("drecord", ""), "place": r.get("place", 0),
                  "pf": r.get("pf") or 0.0, "pa": r.get("pa") or 0.0,
                  "rank": ranking.get(r["school"], 0), "seed": seeds.get(r["school"], 0),
                  "state_finish": world.jhsaa_state_result(br, r["school"])["finish"]}
                 for r in rows]
    # League results: read each member's card once and keep the duals played INSIDE the
    # district, de-duplicated by taking only the home side's copy of each meeting.
    results = []
    for s in members:
        for i, d in enumerate(world.jhsaa_schedule(w["id"], yr, g, s.name)):
            if d.get("district") and d.get("home") and d["opp"] in names:
                results.append({"home": s.name, "away": d["opp"], "pf": d["pf"],
                                "pa": d["pa"], "won": d["won"],
                                "home_deco": _jh_deco(schools, s.name, 20),
                                "away_deco": _jh_deco(schools, d["opp"], 20),
                                "order": i})
    results.sort(key=lambda r: (r["order"], r["home"]))
    # A 12-team double round-robin is 132 duals — as a flat list that is the longest,
    # least readable thing on the page. The league's shape is a HEAD-TO-HEAD GRID:
    # every team against every other, the season series in the cell. Columns are the
    # standings positions, so the header stays narrow however long the names are.
    series: dict = {}
    for r in results:
        a, b = r["home"], r["away"]
        series.setdefault((a, b), [0, 0])[0 if r["won"] else 1] += 1
        series.setdefault((b, a), [0, 0])[1 if r["won"] else 0] += 1
    order = [r["name"] for r in standings]
    grid = []
    for row in standings:
        cells = []
        for i, opp in enumerate(order, 1):
            w, l = series.get((row["name"], opp), (0, 0))
            cells.append({"pos": i, "opp": opp, "self": opp == row["name"],
                          "record": f"{w}-{l}" if (w or l) else "",
                          "swept": bool(w and not l), "lost": bool(l and not w)})
        grid.append({"team": row, "cells": cells})
    return {
        "found": True, "district": district, "gender": g, "group": grp, "year": yr,
        "years": years, "season_year": (arc or {}).get("season_year"),
        "scope": _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years,
                           (arc or {}).get("season_year"), arc),
        "ready": bool(arc), "standings": standings,
        "champion": standings[0] if standings else None,
        "results": results, "grid": grid,
        "all_district": (((arc or {}).get("all_district") or {}).get(grp) or {}).get(district, []),
        "members": [_jh_deco(schools, s.name, 26) for s in sorted(members, key=lambda s: s.name)],
        "qualifiers": [r for r in standings if r["seed"]],
        # The two JV individual qualifying brackets this league plays. Named
        # from the module rather than typed, so a rename moves them here too.
        "jv_brackets": [(f, _jvi().BRACKET_NAMES[f]) for f in _jvi().BRACKETS],
        "peers": sorted({s.district for s in jh.load_schools(g) if s.group == grp}),
    }


def jhsaa_districts_view(seed: int, gender: str, group: str | None = None,
                         year: int | None = None) -> dict:
    """Every district in one classification — the way into the league layer, so high
    school has the browse structure the college side gets from its conferences."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    grp = group if group in jh.ROAD_GROUPS else jh.ROAD_GROUPS[0]
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    schools = _jh_schools(g)
    br = ((arc or {}).get("brackets") or {}).get(grp) or {}
    seeds = _jh_seeds(br)
    rows = []
    for dname, members in sorted(jh.districts(g, grp).items()):
        table = (((arc or {}).get("standings") or {}).get(grp) or {}).get(dname) or []
        champ = table[0] if table else None
        rows.append({
            "district": dname, "members": len(members),
            "champion": _jh_deco(schools, champ["school"], 24) if champ else None,
            "record": (champ or {}).get("record", ""),
            "drecord": (champ or {}).get("drecord", ""),
            "qualifiers": [{**_jh_deco(schools, r["school"], 20), "seed": seeds[r["school"]]}
                           for r in table if r["school"] in seeds],
        })
    return {"ready": bool(arc), "gender": g, "group": grp, "groups": list(jh.ROAD_GROUPS),
            "year": yr, "years": years,
            "season_year": (arc or {}).get("season_year", world.jhsaa_season_year(w)),
            "scope": _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years,
                               (arc or {}).get("season_year")),
            "districts": rows}


def jhsaa_realism_view(seed: int, gender: str, group: str | None = None,
                       year: int | None = None, bands: bool = False) -> dict:
    """SCORELINE REALISM — the season on screen's set scores against the SEASON
    BEFORE IT, with the real Oregon HS figures beside them as a baseline (owner
    rule 2026-09; the page opened in 2026-08 as a fit against Oregon as a
    TARGET, which the banded matchup curve has since superseded). Two pure folds
    over `world_jhsaa_dual` (`world.jhsaa_scoreline_realism`, memoised per
    season) composed by `world.scoreline_compare` — nothing is simulated on the
    request.

    "Previous" is the next-older ARCHIVED season relative to the one selected,
    so the season switcher walks the comparison back through the save; on the
    oldest season there is nothing to compare against and the view says so.

    `bands` adds the BY-OVR-GAP-BAND comparison (`world.jhsaa_gap_bands` ×2,
    `world.gap_bands_compare`) — the check a matchup-curve change actually shows
    up in. It rebuilds every roster of both seasons to resolve the archive's
    names to OVRs (~20 s cold), so the ROUTE runs it through a deferred job
    first and this view only reads the memo back; never pass `bands=True` from
    a request thread that has not done that.

    Class-BLIND like the Title Board: the shape is association-wide (the real
    data is near-uniform across classes); `group` rides for the scope bar's
    memory alone."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)          # newest first
    yr = (years[0] if years else w["year"]) if year is None else year
    grp = group if group in jh.GROUPS else jh.GROUPS[0]
    data = None
    band_data = None
    prev_yr = None
    if years and yr in years:
        i = years.index(yr)
        prev_yr = years[i + 1] if i + 1 < len(years) else None
        cur = world.jhsaa_scoreline_realism(w["id"], yr, g)
        prev = (world.jhsaa_scoreline_realism(w["id"], prev_yr, g)
                if prev_yr is not None else None)
        data = world.scoreline_compare(cur, prev)
        if bands:
            salt = world.active_salt(seed)
            bc = world.jhsaa_gap_bands(w["id"], yr, g, salt)
            bp = (world.jhsaa_gap_bands(w["id"], prev_yr, g, salt)
                  if prev_yr is not None else None)
            band_data = world.gap_bands_compare(bc, bp)
    return {"ready": bool(years), "gender": g, "years": years, "year": yr,
            "bands": bands, "band_data": band_data,
            "prev_year": prev_yr,
            "season_label": world.display_base_year() + yr + 1,
            "prev_label": (world.display_base_year() + prev_yr + 1
                           if prev_yr is not None else None),
            "data": data,
            "scope": _jh_scope(g, grp, list(jh.GROUPS), yr, years, None, None)}


def jhsaa_titles_view(seed: int, gender: str, group: str | None = None,
                      year: int | None = None) -> dict:
    """THE TITLE BOARD: one row per program, one column per thing there is to win —
    the TOC, the State event's finishes, and every round of the road to it.

    It sits beside the champions grid under History because it answers the other half
    of that question: the grid is "who won 9A in 2035", this is "what has this program
    ever won". Both are folds over the SAME archive (`world.jhsaa_title_board`) —
    there is no store here to disagree with the season pages.

    The whole board ships in one page and sorts/filters in the browser: ~860 rows of
    twenty small integers is a table, not a paginated query, and the reason the page
    exists at all is to be sorted and scanned.
    """
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    # ‼️ THE BOARD IS ALL-TIME, AND IT STILL CARRIES THE SEASON. Nothing here is
    # scoped to one year — that is the point of a career table — but the scope bar's
    # season control now keeps you on the page you are on, so a view that rebuilt its
    # scope on the newest season would snap the dropdown back the moment it was used.
    # The season is scope memory for the way out; the page says the table is all-time.
    yr = (years[0] if years else w["year"]) if year is None else year
    grp = group if group in jh.GROUPS else jh.GROUPS[0]
    board = world.jhsaa_title_board(w["id"], g)
    schools = _jh_schools(g)
    rows = []
    for r in board["rows"]:
        s = schools.get(r["school"])
        rows.append({**r, "mark": jh.mark(s, 20) if s else "",
                     "city": s.city if s else "", "county": s.county if s else "",
                     "district": s.district if s else "",
                     # The class filter reads the class the program LAST PLAYED IN as
                     # archived — a reclassified or playing-up program is where the
                     # association put it that season, not where its enrollment says.
                     "q": " ".join((r["school"], r["group"],
                                    s.city if s else "", s.county if s else "",
                                    s.district if s else "")).lower()})
    return {"ready": bool(years), "gender": g, "group": grp, "groups": list(jh.GROUPS),
            "years": years,
            "seasons": len(years),
            "stages": [{"key": short, "label": lbl}
                       for _n, short, lbl in world.jhsaa_title_stages()],
            "state_cols": [{"key": k, "label": lbl}
                           for k, lbl in world.JH_STATE_COLUMNS],
            "rows": rows, "total": len(rows),
            "scope": _jh_scope(g, grp, list(jh.GROUPS), yr, years, None, None)}


#: The school directory's views. The first two are the OSAA's two schools pages —
#: /schools/counties and /schools/classifications-districts — which is the model the
#: owner asked for; A–Z is the third question a directory gets asked.
JH_DIRECTORY_MODES = (("county", "By County"),
                      ("class", "Classifications & Leagues"),
                      ("az", "A–Z"))


def jhsaa_schools_view(seed: int, gender: str, mode: str = "county",
                       group: str | None = None, year: int | None = None) -> dict:
    """EVERY program in the association, in one browsable page.

    The section had no directory: to find a program by where it is or what class it
    plays in you opened Rankings — one classification at a time, ranked on TOSS — and
    ctrl-F'd it. So this reads the SCHOOL LIST and nothing else: no archive, no
    standings, no rating. That is deliberate and not a gap — a directory answers
    "which programs are there and where", it is available before a season has been
    played, and every row links to the program page where the results live.

    Three groupings of ONE list (`JH_DIRECTORY_MODES`), never three pages: the same
    rows regrouped. Every row also carries a lower-cased `q` haystack — name, town,
    locality, county, area, league, class — because the filter box on the page is the
    thing replacing ctrl-F, and ctrl-F could only ever match the name.
    """
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    grp = group if group in jh.GROUPS else jh.GROUPS[0]
    mode = mode if mode in dict(JH_DIRECTORY_MODES) else JH_DIRECTORY_MODES[0][0]

    rows = []
    for s in jh.load_schools(g):
        r = {"name": s.name, "mark": jh.mark(s, 22), "city": s.city,
             "locality": s.locality, "county": s.county, "area": s.area,
             "classification": s.classification, "group": s.group,
             "district": s.district, "enrollment": s.enrollment,
             "private": s.private, "plays_up": s.plays_up, "state": s.state}
        # ‼️ AN AFFILIATE SHOWS ITS REAL CITY/STATE, NEVER ITS INTERNAL
        # CLUSTERING GEOGRAPHY. `s.area`/`s.county` on an affiliate exist only
        # so district/league draws have something to sort on and must never
        # reach a page — see `School.state`'s docstring.
        r["where"] = (f"{s.city}, {s.state}" if s.state else
                      (f"{s.locality}, {s.city}" if s.locality else s.city))
        r["q"] = " ".join((s.name, s.city, s.state, s.locality, s.county, s.area,
                           s.district, s.group, s.classification)).lower()
        rows.append(r)

    # A section is (heading, meta, subsections). A flat grouping carries one unnamed
    # subsection so the template has ONE shape to render whatever the mode is.
    def _flat(key_of, meta_of, order):
        buckets: dict = {}
        for r in rows:
            buckets.setdefault(key_of(r), []).append(r)
        return [{"key": k, "meta": meta_of(k, v), "n": len(v),
                 "subs": [{"key": "", "rows": sorted(v, key=lambda x: x["name"])}]}
                for k, v in sorted(buckets.items(), key=order)]

    if mode == "county":
        # Out-of-state affiliates group under one "Out of State" heading —
        # each row already shows its own real city/state (`r["where"]`), so
        # the section meta stays blank rather than naming one state for a
        # bucket that spans several. Never their internal-clustering
        # county/area, which is never shown, per `School.state`'s rule.
        by_area = {r["county"]: r["area"] for r in rows if not r["state"]}
        sections = _flat(lambda r: "Out of State" if r["state"] else r["county"],
                         lambda k, v: "" if k == "Out of State" else by_area.get(k, ""),
                         lambda kv: ("~" if kv[0] == "Out of State" else by_area.get(kv[0], ""), kv[0]))
    elif mode == "az":
        sections = _flat(lambda r: (r["name"][:1] or "#").upper(),
                         lambda k, v: "", lambda kv: kv[0])
    else:
        # ‼️ A LEAGUE IS `(classification, name)` — the association reuses its league
        # names across classes, so a district heading only means anything under the
        # class it sits in. That is exactly why this mode nests rather than listing
        # leagues flat.
        order = {gp: i for i, gp in enumerate(jh.GROUPS)}
        buckets: dict = {}
        for r in rows:
            buckets.setdefault(r["group"], {}).setdefault(r["district"], []).append(r)
        sections = []
        for gp in sorted(buckets, key=lambda x: order.get(x, 99)):
            subs = [{"key": d, "rows": sorted(v, key=lambda x: x["name"])}
                    for d, v in sorted(buckets[gp].items())]
            sections.append({"key": gp, "meta": f"{len(subs)} leagues",
                             "n": sum(len(s["rows"]) for s in subs), "subs": subs})

    return {"ready": True, "gender": g, "group": grp, "groups": list(jh.GROUPS),
            "year": yr, "years": years, "mode": mode,
            "modes": [{"key": k, "label": lbl} for k, lbl in JH_DIRECTORY_MODES],
            "sections": sections, "total": len(rows),
            # Affiliate `county` values are internal clustering geography, never
            # real Jefferson counties -- excluded from the header count.
            "counties": len({r["county"] for r in rows if not r["state"]}),
            "season_year": world.jhsaa_season_year(w),
            "scope": _jh_scope(g, grp, list(jh.GROUPS), yr, years, None, None)}


def _family_row(fam_map: dict, pid: str, p=None, roster=()) -> dict | None:
    """The compact family tie a roster row shows — label plus the other members.
    Reads a PRE-RESOLVED map; it never resolves the override fingerprint itself.
    With no authored family, a GENERATED sibling tie (`p.jhsaa["sibling"]`, or a
    roster-mate whose tie points at `p`) makes the same chip off the roster alone."""
    hit = fam_map.get(pid)
    if hit:
        _fid, fam = hit
        return {"label": fam.get("label", ""),
                "others": [m for m in (fam.get("members") or []) if m.get("pid") != pid]}
    if p is None:
        return None
    others = []
    if p.jhsaa.get("sibling"):
        others.append({"pid": p.jhsaa["sibling"], "name": p.jhsaa.get("sibling_name", ""),
                       "school": p.jhsaa.get("sibling_school", ""),
                       "gender": p.jhsaa.get("sibling_gender", "")})
    others += [{"pid": q.pid, "name": q.name, "school": q.high_school, "gender": ""}
               for q in roster if q.jhsaa.get("sibling") == pid]
    if not others:
        return None
    return {"label": p.name.split(" ", 1)[-1], "others": others}


#: Grade -> class year, the name a results line calls a player by. The same four
#: labels the college side already uses (`scout_intel._CLASS_ORD`); high school has
#: no fifth year, so there is no RS- case to strip here.
# 7th/8th: early participation (JHSAA rule 2100) — named by grade, there is no class year.
_JH_CLASS_YEAR = {7: "7th", 8: "8th", 9: "Fr", 10: "So", 11: "Jr", 12: "Sr"}


def _jh_years_abbr(years: list[int]) -> str:
    """Season years as the header chips abbreviate them: "'42" or "'42, '43"."""
    return ", ".join(f"'{y % 100:02d}" for y in years)


def _jh_honor_chips(seasons: list[dict]) -> list[dict]:
    """The header's honour chips: ONE chip per distinct honour, listing every
    season year it was won (abbreviated), most recent honour first — `seasons`
    arrives newest-first, so first appearance keeps that convention. `gold` is
    the chip's emphasis, decided here rather than by substring-matching in the
    template."""
    merged: dict[str, list[int]] = {}
    for s in seasons:
        for h in s["honors"]:
            merged.setdefault(h, []).append(s["season_year"])
    return [{"text": h, "years": _jh_years_abbr(sorted(ys)),
             "gold": "Player of the Year" in h}
            for h, ys in merged.items()]


def _jh_title_chips(seasons: list[dict]) -> list[str]:
    """Individual state TITLE chips — "2041 4A No. 1 Singles State Champion",
    oldest first. A repeat of the same title (same class + flight) collapses
    onto one chip with abbreviated years ("'41, '43 4A No. 1 Singles State
    Champion"), matching the honour chips' year-merging."""
    merged: dict[tuple[str, str], list[int]] = {}
    for s in sorted(seasons, key=lambda s: s["year"]):
        for r in s["individuals"]:
            if r["champion"]:
                merged.setdefault((r["group"], r["flight_name"]),
                                  []).append(s["season_year"])
    return [(f"{ys[0]} {grp} {fl} State Champion" if len(ys) == 1
             else f"{_jh_years_abbr(ys)} {grp} {fl} State Champion")
            for (grp, fl), ys in merged.items() for ys in [sorted(ys)]]


def jhsaa_player_view(seed: int, gender: str, school: str, pid: str) -> dict:
    """One high-school player's whole career at a program: four seasons, what they
    did in each, and the honours that came with them.

    Resolved by PID, not by name — a pid is stable across all four years (it keys on
    the year the player entered and their seat), so it survives two players sharing a
    name and it matches the award rows straight off. Careers are rebuilt rather than
    stored, which is why an archived season can show the team that played it."""
    import app.jhsaa as jh
    import app.jhsaa_individuals as ji
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    # A player's card outlives their program: same fallback as `jhsaa_school_view`,
    # so a school dropping the sport does not take every player who ever played
    # there down with it.
    sc = jh.former_school(school, g)
    if sc is None:
        return {"found": False, "school": school, "gender": g}
    salt = world.active_salt(seed)
    years = world.jhsaa_years(w["id"], g)
    # ‼️ A CAREER CAN SPAN TWO SCHOOLS. A transferred pid is generated from its
    # ORIGIN school's identity (`build_roster`'s own transfer handling), so it
    # sits on the origin's roster every year BEFORE the move and the
    # destination's roster every year AT/AFTER it — never the URL's `school`
    # alone for the whole career. Reading every season off the fixed `sc` (the
    # old behaviour) silently DROPPED every pre-transfer season from the page
    # entirely whenever you viewed the player at their new school, and every
    # post-transfer season when viewed at their old one — not a missing label,
    # missing rows. `moved` resolves the (at most one) transfer this pid has;
    # `_school_for_year` below picks origin vs destination per season.
    moved = jh.transfer_for(pid)
    # ‼️ A CAREER CAN HOLD SEVERAL MOVES — a third school, or a move back to the
    # first. `jh.transfer_school` is the ONE authority on where a player is in a
    # given season (`build_roster` asks it too), so the card and the roster cannot
    # disagree about which school a season belonged to. This used to branch on a
    # single stored move, which is why erasing one silently re-attributed the
    # seasons played under it and zeroed their results.
    by_name = {s.name: s for s in jh.load_schools(g)}

    def _school_for_year(season_year):
        if not moved:
            return sc
        # A school on either end of a transfer may itself have stopped sponsoring
        # since, so this resolves through the same fallback the page came in on.
        where = jh.transfer_school(moved, season_year)
        return by_name.get(where) or jh.former_school(where, g) or sc

    # Per-school ledgers, built lazily and cached by school name — a two-school
    # career needs both, a one-school career needs only the one it always did.
    _team_by_year_cache: dict[str, dict] = {}
    def _team_by_year(sch_name):
        hit = _team_by_year_cache.get(sch_name)
        if hit is None:
            hit = {r["year"]: r for r in world.jhsaa_school_seasons(w["id"], g, sch_name)}
            _team_by_year_cache[sch_name] = hit
        return hit

    seasons, player, first_seen = [], None, None
    for yr in years:
        arc = world.get_jhsaa(w["id"], yr, g)
        if not arc:
            continue
        season_year = arc.get("season_year") or world.jhsaa_season_year(w)
        yr_sc = _school_for_year(season_year)
        roster = jh.build_roster(yr_sc, season_year, salt)
        hit = next((p for p in roster if p.pid == pid), None)
        if hit is None:
            continue                       # not enrolled that year (pre-9th, or graduated)
        if player is None:
            player = hit
            # GENERATED siblings, resolved from the first season the player was
            # actually enrolled and the school the card resolved for it (a former
            # program, a renamed one, or a transfer stop) — never the current
            # school list by display name, and never the latest season, which a
            # graduated player is not on.
            first_seen = (yr_sc, season_year)
        sched = world.jhsaa_schedule(w["id"], yr, g, yr_sc.name)
        # `sched` is both levels; every reader scopes itself by `level`.
        rec = _jh_line_records(sched).get(hit.name, {"s": [0, 0], "d": [0, 0]})
        slots = _jh_slot_records(sched).get(hit.name, {})
        # ‼️ THE PLAYER'S OWN JV RECORD, off the same lines the varsity one comes from —
        # NOT `jhsaa_jv_player_record`, which is the TEAM's result in the duals they
        # dressed for. That is what the JV column showed first and it read as nonsense
        # on a career card: a kid who dressed for every JV dual carried "15-3-1", the
        # program's record, beside his own 2-1 in singles. A record next to a person's
        # name has to be that person's.
        jrec = _jh_line_records(sched, "jv").get(hit.name, {"s": [0, 0], "d": [0, 0]})
        jslots = _jh_slot_records(sched, "jv").get(hit.name, {})
        # ‼️ TWO ARCHIVE GENERATIONS, AND ONLY ONE HAS COURTS. JV rows written before
        # the box score carry `played` (who dressed) and an EMPTY `lines`, so reading
        # the per-court record alone reports 0-0 for a kid who played a full JV season
        # — which silently drops the JV column and both JV tabs off his card, since
        # they are gated on having any. `played` is the fallback: it cannot say which
        # court, but it can say they were there. A save only gains courts for seasons
        # simulated after that commit; the archive is written once and never rewritten.
        jv_dressed = sum(world.jhsaa_jv_player_record(sched, hit.name))
        # ‼️ THE INJURY LOG — this player's own varsity injuries this season, off
        # the archive `world_jhsaa_injury` (owner rule 2026-08, ported off the
        # college model). JV never carries one — see `jhsaa.TeamSeason`.
        injuries = [r for r in world.jhsaa_school_injuries(w["id"], yr, g, yr_sc.name)
                   if r["pid"] == pid]
        aw = (arc.get("awards") or {}).get(yr_sc.group) or {}
        # Both `all_district` and `all_region` live on the SEASON rather than in a
        # class's slate — the district because it is keyed (class, name), the
        # region because it is class-blind — so both are merged in here.
        honors = jh.honors_for(pid, {
            **aw,
            "all_district": (arc.get("all_district") or {}).get(yr_sc.group, {}),
            "all_region": arc.get("all_region") or aw.get("all_region") or {},
        }, yr_sc.group)
        team = _team_by_year(yr_sc.name).get(yr)
        w_, l_ = rec["s"][0] + rec["d"][0], rec["s"][1] + rec["d"][1]
        seasons.append({
            "year": yr, "season_year": season_year, "grade": hit.grade,
            "class": str(hit.grade),
            # The CLASS YEAR, which is what a results line names a player by — the
            # ledger's bare grade number is a different thing and both are kept.
            "class_year": _JH_CLASS_YEAR.get(hit.grade, str(hit.grade)),
            "school": yr_sc.name, "school_mark": jh.mark(yr_sc, 20),
            "transferred": bool(moved) and yr_sc.name != school,
            "ladder": next((i for i, p in enumerate(roster, 1) if p.pid == pid), 0),
            "ovr": round(hit.current_overall(), 1), "str": hit.str_value(),
            "singles": "{}-{}".format(*rec["s"]), "doubles": "{}-{}".format(*rec["d"]),
            "record": f"{w_}-{l_}", "wins": w_, "losses": l_,
            "honors": honors, "team": team, "slots": slots,
            # THE INDIVIDUAL STATE TOURNAMENTS — the flight entered and how far they
            # got, read straight off the archived draw. ‼️ NOT a match log (owner,
            # 2026-08: "not sure it's necessary to keep a log of those on the player
            # page"): the season's dual card is already the log, and what a reader
            # wants from a state tournament is the FINISH. Deliberately kept OUT of
            # `record`/`singles`/`doubles` — those are the player's DUAL record, and
            # an individual title is a different competition, not more of that one.
            "individuals": world.jhsaa_individual_results(
                w["id"], yr, g, yr_sc.group, pid),
            # THE PLAYER'S OWN JV record, per court, on exactly the varsity terms —
            # so "did this kid play JV, and how did they do" is answerable from the
            # ledger and the flight box drills into WHERE. Never summed into `record`:
            # JV is a separate competition, not more of the varsity season.
            "jv_slots": jslots,
            "jv_singles": "{}-{}".format(*jrec["s"]),
            "jv_doubles": "{}-{}".format(*jrec["d"]),
            "jv": (f"{jrec['s'][0] + jrec['d'][0]}-{jrec['s'][1] + jrec['d'][1]}"
                   if any(jrec["s"] + jrec["d"]) else ""),
            # A bare count, shown only where the courts were never archived — "19" and
            # "13-1" read as different things, which is right: one is how many they
            # played, the other how they did.
            "jv_dressed": jv_dressed,
            "jv_matches": sum(jrec["s"]) + sum(jrec["d"]),
            "injuries": injuries,
        })
    if player is None:
        return {"found": False, "school": school, "gender": g, "pid": pid}
    seasons.sort(key=lambda s: -s["year"])
    # Flight box wants OLDEST-first rows (freshman year on top, like the college
    # career-record box), so it's built before `seasons` above sorts newest-first
    # for the ledger table.
    _by_year = sorted(seasons, key=lambda s: s["year"])
    flights = _jh_flight_box(_by_year)
    # The JV box floors at 0 — it shows the courts actually played and no more, because
    # the JV format is elastic and there is no canonical set of flights to hold open.
    jv_flights = _jh_flight_box(_by_year, key="jv_slots", min_s=0, min_d=0)
    wins = sum(s["wins"] for s in seasons)
    losses = sum(s["losses"] for s in seasons)
    # WHERE THEY WENT (owner rule 2026-11): the finished college line, if this
    # player graduated among their class's tracked seniors. One indexed read.
    from app import jhsaa_college as _jcol
    _cconn = world._db()
    try:
        college = _jcol.line_for(_cconn, w["id"], pid, salt,
                                 fill=world.tracks_alumni(seed))
    finally:
        _cconn.close()
    return {
        "found": True, "school": school, "gender": g, "pid": pid, "name": player.name,
        "college": _alum_display(college) if college else None,
        "country": player.country,
        "hometown": player.hometown, "grade": player.grade,
        "ovr": round(player.current_overall(), 1),
        "ceiling": round(jh.pot_display(player), 1),
        "stars": player.star_rating(),
        "mark": jh.mark(sc, 44), "group": sc.group, "district": sc.district,
        "classification": sc.classification, "city": sc.city,
        "locality": sc.locality, "state": sc.state,
        "scope": _jh_scope(g, sc.group, list(jh.GROUPS),
                           years[0] if years else 0, years, None, None),
        "seasons": seasons, "record": f"{wins}-{losses}", "wins": wins, "losses": losses,
        "generated": (jh.generated_siblings(first_seen[0], first_seen[1], pid, salt)
                      if first_seen else []),
        # ‼️ HONOUR CHIPS ARE MERGED BY HONOUR, WITH THEIR YEARS (owner rule
        # 2026-08). The flat concatenation printed "All-State First Team (1A)"
        # once per season it was won, which read as a duplicate — they were
        # different YEARS rendered without one. One chip per distinct honour,
        # carrying every year it was won, abbreviated ("'42, '43"). Structured
        # here, never string-parsed in the template. `honors_total` keeps the
        # per-season count the Career metric always showed.
        "honors": _jh_honor_chips(seasons),
        "honors_total": sum(len(s["honors"]) for s in seasons),
        "flights": flights,
        # The JV column and the JV flight box are shown only for a career that HAS one,
        # so a save archived before the JV season — or a player who never dressed for
        # one — does not get a column of dashes on every row.
        "jv_flights": jv_flights,
        # The State Tournament Results section, newest season first, and shown only
        # for a career that HAS one — a save archived before the event existed does
        # not get an empty panel on every player.
        "individuals": [{**s_, "season": s} for s in seasons
                        for s_ in s["individuals"]],
        "any_individual": any(s["individuals"] for s in seasons),
        # THE INJURY LOG, newest season first (same fold as `individuals`) — a
        # career from before the model existed just shows none, which is honest.
        "injuries": [{**i, "season": s} for s in seasons for i in s["injuries"]],
        "any_injuries": any(s["injuries"] for s in seasons),
        "section_icon": ji.SECTION_ICON,
        "individual_titles": sum(1 for s in seasons for r in s["individuals"]
                                 if r["champion"]),
        # HEADER CHIPS — one per individual state TITLE, ever (owner, 2026-08).
        # Champion = the archived draw's own predicate (`tag == "CHAMP"`, already
        # folded into `r["champion"]`), and `individuals` includes the mixed event
        # (gender 'mixed') by `jhsaa_individual_results`'s own query — so a mixed
        # title chips like any other. Phrased year · class at the time · flight ·
        # "State Champion", oldest first; rendered BEFORE `honors` and in gold,
        # because a title outranks a selection. A REPEAT of the same title (same
        # flight, same class) collapses onto one chip with its years abbreviated,
        # the same rule the honour chips use.
        "title_chips": _jh_title_chips(seasons),
        "any_jv": any(s["jv"] or s["jv_dressed"] for s in seasons),
        "jv_matches": sum(s["jv_matches"] for s in seasons),
        # For the transfer form — the identity a `set_jhsaa_transfer` row is keyed on.
        "entry_year": player.entry_year,
        # THE OWNER'S COACH READ (owner spec 2026-09) — the standing offset, if any.
        "read_override": __import__("app.overrides", fromlist=["x"]).get_jhsaa_read(pid),
        "transfer": moved,
        # The whole history, each hop reading FROM where they were before it — what
        # the card lists, and what makes a move back to the old school legible.
        "transfer_moves": [
            {**m, "from": (jh.transfer_moves(moved)[i - 1]["to"] if i
                           else moved.get("from"))}
            for i, m in enumerate(jh.transfer_moves(moved))],
        # The grad year is what the college recruit board keys a Jefferson signee on,
        # so it is the hand-off between this career and the rest of the game.
        "grad_year": (seasons[0]["season_year"] + (12 - seasons[0]["grade"])
                      if seasons else None),
        # Playing style — what a hired former player's coaching philosophy tilts on.
        "style": (player.traits or {}).get("play_style", ""),
        "style_trait": (player.traits or {}).get("style_trait", ""),
    }


def jhsaa_players_search(seed: int, gender: str, group: str = "All", district: str = "All",
                         grade: str = "All", sort: str = "ceiling", q: str = "") -> dict:
    """A searchable directory of the WHOLE JHSAA player pool — the high-school
    counterpart of `scout_intel.portal_search`. Reads the live current-season roster
    for every program (via `jh.build_roster`, the same call every roster page already
    makes — no resimulation, no new archive), so it's cheap and always in sync with
    the season on the field.

    `gender`: 'boys' | 'girls' | 'all'. `group`/`district` filter by classification/
    league; `grade` filters by class year; `q` matches name, school, or hometown.
    Sort by ceiling (potential), current OVR, stars, or name."""
    import app.jhsaa as jh
    rows = _jhsaa_all_players(seed, gender)

    if group != "All":
        rows = [r for r in rows if r["group"] == group]
    # Districts offered in the filter are scoped to the classification picked (a
    # district is (classification, name), same rule as everywhere else in JHSAA),
    # captured BEFORE the district filter itself narrows `rows` further.
    districts = ["All"] + sorted({r["district"] for r in rows})
    if district != "All":
        rows = [r for r in rows if r["district"] == district]
    if grade != "All":
        rows = [r for r in rows if str(r["grade"]) == str(grade)]
    if q:
        ql = q.strip().lower()
        rows = [r for r in rows if ql in r["name"].lower() or ql in r["school"].lower()
                or ql in (r["hometown"] or "").lower()]

    keys = {
        "ceiling": (lambda r: (r["ceiling"], r["ovr"]), True),
        "ovr": (lambda r: (r["ovr"], r["ceiling"]), True),
        "stars": (lambda r: (r["stars"], r["ovr"]), True),
        "name": (lambda r: r["name"].lower(), False),
        "school": (lambda r: (r["school"].lower(), r["name"].lower()), False),
    }
    key, rev = keys.get(sort, keys["ceiling"])
    rows.sort(key=key, reverse=rev)

    return {
        "gender": gender, "rows": rows, "total": len(rows),
        "groups": ["All"] + list(jh.GROUPS),
        "districts": districts,
        "grades": ["All", "7", "8", "9", "10", "11", "12"],
        "group": group, "district": district, "grade": grade, "sort": sort, "q": q,
    }


# A player is genuinely mismatched (JHSAA's version of the college "buried"
# board) when their ceiling clears their own classification's typical level by
# this much, and clears a floor so a raw 1A pool full of low numbers doesn't
# flag its own top player as a mismatch against nobody.
MISAPPLIED_MIN_GAP = 10.0
MISAPPLIED_MIN_CEILING = 55.0


# ‼️ P1 — the association-wide player CENSUS is cached, per gender, keyed on
# everything that can change it (CLAUDE.md's module-global-cache rules: compute
# into a local, publish, never `cache[key]` after a possible evict). Building it
# is CPU-bound and real (14.6k Boys players / 7.6s, 31.1k Both / 15.9s measured on
# a scratch world) — without a cache, the players directory, mismatch board and
# lineup lab each rebuild the WHOLE gender's rosters on every request, including
# every pagination click and filter change.
#
# Keyed per SINGLE gender ('boys'/'girls'), never 'all' — 'all' concatenates the
# two cached lists instead of building a third combined entry, so switching the
# gender filter back and forth never doubles the cache's memory or duplicates a
# build already paid for.
_JH_CENSUS_CACHE: dict[tuple, list[dict]] = {}


def _jhsaa_census_key(seed: int, g: str) -> tuple:
    """Resolved ONCE per call (never inside a per-school/per-player loop — the
    `jhsaa_playup_version()` fingerprint-in-a-loop trap this codebase already hit
    once). Everything that can change a roster's shape: the world's identity/year/
    salt (a new world or a year rollover ages every player), plus the three
    override tables `jh.build_roster` reads through (`jh.load_schools` bakes
    archetype/play-up into `School`, and a JHSAA transfer moves a player)."""
    import app.overrides as ov
    import app.world as world
    # ‼️ A cache key is a READ — never get_or_create, which on an empty
    # database CREATED a whole league (from the boot warmer mid-onboarding,
    # or from a no-world request). No world keys the empty census.
    w = world.load_world(seed)
    if not w:
        return (seed, g, None)
    salt = world.active_salt(seed)
    return (seed, g, w["id"], w["year"], salt,
            ov.jhsaa_archetype_version(), ov.jhsaa_playup_version(),
            ov.jhsaa_transfer_version(), ov.jhsaa_band_version())


def _jhsaa_build_census(seed: int, g: str) -> list[dict]:
    """The actual roster-build loop for one gender — only ever called on a cache
    miss."""
    import app.jhsaa as jh
    import app.world as world
    # ‼️ NEVER get_or_create here: a census is a READ, and on an empty database
    # get_or_create silently CREATED a whole league — from the boot warmer
    # mid-onboarding, or from a no-world request. No world → no players.
    w = world.load_world(seed)
    if not w:
        return []
    salt = world.active_salt(seed)
    season_year = world.jhsaa_season_year(w)
    rows = []
    for sc in jh.load_schools(g):
        for p in jh.build_roster(sc, season_year, salt):
            rows.append({
                "pid": p.pid, "name": p.name, "grade": p.grade,
                "gender": g, "school": sc.name, "group": sc.group,
                "district": sc.district, "classification": sc.classification,
                "hometown": p.hometown,
                "ovr": round(p.current_overall(), 1),
                "ceiling": round(jh.pot_display(p), 1),
                "stars": p.star_rating(),
            })
    return rows


def _jhsaa_census_for(seed: int, g: str) -> list[dict]:
    """The cached census for one gender ('boys'|'girls') — compute-then-publish,
    read with `.get()`, never `key in cache` + `cache[key]` (a sibling request can
    evict between the two)."""
    key = _jhsaa_census_key(seed, g)
    cached = _JH_CENSUS_CACHE.get(key)
    if cached is not None:
        return cached
    # Serialize the cold fill per key: the boot warmer, a deferred search job
    # and a second tab can all observe the miss together, and each would run
    # the full-gender build on the one GIL. Lock, RECHECK, then build.
    from app.jhsaa import _build_lock, _build_lock_done
    with _build_lock(("census",) + key):
        cached = _JH_CENSUS_CACHE.get(key)
        if cached is not None:
            return cached
        built = _jhsaa_build_census(seed, g)
        _JH_CENSUS_CACHE[key] = built
    _build_lock_done(("census",) + key)
    return built


def _jhsaa_all_players(seed: int, gender: str) -> list[dict]:
    """Every rostered JHSAA player for `gender` ('boys'|'girls'|'all'), current
    season. Shared building block for the players directory, the talent-mismatch
    board and the lineup lab — one cached census per gender, no resimulation, same
    shape every time. Returns a fresh list (never the cached list object itself),
    so callers are free to sort/filter without mutating the cache."""
    genders = ("boys", "girls") if gender == "all" else (_jh_g(gender),)
    rows: list[dict] = []
    for g in genders:
        rows.extend(_jhsaa_census_for(seed, g))
    return rows


def jhsaa_misapplied_players(seed: int, gender: str, group: str = "All",
                             sort: str = "gap", grade: str = "All") -> dict:
    """Talent mismatches — the JHSAA analogue of the college Underplaced board (a
    D1-caliber player stuck in D3). JHSAA classifications ARE a real ladder here,
    same as `_TALENT`'s own division-shaped design (9A the deepest/strongest down
    to 1A) — `jh.GROUPS` is already ordered best to worst — so this reads exactly
    like the college check: is this player's CEILING better than a level they are
    NOT currently playing at? Comparing a player only to their own classification's
    average (the first cut of this) just finds "best fish in a small pond" and
    missed the actual college analogy; the real signal is clearing a BETTER
    classification's bar, the same way a college riser must clear a higher
    division's median (`world.div_level`) to be flagged.

    `sort`: 'gap' (most mismatched — biggest jump above where they'd fit), 'ceiling'
    (highest ceiling), 'now' (highest current OVR — who's already dominating below
    their level)."""
    import app.jhsaa as jh
    rows = _jhsaa_all_players(seed, gender)

    group_ceilings: dict[str, list[float]] = {}
    for r in rows:
        group_ceilings.setdefault(r["group"], []).append(r["ceiling"])
    group_avg = {g: sum(v) / len(v) for g, v in group_ceilings.items()}
    # jh.GROUPS is 9A..1A, best to worst — the same order the college division
    # ladder ranks D1..D4 on.
    order = [g for g in jh.GROUPS if g in group_avg]

    flagged = []
    for r in rows:
        own_idx = order.index(r["group"]) if r["group"] in order else len(order)
        # Best (lowest-index / toughest) classification this player's ceiling
        # clears by the gap threshold — never their own or a WORSE one, since
        # that isn't a mismatch, it's just being good at your own level.
        best_fit = None
        for g in order[:own_idx]:
            if r["ceiling"] - group_avg[g] >= MISAPPLIED_MIN_GAP:
                best_fit = g
                break
        if best_fit is None or r["ceiling"] < MISAPPLIED_MIN_CEILING:
            continue
        r = {**r, "fits_in": best_fit,
             "fit_avg": round(group_avg[best_fit], 1),
             "gap": round(r["ceiling"] - group_avg[best_fit], 1)}
        flagged.append(r)

    if group != "All":
        flagged = [r for r in flagged if r["group"] == group]
    # Grade is a FILTER beside gender/class, not only a sort key (owner report:
    # "it doesn't make sense to sort by grade without access to the other
    # conditions") — same behaviour the players directory already has.
    if grade != "All":
        flagged = [r for r in flagged if str(r["grade"]) == str(grade)]

    keys = {
        "gap": (lambda r: (r["gap"], r["ceiling"]), True),
        "ceiling": (lambda r: (r["ceiling"], r["gap"]), True),
        "now": (lambda r: (r["ovr"], r["gap"]), True),
        "grade": (lambda r: (r["grade"], r["gap"]), True),   # seniors first
    }
    key, rev = keys.get(sort, keys["gap"])
    flagged.sort(key=key, reverse=rev)

    return {"gender": gender, "rows": flagged, "total": len(flagged),
            "groups": ["All"] + list(jh.GROUPS), "group": group, "sort": sort,
            "grades": ["All", "7", "8", "9", "10", "11", "12"], "grade": grade}


#: Lineup Lab grade-pool options: which grades a hypothetical squad may draw
#: from. A scouting squad built around seniors is a one-year mirage, so the lab
#: can exclude them (or go younger still) — label beside the set it keeps.
JHSAA_LAB_GRADE_POOLS = {
    "all":   ("All grades", (7, 8, 9, 10, 11, 12)),
    "no12":  ("Exclude seniors", (9, 10, 11)),
    "under": ("Underclassmen (9-10)", (9, 10)),
}


def jhsaa_lineup_lab(seed: int, gender: str, target_group: str = "5A",
                     pool: str = "mismatched", n_squads: int = 3,
                     grades: str = "all", from_group: str = "All",
                     min_ovr: int | None = None, max_ovr: int | None = None,
                     min_pot: int | None = None, max_pot: int | None = None,
                     q: str = "") -> dict:
    """The scouting-department view for JHSAA — deal a SEARCHED player pool into
    whole 9-player rosters for a target classification and rank each hypothetical
    squad against that classification's REAL programs, by average current OVR of
    their own dressed nine.

    Works on the college Portal Search model (owner request 2026-08: "search by
    talent level so that i can find all kinds of players" — the old lab could
    only ever see the top of the pool): the candidate pool is filterable by
    TALENT BAND (min/max current OVR and min/max ceiling), source classification,
    grade pool and a name/school search, and the filtered pool itself is returned
    (`cands`) so the page doubles as a finder, not just a squad dealer.

    `pool`: 'mismatched' (Talent-Mismatch qualifiers only) or 'any' (every
    player). `grades`: a `JHSAA_LAB_GRADE_POOLS` key. Squads are non-overlapping,
    dealt best-first WITHIN the filter — a 40-50-ceiling band deals 40-50-ceiling
    squads, which is the point. 9 is the association's own dressed-lineup size
    (3 singles + 4 doubles pairs)."""
    import app.jhsaa as jh
    SQUAD_SIZE = 9
    genders = ("boys", "girls") if gender == "all" else (_jh_g(gender),)

    if pool == "mismatched":
        cands = []
        for g in genders:
            cands.extend(jhsaa_misapplied_players(seed, g)["rows"])
    else:
        cands = _jhsaa_all_players(seed, gender)
        for r in cands:
            r.setdefault("gap", 0.0)
    keep = JHSAA_LAB_GRADE_POOLS.get(grades, JHSAA_LAB_GRADE_POOLS["all"])[1]
    cands = [r for r in cands if r["grade"] in keep]
    if from_group != "All":
        cands = [r for r in cands if r["group"] == from_group]
    if min_ovr is not None:
        cands = [r for r in cands if r["ovr"] >= min_ovr]
    if max_ovr is not None:
        cands = [r for r in cands if r["ovr"] <= max_ovr]
    if min_pot is not None:
        cands = [r for r in cands if r["ceiling"] >= min_pot]
    if max_pot is not None:
        cands = [r for r in cands if r["ceiling"] <= max_pot]
    if q:
        ql = q.strip().lower()
        cands = [r for r in cands
                 if ql in r["name"].lower() or ql in r["school"].lower()]
    cands.sort(key=lambda r: (r["ceiling"], r["ovr"]), reverse=True)

    # The target classification's real programs, by average current OVR of their
    # own top nine — the same lens a squad is judged against. Reuses the cached
    # census (grouped by school) instead of re-calling `jh.build_roster`, which
    # would otherwise redo the whole gender's roster build a second time in the
    # same request.
    by_school: dict[str, list[float]] = {}
    for g in genders:
        for r in _jhsaa_census_for(seed, g):
            if r["group"] == target_group:
                by_school.setdefault(r["school"], []).append(r["ovr"])
    div_levels = []
    for ovrs in by_school.values():
        top = sorted(ovrs, reverse=True)[:SQUAD_SIZE]
        if top:
            div_levels.append(sum(top) / len(top))
    div_levels.sort(reverse=True)
    n_div = len(div_levels)

    squads = []
    for k in range(max(1, n_squads)):
        block = cands[k * SQUAD_SIZE:(k + 1) * SQUAD_SIZE]
        if len(block) < SQUAD_SIZE:
            break
        avg_ovr = sum(r["ovr"] for r in block) / SQUAD_SIZE
        avg_ceiling = sum(r["ceiling"] for r in block) / SQUAD_SIZE
        rank = sum(1 for lvl in div_levels if lvl > avg_ovr) + 1
        squads.append({
            "players": block, "avg_ovr": round(avg_ovr, 1),
            "avg_ceiling": round(avg_ceiling, 1),
            "rank": rank, "n_div": n_div,
        })

    return {"gender": gender, "target_group": target_group, "pool": pool,
            "squads": squads, "groups": list(jh.GROUPS), "n_div": n_div,
            "grades": grades, "cands": cands, "total": len(cands),
            "from_group": from_group, "min_ovr": min_ovr, "max_ovr": max_ovr,
            "min_pot": min_pot, "max_pot": max_pot, "q": q,
            "grade_pools": [(k, lbl) for k, (lbl, _) in JHSAA_LAB_GRADE_POOLS.items()]}


def _jh_indiv_who(entry: dict | None) -> str:
    """An individual result written the way the association writes it — NAME
    (GRADE), SCHOOL (owner, 2026-08, the OSAA's convention):

        Olivia Miles (9), Foxboro def. Johnnia Jackson (11), Eastmont 6-0, 6-0

    A pair names both players with their own grades before the one school they
    share. A grade is omitted where the archive predates storing it, rather than
    guessed."""
    if not entry:
        return ""
    who = "/".join(f"{p['name']} ({p['grade']})" if p.get("grade") else p["name"]
                   for p in (entry.get("players") or ()))
    return f"{who}, {entry['school']}" if who else entry.get("school", "")


def _jh_indiv_score(scoreline: str) -> str:
    """`6-3 6-4` -> `6-3, 6-4`. The engine joins sets with spaces; every association
    that prints a result writes them comma-separated."""
    return ", ".join((scoreline or "").split())


def jhsaa_individual_winners(seed: int, gender: str, group: str | None = None,
                             flight: str | None = None) -> dict:
    """ONE flight's roll of honour — its champion in every archived season.

    ‼️ ONE FLIGHT AT A TIME, PICKED FROM A DROPDOWN (owner, 2026-08). A first draft
    put all six on the page, a panel per season, and that is a page you scroll
    forever to answer one question. The event crowns SIX titles per class per year —
    fifty-four across the association — so unlike the TEAM champions grid beside it
    (one champion per class per year, which fits on a screen) this cannot show
    everything at once and should not try. Class comes off the scope bar, flight off
    the switcher; the answer to "who has won No. 2 doubles" is then one short list.

    Reads `world.jhsaa_individual_champions`, which walks the archived draws. There
    is no second store of champions and there must not be one — the draw that decided
    a title is where the title lives (the section's own fold-not-store rule)."""
    import app.jhsaa as jh
    import app.jhsaa_individuals as ji
    import app.jhsaa_jv_individuals as jvi
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    grp = group if group in jh.GROUPS else jh.GROUPS[0]
    # Every flight this class crowns today — a season from before the 2026-10
    # widening simply has no row for the added flights, which is the roll's own
    # "a season played before the event existed" case.
    class_flights = ji.flights_for(grp)
    fl = (flight if flight in class_flights or flight == "XD"
          or flight in jvi.BRACKETS else class_flights[0])
    # The JV brackets are CLASSLESS (`GROUP_KEY`), so their roll ignores the
    # class on the scope bar exactly as the bracket page does — the same titles
    # whatever class the rail shows, and no class in the heading.
    is_jv = fl in jvi.BRACKETS
    years = world.jhsaa_years(w["id"], g)
    schools = _jh_schools(g)
    rows = []
    for year in years:
        arc = world.get_jhsaa(w["id"], year, g)
        # Mixed is archived under its own gender — it belongs to neither field.
        got = world.jhsaa_individual_champions(
            w["id"], year, "mixed" if fl == "XD" else g,
            jvi.GROUP_KEY if is_jv else grp)
        rec = got.get(fl)
        if not rec:
            continue                      # a season played before the event existed
        c, r = rec["champion"], rec.get("runner_up")
        rows.append({
            "year": year, "season_year": (arc or {}).get("season_year"),
            "champion": c, "runner_up": r,
            "final": _jh_indiv_score(rec.get("final", "")),
            # Both sides written NAME (GRADE), SCHOOL — a runner-up needs their
            # school as much as a champion does.
            "champ_line": _jh_indiv_who(c), "ru_line": _jh_indiv_who(r),
            "entries": rec.get("entries", 0),
            "deco": _jh_deco(schools, c["school"], 18),
        })
    # ‼️ NO per-school title TALLY (owner, 2026-08). A draft computed one and put a
    # "Most titles" panel beside the roll; it was not asked for and it is the wrong
    # page for it — counting individual titles by school turns a list of PEOPLE into
    # a school leaderboard, and the programme cabinet is the Title Board's job.
    return {"gender": g, "group": grp, "groups": list(jh.GROUPS), "rows": rows,
            "flight": fl,
            "flight_name": jvi.BRACKET_NAMES[fl] if is_jv else ji.FLIGHT_NAMES[fl],
            "jv": is_jv, "group_label": "" if is_jv else grp,
            # "JV Singles" — see the bracket view's own note. No class, no
            # gender, no "State": the page and the scope bar carry all three.
            "event_name": (jvi.BRACKET_NAMES[fl] if is_jv
                           else f"{grp} {ji.FLIGHT_NAMES[fl]}"),
            "heading": (jvi.BRACKET_NAMES[fl] if is_jv
                        else f"{grp} individual champions"),
            "flights": [(f, ji.FLIGHT_NAMES[f]) for f in class_flights],
            "jv_flights": [(f, jvi.BRACKET_NAMES[f]) for f in jvi.BRACKETS],
            "mixed_flight": "XD", "mixed_name": ji.FLIGHT_NAMES["XD"],
            "section_icon": ji.SECTION_ICON,
            "gold_icon": ji.FINISH_TIERS["CHAMP"][1],
            "scope": _jh_scope(g, grp, list(jh.GROUPS),
                               years[0] if years else 0, years, None, None)}


#: A career honour roll needs this many to be a career (owner: "only those who have
#: won 4 or 3" led, the spec that followed said "2 or more" for BOTH lists and is what
#: is built — two is the smallest number that makes a REPEAT, which is the thing the
#: page exists to show, and the lists are deliberately uncapped and scroll).
JH_REPEAT_MIN = 2


def jhsaa_repeat_poy(seed: int, gender: str, group: str | None = None) -> dict:
    """Players who have won a classification POY more than once — a CAREER list, on
    the History sub-rail (owner request, 2026-08).

    Every other JHSAA surface is scoped to one season, so a multi-year run is
    invisible: the champions grid shows a name in 2028 and the same name in 2030 with
    nothing joining them. This is the only page that folds across seasons, which is
    exactly why it is worth having and why it is not a panel on an existing one.

    ‼️ CLASS-BLIND, like the Title Board and All-Region. A career crosses
    reclassification and play-up, so a player's 2A run and their 6A run are one
    career and the class rides on each AWARD instead (`world.jhsaa_poy_repeats`).
    `group` is carried for the scope bar's memory only."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    schools = _jh_schools(g)
    rows = world.jhsaa_poy_repeats(w["id"], g, JH_REPEAT_MIN)
    for r in rows:
        for a in r["awards"]:
            a["deco"] = _jh_deco(schools, a["school"], 18)
        # The school LINE the owner asked for — "Coles Creek 2028-29, Mater Dei
        # 2030-31" — built here rather than in the template, because grouping
        # consecutive years under a school is data shaping, not markup.
        r["stints"] = _jh_career_stints(r["awards"], schools)
        r["link"] = r["awards"][-1]["school"]      # newest school — the pid's page
    return {"gender": g, "rows": rows, "minimum": JH_REPEAT_MIN,
            "bands": _jh_by_count(rows, "Players of the Year"),
            "scope": _jh_scope(g, group if group in jh.GROUPS else jh.GROUPS[0],
                               list(jh.GROUPS), years[0] if years else 0,
                               years, None, None)}


#: Careers on one page of an alumni list (owner, 2026-11: "pagination instead of a
#: 200 sort list").
ALUMNI_PER_PAGE = 25

#: The alumni page's views — the three ways real trackers organise this (a
#: commitment list per class year, a page per college, a list per high school)
#: plus every class at once.
ALUMNI_MODES = (("class", "Class"), ("all", "All classes"), ("colleges", "By college"),
                ("schools", "By high school"))

#: The sort keys by name. A phone has no column headings to press (the table
#: reflows into one block per career), so the same sorts are offered as a menu.
_ALUM_SORT_LABELS = {
    "careers": (("rank", "Class rank"), ("class", "Class year"), ("name", "Player"),
                ("hs", "High school"), ("college", "College"), ("division", "Division"),
                ("years", "Seasons played"), ("s_peak", "Singles position"),
                ("s_pct", "Singles record"), ("d_peak", "Doubles position"),
                ("d_w", "Doubles wins"), ("honors", "Honours")),
    "colleges": (("alumni", "Alumni"), ("college", "College"), ("division", "Division"),
                 ("seasons", "Seasons"), ("s_w", "Singles wins"), ("honors", "Honours"),
                 ("aa", "All-Americans"), ("last", "Latest class")),
    "schools": (("alumni", "Alumni"), ("hs", "High school"), ("d1", "Played D1"),
                ("honoured", "Honoured"), ("aa", "All-Americans"),
                ("last", "Latest class")),
}

_ALUM_ROLE = {"starter": "", "doubles": "Doubles only", "reserve": "Reserve",
              "out": "Out (injury)"}
_ALUM_STATUS = {"left_team": "Left the team", "left_college": "Left college",
                "injury_ended": "Injury ended it", "turned_pro": "Turned pro"}
_ALUM_CAUSE = {"no_role": "no place in the lineup", "doubles_only": "doubles only",
               "injury": "injury", "personal": ""}


def _alum_display(row: dict, schools: dict | None = None) -> dict:
    """One career as a page shows it, whichever model wrote it: every college it
    passed through, the season-by-season lines, singles and doubles apart."""
    from app import jhsaa_college as jcol
    stints = jcol.stints_of(row)
    sm = jcol.summary_of(row, stints)
    v2 = int(row.get("model", 1)) >= 2
    seasons = []
    for s in row.get("seasons") or ():
        s_pos = s.get("s_pos", s.get("pos"))
        seasons.append({
            "year": s.get("year"), "class": s.get("class", ""),
            "college": s.get("college") or row.get("college", ""),
            "division": s.get("division") or row.get("division", ""),
            "s_pos": s_pos, "s_w": s.get("s_w", s.get("w", 0)),
            "s_l": s.get("s_l", s.get("l", 0)),
            "d_pair": s.get("d_pair"), "d_w": s.get("d_w", 0), "d_l": s.get("d_l", 0),
            "note": _ALUM_ROLE.get(s.get("role"), "") if v2
                    else ("" if s_pos else "Reserve"),
            "injury": s.get("injury") == "part",
            "honors": list(s.get("honors") or ()),
        })
    # ONE LINE PER HONOUR, singles and doubles counted on it — four separate
    # "All-Conference (doubles) ×4" entries wrapped a decorated career's cell
    # into a column of fragments.
    tally: dict = {}
    for s in seasons:
        for h in s["honors"]:
            base = h.replace(" (doubles)", "")
            t = tally.setdefault(base, [0, 0])
            t[1 if h.endswith("(doubles)") else 0] += 1
    honor_lines = []
    for base in ("All-American", "All-Conference"):
        if base in tally:
            n_s, n_d = tally[base]
            parts = [f"{kind} ×{n}" if n > 1 else kind
                     for kind, n in (("singles", n_s), ("doubles", n_d)) if n]
            honor_lines.append(f"{base} · {', '.join(parts)}")
    dep = row.get("departure") or {}
    ending = ""
    if dep.get("kind") in _ALUM_STATUS:
        cause = _ALUM_CAUSE.get(dep.get("cause"), "")
        ending = _ALUM_STATUS[dep["kind"]] + (f" after {dep['after']} year"
                                               if dep.get("after") else "") \
            + (f" · {cause}" if cause else "")
    return {
        "pid": row["pid"], "name": row["name"], "hs": row["hs"],
        "grad_year": row["grad_year"], "rank": row.get("rank"),
        "deco": _jh_deco(schools, row["hs"], 18) if schools is not None else None,
        "stints": stints, "moved": len(stints) > 1,
        "years": sm["years"], "doubles": v2,
        "s_peak": sm["s_peak"], "s_w": sm["s_w"], "s_l": sm["s_l"],
        "d_peak": sm["d_peak"], "d_w": sm["d_w"], "d_l": sm["d_l"],
        "honors": honor_lines,
        "career": (row.get("arc") or "").replace("_", " "),
        "ending": ending,
        "seasons": seasons,
    }


def jhsaa_alumni_view(seed: int, gender: str, group: str | None = None,
                      year: int | None = None, *, mode: str = "class",
                      division: str = "", status: str = "", q: str = "",
                      sort: str = "", direction: str = "", page: int = 1,
                      college: str = "", hs: str = "") -> dict:
    """Jefferson's graduates in college — the alumni tracker (owner rule 2026-11,
    `app/jhsaa_college.py`), organised the ways real trackers are: one class at a
    time, every class at once, by college, by high school.

    ‼️ ONE PAGE OF CAREERS, NEVER A CLASS-SIZED LIST (owner, 2026-11). Every
    filter, sort and count runs in SQL on the summary columns and the stint table;
    only the 25 careers on screen are parsed. A transfer is one career with EVERY
    college it passed through, and is on each of those colleges' lists.

    The class on the Class view is the SEASON picked in the scope bar. Class-BLIND
    like the other History pages; `group` is carried for the scope bar's memory.
    Read-only but for one thing: a class from before the tracker is filled in from
    the alumni index the first time its own page is opened (the All/college/school
    views never fill — they show what is written)."""
    import app.jhsaa as jh
    import app.world as world
    from app import jhsaa_college as jcol
    from app.web.pagination import Page
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    grad_year = world.BASE_YEAR + yr + 1
    mode = mode if mode in dict(ALUMNI_MODES) else "class"
    division = division if division in jcol.DIVISION_ORDER else ""
    status = status if status in dict(jcol.STATUSES) else ""
    desc = {"asc": False, "desc": True}.get(direction)
    page = max(1, int(page or 1))
    per = ALUMNI_PER_PAGE
    schools = _jh_schools(g)
    out = {"gender": g, "grad_year": grad_year, "mode": mode, "modes": ALUMNI_MODES,
           "division": division, "status": status, "q": q.strip(), "college": college,
           "hs": hs, "divisions_all": list(jcol.DIVISION_ORDER),
           "statuses": jcol.STATUSES, "rows": [], "colleges": [], "schools": [],
           "scope": _jh_scope(g, group if group in jh.GROUPS else jh.GROUPS[0],
                              list(jh.GROUPS), yr, years, grad_year, None)}
    conn = world._db()
    try:
        if mode == "class" and world.tracks_alumni(seed):
            jcol._ensure_class(conn, w["id"], g, grad_year, world.active_salt(seed))
        tracked = jcol.tracked_years(conn, w["id"], g)
        gy = grad_year if mode == "class" else None
        out["tracked"] = tracked
        out["division_counts"] = jcol.division_counts_of(conn, w["id"], g, gy)
        if mode in ("class", "all"):
            key = sort if sort in jcol.SORTS else ("rank" if mode == "class" else "class")
            names = None
            if hs:
                former = jh.former_names()
                names = [hs] + [old for old, new in former.items() if new == hs]
            total, rows = jcol.list_careers(
                conn, w["id"], g, grad_year=gy, division=division or None,
                college=college or None, hs_names=names, status=status or None,
                q=q, sort=key, desc=desc, limit=per, offset=(page - 1) * per)
            out["rows"] = [_alum_display(r, schools) for r in rows]
            out["sorts"] = jcol.SORTS
        elif mode == "colleges":
            key = sort if sort in jcol.COLLEGE_SORTS else "alumni"
            total, out["colleges"] = jcol.college_index(
                conn, w["id"], g, division=division or None, q=q, sort=key, desc=desc,
                limit=per, offset=(page - 1) * per)
            out["sorts"] = jcol.COLLEGE_SORTS
        else:
            key = sort if sort in ("hs", "alumni", "d1", "honoured", "aa", "last") else "alumni"
            rows = jcol.school_index(conn, w["id"], g, q=q)
            field = {"hs": "hs", "last": "last_class"}.get(key, key)
            down = (key != "hs") if desc is None else desc
            rows.sort(key=lambda o: o["hs"])
            rows.sort(key=lambda o: o[field], reverse=down)
            total = len(rows)
            for o in rows[(page - 1) * per:page * per]:
                o["deco"] = _jh_deco(schools, o["hs"], 18)
                out["schools"].append(o)
            out["sorts"] = {k: (k, k != "hs") for k in
                            ("hs", "alumni", "d1", "honoured", "aa", "last")}
    finally:
        conn.close()
    out["sort"] = key
    out["desc"] = out["sorts"][key][1] if desc is None else desc
    out["sort_options"] = _ALUM_SORT_LABELS[mode if mode in ("colleges", "schools")
                                            else "careers"]
    out["total"] = total
    out["pager"] = Page(items=[], page=page, per_page=per, total=total)
    return out


def jhsaa_school_alumni(world_id: int, gender: str, school, page: int = 1) -> dict:
    """One program's graduates in college, newest class first — the program
    page's College tab. Reads what is written; never fills a class."""
    import app.jhsaa as jh
    import app.world as world
    from app import jhsaa_college as jcol
    from app.web.pagination import Page
    page = max(1, int(page or 1))
    per = ALUMNI_PER_PAGE
    former = jh.former_names()
    names = [school.name] + [old for old, new in former.items() if new == school.name]
    conn = world._db()
    try:
        total, rows = jcol.list_careers(
            conn, world_id, gender, hs_names=names, hs_ident=school.ident,
            sort="class", limit=per, offset=(page - 1) * per)
    finally:
        conn.close()
    return {"rows": [_alum_display(r) for r in rows], "total": total,
            "pager": Page(items=[], page=page, per_page=per, total=total)}


def jhsaa_repeat_individual_champions(seed: int, gender: str,
                                      group: str | None = None) -> dict:
    """Players with more than one individual state title — the same career fold, for
    the six flighted draws (owner request, 2026-08).

    ‼️ A DOUBLES TITLE IS ONE PERSON'S, HERE. The awards module rates doubles as a
    PAIRING because a résumé belongs to a partnership; a career does not — the same
    player wins with different partners in different years, and keying on the pair
    would split one career into two half-careers and rank neither. The partner is
    shown per title as context. Mixed doubles is excluded by `world`'s gender filter,
    which is the same rule that keeps it out of every other credit."""
    import app.jhsaa as jh
    import app.jhsaa_individuals as ji
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    schools = _jh_schools(g)
    rows = world.jhsaa_individual_title_repeats(w["id"], g, JH_REPEAT_MIN)
    for r in rows:
        for t in r["titles"]:
            # ‼️ NEVER PRINT THE BARE WORLD INDEX. A draw is archived under the world
            # year; the season it stands for is the calendar year, and a history
            # reading "Year 0, Year 1" is what made the old program page unreadable.
            t["season_year"] = world.BASE_YEAR + t["year"] + 1   # identity; template |cal converts
            t["deco"] = _jh_deco(schools, t["school"], 18)
        r["stints"] = _jh_career_stints(r["titles"], schools)
        r["link"] = r["titles"][-1]["school"]      # newest school — the pid's page
    return {"gender": g, "rows": rows, "minimum": JH_REPEAT_MIN,
            "bands": _jh_by_count(rows, "Individual State Champions"),
            "flights": [(f, ji.FLIGHT_NAMES[f]) for f in ji.FLIGHTS],
            "gold_icon": ji.FINISH_TIERS["CHAMP"][1],
            "section_icon": ji.SECTION_ICON,
            "scope": _jh_scope(g, group if group in jh.GROUPS else jh.GROUPS[0],
                               list(jh.GROUPS), years[0] if years else 0,
                               years, None, None)}


#: The career-wins boards' categories, in the owner's order; the page opens on
#: overall because that is the headline question the sub-rail item asks.
JH_CAREER_CATS = (("overall", "Overall"), ("singles", "Singles"),
                  ("doubles", "Doubles"),
                  # Top flight only — S1/D1 wins (owner rule 2026-09): the
                  # flight-independent boards reward opportunity, and the 4S/5D
                  # era hands wide-format seasons nine flights of it; S1/D1 top
                  # every shape ever played, so this is the all-time-greatest
                  # list. The other three boards are deliberately unchanged.
                  # ...in three cuts (owner request 2026-09): combined, and
                  # each half alone — a D1 specialist need not make the
                  # combined list at all.
                  ("top", "Top Flight (S1/D1)"),
                  ("top_s", "No. 1 singles"),
                  ("top_d", "No. 1 Doubles"))


def jhsaa_career_wins_view(seed: int, gender: str, cat: str | None = None,
                           group: str | None = None) -> dict:
    """MOST CAREER WINS — players (owner request, 2026-08): the top of the
    association by match wins over a high-school career, with a category dropdown
    switching Singles / Doubles / Overall (the Individual Champions page's
    pattern — one page, a `<select>` for the axis).

    All three boards ship in the one page and the dropdown switches panes
    client-side: they are the same fold sorted three ways, and a reload per
    category would re-pay nothing but latency. CLASS-BLIND like every career
    surface (a career crosses reclassification); `group` is scope memory only.
    """
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    schools = _jh_schools(g)
    data = world.jhsaa_career_wins(w["id"], g)
    win_key = {"overall": "w", "singles": "s_w", "doubles": "d_w", "top": "t_w",
               "top_s": "t_s_w", "top_d": "t_d_w"}
    boards = {}
    for key, _label in JH_CAREER_CATS:
        rows = []
        # ‼️ RANK IS COMPETITION RANK (1,2,2,4…), NOT THE ROW INDEX. The fold
        # deliberately keeps every career tied at the cutoff win total, so two
        # careers tied for 10th must both read "10" — `loop.index` numbered them
        # 10 and 11, which reads as though the second earned a worse finish than
        # the tie it was included FOR. Rank moves only when the win count drops.
        wk = win_key[key]
        prev_wins, prev_rank = None, 0
        for i, r in enumerate(data["players"].get(key) or (), 1):
            wins = r[wk]
            rank = prev_rank if wins == prev_wins else i
            prev_wins, prev_rank = wins, rank
            rows.append({**r, "rank": rank,
                         "deco": _jh_deco(schools, r["school"], 18),
                         "stint_rows": [{**st, "deco": _jh_deco(schools, st["school"], 18)}
                                        for st in r["stints"]],
                         "span": (lambda f, l: str(f) if f == l
                                  else f"{f}–{str(l)[2:]}")(
                             world.display_year(r["first"]),
                             world.display_year(r["last"]))})
        boards[key] = rows
    c = cat if cat in dict(JH_CAREER_CATS) else "overall"
    return {"gender": g, "cat": c, "cats": list(JH_CAREER_CATS),
            "boards": boards, "ready": bool(years), "seasons": len(years),
            "scope": _jh_scope(g, group if group in jh.GROUPS else jh.GROUPS[0],
                               list(jh.GROUPS), years[0] if years else 0,
                               years, None, None)}


def jhsaa_program_wins_view(seed: int, gender: str, group: str | None = None,
                            year: int | None = None) -> dict:
    """MOST PROGRAM WINS — the all-time W-L table, one row per program (owner
    request, 2026-08): the Title Board's format — the whole board in one page,
    sorted and filtered in the browser — answering the other all-time question,
    wins rather than trophies. A SEPARATE view from the Title Board by the
    owner's explicit ask; the two share the fold-not-store rule and nothing
    else."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    grp = group if group in jh.GROUPS else jh.GROUPS[0]
    data = world.jhsaa_career_wins(w["id"], g)
    schools = _jh_schools(g)
    rows = []
    for r in data["programs"]:
        s = schools.get(r["school"])
        rows.append({**r, "mark": jh.mark(s, 20) if s else "",
                     "city": s.city if s else "", "district": s.district if s else "",
                     "pct_s": f"{r['pct']:.3f}".lstrip("0") or ".000",
                     "q": " ".join((r["school"], r["group"],
                                    s.city if s else "", s.county if s else "",
                                    s.district if s else "")).lower()})
    return {"ready": bool(years), "gender": g, "group": grp,
            "groups": list(jh.GROUPS), "seasons": len(years),
            "rows": rows, "total": len(rows),
            "scope": _jh_scope(g, grp, list(jh.GROUPS), yr, years, None, None)}


def _jh_career_stints(items: list[dict], schools: dict) -> list[dict]:
    """A career split into STINTS — consecutive awards at one school, in order.

    The owner's own shape for a row: `Larchmont Ridge (2045 No. 1 Doubles)
    Knoxville City (2046 No. 3 Singles)`. Grouping is data shaping rather than
    markup, so it happens here; a school that recurs after a gap starts a NEW stint,
    because a player who left and came back did not have one long spell."""
    out: list[dict] = []
    for it in items:
        if not out or out[-1]["school"] != it.get("school", ""):
            out.append({"school": it.get("school", ""),
                        "deco": _jh_deco(schools, it.get("school", ""), 18),
                        # ‼️ NOT `items`. Jinja resolves `stint.items` to the dict's
                        # own METHOD, so the loop raised "builtin_function_or_method
                        # object is not iterable" — a template is the one place here
                        # where a plausible key name silently means something else.
                        "won": []})
        out[-1]["won"].append(it)
    # The CLASS a stint's titles were won in, hoisted when it is the same for all
    # of them — which it usually is, since a stint is one school and a program
    # rarely reclassifies mid-career. Repeating "3A" on every title turned the row
    # into a run-on with nothing to scan; hoisted, it reads once as context and the
    # titles carry only what distinguishes them. None when a stint genuinely spans
    # classes (reclassification, play-up), where the class belongs per title.
    for st in out:
        groups = {w.get("group") for w in st["won"]}
        st["group"] = groups.pop() if len(groups) == 1 else None
    return out


#: The bands a career roll always shows, even with nobody in them (owner, 2026-08:
#: "if no one is in the 4-time category yet, you should still make the sections and
#: you leave them empty til someone does it"). An empty 4-time band is a statement —
#: it says the association has never produced one — where an absent band just looks
#: like a page that stops. Bands DEEPER than this appear as soon as somebody earns
#: them, so a five-timer grows the page rather than needing a constant changed.
JH_ROLL_BANDS = 4


def _jh_by_count(rows: list[dict], noun: str) -> list[dict]:
    """The rows banded by how many they won — "4-time …", "3-time …", "2-time …"
    (owner layout, 2026-08), deepest first and NEVER below `JH_REPEAT_MIN`.

    A flat table makes the reader compare a number down a column to find the rarest
    thing on the page; a banded list states it."""
    # ‼️ EVERY COUNT SOMEBODY HOLDS, PLUS THE FIXED LADDER — never the whole range
    # between them. A ten-time champion would otherwise open nine empty sections
    # between themselves and the next name, which reads as a broken page rather than
    # as a rare achievement. The kept empties stop at `JH_ROLL_BANDS`, which is what
    # the owner asked to see standing empty.
    counts = sorted({r["count"] for r in rows}
                    | set(range(JH_REPEAT_MIN, JH_ROLL_BANDS + 1)), reverse=True)
    return [{"count": n, "heading": f"{n}-time {noun}",
             "rows": [r for r in rows if r["count"] == n]} for n in counts]


def jhsaa_retired_view(seed: int, gender: str, group: str | None = None) -> dict:
    """Programs that no longer sponsor `gender` tennis, grouped by the LAST
    season each one played — same "By year" shape as the champions grid, so a
    program that stopped in 2044 sits with that year's class of retirements
    rather than alphabetized against every program that has ever quit.

    Exists so a retired program's history can be found without guessing what
    classification it played in when it stopped — `jhsaa_school` needs a year
    to open on for a program that has none archived under the current world
    week, and until now the only way to find that year was to scan old state
    brackets for a name that had vanished.

    Decorated through `jhsaa.former_school` (never `load_schools`, which is
    current sponsors only) so the row still shows the program's mark, city and
    classification even though it is not on today's schedule anywhere."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    all_years = world.jhsaa_years(w["id"], g)
    retired = world.jhsaa_retired_programs(w["id"], g)
    schools = {r["name"]: sc for r in retired
               if (sc := jh.former_school(r["name"], g)) is not None}
    years: dict[int, dict] = {}
    for r in retired:
        yr = years.setdefault(r["last_year"], {"year": r["last_year"],
                              "season_year": r["last_season_year"], "programs": []})
        yr["programs"].append({**_jh_deco(schools, r["name"], 20),
                               "record": r["record"], "seasons": r["seasons"]})
    for yr in years.values():
        yr["programs"].sort(key=lambda p: p["name"])
    out_years = [years[y] for y in sorted(years, reverse=True)]
    return {"gender": g, "years": out_years, "count": len(retired),
            # class-blind page; `group` rides the scope bar so the class you were
            # browsing is still selected when you leave, same as the champions grid.
            "scope": _jh_scope(g, group if group in jh.GROUPS else jh.GROUPS[0],
                               list(jh.GROUPS), all_years[0] if all_years else 0,
                               all_years, None, None)}


def jhsaa_past_winners(seed: int, gender: str, group: str | None = None,
                       layout: str | None = None) -> dict:
    """Champions and Players of the Year for every archived JHSAA year — the
    high-school analogue of the college past-winners boards.

    ‼️ THE CHAMPION CARRIES ITS RECORD (owner, 2026-08: "i want Jesuit (25-6)").
    It is scan context a bare name cannot give — whether a title came off a perfect
    year or a 17-9 grind — and it costs nothing to read: `record` is already on the
    archived standings row, so this is a lookup in the season already loaded, never
    a second pass over the duals.

    `layout` picks between two presentations of the SAME rows (owner asked to see it
    both ways) — see the template. It changes nothing about what is computed."""
    import app.jhsaa as jh
    import app.jhsaa_coaches as jc
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    schools = _jh_schools(g)
    # THE COACH COLUMN (owner, 2026-09, after the OSAA's champions record): the
    # head coach of the champion and of the runner-up that season, off the coach
    # history — one query for the whole archive. Keyed on the program's IDENT, not
    # its name, so a renamed school keeps its coaches. A season archived before
    # coaches existed has no history rows and its coach cells are simply BLANK,
    # the way the OSAA leaves the years nobody recorded.
    heads = jc.season_heads(w["id"], g)
    idents = {}

    def _ident(nm):
        if nm not in idents:
            s = schools.get(nm) or jh.former_school(nm, g)
            idents[nm] = s.ident if s is not None else None
        return idents[nm]

    def _team(nm, year, recs):
        head = heads.get((year, _ident(nm))) if nm else None
        return {**_jh_deco(schools, nm, 20), "record": recs.get(nm, ""),
                "coach": head}

    years = []
    for year in world.jhsaa_years(w["id"], g):
        arc = world.get_jhsaa(w["id"], year, g)
        if not arc:
            continue
        # {group: {school: record}} for this season, off the archived standings —
        # one flat walk of rows already in memory.
        recs = {}
        for gp, districts in (arc.get("standings") or {}).items():
            for rows in (districts or {}).values():
                for r in rows or ():
                    recs.setdefault(gp, {})[r.get("school")] = r.get("record", "")
        champs = {}
        for gp, nm in (arc.get("champions") or {}).items():
            if not nm:
                continue
            ch = _team(nm, year, recs.get(gp) or {})
            # The runner-up and the final's score, off the archived State bracket:
            # the last round's game the champion played. Score is WINNER-FIRST.
            rounds = ((arc.get("brackets") or {}).get(gp) or {}).get("rounds") or ()
            final = next((gm for gm in (rounds[-1] if rounds else ())
                          if nm in (gm.get("home"), gm.get("away"))), None)
            if final:
                ru = final["away"] if final.get("home") == nm else final.get("home")
                hp, ap = final.get("home_points"), final.get("away_points")
                ch["score"] = (f"{max(hp, ap)}-{min(hp, ap)}"
                               if hp is not None and ap is not None else "")
                ch["runner_up"] = _team(ru, year, recs.get(gp) or {}) if ru else None
            champs[gp] = ch
        years.append({
            "year": year, "season_year": arc.get("season_year"),
            "champions": champs,
            "poy": {grp: (aw.get("poy") or {})
                    for grp, aw in (arc.get("awards") or {}).items()}})
    # Every class that has ever crowned a champion, 10B/11B included (owner rule
    # 2026-09); a season archived before the split simply has no cell for them.
    return {"gender": g, "groups": list(jh.ROAD_GROUPS), "years": years,
            "layout": layout if layout in ("grid", "stack") else "stack",
            "layouts": [("stack", "By year"), ("grid", "Grid")],
            # class-blind page; `group` rides the scope bar so the class you were
            # browsing is still selected when you leave.
            "scope": _jh_scope(g, group if group in jh.GROUPS else jh.GROUPS[0],
                               list(jh.GROUPS),
                               years[0]["year"] if years else 0,
                               [y["year"] for y in years], None, None)}


# --- THE COMPUTER RATINGS + COMMITTEE PAGES (owner spec 2026-09) ---------------

def jhsaa_computer_ratings_view(seed: int, gender: str, group: str | None = None,
                                year: int | None = None, sort: str | None = None,
                                dir: str = "asc") -> dict:
    """The computer-ratings page: nine independent systems and the composite,
    per (season, group, gender), for every group whether or not it selects
    at-large. Read back off the archive (`world_jhsaa` `ratings`), never
    recomputed — the layer is the input the Parastate fields were built from, so
    a re-fit that drifted from it would be the region-drift bug again."""
    import app.jhsaa as jh
    import app.world as world
    from app.jhsaa_ratings import SYSTEMS, GLOSSARY
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    grp = group if group in jh.ROAD_GROUPS else jh.ROAD_GROUPS[0]
    scope = _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years,
                      (arc or {}).get("season_year"), arc)
    ratings = ((arc or {}).get("ratings") or {}).get(grp)
    # ‼️ THE COLUMNS ARE THE ARCHIVED SEASON'S, NOT TODAY'S MODULE (the `pi`
    # rule). The layer writes its own `systems` list beside the values, so a
    # season rated with Colley still renders a Colley column and a season rated
    # before the Markov chain shows none — reading `SYSTEMS` here would blank a
    # retired column and print an empty new one across every old season.
    systems = list((ratings or {}).get("systems") or SYSTEMS)
    base = {"gender": g, "year": yr, "years": years, "group": grp,
            "groups": list(jh.ROAD_GROUPS), "scope": scope,
            "systems": systems, "glossary": GLOSSARY,
            "sort": sort or "mean", "dir": dir,
            "season_year": (arc or {}).get("season_year")}
    if not arc or not ratings:
        return {**base, "ready": False, "rows": []}
    schools = _jh_schools(g)
    rows = []
    for name, t in ratings["teams"].items():
        rows.append({**_jh_deco(schools, name, 24), "school": name,
                     "record": t["record"],
                     "district_short": jh.district_short(t.get("district", "")),
                     "district": t.get("district", ""),
                     "mean": t["mean"], "median": t["median"],
                     "sigma": t["sigma"], "ranks": t["ranks"]})
    key = sort if sort in ("school", "mean", "median", "sigma") else \
        (sort if sort in systems else "mean")
    def _k(r):
        if key in ("school",):
            return r["school"]
        if key in ("mean", "median", "sigma"):
            return r[key]
        return r["ranks"].get(key, 10**6)
    rows.sort(key=lambda r: (_k(r), r["school"]), reverse=(dir == "desc"))
    return {**base, "ready": True, "rows": rows, "sort": key,
            "disconnected": ratings.get("disconnected", False)}


def jhsaa_coefficient_view(seed: int, gender: str, group: str | None = None,
                           year: int | None = None) -> dict:
    """The Program Coefficient page (owner spec 2026-09) — ONE classification's
    ranking, never a cross-class board (`jhsaa_coefficient`). The rail's class
    picks the group; the table is the class's programs ranked on the nine-season
    weighted total, with the newest season's points, the trend against last
    season's coefficient, and the seasons of history behind it."""
    import app.jhsaa as jh
    import app.world as world
    from app import jhsaa_coefficient as coef
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g) if years else None
    # ROAD_GROUPS, not GROUPS: the coefficient ranks a private in its road class
    # (10B/11B, `jhsaa.road_group`), so a GROUPS-only rail had no way to reach
    # those two rankings at all.
    grp = group if group in jh.ROAD_GROUPS else jh.ROAD_GROUPS[0]
    scope = _jh_scope(g, grp, list(jh.ROAD_GROUPS), yr, years,
                      (arc or {}).get("season_year"), arc)
    # The picked season is the coefficient's boundary: window, ranking and trend
    # all end at `yr`, so browsing 2071 shows 2071's board, not today's.
    data = coef.ranked(w["id"], g, as_of=yr)
    rows = data["groups"].get(grp, [])
    season_of = {}
    for y in data["years"]:
        a = world.get_jhsaa(w["id"], y, g)
        season_of[y] = (a or {}).get("season_year") or y
    return {"gender": g, "year": yr, "years": years, "group": grp,
            "groups": list(jh.ROAD_GROUPS), "scope": scope, "rows": rows,
            "window": [(y, season_of.get(y, y), coef.WEIGHTS[i])
                       for i, y in enumerate(data["years"])],
            "established": sum(1 for r in rows if not r["bootstrap"]),
            "bootstrapped": sum(1 for r in rows if r["bootstrap"]),
            "min_history": coef.MIN_HISTORY, "window_n": coef.WINDOW}


def _voter_identity(name: str) -> dict:
    """The identity fields for a committee member the ARCHIVE did not describe:
    today's roster when the name is still on it, otherwise the name alone. A
    member archived before the outlets existed (the five original philosophies)
    resolves here and carries no tendency, which `_jh_ballot_groups` renders as
    its own group — never as a member that vanished."""
    from app.jhsaa_committee import BY_NAME
    v = BY_NAME.get(name)
    if v is None:
        return {"name": name, "kind": "", "home": "", "area": "", "beat": "",
                "tendency": ""}
    return {"name": v.name, "kind": v.kind, "home": v.home, "area": v.area,
            "beat": v.beat, "tendency": v.tendency}


def _jh_ballot_groups(ballots: list, blurb: dict) -> list:
    """The ballots tab's blocks, in tendency order, then ONE trailing block for
    ballots whose tendency this build does not know (a pre-outlets selection).
    Built here rather than filtered in the template so no ballot can be dropped
    by a grouping the archive predates."""
    from app.jhsaa_committee import TENDENCIES
    out = []
    for t in TENDENCIES:
        bs = [b for b in ballots if b.get("tendency") == t]
        if bs:
            out.append({"key": t, "label": t.capitalize(),
                        "blurb": blurb.get(t, ""), "ballots": bs})
    rest = [b for b in ballots if b.get("tendency") not in set(TENDENCIES)]
    if rest:
        out.append({"key": "", "label": "The committee",
                    "blurb": "Archived before the voters carried a published "
                             "tendency — their weights are in the column "
                             "tooltips.", "ballots": rest})
    return out


def jhsaa_committee_view(seed: int, gender: str, group: str | None = None,
                         year: int | None = None) -> dict:
    """The at-large tracking page for the Parastate groups (`ATLARGE_GROUPS` —
    every class since the 2080 expansion, at whatever field its road plus its
    bids comes to): the composite table
    with Borda and Status, plus the five members' ballots side by side — the
    feature that makes the committee legible rather than a black box. Archived
    with the season (`committee` key), read back, never re-deliberated."""
    import app.jhsaa as jh
    import app.world as world
    from app.jhsaa_ratings import SYSTEMS
    from app.jhsaa_committee import (MEMBERS, AT_LARGE, TENDENCIES,
                                     TENDENCY_BLURB, lock_threshold,
                                     bubble_threshold)
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    # ‼️ THE 16-TEAM STATE PILOT CLASSES HAVE NO COMMITTEE (JHSAA rule 2099), so
    # from their era they drop out of the switcher for the season on screen. Keyed
    # on THAT season (the archive's `season_year`), never today's: a 3A season
    # archived at 40 still has a committee to show.
    sy = (arc or {}).get("season_year") or world.jhsaa_season_year(
        {**w, "year": yr})
    cgroups = [x for x in jh.ATLARGE_GROUPS if not jh.sixteen_state(x, sy)]
    grp = group if group in cgroups else cgroups[0]
    scope = _jh_scope(g, grp, list(jh.GROUPS), yr, years,
                      (arc or {}).get("season_year"), arc)
    ratings = ((arc or {}).get("ratings") or {}).get(grp)
    sel = ((arc or {}).get("committee") or {}).get(grp)
    # The seat count is the ARCHIVED selection's (`seats`, written by
    # `jhsaa_committee.select`) — a 7A season selected at 16 keeps reading as
    # sixteen after the move to 8. Seasons archived before the key fall back to
    # the group's current table; the road is whatever `state_field_size` says
    # (32 in every Parastate group but 1A, which keeps its 24).
    # A season archived before the key: the selection's own length IS the seat
    # count (a 7A year selected at sixteen must not read as an eight-bid one).
    seats = ((sel or {}).get("seats") or len((sel or {}).get("selected") or ())
             or jh.at_large_bids(grp) or AT_LARGE)
    road_n = jh.state_field_size(grp, sy)
    # ‼️ THE ELECTORATE IS THE ARCHIVED SELECTION'S, NOT TODAY'S (the `pi` rule,
    # the same reason the seat count is read off the archive above). A season
    # selected by the five original members renders with those five and their
    # weights; one selected by the twenty-four outlets renders with those. The
    # module is only the fallback for a season archived before `weights`.
    members = list((sel or {}).get("weights") or MEMBERS)
    # ‼️ ONE IDENTITY ROW PER ARCHIVED MEMBER, and never a filter over today's
    # roster. A season selected before `voters` existed carries the five ORIGINAL
    # member names, which match none of the twenty-four outlets — intersecting the
    # two emptied the list, which emptied `tendencies`, and the ballots tab
    # renders BY tendency, so the whole historical tab went blank while the
    # archive still held every ballot and weight. An unmatched member keeps its
    # name and carries no tendency; `_jh_ballot_groups` puts those in a group of
    # their own rather than dropping them.
    _arch = {v["name"]: v for v in ((sel or {}).get("voters") or ())}
    voters = [dict(_arch.get(m) or _voter_identity(m), name=m) for m in members]
    systems = list(((arc or {}).get("ratings") or {}).get(grp, {}).get("systems")
                   or SYSTEMS)
    base = {"gender": g, "year": yr, "years": years, "group": grp,
            "groups": cgroups, "scope": scope,
            "systems": systems, "members": members,
            "voters": voters, "n_voters": len(members),
            "tendency_blurb": dict(TENDENCY_BLURB),
            "lock_at": (sel or {}).get("lock_at") or lock_threshold(len(members)),
            "bubble_at": ((sel or {}).get("bubble_at")
                          or bubble_threshold(len(members))),
            "seats": seats, "road_n": road_n, "field_n": road_n + seats,
            # The RESOLVED season, even with no archive: the empty state's blurb
            # reads it, and None would restore the pre-pilot table.
            "season_year": sy}
    if not arc or not ratings or not sel:
        return {**base, "ready": False, "rows": [], "ballots": []}
    schools = _jh_schools(g)
    order = {"Qualified": 0, "Lock": 1, "In": 2, "Bubble": 3, "Fringe": 4,
             "Out": 5}
    # ‼️ THE BOARD REPORTS A BALLOT COUNT, NOT ONE COLUMN PER VOTER. Five voters
    # fitted beside nine system columns; twenty-four do not — thirty-three
    # columns is the horizontal-scroll table this section's own layout rules
    # exist to prevent, and "on 21 of 24 ballots" is the number the larger
    # electorate was grown to produce anyway. The per-voter detail lives in the
    # ballots tab, which is where a coach goes to see WHICH voter left them out.
    # A season archived before `appearances` folds it from the ranges.
    appearances = (sel.get("appearances")
                   or {n: sum(1 for m in members
                              if n in (sel.get("ranges") or {}).get(m, ()))
                       for n in ratings["teams"]})
    seed_borda = sel.get("seed_borda") or {}
    # Record Over Expected (owner rule 2026-09) — read off the archived
    # selection (`context`, written beside it from 2080 on); a season archived
    # before that is folded on read from its duals (`world.jhsaa_record_context`,
    # deterministic, memoised) so the board shows it for every season.
    context = sel.get("context") or world.jhsaa_record_context(w["id"], yr, g)
    rows = []
    for name, t in ratings["teams"].items():
        borda = seed_borda.get(name, sel["borda"].get(name))
        cx = context.get(name) or {}
        rows.append({**_jh_deco(schools, name, 24), "school": name,
                     "record": t["record"], "mean": t["mean"],
                     "flight_share": cx.get("flight_share"),
                     "xwin_pct": cx.get("xwin_pct"),
                     "roe": cx.get("record_over_expected"),
                     "close": (f"{cx['close_wins']}-{cx['close_losses']}"
                               if "close_wins" in cx else None),
                     "flag": cx.get("flag") or "",
                     "median": t["median"], "sigma": t["sigma"],
                     "ranks": t["ranks"],
                     "borda": borda,
                     "ballots_on": appearances.get(name),
                     "auto": name in set(sel.get("auto") or ()),
                     "status": sel["status"].get(name, "Out")})
    rows.sort(key=lambda r: (order.get(r["status"], 9),
                             -(r["borda"] or 0), r["mean"], r["school"]))
    # Ballot view: each voter's current top `seats + road` (their read of the
    # whole field question — 48 or 40), with the outlet's identity and the
    # weights it is known by. Ordered by TENDENCY so the tab reads as seven
    # arguments rather than twenty-four lists, and every entry names its market:
    # an outlet a reader cannot place is an anonymous number again.
    ident = {v["name"]: v for v in voters}
    _order = {t: i for i, t in enumerate(TENDENCIES)}
    ballots = []
    for m in sorted(members, key=lambda n: (
            _order.get((ident.get(n) or {}).get("tendency"), 99), n)):
        top = (sel["ballots"].get(m) or [])[:base["field_n"]]
        wt = sel.get("weights", {}).get(m, {})
        iv = ident.get(m) or {}
        ballots.append({"member": m,
                        "kind": iv.get("kind", ""), "home": iv.get("home", ""),
                        "area": iv.get("area", ""), "beat": iv.get("beat", ""),
                        "tendency": iv.get("tendency", ""),
                        "weights": wt,
                        # The systems this voter actually reads, heaviest first
                        # — the published philosophy in one line.
                        "reads": sorted(wt, key=lambda k: (-wt[k], k)),
                        "top": [{**_jh_deco(schools, n, 20), "school": n,
                                 "status": sel["status"].get(n, "Out")}
                                for n in top]})
    return {**base, "ready": True, "rows": rows, "ballots": ballots,
            "ballot_groups": _jh_ballot_groups(ballots, TENDENCY_BLURB),
            "has_context": bool(context),
            "selected": sel.get("selected") or [],
            "auto": sel.get("auto") or [], "locks": sel.get("locks") or []}


def _flight_order() -> tuple:
    """Every flight any JHSAA format can contest, singles then doubles, in lineup order.

    ‼️ DERIVED FROM `jhsaa.FORMATS`, NEVER TYPED (JHSAA rule 2094). This was a literal
    through S5/D5 and went stale the moment 5A's 6S/5D added S6: the flight was not
    selectable in the picker and sorted to the unknown-slot position (99) in the table.
    Deriving it means a future format's flights appear here the day it is added, which
    is the only way this list stays correct — the association has changed shape four
    times since it was written."""
    from ..jhsaa import FORMATS
    s_max = max(f.n_singles for f in FORMATS.values())
    d_max = max(f.n_doubles for f in FORMATS.values())
    return (tuple(f"S{i}" for i in range(1, s_max + 1))
            + tuple(f"D{i}" for i in range(1, d_max + 1)))


_FLIGHT_ORDER = _flight_order()


def jhsaa_flights_view(seed: int, gender: str, group: str | None = None,
                       year: int | None = None, sort: str = "delta", dir: str = "desc",
                       min_n: int = 10, slot: str | None = None) -> dict:
    """FLIGHT EFFICIENCY — one row per program and flight in the classification:
    actual win rate, the win rate the two sides' grades predicted, and the
    difference (owner request 2026-09, from the 2083 export audit). The fold is
    `world.jhsaa_flight_efficiency`, which rebuilds every roster of the season
    to resolve the archive's names (~20 s cold), so the ROUTE runs it through a
    deferred job first and this view only reads the memo back.

    Class-scoped like the rankings (a flight's expectation already prices the
    opponent, so cross-class rows would compare fine, but the page is read one
    class at a time). `min_n` hides the rows too thin to say anything —
    default ten matches; `slot` narrows to one flight."""
    import app.jhsaa as jh
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    years = world.jhsaa_years(w["id"], g)
    yr = (years[0] if years else w["year"]) if year is None else year
    arc = world.get_jhsaa(w["id"], yr, g)
    grp = group if group in jh.GROUPS else jh.GROUPS[0]
    scope = _jh_scope(g, grp, list(jh.GROUPS), yr, years,
                      (arc or {}).get("season_year"), arc)
    base = {"ready": False, "gender": g, "year": yr, "years": years, "group": grp,
            "groups": list(jh.GROUPS), "scope": scope, "sort": sort, "dir": dir,
            "min_n": min_n, "slot": slot, "slots": list(_FLIGHT_ORDER)}
    if not arc:
        return base
    data = world.jhsaa_flight_efficiency(w["id"], yr, g, world.active_salt(seed))
    schools = _jh_schools(g)
    # the class a school was ARCHIVED in (reclassification and play-up move a program)
    in_class = {name for gp, ds in (arc.get("standings") or {}).items() if gp == grp
                for rows in ds.values() for r in rows for name in [r.get("school")]}
    rows = []
    for r in data["rows"]:
        if r["school"] not in in_class or r["n"] < min_n:
            continue
        if slot and r["slot"] != slot:
            continue
        rows.append({**_jh_deco(schools, r["school"], 24), **r,
                     "slot_order": (_FLIGHT_ORDER.index(r["slot"])
                                    if r["slot"] in _FLIGHT_ORDER else 99)})
    keys = {"delta": lambda r: r["delta"], "actual": lambda r: r["actual"],
            "expected": lambda r: r["expected"], "n": lambda r: r["n"],
            "school": lambda r: r["school"].lower(), "slot": lambda r: r["slot_order"]}
    key = keys.get(sort, keys["delta"])
    rows.sort(key=key, reverse=(dir != "asc") if sort not in ("school", "slot") else (dir == "desc"))
    return {**base, "ready": True, "rows": rows, "season_year": data["season_year"],
            "beta": data["beta"], "home": data["home"], "lines": data["lines"],
            "unresolved": data["unresolved"]}


def jhsaa_coach_records_view(seed: int, gender: str, group: str | None = None,
                             board: str | None = None, sport: str | None = None) -> dict:
    """Coach records (owner, 2026-09), on the History sub-rail beside the player
    career rolls: MOST WINS (head coach, varsity duals) and MULTIPLE STATE TITLES
    (head coach of the champion). Each reads this sport or BOTH — a coach who
    moved from a girls' program to a boys' one is one career, which is why the
    overall list exists. Class-blind; `group` rides the scope bar only."""
    import app.jhsaa as jh
    import app.jhsaa_coaches as jc
    import app.world as world
    w = world.get_or_create(seed)
    g = _jh_g(gender)
    board = board if board in ("wins", "titles") else "wins"
    sport = sport if sport in ("this", "all") else "this"
    who = g if sport == "this" else None
    rows = (jc.coach_win_leaders(w["id"], who) if board == "wins"
            else jc.coach_state_titles(w["id"], who))
    years = world.jhsaa_years(w["id"], g)
    return {"gender": g, "board": board, "sport": sport, "rows": rows,
            "scope": _jh_scope(g, group if group in jh.GROUPS else jh.GROUPS[0],
                               list(jh.GROUPS), years[0] if years else 0,
                               years, None, None)}
