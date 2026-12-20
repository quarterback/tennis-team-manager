"""JHSAA coaching staffs — the people behind the coaching the association already
simulated (owner spec 2026-09, `docs/AAR-jhsaa-named-coaches.md`).

Before this module every JHSAA "coach" was a random draw seeded on the SCHOOL:
`jhsaa.coach_lens` (how well the staff reads a roster), `jhsaa.doubles_culture`
(how fast partnerships gel) and `jhsaa._coach_strategy` (the pairing philosophy).
Nobody had a name, a career or an alma mater. This module gives each program a
named STAFF and makes those three mechanics read the staff instead of the school.

‼️ EVERY COACH ROLLS AT RANDOM, INAUGURAL STAFFS INCLUDED (owner rule 2026-09).
An earlier build solved the first head's grades so the staff reproduced the old
school draws exactly; it was withdrawn because it left every inaugural head at
Adaptability 50 and Doubles instinct 50 — visibly not a random roll. The staff
REPLACES the old hidden draws. Nothing needs the owner after an update:
`ensure_staff` seats every program the first time the season rung runs.

‼️ ONE ENTITY, READ BY BOTH THE PAGES AND THE SIM. The college game has two
coach models (`coaches.program_coach`, never stored, and `coachreg`, a different
seed) that never agree; moving a registry coach there changes nothing in the sim.
Here the page and `jhsaa.district_teams` read the same rows.

‼️ RATINGS ARE IMPRINTED ONCE (owner rule). A coach's grades are rolled when the
coach is created and never develop — an assistant arrives with full ratings, which
is realistic (experienced people coach high school for fun, and retired heads step
back to help). Only the owner's editor changes a rating.

Storage is quantiles (0-1), shown as 20-80 grades. The quantile is what feeds the
existing parameter bands, and storing it (not the rounded grade) is what keeps the
inaugural reproduction exact.
"""
from __future__ import annotations

import dataclasses
import hashlib
import heapq
import json
import random
import sqlite3
import threading
from dataclasses import dataclass, field

# --------------------------------------------------------------- the model ----

#: Graded attributes, in display order. Each is stored as a quantile of the
#: 20-80 display scale — (grade − 20) / 60 — and an Elite coach may break it:
#: the roll runs to 90, so a quantile runs to 70/60 (owner rule 2026-09: "like
#: players, I would let Elite coaches break"). Every consumer of a quantile
#: either clamps (the lens) or stays in a sane range past 1.0 (checked, see the AAR).
GRADES = ("tactics", "singles", "doubles", "development", "talent_id",
          "adaptability", "builder", "feeder", "clutch", "changeover")

GRADE_LABELS = {
    "tactics": "Tactics",
    "singles": "Singles",
    "doubles": "Doubles instinct",
    "development": "Development",
    "talent_id": "Talent ID",
    "adaptability": "Adaptability",
    "builder": "Program builder",
    "feeder": "Feeder ties",
    "clutch": "Clutch",
    "changeover": "Changeover",
}

#: Staff-blended ("cover weak spots"); the rest belong to the head alone. Tactics
#: and Singles are BLENDED on purpose (owner, 2026-09): the point is that a
#: program-builder head can hire an assistant who is good at singles, doubles,
#: tactics or practice, and have the staff be good at it.
BLENDED = ("tactics", "singles", "doubles", "development", "talent_id",
           "adaptability", "builder", "feeder")
HEAD_ONLY = ("clutch", "changeover")

#: How much of the gap to the best assistant a staff closes, per attribute.
#: `effective = head + COVER * max(0, best_assistant - head)` — never above the
#: best coach on the staff, never below the head.
COVER = 0.4

PAIRINGS = ("maximize", "balanced", "traditional", "mentorship")
TEMPERAMENTS = ("broad", "steady", "senior")
TEMPERAMENT_LABELS = {"broad": "Broad rotation", "steady": "Steady",
                      "senior": "Senior-first"}

# --- HOW A COACH ROLLS (owner spec 2026-09) -------------------------------------
# ONE upstream quality roll, then the permanent attribute rolls, then nothing —
# no budget, no development, no regeneration:
#   1. a QUALITY BAND (overlapping, so a 35 can be Poor or Below Average);
#   2. the coach's own OVERALL, any integer inside that band — never a round tier
#      value — the anchor for everything after it;
#   3. an IDENTITY, whose FLOORS guarantee competence where it is built (a primary
#      of at least 50, so every coach — a Bad one included — is good at something);
#   4. every attribute rolled across a WIDE window around the overall, floored by
#      the identity. The attributes need not average back to the overall, and an
#      unrelated attribute can land as an unexpected strength.

#: (name, overall band lo, hi, share of coaches). The shares are this module's
#: call (the owner set the bands, not the mix); Average is the widest single block
#: and both tails are real — ~1 coach in 7 is Bad or Poor.
BANDS = (("Bad", 20, 32, 6), ("Poor", 25, 36, 9), ("Below average", 33, 46, 18),
         ("Average", 44, 56, 32), ("Good", 51, 68, 22), ("Excellent", 68, 79, 9),
         ("Elite", 78, 90, 4))
GRADE_MIN, GRADE_MAX = 20, 90

#: identity → (primary, primary floor, {related: floor}). Floors, never values:
#: a singles specialist's Singles is ROLLED, it just cannot finish below 50.
IDENTITIES = {
    "builder":    ("builder", 50, {"feeder": 40, "talent_id": 35}),
    "practice":   ("development", 50, {"adaptability": 40, "singles": 35,
                                       "doubles": 35}),
    "singles":    ("singles", 50, {"tactics": 40, "development": 38}),
    "doubles":    ("doubles", 50, {"tactics": 40, "changeover": 35}),
    "tactician":  ("tactics", 50, {"adaptability": 40, "changeover": 38}),
    "evaluator":  ("talent_id", 50, {"adaptability": 42, "development": 35}),
    "motivator":  ("clutch", 50, {"changeover": 42, "builder": 35}),
    "generalist": (None, 50, {}),        # one random primary; broad floors elsewhere
}
GENERALIST_FLOOR = 30
PROFILES = IDENTITIES                    # the identity is also an assistant's specialty
PROFILE_LABELS = {
    "builder": "Program builder", "practice": "Practice / development",
    "singles": "Singles specialist", "doubles": "Doubles specialist",
    "tactician": "Tactician", "evaluator": "Evaluator", "motivator": "Motivator",
    "generalist": "Generalist",
}
#: Identities retired by the 2026-09 band roll, still carried by coaches a save
#: persisted under the previous build. ‼️ NEVER REMAPPED ON LOAD: a coach's ratings
#: are imprinted and their identity is part of that record, and a remap would move
#: effects (an old "teacher" never carried the depth lean, so reading it as
#: "practice" would add one). They keep their name, their label and exactly the
#: effect they had — `JV_LEAN_PROFILES` is the one place an effect keys on one.
LEGACY_PROFILE_LABELS = {"teacher": "Teacher", "jv_whisperer": "JV whisperer",
                         "doubles_guru": "Doubles guru"}
PROFILE_LABELS.update(LEGACY_PROFILE_LABELS)
#: Identities that carry the JV / floor-raiser depth lean: the practice identity,
#: and the retired JV whisperer it replaced (so a stored one keeps its lean).
JV_LEAN_PROFILES = ("practice", "jv_whisperer")
PROFILE_WEIGHTS = {"builder": 12, "practice": 16, "singles": 14, "doubles": 14,
                   "tactician": 14, "evaluator": 10, "motivator": 10, "generalist": 10}

#: Roll windows around the overall: (below, above).
WIN_PRIMARY = (5, 30)
WIN_RELATED = (15, 20)
WIN_OTHER = (20, 15)
#: When a low overall puts the window's top under the identity floor, the top is
#: raised to leave a REAL roll of at least this many points above the floor,
#: rather than handing out the floor itself.
MIN_ROLL = 12

#: Assistants by ROSTER SIZE (owner rule): a small program carries one, a big
#: one up to three. Seats are opened by growth and never closed by shrinkage
#: while someone sits in them (`sync_seats`).
ASSISTANT_BANDS = ((20, 1), (28, 2))   # roster < 20 → 1, < 28 → 2, else 3
MAX_ASSISTANTS = 3
SLOTS = ("head", "asst1", "asst2", "asst3")


def assistants_for(roster: int) -> int:
    for bound, n in ASSISTANT_BANDS:
        if roster < bound:
            return n
    return MAX_ASSISTANTS


def to_grade(q: float) -> float:
    """A stored quantile as a grade — DISPLAY only, and never clamped (an Elite
    coach shows the 84 they rolled)."""
    return 20.0 + 60.0 * q


def to_q(grade: float) -> float:
    g = min(float(GRADE_MAX), max(float(GRADE_MIN), grade))
    return (g - 20.0) / 60.0


def _rng(*parts) -> random.Random:
    """A stable stream. blake2s, never `hash()` — the rolls are persisted, but the
    inaugural staff is also RE-DERIVED on a fresh save and must come out the same
    in every process."""
    h = hashlib.blake2s("|".join(str(p) for p in parts).encode(), digest_size=8)
    return random.Random(int(h.hexdigest(), 16))


@dataclass
class Coach:
    coach_id: str
    name: str
    grades: dict                       # {attr: quantile}
    profile: str = "generalist"        # the IDENTITY
    pairing: str = "balanced"
    temperament: str = "steady"
    hometown: str = ""
    birth_year: int = 0
    origin: str = "inaugural"          # inaugural / alumnus / college_grad / editor
    alma: str = ""                     # school ident the coach played for, if any
    player_pid: str = ""
    created: int = 0                   # season year the coach was created
    retired: int = 0                   # season year retired; 0 = active
    overall: int = 0                   # the rolled caliber (the attribute anchor)
    tier: str = ""                     # the quality band it was rolled in

    def grade(self, attr: str) -> int:
        return round(to_grade(self.grades.get(attr, 0.5)))


def roll_band(rng: random.Random) -> tuple[str, int]:
    """Step 1 and 2: the quality band, then the coach's own overall inside it."""
    name, lo, hi, _w = rng.choices(BANDS, weights=[b[3] for b in BANDS])[0]
    return name, rng.randint(lo, hi)


def _window(overall: int, win: tuple[int, int], floor: int) -> tuple[int, int]:
    lo = max(GRADE_MIN, overall - win[0], floor)
    hi = min(GRADE_MAX, overall + win[1])
    if hi < lo + MIN_ROLL:
        hi = min(GRADE_MAX, lo + MIN_ROLL)
    return lo, max(lo, hi)


def roll_grades(rng: random.Random, profile: str, overall: int) -> dict:
    """Steps 3 and 4: every attribute, rolled once, as quantiles. Wide windows
    around `overall`, floored by the identity — independent rolls, no shared
    budget, nothing averaging back to the overall."""
    primary, pfloor, related = IDENTITIES.get(profile, IDENTITIES["generalist"])
    if primary is None:                                     # the generalist
        primary = rng.choice(GRADES)
        related = {a: GENERALIST_FLOOR for a in GRADES if a != primary}
    out = {}
    for a in GRADES:
        if a == primary:
            lo, hi = _window(overall, WIN_PRIMARY, pfloor)
        elif a in related:
            lo, hi = _window(overall, WIN_RELATED, related[a])
        else:
            lo, hi = _window(overall, WIN_OTHER, GRADE_MIN)
        out[a] = to_q(rng.randint(lo, hi))
    return out


def roll_profile(rng: random.Random) -> str:
    names = list(PROFILE_WEIGHTS)
    return rng.choices(names, weights=[PROFILE_WEIGHTS[n] for n in names])[0]


def roll_coach(rng: random.Random, profile: str | None = None) -> tuple:
    """The whole creation roll: (identity, tier, overall, grades). The ONLY way a
    coach's ratings come into being; nothing re-runs it."""
    profile = profile or roll_profile(rng)
    tier, overall = roll_band(rng)
    return profile, tier, overall, roll_grades(rng, profile, overall)


def roll_name(rng: random.Random, team_gender: str) -> str:
    from generators import draw_us_weighted
    male_share = 0.70 if team_gender == "boys" else 0.45
    sex = "male" if rng.random() < male_share else "female"
    nm, _ = draw_us_weighted(random.Random(rng.randrange(1 << 30)), sex)
    return nm


# ---------------------------------------------------------- the mechanics ----

def culture_of(q: float) -> float:
    """Doubles instinct → the `doubles_culture` multiplier. Grade 50 (q 0.5) is
    exactly 1.0, the untagged value; the top of the scale reaches the tagged band's
    3.0 and the bottom slows partnerships to 0.75."""
    if q < 0.5:
        return 0.75 + 0.5 * q
    return 1.0 + 4.0 * (q - 0.5)


def effective(head: Coach | None, assistants: list[Coach]) -> dict:
    """The staff's effective quantile per attribute — "cover weak spots"."""
    out = {}
    for a in GRADES:
        h = head.grades.get(a, 0.5) if head else 0.5
        if a in BLENDED and assistants:
            b = max(x.grades.get(a, 0.5) for x in assistants)
            if b > h:
                h = h + COVER * (b - h)
        out[a] = h
    return out


# --- STAGE B dials (owner spec 2026-09). Each is the ONLY knob for its effect;
# set one to 0 and that effect is gone. Every one is centred on grade 50, so an
# average staff changes nothing and the association's average is unchanged. ----
DEV_K = 0.40           # development: grade 20 → ×0.80 yearly capacity, 80 → ×1.20
LEAN_K = 0.20          # JV/floor-raiser lean: tilt of that multiplier toward depth
CLUTCH_MISS = 0.35     # chance a grade-20 head settles for the 2nd-best postseason lineup
CHANGEOVER_K = 0.8     # engine.fast set-break roll scale (≈±1-2 pts best vs worst coach)
TACTICS_K = 0.5        # the game plan: how much a better tactician scales the STYLE
                       # MATCHUP edge (engine.fast.style_edge) — the favoured side's
                       # coach amplifies it, the other side's coach blunts it; a flat
                       # matchup stays zero, so it only acts where style already did
SINGLES_K = 1.2        # singles coaching: ± OVR points per side at the singles
                       # flights, per unit of quantile off grade 50 (best vs worst
                       # staff ≈ 1.4 OVR — home court is 1-4 for a whole dual)
FEEDER_K = 0.04        # ± freshman head start (share of peak) at the top/bottom
RETENTION_MAX = 2      # ± players a class at the culture extremes
MENTOR_K = 0.08        # mentorship: up to +8% of a year's growth for a mentored
                       # freshman/sophomore, scaled by how much they played
CULTURE_KEEP = 0.8     # culture carried year to year (the rest moves to the staff)
TEMPERAMENT_ROTATE = {"broad": 1.5, "steady": 1.0, "senior": 0.5}
TEMPERAMENT_REST = {"broad": 1.2, "steady": 1.0, "senior": 0.8}


@dataclass(frozen=True)
class StaffEffect:
    """What the season reads for one program. Stage A routes the lens, doubles
    culture and pairing through the staff; Stage B adds the rest. Plain values so
    `jhsaa` needs no import of this module. Every Stage B field defaults to the
    neutral value, which is also how a history row written before Stage B reads."""
    lens: object            # jhsaa.CoachLens
    culture: float
    strategy: str
    dev: float = 1.0        # yearly-capacity multiplier (staff Development)
    lean: float = 0.0       # −1 top-leaning … +1 depth-leaning (JV/floor-raiser)
    clutch: float | None = None       # head's Clutch quantile; None = no effect
    changeover: float | None = None   # head's Changeover quantile; None = no effect
    temperament: str = "steady"
    builder: float = 0.5    # staff Program builder quantile (feeds culture)
    feeder: float = 0.5     # staff Feeder ties quantile (freshman head start)
    tactics: float | None = None      # staff Tactics quantile (style-matchup scale)
    singles: float | None = None      # staff Singles quantile (singles flights)
    # COACH INVESTMENT (owner spec 2026-09): the Future Value weight (the staff's
    # Development quantile) and the Program Interest weight (Program builder,
    # tilted by the head's temperament — Senior-first up, Broad rotation down).
    # None = a history row from before the terms existed: BOTH off, so an
    # archived season keeps reading as it was played.
    future: float | None = None
    loyalty: float | None = None
    # THE HEAD-COACH BOND (owner spec 2026-10, the attribute-development model):
    # the head's program-development reliability going INTO this season, folded
    # from PRIOR archived seasons only (`head_bond`), bounded 0.85–1.15. It scales
    # the staff's teaching offers (`jhsaa_develop`) and nothing a match reads.
    # None = a history row from before it existed = neutral 1.0.
    bond: float | None = None
    bond_detail: dict | None = None   # achievement components and annuity tracking

    def fingerprint(self) -> tuple:
        # Everything that changes how a SEASON plays (rosters read history, not
        # this, so dev/lean/builder/feeder are already fixed by the season year).
        return (round(self.lens.read, 12), round(self.lens.trust, 12),
                round(self.lens.form, 12), round(self.culture, 12), self.strategy,
                None if self.clutch is None else round(self.clutch, 9),
                None if self.changeover is None else round(self.changeover, 9),
                self.temperament,
                None if self.tactics is None else round(self.tactics, 9),
                None if self.singles is None else round(self.singles, 9),
                None if self.future is None else round(self.future, 9),
                None if self.loyalty is None else round(self.loyalty, 9))


def lens_of(talent_id: float, adaptability: float):
    """Talent ID and Adaptability → the coach lens.

    `jhsaa.coach_lens` drives all three weights off ONE draw `q`. Talent ID takes
    that role (misread size, and the overall lean on proof and form); Adaptability
    TILTS the lean — an adaptable coach trusts incumbents less and acts on results
    more, a stubborn one the reverse. At adaptability 0.5 the tilt is exactly zero,
    which is how an inaugural staff reproduces `coach_lens(q)` to the bit."""
    from . import jhsaa
    base = 1.0 - talent_id
    tilt = 0.5 - adaptability

    def lerp(band, t):
        t = min(1.0, max(0.0, t))
        return band[0] + (band[1] - band[0]) * t
    if tilt == 0.0:
        return jhsaa.CoachLens(read=lerp(jhsaa.COACH_READ, base),
                               trust=lerp(jhsaa.COACH_TRUST, base),
                               form=lerp(jhsaa.COACH_FORM, base))
    return jhsaa.CoachLens(read=lerp(jhsaa.COACH_READ, base),
                           trust=lerp(jhsaa.COACH_TRUST, base + tilt),
                           form=lerp(jhsaa.COACH_FORM, base - tilt))


def staff_effect(head: Coach | None, assistants: list[Coach]) -> StaffEffect | None:
    if head is None:
        return None
    eff = effective(head, assistants)
    culture = culture_of(eff["doubles"])
    lean = 0.0
    for c in [head] + list(assistants):
        if c.profile in JV_LEAN_PROFILES:
            lean = 1.0 if c is head else max(lean, 0.5)
    return StaffEffect(lens=lens_of(eff["talent_id"], eff["adaptability"]),
                       culture=culture, strategy=head.pairing,
                       dev=1.0 + DEV_K * (eff["development"] - 0.5),
                       lean=lean,
                       clutch=head.grades.get("clutch", 0.5),
                       changeover=head.grades.get("changeover", 0.5),
                       temperament=head.temperament,
                       builder=eff["builder"], feeder=eff["feeder"],
                       tactics=eff["tactics"], singles=eff["singles"],
                       future=eff["development"],
                       loyalty=(0.6 * eff["builder"]
                                + 0.4 * LOYALTY_TEMPERAMENT.get(head.temperament, 0.5)))


#: How the head's participation temperament tilts Program Interest: a
#: Senior-first head rewards tenure, a Broad-rotation head spreads chances instead.
LOYALTY_TEMPERAMENT = {"senior": 1.0, "steady": 0.5, "broad": 0.25}


def effect_fingerprint(staff: dict | None) -> str:
    """A small digest of a gender's staff map, for `run_season`'s memo key — a
    season played under a different staff is a different season."""
    if not staff:
        return ""
    h = hashlib.blake2s(digest_size=10)
    for k in sorted(staff):
        h.update(repr((k, staff[k].fingerprint())).encode())
    return h.hexdigest()


# ----------------------------------------------------- the inaugural staff ----

def _cid(world_id, *parts) -> str:
    h = hashlib.blake2s("|".join(str(p) for p in parts).encode(), digest_size=6)
    return f"jc{world_id}-{h.hexdigest()}"


def inaugural_staff(school, n_assistants: int, salt: str, season_year: int,
                    world_id: int = 0, hometowns: list | None = None) -> list[Coach]:
    """A program's first staff: `[head, asst1, …]`, EVERY grade and philosophy
    rolled at random (owner rule 2026-09 — "the attributes roll randomly for all
    coaches"). Nothing is solved or pinned to the school draws the association
    used before coaches existed: the staff REPLACES those draws, so the first
    season with coaches plays under the people, not the old hidden numbers.

    Deterministic per (salt, program, gender, seat) — the same save rolls the
    same staff — and needs no input from the owner: `ensure_staff` seats every
    program the first time the rung runs after an update."""
    towns = hometowns or [school.city]
    staff = []
    for i in range(1 + n_assistants):
        slot = SLOTS[i]
        rng = _rng("jhsaa-coach", salt, school.ident, school.gender, slot)
        profile, tier, overall, grades = roll_coach(rng)
        age = int(rng.triangular(32, 64, 47) if i == 0 else rng.triangular(23, 68, 40))
        hometown = school.city if rng.random() < 0.55 else rng.choice(towns)
        c = Coach(coach_id=_cid(world_id, salt, school.ident, school.gender, slot),
                  name=roll_name(rng, school.gender), grades=grades,
                  profile=profile,
                  pairing=rng.choice(PAIRINGS),
                  temperament=rng.choice(TEMPERAMENTS),
                  hometown=hometown, birth_year=season_year - age,
                  origin="inaugural", created=season_year,
                  overall=overall, tier=tier)
        staff.append(c)
    return staff


# ------------------------------------------------------------ persistence ----

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jhsaa_coach (
  world_id INTEGER, coach_id TEXT, name TEXT, data TEXT,
  PRIMARY KEY (world_id, coach_id)
);
CREATE TABLE IF NOT EXISTS jhsaa_coach_seat (
  world_id INTEGER, ident TEXT, gender TEXT, slot TEXT, coach_id TEXT,
  since INTEGER, jv_head INTEGER DEFAULT 0,
  PRIMARY KEY (world_id, ident, gender, slot)
);
CREATE INDEX IF NOT EXISTS ix_jhsaa_coach_seat_coach ON jhsaa_coach_seat(world_id, coach_id);
CREATE TABLE IF NOT EXISTS jhsaa_coach_history (
  world_id INTEGER, year INTEGER, ident TEXT, gender TEXT, slot TEXT,
  coach_id TEXT, school TEXT, classification TEXT, grp TEXT,
  wins INTEGER, losses INTEGER, ties INTEGER, eff TEXT
);
CREATE INDEX IF NOT EXISTS ix_jhsaa_coach_hist ON jhsaa_coach_history(world_id, year, gender);
CREATE INDEX IF NOT EXISTS ix_jhsaa_coach_hist_coach ON jhsaa_coach_history(world_id, coach_id);
-- ‼️ THE CAROUSEL ASKS ONE PROGRAM'S HEAD RUN PER HEAD (`_head_run`): (world, gender,
-- ident) narrows it to that program's rows. Without this the only usable index was
-- `(world_id, …)`, so every one of ~1,700 head queries scanned the WHOLE world's
-- coaching history — cost that grows with every season the save has played.
CREATE INDEX IF NOT EXISTS ix_jhsaa_coach_hist_seat ON jhsaa_coach_history(world_id, gender, ident, slot, year);
CREATE TABLE IF NOT EXISTS jhsaa_coach_event (
  world_id INTEGER, year INTEGER, coach_id TEXT, ident TEXT, gender TEXT,
  slot TEXT, event TEXT, note TEXT
);
CREATE INDEX IF NOT EXISTS ix_jhsaa_coach_event ON jhsaa_coach_event(world_id, coach_id);
-- THE ALUMNI INDEX: every JHSAA senior at graduation, written when the season is
-- archived. JHSAA players are otherwise regenerated from seed and never stored, so
-- without this there is no list of former players to hire from.
CREATE TABLE IF NOT EXISTS jhsaa_alumni (
  world_id INTEGER, pid TEXT, gender TEXT, ident TEXT, school TEXT, grad_year INTEGER,
  name TEXT, style TEXT, trait TEXT, ovr REAL, rank INTEGER, honored INTEGER,
  PRIMARY KEY (world_id, pid)
);
CREATE INDEX IF NOT EXISTS ix_jhsaa_alumni_school ON jhsaa_alumni(world_id, ident, gender);
-- The coaching carousel's proposals (a button, never a rung — see below).
CREATE TABLE IF NOT EXISTS jhsaa_coach_carousel (
  world_id INTEGER, year INTEGER, status TEXT, data TEXT
);
"""

_TABLES = ("jhsaa_coach", "jhsaa_coach_seat", "jhsaa_coach_history", "jhsaa_coach_event",
           "jhsaa_alumni", "jhsaa_coach_carousel", "jhsaa_preseason", "jhsaa_coach_award")


def _conn():
    """A world connection. ‼️ No `executescript(_SCHEMA)` here: `world._db()`
    ensures it once per process, and a CREATE on every open takes the write lock
    — "database is locked" whenever the season rung holds its transaction (the
    `worldconfig` lesson in CLAUDE.md)."""
    from . import world
    return world._db()


def reset() -> None:
    conn = _conn()
    conn.executescript("".join(f"DELETE FROM {t};" for t in _TABLES))
    conn.commit()
    conn.close()
    with _outlook_lock:
        _outlook_cache.clear()


def _coach_row(c: Coach) -> str:
    return json.dumps({k: getattr(c, k) for k in (
        "grades", "profile", "pairing", "temperament", "hometown", "birth_year",
        "origin", "alma", "player_pid", "created", "retired", "overall", "tier")})


_COACH_FIELDS = ("grades", "profile", "pairing", "temperament", "hometown",
                 "birth_year", "origin", "alma", "player_pid", "created", "retired",
                 "overall", "tier")


def _coach_from(coach_id: str, name: str, data: str) -> Coach:
    """A stored coach. Unknown keys are ignored, so a row written by an earlier
    build (which carried reproduction pins) still loads."""
    d = json.loads(data)
    return Coach(coach_id=coach_id, name=name,
                 **{k: v for k, v in d.items() if k in _COACH_FIELDS})


def save_coach(conn, world_id: int, c: Coach) -> None:
    conn.execute("INSERT OR REPLACE INTO jhsaa_coach (world_id, coach_id, name, data)"
                 " VALUES (?,?,?,?)", (world_id, c.coach_id, c.name, _coach_row(c)))


def _event(conn, world_id, year, coach_id, ident, gender, slot, event, note=""):
    conn.execute("INSERT INTO jhsaa_coach_event (world_id, year, coach_id, ident,"
                 " gender, slot, event, note) VALUES (?,?,?,?,?,?,?,?)",
                 (world_id, year, coach_id, ident, gender, slot, event, note))


def ensure_staff(world_id: int, season_year: int, salt: str) -> int:
    """Seat an inaugural staff for every sponsoring program that has no head
    seat yet. Idempotent — a program seated once is never re-rolled, and a
    program that starts sponsoring later is seated the first season it plays.
    Returns how many programs were seated."""
    from . import jhsaa
    with _seat_lock:
        return _ensure_staff(jhsaa, world_id, season_year, salt)


def _seated_heads(conn, world_id: int) -> set:
    return {(r[0], r[1]) for r in conn.execute(
        "SELECT ident, gender FROM jhsaa_coach_seat"
        " WHERE world_id=? AND slot='head'", (world_id,))}


def _ensure_staff(jhsaa, world_id: int, season_year: int, salt: str) -> int:
    # 1. WHO IS MISSING, read without any lock.
    conn = _conn()
    try:
        have = _seated_heads(conn, world_id)
    finally:
        conn.close()
    # 2. ROLL THEIR STAFFS BEFORE TAKING THE WRITE LOCK. ‼️ `load_schools` and
    # `roster_size` open connections of their own (override and config reads, and
    # a config read can CREATE a table): run under our BEGIN IMMEDIATE they wait
    # on our own lock and the seater times out on itself — measured, every
    # caller failed "database is locked". So everything that might touch the
    # database is done here, and the locked section below only writes.
    todo = []
    for gender in ("girls", "boys"):
        schools = jhsaa.load_schools(gender)
        towns = sorted({s.city for s in schools})
        for s in schools:
            if (s.ident, gender) in have:
                continue
            n_ast = assistants_for(jhsaa.roster_size(s.classification, s.key, salt))
            todo.append((s.ident, gender,
                         inaugural_staff(s, n_ast, salt, season_year, world_id, towns)))
    if not todo:
        return 0
    # 3. THE WRITE LOCK, THEN RE-READ, THEN WRITE. A concurrent seater (another
    # process, or the rung) may have committed since step 1; BEGIN IMMEDIATE makes
    # the re-read and the writes one critical section, so a program somebody else
    # just seated is skipped rather than seated twice with duplicate events.
    conn = _conn()
    try:
        if conn.in_transaction:
            conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        have = _seated_heads(conn, world_id)
        n = 0
        for ident, gender, staff in todo:
            if (ident, gender) in have:
                continue
            for i, c in enumerate(staff):
                save_coach(conn, world_id, c)
                conn.execute(
                    "INSERT OR REPLACE INTO jhsaa_coach_seat (world_id, ident, gender,"
                    " slot, coach_id, since, jv_head) VALUES (?,?,?,?,?,?,?)",
                    (world_id, ident, gender, SLOTS[i], c.coach_id, season_year,
                     int(i == 1)))
                _event(conn, world_id, season_year, c.coach_id, ident, gender,
                       SLOTS[i], "existing", "on staff when coaches were introduced")
            n += 1
        conn.commit()
        return n
    finally:
        conn.close()


_seated: set = set()     # (db, world_id) already confirmed to have staffs
# ‼️ FIRST-TIME SEATING IS SINGLE-FLIGHT. Two requests reaching a coach surface on a
# save with no staffs both passed the memo and the probe and both entered
# `ensure_staff`: the second either timed out on SQLite's lock or, after the first
# committed, re-read an out-of-date "who has a head" set and appended every
# inaugural event a second time. The lock serialises this process (the one gthread
# worker); `ensure_staff` also takes the DATABASE write lock before it reads, which
# covers a second process and the season rung. Re-entrant because ensure_seated
# calls ensure_staff under it.
_seat_lock = threading.RLock()


def ensure_seated(world_id: int, season_year: int, salt: str) -> None:
    """Seat every program's staff NOW if this world has none yet — for the PAGES
    (owner report 2026-09: "you don't display them"). `ensure_staff` otherwise
    only runs inside the season rung, so a save opened after this build showed
    no coaches anywhere until its next season was simulated, and the program
    page's staff panel simply did not render.

    Cost: one indexed probe, memoised per (database, world) so later requests
    pay nothing; the one-time seating is ~1 s for the whole association. It
    rolls the SAME staffs the rung would (same salt, same season year, same
    seeds), so seating here or at the rung is indistinguishable."""
    from .dbpath import resolve_db_path
    key = (resolve_db_path(), world_id)
    if key in _seated:                 # the fast path: no lock once seated
        return
    with _seat_lock:
        if key in _seated:             # another request seated it while we waited
            return
        conn = _conn()
        try:
            have = conn.execute("SELECT 1 FROM jhsaa_coach_seat WHERE world_id=? LIMIT 1",
                                (world_id,)).fetchone()
        finally:
            conn.close()
        if not have:
            ensure_staff(world_id, season_year, salt)
        _seated.add(key)


def directory(world_id: int, gender: str) -> list[dict]:
    """Every program's HEAD coach and staff size, for the Coaches page — one read
    of the seats and one of the coaches, never a query per program."""
    from . import jhsaa
    rows = seats(world_id, gender)
    by = {}
    for r in rows:
        by.setdefault(r["ident"], []).append(r)
    out = []
    for s in jhsaa.load_schools(gender):
        seat_rows = by.get(s.ident, [])
        head = next((r["coach"] for r in seat_rows if r["slot"] == "head"), None)
        if head is None:
            continue
        ast = [r["coach"] for r in seat_rows if r["slot"] != "head" and r["coach"]]
        eff = effective(head, ast)
        out.append({"school": s.name, "group": s.group, "head": head,
                    "identity": PROFILE_LABELS.get(head.profile, head.profile),
                    "staff": 1 + len(ast),
                    "vacant": sum(1 for r in seat_rows if not r["coach"]),
                    "staff_best": max(round(to_grade(v)) for v in eff.values())})
    out.sort(key=lambda r: (-(r["head"].overall or 0), r["school"]))
    return out


def _load_coaches(conn, world_id: int, ids) -> dict:
    ids = [i for i in set(ids) if i]
    out = {}
    for k in range(0, len(ids), 500):
        chunk = ids[k:k + 500]
        q = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT coach_id, name, data FROM jhsaa_coach"
                              f" WHERE world_id=? AND coach_id IN ({q})",
                              (world_id, *chunk)):
            out[r[0]] = _coach_from(r[0], r[1], r[2])
    return out


def seats(world_id: int, gender: str | None = None, ident: str | None = None) -> list:
    """Seat rows `[{ident, gender, slot, coach, since, jv_head}]`, coaches resolved
    in ONE extra query."""
    conn = _conn()
    try:
        sql = ("SELECT ident, gender, slot, coach_id, since, jv_head FROM jhsaa_coach_seat"
               " WHERE world_id=?")
        args = [world_id]
        if gender:
            sql += " AND gender=?"
            args.append(gender)
        if ident:
            sql += " AND ident=?"
            args.append(ident)
        rows = conn.execute(sql, args).fetchall()
        coaches = _load_coaches(conn, world_id, [r[3] for r in rows])
    finally:
        conn.close()
    return [{"ident": r[0], "gender": r[1], "slot": r[2], "coach": coaches.get(r[3]),
             "since": r[4], "jv_head": bool(r[5])} for r in rows]


def _staffs(rows) -> dict:
    """`{(ident, gender): (head, [assistants])}` from seat rows."""
    out: dict = {}
    for r in sorted(rows, key=lambda r: SLOTS.index(r["slot"])):
        key = (r["ident"], r["gender"])
        head, ast = out.get(key, (None, []))
        if r["coach"] is None:
            out[key] = (head, ast)
        elif r["slot"] == "head":
            out[key] = (r["coach"], ast)
        else:
            out[key] = (head, ast + [r["coach"]])
    return out


def current_effects(world_id: int, gender: str) -> dict:
    """`{school.key: StaffEffect}` for one gender from the CURRENT seats — one
    read for the whole association."""
    out = {}
    for (ident, g), (head, ast) in _staffs(seats(world_id, gender)).items():
        eff = staff_effect(head, ast)
        if eff is not None:
            out[f"{ident}|{g}"] = eff
    return out


def _eff_to_json(e: StaffEffect) -> str:
    return json.dumps({"read": e.lens.read, "trust": e.lens.trust, "form": e.lens.form,
                       "culture": e.culture, "strategy": e.strategy,
                       "dev": e.dev, "lean": e.lean, "clutch": e.clutch,
                       "changeover": e.changeover, "temperament": e.temperament,
                       "builder": e.builder, "feeder": e.feeder,
                       "tactics": e.tactics, "singles": e.singles,
                       "future": e.future, "loyalty": e.loyalty,
                       "bond": e.bond, "bond_detail": e.bond_detail})


def _eff_from_json(s: str) -> StaffEffect:
    """‼️ TOLERANT OF A STAGE A ROW: a season archived before Stage B carries only
    the first five keys, and reads back NEUTRAL for everything else — so Stage B
    reaches only seasons played under it, with no era setting (the `_relabel`
    idiom: derive on read, never migrate)."""
    from . import jhsaa
    d = json.loads(s)
    return StaffEffect(lens=jhsaa.CoachLens(read=d["read"], trust=d["trust"],
                                            form=d["form"]),
                       culture=d["culture"], strategy=d["strategy"],
                       dev=d.get("dev", 1.0), lean=d.get("lean", 0.0),
                       clutch=d.get("clutch"), changeover=d.get("changeover"),
                       temperament=d.get("temperament", "steady"),
                       builder=d.get("builder", 0.5), feeder=d.get("feeder", 0.5),
                       tactics=d.get("tactics"), singles=d.get("singles"),
                       future=d.get("future"), loyalty=d.get("loyalty"),
                       bond=d.get("bond"), bond_detail=d.get("bond_detail"))


def season_effects(world_id: int, year: int, gender: str) -> dict:
    """The staff effects a season was PLAYED with: the archived history when that
    season is archived (so the recruit hand-off replays the archived season even
    if the owner has since moved a coach), else the current seats."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT ident, eff FROM jhsaa_coach_history"
            " WHERE world_id=? AND year=? AND gender=? AND slot='head' AND eff IS NOT NULL",
            (world_id, year, gender)).fetchall()
    finally:
        conn.close()
    if rows:
        return {f"{r[0]}|{gender}": _eff_from_json(r[1]) for r in rows}
    return current_effects(world_id, gender)


def record_season(conn, world_id: int, year: int, gender: str, teams, effects: dict,
                  season_year: int) -> None:
    """Archive who coached each program this season, with the effects the season
    was played under, and open any seat a grown roster now warrants.

    Written on the rung's own connection, inside its transaction, beside
    `world_jhsaa_standing`. ‼️ Never `executescript` here — it COMMITS the rung's
    open transaction; the schema is already ensured by `world.init_schema`."""
    seat_rows = conn.execute(
        "SELECT ident, slot, coach_id FROM jhsaa_coach_seat WHERE world_id=? AND gender=?",
        (world_id, gender)).fetchall()
    by_ident: dict = {}
    heads = _load_coaches(conn, world_id, [cid for ident, slot, cid in seat_rows
                                           if slot == "head" and cid])
    for ident, slot, cid in seat_rows:
        by_ident.setdefault(ident, {})[slot] = cid
    hist = []
    for t in teams:
        s = t.school
        slots = by_ident.get(s.ident, {})
        eff = effects.get(s.key)
        for slot, cid in sorted(slots.items(), key=lambda kv: SLOTS.index(kv[0])):
            if not cid:
                continue
            if slot == "head" and eff is not None:
                # THE BOND going into this season — PRIOR seasons only, so the
                # season being archived can never rate itself (owner spec 2026-10).
                bond_data = head_bond_details(conn, world_id, cid, year, gender,
                                              coach=heads.get(cid), season_year=season_year)
                eff = dataclasses.replace(eff, bond=bond_data["bond"], bond_detail=bond_data)
            hist.append((world_id, year, s.ident, gender, slot, cid, s.name,
                         s.classification, s.group, t.wins, t.losses, t.ties,
                         _eff_to_json(eff) if (slot == "head" and eff) else None))
        # SEATS FOLLOW THE ROSTER, WITH HYSTERESIS: growth opens a vacant seat;
        # shrinkage never removes anybody.
        want = assistants_for(len(t.roster))
        for i in range(1, want + 1):
            if SLOTS[i] not in slots:
                conn.execute(
                    "INSERT OR IGNORE INTO jhsaa_coach_seat (world_id, ident, gender,"
                    " slot, coach_id, since, jv_head) VALUES (?,?,?,?,?,?,0)",
                    (world_id, s.ident, gender, SLOTS[i], None, season_year))
    conn.executemany(
        "INSERT INTO jhsaa_coach_history (world_id, year, ident, gender, slot, coach_id,"
        " school, classification, grp, wins, losses, ties, eff)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", hist)
    # A new archived year changes what a roster build reads. The rung invalidates
    # AGAIN after its commit (`world.run_jhsaa`) — this one alone would let a
    # concurrent reader re-cache the pre-commit history.
    from . import jhsaa
    jhsaa.invalidate_staff_history()


# ------------------------------------------- the attribute-development model ----
#
# Owner spec 2026-10 (`app/jhsaa_develop.py`, `docs/AAR-jhsaa-attribute-development-
# stock.md`). Two things the staff contributes to it live here because they are
# properties of COACHES: what each coach teaches, and the head's bond.
# THE HEAD-COACH BOND: how a coach's PROGRAM has developed over time.
# These are reputation points, separate from the coach's permanent TEACHING
# grades. An ordinary .500 season is a neutral starting point. Winning district
# titles consistently matters; State and TOC results add distinction.
#
# BOND ANNUITY: age >40 and >10 consecutive completed seasons as this program's
# head. Successful years earned after qualification receive 25% extra credit.
# The annuity is specific to the school and resets when the head moves.
# A DEVELOPMENT SPECIALIST age 55+ retains a neutral-or-better bond floor and
# can raise but not lower the bond earned in their preceding head season.
BOND_RECENCY = (1.0, 0.8, 0.6, 0.45, 0.3)
BOND_K = 0.15
BOND_BAND = (0.85, 1.15)
BOND_NEUTRAL_SCORE = 16.0
BOND_SCORE_SPAN = 45.0
BOND_ANNUITY_YEARS = 10
BOND_ANNUITY_AGE = 40
BOND_ANNUITY_BONUS = 0.25
BOND_DEVELOPER_AGE = 55
BOND_DEVELOPER_Q = 0.75
BOND_DEVELOPER_PROFILES = ("practice", "teacher", "jv_whisperer")
BOND_DISTRICT = 12.0
BOND_ROAD_UNIT = 5.0
BOND_TOC = 8.0


def _bond_pct(w, l, t=0):
    n = (w or 0) + (l or 0) + (t or 0)
    return ((w or 0) + 0.5 * (t or 0)) / n if n else 0.5


def _bond_season_row(conn, world_id, year, gender, ident, school):
    """Read the previous season by stable program identity, across renames.

    The program's name on today's coach row may differ from the name that was
    archived last season. The previous head's history row holds that season's
    actual name, even when the head coach also changed. Use the existing
    (world_id, gender, ident, slot, year) index rather than guessing a name.
    For years before coach history was recorded, retain the old exact-name
    lookup as a fallback.
    """
    try:
        r = conn.execute(
            "SELECT s.data FROM jhsaa_coach_history h"
            " JOIN world_jhsaa_season_row s ON s.world_id=h.world_id"
            " AND s.year=h.year AND s.gender=h.gender AND s.school=h.school"
            " WHERE h.world_id=? AND h.year=? AND h.gender=?"
            " AND h.ident=? AND h.slot='head' LIMIT 1",
            (world_id, year, gender, ident)).fetchone()
        if r is None:
            r = conn.execute(
                "SELECT data FROM world_jhsaa_season_row"
                " WHERE world_id=? AND year=? AND gender=? AND school=? LIMIT 1",
                (world_id, year, gender, school)).fetchone()
        return json.loads(r[0]) if r and r[0] else {}
    except (sqlite3.Error, ValueError, TypeError):
        return {}


def _bond_annual_points(conn, world_id, gender, h, birth_year):
    """Earned points for a completed season, with its own annuity eligibility."""
    y, school, row = h["year"], h["school"], h["row"]
    pct = _bond_pct(h["wins"], h["losses"], h["ties"])
    before = _bond_season_row(conn, world_id, y - 1, gender, h["ident"], school)
    previous = (_bond_pct(before.get("wins"), before.get("losses"))
                if before and before.get("wins") is not None else None)
    change = pct - previous if previous is not None else 0.0
    improvement = max(-10.0, min(10.0, 50.0 * change))
    district = bool(row.get("district_title") or row.get("place") == 1)
    # The first entry in unit_wins is the DISTRICT trophy, when present.
    road_units = max(0, len(row.get("unit_wins") or ()) - int(district))
    place = row.get("state_place") or 0
    try:
        place = int(place)
    except (ValueError, TypeError):
        place = 0
    if row.get("champion") or place == 1:
        state_points = 30.0
    elif 0 < place <= 2:
        state_points = 23.0
    elif 0 < place <= 4:
        state_points = 17.0
    elif 0 < place <= 8:
        state_points = 11.0
    else:
        state_points = 4.0 if row.get("made_state") else 0.0
    wins_points = 20.0 * pct
    district_points = BOND_DISTRICT if district else 0.0
    road_points = BOND_ROAD_UNIT * road_units
    toc_points = BOND_TOC if row.get("toc_champion") else 0.0
    tenure_points = min(8.0, 0.8 * h["tenure"])
    age = (h["season_year"] - birth_year) if birth_year else 0
    annuity = bool(h["tenure"] > BOND_ANNUITY_YEARS and age > BOND_ANNUITY_AGE)
    # Do not multiply tenure or the ordinary .500 baseline. Only actual success.
    success = (max(0.0, wins_points - 10.0) + max(0.0, improvement)
               + district_points + road_points + state_points + toc_points)
    annuity_bonus = BOND_ANNUITY_BONUS * success if annuity else 0.0
    total = (wins_points + improvement + district_points + road_points
             + state_points + toc_points + tenure_points + annuity_bonus)
    return {"season_year": h["season_year"], "win_pct": round(pct, 4),
            "previous_pct": None if previous is None else round(previous, 4),
            "yoy_change": round(change, 4), "wins_points": round(wins_points, 3),
            "improvement_points": round(improvement, 3), "district_title": int(district),
            "district_points": district_points, "road_units": road_units,
            "road_points": road_points, "state_appearance": int(bool(row.get("made_state"))),
            "state_points": state_points, "state_title": int(bool(row.get("champion") or place == 1)),
            "toc_title": int(bool(row.get("toc_champion"))), "toc_points": toc_points,
            "tenure": h["tenure"], "tenure_points": round(tenure_points, 3),
            "annuity_active": int(annuity), "annuity_bonus": round(annuity_bonus, 3),
            "total": round(total, 3)}


def head_bond_details(conn, world_id: int, coach_id: str, year: int, gender: str,
                      coach: Coach | None = None, season_year: int | None = None) -> dict:
    """Entering-season bond and auditable scoring. Prior seasons only."""
    from .world import BASE_YEAR
    if season_year is None:
        season_year = BASE_YEAR + year + 1
    if coach is None:
        r = conn.execute("SELECT name, data FROM jhsaa_coach"
                         " WHERE world_id=? AND coach_id=?", (world_id, coach_id)).fetchone()
        if r:
            coach = _coach_from(coach_id, r[0], r[1])
    birth = coach.birth_year if coach else 0
    age = season_year - birth if birth else 0
    try:
        rows = conn.execute(
            "SELECT h.year, h.ident, h.school, h.wins, h.losses, h.ties, h.eff,"
            " r.data FROM jhsaa_coach_history h"
            " LEFT JOIN world_jhsaa_season_row r ON r.world_id=h.world_id"
            " AND r.year=h.year AND r.gender=h.gender AND r.school=h.school"
            " WHERE h.world_id=? AND h.coach_id=? AND h.gender=? AND h.slot='head'"
            " AND h.year<? ORDER BY h.year",
            (world_id, coach_id, gender, year)).fetchall()
    except sqlite3.Error:
        rows = []
    hist = []
    prev_year, prev_ident, tenure = None, None, 0
    for y, ident, school, w, l, t, eff, data in rows:
        tenure = (tenure + 1 if prev_year is not None and
                  y == prev_year + 1 and ident == prev_ident else 1)
        prev_year, prev_ident = y, ident
        try:
            row = json.loads(data) if data else {}
        except (ValueError, TypeError):
            row = {}
        hist.append({"year": y, "season_year": BASE_YEAR + y + 1,
                     "school": school, "ident": ident, "wins": w, "losses": l,
                     "ties": t, "eff": eff, "row": row, "tenure": tenure})
    last = hist[-1] if hist else None
    same_school_tenure = last["tenure"] if last and last["year"] == year - 1 else 0
    eligible = age > BOND_ANNUITY_AGE and same_school_tenure >= BOND_ANNUITY_YEARS
    developer = bool(coach and (coach.profile in BOND_DEVELOPER_PROFILES
                                or coach.grades.get("development", 0.5) >= BOND_DEVELOPER_Q))
    veteran = bool(developer and age >= BOND_DEVELOPER_AGE)
    recent = [_bond_annual_points(conn, world_id, gender, h, birth)
              for h in hist[-len(BOND_RECENCY):][::-1]]
    if not recent:
        return {"bond": 1.0, "score": None, "age": age,
                "tenure": same_school_tenure, "annuity_active": int(eligible),
                "development_coach": int(developer), "veteran_protected": int(veteran),
                "latest_annuity_bonus": 0.0, "recent": []}
    weights = BOND_RECENCY[:len(recent)]
    avg = sum(w * x["total"] for w, x in zip(weights, recent)) / sum(weights)
    strength = max(-1.0, min(1.0, (avg - BOND_NEUTRAL_SCORE) / BOND_SCORE_SPAN))
    strength *= len(recent) / (len(recent) + 2.0)
    raw = max(BOND_BAND[0], min(BOND_BAND[1], 1.0 + BOND_K * strength))
    previous_bond = 1.0
    if last and last.get("eff"):
        try:
            previous_bond = float(json.loads(last["eff"]).get("bond") or 1.0)
        except (TypeError, ValueError):
            pass
    # Experienced teachers on a losing team are not downgraded. Their technical
    # ratings were already fixed at creation; this protects earned reputation.
    bond = min(BOND_BAND[1], max(1.0, previous_bond, raw)) if veteran else raw
    return {"bond": round(bond, 4), "score": round(avg, 3),
            "age": age, "tenure": same_school_tenure,
            "annuity_active": int(eligible), "development_coach": int(developer),
            "veteran_protected": int(veteran),
            "latest_annuity_bonus": recent[0]["annuity_bonus"], "recent": recent}


def head_bond(conn, world_id: int, coach_id: str, year: int, gender: str) -> float:
    """Retain the existing simple API for callers that only need the multiplier."""
    return head_bond_details(conn, world_id, coach_id, year, gender)["bond"]




def _strength_percentile(conn, world_id: int, year: int, gender: str, strength) -> float:
    """The program's preseason-strength percentile in its gender-year (0..1);
    0.5 with no stored strengths (a season before the preseason store)."""
    if strength is None:
        return 0.5
    try:
        r = conn.execute(
            "SELECT SUM(CASE WHEN strength<? THEN 1 ELSE 0 END), COUNT(*)"
            " FROM jhsaa_preseason WHERE world_id=? AND year=? AND gender=?",
            (strength, world_id, year, gender)).fetchone()
    except Exception:
        return 0.5
    below, n = (r[0] or 0), (r[1] or 0)
    return (below + 0.5) / n if n else 0.5


def _made_state(conn, world_id: int, year: int, gender: str, school: str) -> bool:
    try:
        r = conn.execute(
            "SELECT data FROM world_jhsaa_season_row WHERE world_id=? AND year=?"
            " AND gender=? AND school=? LIMIT 1", (world_id, year, gender, school)).fetchone()
    except Exception:
        return False
    if not r:
        return False
    try:
        return bool(json.loads(r[0]).get("made_state"))
    except Exception:
        return False


#: WHAT EACH IDENTITY TEACHES — the primary categories, in order, with the
#: intensities below. One SPECIALISATION category is added per coach from its own
#: seeded draw (`teaching_portfolio`), so two singles specialists do not teach the
#: identical set. Legacy identities map to the one they replaced for teaching
#: only (their effects elsewhere are untouched — `LEGACY_PROFILE_LABELS`).
PORTFOLIO = {
    "singles":   ("baseline", "serve", "return"),
    "doubles":   ("net", "touch", "return"),
    "practice":  ("movement", "physical", "baseline"),
    "tactician": ("touch", "return", "mental"),
    "motivator": ("mental", "physical"),
    "builder":   ("mental", "movement"),
    "evaluator": ("baseline", "serve"),
    "generalist": (),
    "teacher": ("movement", "physical", "baseline"),
    "jv_whisperer": ("movement", "physical", "baseline"),
    "doubles_guru": ("net", "touch", "return"),
}
PORTFOLIO_INTENSITY = (1.0, 0.7, 0.45)
SPECIALISATION_INTENSITY = 0.6
_portfolio_cache: dict = {}


def teaching_portfolio(coach_id: str, profile: str) -> dict:
    """{category: intensity} this coach teaches — the identity's categories at
    `PORTFOLIO_INTENSITY`, plus one specialisation drawn on the coach_id alone
    (a generalist draws two). Deterministic and memoised; it never reads a
    rating, so a grade edit changes how WELL a coach teaches, never what."""
    got = _portfolio_cache.get(coach_id)
    if got is not None:
        return got
    from .jhsaa_develop import COACHED
    out = {}
    cats = PORTFOLIO.get(profile, ())
    for i, k in enumerate(cats):
        out[k] = PORTFOLIO_INTENSITY[i] if i < len(PORTFOLIO_INTENSITY) else PORTFOLIO_INTENSITY[-1]
    r = random.Random(f"jhsaa-portfolio|{coach_id}")
    extra = 2 if not cats else 1
    pool = [k for k in COACHED if k not in out]
    for k in r.sample(pool, min(extra, len(pool))):
        out[k] = SPECIALISATION_INTENSITY if cats else PORTFOLIO_INTENSITY[0]
    _portfolio_cache[coach_id] = out
    return out


# ------------------------------------------------------------ read models ----

def get_coach(world_id: int, coach_id: str) -> Coach | None:
    conn = _conn()
    try:
        return _load_coaches(conn, world_id, [coach_id]).get(coach_id)
    finally:
        conn.close()


def coach_career(world_id: int, coach_id: str) -> dict:
    """Seat history, events, and the current seat, for the coach page."""
    conn = _conn()
    try:
        hist = [dict(zip(("year", "ident", "gender", "slot", "school", "classification",
                          "grp", "wins", "losses", "ties"), r))
                for r in conn.execute(
                    "SELECT year, ident, gender, slot, school, classification, grp,"
                    " wins, losses, ties FROM jhsaa_coach_history"
                    " WHERE world_id=? AND coach_id=? ORDER BY year", (world_id, coach_id))]
        events = [dict(zip(("year", "ident", "gender", "slot", "event", "note"), r))
                  for r in conn.execute(
                      "SELECT year, ident, gender, slot, event, note FROM jhsaa_coach_event"
                      " WHERE world_id=? AND coach_id=? ORDER BY rowid", (world_id, coach_id))]
        seat = conn.execute(
            "SELECT ident, gender, slot, since, jv_head FROM jhsaa_coach_seat"
            " WHERE world_id=? AND coach_id=?", (world_id, coach_id)).fetchone()
    finally:
        conn.close()
    # ‼️ `jhsaa_coach_history.year` is the WORLD KEY (0, 1, …), the same key the
    # archive uses — never a calendar year. The page shows the season, so map it the
    # way `world.jhsaa_season_year` does (events and seats already store seasons);
    # `world_year` keeps the key for anything that links back into the archive.
    from .world import BASE_YEAR
    for h in hist:
        h["world_year"] = h["year"]
        h["year"] = BASE_YEAR + int(h["year"]) + 1
    w = sum(h["wins"] or 0 for h in hist if h["slot"] == "head")
    l = sum(h["losses"] or 0 for h in hist if h["slot"] == "head")
    return {"history": hist, "events": events,
            "seat": dict(zip(("ident", "gender", "slot", "since", "jv_head"), seat))
            if seat else None,
            "head_record": f"{w}-{l}"}


def season_heads(world_id: int, gender: str) -> dict:
    """{(year, ident): {"coach_id", "name"}} — who was HEAD coach of every program
    in every archived season, for the champions history (the OSAA records' Coach
    column). ONE query for the whole archive; a season archived before coaches
    existed has no rows, so its coach cell stays blank — the OSAA's own convention
    for years nobody recorded who coached."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT h.year, h.ident, h.coach_id, c.name FROM jhsaa_coach_history h"
            " LEFT JOIN jhsaa_coach c ON c.world_id=h.world_id AND c.coach_id=h.coach_id"
            " WHERE h.world_id=? AND h.gender=? AND h.slot='head'",
            (world_id, gender)).fetchall()
    finally:
        conn.close()
    return {(y, ident): {"coach_id": cid, "name": nm or ""}
            for y, ident, cid, nm in rows if cid}


def slot_label(slot: str, jv_head: bool) -> str:
    if slot == "head":
        return "Head coach"
    return "JV head coach" if jv_head else "Assistant coach"


def program_staff(world_id: int, ident: str, gender: str,
                  season_year: int | None = None) -> dict | None:
    """The program page's staff block: every seat (vacant ones included), and the
    EFFECTIVE value per attribute with who covers it — plus the Staff tab's
    MATRIX (every coach's grade per attribute beside the staff's effective one)."""
    rows = seats(world_id, gender, ident)
    if not rows:
        return None
    rows.sort(key=lambda r: SLOTS.index(r["slot"]))
    head = next((r["coach"] for r in rows if r["slot"] == "head"), None)
    ast = [r["coach"] for r in rows if r["slot"] != "head" and r["coach"]]
    eff = effective(head, ast)
    cover = {}
    for a in GRADES:
        if a in BLENDED and ast and head:
            best = max(ast, key=lambda x: x.grades.get(a, 0.5))
            if best.grades.get(a, 0.5) > head.grades.get(a, 0.5):
                cover[a] = best
    seat_rows = [{**r, "label": slot_label(r["slot"], r["jv_head"]),
                  "identity": PROFILE_LABELS.get(r["coach"].profile, r["coach"].profile)
                  if r["coach"] else "",
                  "age": (season_year - r["coach"].birth_year)
                  if (r["coach"] and season_year and r["coach"].birth_year) else None}
                 for r in rows]
    # The head's career record — HEAD seasons, varsity only (the history table is
    # varsity by construction), wherever they coached. One indexed read.
    if head is not None:
        conn = _conn()
        try:
            w, l, t = conn.execute(
                "SELECT COALESCE(SUM(wins),0), COALESCE(SUM(losses),0),"
                " COALESCE(SUM(ties),0) FROM jhsaa_coach_history WHERE world_id=?"
                " AND coach_id=? AND slot='head'", (world_id, head.coach_id)).fetchone()
        finally:
            conn.close()
        for r in seat_rows:
            if r["slot"] == "head":
                r["record"] = f"{w}-{l}" + (f"-{t}" if t else "")
    matrix = [{"attr": a, "label": GRADE_LABELS[a], "blended": a in BLENDED,
               "grades": [r["coach"].grade(a) if r["coach"] else None for r in rows],
               "effective": round(to_grade(eff[a])), "via": cover.get(a)}
              for a in GRADES]
    return {
        "seats": seat_rows,
        "matrix": matrix,
        "head": head,
        "effective": [{"attr": a, "label": GRADE_LABELS[a],
                       "grade": round(to_grade(eff[a])),
                       "via": cover.get(a)} for a in GRADES],
    }


def ident_names(gender: str) -> dict:
    """`{ident: display name}` — seats key on the roster identity, pages show the
    name. Former programs included, so a coach's old seat still resolves."""
    from . import jhsaa
    out = {}
    for r in jhsaa._rows():
        if r.get("name"):
            out[r.get("source") or r["name"]] = r["name"]
    for s in jhsaa.load_schools(gender):
        out[s.ident] = s.name
    return out


def coach_view(world_id: int, coach_id: str, season_year: int) -> dict | None:
    """The coach page's read model. Grades are shown (unlike a player's
    attributes, owner rule) as the real rolled number, 20-90."""
    c = get_coach(world_id, coach_id)
    if c is None:
        return None
    car = coach_career(world_id, coach_id)
    seat = car["seat"]
    gender = (seat or {}).get("gender") or next(
        (h["gender"] for h in car["history"]), None) or next(
        (e["gender"] for e in car["events"]), "girls")
    names = ident_names(gender)
    # ROLE NAMES THE PROGRAM (owner rule 2026-09): a coach can hold seats in both
    # sports, so the column reads "Girls HC" / "Boys Asst" rather than a bare
    # "Head coach". The JV-head label is a designation on an assistant, not a
    # separate job, so it is never a role here.
    history = [{**h, "school": names.get(h["ident"], h["school"]),
                "role": f"{(h.get('gender') or '').capitalize()} "
                        f"{'HC' if h['slot'] == 'head' else 'Asst'}"}
               for h in car["history"]]
    ledger, totals = _career_ledger(world_id, history)
    # Coach of the Year (owner spec 2026-09): each award rides on its season row
    # and is counted on the career panel.
    from . import jhsaa_coy
    coy = jhsaa_coy.coach_awards(world_id, coach_id)
    by_season = {}
    for a in coy:
        by_season.setdefault((a["world_year"], a["gender"]), []).append(
            "State COY" if a["level"] == "state" else "District COY")
    for row in ledger:
        row["coy"] = by_season.get((row["world_year"], row["gender"]), [])
    totals["coy_state"] = sum(1 for a in coy if a["level"] == "state")
    totals["coy_district"] = sum(1 for a in coy if a["level"] == "district")
    events = transactions([{**e, "school": names.get(e["ident"], e["ident"])}
                           for e in car["events"]])
    # Off a staff a coach is a FREE AGENT, or RETIRED (owner rule 2026-09) — never
    # "not on a staff". A retired coach's page stays: history is never deleted.
    status = ("Retired" if c.retired else "Free agent") if not seat else ""
    return {
        "coach": c,
        "grades": [{"attr": a, "label": GRADE_LABELS[a], "grade": c.grade(a),
                    "blended": a in BLENDED} for a in GRADES],
        "profile": PROFILE_LABELS.get(c.profile, c.profile),
        "pairing": c.pairing.title(),
        "temperament": TEMPERAMENT_LABELS.get(c.temperament, c.temperament),
        "age": season_year - c.birth_year if c.birth_year else None,
        "origin": {"inaugural": "",
                   "alumnus": "Former JHSAA player", "college_grad": "Former college player",
                   "editor": "Appointed by the association"}.get(c.origin, c.origin),
        "alma": names.get(c.alma, c.alma) if c.alma else "",
        "gender": gender,
        "seat": ({**seat, "school": names.get(seat["ident"], seat["ident"]),
                  "label": slot_label(seat["slot"], seat["jv_head"])} if seat else None),
        "history": history,
        "ledger": ledger,
        "totals": totals,
        "events": list(reversed(events)),
        # Coach of the Year titles WON, newest first — the page lists them above
        # Transactions (owner rule 2026-09), names only, never a score.
        "awards": coy,
        "status": status,
        "head_record": totals["record"],
    }


def _career_ledger(world_id: int, history: list[dict]) -> tuple[list, dict]:
    """The coach page's season ledger — the player page's career table, for a coach
    (owner, 2026-09). One row per season on a staff, newest first, with that
    program's season beside it (district, finish, titles, honours).

    ‼️ THE CAREER RECORD IS THE HEAD COACH'S VARSITY RECORD AND NOTHING ELSE (owner
    rule): an assistant season shows how the TEAM did but adds nothing to the
    coach's W-L, and JV never enters it (the archived W-L is the varsity
    TeamSeason's). A head season's W-L comes off the coach's own history row — the
    record that season was archived with — never re-derived."""
    from . import world
    wanted = [(h["world_year"], h["gender"], h["school"]) for h in history]
    rows = world.jhsaa_season_rows_at(world_id, wanted) if wanted else {}
    ledger = []
    t = {"head_seasons": 0, "asst_seasons": 0, "w": 0, "l": 0, "ties": 0,
         "district_titles": 0, "state_apps": 0, "state_titles": 0, "finals": 0,
         "toc_titles": 0, "all_state": 0, "poy": 0, "programs": set()}
    for h in sorted(history, key=lambda h: (-h["world_year"], h["slot"] != "head")):
        head = h["slot"] == "head"
        r = rows.get((h["world_year"], h["gender"], h["school"])) or {}
        rec = ""
        if head:
            w, l, ti = h.get("wins") or 0, h.get("losses") or 0, h.get("ties") or 0
            rec = f"{w}-{l}" + (f"-{ti}" if ti else "")
            t["head_seasons"] += 1
            t["w"] += w
            t["l"] += l
            t["ties"] += ti
            t["district_titles"] += int(r.get("place") == 1)
            t["state_apps"] += int(bool(r.get("made_state")))
            t["state_titles"] += int(bool(r.get("champion")))
            t["finals"] += int(0 < (r.get("state_place") or 0) <= 2)
            t["toc_titles"] += int(bool(r.get("toc_champion")))
            t["all_state"] += len(r.get("all_state") or ())
            t["poy"] += len(r.get("poy") or ())
        else:
            t["asst_seasons"] += 1
        t["programs"].add(h["school"])
        place = r.get("place") or 0
        ledger.append({
            "season_year": h["year"], "world_year": h["world_year"],
            "gender": h["gender"], "school": h["school"],
            "class": r.get("group") or h.get("grp") or h.get("classification") or "",
            "role": h["role"], "head": head, "record": rec,
            "team_record": r.get("record", ""),
            "district": r.get("district", ""),
            "district_place": place,
            "district_record": r.get("district_record", ""),
            "finish": r.get("state_finish") or "",
            "champion": bool(r.get("champion")),
            "toc_champion": bool(r.get("toc_champion")),
            "all_state": len(r.get("all_state") or ()),
            "poy": len(r.get("poy") or ()),
        })
    games = t["w"] + t["l"]
    t["pct"] = (t["w"] + 0.5 * t["ties"]) / (games + t["ties"]) if games + t["ties"] else None
    t["record"] = f"{t['w']}-{t['l']}" + (f"-{t['ties']}" if t["ties"] else "")
    t["programs"] = len(t["programs"])
    return ledger, t


# ------------------------------------------------------------ former players ----

def record_alumni(conn, world_id: int, gender: str, teams, season_year: int,
                  honored: set) -> None:
    """Index this season's seniors as alumni — on the rung's connection."""
    rows = []
    for t in teams:
        for rank, p in enumerate(t.roster, 1):
            if getattr(p, "grade", 0) != 12:
                continue
            tr = getattr(p, "traits", {}) or {}
            rows.append((world_id, p.pid, gender, t.school.ident, t.school.name,
                         season_year, p.name, tr.get("play_style", ""),
                         tr.get("style_trait", ""), float(p.current_overall()), rank,
                         int(p.pid in honored)))
    conn.executemany(
        "INSERT OR IGNORE INTO jhsaa_alumni (world_id, pid, gender, ident, school,"
        " grad_year, name, style, trait, ovr, rank, honored)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)


def index_alumnus(world_id: int, cand: dict) -> None:
    """Add one former player to the alumni index by hand-off from their player
    page — how a player who graduated BEFORE coaches existed (so was never
    indexed at archive time) becomes hireable with no migration."""
    conn = _conn()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO jhsaa_alumni (world_id, pid, gender, ident, school,"
            " grad_year, name, style, trait, ovr, rank, honored)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (world_id, cand["pid"], cand["gender"], cand["ident"], cand["school"],
             cand["grad_year"], cand["name"], cand.get("style", ""),
             cand.get("trait", ""), float(cand.get("ovr") or 0.0), 0, 0))
        conn.commit()
    finally:
        conn.close()


def alumnus(world_id: int, pid: str) -> dict | None:
    conn = _conn()
    try:
        r = conn.execute(
            "SELECT pid, gender, ident, school, grad_year, name, style, trait, ovr, rank,"
            " honored FROM jhsaa_alumni WHERE world_id=? AND pid=?",
            (world_id, pid)).fetchone()
    finally:
        conn.close()
    if not r:
        return None
    return dict(zip(("pid", "gender", "ident", "school", "grad_year", "name", "style",
                     "trait", "ovr", "rank", "honored"), r))


def college_graduate(world_id: int, pid: str) -> dict | None:
    """A college graduate of this world (`world_graduates`) as a hire candidate."""
    conn = _conn()
    try:
        r = conn.execute("SELECT year, data FROM world_graduates WHERE world_id=? AND pid=?"
                         " ORDER BY year DESC LIMIT 1", (world_id, pid)).fetchone()
    finally:
        conn.close()
    if not r:
        return None
    d = json.loads(r[1])
    tr = d.get("traits") or {}
    return {"pid": pid, "name": d.get("name", pid), "style": tr.get("play_style", ""),
            "trait": tr.get("style_trait", ""), "ident": "", "school": "",
            "hometown": d.get("hometown", "")}


#: Playing style → the coaching IDENTITY it leans to, and the pairing philosophy.
#: Coaching ABILITY is never read off playing ability (owner rule): the band and
#: the overall roll exactly as for anybody else — the style only nudges WHAT the
#: former player teaches, and only half the time.
_STYLE_IDENTITY = {
    "serve_and_volley": ("doubles", "balanced"), "net_rusher": ("doubles", "balanced"),
    "chip_and_charge": ("doubles", "balanced"), "all_court": ("tactician", None),
    "grinder": ("practice", None), "retriever": ("practice", None),
    "pusher": ("practice", None),
    "counterpuncher": ("singles", None), "aggressive_baseliner": ("singles", "maximize"),
    "serve_first": ("singles", "maximize"),
    "first_strike": ("motivator", "maximize"), "big_server": ("motivator", "maximize"),
    "junkballer": ("tactician", "traditional"),
    "slice_specialist": ("tactician", "traditional"),
}
STYLE_IDENTITY_SHARE = 0.5


def coach_from_player(world_id: int, cand: dict, team_gender: str, season_year: int,
                      origin: str) -> Coach:
    """A former player's coaching identity. Everything is rolled INDEPENDENTLY of
    how good a player they were, seeded on the pid (so the same person is the same
    coach in any save built from the same world); their style leans the identity
    (half the time) and the pairing philosophy."""
    rng = _rng("jhsaa-coach-from-player", world_id, cand["pid"])
    pairing = rng.choice(PAIRINGS)
    temperament = rng.choice(TEMPERAMENTS)
    profile = roll_profile(rng)
    lean_roll = rng.random()
    for key in (cand.get("trait"), cand.get("style")):
        lean = _STYLE_IDENTITY.get(key or "")
        if lean:
            ident, pair = lean
            if lean_roll < STYLE_IDENTITY_SHARE:
                profile = ident
            if pair:
                pairing = pair
            if ident == "practice":
                temperament = "broad"
            break
    profile, tier, overall, grades = roll_coach(rng, profile)
    grad = cand.get("grad_year") or season_year - 4
    age = max(22, season_year - grad + 18)
    return Coach(coach_id=_cid(world_id, "player", cand["pid"]), name=cand["name"],
                 grades=grades, profile=profile, pairing=pairing,
                 temperament=temperament,
                 hometown=cand.get("hometown") or "",
                 birth_year=season_year - age, origin=origin,
                 alma=cand.get("ident", ""), player_pid=cand["pid"], created=season_year,
                 overall=overall, tier=tier)


class StaffError(ValueError):
    """A staff action the rules refuse — the message is shown to the owner."""


def _seat_rows(conn, world_id, ident, gender):
    return {r[0]: r[1] for r in conn.execute(
        "SELECT slot, coach_id FROM jhsaa_coach_seat WHERE world_id=? AND ident=? AND gender=?",
        (world_id, ident, gender))}


def _place(conn, world_id: int, coach_id: str, ident: str, gender: str, slot: str,
           year: int, event: str) -> str | None:
    """Seat `coach_id`; the incumbent (if any) goes to the free pool, history
    intact. Returns the displaced coach's id. ‼️ A coach holds ONE seat: any seat
    they held before is vacated first."""
    if slot not in SLOTS:
        raise StaffError(f"Unknown seat {slot!r}.")
    have = _seat_rows(conn, world_id, ident, gender)
    if slot not in have:
        # A new assistant seat — only up to the cap, and only the next one.
        n_ast = sum(1 for s in have if s != "head")
        if slot == "head" or SLOTS.index(slot) != n_ast + 1 or n_ast >= MAX_ASSISTANTS:
            raise StaffError("That program has no such seat (a staff is a head coach"
                             f" plus at most {MAX_ASSISTANTS} assistants).")
    old = conn.execute("SELECT ident, gender, slot FROM jhsaa_coach_seat"
                       " WHERE world_id=? AND coach_id=?", (world_id, coach_id)).fetchone()
    if old:
        conn.execute("UPDATE jhsaa_coach_seat SET coach_id=NULL, since=?"
                     " WHERE world_id=? AND ident=? AND gender=? AND slot=?",
                     (year, world_id, old[0], old[1], old[2]))
        _event(conn, world_id, year, coach_id, old[0], old[1], old[2], "left")
    displaced = have.get(slot)
    if displaced and displaced != coach_id:
        _event(conn, world_id, year, displaced, ident, gender, slot, "replaced",
               "moved to the free pool")
    c = _load_coaches(conn, world_id, [coach_id]).get(coach_id)
    if c is not None and c.retired:
        c.retired = 0                      # coming out of retirement to take the seat
        save_coach(conn, world_id, c)
    jv = conn.execute("SELECT jv_head FROM jhsaa_coach_seat WHERE world_id=? AND ident=?"
                      " AND gender=? AND slot=?", (world_id, ident, gender, slot)).fetchone()
    conn.execute("INSERT OR REPLACE INTO jhsaa_coach_seat (world_id, ident, gender, slot,"
                 " coach_id, since, jv_head) VALUES (?,?,?,?,?,?,?)",
                 (world_id, ident, gender, slot, coach_id, year,
                  jv[0] if jv else int(slot == "asst1")))
    _event(conn, world_id, year, coach_id, ident, gender, slot, event)
    return displaced if displaced != coach_id else None


def appoint_former_player(world_id: int, pid: str, ident: str, gender: str, slot: str,
                          season_year: int) -> Coach:
    """Hire a graduated player (JHSAA alumnus or college graduate) into a seat."""
    cand = alumnus(world_id, pid)
    origin = "alumnus"
    if cand is None:
        cand = college_graduate(world_id, pid)
        origin = "college_grad"
    if cand is None:
        raise StaffError("Only a graduated player can be hired as a coach.")
    conn = _conn()
    try:
        existing = _load_coaches(conn, world_id, [_cid(world_id, "player", pid)])
        c = existing.get(_cid(world_id, "player", pid)) or coach_from_player(
            world_id, cand, gender, season_year, origin)
        save_coach(conn, world_id, c)
        _place(conn, world_id, c.coach_id, ident, gender, slot, season_year, "hired")
        conn.commit()
        return c
    finally:
        conn.close()


def move_coach(world_id: int, coach_id: str, ident: str, gender: str, slot: str,
               season_year: int) -> None:
    conn = _conn()
    try:
        if not _load_coaches(conn, world_id, [coach_id]):
            raise StaffError("No such coach.")
        _place(conn, world_id, coach_id, ident, gender, slot, season_year, "moved")
        conn.commit()
    finally:
        conn.close()


#: Proposal kinds that EMPTY a seat (the rest fill one).
DEPARTURES = ("retire", "fire", "leave")


def leave_staff(world_id: int, coach_id: str, season_year: int) -> None:
    """The coach leaves their seat for the free pool, career intact — the churn
    transaction (owner rule 2026-10). ONE event, "left"; no reason is stored."""
    conn = _conn()
    try:
        old = conn.execute("SELECT ident, gender, slot FROM jhsaa_coach_seat"
                           " WHERE world_id=? AND coach_id=?", (world_id, coach_id)).fetchone()
        if not old:
            raise StaffError("That coach holds no seat.")
        conn.execute("UPDATE jhsaa_coach_seat SET coach_id=NULL, since=?"
                     " WHERE world_id=? AND ident=? AND gender=? AND slot=?",
                     (season_year, world_id, old[0], old[1], old[2]))
        _event(conn, world_id, season_year, coach_id, old[0], old[1], old[2], "left")
        conn.commit()
    finally:
        conn.close()


def retire_coach(world_id: int, coach_id: str, season_year: int) -> None:
    conn = _conn()
    try:
        old = conn.execute("SELECT ident, gender, slot FROM jhsaa_coach_seat"
                           " WHERE world_id=? AND coach_id=?", (world_id, coach_id)).fetchone()
        if old:
            conn.execute("UPDATE jhsaa_coach_seat SET coach_id=NULL, since=?"
                         " WHERE world_id=? AND ident=? AND gender=? AND slot=?",
                         (season_year, world_id, old[0], old[1], old[2]))
        c = _load_coaches(conn, world_id, [coach_id]).get(coach_id)
        if c is None:
            raise StaffError("No such coach.")
        c.retired = season_year
        save_coach(conn, world_id, c)
        _event(conn, world_id, season_year, coach_id, old[0] if old else "",
               old[1] if old else "", old[2] if old else "", "retired")
        conn.commit()
    finally:
        conn.close()


def set_jv_head(world_id: int, ident: str, gender: str, slot: str) -> None:
    """The JV-head label — a designation only; every coach's grades apply to the
    whole team."""
    if slot == "head":
        raise StaffError("The head coach cannot also be the JV head.")
    conn = _conn()
    try:
        conn.execute("UPDATE jhsaa_coach_seat SET jv_head=(slot=?)"
                     " WHERE world_id=? AND ident=? AND gender=? AND slot!='head'",
                     (slot, world_id, ident, gender))
        conn.commit()
    finally:
        conn.close()


def set_grade(world_id: int, coach_id: str, attr: str, grade: float) -> None:
    """The owner's god-mode edit — the ONLY thing that ever changes a rating."""
    if attr not in GRADES:
        raise StaffError(f"Unknown rating {attr!r}.")
    conn = _conn()
    try:
        c = _load_coaches(conn, world_id, [coach_id]).get(coach_id)
        if c is None:
            raise StaffError("No such coach.")
        c.grades[attr] = to_q(float(grade))
        save_coach(conn, world_id, c)
        conn.commit()
    finally:
        conn.close()


def free_pool(world_id: int) -> list:
    """Coaches with no seat — displaced or stepped away, careers intact."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT c.coach_id, c.name, c.data FROM jhsaa_coach c"
            " WHERE c.world_id=? AND NOT EXISTS (SELECT 1 FROM jhsaa_coach_seat s"
            "  WHERE s.world_id=c.world_id AND s.coach_id=c.coach_id)"
            " ORDER BY c.name", (world_id,)).fetchall()
    finally:
        conn.close()
    return [c for c in (_coach_from(r[0], r[1], r[2]) for r in rows) if not c.retired]


def resolve_slot(world_id: int, ident: str, gender: str, slot: str) -> str:
    """`asst` means "the next assistant seat": the first vacant one, else a new
    one if the staff is under the cap. Explicit slots pass through."""
    if slot != "asst":
        return slot
    conn = _conn()
    try:
        have = _seat_rows(conn, world_id, ident, gender)
    finally:
        conn.close()
    for s in SLOTS[1:]:
        if s in have and not have[s]:
            return s
    n = sum(1 for s in have if s != "head")
    if n >= MAX_ASSISTANTS:
        raise StaffError("That staff is full — pick an assistant to replace.")
    return SLOTS[n + 1]


# ------------------------------------------------------ the coaching carousel ----
#
# ‼️ A BUTTON, NEVER A RUNG (owner rule 2026-09). High-school coaches stay 10-25
# years — nobody is paid enough to chase jobs — so nothing here runs on its own and
# nothing holds `advance_week`. "Run a coaching cycle" builds a PENDING proposal
# (the `jhsaa_reclass_pending` idiom); the owner vetoes any line and commits. The
# proposal stores everything it will do, new coaches included, so what is committed
# is exactly what was reviewed.

RETIRE_BY_AGE = ((55, 0.01), (65, 0.06), (200, 0.25))   # age < bound → chance
RETIRE_LONG_TENURE = (25, 0.05)                          # years, extra chance
FIRE_MIN_SEASONS = 5          # a head is judged only on a long run…
FIRE_BELOW = 0.20             # …of this far below the program's own norm
FIRE_CHANCE = 0.30            # and even then, usually kept
# ‼️ A WEAK HEAD ON A BAD PROGRAM GOES WHEN A BETTER ASSISTANT NEARBY WANTS THE JOB
# (owner rule 2026-10). The rule above judges a head against the program's OWN
# norm, so a program that has always been bad keeps a bad coach for ever — the
# norm is the coach. This one judges the program against its CLASSIFICATION and
# the coach against the other heads in it: a program in the bottom share of its
# class over the recent window, run by a head rated under the class's heads, is
# let go when an assistant in the same area who is on the market would be a
# clear upgrade. The board does not fire into a void — no such assistant, no
# firing — and the market then runs as it does for any vacancy (that assistant
# applies with the area edge, and still has to win the interview).
FIRE_WEAK_WINDOW = 3          # recent seasons the program is judged on
FIRE_WEAK_MIN_SEASONS = 2     # a new hire gets at least this long
FIRE_WEAK_BOTTOM = 0.25       # bottom share of the class, by recent win pct
FIRE_WEAK_MARGIN = 5.0        # how much better (quality) the nearby assistant must be
FIRE_WEAK_CHANCE = 0.60       # usually goes, not always
ALUMNI_MIN_YEARS = 4          # an alumnus coaches once they are this far out

# ‼️ TURNOVER PRESSURE — a program's standing instability, from the categories it
# already has (owner rule 2026-10). The two firing rules above need a bad run and
# the retirement table needs age; between them a head stays until one fires, so
# the market saw ~5% of head seats a year and a good assistant could sit buried
# behind an ordinary head for a career. Every head seat now carries an ANNUAL
# chance the head simply leaves — no reason recorded, the transaction is the
# whole fact (owner: "that counterfactual is better left to my imagination") —
# drawn ONCE per program as a stable point inside its TALENT TIER's band (the
# roster-size idiom: one draw per program keyed on its ident and tier, so within
# a tier some jobs are revolving doors and some are settled, and the point moves
# only when the tier does), then scaled by the ARCHETYPE. Strong programs are
# stable; weak ones have a wide band whose top is a genuine revolving door. The
# bands are the TABLE below, keyed on the tier file's keys; a tier the table does
# not know reads `CHURN_DEFAULT_BAND`. Assistants churn far more (`ASST_CHURN`,
# flat): the assistant pool is meant to shuffle, and every seat it opens is a
# step up for somebody. `churn_config()` is the kill switch and the intensity
# dial (off: the carousel is byte-identical to the pre-rule cycle).
CHURN_TIER_BAND = {
    "abysmal": (0.18, 0.40), "poor": (0.14, 0.32), "weak": (0.10, 0.26),
    "developing": (0.08, 0.20), "below_avg": (0.06, 0.16), "average": (0.05, 0.12),
    "solid": (0.04, 0.10), "good": (0.03, 0.08), "strong": (0.025, 0.06),
    "very_strong": (0.02, 0.05), "power": (0.015, 0.04), "elite": (0.01, 0.03),
    "dynasty": (0.01, 0.02),
    "volatile_low": (0.08, 0.24), "volatile_mid": (0.06, 0.18), "volatile_wide": (0.06, 0.22),
}
CHURN_DEFAULT_BAND = (0.05, 0.12)
CHURN_ARCHETYPE = {"neglect": 1.6, "blue_blood": 0.6, "coaching": 0.6, "feeder": 0.9}
CHURN_MAX = 0.60              # no seat turns over more than this a year, whatever the dial
ASST_CHURN = 0.07             # assistants who leave their staff each cycle, before any move
CHURN_CFG = "jhsaa_coach_churn_"

# ‼️ MOBILITY — tenure and age reduce a head's willingness to move, never block it
# (owner rule 2026-10). A head is on the market when their ambition roll clears
# `HEAD_AMBITION` × these; 14 years in and 63 still leaves sometimes.
STAY_TENURE = (10, 0.5)       # 10+ consecutive seasons at the program: half as mobile
STAY_AGE = (60, 0.5)          # 60+: half again (never 50 — owner)

# ‼️ THE PROMOTION SIGNAL — what makes a sitting head attractive to a BIGGER job
# (owner rule 2026-10). The owner was making these moves by hand: the 2A head who
# just won State should surface when an 8A job opens. Added to a head's interview
# score for a head job; a step UP in enrollment is itself a positive.
PROMO_TITLE = 10.0            # State champion this season
PROMO_FINAL = 6.0             # State finalist
PROMO_SEMI = 4.0              # State semifinalist
PROMO_COY_STATE = 6.0         # State Coach of the Year inside the window
PROMO_COY_DISTRICT = 3.0      # District Coach of the Year inside the window
PROMO_RECORD = 4.0            # top quarter of the class over the recent window
PROMO_CLASS_UP = 3.0          # the job is at a bigger school than the one they run
PROMO_WINDOW = 3              # seasons a Coach of the Year award counts for

# ‼️ A HEAD-READY ASSISTANT IS NOT BURIED (owner rule 2026-10). A sitting head
# carries `HEAD_EDGE` (18) into every head interview, which is right and also what
# kept the strongest assistants in the state from ever winning one. The top share
# of assistants statewide by rating carries an edge of its own into a HEAD job.
HEAD_READY_SHARE = 0.25
HEAD_READY_EDGE = 8.0


def churn_config() -> dict:
    """{enabled, scale} off `worldconfig`: the kill switch and the intensity dial
    (×0.5 quiet … ×2 churning). Off, nothing below rolls."""
    from . import worldconfig as wc
    return {"enabled": wc.get_int(CHURN_CFG + "enabled", 1, lo=0, hi=1) == 1,
            "scale": wc.get_float(CHURN_CFG + "scale", 1.0, lo=0.1, hi=3.0)}


def set_churn_config(values: dict) -> None:
    from . import worldconfig as wc
    for key, val in values.items():
        wc.set(CHURN_CFG + key, str(val))


def program_churn(ident: str, tier: str, archetype: str, salt: str = "") -> float:
    """The annual chance this program's HEAD leaves: one stable point in the tier's
    band (re-rolled only when the tier changes), scaled by the archetype."""
    lo, hi = CHURN_TIER_BAND.get(tier, CHURN_DEFAULT_BAND)
    u = _rng("jhsaa-churn-point", salt, ident, tier).random()
    return min(CHURN_MAX, (lo + (hi - lo) * u) * CHURN_ARCHETYPE.get(archetype, 1.0))


def _mobility(age: int, tenure: int) -> float:
    m = 1.0
    if tenure >= STAY_TENURE[0]:
        m *= STAY_TENURE[1]
    if age >= STAY_AGE[0]:
        m *= STAY_AGE[1]
    return m


def _promotion_signal(conn, world_id: int, gender: str, season_year: int,
                      schools: dict, heads: dict, recent: dict) -> dict:
    """{coach_id: (edge, note)} for the sitting heads in `heads` ({ident: cid}):
    this season's State finish, a recent Coach of the Year, a record in the top
    quarter of the class. One read each; nothing per coach."""
    out: dict = {}
    by_name = {sc.name: i for i, sc in schools.items()}
    # ‼️ A SEASON ROW IS KEYED ON THE NAME THE SCHOOL HAD WHEN IT WAS ARCHIVED, and
    # `schools` carries today's names — a program renamed since its last season
    # would otherwise drop its State title here with nothing raised. Resolve
    # through the rename map the way `world.jhsaa_history_rows` does.
    from . import jhsaa as _jh
    alias = _jh.former_names()
    # This season's State finish, off the stored season rows of the newest year.
    yr = conn.execute("SELECT MAX(year) FROM world_jhsaa_season_row WHERE world_id=?"
                      " AND gender=?", (world_id, gender)).fetchone()[0]
    finish: dict = {}
    if yr is not None:
        for school, data in conn.execute(
                "SELECT school, data FROM world_jhsaa_season_row WHERE world_id=?"
                " AND gender=? AND year=?", (world_id, gender, yr)):
            i = by_name.get(school)
            if i is None:
                i = by_name.get(alias.get(school, ""))
            if i is None:
                continue
            try:
                row = json.loads(data)
            except ValueError:
                continue
            if row.get("champion"):
                finish[i] = (PROMO_TITLE, f"State champion {row.get('season_year') or ''}".strip())
            elif row.get("state_finish") == "Finalist":
                finish[i] = (PROMO_FINAL, "State finalist")
            elif row.get("state_finish") == "Semifinalist":
                finish[i] = (PROMO_SEMI, "State semifinalist")
    coy: dict = {}
    try:
        for cid, level, year in conn.execute(
                "SELECT coach_id, level, year FROM jhsaa_coach_award WHERE world_id=?"
                " AND gender=? AND rank=1 AND year>=?",
                (world_id, gender, season_year - PROMO_WINDOW)):
            edge = PROMO_COY_STATE if level == "state" else PROMO_COY_DISTRICT
            if edge > coy.get(cid, (0.0, ""))[0]:
                coy[cid] = (edge, f"{'State' if level == 'state' else 'District'} COY {year}")
    except Exception:                      # the award table is created by its own module
        pass
    by_cls: dict = {}
    for i in heads:
        if recent.get(i) is not None:
            by_cls.setdefault(cohort(schools[i]), []).append(i)
    top: set = set()
    for idents in by_cls.values():
        ranked = sorted(idents, key=lambda i: (-recent[i], i))
        top |= set(ranked[:max(1, int(len(ranked) * 0.25))])
    for i, cid in heads.items():
        edge, notes = 0.0, []
        if i in finish:
            edge += finish[i][0]
            notes.append(finish[i][1])
        if cid in coy:
            edge += coy[cid][0]
            notes.append(coy[cid][1])
        if i in top:
            edge += PROMO_RECORD
            notes.append(f"{recent[i]:.3f} recently, top of {cohort(schools[i])}")
        if edge:
            out[cid] = (edge, ", ".join(notes))
    return out

# ‼️ A STATEWIDE MARKET (owner rule 2026-09). Coaches move for jobs, so a vacancy
# draws from EVERY program, not the area: successful heads are hired away by a
# bigger or more prestigious program, assistants chase head jobs anywhere, and
# assistants step up to better programs. A new coach is the LAST RESORT — rolled
# only when no existing coach, free-pool coach or alumnus is a candidate at all.
# Hiring is a weighted draw that FAVOURS the better coach (never always the best).
HEAD_AMBITION = 0.45          # share of heads open to a step-up job this cycle
ASST_HEAD_AMBITION = 0.60     # share of assistants chasing a head job
ASST_LATERAL = 0.35           # share of assistants open to a better assistant seat
STEP_UP = 0.05                # prestige a destination must add to tempt a mover
# ‼️ NO TENURE GATE on who applies (owner report 2026-09). A two-season minimum
# shut the whole market on a save whose staffs were seated one season ago —
# every opening fell through to a new coach. Ambition alone decides who is
# looking; a head's short record already shrinks their head-experience edge.
PROMOTE_BONUS = 2.5           # weight edge for the program's OWN assistant
FREE_POOL_WEIGHT = 0.8        # an unattached coach, relative to a working one
ALUMNI_WEIGHT = 0.6           # the school's own alumnus (× 0.5 + legacy)
SAME_AREA_BONUS = 1.15        # a mild tiebreak toward nearby coaches, never a gate
QUALITY_SCALE = 8.0           # overall points per e-fold of hiring weight

def _cconn():
    return _conn()


def legacy(world_id: int, gender: str) -> dict:
    """{ident: 0-1} — a program's coaching LEGACY: how much of its archived
    history was coached by long-tenured heads (10+ seasons there). Reputation
    only: it raises how often the program's own alumni come home to coach, and
    nothing in a match or a roster reads it. Off `_head_history` — a cycle
    reads that once and takes `.legacy` from it rather than calling this."""
    conn = _conn()
    try:
        return _head_history(conn, world_id, gender).legacy
    finally:
        conn.close()


class _HeadHistory:
    __slots__ = ("runs", "by_ident", "legacy")

    def __init__(self):
        self.runs: dict = {}        # (ident, coach_id) -> [(year, wins, losses)]
        self.by_ident: dict = {}    # ident -> [(year, coach_id, wins, losses, cls, grp)]
        self.legacy: dict = {}      # ident -> 0-1 (see `legacy`)


def _head_history(conn, world_id: int, gender: str) -> _HeadHistory:
    h = _HeadHistory()
    tenure: dict = {}
    for ident, cid, year, w, l, cls, grp in conn.execute(
            "SELECT ident, coach_id, year, wins, losses, classification, grp"
            " FROM jhsaa_coach_history WHERE world_id=? AND gender=? AND slot='head'"
            " ORDER BY year", (world_id, gender)):
        w, l = w or 0, l or 0
        h.runs.setdefault((ident, cid), []).append((year, w, l))
        h.by_ident.setdefault(ident, []).append((year, cid, w, l, cls, grp))
        tenure[(ident, cid)] = tenure.get((ident, cid), 0) + 1
    for (ident, _cid_), n in tenure.items():
        if n >= 10:
            h.legacy[ident] = min(1.0, h.legacy.get(ident, 0.0) + n / 20.0)
    return h


def _head_run(conn, world_id, gender, ident, coach_id, hist: _HeadHistory | None = None):
    """(mine, before) for one program's head: the coach's own seasons there and
    the seasons under earlier heads. Off the one-read history when given one;
    the per-program query is kept for callers outside a cycle."""
    if hist is not None:
        rows = [(y, cid, w, l, cls) for y, cid, w, l, cls, _g in hist.by_ident.get(ident, ())]
    else:
        rows = conn.execute("SELECT year, coach_id, wins, losses, classification"
                            " FROM jhsaa_coach_history WHERE world_id=? AND gender=?"
                            " AND ident=? AND slot='head' ORDER BY year",
                            (world_id, gender, ident)).fetchall()
    mine = [r for r in rows if r[1] == coach_id]
    before = [r for r in rows if r[1] != coach_id and (not mine or r[0] < mine[0][0])]
    return mine, before


def _pct(rows):
    w = sum(r[2] or 0 for r in rows)
    l = sum(r[3] or 0 for r in rows)
    return w / (w + l) if w + l else None


def _new_candidate(world_id: int, season_year: int, gender: str, school_city: str,
                   tag: str) -> Coach:
    rng = _rng("jhsaa-coach-candidate", world_id, season_year, tag)
    age = int(rng.triangular(24, 68, 42))
    profile, tier, overall, grades = roll_coach(rng)
    return Coach(coach_id=_cid(world_id, "cand", season_year, tag),
                 name=roll_name(rng, gender), grades=grades, profile=profile,
                 pairing=rng.choice(PAIRINGS), temperament=rng.choice(TEMPERAMENTS),
                 hometown=school_city, birth_year=season_year - age, origin="area",
                 created=season_year, overall=overall, tier=tier)


def _quality(c: Coach) -> float:
    """The coach's caliber as a hiring program sees it: the rolled overall, or
    (a coach created before overalls existed) the mean of their grades."""
    if c.overall:
        return float(c.overall)
    return sum(to_grade(v) for v in c.grades.values()) / max(1, len(c.grades))


def _prestige(world_id: int, gender: str, schools: dict, leg: dict,
              coef: dict | None = None) -> dict:
    """{ident: 0-1} — how attractive a job is: the program's standing in its
    class on the coefficient, its SIZE (enrollment across the association) and
    its coaching legacy. A job-market reading only; nothing in a match or a
    roster reads it."""
    if coef is None:
        coef = _coef(world_id, gender)
    order = sorted(schools, key=lambda i: (schools[i].enrollment, i))
    n = len(order)
    size = {i: (k / (n - 1) if n > 1 else 0.5) for k, i in enumerate(order)}
    return {i: 0.45 * coef.get(i, 0.5) + 0.35 * size[i] + 0.20 * leg.get(i, 0.0)
            for i in schools}


def _coef(world_id: int, gender: str) -> dict:
    from . import jhsaa_coefficient as jco
    return jco.percentiles(world_id, gender)


def head_record(runs: dict, coef: dict, coach_id: str) -> tuple | None:
    """(win %, seasons, edge, ident) for a coach who has been a HEAD in this
    gender — their last six head seasons wherever they were — or None. The
    edge is what running a program is worth in a head-job interview."""
    last = sorted((y, w, l, i) for (i, cid), rows in runs.items() if cid == coach_id
                  for y, w, l in rows)[-6:]
    if not last:
        return None
    w = sum(x[1] for x in last)
    l = sum(x[2] for x in last)
    n = len(last)
    shrunk = (w + HEAD_RECORD_SHRINK / 2) / (w + l + HEAD_RECORD_SHRINK)
    record = 0.6 * shrunk + 0.4 * coef.get(last[-1][3], 0.5)
    edge = max(0.0, n / (n + 1) * (HEAD_EDGE + HEAD_RECORD_EDGE * (record - 0.5)))
    return (w / (w + l) if w + l else 0.5, n, edge, last[-1][3])


#: ‼️ A COACHING COHORT IS THE CHAMPIONSHIP A PROGRAM PLAYS IN, NOT ITS ENROLLMENT
#: CLASS (owner rule 2026-10). A 3A-enrollment academy playing up in 7A is judged
#: against the 7A heads it actually faces; its record, its head's rating and its
#: promotion signal all read against that cohort. The Groups and the Non-Public
#: classes fold onto the ladder class they are sized like (owner's table).
COHORT_OF = {"Group 1": "8A", "Group 2": "5A", "Group 3": "2A", "11B": "4A", "10B": "7A"}


def cohort(school) -> str:
    """The ladder class a program's coaching is compared within: its championship
    `group`, with the Groups and 10B/11B folded onto the class they play like."""
    g = getattr(school, "group", None) or getattr(school, "classification", "")
    return COHORT_OF.get(g, g)


def _recent_from(hist: _HeadHistory, schools: dict, window: int = FIRE_WEAK_WINDOW) -> dict:
    """`_recent_pct` off the one-read history: newest `window` head seasons in the
    program's CURRENT cohort."""
    out: dict = {}
    for ident, rows in hist.by_ident.items():
        sc = schools.get(ident)
        if sc is None:
            continue
        want = cohort(sc)
        got = [(y, None, w, l) for y, _cid_, w, l, cls, grp in reversed(rows)
               if COHORT_OF.get(grp or cls, grp or cls) == want][:window]
        if got:
            out[ident] = _pct(got)
    return out


def _recent_pct(conn, world_id: int, gender: str, schools: dict,
                window: int = FIRE_WEAK_WINDOW) -> dict:
    """{ident: win pct over the program's last `window` head seasons IN ITS CURRENT
    COHORT} — the program's recent standing, whoever coached it. One read; a
    program with no season in its cohort reads None. A history row's `grp` is the
    championship it played that year; a row archived without one (older saves)
    falls back to its classification."""
    return _recent_from(_head_history(conn, world_id, gender), schools, window)


def _weak_head_firings(conn, world_id: int, gender: str, season_year: int,
                       schools: dict, where: dict, coaches: dict, wants: dict,
                       taken: set, recent: dict | None = None) -> list:
    """The programs whose head goes under `FIRE_WEAK_*`: bottom of the class on
    the recent window, head rated under the class's heads, a better assistant in
    the area on the market. Returns [(ident, coach, why)]; mutates nothing.
    `recent` is the cycle's one `_recent_pct` read when it has one."""
    if recent is None:
        recent = _recent_pct(conn, world_id, gender, schools)
    heads = {i: cid for cid, (i, slot, _s) in where.items()
             if slot == "head" and cid not in taken}
    by_cls: dict = {}
    for ident, cid in heads.items():
        by_cls.setdefault(cohort(schools[ident]), []).append(ident)
    # Willing, free assistants by AREA, indexed once — never a walk over every
    # seat in the state per bottom-of-class head.
    asst_by_area: dict = {}
    for a, (i2, s2, _s) in where.items():
        if s2 != "head" and a not in taken and wants.get(a, 1.0) < ASST_HEAD_AMBITION:
            asst_by_area.setdefault(schools[i2].area, []).append((a, i2, _quality(coaches[a])))
    out = []
    for cls, idents in sorted(by_cls.items()):
        ranked = sorted((i for i in idents if recent.get(i) is not None),
                        key=lambda i: (recent[i], i))
        if len(ranked) < 4:
            continue
        bottom = set(ranked[:max(1, int(len(ranked) * FIRE_WEAK_BOTTOM))])
        qual = sorted(_quality(coaches[heads[i]]) for i in idents)
        median_q = qual[len(qual) // 2]
        for ident in sorted(bottom):
            cid = heads[ident]
            c = coaches[cid]
            tenure = season_year - (where[cid][2] or season_year)
            if tenure < FIRE_WEAK_MIN_SEASONS:
                continue
            q = _quality(c)
            if q >= median_q:
                continue
            nearby = [(a, aq) for a, i2, aq in asst_by_area.get(schools[ident].area, ())
                      if i2 != ident and aq >= q + FIRE_WEAK_MARGIN]
            if not nearby:
                continue
            rng = _rng("jhsaa-carousel-weak", world_id, season_year, cid)
            if rng.random() >= FIRE_WEAK_CHANCE:
                continue
            best = max(nearby, key=lambda t: (t[1], t[0]))[0]
            out.append((ident, c,
                        f"{recent[ident]:.3f} over the last {FIRE_WEAK_WINDOW} seasons,"
                        f" bottom of {cls}; rated {q:.0f} against the class's {median_q:.0f};"
                        f" {coaches[best].name} ({schools[where[best][0]].name}) in the"
                        f" area wants the job"))
    return out


def _head_runs(conn, world_id: int, gender: str) -> dict:
    """{(ident, coach_id): [(year, wins, losses), …]} — every head season, one read."""
    return _head_history(conn, world_id, gender).runs


HIRE_NOISE = 5.0              # how far one interview can misjudge a candidate
OWN_ASSISTANT_EDGE = 6.0      # continuity: the staff's own assistant is known
ALUMNUS_EDGE = 4.0            # a program likes its own coming home
AREA_EDGE = 4.0               # nearby is easier (owner rule 2026-10: an outsider needs a
                              # clear rating edge to beat a local); never a requirement
ALUMNUS_QUALITY = 50.0        # an alumnus's ratings are unknown until hired
HEAD_SHORTLIST = 5            # sitting heads a head job always interviews
# ‼️ HEAD EXPERIENCE OUTRANKS AN ASSISTANT'S (owner rule 2026-09). For a head job
# a candidate who has RUN a program carries an edge on top of their talent —
# sized by their record, so a head of any consequence beats an assistant who has
# never run one, while a poor head can still lose to a clearly better assistant.
# The record is not just wins (they are not all equal): it blends a shrunk win %
# with the program's postseason standing (the coefficient) under them.
HEAD_EDGE = 18.0              # overall points for an average head record …
HEAD_RECORD_EDGE = 30.0       # … ± this per unit of record quality from .500
HEAD_RECORD_SHRINK = 20       # phantom .500 matches (a thin record means less)

GENDERS = ("girls", "boys")


class _Ranked:
    """A candidate pool sorted on the prestige of the seat each coach HOLDS, so a
    vacancy at prestige P reads the coaches a step below it as one bisected
    prefix — never a scan of the whole state per job."""
    __slots__ = ("keys", "cids")

    def __init__(self, cids, prest_of):
        pairs = sorted((prest_of(cid), cid) for cid in cids)
        self.keys = [p for p, _c in pairs]
        self.cids = [c for _p, c in pairs]

    def below(self, p: float) -> list:
        import bisect
        return self.cids[:bisect.bisect_right(self.keys, p)]


def _propose_gender(conn, world_id: int, season_year: int, gender: str, salt: str,
                    churn: dict, bmap: dict, amap: dict, free: list, taken: set) -> list:
    """One gender's cycle: departures, then the statewide market for every
    vacancy, cascading. The market is read ONCE into indexed pools and the fill
    loop touches no table — the whole point of the 2026-10 rebuild."""
    from . import jhsaa
    lines: list = []
    schools = {s.ident: s for s in jhsaa.load_schools(gender)}
    # One stable instability point per program, resolved once per cycle. ‼️ The
    # archetype comes off the map resolved ONCE above, never `jhsaa.archetype()`
    # per program — that call resolves the override fingerprint (a connect and a
    # query) on every call, the §5 trap, and it alone was a fifth of a cycle.
    churn_p = ({i: program_churn(i, jhsaa._effective_band(sc, bmap),
                                 amap.get(sc.name, ""), salt)
                for i, sc in schools.items()} if churn["enabled"] else {})
    hist = _head_history(conn, world_id, gender)
    leg = hist.legacy
    coef = _coef(world_id, gender)
    prest = _prestige(world_id, gender, schools, leg, coef)
    seat_rows = seats(world_id, gender)
    where: dict = {}                        # coach_id -> (ident, slot, since)
    coaches: dict = {}
    vacancies: list = []                    # (ident, slot)
    leavers, left_from = [], {}             # churn departures, back on the market
    for r in sorted(seat_rows, key=lambda r: (r["ident"], SLOTS.index(r["slot"]))):
        ident, slot, c = r["ident"], r["slot"], r["coach"]
        if ident not in schools:
            continue
        if c is None:                       # already vacant (a grown roster, a move)
            vacancies.append((ident, slot))
            continue
        where[c.coach_id] = (ident, slot, r["since"])
        coaches[c.coach_id] = c
        rng = _rng("jhsaa-carousel", world_id, season_year, c.coach_id)
        age = season_year - c.birth_year if c.birth_year else 45
        tenure = season_year - (r["since"] or season_year)
        p = next(ch for bound, ch in RETIRE_BY_AGE if age < bound)
        if tenure >= RETIRE_LONG_TENURE[0]:
            p += RETIRE_LONG_TENURE[1]
        if rng.random() < p:
            lines.append({"kind": "retire", "gender": gender, "ident": ident,
                          "school": schools[ident].name, "slot": slot,
                          "coach_id": c.coach_id, "name": c.name,
                          "why": f"age {age}, {tenure} season{'s' if tenure != 1 else ''}"
                                 " in the seat"})
            taken.add(c.coach_id)
            vacancies.append((ident, slot))
            continue
        # ‼️ TURNOVER PRESSURE (owner rule 2026-10): the seat's standing chance the
        # coach simply leaves. No reason is recorded — the line is the
        # transaction and nothing else.
        if churn["enabled"]:
            hazard = (churn_p[ident] if slot == "head" else ASST_CHURN) * churn["scale"]
            if _rng("jhsaa-churn", world_id, season_year, c.coach_id).random() < min(CHURN_MAX, hazard):
                lines.append({"kind": "leave", "gender": gender, "ident": ident,
                              "school": schools[ident].name, "slot": slot,
                              "coach_id": c.coach_id, "name": c.name, "why": ""})
                # ‼️ NOT `taken`: a leaver is on the market THIS cycle for any
                # other program's seat — only their own seat is closed to them.
                # Held in `taken` they all fell through to brand-new coaches.
                left_from[c.coach_id] = (ident, slot)
                leavers.append(c)
                del where[c.coach_id]
                vacancies.append((ident, slot))
                continue
        if slot == "head":
            mine, before = _head_run(conn, world_id, gender, ident, c.coach_id, hist)
            # Only seasons in the program's CURRENT class count — a realignment
            # is not the coach's doing.
            cls = schools[ident].classification
            mine_same = [r for r in mine if r[4] == cls]
            norm = _pct(before)
            got = _pct(mine_same)
            if (len(mine_same) >= FIRE_MIN_SEASONS and norm is not None
                    and got is not None and got < norm - FIRE_BELOW
                    and rng.random() < FIRE_CHANCE):
                lines.append({"kind": "fire", "gender": gender, "ident": ident,
                              "school": schools[ident].name, "slot": "head",
                              "coach_id": c.coach_id, "name": c.name,
                              "why": f"{got:.3f} over {len(mine_same)} seasons"
                                     f" against the program's {norm:.3f}"})
                taken.add(c.coach_id)
                vacancies.append((ident, "head"))

    # ‼️ A PROGRAM WITH NO STAFF AT ALL IS FULLY VACANT (owner rule 2026-09: "a
    # bunch of assistants across the state [should] consider taking these jobs …
    # or other head coaches to leave and create a cascade"). Programs added to
    # the association after the seats were written — the expansion clubs — have
    # NO seat rows, and the market only ever filled seats that exist, so the
    # season rung seated them with brand-new random coaches and nobody already
    # working in the state ever got the job. Their head and assistant seats (the
    # assistant count their roster size earns) join the ordinary vacancies here —
    # best job first, cascading down — and `commit_cycle` writes the seat rows.
    # Nothing is written by a PROPOSAL.
    _has_seats = {r["ident"] for r in seat_rows}
    for _ident, _sc in sorted(schools.items()):
        if _ident in _has_seats:
            continue
        _n = assistants_for(jhsaa.roster_size(_sc.classification, _sc.key, salt))
        vacancies.extend((_ident, SLOTS[i]) for i in range(1 + _n))

    # Who is looking this cycle — one roll per coach, so a coach is either on
    # the market or not, whichever job is open.
    wants = {cid: _rng("jhsaa-carousel-want", world_id, season_year, cid).random()
             for cid in where}
    recent = _recent_from(hist, schools)
    # ‼️ THE SECOND FIRING RULE runs here, not in the departures loop: it needs
    # every head's quality and every assistant's market roll, and the loop above
    # has neither until it has seen every seat.
    for ident, c, why in _weak_head_firings(conn, world_id, gender, season_year,
                                            schools, where, coaches, wants, taken,
                                            recent=recent):
        lines.append({"kind": "fire", "gender": gender, "ident": ident,
                      "school": schools[ident].name, "slot": "head",
                      "coach_id": c.coach_id, "name": c.name, "why": why})
        taken.add(c.coach_id)
        vacancies.append((ident, "head"))

    # ---- THE MARKET, READ ONCE ------------------------------------------------
    # Every coach makes ONE mobility decision a cycle; the jobs then interview
    # from that already-known market. Built here, indexed, and never rebuilt
    # while the cascade advances a seat.
    by_coach: dict = {}
    for (i, cid), rows in hist.runs.items():
        by_coach.setdefault(cid, {})[(i, cid)] = rows
    recs = {}
    for cid in set(where) | {c.coach_id for c in free}:
        if cid in by_coach:
            recs[cid] = head_record(by_coach[cid], coef, cid)
    head_seekers = sorted(cid for cid, (i, s, _since) in where.items()
                          if s != "head" and wants[cid] < ASST_HEAD_AMBITION)

    def _mob(cid):
        c = coaches[cid]
        age = season_year - c.birth_year if c.birth_year else 45
        return _mobility(age, season_year - (where[cid][2] or season_year))
    # ‼️ Tenure and age REDUCE a head's willingness to move; they never block it
    # (owner rule 2026-10). Movers and laterals are ranked on the prestige of
    # the seat they hold: a job at P interviews the prefix under P − STEP_UP.
    prest_of = lambda cid: prest[where[cid][0]]
    movers = _Ranked((cid for cid, (i, s, _since) in where.items()
                      if s == "head" and wants[cid] < HEAD_AMBITION * _mob(cid)), prest_of)
    laterals = _Ranked((cid for cid, (i, s, _since) in where.items()
                        if s != "head" and wants[cid] < ASST_LATERAL), prest_of)
    own_asst: dict = {}                     # ident -> [assistant coach ids]
    for cid, (i, s, _since) in sorted(where.items()):
        if s != "head":
            own_asst.setdefault(i, []).append(cid)
    promo = _promotion_signal(conn, world_id, gender, season_year, schools,
                              {i: cid for cid, (i, s, _s) in where.items() if s == "head"},
                              recent)
    # The top share of assistants statewide by rating: head-ready.
    asst_q = sorted(_quality(coaches[cid]) for cid, (i, s, _s) in where.items()
                    if s != "head")
    head_ready_q = (asst_q[int(len(asst_q) * (1 - HEAD_READY_SHARE))]
                    if asst_q else float("inf"))
    # The school's own alumni, grouped ONCE — the fill loop used to query the
    # alumni table per vacancy (~1,000 queries a cycle on a full-size save).
    alumni_by_ident: dict = {}
    for pid, nm, gy, ident in conn.execute(
            "SELECT pid, name, grad_year, ident FROM jhsaa_alumni WHERE world_id=?"
            " AND gender=? AND grad_year<=? ORDER BY pid",
            (world_id, gender, season_year - ALUMNI_MIN_YEARS)):
        alumni_by_ident.setdefault(ident, []).append((pid, nm, gy))
    # Unattached coaches plus this cycle's leavers: one pool, filtered per job.
    pool_all = free + leavers

    heap = [((slot != "head"), -prest[ident], ident, slot) for ident, slot in vacancies]
    heapq.heapify(heap)
    done = set()
    while heap:
        _h, _p, ident, slot = heapq.heappop(heap)
        if (ident, slot) in done:
            continue
        done.add((ident, slot))
        sc = schools[ident]
        P = prest[ident]
        rng = _rng("jhsaa-carousel-fill", world_id, season_year, gender, ident, slot)
        head_job = slot == "head"
        # Applicants from elsewhere: a better job draws a longer list.
        if head_job:
            outside = [cid for cid in head_seekers
                       if cid not in taken and where[cid][0] != ident]
            n_app = 4 + round(16 * P)
            # Sitting heads get their OWN shortlist seats: a program stepping up
            # always looks at heads, who would otherwise be a handful lost
            # among thousands of assistants.
            heads = [cid for cid in movers.below(P - STEP_UP)
                     if cid not in taken and where[cid][0] != ident]
            if len(heads) > HEAD_SHORTLIST:
                heads = rng.sample(heads, HEAD_SHORTLIST)
        else:
            outside = [cid for cid in laterals.below(P - STEP_UP)
                       if cid not in taken and where[cid][0] != ident]
            n_app = 2 + round(8 * P)
            heads = []
        if len(outside) > n_app:
            outside = rng.sample(outside, n_app)
        outside += heads

        def talent(c):
            """Quality, plus — for a head job — what running a program is
            worth (a past head in an assistant's seat carries it too)."""
            q = _quality(c)
            rec = recs.get(c.coach_id)
            if head_job and rec:
                q += rec[2]
            return q
        apps = []                            # (score, kind, coach|None, extra)
        for cid in outside:
            c = coaches[cid]
            i2, s2, _since = where[cid]
            q = talent(c) + (AREA_EDGE if schools[i2].area == sc.area else 0.0)
            if head_job and s2 == "head":
                # The promotion signal, and a step up in size is a positive.
                q += promo.get(cid, (0.0, ""))[0]
                if sc.enrollment > schools[i2].enrollment:
                    q += PROMO_CLASS_UP
            elif head_job and _quality(c) >= head_ready_q:
                q += HEAD_READY_EDGE
            apps.append((q, "hired_away" if s2 == "head" else "move", c, None))
        if head_job:
            for cid in own_asst.get(ident, ()):
                if cid not in taken:
                    apps.append((talent(coaches[cid]) + OWN_ASSISTANT_EDGE,
                                 "promote", coaches[cid], None))
        pool = [c for c in pool_all if c.coach_id not in taken
                and left_from.get(c.coach_id, (None,))[0] != ident]
        for c in (rng.sample(pool, 3) if len(pool) > 3 else pool):
            apps.append((talent(c), "hire", c, None))
        alum = [a for a in alumni_by_ident.get(ident, ())
                if _cid(world_id, "player", a[0]) not in taken]
        if alum and rng.random() < 0.25 + 0.5 * leg.get(ident, 0.0):
            a = alum[rng.randrange(len(alum))]
            apps.append((ALUMNUS_QUALITY + ALUMNUS_EDGE, "alumnus", None, a))
        line = None
        if apps:
            scored = [(s + rng.gauss(0.0, HIRE_NOISE), k, c, x)
                      for s, k, c, x in apps]
            _s, kind, c, extra = max(scored, key=lambda t: (
                t[0], t[2].coach_id if t[2] else t[3][0]))
            if kind == "alumnus":
                pid, nm, gy = extra
                taken.add(_cid(world_id, "player", pid))
                line = {"kind": "alumnus", "pid": pid, "name": nm,
                        "why": f"class of {gy} — home to coach"}
            elif kind == "hire":
                taken.add(c.coach_id)
                line = {"kind": "hire", "coach_id": c.coach_id, "name": c.name,
                        "why": f"available coach, {round(_quality(c))} overall"}
                if c.coach_id in left_from:
                    # A churn leaver hired on: the line carries the seat they
                    # are leaving, so a VETO of their leave line can keep them
                    # (the commit suppresses this hire) and the ledger reads
                    # where they came from.
                    i2, s2 = left_from[c.coach_id]
                    line.update({"from_ident": i2, "from_slot": s2,
                                 "why": f"{'head coach' if s2 == 'head' else 'assistant'}"
                                        f" at {schools[i2].name},"
                                        f" {round(_quality(c))} overall"})
            else:
                taken.add(c.coach_id)
                i2, s2, _since = where[c.coach_id]
                if kind == "promote":
                    why = "the program's own assistant"
                elif kind == "hired_away":
                    rec = recs.get(c.coach_id)   # a head with no season yet has none
                    why = f"head coach at {schools[i2].name}"
                    if rec:
                        pct, n = rec[:2]
                        why += f", {f'{pct:.3f}'.lstrip('0')} over {n} seasons"
                    if c.coach_id in promo:
                        why += f" — {promo[c.coach_id][1]}"
                elif head_job:
                    why = f"assistant at {schools[i2].name}, up to head coach"
                else:
                    why = f"assistant at {schools[i2].name}, a step up"
                line = {"kind": kind, "coach_id": c.coach_id, "name": c.name,
                        "why": why, "from_ident": i2, "from_slot": s2}
                # The seat they leave is open now: the chain goes on — on the
                # SAME market snapshot, never a fresh read.
                heapq.heappush(heap, ((s2 != "head"), -prest[i2], i2, s2))
        if line is None:
            c = _new_candidate(world_id, season_year, gender, sc.city,
                               f"{gender}|{ident}|{slot}")
            line = {"kind": "new", "coach": json.loads(_coach_row(c)),
                    "coach_id": c.coach_id, "name": c.name,
                    "why": f"{PROFILE_LABELS.get(c.profile, c.profile)},"
                           f" {round(_quality(c))} overall"}
        line.update({"gender": gender, "ident": ident, "school": sc.name,
                     "slot": slot, "fill": True})
        lines.append(line)
    return lines


def propose_cycle(world_id: int, season_year: int, salt: str = "",
                  genders=None) -> dict:
    """Build (and store as PENDING) one coaching cycle, deterministic for
    (world, season, gender).

    1. DEPARTURES — retirement by age/tenure, and the rare firing.
    2. A STATEWIDE HIRING MARKET for every vacancy, best jobs first (head seats,
       then by prestige), each hire opening the seat it came from so moves
       cascade down the ladder:
       - a head job draws applicants from the whole association: the program's
         own assistants, assistants anywhere who want a head job, and successful
         heads at LESS prestigious programs, who are hired away; plus
         free-pool coaches and one of the school's alumni. Anyone who has RUN
         a program carries an edge sized by their record (`head_record`), so
         heads are preferred and a good one beats any first-time head;
       - an assistant seat draws assistants stepping up from less prestigious
         programs, free-pool coaches and an alumnus.
       More prestigious jobs draw more applicants; the pick is the best
       interview (quality + a noisy read + small edges), so better coaches win
       more often, not always.
    3. A NEW coach only when nobody applied — the last resort.

    ‼️ GENDER-SCOPED (owner report 2026-10). Girls' and boys' coaches are two
    markets that never compete for a seat, so a run is `genders` — the page
    runs the gender on screen. A pending proposal for the OTHER gender of the
    same season is kept, vetoes and all, and the new lines join it; the commit
    takes the lot. `genders=None` runs both (tests, scripts)."""
    from . import jhsaa
    genders = tuple(genders) if genders else GENDERS
    for g in genders:
        if g not in GENDERS:
            raise StaffError(f"Unknown team {g!r}.")
    free = sorted(free_pool(world_id), key=lambda c: c.coach_id)
    taken: set = set()
    old = pending_cycle(world_id)
    kept = [ln for ln in (old["lines"] if old and old.get("year") == season_year else [])
            if ln["gender"] not in genders]
    # ‼️ ONLY A FILL THE COMMIT CAN STILL APPLY RESERVES ITS COACH (review 2026-10).
    # A vetoed fill, a fill of a coach whose departure was vetoed (they stay), or
    # a fill onto a seat a vetoed departure keeps occupied is skipped by
    # `commit_cycle`, so its coach ends the cycle unattached — reserving them
    # here would bar a free-pool coach from the second market for nothing and
    # force a weaker or brand-new hire.
    staying = {ln["coach_id"] for ln in kept if ln.get("veto") and ln["kind"] in DEPARTURES}
    kept_seat = {(ln["gender"], ln["ident"], ln["slot"]) for ln in kept
                 if ln.get("veto") and ln["kind"] in DEPARTURES}
    for ln in kept:
        if not ln.get("fill") or ln.get("veto"):
            continue
        if ln.get("coach_id") in staying:
            continue
        if (ln["gender"], ln["ident"], ln["slot"]) in kept_seat:
            continue
        if ln["kind"] == "alumnus":
            taken.add(_cid(world_id, "player", ln["pid"]))
        elif ln["kind"] != "new" and ln.get("coach_id"):
            taken.add(ln["coach_id"])      # a coach moved in the kept half stays moved
    lines: list = []
    conn = _conn()
    try:
        churn = churn_config()
        from . import overrides as _ov
        bmap = jhsaa._band_map(_ov.jhsaa_band_version()) if churn["enabled"] else {}
        amap = jhsaa._arch_map(_ov.jhsaa_archetype_version()) if churn["enabled"] else {}
        for gender in GENDERS:
            if gender in genders:
                lines.extend(_propose_gender(conn, world_id, season_year, gender, salt,
                                             churn, bmap, amap, free, taken))
    finally:
        conn.close()
    lines = kept + lines
    for i, ln in enumerate(lines):
        ln["n"] = i
        ln.setdefault("veto", False)
    ran = sorted({ln["gender"] for ln in kept} | set(genders), key=GENDERS.index)
    prop = {"year": season_year, "lines": lines, "genders": ran}
    conn = _cconn()
    try:
        conn.execute("DELETE FROM jhsaa_coach_carousel WHERE world_id=? AND status='pending'",
                     (world_id,))
        conn.execute("INSERT INTO jhsaa_coach_carousel (world_id, year, status, data)"
                     " VALUES (?,?,?,?)", (world_id, season_year, "pending", json.dumps(prop)))
        conn.commit()
    finally:
        conn.close()
    return prop


_outlook_cache: dict = {}    # (world_id, season_year, gender, limit) -> (stamp, outlook)
_outlook_lock = threading.Lock()


def _coach_stamp(conn, world_id: int) -> tuple:
    """A cheap fingerprint of the coaching state: every seat change writes an
    event, every rating edit re-inserts the coach row, and the rung appends
    history. Three indexed aggregates; never a hash of a table."""
    ev = conn.execute("SELECT COUNT(*), MAX(rowid) FROM jhsaa_coach_event WHERE world_id=?",
                      (world_id,)).fetchone()
    co = conn.execute("SELECT COUNT(*), MAX(rowid) FROM jhsaa_coach WHERE world_id=?",
                      (world_id,)).fetchone()
    hi = conn.execute("SELECT COUNT(*) FROM jhsaa_coach_history WHERE world_id=?",
                      (world_id,)).fetchone()
    return (tuple(ev), tuple(co), tuple(hi))


def market_outlook(world_id: int, season_year: int, limit: int = 12,
                   gender: str | None = None, group: str | None = None,
                   district: str | None = None) -> dict:
    """The market before a cycle is run (owner rule 2026-10): open head jobs,
    heads old or long-tenured enough to be plausible openings, sitting heads the
    promotion signal rates highest, and the strongest assistants. A READ for the
    carousel page; it rolls nothing and proposes nothing.

    ‼️ ONE GENDER, MEMOISED ON THE COACHING STATE. It is rendered on every visit
    to the carousel page — the redirect after every save, veto and commit — and
    it used to reload both markets each time. Keyed on `_coach_stamp`, so a
    commit, an editor move or a played season refreshes it and nothing else
    recomputes it."""
    from . import jhsaa
    key = (world_id, season_year, gender, limit, group, district)
    conn = _conn()
    try:
        stamp = _coach_stamp(conn, world_id)
        hit = _outlook_cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        out = {"open_heads": [], "retirements": [], "promotions": [], "head_ready": []}
        for g in (GENDERS if gender is None else (gender,)):
            schools = {s.ident: s for s in jhsaa.load_schools(g)}
            rows = [r for r in seats(world_id, g) if r["ident"] in schools]
            where = {r["coach"].coach_id: (r["ident"], r["slot"], r["since"])
                     for r in rows if r["coach"] is not None}
            coaches = {r["coach"].coach_id: r["coach"] for r in rows if r["coach"] is not None}
            for r in rows:
                if r["slot"] == "head" and r["coach"] is None:
                    out["open_heads"].append({"gender": g, "school": schools[r["ident"]].name,
                                              "classification": schools[r["ident"]].group})
            heads = {i: cid for cid, (i, s, _s) in where.items() if s == "head"}
            for i, cid in heads.items():
                c = coaches[cid]
                age = season_year - c.birth_year if c.birth_year else 45
                tenure = season_year - (where[cid][2] or season_year)
                if age >= STAY_AGE[0] or tenure >= RETIRE_LONG_TENURE[0]:
                    out["retirements"].append({"gender": g, "school": schools[i].name,
                                               "classification": schools[i].group,
                                               "coach_id": cid, "name": c.name,
                                               "age": age, "tenure": tenure})
            recent = _recent_from(_head_history(conn, world_id, g), schools)
            promo = _promotion_signal(conn, world_id, g, season_year, schools, heads, recent)
            for i, cid in heads.items():
                if cid in promo:
                    c = coaches[cid]
                    age = season_year - c.birth_year if c.birth_year else 45
                    tenure = season_year - (where[cid][2] or season_year)
                    out["promotions"].append({"gender": g, "school": schools[i].name,
                                              "classification": schools[i].group,
                                              "coach_id": cid, "name": c.name,
                                              "edge": promo[cid][0], "note": promo[cid][1],
                                              "age": age, "tenure": tenure,
                                              "mobility": _mobility(age, tenure)})
            for cid, (i, s, _s) in where.items():
                if s != "head":
                    out["head_ready"].append({"gender": g, "school": schools[i].name,
                                              "classification": schools[i].group,
                                              "coach_id": cid, "name": coaches[cid].name,
                                              "quality": round(_quality(coaches[cid]))})
    finally:
        conn.close()
    # A classification (and district) scope narrows the rows BEFORE the cap, so
    # a scoped view is never a statewide top-N with most of it filtered away
    # (owner review 2026-12). The promotion signal itself is still read over
    # the whole association: a coach is measured against the heads he faces.
    if group or district:
        inscope = {(g, s.name) for g in (GENDERS if gender is None else (gender,))
                   for s in jhsaa.load_schools(g)
                   if (not group or s.group == group) and (not district or s.district == district)}
        for k in ("open_heads", "retirements", "promotions", "head_ready"):
            out[k] = [r for r in out[k] if (r["gender"], r["school"]) in inscope]
    out["open_heads"].sort(key=lambda r: (r["gender"], r["school"]))
    out["retirements"].sort(key=lambda r: (-r["age"], -r["tenure"], r["school"]))
    out["promotions"].sort(key=lambda r: (-r["edge"], r["school"]))
    out["head_ready"].sort(key=lambda r: (-r["quality"], r["school"]))
    out["counts"] = {k: len(v) for k, v in out.items()}
    for k in ("retirements", "promotions", "head_ready", "open_heads"):
        out[k] = out[k][:limit]
    with _outlook_lock:
        if len(_outlook_cache) > 16:
            _outlook_cache.clear()
        _outlook_cache[key] = (stamp, out)
    return out


def pending_cycle(world_id: int) -> dict | None:
    conn = _cconn()
    try:
        r = conn.execute("SELECT data FROM jhsaa_coach_carousel WHERE world_id=?"
                         " AND status='pending' ORDER BY rowid DESC LIMIT 1",
                         (world_id,)).fetchone()
    finally:
        conn.close()
    return json.loads(r[0]) if r else None


def _save_pending(world_id: int, prop: dict) -> None:
    conn = _cconn()
    try:
        conn.execute("UPDATE jhsaa_coach_carousel SET data=? WHERE world_id=?"
                     " AND status='pending'", (json.dumps(prop), world_id))
        conn.commit()
    finally:
        conn.close()


def set_vetoes(world_id: int, vetoed: set) -> None:
    prop = pending_cycle(world_id)
    if prop is None:
        raise StaffError("No coaching cycle is pending.")
    for ln in prop["lines"]:
        ln["veto"] = ln["n"] in vetoed
    _save_pending(world_id, prop)


def dismiss_cycle(world_id: int) -> None:
    conn = _cconn()
    try:
        conn.execute("UPDATE jhsaa_coach_carousel SET status='dismissed' WHERE world_id=?"
                     " AND status='pending'", (world_id,))
        conn.commit()
    finally:
        conn.close()


def _open_seatless(world_id: int, prop: dict, sy: int) -> list:
    """SEAT-LESS PROGRAMS (see `propose_cycle`): the seats a proposal names for a
    program that has none are opened VACANT here, in slot order, vetoed lines
    included — a vetoed fill leaves its seat empty and `_backfill_opened` fills it,
    so no program ever plays with an empty seat. Returns [(gender, ident)] opened."""
    conn = _conn()
    try:
        named: dict = {}
        for ln in prop["lines"]:
            if ln["kind"] not in DEPARTURES and ln.get("slot"):
                named.setdefault((ln["gender"], ln["ident"]), set()).add(ln["slot"])
        opened = []
        for (g, i), slots in sorted(named.items()):
            if _seat_rows(conn, world_id, i, g):
                continue                        # an ordinary program: seats exist
            for slot in SLOTS:
                if slot in slots:
                    conn.execute("INSERT OR IGNORE INTO jhsaa_coach_seat (world_id, ident,"
                                 " gender, slot, coach_id, since, jv_head)"
                                 " VALUES (?,?,?,?,NULL,?,?)",
                                 (world_id, i, g, slot, sy, int(slot == "asst1")))
            opened.append((g, i))
        conn.commit()
        return opened
    finally:
        conn.close()


def _backfill_opened(world_id: int, opened: list, sy: int) -> None:
    """A newly opened seat a veto (or a skipped move) left vacant gets a rolled
    candidate, exactly as the market's own last resort does."""
    if not opened:
        return
    from . import jhsaa
    towns = {(g, sc.ident): sc.city for g in ("girls", "boys")
             for sc in jhsaa.load_schools(g)}
    for g, i in opened:
        conn = _conn()
        try:
            empty = [sl for sl, cid in sorted(_seat_rows(conn, world_id, i, g).items(),
                                              key=lambda kv: SLOTS.index(kv[0]))
                     if cid is None]
            for sl in empty:
                c = _new_candidate(world_id, sy, g, towns.get((g, i), ""), f"open-{i}-{sl}")
                save_coach(conn, world_id, c)
                _place(conn, world_id, c.coach_id, i, g, sl, sy, "hired")
            conn.commit()
        finally:
            conn.close()


def commit_cycle(world_id: int) -> int:
    """Apply every line not vetoed, in proposal order. A fill whose incoming coach
    was vetoed out of their old seat still applies (the seat is the proposal's
    unit); a fill onto a seat whose departure was vetoed is skipped, since the
    seat is not vacant. Returns the number of lines applied."""
    prop = pending_cycle(world_id)
    if prop is None:
        raise StaffError("No coaching cycle is pending.")
    sy = prop["year"]
    # A vetoed departure keeps its seat filled, and so does a vetoed promotion or
    # move — for the seat the coach would have LEFT — so no fill lands on a coach
    # who is staying and sends them to the free pool.
    kept_seat = {(ln["gender"], ln["ident"], ln["slot"]) for ln in prop["lines"]
                 if ln["veto"] and ln["kind"] in DEPARTURES}
    # ‼️ A VETOED DEPARTURE KEEPS THE COACH, NOT JUST THE SEAT. A churn leaver is on
    # the market the same cycle, so their hire elsewhere is a separate line; applied
    # on its own, `_place` would find them still seated and move them anyway. Every
    # fill of a coach whose departure line is vetoed is skipped, and the seat that
    # fill would have left is kept too, so nothing lands on a coach who is staying.
    staying = {ln["coach_id"] for ln in prop["lines"]
               if ln["veto"] and ln["kind"] in DEPARTURES}
    kept_seat |= {(ln["gender"], ln["from_ident"], ln["from_slot"]) for ln in prop["lines"]
                  if ln.get("from_slot") and ln.get("coach_id") in staying}
    kept_seat |= {(ln["gender"], ln["from_ident"], ln["from_slot"]) for ln in prop["lines"]
                  if ln["veto"] and ln.get("from_slot")}
    # ‼️ A move that is SKIPPED (its destination is kept) leaves its coach where
    # they are, so the seat they would have left is kept too — otherwise the fill
    # proposed for it replaces an assistant who never moved and sends them to the
    # free pool. That can chain (the skipped move's source had its own fill, whose
    # coach came from somewhere else), so close the set to a fixpoint first.
    grew = True
    while grew:
        grew = False
        for ln in prop["lines"]:
            src = (ln["gender"], ln.get("from_ident"), ln.get("from_slot"))
            if (not ln["veto"] and ln.get("from_slot")
                    and (ln["gender"], ln["ident"], ln["slot"]) in kept_seat
                    and src not in kept_seat):
                kept_seat.add(src)
                grew = True
    opened = _open_seatless(world_id, prop, sy)
    applied = 0
    for ln in prop["lines"]:
        if ln["veto"]:
            continue
        key = (ln["gender"], ln["ident"], ln["slot"])
        if ln["kind"] not in DEPARTURES and ln.get("coach_id") in staying:
            continue                           # their departure was vetoed: they stay
        if ln["kind"] == "leave":
            leave_staff(world_id, ln["coach_id"], sy)
            applied += 1
            continue
        if ln["kind"] in ("retire", "fire"):
            retire_coach(world_id, ln["coach_id"], sy)
            if ln["kind"] == "fire":
                conn = _conn()
                try:
                    _event(conn, world_id, sy, ln["coach_id"], ln["ident"], ln["gender"],
                           "head", "fired", ln.get("why", ""))
                    c = _load_coaches(conn, world_id, [ln["coach_id"]]).get(ln["coach_id"])
                    if c is not None:          # fired, not retired: back to the pool
                        c.retired = 0
                        save_coach(conn, world_id, c)
                    conn.commit()
                finally:
                    conn.close()
            applied += 1
            continue
        if key in kept_seat:
            continue
        try:
            if ln["kind"] == "alumnus":
                appoint_former_player(world_id, ln["pid"], ln["ident"], ln["gender"],
                                      ln["slot"], sy)
            elif ln["kind"] == "new":
                conn = _conn()
                try:
                    c = Coach(coach_id=ln["coach_id"], name=ln["name"], **ln["coach"])
                    save_coach(conn, world_id, c)
                    conn.commit()
                finally:
                    conn.close()
                move_coach(world_id, c.coach_id, ln["ident"], ln["gender"], ln["slot"], sy)
            else:                              # promote / move
                move_coach(world_id, ln["coach_id"], ln["ident"], ln["gender"],
                           ln["slot"], sy)
            applied += 1
        except StaffError:
            continue
    _backfill_opened(world_id, opened, sy)
    conn = _cconn()
    try:
        conn.execute("UPDATE jhsaa_coach_carousel SET status='committed' WHERE world_id=?"
                     " AND status='pending'", (world_id,))
        conn.commit()
    finally:
        conn.close()
    return applied


# ------------------------------------------------ transactions and records ----
#
# ‼️ A COACH'S TRANSACTIONS ARE HIRED / LEFT STAFF / RETIRED, NOTHING ELSE (owner
# rule 2026-09). The raw event log says "existing — on staff when coaches were
# introduced", "replaced — moved to the free pool": plumbing, not a coaching
# history. Head or assistant does not matter to the line, and going to the free
# pool is what leaving a staff MEANS, so it is never said.

_HIRE_EVENTS = ("existing", "hired", "moved", "promoted", "appointed")
_LEAVE_EVENTS = ("left", "replaced", "fired")


def transactions(events: list[dict]) -> list[dict]:
    """[{year, label, school}] from a coach's raw events, oldest first. A move
    inside ONE program in one season (assistant → head) reads as a promotion, not
    as leaving and being hired by the same school; a firing that the carousel
    wrote as retire-then-unretire reads as leaving staff, never as retiring."""
    out: list[dict] = []
    fired = {(e["year"], e.get("school")) for e in events if e["event"] == "fired"}
    for e in events:
        ev, yr, sch = e["event"], e["year"], e.get("school", "")
        if ev in _LEAVE_EVENTS:
            if ev == "fired" and any(o["label"] == "Left staff" and o["year"] == yr
                                     and o["school"] == sch for o in out):
                continue
            out.append({"year": yr, "label": "Left staff", "school": sch})
        elif ev in _HIRE_EVENTS:
            last = out[-1] if out else None
            if last and last["label"] == "Left staff" and last["year"] == yr \
                    and last["school"] == sch:
                out.pop()                       # a shuffle inside one staff
                label = "Promoted to head coach" if e.get("slot") == "head" else None
                if label:
                    out.append({"year": yr, "label": label, "school": sch})
                continue
            out.append({"year": yr, "label": "Hired", "school": sch})
        elif ev == "retired":
            if (yr, sch) in fired:
                continue
            out.append({"year": yr, "label": "Retired", "school": ""})
    return out


def program_head_coaches(world_id: int, ident: str, gender: str,
                         current_year: int) -> list[dict]:
    """Every HEAD coach in a program's history, varsity only, newest first —
    one row per consecutive run ("Janes Jacobs 2056-present"). Off the season
    history, one indexed read; the sitting head who has not coached an archived
    season yet is read off the seat."""
    from .world import BASE_YEAR
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT h.year, h.coach_id, c.name, h.wins, h.losses, h.ties"
            " FROM jhsaa_coach_history h LEFT JOIN jhsaa_coach c"
            " ON c.world_id=h.world_id AND c.coach_id=h.coach_id"
            " WHERE h.world_id=? AND h.ident=? AND h.gender=? AND h.slot='head'"
            " ORDER BY h.year", (world_id, ident, gender)).fetchall()
        seat = conn.execute(
            "SELECT s.coach_id, c.name, s.since FROM jhsaa_coach_seat s"
            " LEFT JOIN jhsaa_coach c ON c.world_id=s.world_id AND c.coach_id=s.coach_id"
            " WHERE s.world_id=? AND s.ident=? AND s.gender=? AND s.slot='head'",
            (world_id, ident, gender)).fetchone()
    finally:
        conn.close()
    runs: list[dict] = []
    for y, cid, nm, w, l, t in rows:
        season = BASE_YEAR + int(y) + 1
        if runs and runs[-1]["coach_id"] == cid and runs[-1]["last"] == season - 1:
            r = runs[-1]
            r["last"] = season
        else:
            r = {"coach_id": cid, "name": nm or "", "first": season, "last": season,
                 "w": 0, "l": 0, "t": 0}
            runs.append(r)
        r["w"] += w or 0
        r["l"] += l or 0
        r["t"] += t or 0
    if seat and seat[0]:
        cid, nm, since = seat
        if runs and runs[-1]["coach_id"] == cid:
            runs[-1]["present"] = True
        else:
            runs.append({"coach_id": cid, "name": nm or "", "first": since or current_year,
                         "last": since or current_year, "w": 0, "l": 0, "t": 0,
                         "present": True})
    for r in runs:
        r["record"] = f"{r['w']}-{r['l']}" + (f"-{r['t']}" if r["t"] else "")
        r["span"] = (f"{r['first']}-present" if r.get("present")
                     else str(r["first"]) if r["first"] == r["last"]
                     else f"{r['first']}-{str(r['last'])[-2:]}")
    return list(reversed(runs))


def coach_win_leaders(world_id: int, gender: str | None, limit: int = 100) -> list[dict]:
    """Most HEAD-COACH varsity dual wins, one sport (`gender`) or both (None —
    a coach who crossed from the girls' program to the boys' is one career).
    One grouped query."""
    from .world import BASE_YEAR
    where, args = "h.world_id=? AND h.slot='head'", [world_id]
    if gender:
        where += " AND h.gender=?"
        args.append(gender)
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT h.coach_id, c.name, COALESCE(json_extract(c.data, '$.retired'), 0), SUM(h.wins), SUM(h.losses),"
            " SUM(COALESCE(h.ties,0)), COUNT(*), MIN(h.year), MAX(h.year),"
            " GROUP_CONCAT(DISTINCT h.ident), GROUP_CONCAT(DISTINCT h.gender)"
            f" FROM jhsaa_coach_history h LEFT JOIN jhsaa_coach c"
            " ON c.world_id=h.world_id AND c.coach_id=h.coach_id"
            f" WHERE {where} GROUP BY h.coach_id"
            " ORDER BY SUM(h.wins) DESC, SUM(h.losses) ASC, c.name LIMIT ?",
            (*args, limit)).fetchall()
    finally:
        conn.close()
    names = {g: ident_names(g) for g in ("girls", "boys")}
    out = []
    for cid, nm, retired, w, l, t, n, y0, y1, idents, genders in rows:
        gs = (genders or "").split(",")
        schools = []
        for i in (idents or "").split(","):
            s = next((names[g].get(i) for g in gs if names.get(g, {}).get(i)), i)
            if s and s not in schools:
                schools.append(s)
        games = (w or 0) + (l or 0) + (t or 0)
        out.append({"coach_id": cid, "name": nm or "", "retired": bool(retired),
                    "w": w or 0, "l": l or 0, "t": t or 0, "seasons": n,
                    "pct": ((w or 0) + 0.5 * (t or 0)) / games if games else None,
                    "first": BASE_YEAR + int(y0) + 1, "last": BASE_YEAR + int(y1) + 1,
                    "schools": schools, "genders": gs})
    return out


def coach_state_titles(world_id: int, gender: str | None, minimum: int = 2) -> list[dict]:
    """Head coaches with `minimum`+ state team titles, one sport or both — the
    Repeat POY roll's idea for coaches. Reads ONLY each season's `champions`
    (json_extract, never the whole archived blob) for the seasons that have a
    coach history at all."""
    from . import world, jhsaa
    from .jhsaa_coefficient import identity_map
    from .world import BASE_YEAR
    genders = [gender] if gender else ["girls", "boys"]
    conn = _conn()
    try:
        titles: dict = {}
        for g in genders:
            heads = season_heads(world_id, g)
            if not heads:
                continue
            years = sorted({y for y, _i in heads})
            rows = jhsaa._rows()
            for y in years:
                r = conn.execute(
                    "SELECT json_extract(data, '$.champions'),"
                    " json_extract(data, '$.standings') FROM world_jhsaa"
                    " WHERE world_id=? AND year=? AND gender=?",
                    (world_id, y, g)).fetchone()
                if not r or not r[0]:
                    continue
                arc = world._relabel({"champions": json.loads(r[0]),
                                      "standings": json.loads(r[1] or "{}")})
                champs = arc["champions"]
                # The season's own name set resolves an archived name to the
                # program that held it THEN — never today's holder of the string.
                named = {t.get("school") for d in (arc["standings"] or {}).values()
                         for ts in (d or {}).values() for t in ts or () if t.get("school")}
                ident = identity_map(named | set((champs or {}).values()), rows)
                for grp, nm in (champs or {}).items():
                    head = heads.get((y, ident.get(nm, nm)))
                    if not head:
                        continue
                    t = titles.setdefault(head["coach_id"], {
                        "coach_id": head["coach_id"], "name": head["name"], "won": []})
                    t["won"].append({"season_year": BASE_YEAR + int(y) + 1,
                                     "group": grp, "school": nm, "gender": g})
    finally:
        conn.close()
    out = [t for t in titles.values() if len(t["won"]) >= minimum]
    for t in out:
        t["won"].sort(key=lambda a: a["season_year"])
        t["count"] = len(t["won"])
    out.sort(key=lambda t: (-t["count"], -t["won"][-1]["season_year"], t["name"]))
    return out


def program_heads_by_year(world_id: int, ident: str, gender: str) -> dict:
    """{world_year: {"coach_id", "name"}} — the program's HEAD coach each archived
    season, for the Seasons ledger's coach column. One indexed read; a season
    before coaches existed has no row and its cell stays blank."""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT h.year, h.coach_id, c.name FROM jhsaa_coach_history h"
            " LEFT JOIN jhsaa_coach c ON c.world_id=h.world_id AND c.coach_id=h.coach_id"
            " WHERE h.world_id=? AND h.ident=? AND h.gender=? AND h.slot='head'",
            (world_id, ident, gender)).fetchall()
    finally:
        conn.close()
    return {y: {"coach_id": cid, "name": nm or ""} for y, cid, nm in rows if cid}


def research_tables(world_id: int, gender: str, key_by_ident: dict) -> dict:
    """The research export's coach tables for ONE gender (owner request 2026-09):
    every coach, every seat-season, every staff event, every Coach of the Year
    finalist and each head's career totals. Whole-archive reads, a handful of
    queries in all — never one per coach.

    ‼️ The export is the owner's analysis file, so it CARRIES the award scores and
    their components; the rule that the visible UI shows names and rank only is
    about the pages, not this file. `program_id` joins programs.csv on the roster
    identity (empty when the program no longer sponsors this gender);
    `program_ident` is always the identity itself."""
    from .world import BASE_YEAR
    from .jhsaa_develop import COACHED, d_of, governing_q
    names = ident_names(gender)
    conn = _conn()
    try:
        hist = conn.execute(
            "SELECT year, ident, slot, coach_id, school, classification, grp, wins,"
            " losses, ties, eff FROM jhsaa_coach_history"
            " WHERE world_id=? AND gender=? ORDER BY year, ident, slot",
            (world_id, gender)).fetchall()
        events = conn.execute(
            "SELECT year, coach_id, ident, slot, event, note FROM jhsaa_coach_event"
            " WHERE world_id=? AND gender=? ORDER BY rowid",
            (world_id, gender)).fetchall()
        seats_ = conn.execute(
            "SELECT coach_id, ident, slot, since, jv_head FROM jhsaa_coach_seat"
            " WHERE world_id=? AND gender=?", (world_id, gender)).fetchall()
        awards = conn.execute(
            "SELECT year, level, grp, district, rank, school, ident, coach_id,"
            " coach_name, score, detail FROM jhsaa_coach_award"
            " WHERE world_id=? AND gender=? ORDER BY year, level, grp, district, rank",
            (world_id, gender)).fetchall()
        ids = ({r[3] for r in hist} | {r[1] for r in events} | {r[0] for r in seats_}
               | {r[7] for r in awards})
        coaches = _load_coaches(conn, world_id, sorted(i for i in ids if i))
    finally:
        conn.close()

    def season(y):
        return BASE_YEAR + int(y) + 1

    def pid(ident):
        return key_by_ident.get(ident, "")

    seat_of = {r[0]: r for r in seats_}
    coach_rows = []
    for cid, c in sorted(coaches.items()):
        s = seat_of.get(cid)
        status = (("head" if s[2] == "head" else "assistant") if s
                  else "retired" if c.retired else "free_agent")
        row = {"coach_id": cid, "name": c.name, "status": status,
               "program_ident": s[1] if s else "", "program_id": pid(s[1]) if s else "",
               "school": names.get(s[1], s[1]) if s else "",
               "slot": s[2] if s else "", "jv_head": int(bool(s[4])) if s else "",
               "seat_since": s[3] if s else "", "birth_year": c.birth_year,
               "hometown": c.hometown, "origin": c.origin,
               "alma_ident": c.alma, "alma": names.get(c.alma, c.alma) if c.alma else "",
               "player_pid": c.player_pid, "created": c.created,
               "retired": c.retired or "", "overall": c.overall, "tier": c.tier,
               "profile": c.profile, "pairing": c.pairing,
               "temperament": c.temperament}
        row.update({f"grade_{a}": c.grade(a) for a in GRADES})
        # THE TEACHING PORTFOLIO (owner spec 2026-10, `teaching_portfolio`):
        # which attribute categories this coach teaches and at what intensity —
        # one column per coached category (0 = not in the portfolio) plus the
        # compact string. Deterministic on coach_id + profile, so the export
        # states exactly what the season rung used.
        port = teaching_portfolio(cid, c.profile)
        row.update({f"teach_{k}": port.get(k, 0) for k in COACHED})
        row["portfolio"] = ";".join(f"{k}:{v}" for k, v in sorted(port.items()))
        # The governing teaching quality per category (`jhsaa_develop.d_of` of
        # the governing quantile): 0 means this coach is under the teaching
        # floor there whatever the portfolio says.
        q = {g: c.grades.get(g, 0.5) for g in GRADES}
        row.update({f"d_{k}": round(d_of(governing_q(q, k)), 4) for k in COACHED})
        coach_rows.append(row)

    def bond_of(eff):
        # Read the archived reputation; do not infer it from today's coach grades.
        if not eff:
            return {}
        try:
            return json.loads(eff)
        except (ValueError, TypeError):
            return {}

    def bond_columns(eff, is_head):
        """Decode the archived head effect ONCE; old/assistant rows stay blank."""
        names = ("bond", "bond_score", "bond_age", "bond_tenure",
                 "bond_annuity_active", "bond_development_coach",
                 "bond_veteran_protected", "bond_latest_annuity_bonus",
                 "bond_recent_years_json")
        if not is_head or not eff:
            return {k: "" for k in names}
        d = bond_of(eff)
        detail = d.get("bond_detail") or {}
        return {"bond": d.get("bond", ""),
                "bond_score": detail.get("score", ""),
                "bond_age": detail.get("age", ""),
                "bond_tenure": detail.get("tenure", ""),
                "bond_annuity_active": detail.get("annuity_active", ""),
                "bond_development_coach": detail.get("development_coach", ""),
                "bond_veteran_protected": detail.get("veteran_protected", ""),
                "bond_latest_annuity_bonus": detail.get("latest_annuity_bonus", ""),
                "bond_recent_years_json": (json.dumps(detail.get("recent", []),
                                                     separators=(",", ":"))
                                           if detail else "")}

    season_rows = [{
        "season_year": season(y), "world_year": y, "coach_id": cid,
        "coach_name": coaches[cid].name if cid in coaches else "",
        "program_ident": ident, "program_id": pid(ident), "school": school,
        "slot": slot, "classification": cls, "championship_group": grp,
        "wins": w or 0, "losses": l or 0, "ties": t or 0, "staff_effects_json": eff or "",
        **bond_columns(eff, slot == "head")}
        for y, ident, slot, cid, school, cls, grp, w, l, t, eff in hist]

    event_rows = [{
        "season_year": y, "coach_id": cid,
        "coach_name": coaches[cid].name if cid in coaches else "",
        "program_ident": ident or "", "program_id": pid(ident) if ident else "",
        "school": names.get(ident, ident) if ident else "", "slot": slot or "",
        "event": ev, "note": note or ""}
        for y, cid, ident, slot, ev, note in events]

    comp_keys = ("over", "achieve", "improve", "quality", "post", "z", "repeat",
                 "state_value", "expected", "place", "drecord", "record")
    award_rows = []
    for y, level, grp, dist, rank, school, ident, cid, cname, score, detail in awards:
        d = json.loads(detail or "{}")
        award_rows.append({
            "season_year": season(y), "world_year": y, "level": level,
            "championship_group": grp, "district": dist or "", "rank": rank,
            "winner": int(rank == 1), "coach_id": cid, "coach_name": cname,
            "program_ident": ident or "", "program_id": pid(ident) if ident else "",
            "school": school, "score": score,
            **{k: ("" if d.get(k) is None else d.get(k)) for k in comp_keys}})

    titles = {t["coach_id"]: t["count"] for t in coach_state_titles(world_id, gender, 1)}
    coy = {}
    for r in award_rows:
        if r["winner"]:
            k = coy.setdefault(r["coach_id"], {"state": 0, "district": 0})
            k[r["level"]] += 1
    record_rows = [{
        "coach_id": r["coach_id"], "name": r["name"], "retired": int(r["retired"]),
        "head_seasons": r["seasons"], "wins": r["w"], "losses": r["l"], "ties": r["t"],
        "pct": "" if r["pct"] is None else round(r["pct"], 4),
        "first_season": r["first"], "last_season": r["last"],
        "programs": " / ".join(r["schools"]),
        "state_titles": titles.get(r["coach_id"], 0),
        "coy_state": coy.get(r["coach_id"], {}).get("state", 0),
        "coy_district": coy.get(r["coach_id"], {}).get("district", 0)}
        for r in coach_win_leaders(world_id, gender, limit=1_000_000)]
    return {"jhsaa_coaches.csv": coach_rows,
            "jhsaa_coach_seasons.csv": season_rows,
            "jhsaa_coach_events.csv": event_rows,
            "jhsaa_coach_awards.csv": award_rows,
            "jhsaa_coach_records.csv": record_rows}
