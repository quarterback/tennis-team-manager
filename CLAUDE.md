# CLAUDE.md — agent guardrails for tennis-team-manager

**NEVER mention Replit.** The owner has not used Replit since this project's earliest
days. There is no Replit integration, no Replit MCP connection is needed, and no
agent should ask about, suggest, or report on Replit authentication — ever. If a
session surfaces a Replit connector as unauthenticated, ignore it silently.

College dual-match tennis simulator. Seed-deterministic engine; D1/D2/D3/D4 ×
men/women. Most tests assert invariants/determinism, not golden values.

## ⚠️ Per-division DUAL FORMATS (owner rule 2027-07) — no more universal 6+3
Real college tennis's 6+3 exists for court/Title-IX reasons this game doesn't have.
Each division plays its own shape (`ncaa.DUAL_FORMATS`, engine `dual.DualFormat`):
**D1 10 singles + 5 doubles consolidated to ONE doubles point (11 pts, clinch 6)** ·
**D2/D3 8 + 3 with EVERY doubles line its own point (11 pts, clinch 6)** ·
**D4 10 + 3 per-line (13 pts, clinch 7)**. D1 alone keeps the consolidated doubles
point (limits doubles stacking — deliberate). The engine default (`CLASSIC`) stays
6+3/7 for bare calls (cups, tests). Read shape ONLY via `ncaa.dual_format` /
`ncaa.lineup_size` — lineup depth, roster floors, portal "would-they-start" checks,
recruit playing-time, award position weights and the lineup editors all key off it;
never write `range(6)`/`[:6]` for anything lineup-shaped. The recruiting/scholarship
ECONOMY was deliberately NOT resized (core stays `SCHOLARSHIP_SLOTS` 6): a D1's paid
core no longer covers its card, so courts 7-10 are walk-on/portal depth — dominance
dilution is the point, don't "fix" it. See `docs/AAR-division-dual-formats.md`.

---

## ⚠️ Recruiting & scholarship economy — DESIGN INVARIANTS (do NOT "fix" without reading)

These values are **intentional game-design decisions**, not bugs, and several
**deliberately diverge from real NCAA rules**. A failing test is NOT proof the code
is wrong — the test may be the stale side. Before changing any number here, read
`docs/AAR-recruiting-prestige-budget-redesign.md`,
`docs/AAR-recruiting-budget-economy.md`, and
`docs/AAR-scholarship-full-funding-rule.md`, and check `git log`.

### ‼️ The big one: a program does NOT have a flat 8 scholarships
Rosters are built by a **scholarship-BUDGET economy**, not a fixed scholarship count.
A program **has a budget** (by **conference tier**) and **spends it on recruits**, who
**cost** scholarships by star. The "8" you'll see in `scholarships.py` is a *separate,
downstream aid-DISPLAY layer* — do not mistake it for "the program's scholarships."

### 1. Recruiting budget = what a program actually has to spend (`recruit_economy._D1_TIER_BANDS`, `_D2_BAND`, `_D3D4_BAND`)
Per-program budget (scholarship equivalency), with a per-world jitter; only D1 top
tier redraws season-to-season. The D1 band is keyed on the program's **prestige
tier** (`_prestige_tier`). At baseline prestige is re-leveled to the **CONFERENCE
TIER** (`ncaa.CONF_TIER` — the master 4-tier hand-curated hierarchy:
top/major/mid/low), so conference sets the *starting* band; the within-band slot is
set by prestige.

> ⚠️ **Prestige is DYNAMIC (YoY), not static.** A program's prestige drifts each
> world rollover by how it over/under-performs its expectation (`world.
> _update_prestige_momentum`; signed per-(school,gender) momentum persisted as
> `roster_overrides kind='prestige_dyn'`, applied in `load_division`, capped ±0.20).
> So budget moves BOTH ways over seasons: a low-major that keeps overachieving funds
> up a tier; a sliding blue-blood funds down. Tests asserting a fixed prestige must
> clear the momentum store. See `docs/AAR-dynamic-prestige-momentum.md`.

| Tier | Budget band |
|---|---|
| D1 Blue Blood (`CONF_TIER` "top") | **16–26** (wide, redraws yearly, so blue-bloods separate) |
| D1 Major / High-major ("major") | 9–16 |
| D1 Mid-major ("mid") | 6–9 |
| D1 Low-major ("low") | 6–7 (the floor, just above D2) |
| D2 | 4–6 (elite D2, prestige ≥ 0.28, funds at 6) |
| **D4** | **3–8, IN the scholarship economy** (owner rule 2027-07 — see `docs/AAR-diii-d4-economy-and-recruit-realism.md`). D4 = the academic-first tier holding the REAL best non-D1 programs (NESCAC/UAA/SCIAC/NCAC); it funds a 3 floor / 6–8 top (`_D4_BAND`) and builds via the star-plan like D1/D2, but ADMITS only recruits above a per-program **academic gate** (`d4_academic_min`, ~SAT 960 floor → 1400 for MIT-tier). D2 still beats D4 ON AVERAGE (most D4 sit at 3–4) because D2 takes anybody and D4 can't admit all it can afford. Do NOT restore D4 to budget-0 or the old tiny prestige clamp. |
| D3 | **0**, EXCEPT a thin **1–3 "gem" allocation** for the **Top-20 D3 by prestige** (`_d3d4_funded`, now D3-only) — lets them sop up one undervalued recruit. D3 is the widest-variety, lowest-floor tier (`_TALENT["D3"]`). |

### 2. Recruit cost by star — what the budget is spent on (`recruit_economy.TIERS`)
Steep curve (deliberately): a premium core is a real investment, so only the
deepest-funded blue-bloods stack blue-chips.

| Tier | Cost (scholarships) |
|---|---|
| Blue Chip | **7** |
| 5★ | **3.5** |
| 4★ | **3** |
| 3★ | **2** |
| 2★ | **1** |
| 1★ | **free (0)** |

### 3. Tier floors gate attainment (`_TIER_FLOOR`)
A program must clear a budget floor to *attract* a tier (not just afford it):
blue-chip ≥ **16.5** (Blue Bloods only), 5★ ≥ **10.5** (Major+), 4★ ≥ **5.0**
(any funded D1 / top D2 — cascades down so 4★s always find a home), 3★ and below
anywhere. So clustering is earned: only Blue Bloods land blue-chips; Majors top out
at a 5★/4★ core; mid/low majors build 4★/3★; a low-major can attract no 5★.

### 3b. Division radar — signing-time level gates (owner rule, do NOT relax)
The in-season signing drip (`world._pick_school`) is level-gated by CURRENT ability
(`recruit_economy.program_level_floor`): a program only has recruits near its own
level on its radar, so **sub-45-STR recruits are never in a D1 program's view**
mid-cycle (they still *dream* of D1 — aspiration is untouched). The floor ramps to a
**residual (0.65), never zero**, so late-window D1s sop up only the best leftovers.
D1 chases the ceiling projection (hype — its mistakes are intended); D2 reads current
ability; D3/D4 weigh current/potential evenly (their division gate uses the even
blend). **D1 classes top the scholarship core up to `SCHOLARSHIP_SLOTS` (6) and stop**
(`world._openings`): a D1 NEVER signs a recruit into a walk-on seat — depth backfills
from the portal or runs short, and rosters thinning toward ~6–8 over seasons is the
point (portal dynamism), not a bug. Target: ~90%+ of ≤45-STR recruits land D2–D4
(measured 97%+). See `docs/AAR-recruiting-division-radar.md`.

### 4. Aid-DISPLAY caps — a SEPARATE layer (`app/scholarships.py`)
Distinct from the budget above. `economy.allocate_scholarships` spreads a per-division
cap across the recruited core as full-ride/partial *display fractions* — it does NOT
determine roster quality (the budget does). Rule `d885f31` "fully fund men to match
women": caps are D1 **8.0**, D2 **6.0**, **D4 6.0** (owner rule 2027-07 — D4 joined the
scholarship economy, funds like D2), D3 0.0, **same for men and women** (NOT real men's
4.5 equivalency). Do **not** lower men to 4.5 to satisfy an old test — that reverts the
rule. (I did exactly this once; it's the mistake this section prevents.)

### 5. Recruiting realism levers (owner rule 2027-07 — `docs/AAR-diii-d4-economy-and-recruit-realism.md`)
- **Playing time** is a recruit factor (`world.PLAY_TIME_WEIGHT` 0.35): recruits lean
  toward programs where their OVR cracks the current top 6, and away from where they'd
  be buried — KEY but BELOW prestige (the `(0.15+pres)` term still dominates). Shown on
  the recruit board as a ROSTER FIT column. Don't raise it above prestige.
- **D2 absorbs aggressively** (`_D2_REACH_BAND` 0.22): D2's division radar reaches far
  below its level so mid-tier talent doesn't leak to D3/D4. Owner-authorized relaxation
  of §3b for D2 only.
- **Warm-weather / big-city** are MARGINAL tiebreaks only (`WARM_APPEAL_WEIGHT` /
  `CITY_APPEAL_WEIGHT` 0.06); they can pull a recruit against the home-state tug.
- **Fall portal diversifies** (`_FPPlanner.best_placement`): risers go where they'd
  slot highest (most playing time), not to the top-prestige few every resolve.
- **Power Index forgives losses to strong teams** (`rating.LOSS_FORGIVE` 0.55): a loss
  to a top team barely dents APR; a loss to a weak one still stings. Wins never
  discounted.

---

## ⚠️ Roster capacity & walk-on sourcing (`ncaa.roster_cap`, `autogen_walkons`)
Rosters are NOT a flat 8. Per-division caps = funded core + walk-on depth:
**D1 12** · **D2 10** · **D3/D4 16**. Walk-on sourcing:
- **D1**: NEVER recruits walk-ons at all (owner rule 2026-07 — see §3b above): the
  class tops the 6-seat scholarship core and stops; depth backfills from the portal
  or runs short. Year-0 built rosters still carry the 8+4 shape; live worlds thin.
- **D2**: walk-ons from the recruit pool ONLY — never auto-generated. Carry "up
  to" cap; if a program doesn't sign enough, it runs fewer walk-ons.
- **D3/D4**: fill from leftover pool recruits first (`world.assign_pool_walkons` — no
  junior goes unsigned), then auto-generate only the still-empty seats
  (`refill_walkons`).
`RECRUIT_POOL = 2500`/gender is sized to roster turnover (~2,200); don't drop it back
to the old 1,000 or D1/D2 can't fill from real recruits. See
`docs/AAR-roster-expansion-walkons-recruit-pool.md`.

**Every division has a HARD FLOOR of its LINEUP CARD** (`ncaa.lineup_size` — D1/D4
ten, D2/D3 eight; enforced at the rollover in `refill_walkons` on the real persisted
roster). "D1 carries no walk-on depth" is about keeping D1 rosters SMALLER than the
rest — never a licence to drop below a playable lineup. A dual fields the division's
full singles card and the doubles pairs index into it, so a short side used to 500
the page; the engine now degrades instead of crashing (`dual._court` clamps, `_pair`
wraps, `gtt._slot` likewise) and an EMPTY side raises loudly. The recording layer
resolves who played through the SAME engine rules (`court_index`/`pair_indices`/
`slot_index`) — never its own bounds check. Never patch a short roster at
squad-build time — `ncaa.squad_and_ladder` must not invent a player (a synthesised
pid exists in no roster, no pid index and no persisted world, so honors and
championship links point at nobody; a test pins this).
See `docs/AAR-roster-floor-and-walkon-personas.md`.

## ⚠️ Injuries are the ONE non-deterministic system — by design (`app/injuries.py`)
The engine is seed-deterministic everywhere EXCEPT injuries, which roll on **real
entropy** (`random.SystemRandom`). This is a deliberate owner decision ("I never
wanted a deterministic sim… save scumming is fine, I'm the only player") — do NOT
"fix" it back to a seed. Calibration (don't casually retune): `BASE_RATE=0.025`
per-dual, durability-scaled; ~**0.5 starters hurt at any time**; **1-in-100**
season-ending; otherwise **out 1–6 duals**.
- **Wiring:** dice AND the store (`unavailable`/`recover`/`roll_new`) live in
  `injuries.py` — ONE implementation for every league. College passes the `injuries`
  table keyed `(season_id, school)`; the pros pass `gtt_injuries` keyed
  `(_inj_scope(league, year), franchise id)`. Lineup filters: `season.coach_lineup`
  for college, `gtt_seasonmode._lineup` for the pros, both so depth gets pulled up.
  NEVER store injury state on `build_roster` Prospects — they're globally cached and
  shared across saves. **The pro league had NO injuries until 2026-07**: the rules
  lived in `seasonmode`, so `gtt_seasonmode` had nothing to call and durability meant
  nothing after graduation. Don't re-fork them — add a table + keys, not a second
  implementation.
- **Medical redshirt:** a season-ending injury → `world.graduate(rosters,
  redshirts)` repeats the class with an `RS-` tag that persists to graduation
  (RS-Jr → RS-Sr → grad = 5th year). The tag is cosmetic; strip it with
  `world._base_class` anywhere you key off class year.
- **Tests:** an autouse `conftest` fixture disables injuries (determinism);
  `test_injuries.py` re-enables + seeds. See `docs/AAR-injuries.md`.

## ⚠️ Fall transfer portal — the ONLY in-season player movement (`world.fall_portal_proposals`)
After the ITA opener every universe HOLDS at a new **`fall_portal`** phase while the
world runs a cross-division reshuffle (sim proposes → user approves on `/fall-portal`
→ commit). It rescues genuinely mis-allocated talent (a D1-caliber player stuck in a
lower division) and is **deliberately curated**, not a migration:
- Risers are picked on **ability**, NOT ITA results (the opener is too few duals to
  trust). A riser must be a top-2 starter AND clear a **higher division's median
  level** (`div_level`); only the most mis-allocated move, capped at
  `FALL_PORTAL_MAX_RISERS` (**30/gender**). ~60 moves on a fresh world, not thousands
  — do NOT "fix" the cap/median bar away. A receiving program takes at most one riser
  (spread, no blue-blood funnel); displaced players cascade DOWN to fill open seats.
- A mover keeps **both stints** of the split season via a `stint` key on history
  entries (ITA at old school = stint 0, frozen at commit; regular+post at new school
  = stint 1, at year-end). `_record_world_history` idempotency is `(year, stint)`;
  the rollover **bakes** the move and clears the override (`_bake_fall_moves`).
- `fall_portal` is a HOLD only under the world driver (`advance_week` skips it);
  standalone `sm.advance` passes it straight through to `regular`. Toggle with
  `seasonmode.FALL_PORTAL_ENABLED`.
- The slate is **user-editable** (intents→resolve): the `fall_portal` table stores only
  rider INTENTS; cascades are derived by `world.resolve_fall_portal` on every view/commit
  (`_FPPlanner` — which MUST shallow-copy roster lists, since `developed_rosters` is a
  shared cache). You can redirect a rider, add one the sim missed, or drop one. An editor
  move made **while holding in `fall_portal`** is routed through the portal (gets the
  two-stint + cascade); outside the window it's a plain move. See
  `docs/AAR-fall-transfer-portal.md`.

## ⚠️ Module-global caches under the THREADED worker (do NOT re-break — cost 2 outages)
Gunicorn runs ONE `gthread` worker (to keep caches warm), so module-global `_*_cache`
dicts are read by many threads at once. Two hard rules, each learned from a site-down
`KeyError` (`docs/AAR-perf-regression-and-power-index-thread-race.md`, §2 + §2b):
1. **Never `return cache[key]` after a possible `clear()`.** A sibling thread (different
   `season_id`) or a world-advance invalidation can evict `key` between your store and your
   return → `KeyError` → 500 → health flap → "no known healthy instances." Compute into a
   **local**, publish, `return` the local; read with `.get()`, never `key in cache`+`cache[key]`.
2. **Never global-`clear()` a `(season_id, …)`-keyed cache.** A `/player`/career page loops a
   player's seasons; a global clear makes each season wipe the others → quadratic recompute
   (the 18s renders + gunicorn write timeouts). Prune per season (`sm._prune_season`).
When fixing this class, GREP THE WHOLE CLASS in one pass — §2 fixed one cache and left the
siblings "for later"; they caused §2b. `grep -rn "return _.*cache\[" app/`.
3. **Invalidation scope must match EDIT scope, and never rebuild the world on the request
   thread.** A per-team edit (a lineup pin) that calls the global `reset_all()` / `ncaa.
   reset_caches()` nukes the base roster cache and — because `build_roster` gates on a GLOBAL
   `overrides.any_overrides()` — flips ALL ~4k program builds onto the heavy override path, so
   the next full-world page rebuilds everything and starves `/api/health` (site flaps
   unhealthy). Scope invalidation to the affected entity; gate `build_roster` per-program, not
   on "any overrides exist"; prefer a LIVE read for tiny override rows (a lineup is read live
   in `season.coach_lineup`). See `docs/AAR-cache-invalidation-scope-lineup-stall.md`.
4. **A cache is invalidated by BOTH its `reset_*()` calls AND its version STAMP — scope both.**
   The §3 fix scoped the lineup `reset_*()` but missed that `world.prime()` stamps its ~170MB
   roster cache on `ov.roster_version()`, which folded in `lineup`/`doubles` pins. So a lineup
   save still bumped the stamp → the NEXT full-world page (or the background warm) re-primed the
   whole world on the request thread → same [Errno 110] write-timeout stall. Pins are display-only
   (applied live in `build_roster`/`coach_lineup`) and never change the developed roster SET, so
   `prime()`/`is_primed()` now stamp on `ov.move_version()` (move rows ONLY — editor moves + the
   portal commits, all `set_move`). `roster_version()` (move+lineup+doubles) stays for
   `scout_intel` (it projects duals, so it must honor a pin). When you narrow one invalidation
   edge, `grep -rn "roster_version\|move_version" app/` and check every stamp keyed on the same
   edited table. See `docs/AAR-cache-invalidation-scope-lineup-stall.md` (the "IT RESURFACED" §).
5. **‼️ A MEMO CACHE IS ONLY AS CHEAP AS ITS KEY — never resolve a version FINGERPRINT
   inside a loop.** `plays_up()` read `_playup_map(ov.jhsaa_playup_version())`: the map was
   memoised, but the KEY cost a SQLite connect+query+close per call, so every lookup paid
   exactly the price the cache existed to avoid. It obeyed every rule above and saved
   nothing. Inside `load_schools`'s per-row loop (×3 per call, ×2 per program via the
   unmemoised `upstarts()`) that was **39,776 queries and 6.19s to build ONE program's
   roster** — ~65M queries and ~2.8 HOURS for the JHSAA rung, which is why a world advance
   "never finished". Resolve a fingerprint ONCE at the top of an operation and thread the
   resolved map down; cache the BUILT objects, not just the raw JSON behind them.
   ‼️ The trap that hid it: `load_schools` was a pure JSON-to-objects loop with **no DB
   access at all** until play-up landed, so nothing was cached and nothing needed to be.
   **A change can alter a function's COST CLASS while leaving its signature identical** —
   every existing caller keeps calling it as if it were still free. When you add a lookup
   to satisfy a rule, you own WHERE it happens; the owner asked for "a handful of play up
   schools and that was it", not a database read in a loop over the whole association.
   ‼️ MATCH THE MACHINERY TO THE SIZE OF THE PROBLEM: the seed list is **13 schools** and
   the override table is usually empty — a handful of rows needs reading ONCE, not a
   fingerprint-keyed invalidation protocol consulted per school per pass. Diagnose by COUNTING calls
   for the smallest unit of work (one `build_roster`) and multiplying — never by trying to
   reproduce a full season. See `docs/AAR-jhsaa-playup-fingerprint-query-storm.md`.
6. **‼️ A "read-only export" is still on the request thread — it must READ, never
   RESIMULATE.** `research_export.build_jhsaa` had no season to read, so it defaulted to
   `jhsaa.run_season(...)` — replaying an entire ~600-program state championship
   (district double round robin + the full postseason recovery ladder) from scratch on
   every export click. That season is already archived at world week 0
   (`world_jhsaa`/`world_jhsaa_dual`); nothing needed resimulating. On the one-gthread
   design this isn't just a slow request — it's the ONE thread gone for minutes, so it
   reads as the whole site hanging, not just the export. Any new export/report/snapshot
   feature must read the persisted archive (or an existing cache) the way every other
   page in that section already does — never reach for the simulator "because it's
   right there and simpler." See `docs/AAR-jhsaa-research-export-resimulation-hang.md`.

7. **‼️ A WEEK ADVANCE MUST NOT RE-DERIVE WHAT IT ALREADY KNOWS (owner report 2026-12:
   "the lags are oppressive").** A four-division week was ~96% bookkeeping and the first
   advance 272 s. Three shapes caused it and each is easy to reintroduce:
   **replaying history** (`developed_rosters` re-ran weeks 0..N every advance — it now STEPS
   a private ledger; never write "rebuild from the year start" on the advance path),
   **constructing an object to read one number** (`current_overall` built a `PlayerAttributes`
   per call — it reads `player_attributes.overall_of_grades`, memoised on the 51 values), and
   **per-point work that is per-match** (the point engine resolves its player/condition
   constants once per match: `rally._serve_consts` on `MatchState.memo`, `doubles._const`).
   A new term in a point goes in those constants unless it reads live state (only clutch
   does). Never add state to `Prospect` for a cache — `prospect_to_dict` is `asdict()`.
   ‼️ To prove a speedup changes nothing, digest every table of a save before and after —
   and pin `PYTHONHASHSEED`, seed the global `random` (the de-commit pass rolls on it) and
   turn injuries off first, or two UNMODIFIED runs will not match each other.
   See `docs/AAR-week-advance-performance.md`.

## ⚠️ ONE WORLD PER SAVE — "seed" means three different things (cost a corrupted save)
A save has exactly ONE real world (`world.start_new` resets before creating; the
salt provides freshness, not the seed). "seed" is used for three DIFFERENT things:
the **base world seed** (identifies THE world), the **derived year seed**
(`year_seed = base + 1000×year`, keys per-year season rows and RNG), and per-dual
RNG seeds. They are all plain ints — nothing stops you passing the wrong one.
- **`world.prime()` / `scan_rosters()` take the BASE seed ONLY.** They call
  `get_or_create`: pass a derived seed and they silently BUILD a parallel universe
  of fake players and write a stray world row into the save (this happened —
  `scripts/cleanup_stray_worlds.py` removes the debris).
- **Cross-system consumers (GTT, cups) bind to THE world, never seed-match.**
  `gtt._active_world_seed` resolves to the OLDEST world row; leagues self-heal a
  dangling `world_seed`. Never resolve "the world" via `ORDER BY id DESC` or a
  user-typed number.
- **Don't add graceful fallbacks on world resolution.** Every layer that
  "degrades" (fallback seed, get_or_create, swallowed exception) turns a
  should-be-crash into plausible-looking wrong data — generated players have
  realistic names, so nobody notices. Fail loudly instead.
See `docs/AAR-pro-grad-transfers.md` + the world-binding commit for history.
- **‼️ NORMAL JHSAA GAMEPLAY HAS EXACTLY ONE CANONICAL LOCAL DATABASE:
  `~/.tennis-team-manager/jhsaa_lab.db`.** The launcher does not accept a path,
  does not inherit a different `TENNIS_DB_PATH`, and does not fall back. If the
  canonical file cannot be used, startup stops. Known stale DBs are announced
  but never copied, merged, deleted, migrated, or selected; a stale alternate
  plus a missing canonical file fails closed for manual recovery. Explicit
  scratch/test runs require `JHSAA_LAB_DEV_OVERRIDE=1`.
- **‼️ A JHSAA-ONLY WORLD CAN NEVER SATISFY `is_primed()` — SO THE COLD-START LOADER
  MUST NOT WAIT FOR IT.** `get_or_create_jhsaa_only` (`skip_college=True`) writes NO
  `world_roster` rows, and `is_primed()`'s `bool(_roster_cache)` term is only ever
  filled from those rows: `prime()` SUCCEEDS and leaves the cache empty, so "is the
  league warm yet?" is permanently False. `/api/ready` answered off `is_primed()`
  alone, so it returned `{"ready": false}` for the life of the process while
  `_prime_world` (a `before_request` hook) served the "Warming up the league…" loader
  on EVERY route — the page polled `/api/ready` every 1.5s forever and nothing, not
  the JHSAA hub and not a program page, ever rendered. **A spinner is
  indistinguishable from a slow warm**, which is why this reads as "the sim is
  hanging" rather than "wrong database". Both surfaces had an escape hatch and both
  keyed it on the `JHSAA_LAB_MODE` ENV FLAG when the real condition is a property of
  the WORLD — open the same file without the flag and the guard evaporates. Ask
  `world.is_jhsaa_only()` (one indexed probe, cold path only, deliberately NOT
  memoised), and serve a LOUD diagnostic naming `scripts/jhsaa_lab_server.sh` and the
  resolved path rather than spinning. `tests/test_jhsaa_only_launch.py`.
  - **A JHSAA page never waits for the COLLEGE prime either** — it reads its own
    archive and roster builders and touches no `_roster_cache`, so `_prime_world`
    returns early for the whole `/jhsaa` NAMESPACE (never a list of endpoints: there
    are dozens of program/player/history/tournament routes and a typed list quietly
    sends the next new one back through the loader). ‼️ **ORDER IS LOAD-BEARING: that
    bypass sits BELOW the JHSAA-only check.** Lifted above it, a lab save opened
    through the college route renders the high-school pages happily and you browse
    the wrong universe through the wrong door with no warning — the outcome the
    diagnostic exists to prevent. Pinned by
    `test_the_college_bypass_never_outranks_the_wrong_database_check`.
- **‼️ THE CANONICAL-PATH GUARD IS FLAG-GATED, SO IT CANNOT COVER THE LAUNCH THAT
  LOSES SAVES — an ADVISORY does.** `dbpath.resolve_db_path` only calls
  `_jhsaa_lab_path_invariant` under `JHSAA_LAB_MODE`, but opening a lab save
  "through the college route" is BY DEFINITION a launch without that flag: the guard
  is inert in exactly the situation it exists for. Enforcing the canonical path on
  every launch is NOT the fix — a plain launch onto `./tennis.db` is the ordinary,
  correct college game. So `jhsaa_lab_startup.canonical_universe_elsewhere` names the
  lab universe the process is NOT opening, on the `save[ MODE]:` boot line, loudest
  ("‼️ ABOUT TO CREATE A NEW LEAGUE") when this file has no world — the launch that
  FORKS a universe rather than merely reading one. It is advisory and must stay so:
  `mode=ro`, never creates, never selects, and every failure swallowed (a college
  boot must not die because a lab file it is not using is unreadable).
- **‼️ AN ARCHIVE ONE YEAR AHEAD OF `world.year` IS THE DESIGNED CRASH STATE, NOT
  CORRUPTION.** `advance_jhsaa_lab` commits the season's archive BEFORE moving the
  year pointer, precisely so a crash mid-simulation leaves that year REPLAYABLE (the
  next advance recomputes the same year instead of skipping a permanently
  un-simulated season). The lab preflight first demanded `max == world.year`, which
  made startup FATAL on the one outcome that ordering exists to produce: a sim that
  died mid-advance did not just lose the season, it locked the owner out of the save
  it died in. `_check_consistency` now warns and starts. Still fatal, and must stay
  so: a HOLE in the archive, and a world claiming years it never archived (the
  pointer ahead of the archive — the direction that means a season was skipped).
- **‼️ A JHSAA LAB WORLD IS ITS OWN DATABASE FILE — the launch decides which
  universe you are in (owner incident 2026-09: the owner designed the split and
  still lost an evening to it).** The lab launcher (`scripts/jhsaa_lab_server.sh`)
  binds `TENNIS_DB_PATH` to that canonical file and sets `JHSAA_LAB_MODE`; a plain
  launch reads `./tennis.db` and will CREATE a fresh league there if none exists.
  Opening a lab save "through the college route" therefore shows a brand-new
  world ("my 2073 save says 2027") while the real universe sits untouched in the
  lab's file — nothing is lost, the wrong door was used. `create_app` announces
  `save[ MODE]: <path> — world year N` at every boot; read that line FIRST when
  a save looks wrong, before any drift/corruption theory.
  ‼️ **AND IT NAMES THE SEASON THE WORLD ACTUALLY PLAYS.** It printed
  `2026 + year` for every world, but a JHSAA season is `jhsaa_season_year`
  (`BASE_YEAR + year + 1` — the season's seniors ARE that recruiting class), so
  a lab save at world year 49 announced "season 2075" while its archive, its
  pages and its research export all said 2076. **An off-by-one in the line this
  section tells you to read FIRST is worse than one anywhere else**: the
  instrument for "am I in the right universe?" became evidence of a discrepancy
  that does not exist, and it points at the one hypothesis — a forked
  universe — that costs an evening to rule out. It forks on
  `world.is_jhsaa_only()` (boot only, one indexed probe) rather than replacing
  the college formula: a college world's own JHSAA rung legitimately runs a
  year ahead of its season, so naming that year there would move the error
  rather than fix it. Pinned both ways by
  `test_the_boot_line_names_the_season_the_world_actually_plays` and
  `test_the_boot_line_keeps_the_college_year_on_a_college_save`. Related fix, same
  episode: `dbpath.resolve_db_path` decides ONCE per process, with race-safe
  probes, and never abandons an existing save file for a fallback (see
  `docs/AAR-dbpath-probe-race-and-roster-drift-diagnostic.md`).

## ⚠️ ONE WORLD, ONE CLOCK, ONE BUTTON — `/world/advance` is the only advance surface
Every active division×gender universe advances TOGETHER under `world.advance_week`
(which also runs the cross-division slate, the recruiting drip, and `prime()`), and
**`POST /world/advance` is the ONLY route allowed to call it** — enforced by
`tests/test_universe_sync.py`. Never add a second advance button/route, however
scoped: the Season Hub used to carry its own "Advance week →" twenty pixels from the
header's, calling `sm.advance(sid)` on just the universe on screen. Saves forked into
universes at DIFFERENT weeks — D1 men 25 duals deep with a full conference slate, D1
women 15 deep with conference play barely started, both stamped "Week 10". Nothing
errors and every number is honest *for its own universe*; that's what makes it hard
to spot, and two identical-looking buttons meant it happened constantly. It also
skips the fall portal (`sm.advance` passes a `fall_portal` season straight through —
that pass-through is standalone-only). `sm.advance` direct is fine ONLY with no world
(standalone season, tests, calibration scripts).
Detect with `world.universes_in_sync()`; repair with `world.resync_universes()` /
`scripts/resync_universes.py --fix` (steps laggards up to the leader; the world week
is NOT touched). See `docs/AAR-universe-desync-season-hub-advance.md`.

> Related and NOT a bug: **conference play doesn't start until schedule week 4–5.**
> Non-conference is front-loaded (`place()` gates a team's conference duals behind its
> OWN last non-conf week), and D1 carries 6 ITA lead weeks on top, so an early-season
> board legitimately shows big overall records next to 0-0/2-1 conference records.

## ⚠️ The offseason is a LADDER — one advance step per event, never a bundle
`awards → Davis/BJK cups → year rollover → pro-league offseason → preseason`. Each is
one `/world/advance` click. The cups and the GTT off-season used to be interior lines
of `_finalize_year` (nine things behind one button), so neither could be seen or run
on its own — the owner stopped trusting the pro league because they couldn't tell
whether it had touched the college world (it never does: `run_pro_offseason` only
READS `world_graduates`). Do NOT fold a new world-changing event back into
`_finalize_year`; add a rung to the ladder in `advance_week`, marked by state that
already exists (the rows it writes — `world_cups` rows are the cups' done-marker)
rather than a new flag.
- **Cups run BEFORE the rollover** so seniors play their last cup — that ordering is
  the requirement, previously bought by sitting above `_save_graduates`.
- **Cup pool = `world.cup_rosters(w)`** — active universes developed to now + dormant
  universes as persisted in `world_roster`. NEVER `scan_rosters` (it re-derives
  dormant divisions from the generator). `state.get_world_cup` is archive-only; a
  second live-computed view drew from a different pool than the archive, so the cup
  you previewed could crown a different nation than the one that stamped honors.
- Cups are a COLLEGE event (owner rule 2026-07): current rosters, all divisions,
  pre-graduation. The pro league is the graduates-only side. Don't merge them.
See `docs/AAR-offseason-visible-steps-cups-and-pros.md`.

## ⚠️ JEFFERSON — a fictional US state (`JF`), imported from `prep-network`
Jefferson is an alternate-history West Coast state (~17.6M) whose 20 counties stand on
real southern-Oregon / northern-California / northern-Nevada / western-Idaho ground. It
is the **55th** entry in `juniors.US_STATES` — that list is NOT 50 states, it already
carries DC and Puerto Rico / USVI / Guam as first-class entries (and `scout_intel.
US_REGIONS` maps 58 codes, adding AS/MP/BC). Jefferson is an ORDINARY state here: `("Jefferson","JF")` in `juniors.US_STATES`, `STATE_REGION
["JF"]="W"`, `scout_intel.US_REGIONS["JF"]="Pacific"`. Its recruits are **generated
here** — prep-network supplies INSTITUTIONS only; never import that repo's players.
Traps:
- **The `us_states["JF"]` city pool is UNCAPPED (owner rule 2027-08) — but its SHARE of
  the western pool is still the thing that bites.** It feeds `roll_us_hometown` (flat
  choice, so its population repeats are the weighting) AND `ncaa.towns_in_region("W")`
  (dedupes, so only the DISTINCT count counts) — the pool every western program draws
  local base-roster players from at `LOCAL_REGION_TARGET` 0.70. Against the ORIGINAL
  ~150-city hand-curated west, all 272 cities made Jefferson **64%** of that pool
  (every CA/OR/WA roster filled with Jefferson kids, NOTHING ERRORED), which is why a
  46-city cap existed. The 2027-08 hometown rebuild (`scripts/build_hometowns.py`)
  took the west to ~729 real cities, so the full 272 is ~27% vs a ~23% population
  share — accepted. `scripts/import_jefferson.py` reports the share and warns past
  **35%**: if the western pools ever shrink, a cap must come back.
- **`US_JUNIOR_TENNIS_ORIGIN_WEIGHTS` no longer sums to 1.0** (~1.134) — deliberate, they
  are relative and `rng.choices` renormalizes. JF 0.1400, with OR/NV/ID/CA shaved by the
  county share Jefferson takes. Measured: **JF 188** · CA 186 · FL 166 · TX 113 · NY 82.
  One class is noisy enough to reorder the top two — average several before retuning.
- **Jefferson DEVELOPS; its kids LEAVE, and that is the point.** Jefferson produces
  talent at a top-tier rate (the origin weight above, ~188 a class, second only to CA)
  and most of it goes elsewhere to play — exactly as it does for California, Texas and
  Florida. "A good tennis state" has never meant "a state that keeps its own kids", and
  a big in-state D1 footprint is NOT how the state's quality is expressed. Jefferson has
  **four D1 programs**, all in existing leagues: the flagship (University of Jefferson)
  in the Pac-16, **Jefferson State in the WAC**, **Southern Jefferson in the Big West**,
  **Jefferson A&M in CUSA**. The **Jefferson Valley Conference is D2** (8 programs,
  including Galena) — do not put it back in D1. Jefferson's GEOGRAPHY is otherwise
  ordinary: it is region "W" and gets no special pull table. Out-of-region signees are
  fine and expected; the regional preference is soft realism, not a gate.
- **JF is NOT in `SCHOOL_LOCAL_TERRITORY`** (it has a real `STATE_REGION`, so the normal
  geo tug already applies; adding it stacks `LOCAL_TERRITORY_PULL` 6.0 on top), **NOT in
  `WARM_STATES`** (it's the PNW), and **NOT in `cities._STATE_HEAT`** (its list is already
  population-repeated; heat would multiply an existing weighting).
- **‼️ A FLAGSHIP IS NEVER SUBSUMED (owner rule 2027-08).** Galena University was once
  written as a rename of **Nevada** — Galena County IS Washoe County, so absorbing UNR
  looked tidy. It was WRONG and was reverted; do not redo it. Jefferson may take the
  ground and the regional publics, but a real flagship keeps existing. Galena is net-new,
  badge-marked, and sits BESIDE Nevada in the MW.
- 39 colleges across D1–D4 (~2.2/million, matching CA), but only FOUR in D1 — a
  17.6M state with a dozen D1 programs broke immersion. Several were ABSORBED — real
  programs standing on Jefferson ground, RENAMED so each keeps its own logo (Oregon Tech→
  Cascade Polytechnic, Southern Oregon→Siskiyou, Cal Poly Humboldt→Humboldt Polytechnic,
  Chico State→Bidwell State, College of Idaho→College of Jefferson). Only **three** Golden
  State campuses relocated (D3 CA 20→17, not 20→11 — the GSAA exists to fill a D3
  California hole). Dean (WY), Elms (NV), Lasell (AK), Talladega (VI), Judson (NV) and
  Voorhees (GU) were left in place because they are what keeps those states on the D3
  map — worth a look before moving one. Fontbonne (WY) and Carroll (MT) were taken by
  owner decision; Montana now has NO D4 program.
- **The flagship is in the Pac-16 (`top`, 16–33.5 budget) and Colorado State moved out to
  the MW** to keep it at 16 — a correction, not a demotion, since that is where CSU plays
  in real life. Galena is **D2** (in the JVC); Jefferson A&M took the D1 seat, in CUSA. Chosen over renaming Pac-16→Pac-18, whose abbr is a key in `CONF_PRESTIGE`,
  `CONF_TIER`, `state.py::_P5` and `polls.py::_POWER_CONFS`. Gonzaga is in the **Pac-16**,
  not the WCC — check the data before reasoning about it.
- **‼️ TODO (owner approved, DEFERRED): push the school-name cleanup INTO prep-network.**
  The tennis association renamed 62 confusingly-similar schools and handed 9 magnets'
  seats to their city flagships (`import_jhsaa.RENAMES` / `SUBSTITUTIONS` are the
  authoritative list; `docs/JHSAA-name-cleanup-2027.md` is generated from them). The
  owner wants prep-network brought in line but **explicitly did not want it done
  immediately** — do it when asked, never on your own initiative. It is already
  automated and verified end-to-end on a copy: `python3 scripts/rename_prep_network.py
  --dry-run`, then without the flag. Scope: ~59k occurrences in ~6.3k files PLUS ~5.7k
  contest FILENAME slugs, so it changes public URLs — that is why it is a separate
  explicit step and not part of the import. The script preflights its own safety
  invariants and is idempotent. Only the 62 RENAMES rewrite source records; the 9
  substituted magnets keep their identity in prep-network and merely stop sponsoring
  tennis, so they must NOT be renamed there.

## ⚠️ THE JHSAA SIM IS SEPARATE FROM THE COLLEGE GAME (owner rule 2026-11, `worldconfig.jhsaa_sim`)
"Jefferson can stay a state, its high schools real, but the JHSAA sim should just be
separate from the college game." Measured on a fresh save before the rule: the week-0
JHSAA rung took **~18 minutes on the request thread** (varsity 5.8, JV 5.6, roster
builds ~2, individuals 1.7, next-season portal prep 1.4, mixed 1.0), and the next click
**replayed the whole season a second time** — `prime_recruit_classes` builds each
gender's board in a SPAWNED worker, whose `run_season` memo is empty, so
`jhsaa.apply_to_class` re-simulated ~7.6 minutes a gender to name ~200 of 2,500
recruits, and did it again at every boot warm. ~26 minutes from first click to first
college dual; the owner never reached the college game.
- **`worldconfig.jhsaa_sim()` is OFF unless a save turns it on** (World hub pill,
  `POST /world/jhsaa-sim`). Off IS the college game: `advance_week` has no JHSAA rung
  and consults neither JHSAA hold (reclassification, rising-freshman portal), the
  advance button never advertises one, and the boot warm builds no JHSAA census for a
  save with no archived season.
- **Off, Jefferson is an ordinary state with real schools** (`jhsaa.assign_real_schools`,
  picked in `world.recruit_class`): recruits keep the name, ability and pid the
  national class generated; only `high_school` (a program sponsoring that gender
  TODAY, in-state, drawn by enrollment) and, when their town has no program,
  `hometown` move. Own rng stream; `p.jhsaa` stays empty — no record, because no
  season was played. Both boards build in ~1.5 s with zero `run_season` calls.
  ‼️ It does NOT use `high_schools.json["JF"]`: that list is a pre-rename snapshot
  (122 of its 502 names are current programs). And do NOT "fix" that file to match —
  `generate_prospect` draws from it on the caller's rng (`rng.choice` consumes a
  length-dependent number of words), so resizing the list can shift every later roll
  on that stream, and JHSAA players are regenerated from seed on every build.
- **On is the combined world** (a lab save with college attached) and is otherwise
  unchanged — with one condition added: `apply_to_class` is reached only for a class
  whose season the save has ARCHIVED (`world._jhsaa_archived_for`). It gets its
  seniors by replaying the season, so asked earlier it simulated one the save never
  archives, on whatever thread opened the board. The rung evicts that year's cached
  classes (`_forget_recruit_classes`, per key) so the board picks the seniors up.
  ‼️ The replay itself is STILL THERE on this path — the fix is to persist the
  graduating class at the rung and have the board READ it (rule 6 above), not built.
- **The JHSAA lab never reads the switch** — it advances through
  `advance_jhsaa_lab` → `run_jhsaa` directly.
- **‼️ THE ALUMNI TRACKER (`app/jhsaa_college.py`, owner rule 2026-11) is how a lab
  save follows its graduates** — "as a finished product rather than real time
  seasons". College on autopilot was MEASURED and rejected: one hands-off college
  year cost 10.0 minutes with only D1 active and ~25 with every division, on top of
  the 18-minute season. So the tracker simulates NOTHING: at the rung, each gender's
  best `CLASS_SIZE` (200) seniors get a real program (`ncaa.load_division`,
  institutions only) and a finished four-year line, **written once**
  (`world_jhsaa_college`, keyed on the pid) and only read after — a retune reaches
  classes not yet graduated. Written only for `is_jhsaa_only` worlds. A class from
  before the tracker is filled in from `jhsaa_alumni` (every senior, with exit
  rating) on first read — one class, milliseconds, never a roster rebuild. It asks
  `ncaa.us_only_program` like every placement pipeline. **Nothing reads these
  rows** — no rating, ladder, award or board. Surfaces: `/jhsaa/alumni` (History
  rail; the scope bar's season IS the class), the player page's College panel,
  `jhsaa_college.csv`. `tests/test_jhsaa_college.py`;
  `docs/AAR-jhsaa-sim-separation-and-alumni-tracker.md`.
- **‼️ CAREER MODEL 2 IS ON (owner spec 2026-11, switched on by the owner
  2026-11: "turn on the new model, i don't care about past classes";
  `app/jhsaa_college_v2.py`, `docs/AAR-jhsaa-alumni-career-model-2.md`).**
  `jhsaa_college.ACTIVE_MODEL` is 2: every class with no rows yet is written with
  it. Model 1's code stays because classes it wrote are still read. Measure a
  retune with `scripts/jhsaa_college_validate.py` (→
  `docs/reports/REPORT-jhsaa-alumni-career-model-2-validation.md`) before it
  ships: a career is written once, so a class carries its rates for good.
  ‼️ **EXISTING CAREERS ARE NEVER REGENERATED** — `_ensure_class` leaves any class
  that has a row, whatever model wrote it; the earlier claim in this file that
  "nothing reads these rows" was about game logic, and the pages and the export DO
  read them. A historical rewrite is a separate, explicitly authorised migration.
  Model 1 flattened careers at the PLACEMENT (`fit = standing - strength`, with
  placement setting the two equal), so fix placement before adding events. Model 2:
  level from the exit rating read against the five prior classes and mapped onto
  the college recruit distribution; a destination CHOSEN among programs that would
  recruit the player (no division quota; D4 academic gate and service academies are
  hard gates); a depth chart per program-season seeded independently of the player
  (`Context.seats`); a season-by-season career with singles and doubles separate,
  injuries, transfers, stopping, leaving. The rung captures a graduation SNAPSHOT
  (`world_jhsaa_grad_snapshot`) under either model. ‼️ Three traps the measurement
  found: compare players and programs on ONE scale (`compress_talent` squashes
  both; raw program means against compressed recruits signed ZERO D1 players); the
  high-school ceiling gap is a RANKING, not a quantity (top seniors sit near their
  ceiling, so read literally every recruit looked finished); playing time must
  SATURATE or everybody picks the weakest team (100+ All-Americans a class).
  ‼️ Two more, found when D1 All-American measured ZERO in ~440 careers: (1)
  headroom must be ranked AMONG SENIORS OF SIMILAR RATING (`HEADROOM_WINDOW`) —
  ranked across the whole class the best seniors, who sit nearest their
  high-school ceiling, all landed at the bottom and became the slowest developers
  in college; (2) a record bar has to be one the FIELD ITSELF clears — in D1 the
  20 players who define the All-American line win a measured median 57-59% at
  their position (the top is squashed against the cap and plays itself), and the
  bar asked for .65 least / .68 par (`NATIONAL_RECORD`).
  `tests/test_jhsaa_college_v2.py`.
  ‼️ **AN OPPORTUNITY TRANSFER HAS TO BUY A BIGGER ROLE (owner spec 2026-11,
  `jhsaa_college_v2.OPPORTUNITY` / `meaningful` / `project_role`).** Making the
  destination's lineup is not enough: the projected role there is compared with
  the projected role if they STAYED, both off next season's real depth chart
  (`_standing` — the ONE reading the season is also played from), and `choose`
  only considers programs that pass (`accept=`). Reserve → a clear singles place
  and 12 more matches; doubles-only → that or the No. 1 pair; lower-lineup
  starter (`LOW_LINEUP_TRANSFER`) → a top-three position. Nothing grants a role:
  it falls out of the player's level against the receiving ladder. No program
  passes → they stay. UP moves are separate and accept a smaller role when the
  division rises. Every transfer carries `before` / `stay` / `projected` /
  `played` / `change` / `improved`. The four regression tests in the spec were
  NOT written (owner: no more tests).
  ‼️ **THE ALUMNI PAGES ARE PAGED LISTS RUN IN SQL (owner, 2026-11: "pagination
  instead of a 200 sort list").** `/jhsaa/alumni` has four views — the scope-bar
  season's class, all classes, by college, by high school (how real trackers
  organise it) — 25 careers a page (`state.ALUMNI_PER_PAGE`), with search, a
  division filter, a career filter and sortable headings, all query args
  (`jh_here` changes one and resets `page`). A program page has a **College** tab
  and the player page a College panel; all three share
  `templates/_jhsaa_alumni.html`. **A transfer is ONE career naming EVERY
  college** and is on each college's list: `world_jhsaa_college_stint` holds one
  row per college a career passed through, and the career table carries summary
  columns (`_SUMMARY_COLS`). Both are DERIVED from `data` by
  `jhsaa_college.summarise_pending` (versioned on `SUMMARY_VERSION`, rebuilt on
  read, never edited) — every filter, sort and count reads them and only the page
  on screen is parsed. Never write a list that loads `class_rows`/`all_rows` and
  filters in Python: a career is a few KB of JSON and the all-classes view grows
  by two classes a season. Only the Class view fills in an unwritten class; the
  other three show what is written. Season-by-season lines are a hidden row under
  each career. The division filter and counts mean "played in it at any point".
  ‼️ Measured in a browser against an accessibility checklist and kept there:
  notes use `--text-muted`/`--text-secondary` (`--text-faint` is 3.7-3.9:1 on
  these rows, under the 4.5:1 floor — do not use it for text that carries
  information); the expand button is 28px (44px on `pointer: coarse`); the sorted
  heading carries `aria-sort`; every control has a focus ring. Below 720px a
  career is a stacked block with labelled numbers (`data-l`) and the sort is a
  menu. ‼️ The season lines are a table INSIDE the career table: phone rules for
  the outer one must be direct-child selectors (`table.jh-alum > tbody > tr`), or
  they restyle the nested rows into unlabelled fragments.
  ‼️ **OWNER DECISIONS ON ITS HONOURS AND ENDINGS (2026-11) — do not "even out":**
  **ALL-CONFERENCE COMES FIRST AT EVERY LEVEL** — a player is only considered for
  All-American in a season they made All-Conference in the same discipline; it is a
  GATE in `play_season` (the two lines come from different fields, so two
  thresholds alone let a player clear the national line and miss their own). D1
  All-Conference is deeper and reaches No. 4 singles / the No. 2 pair
  (`ALL_CONFERENCE`; it measured zero in ~450 D1 careers before) while the D1
  All-American LIST is unchanged (20 singles, 10 doubles teams, top two
  positions); D2/D3/D4 keep their All-Conference depth and name a deeper
  All-American list (`ALL_AMERICAN`). **D1 All-American must not be 0%** (owner,
  2026-11: "0% makes no sense") — it measures about 0.9 careers a class (girls)
  and 0.6 (boys). Nothing gender-specific is tuned: the men's and women's talent
  tables differ and the signing rates follow from them (21% and 19% of careers
  start in D1 since the headroom fix; it was 18% and 8%). The attrition
  probabilities are approved as measured; the four endings are kept APART on
  `departure` (left_team · left_college · injury_ended · turned_pro, each with a
  cause) and a transfer is a move, never a departure.
- **‼️ ANY SCRIPT THAT CALLS INTO THE APP NEEDS `if __name__ == "__main__":`.** The
  pools use a SPAWN context, so a worker re-imports the launching script; unguarded,
  every worker re-runs the whole script against the same database (duplicate
  seasons, "database is locked", then a malformed file — it happened to the timing
  driver for this very change).
- Everything below this section describes the association itself and the combined
  world; "its graduating seniors ARE Jefferson's entries on the college recruit board"
  is true only with the switch on. `tests/test_jhsaa_sim_switch.py`.

## ⚠️ THE JHSAA — Jefferson's high-school season is SIMULATED and VISIBLE (`app/jhsaa.py`)
Owner rule 2027-08, and it REVERSED an earlier "keep the HS season invisible" decision:
Jefferson's ~335 girls'/~292 boys' programs play a full season **in this engine**, browsable
at `/jhsaa`, and its graduating seniors ARE Jefferson's entries on the college recruit board.
`prep-network` supplied the INSTITUTIONS only (`scripts/import_jhsaa.py`); no player ever
comes from that repo. Design: `docs/DESIGN-jhsaa-high-school-season.md`; lessons:
`docs/AAR-jhsaa-high-school-season.md`.
- **Two format axes, both explicit.** SHAPE (`jhsaa.dual_format`): regular **5S/2D**,
  state tournament **1S/4D**, early non-district **3S/4D** (see below) — all odd, so a
  dual can never tie, and there is no tie-breaking logic anywhere. SCORING
  (`jhsaa.MATCH_FORMAT` = `PRESETS["high_school"]`): **all high-school tennis is no-ad,
  and DOUBLES is a full best-of-3, not the college 8-game pro set.** `simulate_dual`
  defaults to the college presets, so both `singles_fmt` and `doubles_fmt` must be
  passed — miss `doubles_fmt` and lines silently score `5-8`. Every match plays to
  completion; there is no clinch in high school.
- **‼️ THE EARLY NON-DISTRICT WINDOW PLAYS 3S/4D, not 5S/2D (owner rule 2027-08,
  `jhsaa.EARLY_FORMAT_PHASE = "early"`).** A JHSAA roster carries 12 players but the
  league card only gives nine of them a real match; this association had no JV system
  to develop the rest (it does now — see the JV § below, which does NOT supersede this
  window), so the FIRST non-district window (played in `play_regular_season`
  BEFORE any district round — `NONDISTRICT_MIN/MAX` × `EARLY_SHARE` already lands most
  programs at 1-3 duals here) plays 3 singles / 4 doubles instead, putting roster spots
  #10-11 on court. **Scoped to that one block only**: the mid-season non-district window
  and the late tune-up are both scheduled AFTER district play starts and stay
  `phase="regular"`; district duals are always `phase="regular"`; the mid-season Match
  SHOWCASES and the whole postseason stay 1S/4D, untouched. All seven courts are real,
  TOSS-rated results on the existing `FLIGHT_WEIGHTS` table (D4's 0.10 weight keeps the
  extra developmental court from moving TOSS much). Displays as an ordinary INVITE tag
  with a "3S/4D" `d.round` chip, the same slot a showcase names its event in.
  `_lineup`'s doubles-forward philosophy overlay (`_arrange_regular`) is built for the
  5S/2D card's nine fixed positions and does not apply here — the early card's top
  three land on S1-S3 and the next eight on D1-D4 in plain ladder order by
  construction, which is the whole point (no overlay to bench #10-11 behind).
  `district_oowp`'s opponent filter reads by EXCLUSION (not `phase == "regular"`) for
  exactly this reason — an inclusion filter silently drops a new phase's opponents from
  OOWP. The format-profile metrics below deliberately EXCLUDE this phase from their
  "regular" sample — it is a third shape, not noise to average into the 5S/2D baseline.
  See `docs/AAR-jhsaa-early-nondistrict-3s4d.md`.
- **SCHEDULE (owner rule 2027-08, CAPPED 2026-08): district double round-robin UNDER
  `jhsaa.DISTRICT_DUAL_CAP` (18) + 4-8 non-district.** A league of ≤10 teams plays the
  full home-and-away double; a bigger one plays pass 1 COMPLETE (everyone meets
  everyone — that is what a league season is) plus only the first rounds of the
  mirrored pass 2 until the cap — an unbalanced second leg, 16-18 district duals,
  never more (owner: "double round robins are bad when leagues are more than 10
  teams"). This REVERSED the earlier "never cut the second league leg" rule. The
  mid-season split point is `district_pass1_rounds`, NEVER `len(rounds)//2` — on a
  capped league the list is asymmetric and a halfway split breaks pass 1 mid-stride.
  Which opponents rematch varies by season (truncation runs on the seasonally-rotated
  pass-2 order). To shorten seasons further, lower the cap or shrink `MAX_DISTRICT`
  in `scripts/import_jhsaa.py`.
  `NONDISTRICT_MIN/MAX` is an ALLOWANCE ON TOP, not a season total. Non-district
  opponents are drawn on **geography** (same county → area → anywhere), then **talent**
  (nearest strength off this year's roster, so weak teams aren't fed to teams that beat
  them, and pairings re-form yearly), gated to the **same classification or one apart** —
  so non-district pairing runs over the WHOLE gender at once, and awards/state selection
  come after.
- **‼️ CROSS-TOWN RIVALRIES ARE ANNUAL FIXTURES, NOT PREFERENCES (owner rule 2026-09,
  `jhsaa.rival_map` / `_rivalry_pairs`).** The matcher above is a weighted lottery over a
  `SHORTLIST` of six, which is right for the average card and wrong for a rivalry:
  measured over a full girls' season, **36 of 263 codified fixtures were played (14%)**.
  Port Meridian's NINE programs sit in six leagues from 9A to 3A, so the league season
  can never pair them and the draw rarely did ("none of the cherry hill schools or port
  meridian schools play each other much/enough"). Now **263 of 263**, and programs
  finishing outside the non-district allowance fell from **44 to 15 of 912** — a
  guaranteed pairing is one the matcher cannot fail to make.
  - **The town is the CITY** (a metro's core-city and locality programs are one pool;
    sharing a locality is a priority, not a gate — split by locality, most of Port
    Meridian goes unpaired since none of them carries one). Priority: a shared campus
    stem (Cherry Hill East/North/South), then locality, then nearest class, then names.
  - **`RIVALS_PER_PROGRAM` (2)** accepted greedily, which is what stops Port Veles's 41
    programs becoming an 820-dual round robin — and happens to give a three-campus town
    its exact round robin. **`RIVAL_MAX_GAP` (3)** relaxes the ±1 gate without removing
    it: ‼️ **the cap alone left a big town's STRAGGLERS to each other** (Valderra's 9A
    drew the 1A across an 18-school city — the two nobody closer had room for, which is
    a remainder, not a rivalry). A program with nothing in range has no town rival.
  - **They are a FIXTURE, not an allowance**: ordinary `phase="regular"` non-district
    duals counting to the record, TOSS and the `spent` fold — so a rivalry does **not**
    lengthen anybody's card. Venue alternates on the year (`play_dual`'s first argument
    is the host and `home_court` is a real lift). `RIVALRIES_ENABLED` is the kill
    switch and first diagnostic.
  - **‼️ RESERVED BEFORE THE FIRST DRAW, PLAYED IN THE MID-SEASON WINDOW.** The two
    steps are split because the early matcher is ALLOWED to pair two town rivals (one
    inside its ±1 gate is an ordinary candidate), and when it did, that random draw
    BECAME the fixture — played at the early window's 5S/2D shape instead of the
    league's, hosted by whichever side the matcher put first, so the venue could stay
    with one school two seasons running. `_rivalry_pairs` therefore marks `played` at
    the top of `play_regular_season` and hands the pairs back; they are played after
    league pass 1, ahead of that window's own draw. **A fixture the draw can pre-empt
    is a fixture only when the draw does not.**
  - **NOT ARCHIVED, and must not be.** `are_rivals` is a projection of the school list,
    so a card reads the same for seasons played before and after. The RIVALRY chip is
    the one exception to "only a bracket round earns the second chip": it is the one
    thing on that row a reader cannot infer from the row.
  - **‼️ TWO TABLES, ONE FACT.** `import_jhsaa.RIVALRIES` (classification integrity at
    import) and `jhsaa.RIVAL_OVERRIDES` (the season fixture) state the same thing for
    different mechanisms and the app cannot read `scripts/`, so the agreement is
    ASSERTED (`test_the_two_rivalry_tables_agree`). Without the override entry the
    derivation quietly breaks the named pair — Alameda is Ashbury 7A too and sorts
    first, so it takes Condotti's seat and the rivalry the whole doctrine exists to
    protect stops being played. See
    `docs/AAR-jhsaa-crosstown-rivalries-and-sibling-pairing.md`.
- **‼️ A DOUBLE ROUND ROBIN IS TWO SEPARATED PASSES, NOT A HOME-AND-HOME SERIES.** The
  order of play is the schedule — there is no clock inside a JHSAA season, so a dual's
  POSITION in `schedule` is all the calendar there is (`state._jh_dates` just lays that
  order on a spring calendar). `play_regular_season` runs, across the whole gender:
  **early non-district → district pass 1 → mid-season window → district pass 2 → late
  tune-up**. The league is generated as ROUNDS (`_rr_rounds`, circle method — every team
  plays once per round), never `for a: for b: for leg in (0,1)`, which is a correct
  double round robin and a schedule no high school has played: it put both meetings with
  every opponent on consecutive dates all season.
  - **A plain `reversed()` is NOT the mirror** — it makes the last opponent of pass 1 the
    first of pass 2, recreating the back-to-back pairing for one opponent per team while
    the other ten look perfect. `_mirror_orders` scores every rotation of both families
    (serpentine and straight mirror) by its worst pair and keeps those clearing HALF A
    PASS; `district_rounds` draws one per season, so the rotation varies by year and the
    separation floor does not.
  - **Venue is ONE BIT PER PAIRING**, not per meeting — pass 2 is its inverse. "The return
    match reverses venue" therefore holds by construction, and `_orient`'s home/away
    balancing (which only flips that bit) cannot break it.
  - **The dual SEED comes off the PAIRING, never its position** (`play_rounds`). The
    caller SLICES the round list around the mid-season window, so a local `enumerate`
    restarts at zero on the second pass and every second-pass dual gets a different seed
    from the same district played straight through by `play_district` — identical inputs,
    different results. The ordered (home, away) pair is already unique in a double round
    robin, so no index is needed.
  - **District place is district win %, then the association's TIEBREAK LADDER** (owner
    rule 2027-08, `_tiebreak`): **1.** head-to-head among the tied teams · **2.** the
    aggregate of those meetings (courts won − lost across the series) · **3.** overall
    season record · **4.** Power Index · **5.** OOWP. A tie is resolved as a GROUP, not
    pairwise — three-way head-to-head is a mini-league and a pairwise comparator on it
    isn't transitive. ⚠️ Every LEAGUE figure is read off the district schedule entries,
    NEVER off `points_for`/`points_against`: those accumulate over every dual a team
    plays, so using them lets a blowout in the non-district window decide a district
    title (the same trap in `_challenge_pairs`'s provisional mid-season rank). Settling
    happens AFTER the Power Index exists, since rung 4 reads `t.power`.
  - Non-district pairing still seeds on ROSTER STRENGTH, not results, so the early window
    can lead. The ONE exception is the mid-season **challenge** (`_challenge_pairs`),
    paired after pass 1 on district record so a #3 draws another district's #3 — it only
    exists because it sits after a pass. It is a `challenge` LABEL on a non-district dual,
    never a phase (a phase would change its dual format and drop it out of TOSS), and it
    can never touch district place. The label is IN-MEMORY ONLY and deliberately not
    archived — the owner does not want it distinguished on a card.
  See `docs/AAR-jhsaa-district-schedule-passes.md`.
- **‼️ THE MID-SEASON MATCH SHOWCASES — the only 1S/4D duals before the postseason
  (owner spec 2027-08, `jhsaa.SHOWCASE`).** The association's postseason is a different
  sport from its league season (5S/2D all spring, 1S/4D from Sectionals on), so a
  program that only plays its league card arrives at Sectionals having never fielded
  the lineup it must win with. Six to eight weekend windows in the mid-season block,
  half of each kind, ~50% of programs attending — nearly all of them once.
  - **Two phases, not one** (`showcase_pod` / `showcase_tiered`): a phase is the
    archive's identity for an event, and these two are scored and dated differently.
    **POD** = 4 programs, full round robin, 3 duals, ONE Saturday, **one 8-game pro set
    a court** (`PRESETS["pro_set_8"]`, 7-point tiebreak at 8-8) — three pro sets is the
    USTA junior daily limit exactly, which is why the pod is sized at 4 and scored this
    way. **TIERED** = 6 programs, 2 duals a day over Friday-Saturday, the ordinary
    high-school best-of-3 (it exists to replicate State length). Six, not five: a
    6-team round robin's first four rounds are four PERFECT matchings, so nobody sits
    out a session. **‼️ ALL JHSAA PLAY IS NO-AD, showcases included** — both formats.
  - **‼️ NOT A TOURNAMENT, BUT FULLY RATED.** No bracket, no draw, no elimination, no
    champion, no title — and **they ARE TOSS-rated, which is the point of playing
    them** (`SHOWCASE_RATED` True; kept in the cutoff table AND the prestate
    recomputes). "Non-competitive" means no advancement, NOT that the results are
    thrown away: playing power programs from other leagues is precisely what a program
    wants out of the weekend, and TOSS is 40% APR + 40% FQI + 20% oGS with all three
    opponent-weighted — a season played only inside one league rates on a nearly
    disconnected graph, and the showcases are the cross edges. **A different dual shape
    does not make a result less real.** `rating._flight_score` normalises by the weight
    actually CONTESTED per dual, so a 1S/4D showcase (2.85) and a 5S/2D league dual
    (3.70) each contribute a 0-1 share — which is what lets two shapes share one table.
    ‼️ `FLIGHT_WEIGHTS`'s D3/D4 are therefore load-bearing in the REGULAR season now,
    not just in the in-postseason recomputes. They also count in the record and feed
    every résumé the awards read.
  - **‼️ GROUPS ARE SHUFFLED AND DEALT — SIMPLER MATCHING BEATS PRECISE MATCHING HERE
    (owner rule 2026-08).** `_showcase_groups` shuffles the tier's pool and deals
    groups of 4 (pod) / 6 (tiered) in ONE PASS. It was a placement solver first — seed
    a group, scan the whole pool for members that fit, pop the seed and rescan when it
    could not be filled — which is quadratic per tier per window and was written while
    hunting a rung that stopped finishing. **The quality of a showcase dual comes from
    the TIER CUT; who lands in which group inside a tier carries no information**, so
    choosing carefully was precision spent on a decision that does not matter. Owner:
    "just randomly match people and be done… so long as it's truly random and follows
    the rules outlined (no district matchups) it should be fine."
  - **‼️ HARD DISTRICT GUARDRAIL, enforced at GROUP formation, not per pairing.** A
    group is a round robin, so every member meets every other: a candidate sharing a
    `(classification, name)` district with ANY member is held back and dealt into a
    later group — that IS the spec's "swap across pods", done in one pass rather than
    by repair. `showcase_conflicts` is the validator and `play_showcases` refuses to
    play a slate that fails it. It is the ONLY rule inside a tier; do not add a second.
  - **`SHOWCASE_ENABLED` is the kill switch and the FIRST diagnostic.** Checked at the
    top of `showcase_schedule`, so off it returns before touching a team and the rung
    runs exactly the pre-feature code. The events add ~234 duals to a gender's ~5,100
    (~5%): if the rung is slow with it off, they were never the cause.
  - **The 2-day block TRADES a weekday date** (owner spec) and the pod does not, so
    `play_showcases` returns what each program traded and the late tune-up's allowance
    is shortened by it. ‼️ Showcase duals are non-district but are NOT part of the
    `NONDISTRICT_MIN/MAX` allowance — counted there, a pod would eat a program's whole
    remaining card.
  - **‼️ A SHOWCASE MUST NOT FREEZE THE ORDER OF ABILITY.** The freeze binds from a
    program's first POSTSEASON dual; freezing it in April would bind the championship
    lineup to a mid-season ladder — the drift the anti-stacking rule exists to stop.
    A showcase dresses the LIVE ladder with the league's bench rotation, arranged onto
    the 1S/4D card by the same `_arrange_state`.
  - **Tiers (Open/B/C) are statewide and CLASSIFICATION-BLIND**, cut on a provisional
    mid-season standing (`_showcase_rank` — TOSS does not exist yet mid-season). The
    scarce 2nd/3rd seats go to the Top 25 (`SHOWCASE_ELITE`), max 3 statewide.
  - **A window lands on ONE weekend** (`world._jh_showcase_days`): the slate is played
    session by session across the whole gender, so a window occupies a contiguous block
    of rounds and is dated as the single event it is. Left on the Mon/Wed/Fri/Sat
    pattern a pod would read as three duals on three days — a different event with
    different daily limits.
  - On a card these are their own tag (`SHOWCASE`, naming Pod or Tiered) — and a plain
    non-district dual is now labelled **INVITE / "Invitationals"** (owner, 2027-08):
    that is what the association calls the duals a program arranges outside its league.
    "Non-district" remains the right word for the scheduling RULE, never for the match.
  See `docs/AAR-jhsaa-mid-season-showcases.md`.
- **‼️ THERE IS NO SEPARATE POSTSEASON RECORD (owner rule 2027-08).** A record is a
  record: the NCAA and the NFHS both carry the postseason INSIDE the season total, and
  neither publishes a regular-season record beside it as though the year had two halves.
  So `run_season` plays every state draw AND the TOC and only THEN snapshots `t.record`
  into the standings, and the school page shows ONE record with a FINISH beside it
  (`state_finish` / `toc_finish`) — never a "Post 6-1" tile, which invited the owner to
  add 27-4 and 6-1 into 33-5 when the 27-4 already contained the six. The snapshot used
  to sit inside the loop that ran each classification's state draw, which was right for
  state (that group was done) and silently wrong for the TOC, since the TOC needs every
  group's champion and so cannot run until the loop is over: the six programs in it
  archived their last duals on their SCHEDULE and left them off their RECORD. 131 of 137
  balanced and the six that didn't were exactly the TOC field — the shape a spot check
  misses. Pinned by `test_every_archived_record_covers_every_dual_played`.
- **A program's RECORD persists year to year, not just its trophies.** `world_jhsaa`
  archives `record`/`drecord`/`place` per school per year, and `jhsaa_school_history`
  emits a row for EVERY archived year — a program history has to show the losing seasons
  too. It once returned only years with a title or an honour, so a school looked like it
  had never played in between.
- **‼️ HONOURS ANNOTATE SEASONS; the SEASONS are the history.** `jhsaa_school_history`
  returns TWO things — `totals` (the career) and `seasons` (one row per archived year) —
  and every number in `totals` is a FOLD OVER `seasons`, so the two halves of a program
  page cannot disagree and a new season moves the totals only by being appended.
  ‼️ **SUPERSEDED IN PART (owner directive 2026-09, read-path fix #2):** the rows ARE
  now stored — `world_jhsaa_season_row`, `_season_row`'s output per program per
  season, written by the rung (`_write_season_rows`) and backfilled ONCE per older
  season on first read — because deriving them meant parsing the whole gender-season
  blob once per archived season per click (a 100-season program page was minutes).
  What survives of the old rule: it is a MATERIALISATION of the one fold, versioned
  (`_SEASON_ROW_VERSION`; bump it when `_season_row` changes and rows re-derive),
  keyed on the archive-time school name and relabelled on read, droppable and
  rebuildable from `world_jhsaa` + `world_jhsaa_dual` — never a second thing to edit.
  Every reader (`jhsaa_school_seasons`, `jhsaa_season_rows_at`, `jhsaa_history_rows`)
  goes through it; none parses a blob.
- **‼️ TOSS RATES; ATR SEEDS THE POSTSEASON (owner rule 2070, superseding "seeding
  runs on TOSS").** With 1A's road at 2S/3D and 8A/9A's postseason + early window at
  4S/5D, three dual shapes feed one TOSS graph, and an opponent-strength composite
  folded across formats distorts exactly the comparisons a seed order is made of —
  measured on the owner's 2069/2070 saves, ~85% of programs shift class rank between
  the two orderings (mean 2-4 places) and the pilot classes shift most. So
  `jhsaa._atr_key` (ATR: 0.5 TOSS + 0.5 win%, the win term format-blind) is THE ONE
  postseason seeding key — protected fill, Ward/Regional fields, every recovery pool,
  the Divisional tiers, the Conference pools — and `_power_key` (raw `pi_raw`) is
  RETIRED; do not reintroduce a raw-TOSS sort on any postseason field. The STATE draw
  itself already seeds on `seed_atr` (the Epiregional z-blend) and is untouched.
  Three deliberate NON-moves: the **TOC still seeds on TOSS** (`run_toc`, `t.power` —
  the owner's decree named state seeding, not the TOC), the **district tiebreak
  ladder still reads TOSS at rung 4** (a league decision, not state seeding), and the
  **rankings page still shows archived `pi`** (TOSS remains the association's
  rating; ATR is shown beside it). See `docs/AAR-jhsaa-atr-postseason-seeding.md`.
- **TOSS itself is unchanged** (`jhsaa.power_index` → `app.rating`). TOSS is
  oregontennis.org's Tennis Opponent-Strength System, the same composite the college
  league uses: **0.40 APR + 0.40 FQI + 0.20 oGS**. Rules:
  **`jhsaa.FLIGHT_WEIGHTS` is the association's own table** (S1 1.00, S2 0.75, S3 0.25,
  S4/S5 0.10, D1 1.00, D2 0.50 — max 3.70/dual, owner's numbers); it is NOT the college
  table and NOT Oregon's 4S/4D one, and it is the only place a flight is weighted.
  It is computed over the **whole gender at once** (non-district play crosses
  classifications, so rating a class alone cuts those edges out of the graph) and over
  the **regular season only** (`rating_duals` drops `phase == "state"` — it is the
  seeding input, and state's 1S/4D would drag D3/D4 into a table that stops at D2).
  Game share is parsed back out of the archived score strings (`jhsaa._games`), so no
  column was added and pre-TOSS seasons still rate. **The index is ARCHIVED per school
  per season (`pi` on the standings rows) and read back, never recomputed** — a rating
  is a function of the whole results graph, so a re-read would only match by chance, and
  a ranking that drifts from the seeds it produced is the NCAA region-drift bug again.
  `jhsaa_group_ranking` falls back to win% for seasons archived before TOSS. **Archive it
  at FULL precision and round only in the template** — it was stored `round(pi, 6)` once,
  which looks free because nothing shows more than 3 decimals, but `qualifiers` seeds on
  the raw value while `jhsaa_group_ranking` re-sorts the stored one and breaks ties by
  school name, so any two teams inside 1e-6 collapse and the displayed ranking
  contradicts its own seeds. Rounding is a display concern; it does not belong in a
  store that exists to reproduce a decision.
  See `docs/BLOG-toss-in-a-third-format.md`.
- **‼️ STATE QUALIFICATION IS EARNED ON COURT (owner rule 2027-08, expanded fields).**
  ⚠️ The numbers in this bullet are the ROAD's (`jhsaa.STATE_FIELD`); since the
  2026-09 expansion every class but Group 2/Group 3 adds committee at-larges on
  top of it — see the PARASTATE bullet above for the field a class actually
  crowns from. State is **40 in EVERY classification** (`jhsaa.STATE_FIELD`; 9A and 8A were
  raised in 2027-08 because the association's deepest classes were leaving plainly
  good teams home, and **7A followed in 2026-08** — it was simply the class that pass
  did not touch, never a special case). It stays a per-class TABLE because the field
  size is an owner decision per class and the whole ladder derives from it. **A 40 IS A 24 WITH A QUALIFIERS ROUND IN
  FRONT OF IT** (`run_state(champions=)`): the Zonal champions take a DOUBLE bye
  while seeds 9-40 play the Qualies and then the First Round, and the eight
  survivors join them in a FRESH draw — so both shapes converge at the Octofinals,
  and there is NO bracket path from a Qualies slot to a main-draw slot (the
  bracket page therefore renders TWO trees, `state._jh_split_state`; one
  positional tree would invent links). The old TOSS wild cards are GONE — a rating
  never hands out a berth again (the report: a #14 missed State while #23 got in by
  winning). Three ways in: the 8 **Zonal champions** — automatic, AND **seeds 1-8 of
  the State draw**. That is a SEEDING guarantee, not a bye rule (owner clarification
  2027-08): a 24-field's eight byes fall to them as a consequence, but a power-of-two
  field has NO byes and they are still seeded 1-8 there. Both shapes are pinned by
  `test_zonal_champions_are_the_top_seeds_byes_or_not` — keep it that way even though
  no class currently plays the byeless shape, since the table can move a class back. Then the
  **‼️ THERE IS NO DISTRICT GUARANTEE — YOU WIN YOUR WAY IN (owner reversal
  2027-08).** It briefly existed and was retired for contradicting the rule it sat
  beside: a district champion could keep losing and still be handed a berth. A
  district title buys a **PROTECTED seat** (entry at Regionals, skipping Sectionals
  and Wards) and NOTHING at State — a champion that loses falls into the same
  recovery pools as everyone else and earns a berth on court or does not go.
  `district_qualifiers` stays in the return and the archive as an EMPTY list so
  seasons played under the old rule still read. So there are TWO ways in, not three:
  a Zonal title, or the **recovery rounds** `super_regional` → `semi_state` →
  `divisional` → conditional `semi_conference` → conditional `conference`
  (Regional losers first, Zonal losers joining at Semi-State, and only once the
  ladder's OWN losers are exhausted do Ward → Sectional → Area losers come in as
  BODIES, never berths). **‼️ NO WARD PLAYBACKS — Ward losers enter at the
  SEMI-CONFERENCE and nowhere else** (owner rule 2027-08). They used to be
  drafted into the Super Regional pool as bodies, which gave them TWO OR THREE
  bites (Super Regionals, a readmission to Semi-State, then Divisionals) while a
  Zonal loser got one, and berths were being earned off them three rounds early.
  Super Regionals is now the 16 Regional losers, full stop.
  **‼️ THE SEMI-CONFERENCE — EVERYONE BUT THE DIVISIONAL LOSERS QUALIFIES FOR THE
  CONFERENCE ON COURT (owner rule 2027-08).** The Conference awards the largest
  single block of berths in recovery (14 of 40) and used to admit its whole field
  directly — **22 of its 28 entrants were Ward/Sectional/Area losers who had
  played NO recovery dual at all**, level with 6 Divisional losers who had come
  through three rounds. Owner: they "should have to play a qualify match rather
  than giving the teams direct access when other teams will have played several
  matches where they've gotten wins before making it to that round." So a byeless
  `semi_conference` (44 teams → 22 in a 40-field class) now sits in front of it.
  It grants **ZERO extra bites at a berth** — the Conference is still the only
  berth-bearing round these teams see — it makes them earn the seat, and that is
  exactly what separates it from the retired playbacks. Dormant wherever the
  Conference is.
  **‼️ ITS POOL WALKS THE LADDER BACK IN ROUND ORDER, and never skips a survivor
  of a LATER round**: district champions still outside → **Semi-State losers the
  Divisionals could not take** → **Super Regional losers Semi-State could not
  readmit** → Ward → Sectional → Area. ATR orders WITHIN a tier, never across
  one. The two orphan tiers are usually empty and were in NO tier at all before —
  `bodies` starts at Wards and `taken` excludes every Regional and Zonal loser,
  so an orphan could be walked straight past by a Ward loser. It is live in the
  24-classes already (the Divisionals take 10 of 11 Semi-State losers, orphaning
  one a season) and invisible only because those classes never convene a
  Conference. CONFERENCE is the last rung and fills every berth the ladder's own
  losers could not: ONE pool — **Divisional losers plus the Semi-Conference
  winners, and nothing else** — reseeded and paired like every other round. It
  takes twice the outstanding berths, so it is byeless by construction, and it
  convenes only if berths remain: dormant in the 24-classes, 28 teams in the 40s.
  **Units are LETTERED STATEWIDE,
  BACKWARDS FROM Z, carrying their own class** — "6A-Z Conference", "6A-Y
  Conference" — via `jhsaa.reletter_conferences` (the Divisions' pattern: after
  both genders, girls first, classes bottom-up, letters never recycled; past A
  the sequence doubles, ZZ, ZY, …).
  **‼️ ITS POOL IS RANKED ON `jhsaa.atr`, NOT TOSS** — Average Team Rating,
  `ATR_TOSS_WEIGHT` (0.5) × `pi_raw` + the rest win percentage, and the ONE
  place the association rates a team on anything but TOSS. TOSS is an
  opponent-strength composite, so a middling team in a brutal district is
  propped up by the company it keeps while a 20-win season against an ordinary
  schedule rates below it — right for seeding a draw, wrong for the last seat in
  the tournament. Arithmetic is
  DYNAMIC (`_recovery`: berths = field − champions; the Semi-State floor is
  `ceil(4·berths/3)` **rounded UP TO EVEN before the reservoir is sized** — rounding
  after left 4A one berth short of a 40 field at full size while every other class
  filled, and the scaled fixture could not see it). `jhsaa.recovery_shape(group)`
  PROJECTS the whole ladder from the constants with no season, which is what lets
  `jhsaa.sponsor_floor(group)` state the DATA invariant the Semi-Conference needs:
  **76 sponsors per gender in a 40-field class** (`WARD_FIELD` 32 + the 44-team
  qualifying field). It is a projection, not a second implementation — a full-size
  run must land on it. Under the floor the round degrades LOUDLY rather than
  shipping a short State field: the best bodies by ATR enter the Conference
  directly (`sc_head`) and a warning names the class. Draw rule: never immediately
  replay the team that just eliminated you — and **bye selection and pairing are
  ONE problem**, since choosing byes first froze a bye team into an unreachable
  rematch. Finishes for recovery runs SUPERSEDE the ladder round that sent them
  there.
  - **‼️ NOBODY REACHES STATE ON A BYE — the rounds are BYELESS BY CONSTRUCTION
    (owner rule 2027-08, after three reports).** Recovery is THREE rounds and each
    pairs its ENTIRE field: **Super Regionals** (Regional losers) → **Semi-State**
    (SR winners + Zonal losers + readmitted SR losers) → **Divisionals** (the
    best Semi-State losers), the last two taking berths. A bye is therefore not
    disallowed, it is impossible. The rounds used to be CUTS sized to whatever the
    pool was, leaving byes over — a No. 19 seed byed through both; a No. 4-TOSS
    Zonal loser took the Semi-State bye and reached State "without winning their
    district"; and every rule patch just moved which bye was unearned. The
    Divisionals absorb the berths that used to become byes AND fixes the
    inequity that caused it: a Regional loser got two or three chances, a Zonal
    loser one. Now everyone in recovery gets two. **The State field is FIXED**
    (32/24) and recovery conforms — never extra duals, a deeper cut, or a short
    field. Bodies come best-pool-first: readmitted **SR losers**, then a walk back
    through **Ward → Sectional → Area** losers, best TOSS within each tier; a body
    is a chance to PLAY, never a berth. `jhsaa.DIVISIONAL_NAME` is the only place
    the round is named — PLURAL, no "Round" ("7A Divisionals"), matching every
    other stage heading; the per-dual UNIT keeps the singular "Division N". **‼️ DIVISIONS ARE NUMBERED STATEWIDE**, unlike every
    other unit (a Region IX exists once per classification; there is ONE Division
    I in Jefferson per year): `jhsaa.renumber_divisions` assigns them after BOTH
    genders have played — girls first, then boys, classifications bottom-up
    (1A → 9A) — because how many there are depends on how many berths the
    round had to fill that year. Roman on the honours chip like the rest
    ("Division XI"). Pinned by `test_no_recovery_round_has_a_bye`; explainer in
    `docs/JHSAA-road-to-state.md`.
  See `docs/AAR-jhsaa-state-expansion-recovery-rounds.md`.
- **‼️ COMPUTER RATINGS + THE AT-LARGE COMMITTEE (owner spec 2026-09,
  `app/jhsaa_ratings.py` / `app/jhsaa_committee.py`,
  `docs/AAR-jhsaa-computer-ratings-and-at-large-committee.md`).** Nine
  independent systems + composite per (group, gender), archived on the season
  (`ratings` key, the `pi` rule — never refit on read), PARALLEL to TOSS/ATR
  and feeding neither. ‼️ **COLLEY IS A RETIRED COLUMN, REPLACED BY A DAMPED
  MARKOV CHAIN (owner rule 2026-09)** — the random-walk family (Callaghan-
  Mucha-Porter / GeM), the one thing the other eight do not do, which is carry a
  win TRANSITIVELY along the chain of results (measured: moves 73 of 80 ranks
  against the Colley column it replaced). The Colley MATRIX stayed: `set_share`
  IS a fractional-win Colley (`_colley_frac`), so a column went and not a
  technique. Keener (needs an irreducible matrix, so it fails on the thin pod
  graphs it would be wanted for), KRACH (an alias of Bradley-Terry — the
  duplication the SRS cap had just removed), Glicko/TrueSkill/WHR (Elo plus a
  variance an archived rating can never use) and minimum-violations (NP-hard, so
  a heuristic's answer) were all surveyed and rejected; **offence-defence**
  (Govan-Langville-Meyer — the only family returning TWO numbers per team) is the
  live candidate if a tenth is ever wanted. ‼️ Markov IS defined on a
  disconnected schedule and that does NOT make the components comparable — a
  first draft claimed it did, and a measurement on two isolated pods (strong
  0.025-0.153, weak 0.032-0.139, overlapping) says the damping carries mass
  between components and no EVIDENCE. Nothing can: with no dual between two
  groups there is nothing to order them by.
  ‼️ **THE COLUMNS AND THE ELECTORATE ARE THE ARCHIVED SEASON'S, NEVER TODAY'S
  MODULE** (the `pi` rule, the seat-count idiom): `group_ratings` archives its
  own `systems` list and `select` archives `voters`/`weights`/`lock_at`, and every
  reader takes them from there — off the module, a retired column blanks and an
  empty new one prints across every season ever played. `GLOSSARY` keeps its
  Colley paragraph for good. ‼️ **THERE ARE THREE READERS, and the third writes a
  FILE**: `research_export.build_jhsaa` iterated `SYSTEMS` after the two views
  were fixed, so every pre-Markov export lost its `rank_colley`/`value_colley`
  and emitted empty Markov columns — right shape, history gone, nothing raised.
  It now unions the season's layers' own `systems` (module order first, so a
  current header is byte-identical) because `_csv` takes its header from
  `rows[0]`; the manifest sentence names them from that list, never typed. When a
  module-level list becomes per-season, GREP EVERY IMPORTER.
  ‼️ **AND AN INTERSECTION WITH TODAY'S ROSTER IS A DELETION, NOT A FILTER.** The
  committee view kept only the members that were also in today's `VOTERS`, so a
  selection archived before `voters` existed (the five ORIGINAL names) intersected
  to EMPTY — which emptied the tendency list, and the ballots tab renders BY
  tendency, so the whole historical tab went blank with every ballot and weight
  still in the archive. Identities are built one row per ARCHIVED member
  (`_voter_identity` falls back to the name alone), and `_jh_ballot_groups` emits
  a trailing "The committee" block for ballots whose tendency this build does not
  know. **A grouping derived from today's constants owes the ungrouped remainder a
  home**, and the check is rendering the old shape. **THE PARASTATE CLASSES — EVERY class since the 2080
  expansion (JHSAA rule 2026-09, EXPANDED 2026-09, EXPANDED AGAIN for 2080,
  `docs/AAR-jhsaa-playoff-expansion-parastate.md` +
  `docs/AAR-jhsaa-2080-group2-group3-playoff-expansion.md`): 8A, 9A and Group 1
  play 48 = 32 road + 16 at-large; 7A, 6A, 5A, 4A, 3A, 2A and **Group 2** play
  40 = 32 road + 8; 1A and **Group 3** play 32 = 24 road + 8** (Group 2 was the
  last class with no committee and Group 3 ran FOUR bids for 2076-2079 as a live
  comparison against 1A — both closed by the owner heading into 2080; Group 2's
  Parastate plays its own 3S/3D and a level dual is settled by the deciders like
  any other Group 2 postseason dual) (`AT_LARGE_BIDS`, `ATLARGE_GROUPS` derived from it,
  `run_state_parastate(byes= road − bids)`): the road qualifies its own
  `state_field_size` untouched — the TABLE never says 48/40 — and a **TWENTY-FOUR
  member** deterministic committee (`select(seats=)`) picks the bids from EVERY
  non-road team (a district champion who missed the road is automatic and
  CONSUMES a bid)
  — and **an at-large is ALWAYS seeded below every road qualifier**,
  structurally. The Parastate is the `2 × bids` lowest seeds high-low
  (17v48…32v33; 25v40…32v33 at a 32 road; 17v32…24v25 in 1A), winners keep their
  seed; it renders via `_jh_split_state`'s named prelim split, and every surface
  reads bye/seat counts OFF THE ARCHIVE so a 7A season selected at 16 still
  renders as sixteen. `CHALLENGE_SLOTS` is empty — the 4-seat valve belongs to a
  40 ROAD and no class is on one. Margins in the margin systems are
  FORMAT-NORMALISED (a 5-0, 7-0 and 9-0 are all +1.0) — never feed raw margins
  across mixed formats.
  **‼️ THE ELECTORATE IS 24 NAMED JEFFERSON MEDIA OUTLETS OVER 7 PHILOSOPHIES
  (owner rule 2026-09, `jhsaa_committee.VOTERS` / `TENDENCIES` /
  `TENDENCY_SEATS`).** Two questions that had been conflated: how many
  PHILOSOPHIES the committee needs (seven — enough not to be a few formulas
  wearing human names) and how big the ELECTORATE is (twenty-four — enough to be
  a state). Five was too small arithmetically: one voter WAS 20% of it, a 3-2
  split was the narrowest possible majority, the whole look-at-everything
  position was one member, and a new rating could only reach the committee
  through whichever member read it. At 24 a team appears on 21 ballots or 14 or
  8 — granularity 5/5, 4/5, 3/5 cannot express — and one strange ballot cannot
  throw a team ten seed lines through the Borda count. ‼️ **THE OUTLETS, CALL
  SIGNS, MASTHEADS AND MARKETS ARE THE OWNER'S OWN LIST** and are not an agent's
  to rename (an agent drafted its own roster first and it was discarded — the
  private-school-layer rule holds for a TV station as firmly as for a school);
  only the tendency each votes on and its weights are the module's. Seats follow
  the owner's shape: FOUR voters each for the frames a selection argument is
  fought over (record, schedule, margin), three each for resume, network, form
  and consensus. ‼️ **A market never casts one opinion twice** — three outlets
  share Port Veles and two share four other markets, so a city's paper, station
  and radio sit in three DIFFERENT tendencies, asserted at import — and **every
  market is a real Jefferson city**, verified against `schools.json` with its
  area on the voter. ‼️ **A LOCK IS A SHARE, NEVER A COUNT** (`LOCK_SHARE` 6/7 →
  **21 of 24**): at five voters a lock was literal unanimity, but with seven
  divergent philosophies one specialist erases almost every lock, and 21 of 24 is
  stronger evidence in absolute terms than the old 5 of 5 while allowing three
  principled dissents — written as the fraction so the bar tracks the roster. A
  **`Fringe`** band sits under the bubble (`bubble_threshold()`, 12 of 24) and is
  a LABEL, NEVER A CUT: nothing pre-cuts the pool, so a team on one ballot is
  still Borda-scored. Both thresholds are provisional by owner note — calibrate
  them off real seasons. The `consensus` vector is DERIVED from
  `jhsaa_ratings.SYSTEMS` (`_consensus`), so dropping a system cannot leave a
  stale hand-typed tuple — which is exactly what the old Balancer was. ‼️ **The
  board reports a COUNT ("21 of 24"), never a column per voter**: five member
  columns fitted beside nine system ones and 24 do not, and a 33-column table is
  what this section's layout rules exist to prevent — the per-voter detail is the
  ballots tab, grouped by tendency so it reads as seven arguments.
    **‼️ THE METASTATE — a SECOND qualifying layer in FRONT of the Parastate
  (owner rule 2026-09, `jhsaa.METASTATE_GROUPS`, `docs/AAR-jhsaa-metastate.md`).**
  Shortened **metas**, as epis and supers are. The Parastate paired the `2 × bids`
  lowest seeds, so a 48's seeds 17-24 drew 41-48 and **won 279 of 288 over six
  seasons** — a round the top half could not lose. The metas pair the bottom
  `bids` seeds among THEMSELVES (`bids / 2` duals), and the winners meet the next
  `bids / 2` seeds in the Parastate: a 48 plays 33v48…40v41 then 25-32 + the 8
  winners; a 40 plays 33v40…36v37 then 29-32 + the 4. **The arithmetic closes on
  the ROAD field at every allocation** — `(road − bids/2) + bids/2 = road` — so
  the State draw is the shape that class already played and no geometry moved.
  `metastate_bids(group)` / `parastate_byes(group)` are the ONLY two numbers a caller
  passes, both off the TABLES. **1A and Group 3 are OUT by owner decision** (they
  crown from 32 off a 24 road and keep the single Parastate, at-larges entering it
  directly); `METASTATE_GROUPS` is a TUPLE, never a derivation off road size, which
  today happens to separate the two and would enrol 1A the day its road moved.
  ‼️ **A METASTATE EXIT IS NOT A STATE APPEARANCE** (owner) — the one break with the
  Parastate, where every entrant IS a State participant because the Parastate is a
  round OF the State event. It is bought ENTIRELY by the metas being their own
  PHASE (`metastate`, in `POSTSEASON` directly before `state`) with their own
  archive key: `jhsaa_state_result` reads `made_state` off membership of the
  draw's `field`, so a meta loser is kept out of that list and nothing else keeps
  it out of the State record. The finish walk tries the metas BEFORE the Specials
  (a Specials winner is a State qualifier and can be seeded into them). A career
  state-trip total therefore folds seasons counted two ways — an honest record of
  a changed rule. ‼️ **TWO DEGRADATION FAULTS, both invisible at full size**: sized
  `min(meta, len(field))` a short world put its WHOLE field in the metas, and
  skipping them left `byes` too high by the half they would have removed so the
  PARASTATE stopped convening too. The round now convenes only when the field
  seats the byes and the block (`len − meta >= byes`) and hands the allocation
  back (`byes − meta//2`) when it does not, which makes a short field
  byte-identical to the pre-change call. The guard is `bids` EVEN, not `% 4` (a
  first draft blocked the 4 Group 3 actually played — the `check_rename_keys`
  lesson). Renders as the TOP STAGE on the bracket page, never a tree column (the
  Epiregional's reason), chip **META** not STATE, and the render is covered by a
  HAND-ARCHIVED season because the real-season fixture is a small world where the
  metas correctly do not convene. The coefficient prices a metastate WIN at 1 and
  a Parastate exit at 1 (owner schedule 2026-09, below) — it scored them at ZERO
  at first, since a metastate loser is neither a road unit nor in the State
  draw's field, so those programs rated like programs that missed the postseason.
  ‼️ **A NEW PHASE IS FOUR MAPS, NOT ONE, AND THREE OF THEM FAIL QUIETLY.**
  `jhsaa_postseason_result` grew the metas branch and could not fire, because
  `world._season_row` ASSEMBLES the stage dict itself one key per stage and had no
  `metastate` key — so every metas loser carried an EMPTY `state_finish` on the
  ledger row, the program history and the best-season fold while the archive held
  the stage; and the schedule's phase heading is a KEYED lookup in
  `jhsaa_school.html` while the opponent seed comes off `state._SEEDS`, neither of
  which knew the kind. **A key the walk never receives is a branch that cannot
  fire.** The Epiregional, the Semi-Conference and the Special Challengers were all
  missing from the heading map too, so the agreement between `_KIND`, that map and
  `_SEEDS` is now SWEPT (`test_every_schedule_kind_has_a_heading_and_a_seed_map_
  entry`); a SHOWCASE is the one kind with no seeds, because it is not a draw.
  **‼️ RECORD OVER EXPECTED IS CONTEXT, NEVER A BALLOT (owner rule 2026-09,
  `jhsaa_committee.record_context` / `XW_EXPONENT` 1.83).** For every team, from the
  pre-State varsity duals, counted in FLIGHTS (never sets, games or appearances):
  flight share, Pythagorean expected W% and ROE = actual W% − expected, plus the
  one-flight-margin record — archived under the selection's `context` key and read
  back on `/jhsaa/committee` beside record/TOSS. `select()` never reads it; the flag
  (`ROE_FLAG` 0.10) is descriptive. The exponent was fitted once on 2079 (boys 1.815,
  girls 1.850, r≈.95) — `fit_xw_exponent` is a calibration tool, recalibrate after
  several seasons or a format change, never yearly. ‼️ A season archived before the
  key is FOLDED ON READ from its duals (`world.jhsaa_record_context`, memoised per
  season, cleared by `reset()`) so the board shows the panel for every season — the
  `jhsaa_group_ranking` win%-fallback idiom: a deterministic fold over an immutable
  archive, never a re-deliberation.
  **‼️ GROUP 3'S FOUR-BID RUN IS CLOSED (owner decision 2026-09, for the 2080
  season) — it takes 1A's eight now.** For 2076-2079 it was deliberately the ONE
  four-bid class: MEASURED on the 2071-2075 exports, its road left the class's
  best omission at rank **#14.3**, the worst in the association, and FOUR bids
  cleared 97% of that where eight would reach #32 of ~68 — the owner ran 4 and 8
  side by side in two comparable classes to see which reached too deep, and then
  put Group 3 on the 24-road/8-bid 32 that 1A plays, in the same decision that
  gave Group 2 its first committee (32 road + 8 = 40, the 7A-2A shape). It is a
  TABLE change and nothing else (`AT_LARGE_BIDS`), the same way every earlier
  expansion was; seasons archived at 28 keep rendering because every bracket
  surface reads bye/seat counts OFF THE ARCHIVE. ‼️ TWO JUSTIFICATIONS WERE
  TESTED AND FAILED under the four-bid study and are STILL FALSE — never cite
  either as the reason it moved: "a shallow class's middle wins as often as its
  top" (the better-ranked team wins 73.9% in Group 3 against a 73.9-77.9% band
  across every class, over ~85k duals) and "Group 3 travels furthest" (47/43 mi
  mean league spread, mid-pack; Group 2 is worst at 65/64). See
  `docs/AAR-jhsaa-playoff-expansion-parastate.md` and
  `docs/AAR-jhsaa-2080-group2-group3-playoff-expansion.md`.
  **‼️ THE BID COUNT IS THE DECISION; THE FIELD SIZE IS THE CONSEQUENCE.** Eight
  bids is a 40 off a 32 road and a **32 off 1A's 24** — so "every class crowns
  from 40" is NOT the rule and 1A must not be "tidied" onto one. **1A IS NOT ON A
  40 BY OWNER DECISION (2026-09): "I do not want 16 at-large teams in 1A"** — a
  40 there costs 16 bids, which would make it the one class where the committee
  picks 40% of the field against everyone else's 20%. It takes the same eight as
  7A-2A, its Parastate reduces 32 to 24, and its State draw is the untouched 24
  it has always played (first round seeds 9-24, the eight Zonal champions
  byeing). Its road is untouched too: 24 is a TALENT decision in `STATE_FIELD`,
  NOT a different wiring — `_recovery` runs the SAME rungs for every class and
  only the counts differ (1A's Divisionals/Semi-Conference/Conference are 8
  against a 32-road class's 16), and **`_recovery_24` is RETIRED AND UNWIRED**,
  so never cite it as what a 24 field routes to. The Epiregional needed nothing:
  it already runs `for group in GROUPS`, so 1A's champions were always placed
  1-4 (winners) / 5-8 (losers).
  Asserted at import: `bids <= state_field_size(group)`, since every at-large
  must have a road qualifier to play for its seat.
  **‼️ PLAYOFF SIZE AND DUAL FORMAT ARE SEPARATE AXES.** The expansion changed
  no class's dual format (owner: "none of those classifications will change
  their dual match format from status quo"). `WIDE_GROUPS` is its own tuple and
  only 7A/8A/9A/Group 1 are in it; 6A-1A run the Parastate at whatever shape
  their road already played. Every Parastate class used to be a WIDE one, which
  is a coincidence a later pass must not "restore" as an invariant.
  **‼️ GROUP 2 PLAYS 3S/3D ON ITS ROAD (JHSAA rule 2026-09, `THREE_THREE_GROUPS`,
  `docs/AAR-jhsaa-group2-3s3d-postseason-deciders.md`) — the ONE even shape.** A
  3-3 postseason dual is decided by THREE CONCURRENT 10-point tiebreakers at S1,
  D1, D2 by the flight's own players, best two of three (`_deciding_tiebreaks`);
  `play_dual` overrides `res.winner` (a draw reads as an AWAY win otherwise). A
  regular-season tie uses `jv_outcome` and records a T (`TeamSeason.ties`, W-L-T).
  The deciders ride their OWN `tiebreak` key/column — never `lines`, never a credit.
  **‼️ A SHOWCASE PLAYS ITS HOST CLASS'S STATE FORMAT (owner rule 2026-09):** every
  event has a `host` (dealt at random), `play_showcases` passes `play_dual(group=
  host.group)`, and the row archives `shape_group` for TOSS. A 9A host → 4S/5D for
  everyone in the pod, a Group 2 host → 3S/3D (so a showcase CAN tie — the one
  reachable varsity draw), 1A → 2S/3D. **THE EARLY WINDOW IS 5S/2D FOR EVERY CLASS
  AGAIN** ("I don't want 5/2 tennis to go away") — the wide classes' 4S/5D early
  window is retired; supersedes the 2070 note below. Pages:
  `/jhsaa/computer-ratings` (all groups), `/jhsaa/committee` (48 groups only).
- **‼️ THE CIRCUIT ROUND — SUPER REGIONALS RECOMPOSED, SEMI-STATE REPLACED (owner
  rule 2026-10, `jhsaa.CIRCUIT_GROUPS` / `circuit(group, year)` / `circuit_era`,
  `docs/AAR-jhsaa-circuit-round.md`).** In a Circuit class (Group 1, Group 2,
  Group 3, 10B, 11B, 1A-4A by owner default), from `circuit_era()`, the Super
  Regionals and Semi-State are ONE stage in two rounds over a FIELD OF 32: the 24
  already in recovery (16 Regional losers + 8 Zonal losers) plus the NEXT EIGHT on
  seeding ATR from the class (`circuit_field`; Zonal champions and anyone already
  admitted excluded, nothing pulled in or swapped for geography), dealt into EIGHT
  CIRCUITS OF FOUR by where the programs are (`deal_circuits` → `deal_contiguous`,
  the JV Region dealer generalised; a Circuit of three is rejected, the pool is
  cut to a multiple of four). Each Circuit plays two semifinals (1 v 4, 2 v 3 on
  seeding ATR within it) and a final. ‼️ **THE SEMIFINALS KEEP THE SUPER REGIONALS
  NAME, HEADING AND LANE** (owner overruled the brief: "super regionals is
  accurate and works" — composition changed, nomenclature did not); **the finals
  are the Circuit round** (`CIRCUIT_PHASE`, Semi-State's lane, chip CIRCUIT, units
  "Circuit 1"-"Circuit 8"), and its eight winners are **Circuit Champions** — a
  State berth with no bye and no Zonal privilege, a title of its own (unit honour,
  "<class> Circuit Champion" team honour, CIRC title-board column), never a State
  title. Never Section/Sectional/Regional/Zonal/Divisional/Conference for this
  stage. The final losers stand where Semi-State losers stood and the semifinal
  losers where Super Regional losers stood, so the Divisionals and everything
  below are untouched; Semi-State archives the "did not convene" shape. ‼️ A
  16-TEAM PILOT CLASS ON THE CIRCUIT CROWNS FROM 24 (`CIRCUIT_PILOT_FIELD`): 8
  Zonal + 8 Circuit + the 24-field tail 1A/10B/11B already run (4 Divisional + 4
  Specials), on the ordinary 24 draw — `pilot = sixteen_state(...) and not circ`
  in `_recovery` and `run_season`; the committee still selects nothing. Coefficient
  0.25 (Semi-State's price, below Regionals). Per-class and SEASON-GATED like
  `sixteen_state` (`jhsaa_circuit_era` in `ERA_SETTINGS`); the tests' conftest
  turns it off (`_circuit_off`) and `tests/test_jhsaa_circuit.py` opts in. ‼️ A
  fixture that loops `GROUPS` cannot see 10B/11B — loop `GROUPS +
  NONPUBLIC_GROUPS` with the split on.
- **‼️ THE 16-TEAM STATE PILOT — 4A/3A/2A/1A/GROUP 3, FROM 2099 (JHSAA rule 2099,
  owner rule 2026-09, `jhsaa.SIXTEEN_STATE_GROUPS` / `sixteen_state(group, year)`,
  `docs/reports/SPEC-jhsaa-16-team-state-pilot.md`,
  `docs/AAR-jhsaa-16-team-state-pilot.md`).** State is the 8 Zonal champions (seeds
  1-8, Epiregional order) + the 8 Semi-State winners (9-16, seed ATR), a plain 16 on
  STRICT seed lines from the Octofinals. Recovery ENDS at Semi-State (`_recovery`'s
  explicit pilot return — never the arithmetic, which would reopen the Divisionals
  on a thin Semi-State; a class too thin to FILL a Semi-State skips it and the
  Super Regional winners qualify instead, owner rule); no Divisionals, Semi-Conference, Conference, Special
  Challengers, State Specials, Metastate, Parastate or committee (`committee` None).
  Everything before Super Regionals, formats, calendar, TOC and JV are untouched.
  ‼️ **SEASON-GATED, and every shape question takes the season**:
  `state_field_size`/`at_large_bids`/`metastate_bids`/`parastate_byes`/
  `recovery_shape`/`sponsor_floor`/`parastate_summary` take `year=`, and `year=None`
  answers the owner's TABLES without touching the DB (the import asserts rely on
  it). `sixteen_state_era()` is `_resolve_era` (`jhsaa_sixteen_state_era`, in
  `ERA_SETTINGS`): first unplayed season, 0 on a fresh save, pinnable. ‼️ Pages key
  on the ARCHIVED season (`arc["season_year"]`), never today's. ‼️ The tests'
  conftest REPLACES the resolver (`_sixteen_state_pilot_off`) so every other suite
  keeps the standing ladder on its season-2027 fixture — a fresh test DB would
  otherwise resolve the era to 0. ‼️ **NON-PILOT CLASSES ARE NOT BYTE-IDENTICAL
  AT THE ERA, BY NATURE (owner accepted 2026-09):** the State seeding TOSS
  (`final_power`) is gender-wide, so removing the pilot classes' later rounds can
  move a non-pilot class's State SEED ORDER and everything after it (results,
  records, awards, TOC). Their road, State field membership and committee are
  identical, and that is what the test pins. `_recovery_24` is still unwired —
  1A and Group 3 run `_recovery` like everyone else.
- **‼️ THE EPIREGIONAL — STATE SEED PLACEMENT IS MERIT, THE ZONAL TITLE IS ONLY
  THE BERTH (owner rule 2026-09, `jhsaa.run_epiregional` / `state_seed_order`,
  `docs/AAR-jhsaa-epiregional-seeding.md`).** A Zonal title used to buy seeds 1-8
  outright; measured on 2068, seed 8 was the worst-placed team in 20 of 24 fields
  (class rank 19-37) and girls' 8A's rank-1 team was seeded 12th. Now the eight
  Zonal champions play ONE round among themselves (phase `"epiregional"`, right
  after `"zonal"` in `POSTSEASON`, before recovery; paired 1v8 on `seed_atr`
  among the eight, higher seed hosts, each dual a named unit off the NCAA
  `regions.LEAGUE_NAMES` pool — "Cascade Epiregional"). All eight stay in State.
  Bye lines 1-8 = the four winners + the best four of EVERYONE ELSE on the seeding
  ATR (a losing champion included), ordered 1-8 on ATR among themselves — a win
  guarantees a top-EIGHT line, never top-four; 9+ on ATR whatever the door in.
  ‼️ `seed_atr` (`SEED_ATR_TOSS_WEIGHT` 0.6 / `SEED_ATR_WIN_WEIGHT` 0.4, a z-score
  blend WITHIN the class-gender field) is a SECOND formula beside `atr` (0.5, the
  Conference pools) on purpose — retuning that one moves the recovery ladder.
  ‼️ THE DRAW'S SHAPE IS UNTOUCHED: `run_state(champions=STATE_BYES)` keeps 8
  single byes in a 24, 8 double byes in a 40, none in a 32 (placement only). All
  eight bye lines carry the SAME bye — "four single byes" for the merit four in a
  40 would break the halving. Archived under its own key `epiregional` and rendered
  as its OWN PANEL on the bracket page, never a tree column (four duals → four
  placements is not a halving). `play_dual` CREDITS the round to the record, so a
  test pre-computing an order must do so BEFORE playing.
- **‼️ THE STATE SPECIALS ARE THE ROAD'S REQUIRED FINAL ROUND (owner rule
  2026-08, superseding the reconciliation-only design —
  `jhsaa._state_specials_round`).** The data showed losing-record teams reaching
  the playoffs through the Conference's automatic access, so **Conference
  winners no longer qualify for State** — they advance to the Specials and must
  each beat a CHALLENGER for the berth. The rule, exactly:
  `bids = len(conference_winners)`; challengers = the `bids` best
  **REGULAR-SEASON** teams (reg-season win % → reg-season wins → ATR, and the
  ranking must NEVER see postseason results — `_reg_season_record` filters on
  `phase not in POSTSEASON`) drawn from the **ENTIRE classification** — anyone
  not already qualified and not a Conference winner, wherever or WHETHER they
  were eliminated (a great season that never reached the road outranks a deep
  run with a worse one; do not restrict the pool to a postseason round). One
  dual per bid, **seeded best-vs-worst** (best challenger plays the weakest
  Conference winner by ATR, the winner hosts, deliberately NO rematch repair —
  the pairing IS the seeding); every winner is a normal State qualifier, every
  loser finishes at **"Specials"**. Zonal champions, Semi-State and Divisional
  qualifiers (Super Regional winners on the fixed 24) stay automatic;
  Conference/Semi-Conference STRUCTURE is untouched — only the qualification
  consequence moved. Bids derive from the ACTUAL Conference winners, so the
  arithmetic closes any field size by construction: 8+12+6+**6** = 32,
  8+12+6+**14** = 40, 8+8+4+**4** = 24 (pinned by
  `test_bids_derive_from_conference_winners_at_every_shape` off
  `recovery_shape` itself, never retyped).
  - **`jhsaa._state_specials` stays behind it as the EMERGENCY reconciliation**,
    only if the played round still leaves State short (the Conference itself
    under-delivered winners, or a tiny world ran dry): the original
    `2·missing`-latest-eliminated rule, its pool now including the Specials' own
    losers, its games MERGED into the one `state_special` arc (a phase is the
    archive's identity for an event). At real size the road + Specials always
    fill the field (verified, three full seasons both genders + a salt), so the
    "State starts short" warning still means a broken fixture. A dry challenger
    pool direct-admits the unpaired Conference winners loudly (the `sc_head`
    idiom) — a short State field is the one outcome worse than an uncontested
    berth.
  - **A field that fits one bracket plays one bracket** (`run_state`): the
    qualifying expansion fires ONLY when the padding byes would OUTNUMBER the
    champions (`size − field > c`) — a 32 is simply 32→16→8→4→2 with the Zonal
    champions as the top 8 SEEDS (owner: "32 can happen with no byes"), never
    three Octofinals columns. The champions' privilege is the SEEDING; a
    24-field's byes are a consequence of its shape.
  - Phase `"state_special"`; finish string **"Specials"** (`STATE_SPECIAL_FINISH`,
    owner — never the event heading), superseding whatever rung sent a team in,
    for Conference winners and challengers alike (a challenger from outside the
    road gets its only postseason row here); duals numbered STATEWIDE per season
    from 1 (`renumber_state_specials`, the Divisions' pattern, at the world
    rung). `tests/test_jhsaa_state_specials.py` +
    `tests/test_jhsaa_state_draw_shapes.py` (every field size 17-40 rendered
    through the real bracket pipeline: no team ever byes twice running, every
    column halves).
  - **‼️ THE SPECIAL CHALLENGERS — a bridge round in FRONT of the Specials,
    and IT ALWAYS CONVENES (owner rule 2026-08, "there should always be
    challenger specials"; `jhsaa._special_challengers_round`).** Every season,
    in every class, the WEAKEST formula-selected challenger seats are defended
    on court — `CHALLENGE_SLOTS_DEFAULT` 2 duals, FOUR in the 40-field classes
    (`CHALLENGE_SLOTS`; currently 8A/9A — the wider valve is a property of the
    big-field shape, a 40 Conference sends 14 to the Specials vs the 32-shape's
    6, and MOVES with it: 3A/4A carried it at 40, dropped to 2 at 32, 8A/9A
    inherited it going back up). **The rule is two lines and has NO conditions
    of its own**: the `slots` WEAKEST selected challengers — the teams that
    would otherwise take direct entry on the formula's last rows — defend
    against the `slots` BEST teams outside the pool, which are simply the next
    names down the SAME `_challenger_key` ranking (reg-season pct, wins, ATR)
    the challenger cut was drawn on — with ONE priority on top: **district
    champions who lost early are reconsidered ahead of the rest of the field**
    (owner rule 2026-08), ordered among themselves by that same ranking. A
    PRIORITY, not a gate: once the champions are used the seats carry on down
    the list, and a champion still has to win the dual. That, plus the
    PROTECTED Regionals entry and their existing first tier in the
    Semi-Conference pool, is the WHOLE of what a district title buys — never a
    berth. Pairing: best contender vs weakest seat,
    holder hosts, no rematch repair; the winner holds the seat INTO the
    Specials.
    ‼️ **NO ELIGIBILITY GATES — three drafts added them, all retired** (owner
    rule 2026-08: "just leave it to anyone who qualifies … it's not as
    conditional as you kept gating it to be"). A postseason-entrants-only
    rule, a top-24-rank / .700-TOSS / district-champion FORMULA screen, and a
    sub-.500 exclusion each shipped and each broke the round — the last one
    invisibly, because **the challenger cut already takes the best
    non-qualified teams by record, so the pool BEHIND it is the weak tail of
    the class by construction**. Measured on the real 2058 export: a sub-.500
    screen left ZERO contenders in 3A-9A/Group 1/Group 2 while 1A/2A/Group 3
    (smaller fields, so fewer teams qualified away) played theirs normally —
    the round fired in some classifications and not others with nothing in the
    data to explain it. Ranking alone is the screen; a gate on top of a
    ranking that already sorted for quality only removes bodies. **ZERO extra berths** — Conference winners' seats are never
    contested and the Specials field never grows; do not "widen" it into a
    loser's bracket. Phase `"special_challenger"` (between `conference` and
    `state_special` in `POSTSEASON` — shape, freeze, TOSS exclusion, calendar
    lane all fall out of membership); finish **"Challengers"**
    (`SPECIAL_CHALLENGER_FINISH`) for both losers; chip **CHALLENGE**;
    title-board column CHAL; units "Challenge N" statewide
    (`renumber_special_challenges`); the arc's `field` is SEED order
    (`_jh_seeds` labels by index — holders first, then contenders). Archived
    per group, `.get` for older seasons. Seeded on blake2s, never `hash()`.
    `_select_challengers` feeds `_state_specials_round` its challenger list as
    a PARAMETER — the bridge reorders that list, so it cannot live downstream
    of the selection. `tests/test_jhsaa_special_challengers.py`;
    `docs/AAR-jhsaa-special-challengers.md`.
- **‼️ THE NON-PUBLIC TEAM CHAMPIONSHIPS — 10B / 11B (owner rule 2026-09,
  `jhsaa.road_group` / `NONPUBLIC_GROUPS` / `ROAD_GROUPS` / `nonpublic_era`,
  `docs/AAR-jhsaa-nonpublic-team-championships.md`).** Private programs stay in
  their league class for EVERYTHING but the team-championship road — league,
  district honours, TOSS, All-State/District/Region, individual flights, JV all
  read `School.group` — and from `nonpublic_era()` leave the public bracket to
  play the SAME full ladder onto a 24-team State in 10B (enrollment ≥ 550) or 11B.
  ‼️ **`NONPUBLIC_PLAYUP` IS EMPTY AND THE CODIFIED RIVALRY IS GONE (owner rule
  2026-10).** Condotti Vanguard Academy and Romero-Finniski were pinned to 10B by
  name AND welded together by the one entry in `import_jhsaa.RIVALRIES` /
  `jhsaa.RIVAL_OVERRIDES` / `districting.json["rivalries"]` (`keep_rivals` on every
  redraw), and that special casing kept landing them ALONE in a two-team 10B
  "Sunkist League" on the owner's save when no other program ever had the
  problem. They are ordinary privates now — the 550 cut, the cycle, the derived
  town rivalry, like everyone else. Never put a name back in any of the four.
  ‼️ **FORMATS (owner rule 2026-09): 10B's road plays 4S/5D (`WIDE_GROUPS`), 11B's
  plays its league 3S/4D through the postseason (`LEAGUE_SHAPE_GROUPS`, 6A's
  continuity pilot).** Both keep the universal 5S/2D early window and the 1S/4D TOC,
  and a showcase either HOSTS plays its own road shape. ‼️ 11B was on the bare 1S/4D
  DEFAULT and nobody had decided that — it was what fell out of putting 10B in
  `WIDE_GROUPS`; the owner moved it when asked what the two classes were set to play.
  10B's 4S/5D is likewise an agent's inference ("most of 10B is 7A-9A privates")
  that was written into the code AS AN OWNER RULE and is corrected in place: it
  stands, and it is open, because 10B's membership is an enrollment cut at 550 and
  4S/5D was chosen for the association's DEEPEST classes. Membership in the tuple is
  the whole change in both cases — `_arrange_postseason` dispatches on the FORMAT
  (`n_singles == 1` → `_arrange_state`, else `_arrange_wide`), so the anti-stacking
  arrangement follows the shape with no list to join, and `jv_postseason_cut` did not
  move for 11B because the league's eleven already dominated 1S/4D's nine. Neither
  class has a committee or metas;
  the TOC is a byeless SIXTEEN: fourteen champions plus the two **TOC Qualifier**
  winners (JHSAA rule 2026-09, `TOC_QUALIFIER_PAIRS`: **9A v 10B and 8A v 11B**
  State runners-up — public against private, owner rule 2026-10, replacing 9A v 8A
  and 10B v 11B, which 10B and 9A won 14 and 10 times of 16; see
  `docs/AAR-jhsaa-toc-qualifier-pairings.md` — one dual each, phase `toc_qualifier`; a qualifier LOSER is treated
  like every other TOC entrant — State finalist honour PLUS a TOC appearance with
  finish "TOC Qualifier", place field+1, no seed (owner reversed the "not a TOC
  appearance" draft); every "is this the TOC" branch reads `TOC_PHASES`, never
  `"toc"`). ‼️ **THE TWO QUALIFIER WINNERS ARE ALWAYS THE LOWEST TOC SEEDS (owner
  rule 2026-10, `jhsaa.toc_seed_order`)** — 15 and 16 whatever their TOSS (they
  were floating to 7-10), passed to `run_toc(qualifiers=)` apart from the
  champions; and each class champion is POWER-PROTECTED from its own runner-up
  until the final: the qualifiers are dealt to the 15/16 seat opposite their own
  champion, and if both champions share a half the CHAMPION swaps with its mirror
  seed (one line), never the qualifier. See the TOC Qualifier addendum of
  `docs/AAR-jhsaa-nonpublic-team-championships.md`. `run_season` re-deals `by_group` into `road_by_group`
  after the regular season; a private league champion's PROTECTED seat goes to
  the league's best public finisher (the filtered list's `ts[0]`). ‼️ 10B/11B are
  NEVER in `GROUPS` (no leagues, talent row, roster band or awards slate) and
  ALWAYS in `ROAD_GROUPS` — the championship loops, the renumbering helpers, the
  archive's road keys, the TOC and the Championship-page rails iterate that —
  and so do the Rankings page and the class hub: `jhsaa_group_ranking` POOLS a
  Non-Public class's members (the archive's `road` map) from their league-class
  rows and re-ranks on the archived TOSS, nothing recomputed (owner question
  2026-09).
  ‼️ A reader resolves a private's bracket class through `world.jh_road_group(arc,
  school, league_group)` (the archive's `road` map), never off its standings row
  alone: `_season_row` keeps `group` (league) and adds `road_group`. `play_dual`
  shapes a ROAD dual from `TeamSeason.road_group`, because a Non-Public bracket
  pairs 7A and 1A privates and "wider card wins" would otherwise decide by
  accident. Membership expansion (33 added, 15 switched on) went through
  `scripts/jhsaa_nonpublic_expansion.py` — ‼️ redraw with `app.jhsaa_districting`,
  never the importer's `draw_districts`, which scattered the 2052 affiliate
  leagues. `tests/conftest.py` keeps the split OFF for every suite;
  `tests/test_jhsaa_nonpublic.py` opts in.
  ‼️ **A PRIVATE IS NEVER ON THE PLAY-UP PATH (owner incident 2026-10, the two-team
  "11B Sunkist League" that survived every map repair).** `load_schools` overlays
  the play-up LEAGUE map on the repaired rows, and a stale per-save `jhsaa_playup`
  override for Condotti/Romero-Finniski routed both into the nearest 8A league by
  NAME while they stayed in 11B — a league no row carried, so `ensure_nonpublic`
  could not see it. `_plays_up_row` returns None for a Non-Public `group` and the
  loader reads a private's league from the row alone. When a league exists that no
  row carries, look at what `load_schools` ADDS, not at what wrote the rows. See the
  2026-10 addendum of `docs/AAR-jhsaa-nonpublic-team-championships.md`.
  ‼️ **THERE ARE NO PODS — 10B/11B ARE ORDINARY CLASSES (owner rule 2026-10,
  supersedes the pods of 2026-09 and the league-class reading above).** A private's
  `group` IS 10B/11B in `schools.json` and its district is a LEAGUE drawn exactly like
  every public class's — `jhsaa_districting.redistrict`, the same `district_count` and
  cap, over the programs that sponsor a team; public leagues are publics only. The
  owner-drawn `POD_MAP`, `POD_CAP` and `pod_nonpublic` are GONE. ‼️ **THE SPLIT IS A
  STANDING RULE APPLIED ON EVERY LOAD** (`jhsaa_districting.ensure_nonpublic`, from
  `jhsaa._rows()` after the consolidations): a private found in a public group moves to
  its class (the league it sat in becomes its old league), a Non-Public league under
  `min_district_size` sponsoring programs or wearing a PUBLIC league's name redraws the
  class, and the file is rewritten. The owner's real save played 2029 and 2030 on a map
  an old committed cycle had written back over the split — most privates back in public
  leagues, 11B boys' leagues of three, and Condotti/Romero-Finniski (the one codified
  rivalry pair, so the inevitable leftover) alone in a two-team 10B "Sunkist League",
  an 8A name — and those archives stay as played. A healthy file is a no-op (pinned by
  the idempotency check in the script's own run). `scripts/jhsaa_nonpublic_leagues.py`
  is the forced redraw. Standings, league titles, All-District, the individual flights
  and JV are the class's own; the slate is **All-State / All-Region / All-District,
  named and sized exactly like every other class** (owner rule 2026-10 — the 2026-09
  two-team "All-Star" slate was an agent's mistake; `slate_label` now says All-State
  for every class and `AS_TIERS` carries no Non-Public entry). Each private keeps an
  `old_group`/`old_league` (the public league it would sit in). ‼️ **THE OLD-LEAGUE
  FIXTURES ARE RETIRED (owner rule 2026-10)** — a private used to play every public
  in it once; 6-12 such duals against a 6-8 allowance, deducted before the early
  share was cut, left ~80% of privates with NO early 5S/2D window (they opened in
  league play). `_old_league_pairs` is unwired; a private schedules like any program.
  `redraw_classes` resets the old league at every realignment by lending the private
  into the draw; `jhsaa_reclass._move` never moves a private's `group`, and
  `rc.reapply` never touches a private's group or league. A public league the split
  left thin is FOLDED into its neighbour by a standing rule in `districting.json`
  (`consolidated_leagues`), applied by `_rows()` after the re-apply and dropped from
  the naming bank. See the AAR's addenda.
- **‼️ ONE LADDER, THREE BERTH SHAPES (owner spec 2026-08 — supersedes the
  fixed-24 section below, which is kept for the seasons archived under it).**
  Every class runs the SAME rungs — Areas → Sectionals → Wards → Regionals →
  Zonals → Super Regionals → Semi-State → Divisionals → (Semi-Conference) →
  Conference → **State Specials** → State — and only the counts change:

  | field | Zonal | Semi-State | Divisional | Specials |
  |---|---:|---:|---:|---:|
  | 24 (1A, Group 3) | 8 | 8 | 4 | 4 |
  | 32 (2A-7A, Gp 1, Gp 2) | 8 | 8 | 8 | 8 |
  | 40 (8A, 9A) | 8 | 8 | 8 | 16 |

  Super Regionals award NO berths (they qualify for Semi-State), and the
  **Conference is always the round that FEEDS the Specials** — its winners
  play for those last berths, they never enter State directly. Three rules
  produce every row: Semi-State is exactly the Super Regional winners plus the
  Zonal losers (no readmission — the Super Regional losers are readmitted a
  rung later, into the Divisionals, which is what makes both rounds the same
  size); the Divisionals take AT MOST one Zonal-champion-sized block, their
  field **RESERVED HALF AND HALF** between the two tiers (best half of the
  Semi-State losers + best half of the Super Regional losers — ‼️ ranked as one
  list instead, strict tier priority filled all 8 slots at a 24 field with
  Semi-State losers and cut the Super Regional losers out of the round
  entirely, which is invisible at 32/40 where both tiers are 8 and all 16
  fit); the Conference absorbs the remainder. Semi-State used to run on a
  `ceil(4·berths/3)` floor that pushed 12 of a 32's 24 recovery berths through
  one rung — owner: "having that many teams get through via semi-state doesn't
  make any sense." Pinned by
  `test_bids_derive_from_conference_winners_at_every_shape`.
- **‼️ 1A CROWNS ON A FIXED 24-team shape — RETIRED 2026-08, kept for the
  archive** (`_recovery_24` is no longer wired; the row above is what 1A and
  Group 3 now play, and its berths come from Semi-State rather than Super
  Regionals). What follows describes seasons archived before that. (owner
  rule 2027-08; 2A left it in the 2033 realignment).** 1A and 2A used to share one
  combined "2A-1A" group (neither cleared the 76-sponsor floor the dynamic
  Semi-Conference needs on its own), then crowned separately on this shape. **2A
  now plays the standard ladder** — the realignment took it to 95 programs, 95
  girls'/87 boys' sponsors against the 76 floor, and the owner's rule is that its
  playoff "mirrors every other classification"; 1A is the only A-class left on
  the 24 (with Group 3). ‼️ **The FIELD is what actually routes a class here**
  — `state_field_size(group) == 24` selects `_recovery_24` — and 2A's stayed 24
  for two years after this paragraph said it played the standard ladder, so it
  did not: the owner moved it to **32 in 2026-08**, which is the change that
  made the sentence true. When a class's ladder is meant to move, move its
  `STATE_FIELD` entry; nothing else dispatches.
  `jhsaa._recovery_24` is a DIFFERENT, non-dynamic wiring, not
  `_recovery` fed a smaller number — but **the Zonal-champion guarantee is
  UNCHANGED here, same as every other class**: an early design retired it for
  1A/2A only (Zonal win = advancement only, no automatic berth), shipped, was
  playtested, and was explicitly rejected by the owner — do not reintroduce
  that version. **Zonal champions are still 8 automatic State berths, seeded
  1-8** exactly like the other seven classes; only the RECOVERY ladder
  underneath them is re-plumbed:
  ```
  Zonal 16 (Regional winners) -> 8 winners AUTOMATIC state berths, 8 losers -> Super Regional
  Regional losers (16), split by PRIORITY: district-champion losers first
    (best-TOSS if >8), then highest-TOSS others, until 8 -> Super Regional
    (the "preferred" 8); the other 8 -> Semi-State directly (the "held-back" 8)
  Super Regional 16 (8 Zonal losers + 8 preferred Regional losers)
    -> 8 qualify, 8 losers -> Semi-State
  Semi-State 16 (8 held-back Regional losers + 8 Super Regional losers)
    -> 8 -> Divisional, 8 -> Semi-Conference
  Divisional 8 -> 4 qualify, 4 losers -> Conference
  Semi-Conference 8 -> 4 winners -> Conference (no berths)
  Conference 8 (4 Divisional losers + 4 Semi-Conference winners) -> 4 qualify
  8 (Zonal) + 8 (Super Regional) + 4 (Divisional) + 4 (Conference) = 24
  ```
  This gives district champions the strongest recovery protection (first claim
  on Super Regional slots) WITHOUT an automatic State berth — they still have
  to win. `_recovery_24` returns only the 16 EARNED qualifiers; the caller adds
  the 8 automatic Zonal champions using the SAME seeding code every other class
  uses (`zc + rest, champions=len(zc)`) — there is no 1A/2A-specific branch in
  the State-seeding loop, only in the recovery loop.
  Every round size is a FIXED function of `PROTECTED`/`WARD_FIELD` alone, never
  of sponsor count — so `sponsor_floor` for these two is just `PROTECTED +
  WARD_FIELD = 48`, not the dynamic 76-body formula. `run_state` needed NO
  changes: a 24-field with `champions=8` already selects the plain single-draw
  branch (seeds 1-8 bye, 9-24 play in), never the Qualifiers-Round expansion.
  District-champion `PROTECTED` entry at Regionals is unchanged. See
  `docs/AAR-jhsaa-1a-2a-classification-split.md`.
- **‼️ 8A/9A'S ROAD TO STATE PLAYS 4S/5D — NINE POINTS (owner rule 2070,
  `jhsaa.WIDE_GROUPS`, `docs/AAR-jhsaa-8a-9a-4s5d-postseason-pilot.md`) — AND 7A
  JOINED THE PILOT (JHSAA-approved, owner rule 2026-09: `WIDE_GROUPS` is now
  `("7A","8A","9A")` and membership is the whole change; `CHALLENGE_SLOTS` does NOT
  move with it — the 4 contested seats are a property of the 40-team State field
  and 7A's is still 32. See `docs/AAR-jhsaa-partner-continuity-and-7a-pilot.md`).** 4S/5D
  REPLACES 1S/4D for those two classes from the end of the regular season on — the
  whole road, the Specials, the Challengers, the Epiregional and State — and takes
  the **early non-district window** with it (that window's job is rehearsing the card
  you must win with, so it was the one other block that had to move; it was the last
  5S/2D in the association). Fourteen on court. **The TOC stays 1S/4D**: it fields
  every class's champion at ONE shape, so an 8A/9A champion reverts to nine there
  (the 1A carve-out, same reason, same `phase != "toc"` branch). The league season
  (3S/4D), the showcases (1S/4D) and the individual state tournaments (3S+3D, which
  read no dual format at all) are UNTOUCHED. Nine is odd, so it cannot tie and no
  tie-break was added; there is no clinch, so all nine are played. There is **NO
  YEAR GATE** — the 2070 date is for the record, not a branch (owner: explicit).
  Chosen on a five-season backtest of every 8A/9A State qualifier: the pilot flips
  the field from top-heavy to deep (depth correlation +0.561 → +0.683, top-player
  +0.586 → **+0.465** — adding singles courts DILUTES the ace rather than
  concentrating power, which is the opposite of the stated fear), at a measured cost
  of 15.4% of state participants having under five matches, accepted as stated and
  compensated for NOWHERE.
  - **‼️ IT IS THE FIRST PILOT WHERE THE TWO SIDES OF A DUAL CAN WANT DIFFERENT
    CARDS, so a dual's shape is resolved from BOTH (`jhsaa.shape_group`).** Every
    earlier pilot was postseason-only and a bracket never crosses a classification,
    which is why `play_dual` read the HOME side's group and said so. The early window
    pairs within one classification EITHER WAY, so 8A-vs-7A is a real pairing: read
    off one side, the 7A team dresses ELEVEN for a fourteen-court dual and
    `_squad`/`_slot_players` WRAP rather than raise (deliberate, so a short side
    degrades instead of 500ing) — the same players on two courts, a plausible box
    score, nothing raised. **THE WIDER CARD WINS, it does NOT fall back** (owner
    rule 2070): every program in this association carries the bench for nine courts
    (7A/6A band 19-22, `ROSTER_FLOOR` a hard 16, against fourteen on court), so a 7A
    team meeting an 8A one in the early window plays 4S/5D — forcing the dual down
    to 5S/2D would defend a roster constraint that does not exist here. Resolved
    ONCE and threaded to both lineups, squads, slot resolutions and credits —
    nothing downstream may read a side's own group again.
  - **‼️ ONE FLIGHT NAME, TWO PRICES — so the weight table is PER DUAL
    (`FLIGHT_WEIGHTS_4S5D`, `flight_weights(phase, group)`).** The association
    re-priced the whole card (owner's numbers): S1 and D1 **2.00**, then 1.00 · 0.80
    · 0.65 · 0.45 · 0.30 · 0.20 · 0.10, max **7.50**. S1 is therefore worth 2.00 here
    and 1.00 in every other JHSAA shape, which one `compute_ratings(weights=)` cannot
    describe — a dual may now carry its own table under a `"weights"` key. It
    composes for the reason the three existing shapes already share one TOSS table:
    `rating._flight_score` normalises by the weight CONTESTED per dual, so a table's
    absolute scale never reaches the rating. Resolve it from `shape_group`, never the
    home side. **`D5` must be weighted** — an unrecognised flight RAISES, by design.
  - **‼️ THE AWARDS SCALE IS NOT THE DUAL'S SCALE.** A résumé is compared ACROSS
    classifications (All-Region is region-wide and class-blind), so the raw prices
    would hand every 8A/9A postseason appearance twice a 7A one's credit for the same
    court on nothing but arithmetic. `jhsaa_awards._weight` normalises by the table's
    top court — the association's ORDERING is its decision, its SCALE is a property
    of the card — and the ordinary table's max is 1.00, so every other class is
    untouched to the last bit. `FLIGHT_WEIGHTS` carries a `D5` 0.05 for the same
    reason: a bare `.get(slot, 0.25)` priced the nine-court card's LAST court above
    four of its others.
  - **The arrangement is ONE mechanism at a third width** (`_arrange_wide`): pool the
    top `n_singles + 2`, pick `n_singles` for singles, the other two are D1 — 1S/4D
    pools three, 1A pools four, this pools SIX. The best player is NOT pinned to S1.
    1A's arranger delegates to it. The FREEZE needed nothing: `_postseason_nine`
    already stored the full ladder and sliced per phase, which is what lets one order
    dress fourteen on the road and nine at the TOC.
  - **‼️ THE JV *PLAYOFF* CUT MOVES; THE JV *SEASON* CUT DOES NOT** (owner rule
    2070). `jv_pool` stays rank #12 down for EVERY class, 8A/9A included — the JV
    league season is staffed off the varsity eleven and the pilot does not touch it.
    Only the JV state tournament's eligibility freeze moved, cut below the varsity
    playoff lineup (`jv_postseason_cut`). ⚠️ SUPERSEDED (owner rule 2026-10): JV team
    state now reads the REGULAR-SEASON cut (`jv_pool`, see the JV Team State
    bullet); `jv_postseason_cut` survives only as the JV INDIVIDUAL events' rank
    guard.
- **‼️ 6A KEEPS ITS LEAGUE 3S/4D THROUGH THE POSTSEASON (owner rule 2026-09,
  `jhsaa.LEAGUE_SHAPE_GROUPS`, the format-continuity pilot —
  `docs/reports/REPORT-jhsaa-6a-state-format-study-2079.md`, the 2079 companion
  report and `docs/AAR-jhsaa-6a-format-continuity-and-record-over-expected.md`).**
  The road, State and a 6A-hosted showcase play `FORMATS["regular"]` (eleven on
  court all year); the TOC stays 1S/4D like every pilot's entrant. Membership is the
  whole change — **11B joined it in 2026-09** (see the Non-Public bullet). ‼️ The postseason ARRANGEMENT is `_arrange_wide` (top five pooled for
  three singles seats + D1), NOT the league's doubles-forward fixed allocation: the
  Order of Ability binds in the postseason, and `jhsaa_awards.FLIGHT_S2S3_REGULAR`
  deflates S2/S3 only under `phase == "regular"`, so a #10 seated at postseason S2
  would be credited as a genuine No. 2. Measured before deciding: 3S/4D at State runs
  60-63% one-point in even duals against 1S/4D's 68-70% — the seven-court band —
  which the owner accepted for the continuity test. Pinned by
  `test_6a_keeps_its_league_format_through_the_postseason_but_not_the_toc`.
- **‼️ 1A'S ROAD TO STATE PLAYS 2S/3D — a PILOT, scoped three ways (owner rule
  2026-08, `docs/AAR-jhsaa-1a-2s3d-postseason-pilot.md`).** `dual_format(phase,
  group)` / `lineup_need(phase, group)` / `_arrange_1a_postseason`. 1A alone, its
  ROAD ONLY (Sectionals→State), postseason only. Read the shape through
  `dual_format(phase, group)`, never `dual_format(phase)` — the bare call resolves to
  1S/4D and is now a WRONG ANSWER for a 1A postseason dual.
  - **‼️ `POSTSEASON` IS NOT THE RIGHT SET — it contains `"toc"`.** The Tournament of
    Champions fields every class's champion at ONE shape, so 1A's entrant plays it at
    1S/4D like everyone else (owner: "1A just goes back to 1/4 for TOC"). The branch is
    `phase in POSTSEASON and phase != "toc"`.
  - **The REGULAR SEASON and the SHOWCASES are untouched, 1A included** — owner: "3/4
    is fundamentally contained within 2/3 so a coach can see it without any tweaks". A
    1A coach already manages three singles courts every league dual.
  - **‼️ THE ANTI-STACKING RULE IS ONE MECHANISM, GENERALISED — not a second regime.**
    The top N of the frozen order are consumed by the singles seats PLUS D1 and the
    coach picks which of them plays singles; **the best player is NOT pinned to S1**
    (a team may pair #1 into D1 and start #2 or #3). 1S/4D pools the top THREE and
    picks ONE; 2S/3D pools the top FOUR and picks TWO. `_arrange_state` already
    implemented the general rule and needed NO change. Do not "fix" the pilot to pin
    S1 — that draft was written and explicitly corrected.
  - **The freeze stores the FULL ladder**, sliced per phase — that is what lets 1A's
    road dress eight and its TOC entry nine off ONE frozen order. A fixed-length
    freeze would force a re-freeze for the TOC, i.e. the mid-postseason re-rank the
    rule forbids.
  - **‼️ `_slot_players` MUST be told the shape its side was DRESSED with** (the JV
    season's trap, second instance): without it a 1A postseason D-slot resolves
    against 1 singles instead of 2 and names the WRONG PLAYERS in the box score,
    the award résumés and the archive, raising nothing. `_credit` takes `opp_group`
    for the same reason.
  - `FLIGHT_WEIGHTS` needed nothing (S1/S2/D1-D3 all already weighted; TOSS
    normalises by weight CONTESTED per dual). `ROSTER_FLOOR`/`jv_pool` key off the
    REGULAR shape and are untouched.
  - **Measured** (`scripts/jhsaa_1a_format_pilot_calibration.py`, 179 programs ×
    20 trials): the format decides **~27-30% of evenly-matched duals** (same winner
    only 70-73%) while mismatched duals agree 85-90% and the upset rate moves ≤3
    points — it flips close matches without making the association chaotic. Cost: the
    postseason roster drops 9→8, and for **71% of programs the cut player is within
    2 OVR** of dressing. The new S2 goes to the #2 player 79% of the time, #3 20%.
  - **‼️ THE NAILBITER RATE IS A FEATURE, NOT A CAVEAT (owner, 2026-08).** An
    evenly-matched 1A dual lands **3-2 ~70% of the time under BOTH formats** — a
    five-point shape in a flat field is coin-flip-adjacent by construction, and that
    is the juice a 24-team 1A bracket is meant to have. A draft filed this under
    "noise" and buried the most characteristic number in the study.
  - **‼️ CLOSENESS COMES MOSTLY FROM COURT COUNT** (owner preference "I prefer the
    1/4 format over something more traditional", MEASURED —
    `docs/reports/REPORT-jhsaa-dual-shape-competitiveness.md`). Five-court shapes
    finish on ONE court **61-73%** of the time, seven-court shapes **58-60%**, and
    every seven-court shape sits in that band whatever its composition; holding
    doubles share fixed and changing only court count moves it **8-13 points**. A
    dual is an average over its courts and fewer courts average less. **Doubles share
    is a REAL SECONDARY term** — ~6-10 points across a full 80%→0% sweep at five
    courts (girls 68/73/70/65/63, boys 67/67/62/62/61). **That is why 2S/3D was the
    only workable pilot shape**: it holds five courts while adding the singles seat,
    2S/4D and 3S/3D are six courts and can TIE (no tie-break exists, by design), and
    anything at seven gives the closeness up — and it sits at/near the PEAK of that
    curve. **3S/2D**, the classic American format, is 70%/62% (G/B) and dresses only
    seven — legitimate, not adopted. Upset rate is flat across every shape (44-51%):
    shape buys CLOSENESS, not chaos.
    ‼️ **TWO measurement traps, both of which shipped a confident wrong answer once.**
    (1) That report's first run included EVEN-court shapes: at an even court count
    `margin` has even parity, so `margin <= 1` silently stops measuring "decided by
    one court" and starts measuring TIES — and an even dual also trips `winner = 0 if
    points[0] > points[1] else 1` (the `jv_outcome` trap). Compare only ODD shapes.
    (2) Its first conclusion was "doubles share is irrelevant", generalised from a
    SEVEN-court sweep spanning only 57%→14% — which is genuinely flat. The full
    five-court sweep (80%→0%, which needed 3S/2D and 4S/1D) reversed that qualitative
    claim. **Do not state a conclusion wider than the range you swept.**
  - **‼️ THE BOYS/GIRLS SPLIT IS THE FIELD, NOT THE FORMAT.** Boys' 1A is stronger
    AND more spread (top-9 mean OVR 42.09 vs 38.52, sd 4.64 vs 4.27, p90−p10 12.11
    vs 10.78 — the good programs separate; girls are flatter *by design*). So 2S/3D
    has MORE leverage in girls' 1A: mismatched duals agree 85% (girls) vs 90%
    (boys), upsets 16% vs 10%. Never read a gender gap in a future run as a format
    regression without checking the strength distribution first.
  - **‼️ A CALIBRATION SEED MUST BE A STABLE DIGEST, NEVER `hash()`** — Python salts
    str/tuple hashes per process, so a `hash()` seed moved concordance 8 points and
    upset rate 16 between ordinary runs, with nothing looking wrong. Use `blake2s`,
    the idiom this module already uses. And a calibration must call the SHIPPED
    functions, not a reimplementation — the two drift silently.
  - **‼️ AND ONE SEED PER PAIRING IS NOT A SAMPLE.** Determinism is necessary, not
    sufficient: the reproducible one-trial run still reported a gender divergence in
    the nailbiter rate (boys 81→53%, girls 63→72%) that **does not exist** — gone at
    20 trials (70→68%, 67→70%). It looked like a census because it covered every 1A
    program; it was exhaustive over PROGRAMS and a single draw over OUTCOMES. **When
    the quantity is a rate over simulated results, the sample size is the number of
    DUALS, never the number of teams.**
- **‼️ A DISTRICT DUAL PLAYS ITS CLASS'S STATE FORMAT (owner rule 2026-10,
  `jhsaa.dual_format(..., district=True)` / `district_format` / `district_need`,
  `docs/AAR-jhsaa-district-plays-the-state-format.md`).** The district title is what
  qualifies and protects a program on the road, so the league season is where a
  class plays its own championship format: **4S/5D** 9A/8A/7A/Group 1/10B ·
  **6S/5D** 5A · **3S/4D** 6A/11B · **1S/4D** 4A/3A/2A/Group 3 · **2S/3D** 1A ·
  **3S/3D** Group 2. Invitationals (every other regular-season dual — rivalries,
  the challenge) stay **3S/4D**, the early window stays **5S/2D**,
  showcases play the host's State format, the TOC stays 1S/4D. Read the class's
  district format ONLY through `district_format(group)` — it IS `dual_format("state",
  group)`, never a second table.
  - **District duals stay `phase="regular"`** — the phase is the archive's identity
    for an event. So `phase` alone no longer names the shape: `play_dual` threads
    `district` to `_lineup`, `_credit`, the archive row (`district` was already on it)
    and `rating_duals` → `flight_weights(..., district=)` (a 9A league dual rates on
    `FLIGHT_WEIGHTS_4S5D`). The résumé log gained a SEVENTH field (`district`) so the
    awards price an appearance on the table it was played at; appended last, read
    with `*_` (the individual championships still write six).
  - **Lineup**: the regular-season branch of `_lineup` — LIVE ladder, participation,
    rest, rotation, captains — dressing `lineup_need(..., district=True)`, then
    arranged by `_arrange_postseason` at the shape (no Order-of-Ability freeze; that
    still binds from the first postseason dual). 6A/11B keep `_arrange_regular`.
  - **‼️ GROUP 2 DISTRICT DUALS CAN TIE** (3S/3D). Regular season → the JV ladder,
    then a TIE (`dties`, half a win in `district_pct`, `district_record` W-L-T).
    `world._wl` partitioned on the first hyphen and read "12-3-1" as 0-0 — fixed.
  - **Roster-facing readers key off the district lineup**: the preseason store's V1
    cut and the portal's projected V1 seat (`district_need`), and captains are drawn
    from the SMALLER of the district and invitational dressing groups.
    **`jv_pool` follows the district lineup too** (owner rule 2026-10, superseding
    the 2070 "the JV season cut never moves"): JV starts at #15 in the 4S/5D
    classes, #17 in 5A, #12 in 6A/11B, #10 in the 1S/4D classes and Group 2, #9 in
    1A. Measured at roster level: 16 of 82 girls' and 14 of 77 boys' 5A programs
    fall below `JV_MIN_SPARE` and field no JV; no other class loses one.
  - Analytics' "regular" card shape and the format profile's regular sample now read
    NON-district regular duals only (the invitationals' 3S/4D).
- **‼️ THE LEAGUE SEASON PLAYS 3S/4D, NOT 5S/2D (owner rule 2027-08, swapped).**
  ⚠️ Since owner rule 2026-10 this is the INVITATIONALS' format; a DISTRICT dual
  plays the class's State format (bullet above).
  `FORMATS['regular']`/`['early']` were swapped so the whole league year trains
  the postseason's doubles-forward shape, not just the early non-district
  window (which now plays the OLD 5S/2D card instead). The 3S/4D lineup
  ALLOCATION is fixed, never searched, **and it is the ladder (owner rule 2026-09):
  S1-S3 = exactly #1-#3, doubles pool = exactly #4-#11** — a coach's
  `maximize`/`balanced`/`traditional` strategy only decides how the fixed 8-player
  pool pairs into D1-D4, never who plays singles vs. doubles. ‼️ This REVERSED the
  2027-08 doubles-forward seating (S2/S3 = #10-#11, pool #2-#9), which made a league
  No. 2 singles the tenth-best player and forced an awards-only deflation
  (`jhsaa_awards.FLIGHT_S2S3_REGULAR`, now an EMPTY dict kept for its history) to
  stop All-State overrating the two weakest starters. Do not put #10-#11 back at
  S2/S3 without putting that deflation back with it. `doubles_rating` needed a real pair-synergy term
  (`engine.doubles._pair_synergy`) for the pairing choice to mean anything — the
  bare `(idx(a)+idx(b))/2` base is invariant across every partition of a fixed
  pool, so "best pairing" was previously undefined. ‼️ A COMPLEMENTARITY TERM
  MUST BE A CROSS TERM (`-(a1-a2)*(b1-b2)`-shaped), never two independent
  per-axis spreads summed — the first version used `max(sa,sb)+max(ra,rb)` and
  `|aa-ab|+|ca-cb|`, which score a lopsided pair (one player strong at
  everything, partner weak at everything) IDENTICALLY to a genuinely
  complementary pair, since neither knows which player owns which strength.
  Roster depth now scales by classification (`ROSTER_SIZE_BAND_BY_CLASS`, a BAND
  per class — 9A/8A 20-24 down to 1A 14-16, each program drawing one stable point
  in its band via `roster_size(classification, school_key, salt)`, same idiom as a
  recruiting budget band — same `ncaa.ROSTER_CAP` pattern, same talent metrics, not
  weaker filler) because 3S/4D dressing 11-of-12 left almost no bench.
  **`ROSTER_FLOOR` (**16** — the regular-season format's 11 distinct players PLUS
  `JV_MIN_SPARE` (5), raised from 12 for the JV season, owner rule 2026-08; it is
  ASSERTED as `lineup_need("regular") + JV_MIN_SPARE`, never a literal, so raising
  the smallest JV format without the floor fails loudly at import. ‼️ 15 would have
  changed NOTHING — it lifts the 12-14 rosters to 15 and leaves them, plus the 61
  girls'/42 boys' already AT 15, still one short of 11+5; it looks like a fix and
  moves zero programs. 16 takes JV participation to 100%) is a HARD floor UNDER that band, and
  there is NO CEILING: the band is a target `_freshman_class_size` draws around, real
  rosters run 12-36, and the transfer portal appends on top without a check. Both are
  deliberate — the owner reallocates talent by hand, and a big school rolling a deep
  squad is what makes moving players down the ladder worth doing. Do not clamp it.** — `_freshman_class_size` rolls each grade independently
  with real downside variance, so `build_roster` tops a short roster up to 11 by
  growing ONLY the current year's incoming freshman class (never grades 10-12,
  already fixed from a prior roll) — without it, a program that rolled thin across
  its four grades could and did drop below what a dual needs, forcing the same
  player onto two lines of one match at once. See
  `docs/AAR-jhsaa-roster-floor-and-depth-bands.md`. Grade
  distribution is no longer an even ~3-per-grade split — `_freshman_class_size`
  rolls ONCE per `(school, entry_year)`, so year 1 shows a naturally random
  class mix (four independent entry-year rolls) while every later year's growth
  comes ONLY from that year's own freshman roll; no non-freshman players are
  ever procedurally generated — a real sophomore/junior arrival is meant to be
  a TRANSFER (scaled from the college portal, not built yet), never a
  generation roll pretending to be one. See
  `docs/AAR-jhsaa-doubles-lineup-and-league-format.md`.
- **‼️ THE JV SEASON — every program fields one, concurrently (owner rule 2026-08,
  `jhsaa.play_jv_season`).** Measured on the real 2038 save, **40.8% of girls' and
  42.3% of boys' players finished a season on ≤5 matches** and 18-19% of SENIORS
  reached the college hand-off that way — ~750 a gender arriving on the recruit board
  at 0-0, because the league format dresses eleven of a median-19 roster. JV is where
  ranks #12-down play. Design + measurements: `docs/BRIEF-jhsaa-jv-and-varsity-2-
  feasibility.md`; lessons: `docs/AAR-jhsaa-jv-season.md`.
  - **ONE roster, ONE ladder, no JV squad.** `jv_pool(ts)` is literally
    `_order(ts)[lineup_need("regular"):]` — a SLICE of the one ladder, not a standing
    team, so it is porous for free (a varsity player who lost through the season has
    fallen past a JV player's seed and they swap, which the ladder already did).
    Nothing was added to make it porous; do not add anything.
  - **‼️ THE POROUSNESS IS NOT TEMPORAL — do not describe JV as a "daily slice".**
    `run_season` plays the ENTIRE varsity regular season, then the entire JV season, so
    `ts.records` is complete before the first JV dual and `play_jv_dual` credits nothing
    back: every JV dual of the year resolves `jv_pool` to the SAME ordering. The swap
    happens once, ahead of the JV season, not date by date within it — a JV dual dated
    12 April is staffed off the June ladder. This was written up as a daily re-cut and
    it never was one; a reviewer caught it. **Measured before re-deriving it:** reading
    the ladder 10% into the season instead of at the end moves **4.1% of the JV pool**
    (13 of 408 players, 42 programs), median rank change over a season **0 places**
    (mean 0.5, max 4) — small only because `coach_eval` is deliberately sticky
    (±`LADDER_SWING` 7 OVR, damped by evidence). ‼️ **The error scales with
    `LADDER_SWING`**: raise it and the shortcut bites, at which point the fix is to
    interleave `play_jv_season` with `play_regular_season`'s block seams (early → pass
    1 → mid-season → pass 2 → tune-up) rather than calling it once at the end.
  - **‼️ THE ELASTIC FORMAT IS THE WHOLE FEATURE, and the reason is arithmetic.** A
    FIXED JV format must be fielded by BOTH schools, so its reach is the PRODUCT of two
    roster constraints — measured as a share of real league dates where both sides could
    dress: 3S/4D **7-9%**, 2S/3D 32-36%, 2S/2D 61-64%, 1S/2D 78-79%. `jv_format(spare)`
    takes the THINNER side's spare, so there is no product and the condition collapses
    to "both sides have 5 spare" — 100% of programs with the floor at 16. Do NOT
    "improve" the table to a nicer fixed shape.
  - **‼️ THE TABLE IS ONE RULE, UNCAPPED**: `D = (spare + 1) // 3`, `S = spare - 2D`.
    `JV_FORMATS`' eight authored literals (5→1S/2D … 12→4S/4D) stay as the record of
    what was decided and an **import-time assertion pins the rule to them**, so the two
    cannot drift; past 12 it continues 14→4S/5D, 15→5S/5D, 17→5S/6D. No ceiling, and
    none is needed — the shape is always the SMALLER side's capacity, and only 2.0%
    girls'/3.3% boys' of real pairings exceed 4S/4D at all. **A table a rule reproduces
    is a rule with a cache in front of it** — check for that before extending an
    authored table by hand.
  - **‼️ `jv_outcome` NEVER READS `res.winner` — it is WRONG for any even-court dual.**
    `engine.dual` computes `winner = 0 if points[0] > points[1] else 1`, so a **level
    dual reports an AWAY win**. Every VARSITY format here has an odd court count and can
    never draw, which is exactly why that has always been safe and why it would have
    been silent: three of the eight JV shapes are even and 2S/2D is among the commonest.
    JV therefore has the association's first **ties** — points, then sets, then games,
    then a draw (~0.24% of JV duals; 21% of even-court duals are level on points).
  - **‼️ `world.jh_match_key` GAINED `level` AND FOUR CONSUMERS READ IT POSITIONALLY.**
    Without it a varsity and a JV dual between the same two programs in the same phase
    hash to ONE key, `_jh_global_order` takes a self-edge and the whole gender's
    topological sort falls into its cycle fallback — nothing raises, every card just
    stops reading in play order. The key went 4-tuple → 5-tuple and **three of the four
    positional readers fail SILENTLY** (the stage sort, the monotonic pass,
    `_jh_showcase_days`). **A positional read of a shared key is a latent dependency on
    that key's arity** — grep every index of it before changing its shape.
  - **‼️ JV MUST NEVER ENTER THE VARSITY DATE ALLOCATOR.** `jhsaa_match_dates` advances
    a per-school cursor on every distinct key, so a JV dual sharing a school pushes the
    varsity one to a later round and the two seasons SERIALISE — the calendar overruns
    its window, `_jh_pattern` degrades to a six-day week, and every individual card
    still reads correctly because only the SPAN is wrong (exactly how
    `AAR-jhsaa-postseason-calendar-lanes.md` hid). JV is dated by its own
    `world._jh_jv_dates`, may use **Sundays** (varsity never does), and opens a month
    late (girls April, boys September) — which also steps past the early window where
    `lineup_need` is nine rather than eleven.
  - **‼️ THE ARCHIVE PERSISTS THE FULL BOX SCORE** (`world_jhsaa_dual` gains
    `level`/`tied`/`shape`/`played`; JV rows carry per-court `lines` exactly as varsity
    does). **23.4 MB a season, MEASURED**, against varsity's 40.0 — owner rule 2026-08:
    *"the jv box score is worth the small annual MB add it's trivial."* ‼️ **A cost
    figure that DECIDED something has to be re-measured when the thing it measured
    changes shape** — this was quoted at 15.3 before the uncapped table took
    courts/dual from 4.8 to 5.22, and the owner decided against it on the low number.
  - **‼️ `level` IS NOW THE ONLY THING KEEPING JV OUT OF A VARSITY RECORD.** It used to
    be structural — JV rows had no `lines`, and every varsity reader iterates `lines`.
    That is gone. **Six readers, and the filter lives INSIDE each one, never at the call
    site** (`_jh_line_records` has three callers, `_season_row` two; a filter per caller
    is a chance to forget, and next year's caller cannot know): `state._jh_line_records`
    · `state._jh_slot_records` · `world._season_row` (courts won/lost) ·
    `world.jhsaa_underplayed` (SQL). `jhsaa.rating_duals`/`_weighted_lines` need none —
    they take `TeamSeason` and JV teams are `JVTeam`, which is that separation earning
    its keep. ‼️ **`world.jhsaa_history_rows` is the trap**: it re-reads the dual table
    in BULK for the research export and hand-builds its row dicts, so it does not share
    `_schedule_rows` — it dropped `level`, every row read as varsity, and JV courts
    joined each program's exported court totals. **A filter is only as good as the field
    reaching it.**
  - **`played` stays beside `lines`** — the names that dressed, folded by
    `world.jhsaa_jv_player_record` into the **JV column on the career ledger**. Derivable
    from `lines` now, and kept because that column should not parse court detail it does
    not show. ‼️ A JV record is the TEAM's result in the duals a player dressed for, so
    never render it as though it were a per-court W-L beside the varsity
    singles/doubles figures. A season archived before `played` folds to (0,0,0) and
    shows nothing, which is honest.
  - **‼️ THE JV EVENTS ARE IN THE RESEARCH EXPORT (owner rule 2070, REVERSING the
    2026-08 varsity-only decision — the JV team and individual events "have become
    signature events statewide and the JHSAA needs that detail").** The precondition
    the old rule named is met and stays load-bearing: every exported dual row carries
    `level` (JV rows add their elastic `shape` outright and `tied` — a tied dual has
    NO `winner_program_id`), `jhsaa_standings.csv` and every rating stay
    varsity-only, and `analytics/ptc_analytics/aggregate.py` filters `level='v'`
    before deriving a phase's shape — JV rides as labelled DATA, never contamination.
    The JV Team State Tournament ships as `jhsaa_jv_state.json` (from
    `world_jhsaa_jv_state`, relabelled on read) plus its `phase='jv_state'` duals;
    the JV Singles/Doubles draws sit in `jhsaa_individuals.json` under the classless
    **"ALL"** key, which a classification-scoped export must KEEP (the
    group-scoped-reader trap). The archive path delivers JV inside each school's
    schedule; a LIVE `run_season` dict keeps them on `season["jv"]`, which
    `build_jhsaa` folds in — the loader sets no `"jv"` key, which is what stops
    double-counting. Pinned by `test_the_research_export_carries_the_jv_events`
    (archive path, real season).
  - **‼️ AND WHEN THE JHSAA NEEDS SOMETHING, CHECK WHAT THE COLLEGE SIDE ALREADY HAS.**
    Full per-court JV detail was argued against partly on "the JHSAA flight box is
    fixed at S1-S5/D1-D4 and elastic JV needs dynamic columns" — which was WRONG:
    `state.player_career_records` has flexed since divisions stopped sharing a lineup
    size (`n_s = max([f.n_singles] + [...])`, *"widened to any line they actually
    played … career history can span formats"*), the exact problem. `_jh_flight_box`'s
    own docstring says it mirrors that helper and it is a DEGRADED COPY that hardcodes
    the ranges. Owner: *"the college game has everything i'm asking for (save for JV)
    and works perfectly fine, which is why it's all in the same repo."* Widen the
    shared helper; do not describe a solved problem as a design obstacle because you
    only read the copy.
  - **`JVTeam` is a SEPARATE type** with no `records` and no `matches` — a JV result
    cannot reach a varsity counter, an award résumé or TOSS by construction. JV is
    excluded from TOSS, seeding, awards, development and the recruit hand-off entirely.
  - **Schedule**: district single round robin → invitationals to `JV_DUAL_CAP` (16) →
    one **JV Showcase Weekend** (`showcase_pod`), OUTSIDE the cap. ‼️ It needed its own
    PHASE — at `phase="regular"` it was indistinguishable from an invitational in the
    archive and the cap arithmetic could not even be checked. The section's own rule: **a
    phase is the archive's identity for an EVENT.**
  - **Pairing is a talent SORT and a WALK** — pair each team with the next one still
    free, one rule surviving (no league-mate). It was a windowed scorer first; owner:
    *"it's literally whoever has someone, the precision isn't crucial."* Same lesson
    `_showcase_groups` already learned — **when the quality of a matchup comes from the
    ORDERING, searching inside the ordering buys nothing.** Deliberately the INVERSE of
    varsity's geography-first `_nondistrict_pairs` (median gap 0.0 OVR vs 4.2-5.2):
    travel is not a real cost in a simulation and a JV player facing their own level is
    the entire point. Classification is deliberately NOT a gate.
  - **‼️ THE JV TEAM STATE TOURNAMENT — a PILOT from 2068 (owner rule 2026-09,
    `app/jhsaa_jv_state.py`, `jhsaa.JV_STATE_FROM`).** Three mechanics, each doing
    real work: **seeding runs on the JV RECORD** — `JVTeam` has always carried
    `wins`/`losses`/`ties` and `points_for`/`against` — and never on ability (pinned);
    **eligibility FREEZES** at the start of the JV postseason, the varsity
    anti-stacking device arriving by another door, so the squad that qualified is the
    squad that plays; and **ONE shape for the whole event** rather than the league's
    elastic per-dual sizing, so two rounds are comparable.
    - **‼️ AND THAT SHAPE HAD TO BE ODD.** Three of the eight `JV_FORMATS` have an even
      court count and `jv_outcome` really does return draws (~0.24% of JV duals; 2S/2D
      is a fifth of the league slate). A bracket cannot advance a tie and this
      association has no tie-break anywhere by design, so **5 courts — S1/S2/S3 +
      D1/D2, first to 3, seven players on court** is not a stylistic pick. Measured:
      3S/2D needs 7 spare, which ~63% of boys' and ~60% of girls' programs have; a
      7-court format would have cut that to ~27%.
    - **‼️ THE CHAMPIONSHIP ROSTER IS UP TO 16 — A CEILING, NOT A SQUAD SIZE.** A
      program carries up to sixteen frozen-eligible players and dresses seven, which
      is what gives "lineups may change between rounds using only eligible
      championship-roster players" somewhere to change TO. Entry needs `LINEUP` (7)
      and nothing more, so a thin program carries fewer and is not excluded.
    - **Statewide and CLASSLESS**, one bracket a gender: district qualification →
      regional championship → a state qualifying round → a 16-team State Championship.
      District berths by how many JV teams the league fielded (2-5 → 1, 6-9 → 2,
      10-15 → 3, 16+ → 4), earned over the season rather than in a district bracket.
    - **‼️ THE TWENTY REGIONS ARE THE GEOGRAPHIC AREAS**, not the varsity road's
      Regionals — those are numbered per CLASSIFICATION and this event has none, so a
      per-class unit would mean nothing here. There are exactly 20 areas, which is what
      the spec's "existing 20 JHSAA regions" names.
    - **‼️ THE 20 REGIONAL CHAMPIONS ARE THE STATE FIELD, IN ONE DRAW.** Twenty into
      a 32-slot bracket seeds twelve through and plays four opening duals — **13v20,
      14v19, 15v18, 16v17** — then **16 → 8 → 4 → 2** in full (owner: "don't skip the
      R16"). The event briefly cut the field to twelve by hand, played a four-dual
      play-in in a SECOND bracket and rendered it in a panel beside the tree; owner,
      2026-09: **"you didn't have to invent a bespoke JV format when we already have
      lots of bracket formats that work beyond 16"** and *"the JV event needs unique
      qualification logic, not unique presentation."* The qualifying round is the
      draw's first column, so it is in the tree, the round tabs and the results list
      for free.
    - **‼️ NOTHING INSIDE THE EVENT IS "QUALIFYING" — WINNING YOUR REGION IS.** All
      twenty champions are already at State (owner, 2026-09: *"the qualifiers who get
      in, all 20, are already at State; there is no qualifying once into the field of
      20"*), so the opening round is named by its field like every other round —
      **Round of 20**, the way varsity says R32/R24/R40 and the TOC says Round of 12,
      *"no different than what we do for the TOC first round"*. `world._round_label`
      bands it off the alive count with nothing to configure; passing the round a NAME
      is what made it read as a gate in front of the tournament. An archive from the
      play-in build stored "State Qualifying" and is RELABELLED ON READ (by how many
      were alive in the EVENT, not in that stub bracket) — never migrated.
    - **‼️ THE REGIONAL BRACKETS RENDER, ONE REGION AT A TIME (owner rule 2070 —
      "make it so I can see the team JV regional bracket; it's not been preserved
      YoY").** They always WERE preserved — `run_regionals` archives every region's
      full draw under `ev["regions"]`, every season — but no surface rendered one,
      which from the site is indistinguishable from the data being gone. A
      `<select>` on `/jhsaa/jv-state` (the section's sibling-switcher idiom) shows
      the chosen region's draw through the SAME shared tree; default is the state
      champion's own region; twenty trees down the page stays rejected and the
      champions table is untouched. Seeds shown are WITHIN-REGION seed order, not
      the statewide ranking. ‼️ The view's regional-table fold reuses `region` as a
      loop variable, so the `region` PARAMETER is captured into `requested_region`
      BEFORE that loop runs — read after it, every selection silently resolved to
      the last sorted region while nothing raised.
    - **‼️ NO RESULTS-BY-ROUND PANEL: THE TREE IS THE RESULTS.** It restated the
      bracket card for card, and the bracket already carries all twenty —
      `_jh_bracket_cols` materialises every bye as a pass-through card, so a
      seeded-through champion has a route drawn rather than appearing from nowhere at
      the Round of 16. Owner: *"this is redundant if the bracket is already here and
      should be replaced with all 20 inside the bracket not a separate area."* The
      mobile `jh_round_tabs` stays — the same tree at a width the canvas cannot
      serve. The regional table's last column is the champion's STATE FINISH, not how
      they entered: every champion is in the draw, so there is no such distinction.
    - **‼️ IT DRAWS ON THE TOC'S STRICT SEED LINES, NOT `seeded_draw`'S TIERED ONES.**
      Both orders are the association's and they are for different events:
      `run_state` shuffles within seed tiers because a classification's TOSS seeding
      is an ESTIMATED ordering, while the TOC is strict rank-for-rank because it
      orders proven champions — which is this event's situation exactly, twenty
      region champions ranked on a season's JV record. It is also what makes the
      pairings above TRUE: under the tiered draw they came out differently every
      season (measured: seed 9 playing in while seed 15 was seeded through), which is
      right for a State draw and wrong here. Pinned as arithmetic on the order fold,
      so it needs no season and cannot rot behind a small fixture.
    - **‼️ ELIGIBILITY IS THE REGULAR-SEASON CUT (owner rule 2026-10,
      `jhsaa_jv_state.freeze_eligibility`)** — "the regular season cut line dictates
      varsity/JV status, not the team tournament". A player ranked below the class's
      district (regular-season) lineup on the frozen ladder is JV: #10 down in a 1S/4D
      class, #15 down in 4S/5D, #17 down in 5A — `jhsaa.jv_pool`, the same slice the
      JV season staffs from. How many varsity duals they dressed for does NOT matter
      (a draft excluding anyone with a varsity appearance was rejected), and the
      postseason lineup (`jv_postseason_cut`) does not move it. They must also have
      actually played JV (`played_jv`).
    - **A YEAR GATE, NOT A FLAG** (`JV_STATE_FROM` 2068) — the owner added the event
      after the **2067 season of a longstanding save**, so every year already archived
      there must keep reading as the year it was played. Same device the 1A 2S/3D
      pilot is gated on. Seeded on blake2s.
    - **‼️ THE DRAW AND THE DUALS ARE ARCHIVED SEPARATELY, and both are load-bearing.**
      The DUALS are ordinary `world_jhsaa_dual` rows at `level='jv'`, `phase='jv_state'`
      — that is what puts them on a program's schedule and folds them into the JV
      column of the career ledger, and `level` is what keeps them out of every varsity
      record. The DRAW is one row per gender per year in `world_jhsaa_jv_state`.
      ‼️ **NOT `world_jhsaa_individual`** (per-PLAYER draws, and two of its readers scan
      every flight — a team bracket there would be served under an individual heading
      with no error), and NOT on the `world_jhsaa` summary blob every page reads whole.
      ‼️ `_relabel` had to be told that `regions`/`region_champions` are keyed by PLACE:
      ten retired school names are live Jefferson town names, so walked unguarded a
      region files itself under a school's current name and its bracket disappears.
    - **‼️ IT ARCHIVES THE VARSITY STATE DRAW'S SHAPE ON PURPOSE** (`{champion, field,
      rounds, round_names}`), so `state._jh_bracket_cols` → `_bracket_canvas` →
      `templates/_bracket.html` render it unchanged — never a fourth bracket. The page
      is `/jhsaa/jv-state`, a fifth entry on the **Championship sub-rail**, class-blind
      like the TOC and carrying `group` for the same reason (the rail is the section's
      scope memory, not a filter). ‼️ **THE PAGE IS `jhsaa_bracket.html`'S STRUCTURE**
      — the same hero, `brk_toolbar`/`brk-stage`/`brk_canvas` tree, `jh_round_tabs`
      mobile fallback and `jh-mgame` result cards — and the regional champions are a
      **full-width `.bl-table` inside a `.bl-tablescroll`**, never the 322px rail: that
      table carries a 920px min-width, so in the rail it parked its own champion column
      off the viewport, which is the exact fault the app's row components were written
      to replace. Wide content scrolls inside its own wrapper; the page never does.
    - **‼️ THE TWENTY REGIONS ALWAYS FILL** (owner, 2026-09) — ~875 boys'/~912 girls'
      programs on full rosters, so this is the only shape the event is ever played at
      and a short field needs NO machinery. A test fixture crowning twelve is a
      fixture, and it is also the reason a `set()` of `JVEntry` (a dataclass, so
      unhashable) sat unexecuted on the qualifying-round path through a green suite: the
      path a real save takes every season is the one a small world never reaches.
      `tests/test_jhsaa_jv_state.py` therefore runs TWO real JV seasons, the larger one
      sized to actually play the qualifying round.
    - **‼️ THE POSTSEASON NEVER MOVES THE RECORD IT IS SEEDED FROM.** `play_dual` writes
      the schedule row and the box score but never touches `wins`/`points_for`: a
      region final that moved them would re-rank the statewide field the qualifying
      round and the State draw are cut from — the mid-event drift the eligibility freeze exists
      to stop, arriving through the record instead of the roster.
    - `jhsaa_jv_individuals.run_jv_state` was renamed **`run_jv_individuals`**: two
      different events shared a function name and only avoided collision because
      `jhsaa.py` aliased one at the import. See
      `docs/AAR-jhsaa-jv-team-state-tournament.md`.
  - Cost: the week-0 rung goes **~5 → ~7 minutes** for both genders (+40%).
    `tests/test_jhsaa_jv.py`.
- **‼️ SPLIT SQUADS — V2/V3 AGAINST OTHER PROGRAMS' VARSITY, FROM 2097 (JHSAA rule
  2097, `jhsaa.SPLIT_SQUAD_FROM`, `docs/AAR-jhsaa-split-squads.md`).** A deep, top-tier
  program splits its JV into a **V2** (3S/4D, JV ranks 1-11) and a **V3** (3S/2D, JV
  ranks 12-18) that take NON-DISTRICT dates against other programs' V1 — Cherry
  Creek's multi-varsity model. A squad is JV in every other sense.
  - **Two gates, both required**: the program's talent tier is in `SQUAD_TIERS`
    (power/elite/dynasty — ONE constant, keyed on the stable ident via
    `program_band`, volatile tiers never), and `SQUAD_DEPTH` healthy players below
    the varsity eleven (V2 11, V3 18). Fielded once, before the first dual
    (`field_squads`). **A YEAR GATE, NOT A FLAG**: before 2097 the squad list is
    empty and every season reproduces byte for byte (verified by digest against
    `main`, and pinned by forcing every program into a squad tier at 2096).
  - **Scheduling**: squads join `_nondistrict_pairs`' pool with their school's own
    allowance each window. A squad never meets its own school and NEVER a V1 of
    its OWN class (league mate or not); it may meet another program's squad (JV
    both sides, the smaller squad's format).
    ‼️ NO CLASS GATE on non-district pairing for ANYONE (owner rule 2097 — the
    old ±1 gate is removed association-wide; the geography matcher decides). Schedules show the school name plus a V2/V3 chip
    (the JV idiom); never the word "varsity". Squad duals are always
    `phase="regular"` at the squad's shape, whatever window they fall in. ‼️ The V1
    gets **no rest or rotation relief** (`_squad_v1_lineup` skips both).
  - **Results**: the V1 side is an ORDINARY varsity result (credit, W-L, injury
    roll) tagged `opp_squad`; the squad side is a `SquadTeam` (its own type, like
    `JVTeam`, so it cannot reach `records`/`matches`) folded onto the school's JV
    tab after the JV season (`_fold_squads`) — in the aggregate JV record, **never
    in `JVTeam.wins/losses`**, which is what JV Regions/JV State seed on (kept on
    `squad_wins/…`). Squad duals never count toward `JV_DUAL_CAP`.
  - **Ratings**: TOSS (`rating.compute_ratings`' `squad_side`/`squad_factor`),
    OOWP, and so ATR and the seeding score, read the squad's SCHOOL at
    `SQUAD_DISCOUNT` (V2 0.61, V3 0.39) × its V1 value; the squad is never rated.
    The nine computer ratings exclude squad duals entirely.
  - **Archive**: `squad`/`opp_squad` TEXT DEFAULT '' on `world_jhsaa_dual` (migrated).
    ‼️ A squad dual keeps its box score on BOTH rows (one is varsity, one JV, so
    no counterpart lookup bridges them), and `jh_match_key` gives it level `"sq"`
    and names the squad side `"School#V2"` — still a 5-tuple — which is also what
    gives the squad its own date cursor. ‼️ **Every whole-season `home=1` fold that
    credits BOTH sides** must read V1 squad rows whichever side hosted and credit
    the V1 only (`world._JH_V1_ROWS` / `_jh_credit_sides`); folds describing V1-vs-V1
    play (realism, gap bands, flight efficiency, head-to-head, the COY fit) exclude
    them (`_JH_NO_SQUAD`). The research export writes each squad dual ONCE from the
    V1 row with a `squad` column; the analytics sidecar drops `squad != ''` like JV.
    `tests/test_jhsaa_split_squads.py`.
- **‼️ EARLY PARTICIPATION — 7th/8th-GRADERS AT 1A, 2A AND GROUP 3, FROM 2100 (JHSAA rule
  2100, owner spec 2026-09, `jhsaa.EARLY_PARTICIPATION_FROM` / `EARLY_CLASSES` /
  `early_seasons`, `docs/AAR-jhsaa-early-participation.md`).** NOT a middle-school
  system: an early participant is a seat of a FUTURE freshman class of the same school,
  rostered one or two seasons early — same pid, name and ceiling for six seasons, no
  redshirt, no hand-off, no intake board (all three considered and rejected). The gate
  reads `classification` (what the school IS), never `group`; Group 1/2 are 6A-9A and
  3A-5A sized and deliberately OUT. Every squad level is open — the coach's ladder decides
  V1/V2/V3/JV — and they COUNT toward `ROSTER_FLOOR` (owner). ‼️ Eligibility is read off
  the class the school held THAT SEASON (`classification_in`, rewound through committed
  reclass cycles) and GRANDFATHERED from 7th to 8th grade — archived rosters are rebuilt,
  so a rule read off today's map would add or delete an old season's 7th-graders under
  box scores that name them. Era-gated on the SEASON (`early_era`, the `exchange_era`
  idiom). ‼️ `GRADES` STAYS `(9, 10, 11, 12)` — it sizes every cohort; early grades are
  `EARLY_GRADES`, looped separately. `_gen_seat` reads its maturity tables at
  `max(9, grade)` (rng draw only; the career model sets ability). `career_ability(early=)`
  puts the pre-HS years BELOW the freshman start, realised at the odometer's rate, so a
  kid who never dressed arrives exactly at the baseline start and one who played arrives
  `Σ cap × (x − EXPO_FLOOR)` ahead. `cohort_size` sizes an early cohort at its FIRST early
  season (`cohort_horizon`) or the roster changes between the 8th-grade and freshman
  builds. `PROOF_GRADE` counts seasons IN the program.
  - **‼️ NOT THE WHOLE COHORT (owner rule 2026-09, `EARLY_SEAT_RATE` 0.07 /
    `early_seat_seasons` / `early_seat_era`).** Rule 2100 first rostered EVERY seat of
    the next two classes early — a third of a small-class roster in middle school.
    Now each seat rolls per early grade (7th grandfathered into 8th), SEASON-gated so
    archived whole-cohort seasons rebuild identically. The cohort is still sized at
    `cohort_horizon` whatever the roll. ‼️ **FROM `early_pot_era` THE RATE IS A RANGE
    (owner rule 2026-10: "intake at 7% is still too low … create a range"):**
    `EARLY_SEAT_RATE_BAND` 12-21%, drawn once per PROGRAM per SEASON
    (`early_intake_rate`, its own stream) so one year's middle-school class is deep
    and the next thin; measured on the real association 10.2% of gated seats, mean
    2.5 a roster, 7% of rosters with none (was ~1, ~5%). The flat 7% is the pre-era
    path only.
  - **‼️ EARLY PARTICIPATION BUYS DEVELOPMENT TIME; ROLLS DECIDE HOW WELL IT
    CONVERTS (owner spec 2026-10, `jhsaa.early_pot_rolls` / `EARLY_DEV_BANDS` /
    `EARLY_ACCEL_CHANCE` / `EARLY_ACCEL_BAND` / `EARLY_EXCEPTION_RATE` /
    `EARLY_EXCEPTION_BAND` / `EARLY_POT_REALISE` / `early_pot_era`, AAR §4b).** Five
    seasons of exports (`docs/reports/REPORT-jhsaa-early-participation-and-coaching-
    2100-2104.md`) showed early players finishing careers exactly where classmates
    did: the head start was OVR-only to the same peak, and the only long-term lever
    was a 5-6% maturity roll with a small prize — "too rare, too timid, all or
    nothing — not even what I wanted". Now EVERY archived early season makes three
    independent rolls, each a share of the base ceiling: a **development roll,
    always**, drawn from a RANGE that playing time MOVES (7th 0-6% barely dressed →
    3-17% a full season, 8th 1-9% → 4-21%; never a multiplier on a fixed number —
    "like real life where there are small classes and better ones"); an
    **accelerator** whose CHANCE is the player's own draw that season from 9-31%,
    rolled against, a hit adding an independent 5-29% (never one chance per class,
    school, cohort or season — owner, explicitly); an **exception** at 4% adding
    15-44%. Seasons ADD; the lift raises the career PEAK and `EARLY_POT_REALISE`
    (0.60) of the headroom joins yearly capacity over the growth years left, at the
    odometer's rate — a career that runs higher, not a freshman who arrives higher.
    For 7th/8th grade the accelerator REPLACES the old maturity event; the 9th-grade
    maturity roll every freshman gets is UNCHANGED and an early participant gets it
    too. HISTORY ONLY and SEASON-GATED (`early_pot_era`, in `ERA_SETTINGS`).
    ‼️ **THE LIFT PEGS THE ATTRIBUTES, IT NEVER REGENERATES THE PLAYER** (owner rule
    2026-10, `_apply_career(peg=)`): from the era the prospect is generated ONCE at
    its base ceiling and every attribute's potential is scaled up by the lift,
    current ability cut from the base potentials — generating at the lifted talent
    drew a DIFFERENT player (generation is not linear in talent) and the freshman
    rating dipped ~0.8 while the ceiling rose; pegged it is +0.03. Measured on the
    fixture (one 8th-grade season): accelerator hit 20%, exception 5%, senior rating
    +4.8 mean (p10 +1 / p50 +4 / p90 +10 / max +26), lift p10 5% / median 12% / p90
    30%. `players.csv` carries `early_pot` and `early_pot_rolls`.
    `EARLY_POT_ENABLED` is the kill switch.
  - **‼️ THE PARTICIPATION RULE (JHSAA rule 2101, `PARTICIPATION_LIMIT` 24,
    `docs/AAR-jhsaa-participation-limit.md`).** 24 regular-season competition DATES
    per player across V1/V2/V3/JV, one level per date, postseason exempt. ONE budget
    (`TeamSeason.dates`), charged by every level's play function (`_use_date`, a
    showcase day = one date via `date_key`) and read by every level's staffing
    (`_within_limit`, `jv_available`, `squad_pool`); starters rest toward the limit
    against weaker sides (`dates_planned`). One-level-per-date is a CALENDAR rule
    (`world._jh_jv_dates` avoids the school's varsity dates; a squad shares its
    school's cursor). `PARTICIPATION_ENABLED` is the kill switch.
  - **‼️ MATURITY — every player, fires ONLY in archived 7th/8th/9th-grade seasons
    (`player_maturity`, `maturity_events`, `career_ability(bloom=)`).** Hidden 0-1 draw
    (u², most low). `P(fire) = MATURITY_RATE × maturity × played` — PLAYING TIME MOVES
    THE ODDS AND NOTHING ELSE (varsity counts double JV, the odometer's own unit;
    results never enter). An event is TWO INDEPENDENT draws (owner rule: POT and OVR
    are not mechanically coupled): a **POT REVEAL** of `MATURITY_POT_CAP[grade] × u²`
    to the hundredth of a percent (**7th→8th capped at 6.00%**, 8th/9th 15%), realised
    into ability over the growth years left at `MATURITY_REALISE`; and a smaller
    **growth spurt** on OVR at once. Never reads talent — an elite freshman blooms as
    readily as a 30. HISTORY ONLY (read off the archived season, moves later builds).
    Do NOT re-couple the two by scaling the ceiling and letting `_apply_career` scale
    ability with it — that was the first draft. Instrument before retuning:
    `players.csv` `maturity`/`bloom_*`; a whole-roster ceiling shift is still
    regeneration, never a bloom.
  - **‼️ THE RISING-FRESHMAN PORTAL IS HELD, and V1 is the GAME'S projection
    (`app/jhsaa_portal.py`, `/jhsaa/portal`).** An early participant with NO projected V1
    seat at the program they played for (`jhsaa._order` on `district_teams`' team with the
    rung's own `prior`/`staff`, cut at `lineup_need("regular", group)` — never top-N by
    OVR) is proposed a program that projects them ONTO its V1: same **county**, then same
    **area**, then **neighbouring areas** (`area_neighbors`, off `coords.json`); NO league
    preference; best seat in the first tier with one; any classification. ‼️ The trigger
    reads the origin's ladder with NO portal move applied (a mover sent into a program
    must never push a home kid into the portal — that churned the slate); destinations DO
    see moves already sent to them; only movers are re-checked. Holds BOTH advances
    (`advance_week` after the reclass hold; `advance_jhsaa_lab` raises `PortalHold`); an
    empty slate never holds. A commit writes ordinary `set_jhsaa_transfer` rows;
    `world_jhsaa_portal` is the portal's own record and feeds `jhsaa_portal.csv`.
    Measured on the fixture: "best seat" often means the WEAKEST program in the county
    (a 68 sent to a 6A whose No. 1 was a 41) and ~70% of rising early participants
    moved — read both off the first real 2100 export before retuning.
    ‼️ **EDITS ARE REPROJECTED, NEVER PASTED FROM A CACHED OPTION (review 2026-09):**
    "Rebuild proposal" and the commit REBUILD the slate (`build(edits=)`) — redirects
    placed first, strongest first, each re-checked with `_with`/`v1_rank` against a
    ladder carrying the earlier redirects (`held`; the cascade never takes a seat that
    would push one off), a failing redirect falls to the cascade and is flagged
    `redirect_failed`; and a mover is EMITTED only if the FINAL ladder of his final
    destination seats him, else he is pulled back and listed `displaced`.
    ‼️ **BUT AN EDIT IS AN OVERLAY, NEVER A REBUILD (owner, 2026-09: "if i remove a
    kid it repolls for each single kid").** `edit()` stores the decision and
    `jp.effective(cur)` lays the edits over the stored proposal: a drop strikes the
    row (0.02s, was a ~14s full build on the fixture and minutes on the real save);
    a redirect is checked against the ONE destination it names (`_check_redirect`
    builds the origin, that school and the origins of the movers already headed
    there, applies them with `_with`, asks the real `v1_rank`) and is stored WITH
    its validated row, or `failed` (the automatic row stands, chipped "redirect not
    held"); undo pops the edit. The one rebuild left in `edit()` is undoing a drop
    the last full build baked in — there is no row to restore otherwise. The page
    shows ONE DISTRICT at a time (`<select>` switcher, `district_index` carries the
    counts; `_jp_back` carries `district`) — the association's movers were "very
    long with too many items" as a stack of league panels. **NO RATINGS
    ON THE PAGE**: rows carry the origin's projected ladder position vs its V1, the
    8th-grade record (`PriorSeason`) and the destination seat (`_describe`);
    `ovr`/`pot` stay on the stored row for the export only. **SCOPED like the
    section** — one sport, one class (rail = `EARLY_CLASSES`), grouped by ORIGIN
    DISTRICT; Commit still commits the whole slate. ‼️ **An early grader's transfer
    record applies** (`is_enrolled` spans `entry-2..entry+3`;
    `early_transfer_effective` is the one authority both sides of `build_roster`
    ask, and it ignores a move for any season the destination is not in
    `EARLY_CLASSES` — the player stays, never vanishes).
  - **‼️ COACH INVESTMENT — FUTURE VALUE AND PROGRAM INTEREST IN `coach_eval` (owner spec
    2026-09, `jhsaa.investment_terms`, AAR §9).** The portal could not tell a player a
    coach is willing to lose from one he wants to KEEP, so the ladder now carries two more
    bounded judgments in its own units (beside form ±7, proof +8): **Future Value** —
    `FUTURE_K × future_w × FUTURE_HORIZON[grade] × (pot_est − ovr)`, cap 8, off the STAFF'S
    ESTIMATE never the true ceiling, horizon HIGH THROUGH SOPHOMORE YEAR (`9: 0.90, 10:
    0.80`, owner: no rapid fall at 9th) and ~0 at 12th; **Program Interest** (the "senior
    interest rate") — `INTEREST_K × loyalty_w × INTEREST_CLASS[grade] × tenure/6`, cap 8,
    tenure DERIVED from early seasons + entry year + the transfer record (six-year senior
    ≠ four-year ≠ transferred-in this year; a move resets it). Additive and capped IS the
    collapse: 52 v 55 turns, 52 v 59 is coach-dependent, 52 v 65 never. A forced "hold"
    seat was designed and rejected — never pin a position. Weights are `StaffEffect.
    future`/`.loyalty` (Development; Program builder + temperament), **`None` on a
    no-staff program or a pre-term history row = BOTH OFF** (the Stage B idiom — the era
    gate, and why standalone seasons are byte-identical). Captains stay separate.
    Selection only; a senior still develops. The owner's lever is the per-player **coach
    read** (`/editor/jhsaa-read`, `overrides.set_jhsaa_read`; `jhsaa_read_version` keys
    the season memo), applied AFTER the captain scaling — it moves the judgment, never a
    position. Exported as `tenure_years`/`future_value`/`program_interest`.
  - **‼️ `_expo_world_id` NEVER MEMOISES A NO-WORLD ANSWER** (found here, a product bug):
    probed before the world row existed it cached None for the process and the odometer,
    the talent pin and the class-move history all read "no archive", nothing raised.
    `run_jhsaa` clears `_expo_cache` after archiving. A test fixture must resolve
    `dbpath.resolve_db_path()` and `wd.WORLD_DB` to ONE file — the test asserts it.
- **‼️ THE JV INDIVIDUAL STATE TOURNAMENTS — two CLASSLESS draws a gender (owner rule
  2026-08, `app/jhsaa_jv_individuals.py`).** JV Singles and JV Doubles, four state
  draws in all, and a VARIANT of `jhsaa_individuals` rather than a second engine —
  selection, `run_tournament`, `INDIV_FORMAT` (imported down the chain from the
  COLLEGE championships, so all three events are scored alike), `_assemble`,
  `draw_to_dict`, `finish_band` and the `world_jhsaa_individual` table are all reused.
  This is what the "NO PLAYOFFS" bullet above does NOT cover: that rule is about a JV
  TEAM bracket (a ladder slice is not a standing squad, and the elastic format means
  two rounds could be different shapes). An individual draw has neither problem.
  - **‼️ CLASSLESS, WHICH IS UNIQUE HERE.** Every other JHSAA championship is crowned
    per classification; this one crowns ONE champion per bracket per gender over the
    whole association. So the archive's group key is `GROUP_KEY` (**'ALL'**, a value no
    `GROUPS` entry can collide with) and **every group-scoped reader must admit it** —
    `jhsaa_individual_results` and `jhsaa_school_individual_champions` do, because a
    page scoped to a class would otherwise silently drop a title the player won. Never
    store a real class on one of these rows: it was not contested in one.
  - **‼️ IT RUNS PRESEASON, FIRST, AND ITS CHAMPIONS WILD-CARD INTO VARSITY No. 3**
    (owner rule 2026-09). It used to sit after the JV season; the JV champion is now
    entered in that program's classification **No. 3 singles / No. 3 doubles** draw in
    the SAME year, and the varsity flights are preseason by design — a champion
    crowned after that draw was archived can never enter it. Preseason `_order` has no
    results and IS ability order, the same basis the varsity flights select on, so the
    cut is honest rather than weaker. The JV SEASON stays after the regular season.
    The wild card is APPENDED to the selected field (`run_flight(extra=)`), never
    selected into it, so the varsity one-holder-per-school rule is untouched — and the
    draw separates the two (a No. 3 field is 82-107 in a 128 bracket, so there is
    room). `_jv_wildcards` maps each champion to their OWN school's class, since the
    JV event is classless and the varsity flights are not.
  - **‼️ TWO CUTS, AND THE DUAL POOL MUST NOT MOVE** (owner rule 2026-09: "I do not
    want to kill JV duals … for JV duals 12 and below counts"). JV DUALS staff from
    `jhsaa.jv_pool`, rank 12 down, unchanged. The TOURNAMENT starts at
    `jvi.event_from(group)`: the floor `jvi.EVENT_FROM` (**14**), because measured
    varsity appearances show ranks 12-13 are swing players, not JV (median 14 / 7 / 4 /
    2 at ranks 11-14; "played 5+ varsity" 97% / 73% / 36% / 17% — the knee is 13→14).
    ‼️ Raising `jv_pool` itself was tried and MEASURED first: it puts **43 of 114
    programs (38%) below `JV_MIN_SPARE`**, i.e. no JV duals at all for a third of the
    association, and `ROSTER_FLOOR` is derived from that cut so every roster would have
    had to grow to fix an eligibility rule. The event filters its own field instead — a
    filter on the pool, never a second pool.
  - **‼️ THE RANK GUARD IS CLASS-AWARE (owner rule 2026-09, `jvi.event_from`).** 14 was
    measured against the eleven-player league lineup, but 7A/8A/9A/Group 1 dress 14 on
    the road (4S/5D) and 5A dresses 16 (6S/5D), so a fixed 14 made varsity postseason
    starters eligible for a JV state title. The guard is `max(EVENT_FROM,
    jhsaa.jv_postseason_cut(group) + 1)` — derived from `lineup_need`, never typed: 14
    for most classes, 15 for the 4S/5D classes, 17 for 5A. Keyed on `group` (the
    championship a program plays in), which is what sets its varsity lineup.
  - **‼️ THERE IS NO GRADE RULE (JHSAA rule 2026-09).** Any JV player below the rank
    guard enters either bracket, ninth-graders and early participants included. The
    grade rule moved three times — singles seniors-only and doubles juniors-and-up
    (2026-08), then sophomores-and-up in both — and the association approved removing
    it; `ELIGIBLE_GRADES` is gone. **Mixed doubles was never grade-gated** and is
    untouched. The RANK guard is what keeps varsity out, and it stays. Because both
    brackets draw on the same pool, **the singles hold-out is the ONLY thing keeping a
    school's JV No. 1 out of its own pair** — it must never be allowed to lapse.
    `jv_seniors` was renamed `jv_singles_pool` because a helper named for the current
    rule goes quietly wrong when the rule moves. "JV" is
    `jhsaa.jv_pool` and NOTHING else — the one ladder cut below `lineup_need("regular")`
    — so no second roster split exists to drift. Entries are the top of each pool by
    `coach_eval` (established position, not a coach's pick — the varsity event's own
    anti-sandbagging property), and the singles entrant is **held out of the pair**, so
    a school fields three different people.
  - **WIN YOUR DISTRICT.** One champion per district per bracket, no at-large, no wild
    card, no recovery ladder; the state field IS the set of district champions. A
    district of ONE eligible school qualifies it unopposed (`run_tournament` already
    returns a lone entrant as champion — the guard is `not entries`, never `< 2`), and
    a district with none emits nothing, so the field moves year to year by design.
    Measured on the real association: **95 districts, both brackets field 95.**
  - **‼️ A DISTRICT TITLE HERE IS AN INDIVIDUAL HONOUR, NOT A ROAD UNIT** (owner,
    2026-08). The road units are TEAM units the title board counts; this rides on the
    ENTRY (`Entry.district`, the full `(classification, name)` identity — the JHSAA
    reuses district names at every level). Nothing was added to `jhsaa_title_stages`.
  - **‼️ IT IS A STATE HONOUR AND SHOWS ON A PLAYER PAGE** (owner rule 2026-08): "no
    different than the other individual singles/doubles state tournament flights". It
    does NOT follow that JV belongs on every varsity surface — the counters JV must
    never reach are the W-L record, the award résumé, TOSS and the ladder, and this
    event **credits nothing and mutates no `TeamSeason`**, the posture `run_mixed` takes.
    A JV title DOES count on the career repeat-champions roll (the mixed correction's
    own logic: that roll is a record of state titles a person has won), ranked last in
    the flight tie-break via `_jh_indiv_flight_order` with an EMPTY group on the row —
    `FLIGHT_WEIGHTS` prices dual courts and has no entry for a JV bracket; never
    invent one to rank it higher.
  - **‼️ A FULL 128 DRAW, BUILT FROM THREE SOURCES (owner spec 2026-09).**
    `STATE_FIELD` 128 = district champions + ONE defending-champion autobid +
    Regional Qualifying winners. Every district RUNNER-UP enters qualifying, which
    plays down to exactly the seats the first two sources leave open
    (`qualifying_spots`); on 95 districts that is 96 direct + 32 qualified. The count
    is taken PER EVENT PER SEASON, never assumed — a district that fielded nobody
    crowns no champion, and one that crowned unopposed sends no runner-up.
    **Qualifying is the SLAM shape, not a halving** (`qualifying_rounds`): the final
    round is exactly `2S` entries playing `S` matches so every match produces one
    qualifier; the opening round plays `Q − 2S` and byes the top of the ranking.
    Owner's examples reproduce verbatim: 95/32 → [31, 32] · 94/33 → [28, 33] · 96/31
    → [34, 31]. Each qualifying draw archives under its OWN flight (`QJVS`/`QJVD`) —
    neither a state title nor a district one — and **renders as rounds, never the
    tree**: 31 then 32 does not halve, and `_bracket_canvas` links positionally.
    **The autobid is a DISTRICT OF ONE named "TOC"** that its entrant wins outright
    (owner: "won a district event by themselves rather than being granted auto
    access") — it enters as an ordinary champion, needs no special case, and
    archives beside the other districts. It belongs to the PROGRAM (singles is
    seniors-only, so a bid held by a person always lapses) and is the school's best
    REMAINING entry: `school_entry(exclude=…)` skips whoever already holds a seat,
    which is what makes two players from one school possible. Measured: 37% of
    programs can use a singles bid, 24% a doubles one; when the school cannot, the
    seat simply falls to qualifying and the field is still 128. The holder is read
    off the ARCHIVE (`defending_program`, newest archived draw for the bracket — no
    season-year arithmetic against the world-year key).
    **Same-school entries are SEPARATED at State** (`engine.tournament.separate_draw`,
    opt-in via `run_tournament(separate=)` — varsity draws pass nothing and are
    byte-identical): two to opposite halves, 3-4 to distinct quarters, by swapping
    SAME-TIER entrants after seeded placement, so the seeding contract is untouched.
    Degrades (skips) rather than fails when no legal partner exists. Measured over 40
    draws: 98% halves, 100% quarters, seeds 1-2 still at the ends.
    ‼️ **`Entry.key` is `(school, pids)` now, not the school** — "unique by
    construction" stopped being true the moment a school could hold two seats; two
    entries collapsed to one index and the archived rounds pointed at the wrong
    entrant. `finishes` is keyed by entry INDEX (nothing reads it; every consumer
    goes through `finish_for_index`). The pigtail pre-round is GONE — qualifying
    fills the field exactly, so nothing is ever surplus.
  - **How many are SEEDED is the USTA convention and is not set here**: a quarter of the
    padded draw (128→32, 64→16, 32→8), i.e. `engine.tournament.seed_count`, applied by
    `run_tournament` because nothing is passed to `seeds=`. The default IS the rule.
  - **UI: two more entries on the flight switcher** of `/jhsaa/individuals`, in the
    SAME ROW as Mixed Doubles past the one separator — the rail has two registers
    (the six flights, then the other state tournaments) and JV belongs in the
    second; a separator of its own read as a third tier of thing. The heading is
    just the event, `view.event_name` / `view.heading`: **"JV Singles" / "JV
    Doubles"** — no class (classless), no gender (the scope bar's switch picks
    one, and each gender renders its own draw off the `gender` column), and no
    "State", which is implied there as it is for every other flight. A class
    switch on the rail stays on the same statewide draw (the TOC's posture). The
    **play-in renders as its own panel, never a canvas column**: `_bracket_canvas`
    links columns positionally on the main draw's halving, and a pigtail pre-round
    is a handful of matches grafted onto seed lines — a shape the tree cannot draw
    and that a real association prints as a list above the draw anyway. The player
    page's results section and the program page's Individual State Champions tab
    show JV rows with "Statewide" in place of a class; the History → Individual
    Champions roll carries them too, closing its flight dropdown beside mixed.
  - Cost **~5s a gender** on a ~7-minute rung. `tests/test_jhsaa_jv_individuals.py`.
- **Team honours exist beyond titles (same rule):** every unit won is an honour in
  ROMAN numerals ("Region IX", "Ward IV"; Zonals keep letters), all on ONE line —
  led by the DISTRICT TITLE when the program won its district (owner rule 2027-08:
  it sits with the zone/ward/section chips, chip text = the district name) — and
  reaching State is its own line — gold title / silver finalist / bronze semifinalist /
  **blue** every other State finish. `honoured` = honors | champion | toc_champion |
  unit_wins | made_state.
- **The state draw is SEEDED, with byes to the top seeds, and then FIXED.** `run_state`
  places entrants via `engine.tournament.seeded_draw` (the college championship's
  helper), so a 12-team field is a 16 draw where **seeds 1-4 sit out and 5-12 play into
  an eight-team quarterfinal**, and a 24-team field is a 32 draw where the top eight sit
  out. **No reseeding between rounds** (owner rule 2027-08 — most states don't). It used
  to pad the field with `None` at the END, which meant the byes paired off with each
  other and went to nobody, and slot order was finishing order — so **round one paired
  seed 1 against seed 2** at every field size. Don't reintroduce positional padding.
  - **‼️ STATE STAYS TIERED; THE TOC ALONE IS STRICT RANK-FOR-RANK (owner decision
    2026-08, on 2045-50 data — 140 tournaments).** `seeded_draw` fixes 1 and 2 and
    shuffles within the bands (3-4 · 5-8 · 9-16), which is deliberate: a JHSAA seed
    is an ESTIMATED ordering, so "#5 deserves a strictly easier path than #8" is
    precision the ranking cannot back — the bands are the claim the evidence
    supports. Measured: the #1 seed won 74 of 140, top-4 won 86%, one champion in
    six years came from outside the top 16 — the elite already survive the tier
    shuffle, so #1 needs no extra bracket protection. The **TOC is the opposite on
    purpose** (`run_toc`, strict seed lines, winner takes the beaten seed's line):
    a tiny championship-of-champions explicitly ordering proven champions. Do not
    "unify" the two draws in either direction. ‼️ **ONE EXCEPTION: the 16-team
    State pilot plays STRICT lines** (owner decision 2026-09, `run_state_sixteen`
    → `seed_line_slots`, the TOC's own helper) — its field is two defined doors
    (Zonal champions over Semi-State winners), the TOC's situation, so 1v16 and
    8v9 are guaranteed there. Every non-pilot State draw stays tiered.
- **A state finish is TEAMS STILL ALIVE, counted down — never `2**n`.** A field that
  isn't a power of two doesn't halve out of the gate: a 24-team draw plays
  **24 → 16 → 8 → 4 → 2** (eight byes), and saves archived BEFORE the seeding fix hold
  odder shapes still (24 → 12 → 6 → 3 → 2, with a three-team semifinal round), which
  must keep rendering. `jhsaa_state_rounds` counts `alive(n+1) = alive(n) - games(n)`
  (every game eliminates exactly one); `state_place` is 1 champion / 2 runner-up / 3-4
  semifinalist, so "made the semis" is `place <= 4`, a NUMBER, never a string compared
  to a label. The champion is read off the archived bracket, not inferred from "won its
  last game" — a bye lets a program miss a round without being out.
- **‼️ LEAGUE IDENTITY IS ITS OWN DATASET, NOT THE MAP (owner rule 2027-08).**
  Every league used to be named `<Jefferson area> District`, so the league names
  and the administrative areas were one ontology — "the repetition is happening
  because right now they sound like the same ontology". `import_jhsaa.LEAGUE_NAMES`
  is now a separate bank (~100 names: landform, watershed, historical, coined
  compound, evocative geography, institutional, metropolitan, paired environment,
  directional) with varied suffixes — League · Interscholastic League · Athletic
  Association · Assembly · Province · Organization · the plain legacy District.
  **`affinity` is a SOFT tug toward a region, never a rule**: a name need not
  describe its current members, because real league names persist through
  realignment and the drift is the realism.
  - **‼️ NEVER Conference, Division, Region, Ward, Zone, Section or Area** — every
    one is a PLAYOFF unit here (`_STAGE_NAMES`, `_RECOVERY_UNITS`,
    `renumber_divisions`, `reletter_conferences`), and a league sharing a word
    with a bracket round is the same ambiguity one level up.
  - **‼️ BOYS AND GIRLS ALWAYS SHARE A LEAGUE.** A league belongs to the SCHOOL,
    so the map is drawn ONCE per classification over every sponsor and both
    gender fields read it. It used to be drawn per gender — a school could be
    Chinook League for girls and Quarry League for boys, invisible for as long as
    both draws produced "<area> District" from the same map. Blocks balance on
    the girls-inclusive pool (girls sponsorship is the superset), so a league's
    boys half is the ~88% that fields a boys team; 11 girls' teams and 9 boys' in
    one league is correct, not an imbalance.
  - Names must be **distinct to a READER, not merely unequal**: a candidate
    sharing its LEADING WORD with a league already drawn in that class is
    rejected. "Halbrook Basin" (area) beside "Halbrook" (county inside it)
    shipped, and read as one league. Never a numbered fallback.
  See `docs/AAR-jhsaa-league-identity.md`.
- **‼️ A DISTRICT IS `(CLASSIFICATION, name)`, never the name alone.** The JHSAA reuses
  its geographic district names at every level — "Halbrook Basin District" is FIVE
  leagues — which is why the archive is keyed `standings[group][district]`. A route or
  lookup keyed on the name alone silently serves the 3A-1A league under a 7A heading,
  with all the right data and all the wrong league. Route: `/jhsaa/district/<group>/<district>`.
- **‼️ `m.score` on a shared bracket card is WINNER-FIRST, never home-first.**
  `_bracket.html`'s `brk_row` splits the string and picks its half by which side WON, so
  a `f"{home_points}-{away_points}"` string swaps the two numbers on every card the AWAY
  team won — and is correct on every card the home team won, which is what hid it through
  a design pass, a review and a merge (the wrong half reads as upsets). Build it
  `max-min`. Same family, and worse: **a tennis SET score is ALWAYS written from the
  WINNER's side** — a domain convention, not a perspective, so both teams' cards show the
  identical string and only the names and the d./l. marker differ. The engine already has
  this (`MatchResult.scoreline`, "from the winner's perspective"; the college league
  stores it and un-flips with `home_won`), but `jhsaa._score_str` reimplemented it
  HOME-first. Normalise at the render — `state._jh_reported_lines`, keyed on `home_won`,
  and it COPIES (`play_dual` appends the SAME `lines` list to both teams). Flipping "for
  the away card" is NOT the fix; that just moves the error onto the home card. The stored
  JHSAA string stays home-first because seasons are already archived that way and
  `jhsaa._games` wants the directional split for oGS.
  See `docs/AAR-jhsaa-bracket-score-sides.md`.
- **The state draw uses the SHARED bracket tree** (`state._bracket_canvas` +
  `templates/_bracket.html`), like the NCAA bracket and the Preseason NIT — the macros
  take `ep`/`epq` for the link endpoint and honour a team's own `mark`. Don't fork a
  fourth bracket; small screens get round TABS (`jh_round_tabs`), a second presentation
  of the same rounds. **`_bracket_canvas` connects columns POSITIONALLY** (equal width →
  one feeder each, otherwise the `2k`/`2k+1` halving), so raw JHSAA round sizes
  (12→6→3→1→1) are an invalid input: at 3→1 it draws nothing for the third winner, who
  byed into the final. `_jh_bracket_cols` materialises each bye as an explicit
  pass-through card (`_jh_bye_card`), making it 3→2→1 — a shape the halving rule already
  draws right. Feed the helper the real shape; don't teach it special cases.
  - **‼️ `brk_canvas` takes a `_bracket_canvas` RESULT, never the column list that goes
    INTO it.** It dereferences `cv.width` / `cv.columns` / `cv.cards` / `cv.links`, and
    Jinja resolves a missing attribute on a list to Undefined and prints nothing — so the
    TOC page shipped as a toolbar and a champion above a zero-size empty box, with no
    error, no log line and correct columns sitting one function call away. A template is
    the one place here where the wrong TYPE renders a page instead of raising: anything a
    template dereferences by attribute must be checked by RENDERING it. Same family:
    `jh_round_tabs(rounds, u, gender, id='jhrd', pin=none)` — the fourth positional is the
    DOM id, and passing `scope.pin` there silently un-keys the round list from its script.
- **‼️ THE INDIVIDUAL STATE TOURNAMENTS — six flighted draws, PRESEASON, fully credited
  (owner rule 2026-08, `app/jhsaa_individuals.py`).** No. 1-3 singles and No. 1-3
  doubles, each crowning its own individual state champion, per classification per
  gender, plus a separate **mixed doubles** event. The high-school port of
  `app/individuals.py` and deliberately the same shape. Lessons:
  `docs/AAR-jhsaa-individual-state-tournaments.md`; design:
  `docs/DESIGN-jhsaa-individual-tournament.md`.
  - **‼️ THE CORE SIX, PLUS EVERY FLIGHT THE CLASS'S STATE FORMAT CONTESTS (owner
    rule 2026-10, superseding "3 singles + 3 doubles in every classification").**
    `jhsaa_individuals.flights_for(group)`: No. 1-3 singles and No. 1-3 doubles
    ALWAYS (a floor — a doubles-heavy class never loses No. 2 singles), widened to the
    State format: S1-S4 + D1-D5 in the 4S/5D classes, S1-S6 + D1-D5 in 5A, S1-S3 +
    D1-D4 in 6A/11B and the 1S/4D classes, the six in 1A and Group 2. **110
    championships a gender.** `FLIGHTS` is the union (S1-S6, D1-D5) for name lookups
    and rankings; a page shows a SEASON's flights off the archive
    (`world.jhsaa_individual_flights`), never today's slate, so pre-change seasons
    render their six.
  - **‼️ ENTRIES ARE SEATED BY THE CLASS'S STATE ARRANGEMENT, NOT BY RANK (owner rule
    2026-10).** The preseason ability ladder is the INPUT; `arrange_sheet` runs
    `jhsaa._arrange_postseason` on the top `entry_count(group)` at `slate_format(group)`
    — 5A's top eight supply S1-S6 + D1 and the strongest configuration decides who
    plays singles, #9-#16 form D2-D5 by doubles strength. Where the kept core flights
    outrun the State format (1S/4D, 2S/3D) the slate is arranged one or two singles
    seats wider by the same mechanism (4A: 3S/4D off the top eleven). `flight_ranks`
    are POSITIONS in that arranged sheet. Never rank → flight by hand again.
  - **PRESEASON is what makes ability-selection honest** and it is why the event is an
    INPUT: run before a league dual there are no results to earn a berth on, and
    `credit_draw` writes into the same `records` `coach_eval` reads, so a deep run
    moves a player up the ladder before the season starts.
  - **OPEN FIELD, NO DISTRICT QUOTA** (owner: talent is not evenly distributed
    geographically — "a strong league's third-best beats a weak league's champion").
    82-107 entries into a flat **128**, byes to the top seeds, the NJSIAA model. ‼️ An
    open field is CHEAPER than qualifying, not dearer: a single-elimination draw plays
    `entries − 1` matches whatever its shape, so qualifying rounds ADD matches (10,569
    open vs 12,204 with a quota).
  - **‼️ EXCESS BYES MUST NEVER DOUBLE UP IN ONE PAIRING — a bug in the SHARED
    `engine.tournament.seeded_draw`, found here and fixed there.** It byes the top
    seeds' opponents, then dropped the REMAINING byes on random open slots with no
    partner check. Two byes in one pairing is not a bye, it is a MATCH THAT DOES NOT
    EXIST: the player opposite advances twice unplayed, the next round stops being
    half the one before it, and `state._bracket_canvas` — which links columns
    positionally on exactly that halving — draws the tree wrong. Latent until byes
    outnumber seeds: **measured, fields of 82-92 in a 128 draw leaked one in most
    draws, 93+ never did** — i.e. most boys' classifications in the real association.
    Always avoidable (`n_real > n/2`, so byes < pairings), so the fix takes NO
    fallback; verified over 3,564 draws, sizes 3-299. Pinned in
    `tests/test_bracketing.py`. ‼️ The owner offered to drop to 16 seeds to fix it;
    that was unnecessary and declined — the defect was in how byes were PLACED, not
    how many seeds exist. **Diagnose the defect before spending a design decision.**
  - **‼️ THE ENTRY SHEET IS FROZEN BEFORE THE FIRST DRAW (`entry_sheet`) — reading the
    ladder per flight is a CORRECTNESS bug.** `credit_draw` writes `ts.records` and
    `_order` sorts on `coach_eval(p, ts.records.get(p.pid), …)`, so crediting S1 MOVES
    the ladder S2 is then selected from: a No. 1 who slipped to No. 2 on his own S1
    result was entered at No. 2 singles as well while somebody else was entered
    nowhere. **Measured on a real 1A boys field: 23 of 751 players in two flights**,
    nothing raised, every draw internally consistent. ‼️ Counting SEATS does not catch
    it (a program still fills nine, 1+1+1+2+2+2, when one person holds two) — count
    DISTINCT PIDS, and test through `run_preseason`, not `flight_entry` on a fresh
    TeamSeason, which cannot see it.
  - **‼️ A MATCH TIEBREAK PRINTS ITS POINTS, NOT `1-0` (owner, 2026-08: "1-0 doesn't
    tell me anything").** Three of the four code paths got this wrong and it was
    pre-existing: `engine/doubles.py`'s full model returned the SET score and threw
    `_tb_points` away three lines after recording it, and BOTH fast models
    (`fast._play_set`, `doubles._simulate_fast`) had nothing to report because the
    fast model decides a tiebreak with one coin flip and never plays the points. Live
    in the **Davis/BJK cups**, which run a 10-point decider at fast fidelity. The fast
    fix (`fast._mtb_score`) reads the margin out of **the draw already taken** — how
    far `r` landed from the threshold IS how comfortable the win was — because
    drawing again would shift every later scoreline and break `engine.boxstats`,
    which replays the flow on the promise that recording it costs no rng. Win rate is
    therefore unchanged (the flip is byte-identical); only the detail is new.
  - **‼️ SEEDS ARE THE ENGINE'S EXISTING RULE AND ARE PUBLISHED IN TIERS.**
    `seed_count` is already a quarter of the draw and `seeded_draw` already places
    [1], [2], [3-4], [5-8], [9-16] onto mirror anchors — which is exactly how a real
    association releases them ("SEEDS 5-8 (Alphabetical)"), because a No. 6 seed is not
    ranked under No. 5, it is a member of that tier. Never print a flat 1..32 list.
  - **‼️ SCORED WITH `individuals.INDIV_FMT`, IMPORTED — never re-declared.** Best-of-3,
    no-ad, **10-point match tiebreak** deciding set: the college individual
    championships' own format. A draft added a `best_of_3_ad` preset to justify a
    "championships are played with ads" exception; the owner asked whether the college
    event already did 2-of-3 with a 10-point breaker, and it did. **Look the constant up
    before writing an exception to a rule.** This is the one place JHSAA scoring differs
    from `MATCH_FORMAT` (whose third set is full).
  - **‼️ FULL CREDIT, AND IT NEEDED NO NEW CODE** (owner: *"treat them like the regular
    season + playoffs, easiest idea no fuss"*). Three earlier decisions carry it: the
    flights are named **S1-S3/D1-D3, the same slots a dual uses**, so `FLIGHT_WEIGHTS`
    already prices them; the phase is deliberately **outside `POSTSEASON`**, so
    `jhsaa_awards._phase_weight` gives 1.0; and a pair credits BOTH members with
    `partner` set, which is what `_pairs` keys a partnership on. It is still its OWN
    phase (`"individual"`) — a phase is the archive's identity for an event.
  - **‼️ AND THE OWN-PHASE DECISION IS LOAD-BEARING FOR A REASON NOBODY PLANNED.**
    `jhsaa_awards.FLIGHT_S2S3_REGULAR` deflates S2/S3 to roughly **D4's weight**, but
    ONLY when `phase == "regular"` — because the league's 3S/4D format seats ranks
    #10-#11 there. This event's S2/S3 are the program's genuine #2/#3. Archived as
    `phase="regular"` (the obvious way to get "ordinary weight, no fuss"), **every
    individual No. 2 singles champion in Jefferson would have been scored as a
    tenth-best player** — silently, with normal-looking résumés. Reusing a phase to
    inherit its behaviour inherits ALL of it, including corrections written for that
    phase's particular lineup shape. Pinned by
    `test_individual_s2_s3_escape_the_LEAGUE_s2_s3_deflation`.
  - **‼️ `state._finish_short` IS WRONG FOR A 128 DRAW and says so in its own docstring**
    ("every field converges on the same 24-team main draw… so a team still alive above 24
    went out in the QUALIFIERS"). True for the TEAM event; here it renders R128, R64 AND
    R32 all as QUAL. The individual event has its own `FINISH_BANDS`; the team path is
    untouched. A function documenting itself as needing no parameter is stating an
    assumption — adding the parameter is the wrong repair.
  - **‼️ MIXED DOUBLES CANNOT LIVE IN `run_season`.** That takes ONE gender and a mixed
    pair is one player from each, so it runs at the WORLD rung (`run_mixed_season`) —
    where `renumber_divisions`/`reletter_conferences` run. One flight, one bracket,
    **one entry per school**, drawn from **below the class's individual entries**
    (`mixed_from_rank` — #9 on the six-flight slate, #16 in 5A; a consolation event for
    the players the main slate has no seat for; `ROSTER_FLOOR` 20 − 16 leaves ≥4). It is archived under gender **`'mixed'`** — it belongs to neither field — and
    **credits NOTHING to anybody** (owner rule), which is what lets it run outside any
    season at all.
  - **‼️ THE LEAGUE YEAR BEGINS IN JULY (owner rule 2026-08): summer mixed → fall boys
    → spring girls, ONE unit.** So mixed is the FIRST event of the year, not the last:
    June's seniors have graduated and the RISING squads play it. A reviewer read the
    summer date the other way (a last hurrah for departing seniors) and concluded the
    event needed the previous year's rosters and a gender-specific credit policy — it
    needs neither. ‼️ But it DID surface a real fault: `run_mixed_season` was handed
    `run_season`'s `season["teams"]`, whose `records` hold a season that on this
    calendar HAS NOT BEEN PLAYED YET, and `_ladder` reads `records` — so the below-#9
    pool was cut from a finished ladder for the event that OPENS the year. It now
    builds its own `district_teams` (no results → `_order` is ability order, the same
    basis the six flights use). **Never hand it a played season.**
  - **‼️ THE ARCHIVE IS ITS OWN TABLE (`world_jhsaa_individual`), one row per draw**, and
    two size mistakes got it there. (1) Matches stored full COPIES of their entrants on
    both sides, repeating each up to eight times over — **3.5 MB** a gender; they now
    store INDICES into `entries`, the way the engine's own `TourneyMatch` does (**1.7
    MB**). (2) 1.7 MB is still far too much for the `world_jhsaa` summary blob, which
    every JHSAA page reads IN FULL — the hub's champion list would deserialise every
    bracket in the association. Same reason the duals table exists. ‼️ And NOT a row in
    `world_jhsaa_dual`: that row is a dual between two SCHOOLS with pf/pa and `lines`,
    and six readers fold it into records and court totals — an individual match dropped
    in there lands on programs' records exactly as JV duals did before `level`.
  - **‼️ `_draw_seed` USES `blake2s`, NEVER `hash()`** — Python salts str hashes per
    process and these draws are ARCHIVED, so "the same season" must survive a restart.
    `run_season`'s own `hash(group) % 9973` is an older wart of the same shape: it is
    left alone (fixing it would change every archived season) and must not be copied.
  - **‼️ ON A PLAYER PAGE, MOST APPEARANCES ARE NOT ACCOLADES** (owner layout,
    2026-08). "State tournament results" sits above the flight records, collapsible
    like them (neither was), and shows a FINISH per draw — never a match log, since
    the dual card already logs matches. Three tiers: **gold** (champion only),
    **podium** (runner-up / SF / QF, honour named, no fill), **plain** (R16 and below
    — the round and the seed, no honour text at all). Owner: *"the section still
    matters because making Individual State is part of their record, but the UI
    doesn't falsely turn every appearance into an accolade."* Every tier gets a REAL
    licensed icon from `data/jhsaa/medals` (served by `server.jhsaa_medal`), plain
    included — *"you don't have to default to fake bad monograms"*; what separates
    the tiers is colour and weight, never whether a row may have a picture. The set
    splits into PODIUM art (1st/2nd/3rd) and ROUND markers (`final8`, `4th`); `4th`
    is unused because both semifinalists are third here (no 3/4 playoff). Individual
    results are deliberately kept OUT of the career W-L, which is the DUAL record.
  - **‼️ A RESULT IS ONE SENTENCE, AND BOTH SIDES GET A SCHOOL** (owner, 2026-08):
    `Olivia Miles (9), Foxboro def. Johnnia Jackson (11), Eastmont 6-0, 6-0` — the
    OSAA's convention, written identically by the IHSAA. **Grade is ARCHIVED with the
    entry** (`draw_to_dict`) because it is a property of the player in THAT season;
    deriving it on read would mean rebuilding a decade-old roster to recover what the
    draw already knew. History lives on the **History sub-rail → Individual
    Champions**, one flight at a time from a dropdown — this event crowns six titles
    per class per year, so it cannot show everything at once, and the owner is
    explicit about not wanting a page "listed all splayed on one page for me to
    scroll endlessly". ‼️ NO per-school title tally there (the Title Board already
    counts championships, and by-school individual counts are the NCHSAA shape the
    owner rejected), and NO explanatory microcopy on any of these surfaces.
  - **UI: the Championship sub-rail, labelled "Individual State"** (owner, 2026-08),
    with the flights switched INSIDE that view as a second sub-rail — never six items on
    the Championship rail, never one page with every draw splayed down it. The draw uses
    the SHARED tree (`_bracket_canvas` + `templates/_bracket.html`), which grew two
    optional attributes rather than a fourth bracket: **`t.name`** (the card shows a
    person, not a school) and **`t.pid`** (the link is `/jhsaa/player/<school>/<pid>`,
    whose pid varies card by card and so cannot ride in the canvas-constant `epq`). The
    pid is passed as DATA and the URL built in the template — `state.py` is a view-model
    layer with no request context. ‼️ The mobile `jh_round_tabs` fallback is deliberately
    NOT wired: `jh_mgame` renders a DUAL (two schools, a points score, a district) and
    would show empty rows for an individual card while raising nothing.
- **‼️ THE TOURNAMENT OF CHAMPIONS IS ITS OWN EVENT, with its own PHASE** (`jhsaa.
  POSTSEASON = ("state", "toc")`). It borrows the state event's 1S/4D shape and its strict
  best-nine lineup, but `run_toc` plays `phase="toc"`, because the phase is the ONLY thing
  that tells the two apart once they are rows in `world_jhsaa_dual`: written as `"state"`
  its duals landed on a program's state-tournament record and "did they reach the TOC?"
  had no answer to read. A phase is the archive's identity for an event, not a format
  selector. Both are excluded from TOSS (`rating_duals`). `world.jhsaa_toc_result` reuses
  the state draw's arithmetic with its OWN labels — `_finish_label` bands 5-8 as
  "Quarterfinalist" and a six-team meta-event has no quarterfinal. The finish rides on the
  ledger row, the totals, the honours panel and a GOLD `jh-tag toc` on the schedule (never
  the state event's green — the TOC is the rung above it).
- **‼️ AWARDS ARE RÉSUMÉ SELECTIONS, on their own page (owner SOP 2027-08,
  `app/jhsaa_awards.py`, `/jhsaa/honors`).** Never an ability leaderboard: selections
  come off the per-match log (`TeamSeason.matches` — opponent pids, flight, phase),
  scored on record, FLIGHT played (`FLIGHT_WEIGHTS`), opponent quality (two-pass),
  quality wins, cheap "good losses", head-to-head among near-ties, and postseason
  weight. Nothing reads OVR/talent/class year/last year. Per classification: State
  POY, All-State First/Second/Third (+**Fourth in 7A**) each **10 singles + 8
  doubles — the same size as an All-District team**, then Honorable Mention, plus a
  District POY and one All-District team per district. **HM is a THRESHOLD, not a
  team**: no slot count, size varies by how
  deep the class actually was (measured boys 7A 30 vs 5A 7), and **max 2 per school
  — a cap that applies to HM ALONE**; the numbered teams stack a school as high as
  its résumés earn (4 seen). If every class shows the same HM count, a slot count
  has crept back in — pinned by `tests/test_jhsaa_awards.py`.
  - **‼️ REGIONS ARE NOT THE SAME SIZE, so the honour scales with them** (owner rule
    2027-08). Halbrook Basin has 199 boys'/219 girls' programs; Millersylvania has 25.
    A region of **`AR_TIER2_MIN_PROGRAMS` (38, was 45 — owner 2026-09, so Alderwold and Juniper Highlands crown two in both genders)+** crowns a **First AND Second
    Team**; below that, ONE unnumbered team (calling it "First" with no second
    promises a tier that does not exist). Halbrook alone clears
    **`AR_HM_MIN_PROGRAMS` (90, was 100 — owner 2026-09: "the 100 was arbitrary"; Gold Valley AND Selquah, both genders, clear it)** and adds an **Honorable Mention** — All-State's
    threshold logic exactly (no slot count, same criteria and flight weighting)
    but capped at **ONE entry per school** (`AR_HM_PER_SCHOOL`), an entry being a
    singles player OR a pairing. **Thresholds are on the PROGRAM COUNT, never a
    list of region names** — the owner named four regions and the counts said five
    (Sebastian Cape, 49, is bigger than Ashbury Metro, 45). `all_region[region]` is
    `{tiers, honorable_mention, programs}` and **`jhsaa_awards.region_rows()` is
    the ONE place that knows that shape** — a reader that walks the dict itself
    will silently show a big region's First Team only.
  - **‼️ `used` CARRIES ACROSS THE TIERS OF A LEVEL** (`_pick_team`). Ranked slices
    keep tiers disjoint by INDEX, but a player with two strong partnerships sits at
    two indices, so a per-team `used` put the same athlete on the First Team with
    one partner and the Second with another. Owner: "that should not happen." The
    All-State tier loop had the identical shape and the same latent bug.
  - **‼️ AN ATHLETE'S CATEGORY IS THEIR BETTER DISCIPLINE, NOT THEIR MORE FREQUENT
    ONE** (owner rule 2027-08: "kids can't play singles and doubles in the same
    match so just take their better thing and give them that"). `_assign_primary`
    compares STANDING — percentile in the gender-wide singles field vs percentile
    of their strongest partnership in the gender-wide pairs field — because a
    singles résumé and a partnership's are different currencies and cannot be
    compared raw. Ties to singles. ⚠️ `_pairs` therefore builds EVERY partnership
    and the cross-category ones are dropped after; gating pairs on the primary is
    circular, since the primary is derived from the pair ratings.
  - **‼️ ALL-REGION IS REGION-WIDE AND CLASS-BLIND** (owner rule 2027-08). There is
    no 7A All-Region team — there is a **Gold Valley All-Region team**, drawn from
    every program in Gold Valley whatever its enrollment, exactly as in real life.
    It is therefore selected ONCE PER GENDER (`jhsaa_awards.region_awards`, off the
    gender-wide `build_pool`), archived at the SEASON level beside `all_district`
    (NOT in `awards[group]`), and every reader merges it in — `honors_for` takes it
    via `{**aw, "all_region": arc["all_region"]}`. Per classification it was a
    DISTRICT BY ANOTHER NAME: a class-region holds 4-5 schools, so ten regions × six
    classes × 18 selections honoured ~1,080 players out of ~300 programs and every
    school placed somebody. Region-wide: 180 selections, 47% of schools placing vs
    All-District's 83%, teams mixing 4-5 classifications. **Class → district IS a
    hierarchy (a district is `(classification, name)`); class → region is NOT** — the
    honors page's Region tab deliberately ignores the classification dropdown and
    says so on screen. Do not "tidy" All-Region back inside a class's slate.
  - **Ratings are computed GENDER-WIDE, once** (`build_pool`), then each class's
    slate is selected from it. Non-district play crosses classifications, so rating a
    class alone cut those edges out of the opponent graph and defaulted every
    cross-class opponent to 0.5 — the same reason TOSS is computed over the whole
    gender.
  - **‼️ DOUBLES HONOURS GO TO PAIRINGS, NOT TO INDIVIDUAL DOUBLES PLAYERS** (owner
    correction 2027-08). "8 doubles" is eight doubles TEAMS — sixteen athletes. The
    candidate entity is the PARTNERSHIP (`_pairs`, keyed on the sorted pids), its
    résumé is only the matches those two played TOGETHER, and it is rated against
    the OPPOSING PAIR (`_q_pairs`/`_h2h_pairs`), never against individuals. Partners
    rotate in this format, so one player is several candidates (`MIN_PAIR_MATCHES`
    6 separates a partnership from two people put together once). **Which category
    an athlete is considered in is decided by ACTUAL PARTICIPATION**
    (`_primary_discipline`, ties to singles) — not by whichever résumé scores
    higher — which is also what makes "no athlete in both halves of one team" true
    by construction; `_take`'s `used` set catches the rest. ‼️ **Every "was this
    person honoured?" test goes through `jhsaa_awards.row_pids`** — matching on
    `row["pid"]` credits HALF of every pairing and looks perfectly fine on the
    surface it is on. A team may be short a pairing where the pool cannot supply
    eight disjoint ones (thin regions); **do not backfill**.
  - **‼️ FLIGHT WEIGHTING IS STRUCTURAL, NOT A SMALL BONUS** (same correction). Two
    mechanisms, both load-bearing: `FLIGHT_ALPHA` (1.00/0.90/0.70) sets how far
    apart the flights sit, `FLIGHT_FLOOR` sets how far down the card a level reaches
    at all — **State is a #1/#2 honour**, Region reaches #3, District has no floor.
    Below the floor a player needs `_extraordinary`: a near-perfect record AND a win
    over somebody who played at or above the floor, **checked against the match log,
    not by re-scoring** (re-scoring only re-asks what the weights already answered).
    Do NOT soften the alpha to open a lower level up — that was the old shape and it
    opens the state list at the same time. The **flight sanity check**
    (`_flight_report`) is archived per season (`awards[g]["flight_check"]`) and
    rendered on the page: counts by flight plus every below-band pick by name,
    flight and record. It is an artefact of a DECISION — never recompute it on read.
  - **‼️ AWARDS ARE SELECTED AFTER THE LAST DUAL**, beside the record snapshot in
    `run_season`. They used to be selected inside the qualification loop, i.e.
    BEFORE Sectionals: `PHASE_WEIGHT` weighted a postseason nobody had played, and —
    silently — the 1S/4D postseason moves most of a roster into doubles, so the
    participation split the category rule reads was taken with a third of the season
    missing. Same fault, same function, as the record-snapshot bug above; that one
    had arithmetic that failed, this one had none.
  - **The page is four VIEWS of one slate, not one scroll** — All-State /
    All-Region / All-District / method as TABS, and the two that are themselves a
    set of teams get a `<select>` switcher (one region, one district on screen;
    the Region tab is class-blind and carries a note saying so). Each
    team announces its halves ("Singles 10" / "Doubles teams 8 pairs · 16 athletes"),
    because eight pairing rows otherwise read as eight individuals. The hub rail is
    an INDEX of the page, not a copy of it. `.jh-award` is a fixed-column CSS grid —
    **always emit the rank cell**, empty or not, or every unnumbered team shifts a
    column. Data-bearing coverage lives in `tests/test_jhsaa_toc.py`.
- **‼️ A MIXED DOUBLES TITLE CREDITS BOTH PROGRAMS (owner correction 2026-08).**
  `world.jhsaa_school_individual_champions` excluded it — a mixed pair is one player
  from each of a school's two SEPARATE teams, so a page scoped to one gender "had no
  flight-box row to hang it from". That answered a LAYOUT question by dropping a title
  the school actually won. The entry's `school` is the SCHOOL (one name, shared by
  both its teams), so the boys' page and the girls' page each show it, exactly as they
  each show their own No. 1 doubles title, and the row names both players because the
  pair is what won it. It counts in the program page's "Individual state champs" tile.
  ‼️ It is deliberately the OPPOSITE of the career rolls one level down, where a mixed
  title credits only the winner's own gender: a career belongs to a PERSON and a person
  has one gender; a PROGRAM has both teams.
- **‼️ THE BEST SEASON IS THE FURTHEST RUN, NOT THE BEST RECORD (owner rule 2026-08,
  `world.jhsaa_season_depth`).** The program page ranked "Best season" on win
  percentage, so a 28-4 that lost in the State Octofinals outranked a 22-7 that
  reached the State semifinal — and the semifinal is plainly the better year. The
  measure is the postseason FINISH, tiered TOC > State > the road to it > no
  postseason, with the RECORD only breaking a tie between two runs that got equally
  far. A State finish is `state_place` (teams still alive, 1 = champion), NEGATED —
  never a string compared to a label; a pre-State exit ranks on `world.jh_road_ladder`,
  whose names come from `jhsaa`'s own constants for the `jhsaa_title_stages` reason (a
  renamed rung would silently stop ranking). **`worst` was deleted** (owner: "nobody
  wants to see that"), and so was the whole season-summary tile strip: it restated the
  identity block's record/district/finish and then the Program panel's all-time record
  and state trips — **the identity block owns THIS season, the Program panel owns the
  career, and nothing owns both**. The panel counts ROAD TO STATE units won
  (`road_titles`, which subtracts the district title `unit_wins` leads with) and
  INDIVIDUAL STATE CHAMPS — one per FLIGHT, so a doubles title is one champion and not
  two. `tests/test_jhsaa_best_season.py` pins the order as a pure fold; it needs no
  archived season.
- **‼️ THE TWO CAREER ROLLS — Repeat POY and Repeat State Champs (owner request
  2026-08, `world.jhsaa_poy_repeats` / `world.jhsaa_individual_title_repeats`).**
  Every other JHSAA surface is scoped to ONE season, so a multi-year run is
  invisible: the champions grid shows a name in 2028 and the same name in 2030 with
  nothing joining them. These fold across every archived season and sit on the
  **History sub-rail between the Title Board and Retired Programs**. Both are
  CLASS-BLIND (the Title Board's rule — a career crosses reclassification and
  play-up) and the classification rides on each AWARD/TITLE instead; both are
  **uncapped** and include everyone with **2+**, sorted by count then recency (the
  titles roll breaks a tie on flight quality first). The page shows the class and
  the flight and does NOT weight them — a 2A run and a 9A run are for the reader to
  judge.
  - **‼️ A DOUBLES POY CREDITS BOTH ATHLETES, and a DOUBLES TITLE CREDITS EACH
    PARTNER SEPARATELY — for two different reasons.** The POY is one award row
    describing a pairing, so it reads `jhsaa_awards.row_pids` like every other "was
    this person honoured?" question. The individual titles are the OPPOSITE of the
    awards module's pairing rule ON PURPOSE: a career is a person's, and the same
    player wins with different partners in different years, so keying doubles on the
    pair splits one career into two half-careers and counts neither. The partner is
    shown per title as context, never as a co-holder of the row.
  - **Keyed on the PID, never the name** — a pid survives a transfer and a rename,
    which is what lets one row read "Coles Creek 2028-29, Mater Dei 2030-31"
    (`state._jh_school_run`, which collapses only CONSECUTIVE years so a player who
    left and came back reads as two stints).
  - **‼️ THE CHAMPION IS EXTRACTED IN SQLITE (`json_extract`), not by parsing every
    draw in Python.** This walks EVERY draw of every archived season — eleven classes
    × six flights × N years, where the individual-champions page loads one class —
    and a draw is a ~30KB blob. The blob already stores `champion` as an INDEX into
    `entries`, so json1 returns just that entrant and `_relabel` runs on the small
    dict. Parsing the lot on the one gthread is the hazard this section keeps
    relearning.
  - **Explicitly out of scope (owner): no All-State roll and no League/District POY
    roll.** The association crowns a district POY per league per class per year, so
    aggregating those is a longer list of more people, not a harder achievement.
  - **‼️ MIXED DOUBLES COUNTS ON THE TITLES ROLL** (owner correction 2026-08: "if a
    kid wins a mixed doubles title it counts"). A first pass excluded it by reading
    across from the rule that mixed credits NOTHING — but those are different
    things: that rule is about awards, TOSS and the recruit hand-off, and this roll
    is a record of state titles a person has won. **Only THIS gender's half of the
    pair is credited**: the archived entry is `[boy, girl]` by construction
    (`jhsaa_individuals.mixed_entry` is its only builder), so the side is an INDEX,
    and crediting both would put a boy on the girls' roll. The tie-break between two players on the SAME
    COUNT is **S1, D1, S2, D2, S3, D3, XD** (owner 2026-08) and is **DERIVED from
    `jhsaa.FLIGHT_WEIGHTS`** (`world._jh_flight_rank`), never typed — that table
    already prices every flight for TOSS and the award résumés, and sorts to exactly
    this order. A first pass built the rank off `jhsaa_individuals.FLIGHTS`, which is
    S1-S3 then D1-D3 because that is how a DRAW SHEET reads, and shipped a ranking
    the association does not use (No. 1 doubles below No. 3 singles). **D1 sits level
    with S1 because the dual does**: a state dual is 1S/4D and anti-stacking makes
    S1+D1 consume ranks #1-#3 — measured over 40 5A girls programs, S1 is staffed at
    mean ability rank 1.2 and D1 at 2.4, and most classes have no No. 2 singles seat
    at all. (The INDIVIDUAL entry sheet is the other way — S2 = #2, D1 = #4+#5 — which
    is why this reads as arguable from that event alone.) It only decides who is
    listed first; every title counts the same toward the count.
  - `tests/test_jhsaa_repeat_rolls.py` hand-archives four small seasons — one played
    season cannot contain a repeat.
- **A classification's rankings have a PAGE, not a rail panel** (`/jhsaa/rankings`,
  `jhsaa_rankings_view`). `jhsaa_group_ranking` always returned every program in the
  class; the hub shows the first twelve of it beside the bracket and links to the rest.
  Same archived index, no second computation.
- **A cross-link carries `scope.pin`, never `scope.year`.** `pin` is the year ONLY while
  browsing an archived season (None on the latest), so drilling from the 2027 hub into a
  program shows 2027's roster/schedule/record/finish, while links taken on the live
  season stay clean and follow the world forward. Omit it and `jhsaa_school` silently
  falls back to the newest archived year. The season buttons in `jh_header` stay explicit
  (`year=y`) — that is how you pick a season; everything else pins. Every roster / All-State / POY / bracket name links to
  `/jhsaa/player/<school>/<pid>` — **by PID, not name**: a pid keys on (school, gender,
  entry year, seat), so it is stable across all four years and matches the award rows.
- **‼️ THE SCOPE BAR SWITCHES SCOPE, NOT PAGE (owner rule 2026-08).** Gender, class and
  season all go to the page you are **ON**, swapped for that axis — `server.
  jh_scope_url` (a Jinja global) resolves `request.endpoint` and re-emits it, carrying
  the page's own query state (a sort, a filter, a district select) so a gender switch
  does not also re-sort the table you were reading. They were hardcoded to `jhsaa_page`,
  so comparing the boys' and girls' rankings meant hub → rankings again, on every page
  for every axis. Two fallback tables, for where "stay here" has no meaning: a class
  switch on a page keyed to ONE program (`jhsaa_school`, `jhsaa_player`) goes to the
  hub, on a `jhsaa_district` to that class's league index (a league is
  `(classification, name)` — the same name in another class is a different league, and
  may not exist), and a GENDER switch on `jhsaa_player` goes to the school (a pid is a
  seat on one gender's roster). A class-BLIND page (TOC, History) is NOT a fallback and
  stays put — `jhsaa_toc_view`/`jhsaa_past_winners` take `group` for the rail alone, so
  the class you were browsing survives the visit. ⚠️ `page` and the Players directory's
  own `gender` filter are deliberately DROPPED from the carried args: kept, `gender`
  silently outranks the gender just picked in the header.
- **Sport is a DROPDOWN** (owner, 2026-08), like the season — not a two-button rail.
- **‼️ `/jhsaa` IS THE FRONT PAGE, NOT A CLASS HUB (owner spec 2026-09, `app/jhsaa_desk.py`,
  `docs/AAR-jhsaa-front-page-story-desk.md`).** An editorial front door — facts strip,
  ONE lead, a short feed, the POY and Programs desks, one chart, the doors — built from
  DETERMINISTIC story detectors over the archive, ranked by salience. The class hub is
  `/jhsaa/class` (endpoint still `jhsaa_page`). **NO GENERATED PROSE, NO ADJECTIVES:** a
  headline leads with a number or a name ("No. 7 seed G reached the 9A final"), pinned by
  `tests/test_jhsaa_desk.py`. NOT on the front page, by owner decision: a champions grid
  (Honors owns it), repeat runs, streaks, droughts, JV, rankings as content, and season
  PHASES (a JHSAA season is simulated whole at week 0 — there is no "in progress").
  - **‼️ EVERY READ ON THIS PAGE IS SCOPED TO ONE SEASON — NEVER A CAREER FOLD (owner
    rule 2026-09).** `load_season` also loaded a RECORD BOOK strip, which meant
    `jhsaa_career_wins` — by its own docstring *"the heaviest fold in the section"*, one
    pass json-parsing every archived varsity line of every season — plus the UNMEMOISED
    `jhsaa_individual_title_repeats`, for BOTH genders, inline on the request thread. On
    a ~50-season save that held the one gthread for MINUTES. ‼️ The tell was diagnostic
    and nearly sent the hunt elsewhere: rankings, brackets, program pages and the class
    hub all stayed fast, because only `/jhsaa` compiles the desk — so it read as "the
    front page is broken", and (the section's front DOOR being the thing that hangs) as
    the whole JHSAA section being unreachable. The panel is REMOVED, not deferred: the
    career-wins and repeat-champions boards on the History rail already own those
    records and defer them through `_jh_deferred`, so restating their top row here
    bought a strip of wasted space at the price of the section's entrance. Pinned by
    `test_the_front_page_never_folds_the_whole_archive`. **Before adding anything to
    this page, ask what it costs on FIFTY seasons, not on one.**
- **‼️ TRUNCATION: NUMBERS NEVER SHRINK, NAMES WRAP (owner rule 2026-09).** In a `nowrap`
  ledger every fixed column is a number sized to its widest value and the one unsized
  column is `td.nm`, which wraps — never `text-overflow: ellipsis` on a name, never a
  record cut to "18-1(". District NAMES are omitted from every secondary line (rankings,
  directories, rails); the district record stays and the name is one click away.
- **‼️ ONE "CHAMPIONSHIP" TAB, THREE VIEWS OF IT (owner, 2026-08).** State, Bracket and
  TOC each led with the same champion hero and the same draw, so three of twelve tabs
  asked one question. They are still three PAGES (an index, a full tree, a different
  event) reached as ONE destination and switched on the `jh-subrail` under the tabs —
  the section's own layout rule for parallel views. Don't promote one back to a tab.
- **‼️ THE TITLE BOARD (`/jhsaa/titles`, `world.jhsaa_title_board`) — owner rule
  2026-08.** One row per program, one column per thing there is to win: the TOC, each
  STATE finish (CHAMP · F · SF · QF · OF · R1 · QUAL — `world.JH_STATE_COLUMNS`, the
  same short set as `state._FINISH_SHORT`), each round of the ROAD (Areas · Sectionals
  · Wards · Regionals · Zonals · Super Regionals · Semi-State · Divisionals ·
  Semi-Conference · Conference), and the league title. Sortable and filterable in the
  browser; it lives on the **History** sub-rail beside the champions grid, which
  answers the same question from the other end ("who won 9A in 2035" vs "what has this
  program ever won").
  - **‼️ ROAD CELLS ARE TITLES, STATE CELLS ARE FINISHES.** A unit won is an honour
    the program keeps, so the road counts wins; the State event has exactly ONE title
    per class, so the rest of that group is how often a program got that far.
  - **‼️ ONE PASS PER SEASON, NOT ONE PER SCHOOL.** `_season_row` answers this for ONE
    program and reads the whole year's archive to do it — asking it for ~860 programs
    across every season re-reads each season ~860 times. The board walks each season's
    archive ONCE and credits whoever it names, which costs what the program-history
    page costs instead of 860 of them.
  - **It is a FOLD, not a store** — the same rule as `jhsaa_school_history`. Do NOT add
    a `world_jhsaa_titles` table: the archive already determines every number, and a
    second store is a second source of truth for a decision already recorded.
  - **‼️ STAGE NAMES COME FROM `jhsaa`'S OWN CONSTANTS** (`jhsaa_title_stages` reads
    `_STAGE_NAMES` / `_RECOVERY_NAMES`), because a unit win is bucketed by the stage's
    archived `round_names`: rename a round (`DIVISIONAL_NAME` has moved once already)
    and a typed column would silently stop counting, which looks exactly like an
    association that stopped playing that round.
  - **The class filter is the PAGE's, and it ignores the header's class rail** — the
    All-Region call, for the same reason: reclassification and play-up move a program,
    so its 4A titles and its 5A titles are one cabinet. Pinned by
    `tests/test_jhsaa_toc.py` against the program ledgers themselves, never against a
    second copy of the board's arithmetic.
- **‼️ THE PROGRAM DIRECTORY (`/jhsaa/schools`, `jhsaa_schools_view`) — owner rule
  2026-08, modelled on the OSAA's two schools pages.** There was no way to see all the
  programs: the only full list was Rankings, one class at a time and ordered on TOSS, so
  finding a program by town or league meant ctrl-F. Three groupings of ONE list
  (`JH_DIRECTORY_MODES`: county · classification & leagues · A–Z), never three pages.
  It reads `load_schools` and NOTHING else — no archive, no standings, no rating — which
  is deliberate: a directory answers "which programs are there and where", and it must
  render before a season has been played. Every row carries a lower-cased `q` haystack
  (name, town, locality, county, area, league, class) because the filter box is the
  thing replacing ctrl-F and ctrl-F could only ever match the NAME; narrow `q` back to
  the name and the page stops answering its question while looking perfectly correct.
  Pinned by `tests/test_jhsaa_routes.py` — the one JHSAA surface a route test CAN fully
  see, since it depends on no archive.
- **Layout rules the JHSAA surfaces are built on (they were each a long scroll first):**
  parallel views of ONE set of teams are **tabs**, not a stack (`_jhsaa.html::jh_tabs` —
  a district's standings / head-to-head / results); a parent page gets an **index** of
  its children, not their contents (the hub lists districts + champions, the standings
  live on the district page); sibling pages get a **`<select>` switcher** rather than a
  trip back to the index (the pattern `season_standings.html` already uses for
  conferences); and if two panels answer the same question, delete one — "District
  Champions" in the rail *was* the district index's champion column.
- **Schedule tags are THREE things, not one**: the league season (`dist`), the
  ROAD to State — Areas through Divisionals (`road`) — and the State event itself
  (`state`/`toc`). A State or TOC dual also carries its BRACKET ROUND beside the
  tag (R32/R24 · Octas · QF · SF · Final), read off the archived bracket rather
  than inferred from schedule position.
- **‼️ Schedule dates are a DISPLAY calendar, and the date belongs to the MATCH
  (`world.jhsaa_match_dates`), never to a card.** There is no clock inside a JHSAA
  season — it all runs in one rung at week 0 — so dates are derived from the persisted
  ORDER of play. They used to be derived per school from that school's POSITION in its
  own card, so the same dual showed two different days on the two schools' pages (Lake
  Esperanza's Super Regional read May 14, its opponent's read May 17): each card was
  internally plausible and only RECIPROCITY was wrong, which is why it survived. One
  date is now assigned per dual for the whole gender-season and both cards look it up
  (`world.jh_match_key` is the identity, the same from either side).
  - **‼️ NOT A ROUND ALLOCATOR, AND NEVER LONGER THAN THE SPORT'S SEASON (owner rule
    2026-10, `world._jh_lay_out`, `docs/AAR-jhsaa-calendar-fixed-window.md`).** The
    calendar used to pack the whole gender into statewide ROUNDS off the transitive
    play-order graph (`_jh_global_order` depth), so a season was as long as the longest
    dependency chain through the association — ~200 rounds on the owner's real save, a
    boys' season dated into March, four duals of one school on one day — while every
    card still read in order. The dates are COSMETIC and the window is FIXED: boys open
    August 1 and close `_JH_SEASON_CLOSE` (Oct 31 + a week), girls March 1 to early
    June. Each school's regular-season card is sliced into the season's blocks
    (`_jh_blocks`: early → pass 1 → mid-season → pass 2 → late tune-up, read off its
    own district duals) and spread across each block's share of the regular calendar;
    the postseason takes the tail, sized by the ladder's depth (`rung`); a dual lands
    on the LATER of its two schools' targets/cursors, so both cards agree and read in
    order. Unrelated duals share dates statewide freely; thousands of duals on one
    date is fine, and several simulation rounds may map to one date. ‼️ THE ONE
    HARD RULE IS ZERO DISTRICT DOUBLEHEADERS (owner rule 2026-10): a league dual is
    always dated, on its own day, never clamped short of the window. Compression,
    in the owner's order: unrelated schools share dates → rounds share dates → a
    late non-district dual becomes a doubleheader on the school's current
    non-league date (or goes UNDATED when its last date was a league or
    postseason day; every reader renders a missing date as the season alone) →
    two postseason rounds may share a day where the tail needs it (realistic
    tournament behaviour) → never two district duals. An ancillary dual never
    enters the postseason tail proper. `_jh_global_order` is used ONLY for the
    processing order, never to size anything. The day pattern is the loosest that
    holds the busiest card (`_jh_need`), up to six days a week; never a Sunday for
    varsity. Measured on a full-size season: boys Aug 2–Nov 1, girls Mar 1–Jun 8,
    zero order faults, zero district doubleheaders, ~5% of varsity duals undated
    (all non-district).
  - **JV SHARES DATES WITH VARSITY (owner rule 2026-10)** — "they just can't use the
    same players", and that is a lineup rule (2101), not a calendar rule. JV lays out
    the same way from its own opener (`_JH_JV_OPEN`, a month later) on `_JH_JV_DAYS`,
    may play a Saturday doubleheader, and its championship (`jv_state`) takes its tail.
  - **Boys play a fall calendar, girls a spring one** — cosmetic only; both are still
    simulated together in the same rung, with no separate clock, phase or season state.
    The association's reason (owner, 2026-10): the seasons were set when boys' and
    girls' golf were split — girls volleyball and soccer draw on the tennis pool, so a
    fall girls' season cost roster depth, and the many tennis-and-golf athletes can now
    alternate the two between fall and spring. See the fixed-window AAR.
    Mixed doubles (summer) and the individual tournaments (preseason) carry no date.
  - Classifications deliberately do NOT share stage dates — a 7A Super Regional and a
    3A one can fall on different days. The only invariant is that both sides of one
    dual show the same date.
  - **A showcase weekend keeps its shape**: a 1-day pod's three duals on ONE Saturday,
    a tiered block's four as Friday/Friday/Saturday/Saturday (`share`/`snap` in
    `_jh_lay_out`), and a card can never read backwards because the layout is monotone
    per school by construction.
  See `docs/AAR-jhsaa-program-history-and-design-pass.md`,
  `docs/AAR-jhsaa-postseason-calendar-lanes.md`, `docs/AAR-jhsaa-season-window.md` and
  `docs/AAR-jhsaa-calendar-fixed-window.md` (the current design).
- **The rung runs at week 0, BEFORE anything college** — in a save that simulates the
  association at all (`worldconfig.jhsaa_sim()`, OFF by default; see the section
  above) — marked done by the `world_jhsaa`
  rows it writes (the cups' pattern, not a flag). It must simulate the SAME season the
  recruit hand-off does — `world.jhsaa_season_year()` and seed 0, never the world index.
- **‼️ THE BOX SCORE IS THE DATABASE — one column, compressed, on the HOME ROW ONLY
  (owner rule 2026-09, `world.pack_lines` / `unpack_lines` / `_archive_lines`).**
  Measured on the owner's real 50-season lab save: `world_jhsaa_dual.lines` was
  **2,976 MB of a 4,402 MB file — 68% of everything the game has ever remembered**,
  growing ~69 MB a season (42,851 duals across both genders, varsity and JV), with
  `freelist_count` 0, so none of it was reclaimable slack. Two things were wrong and
  both are fixed:
  - **It was stored TWICE.** A dual is two rows and `play_dual` appends the SAME
    `lines` list to both teams, so every court was written verbatim on both. The
    away row now stores NULL and resolves through **`jh_match_key`** — the same
    tuple from either side, and already the identity the display calendar dates a
    dual by, so this introduces no new identity. `jhsaa_prior_meetings` had said so
    for years ("the two rows of one dual duplicate each other").
  - **It was uncompressed JSON.** The slot names, key names and player names repeat
    on every court; zlib gets **2.31x** measured on the 2075 export. Together:
    2,976 MB → ~645 MB, and a season costs **15 MB instead of 69**.
  - **‼️ THE ENCODING IS SNIFFED, NEVER MIGRATED.** Legacy rows are plain JSON
    `str`, new rows are `bytes`; SQLite's dynamic typing keeps both in one
    TEXT-declared column and the storage CLASS is the discriminator. So a
    50-season archive keeps reading with no migration, no version column and no
    flag to drift — the `_relabel` idiom, derive on READ — and adopting this never
    required rewriting a 4.4 GB file first. **Every reader prefers its OWN lines
    and only then the counterpart**, so a pre-dedup archive never depends on the
    lookup resolving.
  - **‼️ READ SHAPES, NOT SITES.** Whole-season scans read `home=1` and credit
    BOTH sides off the one row (half the rows, identical counts — `home_won` is
    relative to that row's school, so each side's `won` derives from it, never
    from a `home` flag). Per-school reads find their away duals through `opp`, in
    ONE extra query — never per row, which is the fingerprint-in-a-loop storm.
    ‼️ **AND THAT EXTRA QUERY IS A SECOND QUERY, NEVER A SECOND ARM OF THE FIRST.**
    `school=? OR opp=?` asks for both sides at once, reads beautifully, and can be
    narrowed by NEITHER index — SQLite scans every dual of the season. That shape
    shipped in `jhsaa.school_exposure`, which runs on every one of the ~1,600
    roster builds a season advance makes, so the whole archive was re-scanned
    ~1,600 times per year. `ix_jhsaa_dual_opp` mirrors `ix_jhsaa_dual` on `opp`
    and both must exist; pinned by `test_school_exposure_is_scoped_to_the_world_
    and_uses_the_index`, which checks BOTH arms because the slow shape is the one
    that reads best. **Adding a column to a WHERE clause can change its cost class
    while the query still looks right** — `EXPLAIN QUERY PLAN` both halves.
  - **‼️ A HOME-ROW LOOKUP MATCHES ALL FIVE FIELDS OF `jh_match_key`, not the pair.**
    `jhsaa_home_row_id` matched `(world_id, year, gender, level, school, opp)` and
    left out `phase` and `district` — but the same two programs meet more than once
    a season with the same host (a league meeting and a postseason rematch, a
    league meeting and a town rivalry), so it returned whichever SQLite reached
    first and the Match Center rendered one dual's box score under another's
    heading. Both callers hold the row they came from; pass the whole identity.
  - **‼️ `scripts/` READS THIS COLUMN TOO, and is where nothing renders to show it
    broke.** `scripts/fix_name_era.py` parsed `lines` as text off its own rows —
    which now raise on the home side and are NULL on the away side — and came
    through an `app/`-only sweep clean. The sweep scans `scripts/` as well.
  - **‼️ `jh_match_key` CARRIES NO GENDER AND NO YEAR, so a home-lines map MUST be
    built per `(world_id, year, gender)`.** The same two schools meet in the boys'
    AND the girls' season, in the same phase, at the same venue — one key. A map
    built across genders attaches the boys' box score to the girls' dual, with a
    perfectly plausible result and nothing raised. All four resolvers scope their
    query (`_schedule_rows`, the season fold, the research export,
    `jhsaa_home_row_id`); a global one was written in a VERIFICATION harness and
    reported 9,627 false differences, which is how this was found. Pinned by
    `test_the_dual_identity_is_only_unique_within_one_world_year_gender`.
  - **The one-time rewrite of an existing archive is
    `scripts/migrate_jhsaa_boxscores.py`** — READ-ONLY without `--apply`,
    per-season transactions that digest every box score before and re-read it
    through the real resolution path after (a mismatch rolls that season back and
    stops), idempotent, and an away row is nulled ONLY against a home row that
    compares EQUAL — a missing or disagreeing counterpart KEEPS its own copy.
    `--vacuum` is what returns the freed pages to the OS and needs free space
    about the size of the finished file. Measured on a real season-pair:
    **82.7 MB → 22.3 MB**, 532,436 flights identical.
  - **‼️ A MISSED READER DOES NOT FAIL LOUDLY.** `json.loads` on compressed bytes
    raises, but two call sites deliberately swallow ValueError to survive a
    malformed row, so a forgotten reader reads as "this season has no box scores" —
    every record, court total and award résumé silently zeroed. It already
    happened once inside this very change: `_schedule_rows` decoded through a loop
    (`for k in ("lines", "played", "tiebreak")`), so the column name never appeared
    on the `json.loads` line and a same-line sweep read clean.
    `tests/test_jhsaa_boxscore_storage.py` therefore sweeps for a loop variable
    whose tuple names the column — and stays NARROW on purpose, because a
    window-based version flagged the correct `("played", "tiebreak")` loop next
    door, and a check that cries wolf gets deleted by the next person.
- **‼️ THE JV SEASON AND VARSITY SHARE `world_jhsaa_dual`, so EVERY READER OF THAT
  TABLE MUST FILTER ON `level` — the research export did not, and shipped corrupt
  zips.** `research_export._load_archived_jhsaa_season` SELECTed `level` and never
  used it, so JV duals reached `duals.csv` with nothing marking them: 2039 boys
  carried **18,096 duals against 2038's 10,709**, and under `phase="regular"` only
  62% were the varsity 3S/4D shape. That matters beyond row counts — `analytics/
  aggregate.py` derives a phase's dual shape from the most common line count, so
  the elastic `JV_FORMATS` shapes were one growth step from inverting it (in
  `showcase_pod` they already had), and any join of `line_players` → `lines` →
  `duals` merged JV appearances into varsity player and program totals while
  `jhsaa_standings.csv` stayed varsity-only. Fixed with `AND COALESCE(level,'v')
  = 'v'` — **COALESCE, because a pre-JV archive reads back NULL and those are all
  varsity** — plus a `level` column on the exported row so the guarantee is
  assertable rather than implied. ‼️ "Carries no lines" is NOT a substitute for
  the column: that is also what a varsity dual whose lines failed to record looks
  like. ‼️ AND EVERY EXPORT TEST INJECTS A SEASON (`build_jhsaa(season=...)`),
  where JV lives in `season["jv"]` and cannot reach a team's schedule — so the
  whole suite stayed green while the ARCHIVE path, the only one a real export
  uses, was broken. When a builder takes an injectable input, the injected path
  and the database path are two different code paths. See
  `docs/AAR-jv-duals-leaked-into-the-research-export.md`.
- **`talent` on `generate_prospect` is the CEILING**, current is maturity-derived, so the
  `_TALENT` bands look absurdly high next to the college ones. Don't "fix" them down.
- **‼️ SMALLER CLASSIFICATIONS ARE THINNER, NOT CAPPED (owner rule 2027-08).** Tennis is
  not a sport where the big school simply has better players — good players turn up
  everywhere, and enrollment buys DEPTH. So `_TALENT` varies the MEAN while the SPREAD
  WIDENS as the mean falls: 7A/6A are near-indistinguishable at the top, the real steps
  come below, and every classification can still produce an elite number one. Do NOT
  "tidy" it back into an even ladder with shrinking spreads — that was the old shape and
  it got the sport backwards in a way only a position-by-position measurement shows: the
  #1s were 12.4 apart and the #9s only 8.3, so the TOP fell faster than the depth, and a
  3A-1A program could never produce a 60 at all. Now: top-end gap 4.5, depth gap 8.3, and
  the #1→#9 drop RISES as schools shrink. Real high-school tennis routinely puts the
  smallest classification in a state top ten (Oregon 2026 boys: Oregon Episcopal No. 9,
  four of the top eight 5A). Pinned by `tests/test_jhsaa_talent_shape.py`.
- **‼️ HOME COURT — a small one-time lift for the host (owner rule 2026-08,
  `jhsaa.home_court`).** `HOME_COURT` (1.0-4.0 on the 20-80 grade scale) is rolled
  ONCE PER DUAL off that dual's own seed and applied to every player the home side
  dresses — "a one-time boost to the home team, not exceeding n but it can roll
  anywhere from 1 to n". Per DUAL, not per player: a home court is a property of the
  afternoon. Measured on real rosters: home win rate **49.8% → 56.8%** overall,
  **57.6%** between evenly-matched teams, ~10% of duals flipped. `HOME_COURT` is the
  only knob; re-measure with a sweep before moving it.
  - **‼️ NOT EVERY DUAL HAS A HOST.** `NEUTRAL_PHASES` (the two showcases, `state`,
    `toc`) roll 0.0 — a multi-team weekend at one venue and a central-site
    championship have no home team, and handing one side a lift because the archive
    stores it first would invent an advantage nobody has, worst of all in the rounds
    that decide the association's titles. Everything else IS hosted, the road to
    State included (the association's own rules say the Specials' winner hosts and
    the Challengers' holder hosts).
  - **The lift lands on a COPY** (`_lifted`), never the Prospect — `build_roster`
    caches Prospects globally and shares them across saves. A zero lift returns the
    player untouched, so the away side and every neutral dual take exactly the path
    they took before this existed.
  - **‼️ CLAMP WITH `clamp_grade` (`GRADE_CEIL` 100), NEVER `min(80.0, …)`.** From
    `career_era()` on, JHSAA ceilings are drawn on the association's OWN free scale
    rather than under the college normalisation reference of 80, so a hard 80 does
    not cap the lift — it DELETES ability: a career-era player at 88 came out at 80,
    and playing at home made them eight points worse. A lift that can reverse the
    advantage it exists to give shows up only as the occasional strange home loss.
    Applies to any per-match lift here, `_doubles_lift` included.
- **‼️ PROGRAM TALENT TIERS (owner rule 2026-09, `jhsaa.band_tiers` /
  `data/jhsaa/talent_bands.json`, `docs/AAR-jhsaa-program-talent-tiers.md`).** From
  `jhsaa.band_era()` on, a cohort's ceilings are drawn around its PROGRAM'S TIER on one
  association-wide scale — the CLASSIFICATION sets roster size and NOTHING about ability
  (a 9A can be abysmal, a 1A a dynasty; schools play up and down all the time, so talent
  cannot key on the class). `_TALENT` is the pre-era path only. Three layers: class =
  structural depth, tier = where this school sits (durable, per program, persists across
  seasons), cohort roll = ±`BAND_COHORT_JITTER` per freshman class (a `wide` tier
  re-rolls across its whole range). ‼️ Tier ranges are in TEAM terms (top-11 mean
  current OVR) and `_band_ceiling_centre` inverts a MEASURED line to the ceiling
  centre — re-measure before retuning `BAND_PLAYER_SPREAD` or the career model. The
  tier table AND the per-program assignment are DATA, edited on `/jhsaa/programs` (the
  explorer's action bar / side panel) and `/jhsaa/programs/tiers` (the tier-table form);
  never hardcode a school's tier and never add a tier in code — `DEFAULT_TIERS` is the
  missing-file fallback.
  `overrides.jhsaa_band_version()` sits beside the archetype fingerprint in every cache
  key; resolve the tier ONCE per build (`_program_mod` → `mod["band"]`, a `band_plan`),
  never per seat. `scripts/roll_talent_bands.py` writes rolled defaults for unassigned
  schools. ‼️ **Keyed on `School.ident`, NEVER the display name** (seed file, override
  table, roll — `band_ident` resolves either): 683 programs carry a `source`, and a
  rename keyed on the name lost the assignment and re-rolled. ‼️ **AN EDIT BINDS FROM
  THE NEXT COHORT** (`set_program_band` / `set_band_tiers` / `bulk_edit_band_seed`):
  rosters regenerate from seed, so a change applied to every cohort redraws the
  sophomores through seniors already rostered. Every edit is a HISTORY with a cutover at
  `_next_cohort_year()` (per-program `[{tier, from}]` in the override row, tier-table
  snapshots in `jhsaa_band_tiers`); the seed file holds only the newest answer. Never
  write `ov.set_jhsaa_band` with a bare key from app code. `jhsaa_band_era` is in
  `ERA_SETTINGS` and `reset_eras` collapses the histories — a `from` year is the old
  world's calendar. The page shows tier LABELS only: ranges are the rating calibration.
  - **‼️ THE TALENT PIN (owner rule 2026-09, `world_jhsaa_talent`,
    `jhsaa.pinned_talents` / `record_talents` / `backfill_talent_pins`,
    `docs/AAR-jhsaa-talent-pin.md`) — A PLAYER ALREADY ARCHIVED ON A ROSTER IS
    NEVER REGENERATED FROM TODAY'S TIER.** A JHSAA player is a recipe (tier +
    archetype + salt + seat rng) re-run on every build, and every input of that
    recipe can move for an ENROLLED cohort: the owner's seed file was reverted by a
    code update and ~94% of programs re-tiered between 2088 and 2089 — same pid,
    same name, a different ceiling, seniors included, and nothing raised. The
    editor's cutover rows only cover the edit they belong to. So `run_jhsaa` now
    records the `talent` each rostered seat was generated with (first value wins),
    `_gen_seat` runs the recipe unchanged (rng stream identical) and replaces its
    answer with the pin, and a save from before the pin backfills its newest
    archived season once. **Tier, table, file and roll changes reach NEW ENTRANTS
    ONLY.** One indexed read per program per build, memoised — never per seat.
    ‼️ A whole-roster, same-name, constant-per-cohort rating shift is a REGENERATION,
    never development (`career_ability` only adds); diagnose by joining two exports
    on pid and looking at `ceiling_grade` before touching the development model.
    The row's `talent` is the moddable per-player ceiling; `tier` is audit only.
    ‼️ **THE CREATION DRAW IS PINNED, THE ENVIRONMENT IS NOT (owner rule 2026-09).**
    The pin also records `kind` (the archetype the seat was drawn under — the
    blue-blood redraw is a dice draw inside `_ceiling`, so today's tag would reshape
    every enrolled player) and `start` (the feeder head start). A pinned seat draws
    under its creation archetype; `coach_factor` reads the archetype of the DAY,
    because coaching/neglect are the development environment and must reach enrolled
    players season to season (never lowering anyone). Untag a blue blood → enrolled
    players byte-identical, next class untagged. No ability floor, no incremental
    engine (owner: a future formula change is a future decision).
    ‼️ **POT IS AN ESTIMATE (owner rule 2026-09, `jhsaa.pot_display`).** The hidden
    ceiling is fixed and pinned; a page shows the staff's read of it — one misread
    per player, drawn ONCE on the pid (never re-rolled), shrunk by
    `POT_PRIOR / (POT_PRIOR + knowledge)` where knowledge is the exposure odometer's
    realisation over seasons already played (time + participation; never results,
    opponents or flight). Display only: engine, career model and hand-off read the
    true ceiling. Columns read "Pot est."; the export has `potential_grade` (estimate)
    AND `ceiling_grade` (fixed) — analyse the latter. `POT_ESTIMATE_ENABLED` kills it.
  - **‼️ THE NON-DISTRICT DRAW NO LONGER MATCHES ON STRENGTH** (`_nondistrict_pairs`:
    geography + availability; the ±1 class gate was removed in 2097). It used to add `|strength gap|`,
    which scheduled the association's inequality straight back out (2080: early
    non-district strength correlation .84, median gap 2.3 OVR; a 50-55 team was .312 in
    9A and .747 in 1A). Do not put it back. District, rivalries, the challenge and the
    showcase keep their own structure.
  Pinned by `tests/test_jhsaa_talent_bands.py`; the class-ladder tests
  (`test_jhsaa_talent_shape.py`) pin the PRE-era path via `legacy_talent_draw`.
- **‼️ PROGRAM ARCHETYPES are a SCHOOL-level modifier on top of that (owner rule 2027-08,
  `jhsaa.ARCHETYPES`).** Durable program conditions — facilities, feeder networks,
  community participation, coaching tradition, reputation — NOT current strength, and
  NEVER derived from classification or public/private (those may inform who gets seeded
  onto the list; the property belongs to the school). Stored in an EDITABLE override
  table (`overrides.set_jhsaa_archetype`, `/editor/jhsaa-archetype`), never branched on a
  school name in generation code.
  - **blue_blood** generates better and CLUSTERS (`BLUE_BLOOD_REDRAW` keeps the better of
    two draws per seat, which lifts the middle of a lineup far more than a flat mean
    shift). It shows on day one — ninth-graders in the low 30s where an ordinary
    program's are mid-20s — and it beats a development program ON BALANCE. That is what
    makes it a blue blood.
  - **‼️ `development` and `doubles` are RETIRED (owner, 2026-08): they DISTORTED THE
    FIELD and the owner stopped using them.** Both are out of `EDITABLE_ARCHETYPES`, so
    nothing can be newly tagged with either, and the seed file ships with no program
    carrying one — but **their rows stay in `ARCHETYPES`**, because `_program_mod` reads
    that table by name and a save still holding one as a per-save override must keep
    generating the roster it has rather than silently reverting to untagged. Do not
    delete the rows and do not re-offer them in the editor.
  - **coaching** is `development`'s REPLACEMENT and is defined by what it does NOT do
    (owner: "it doesn't expand a player's skillset, just makes them potentially more
    likely to reach" their ceiling). `mean`, `spread` and `pot` are ALL untouched — a
    well-coached program draws the same players, the same ceilings and the same variance
    as an untagged one; only the RATE a player closes on the ceiling they already had
    moves. It is the exact MIRROR of `neglect` — the same `mature` governor, one sign
    over. ‼️ **The band is WIDE and deliberately NOT neglect's mirror** (owner rule
    2026-08): `COACHING_MATURE` +0.004..+0.060, drawn per school by
    `coaching_quality()`. A first version mirrored `NEGLECT_MATURE` exactly on a
    symmetry argument and that was the wrong shape — a narrow band makes every tagged
    program develop at nearly the same rate, so tagging twenty produces twenty copies
    of one trajectory. The tag is meant to be worth applying BROADLY ("a very small set
    of dev gains to very large and obviously lots of in-between"), which needs the
    SPREAD, not the mean. Neglect keeps its narrow band because dampening has a hard
    floor accelerating does not (past `DEV_MIN_STEP` it would REVERSE development).
    ‼️ **‼️ IT MUST BE WIRED INTO BOTH DEVELOPMENT MODELS, AND THE CAREER ONE IS THE
    LIVE ONE.** `mature` is a share of a FIXED ceiling surfaced by a grade — a concept
    the CAREER model (`career_era()`, which every cohort in a fresh save is built on)
    does not have: there `_gen_seat` passes `maturity_range=(1.0, 1.0)` and
    `_apply_career` overwrites current ability from `career_ability`, which read no
    `mod` at all. So `coaching` AND `neglect` were both **completely inert for every
    player in a real save** while measuring perfectly on the legacy path — the trap is
    that a naive measurement takes seniors at `entry = year - 3` and freshmen at
    `entry = year`, which can straddle the era gate and read the OLD model for the
    grade the effect is largest in. `coach_factor()` translates the per-school draw
    into a multiplier on YEARLY CAPACITY (what `exposure` already scales), passed down
    `_apply_career` → `career_ability`.
    It multiplies the run UP TO the peak only — the overflow a year earns past it is
    the UNCOACHED amount — which keeps the bulk of the effect on the curve rather than
    past the end of it (tagged programs' displayed CEILINGS drifted +1.12 OVR, 113 of
    300 seniors raised, before that; +0.35 after). ‼️ **But a little ceiling drift is
    EXPLICITLY FINE (owner, 2026-08: "I'm fine with it improving them a bit, that's
    not a problem, it's trivial") — do NOT spend design effort defending zero drift.**
    The rule that matters is the one the owner stated about the DRAW: coaching does not
    touch `mean`, `spread` or `pot`, so it never changes the player who walks in. A
    residual from reaching peak sooner and spending longer in the overflow regime is a
    consequence of the existing career model, not a second talent lever.
    ‼️ **The two eras need DIFFERENT translation constants and the drag needs its own**
    (`CAREER_COACH_K` 20, `CAREER_NEGLECT_K` 15): the career model damps this lever
    far harder than the legacy one, and the two authored bands were written against
    the legacy floor rule rather than against each other — run through one multiplier
    the harshest neglect took a senior -8.3 OVR against the strongest coaching's +6.5.
    Measured, career era, 50 programs: coaching seniors **+2.6 mean (+0.0..+9.7)**,
    neglect **-2.1 (-5.7..0.0)**, freshmen **identical to two decimals** in all three
    (career starts are grade-free), ceilings +0.3 on a ~69 mean.
  - **turnout** is the third distinct thing an archetype can move — `blue_blood`
    changes the DRAW, `coaching`/`neglect` the RATE, this the COUNT. Same players,
    just MORE of them: `mean`/`spread`/`pot`/`mature` all untouched, and
    `turnout_extra()` (**+4..+12**, drawn per school) is added to the classification's
    roster target BEFORE `_freshman_class_size` rolls, so it widens the cohort draw as
    well as shifting it. It exists for the small classifications — "some schools even
    at the small school level have big school sized squads (not necessarily all
    talented but depth helps)" — a tagged 1A bands at 14-16 + up to 12 and can carry a
    9A-sized squad while still generating 1A players. Measured: mean player OVR
    **unchanged** (38.6 → 38.4), squads roughly **+45% deeper**; the only strength
    effect is order statistics (more draws from one distribution → a slightly better
    best player and a much deeper bench), which is what depth IS.
  - **feeder** (owner rule 2026-09) moves the START — the fifth lever after draw,
    rate and count. Same players, same ceilings, same yearly capacities; a
    freshman just walks in further along (`feeder_start()`, a per-school draw from
    `FEEDER_START` applied to the career model's starting ability, clamped at the
    peak). `FEEDER_FADE` gives half of it back across the four years so it reads as
    an arrival tag, not a strength tag — measured: freshmen +4.8, seniors +2.3,
    ceilings +0.2 (coaching's display residual). ‼️ ERA-GATED (`feeder_era()`, the
    `dev_era` idiom): players are rebuilt from seed, so an ungated head start
    rewrites every archived freshman the moment a program is tagged. Career model
    only — the legacy `_dev_maturity` path is untouched.
  - **doubles_culture** (owner rule 2026-09) is what the retired `doubles` should have
    been: ARRANGER-ONLY. No draw, no ceiling, no per-match lift, nothing the match
    engine sees — `_program_mod` reads nothing off its row. `doubles_culture()` (1.0
    untagged, a per-school draw from `DOUBLES_CULTURE` when tagged) rides
    `TeamSeason.culture`, resolved once per team like `sibling_ids`, and shortens
    two things: `partner_chemistry`'s RAMP (`PARTNER_PRIOR / culture`) and the
    lines a pair needs to lock as an `_established_units` unit (never under two).
    ‼️ IT NEVER SCALES THE BONUS ITSELF — `PARTNER_CHEMISTRY` stays a tiebreak, so
    the postseason search still cannot override a real ability difference, and
    `doubles_rating`'s synergy term is engine code that must not be touched from
    here. Roster byte-identical with or without the tag (pinned).
  - **upstart** is a TEMPORARY multi-year run (~10 live statewide, 15–30% over the
    program's OWN baseline, so an upstart 1A is a strong 1A), rolled per world from the
    salt and expiring by itself — deliberately NOT storable, since a stored tag would make
    it permanent. ⚠️ The draw runs over the WHOLE pool and skips tagged schools AT
    APPLICATION: filtering the pool made the table non-local, so tagging one school
    changed which OTHERS drew an upstart.
  A blue-blood small school SHOULD beat an average big one — that is the talent model's
  thesis, not a bug. What must survive is the class ladder INSIDE each tag.
  Pinned by `tests/test_jhsaa_archetypes.py`.
- **‼️ NAMED COACHING STAFFS (owner spec 2026-09, `app/jhsaa_coaches.py`,
  `docs/AAR-jhsaa-named-coaches.md`).** Every program has a head plus 1-3
  assistants by roster size (one carries the JV-head LABEL — a designation only);
  seats key on `School.ident` + gender, never name or class. The coach lens,
  doubles culture and pairing philosophy now READ THE STAFF (`district_teams(staff=)`)
  instead of the school draws. ‼️ EVERY coach's grades and philosophies ROLL AT RANDOM,
  inaugural staffs included (owner rule 2026-09) — an earlier build solved the first
  head to reproduce the old draws and was withdrawn (every head read Adaptability 50).
  No owner input after an update: `ensure_staff` seats every program on the next rung,
  and a player who graduated before coaches existed is indexed as an alumnus from their
  player page. A `doubles_culture` TAG stays a floor under the staff's doubles instinct.
  ‼️ ONE converter, `world.jhsaa_staff_for_season`, for the rung AND the recruit
  hand-off (the `prior` rule — two resolutions fork the memoised season); an
  archived season reads the effects stored on its history rows. Ratings are
  IMPRINTED at creation and never develop; only the owner's editor changes one.
  ‼️ **THE ROLL IS A BAND, THEN AN OVERALL, THEN WIDE WINDOWS (owner spec 2026-09,
  `roll_coach`)** — seven overlapping bands Bad 20-32 … Elite 78-90, an integer
  overall inside it, an identity whose floors guarantee one 50+ grade, and every
  attribute rolled −20/+30 around the overall. Elite breaks 80 (to 90) and the page
  shows the real number. Never re-centre it or narrow it back to ~50. **Tactics**
  (scales the style-matchup edge) and **Singles** (singles flights only) are blended
  match effects beside Changeover — fast engine only, like it.
  ‼️ **THE COACH PAGES LIVE ON THE PROGRAMS SUBMENU (owner rule 2026-09)** —
  Programs · Talent Tiers · Coaches · Carousel; a coach's own page IS the editor
  (`#edit`) and each program page has a **Staff** tab. Every coach surface calls
  `jc.ensure_seated` first: staffs were only seated by the season rung, so a save
  opened after the update showed no coaches anywhere until a season was played.
  Former players are hired off the `jhsaa_alumni` index (or `world_graduates`),
  their grades rolled independently of playing ability. Nothing moves on its own.
  **STAGE B (built):** development (+ a JV-whisperer's depth lean), feeder ties
  (head start off the PREVIOUS season's staff) and retention (culture = a fold of
  Program builder over history) act on ROSTERS and read ONLY archived history
  (`jhsaa.staff_history`) — a Stage A history row reads NEUTRAL, which is the era
  gate (no setting). Clutch (a poor big-match head sometimes runs the frozen
  ladder instead of the best legal arrangement), participation temperament
  (rotation/rest multipliers; "steady" is ×1.0) and mentorship pairing act in
  season; a mentorship head's freshmen/sophomores who dressed bank up to +8% of that
  year's growth (`MENTOR_K`, history-only like development). ‼️ **CHANGEOVER IS THE ONE COACH EFFECT THAT CHANGES HOW A MATCH PLAYS**
  — the single, bounded exception to "nothing in the coach layer changes how
  anybody plays": both heads roll at SET BREAKS only (max two a best-of-3),
  the net is an offset on the next set's gap, replaced not stacked, on its OWN
  rng stream (`engine.fast.changeover_offset`); set 1 never moves and
  `co_k`=0 is byte-identical. Measured: random pairings move favourite rates
  ≤0.1 pt; best-vs-worst coach ≈ +1-2 pts in a close match. Every dial is one
  constant in `jhsaa_coaches` (0 = off). The carousel is a BUTTON with veto
  (`/jhsaa/coaches/carousel`), never a rung, never holds the advance.
  ‼️ **THE CAROUSEL IS A STATEWIDE MARKET (owner rule 2026-09)** — never gate a
  move on area ("your insistence on regionality is overwrought"); same area is a
  2-point tiebreak. Vacancies fill best-job-first and CASCADE; sitting heads are
  hired away by more prestigious programs; head experience (`head_record`, a
  record-sized edge — wins blended with the coefficient, since wins are not all
  equal) outranks an assistant's; a NEW coach only when nobody applied.
  ‼️ NO TENURE GATE on applying: a two-season minimum closed the whole market
  on a save seated one season earlier, and every opening became a new coach.
  ‼️ **THE MARKET IS READ ONCE PER GENDER AND A CYCLE IS ONE GENDER (owner report
  2026-10: "it's doing a statewide search every single time I click it").**
  `propose_cycle(genders=)` runs the gender on screen (a pending proposal for the
  other keeps its lines and vetoes; Commit takes both); `_head_history` is the ONE
  history read (runs, `_head_run`, legacy, recent all derive from it); alumni are
  grouped once; movers/laterals are `_Ranked` on seat prestige and bisected per
  job; the fill loop touches no table; `market_outlook(gender=)` is memoised on
  `_coach_stamp`. It was one alumni query per vacancy, `_head_run` per head,
  `jhsaa.archetype()` (a fingerprint connect) per program and both genders per
  click — 6.5 s → 0.9 s on a ten-season fixture, and it scaled with the save's
  age. Never put a read inside the vacancy loop; the cascade advances on the SAME
  snapshot. See the 2026-10 addendum of `docs/AAR-jhsaa-named-coaches.md`.
  ‼️ **TURNOVER PRESSURE + THE PROMOTION SIGNAL (owner rule 2026-10,
  `jhsaa_coaches.CHURN_TIER_BAND` / `program_churn` / `ASST_CHURN` /
  `_promotion_signal` / `_mobility` / `_weak_head_firings`).** Retirements and
  the own-norm firing alone turned over ~4% of head seats a year, so a good
  assistant sat buried for a career. Now every head seat carries an ANNUAL
  "leaves" chance drawn ONCE per program inside its TALENT TIER's band (dynasty
  1-2% … abysmal 18-40%; re-rolled only when the tier changes) × the archetype
  (neglect 1.6, blue_blood/coaching 0.6); assistants churn flat at `ASST_CHURN`.
  **No reason is ever stored or shown — the line IS the transaction** (owner:
  "that counterfactual is better left to my imagination"). A leaver is on the
  market the SAME cycle for every seat but their own (`leavers`/`left_from`,
  never `taken` — held in `taken` every opening fell to a brand-new coach).
  Measured on a fresh full-size world at ×1: head seats ~12.6%/yr, assistants
  moving or leaving ~21%, assistants landing head jobs ~5% (owner target 5-8%;
  the dial covers it). `churn_config()` is the kill switch + intensity dial, set
  on the carousel page; off, the cycle is byte-identical. Also: a sitting head's
  interview for a head job adds this season's State finish, a recent COY, a
  top-quarter class record and a step UP in enrollment; tenure 10+ and age 60+
  (never 50) HALVE willingness to move, never block it; the top quarter of
  assistants by rating carry `HEAD_READY_EDGE` into a head interview; and a
  weak head (under the class's median) on a bottom-quarter program goes when a
  materially better area assistant is on the market — never into a void.
  `market_outlook` is the page's read-only panel (open head jobs, likely
  openings, promotion candidates, head-ready assistants). ‼️ A COACHING COHORT
  IS THE CHAMPIONSHIP `group`, never the enrollment class (`jhsaa_coaches.
  cohort`, `COHORT_OF`: Group 1→8A, Group 2→5A, Group 3→2A, 10B→7A, 11B→4A) —
  a 3A academy playing up in 7A is judged against the heads it faces, and
  `_recent_pct` reads the history row's `grp`. ‼️ A season row is keyed on the
  ARCHIVED name: `_promotion_signal` resolves it through `former_names()`.
  ‼️ A VETOED DEPARTURE KEEPS THE COACH, not just the seat: a leaver's hire
  elsewhere carries `from_ident`/`from_slot` and `commit_cycle` skips every fill
  of a coach whose departure line is vetoed (`staying`). `tests/test_jhsaa_
  coach_churn.py`, `tests/test_jhsaa_carousel_weak_head.py`.
  ‼️ **COACH OF THE YEAR (owner spec 2026-09, `app/jhsaa_coy.py`)** — District
  (per league) and State (per class), by gender, head coaches only, owner's
  weights (District 45 overperformance / 40 achievement / 10 improvement / 5
  quality; State 30 season / 30 postseason / 30 overperformance / 10
  improvement). Expectations are PRESEASON (`jhsaa_preseason`, stored by the
  rung) through a logistic fitted on the season; z uses √Σp(1−p), capped ±2.5.
  Selected once after the commit into `jhsaa_coach_award`, never on read; a
  season archived before it is awarded once from the Honors page (background).
  A State run never decides the District award. District COY carries a four-season RECENCY penalty for wins IN THE SAME DISTRICT (`repeat_penalty`: min(10, 5·W−1 + 4·W−2 + 2·W−3 + 1·W−4)) so first-time winners are favoured and history clears; State has no such term. ‼️ The UI shows NAMES AND RANK ONLY — never a score, component, weight or record (owner rule). The coach page lists awards ABOVE Transactions. The research export carries five coach files (`research_tables`: coaches, seasons, events, awards WITH scores, records) — the UI rule governs pages, not the owner's analysis copy.
  ‼️ **The program page shows OVR, age, first season and the head's record —
  never ratings** (those live on the coach page; the Staff tab keeps them
  collapsed).
- **‼️ THE ATTRIBUTE-LEVEL DEVELOPMENT MODEL — DEVELOPMENTAL STOCK + COACHING
  PORTFOLIOS (owner spec 2026-10, `app/jhsaa_develop.py`, cohort-gated on
  `jhsaa.stock_era()`; `docs/AAR-jhsaa-attribute-development-stock.md` has the
  maths).** From the era a player is NATURAL TARGETS (the old scalar ceilings) +
  TRAINABLE CEILINGS per attribute (`p.potential` now) + a finite STOCK that both
  natural and coached growth spend from + stable work ethic / coachability / per-coach
  FIT. Each archived season EVERY coach on that season's staff (head and each
  assistant, `jhsaa.staff_coaches_history`) teaches the categories of their
  portfolio (`jhsaa_coaches.teaching_portfolio`); offers land on attributes under
  caps, per-season rates, the stock and an OVR budget; the head's BOND
  (`jhsaa_coaches.head_bond`, prior seasons only, 0.85–1.15) scales them. OVR and
  the engine drivers DERIVE from the attributes after; there is NO match buff.
  ‼️ **The blended staff `dev` multiplier is RETIRED for stock-era cohorts** (owner
  decision) — coaching reaches them only through what it teaches; pre-era cohorts
  keep it and `DEV_K` is untouched. ‼️ **POT on a card is a BLEND** of natural and
  trainable (owner decision: "oh interesting, he's got a ceiling"), the misread on
  top; the export carries both plus `ceiling_grade` = trainable. ‼️ The profile is
  PINNED (`world_jhsaa_talent.stock`) at first archive — a constant retune reaches
  new entrants only. ‼️ `flexibility` is NOT coached: nothing in the engine reads
  it, and a coached point there would be a display number (pinned by
  `test_every_coached_attribute_reaches_the_engine`). Every constant is a first-pass
  candidate; `scripts/jhsaa_stock_replay.py` is the matched-player harness.
  ‼️ **EVERYTHING THE MODEL PRODUCES IS IN THE RESEARCH EXPORT (owner rule 2026-10)**
  — the owner evaluates it from the bundle, not the pages: `players.csv` carries the
  whole latent contract (ethic, rho, both ceilings, both budgets and their remainders,
  `train_*`/`coach_*` per category), `jhsaa_development_ledger.csv` every offer term
  (slot, d, intensity, fit, p_took, overlap, bond, played, what was left after),
  `jhsaa_development_profiles.csv` the three 51-attribute vectors + caps per player,
  `jhsaa_coaches.csv` each coach's portfolio and per-category teaching quality,
  `jhsaa_coach_seasons.csv` the head's bond. A new quantity in the model is not done
  until it has a column; the manifest sentence names each.
  `tests/test_jhsaa_stock.py`. The superseded additive staff dividend (first
  addendum) is NOT built — no OVR-80 gate, no flat dividend.
- **‼️ SELECTION RUNS THROUGH A COACH EVALUATION LAYER — `_order` IS A JUDGMENT, NOT A
  TALENT RANKING (owner rule 2026-09, `jhsaa.coach_eval`, `docs/AAR-jhsaa-coach-evaluation-layer.md`).**
  `RAW ABILITY → COACH EVALUATION → LINEUP SELECTION → MATCH ENGINE (raw ability)`. The
  engine is the only thing entitled to read `current_overall()` as truth; a coach does
  not see it perfectly and does not select on it alone. **Nothing in the layer changes
  how anybody PLAYS** — that separation is what buys realistic lineup MISTAKES without
  corrupting a rating, and it is what makes coaching a mechanic rather than a cosmetic
  attribute. Four inputs: **ability lens** (OVR + a per-coach, per-player misread,
  drawn once per SEASON and stable within it — per-dual it is a flickering lineup, not
  an opinion), **recent form** (the `LADDER_SWING` term, coach-weighted), **varsity
  proof** (`PriorSeason` — last season's appearances / postseason starts / individual
  draw / award / consecutive years, in three tiers worth 3 · 5.5 · 8 OVR), and
  **experience** (`PROOF_GRADE` by class year; a ninth-grader scores zero by
  construction, so a wrong pid lookup is worth nothing). **ONE coach-quality draw
  (`coach_lens`, seeded on the school alone, durable) drives all three weights** — the
  failure modes are the same failure, a coach who cannot read a roster leans on
  seniority and last week's results instead. Proof decays toward `PROOF_FLOOR` (0.35),
  **never to zero** (the `program_level_floor` idiom).
  - **‼️ IT IS A DISPLACEMENT THRESHOLD, NOT A RESERVED SEAT, and every coach in the
    association evaluates** — so no program is advantaged and no balancing was needed.
    Because it is an ORDERING, a genuinely better newcomer is never held back: he
    enters at his own rank and everyone below shifts down exactly one seat. What stops
    happening is a proven No. 5 falling to No. 15 because four newcomers are 1-3 points
    better. Sized against MEASURED displacement on the owner's 2072→2075 saves: ~6,500
    returning varsity regulars a year, **~3.7% (≈240, three quarters juniors/seniors)
    lost their place, and the MEDIAN one was 3 OVR short of his team's 11th man** (p25
    2, p75 6, p90 9), with a newcomer above him in 98% of cases. Recovery by bonus
    size: +3 → 53%, +6 → 81%, +8 → 90%. Do not re-tune these by feel — re-measure.
  - **‼️ THE MISREAD SHRINKS WITH EVIDENCE (`READ_PRIOR`) AND THAT IS AN ANTI-RATCHET
    GUARD.** A persistent negative misread would bury a player exactly the way the
    win-COUNT ladder did (next bullet): ranked low → never dressed → nothing corrects
    the coach.
  - **‼️ ROLE FIT IS DELIBERATELY NOT IN THE ORDERING**, though it belongs to the layer
    conceptually. Three existing rules forbid it: the 3S/4D allocation is FIXED (a
    coach chooses pairings, never who plays singles); the Order of Ability is an
    ANTI-STACKING instrument; and `jhsaa_individuals.entry_sheet` reads `_order`, so a
    doubles specialist would be entered at No. 1 SINGLES. Role value lives in the
    ARRANGERS (`doubles_rating` / `partner_chemistry` / `_established_units` /
    `_sibling_units`). CROSS-SEASON pair continuity is the real gap there and is its
    own change (it needs `pair_counts` seeded from last season, reversing that field's
    "season-scoped by construction" note). **LEADERSHIP/captaincy** likewise: a captain
    is SELECTED through this layer and should be worth a small team-level composure
    effect, never an OVR boost — an engine change, not built.
  - **The store is `world_jhsaa_standing`** — one row per program per season, only for
    players carrying proof. The ONLY per-player thing the JHSAA persists, because
    `world_jhsaa_dual.lines` archives NAMES not pids and folding ~10k duals per roster
    is the query storm. **ONE indexed read per gender per season**, resolved at the top
    of `run_jhsaa` and threaded down through `district_teams`; flattened to
    `{pid: PriorSeason}` so a transfer carries the record he earned. It KEYS the
    `run_season` memo (`_prior_fingerprint`, blake2s — without it a save serves its
    first year's no-memory season forever). A caller with no archive gets the
    pre-layer ladder to the bit, and that is pinned.
  - **‼️ "A high-OVR player who never gets in the lineup" IS AN INJURY, NOT SELECTION.**
    Measured on the owner's 2075 save: of ~7,900 top-nine-by-OVR seats, exactly SEVEN
    dressed for under a quarter of their team's duals, and all seven are season-ending
    injuries (a contiguous early block, then nothing); association-wide 152 of 13,005
    boys (1.2%) match, against ~0.9% predicted from `injuries.BASE_RATE`. Check
    `world_jhsaa_injury` before reading the selection code. This was hard to see
    because `jhsaa.py`'s JV-section comment still said the association has no
    injuries — stale since 2026-08, now corrected. **A stale comment in a
    load-bearing explanation costs a diagnosis.**
- **‼️ THE LINEUP LADDER IS SEEDED ON ABILITY AND MOVED BY RESULTS** (`jhsaa.
  coach_eval` / `_order`) — never ranked on a win COUNT. It sorted `(-wins, -pct, -ovr,
  -str)` for a release, which is a ratchet, not a ladder: a win total measures
  OPPORTUNITY, so dressing earns wins, wins earn the next start, and a player who dropped
  his opening duals — or who was tenth in week one — could never climb back past
  team-mates whose only edge was having been picked first. Ability sat third and was
  unreachable. It also ranked 5-15 above 4-0, and doubles credits BOTH partners, so a
  rotation player banked wins faster than a number one drawing the toughest opponent.
  Measured: a top-four player finished outside the nine on **55 of 400 rosters**, 21 under
  seven matches all year (the report was a 51-OVR senior on six matches beside a 28-OVR
  team-mate on twenty-seven). Now (inside `coach_eval`) `ovr + LADDER_SWING × (pct − ½) × n/(n + LADDER_PRIOR)`
  — a perfect record is worth ±7 OVR weighted by evidence, so **a player who has not
  played sits at his SEED, not at the bottom**, and a 1-2 opening week cannot outrank a
  season. The bench ROTATION (`_ROTATE_ONE`/`_ROTATE_TWO`) is the variation the owner
  asked for and was never the bug — it must move the ninth seat around the BEST nine.
  Pinned by `tests/test_jhsaa_lineup.py`.
- **‼️ THE POSTSEASON PLAYS THE ORDER OF ABILITY (owner rule 2027-08, NFHS
  anti-stacking).** Before a program's first postseason dual the ladder is FROZEN as
  its Order of Ability (`TeamSeason.order_of_ability`) and binds all postseason —
  never re-sort it between rounds; a live re-rank mid-bracket is the violation the
  rule exists to stop. The 1S/4D card then must have S1+D1 consume ranks #1-#3 (no
  top-three player at D2-D4) and D2-D4 ordered on combined ladder rank as a BOUNDARY
  (`PAIR_SUM_TOL` 2): within it, real `doubles_rating` decides — the coach picks which
  of the top three plays singles and pairs #4-#9 for chemistry (`_arrange_state`, in
  SLOT order so `_squad`/`_slot_players` keep one indexing rule). The rank sum is not
  a sort key and `doubles_rating` is not the boundary — both halves are load-bearing.
  The REGULAR season stays league policy (live ladder + rotation, no freeze), and it
  is VARIED by design: each program has a durable lineup PHILOSOPHY
  (`_doubles_forward`, hashed off the school key) — roughly half play the classic
  singles-first card, half the owner's doubles-forward permutation (S1=#1, D1 = two
  of #2-#4, S2 the third, D2 = any two of #5-#9, rest at S3-S5 in order) via
  `_arrange_regular`, with a 0.15 per-dual flip. Do not "simplify" the league back to
  one shape. Pinned by `tests/test_jhsaa_lineup.py`; see
  `docs/AAR-jhsaa-order-of-ability.md`.
- **‼️ DEVELOPMENT IS PER-PLAYER TRAJECTORIES, ERA-GATED (owner rule 2026-08,
  `jhsaa._dev_maturity` / `jhsaa.dev_era()`).** New-era cohorts (entry ≥ the era —
  the `name_era()` idiom exactly: self-configured from the newest archive,
  persisted as `worldconfig` `jhsaa_dev_era`, memoised, cleared by
  `reset_schools()`) roll a whole four-year maturity path at entry on their OWN
  rng stream (`jhsaa-dev`): wide overlapping arrival (`DEV_READY_RATE` 0.24 of
  freshmen arrive ready to play — ordinary, distinct from the 1-in-100 PRODIGY),
  wide finish, a curve SHAPE (steady/early/late/spike so players PASS each other
  between seasons), and a `DEV_MIN_STEP` floor so every kid on a roster visibly
  improves every year. Pre-era cohorts keep the legacy `_MATURITY` lockstep bands
  byte-for-byte — that gate protects every archived season's ladders and player
  cards; do not remove it. **‼️ The bands are DELIBERATELY NOT MEAN-PRESERVING**
  (owner, a real HS coach, rejected a mean-preserving draft as too conservative:
  four playable years beat preserving the association's level) — freshmen ~0.57
  of ceiling, seniors ~0.85; don't "correct" them back to the legacy means. The
  HM runaway guard `HM_MAX_MULT` was raised 2.5→3.5 because deeper fields now
  legitimately clear the merit threshold in bigger numbers — if HM sizes ever hug
  the cap again, fix the guard, not the merit bar. Pinned by
  `tests/test_jhsaa_development.py`; see
  `docs/AAR-jhsaa-development-curves-and-rest-staffing.md`.
- **‼️ TALENT-AWARE REST STAFFING vs. truly bad teams (owner rule 2026-08,
  `jhsaa._rest_count`).** Written when injuries and fatigue were owner-declined for
  the JHSAA and there was no JV (there IS one now — see the JV § below; rest staffing
  is UNCHANGED by it and still the reason a starter sits): against a clearly weaker regular-season opponent — a
  `REST_GAP` (10 OVR top-nine-mean) strength gap ALWAYS, plus a ≤.300 record once
  the opponent has `REST_MIN_SAMPLE` duals (gap alone before that) — a coach
  rests 1-2 starters from the TOP of the ladder at `REST_RATE` 0.75; everyone
  shifts up a rung so the card still reads as the ladder. **NEVER in the
  postseason or at a showcase** (both branches sit above the check in `_lineup`
  by construction — keep it that way), and never past the bench (`spare` guard —
  resting below the card wraps one player onto two lines). A weak-LOOKING roster
  that is actually winning is never rested on. Pinned by
  `tests/test_jhsaa_rest.py`.
- **‼️ AN OFFSEASON TRANSFER IS A HISTORY, NOT A CURRENT SETTING (owner rule
  2026-08, `overrides` kind `jhsaa_transfer`).** The record is
  `{from, gender, entry, seat, moves: [{to, year}, …]}` — `from` is the ORIGIN and is
  NEVER rewritten, because the pid is a one-way hash of (origin identity, gender,
  entry year, seat) and is the only school the player can be regenerated from; a
  later move records a destination, never a new origin. It held ONE move, so a second
  one had to cancel the first — and since the career card DERIVES each season's
  school from this record, the seasons played at the forgotten school were
  re-attributed to the origin and their results read 0-0, while `world_jhsaa_dual`
  still named the right school. Nothing errored; two surfaces just disagreed. The
  college side has always written a history row per player per season
  (`_record_world_history`); this is that idea in the shape high school needs.
  - **`jhsaa.transfer_school(rec, season_year)` is the ONE authority on where a player
    is** — the outbound skip in `build_roster`, its inbound pull, and the card all ask
    it, so they cannot disagree. Records written before `moves` existed read back as a
    one-move history (**derived on READ, never migrated**).
  - **‼️ A MOVE BACK TO THE ORIGIN WOULD ROSTER THEM TWICE.** The origin's own seat
    loop generates them (it no longer skips them once they are back) AND the inbound
    pull would add them again, so the pull refuses anyone whose `from` IS this school.
    A phantom team-mate reads as a roster quirk, never as a bug.
  - Undo is per MOVE (`clear_jhsaa_transfer(pid, year)`); the rest of the career
    stands, and a record left with no moves is deleted rather than kept as a row
    saying the player transferred nowhere. Re-recording a move for a year that already
    has one EDITS it — one decision changed, not two moves.
  - The ledger is **one row per move**, each row's `from` being where they were
    BEFORE it (the previous destination), which is the only reading where a move home
    does not print as a move from itself. `tests/test_jhsaa_transfers.py`.
  - **‼️ A TRANSFER STOPS MATTERING WHEN THE PLAYER GRADUATES (owner, 2026-09) —
    the ledger is 11,000+ rows on a real save and NOTHING may read all of it per
    roster or per page.** `build_roster` reads `enrolled_transfers(year)` (the
    four enrolled cohorts, inbound indexed by `(gender, school)`), never the whole
    map; `jhsaa_transfer_version()` is a ONE-ROW stamp kept by SQLite triggers in
    `overrides._SCHEMA` (never hash the table per call — it is resolved once per
    roster built); the page renders pending moves plus ONE season of history
    (`hy`) and resolves names off `_seat_name` (the name draw alone, WITH the
    world's salt — `""` printed strangers' names) via `resolve_transfer_names`,
    never `_gen_seat` per row; `roster_pid_index` is PATCHED across edits
    (rebuild only the schools a changed record names), never keyed on the
    fingerprint. `set_jhsaa_transfer` reads ONE row (`get_jhsaa_transfer`), not
    the table. See `docs/AAR-jhsaa-transfer-page-ledger-scale.md`.
- **‼️ THE ORDINARY COHORT'S INTERNATIONAL NAMES WERE A PRO-TOUR MIX, AND IT
  SHOWED (owner rule 2026-09, `jhsaa.intl_era` / `_broad_intl_weights`,
  `docs/AAR-jhsaa-exchange-students.md`).** `_draw_name`'s international slice
  read `tennis_global` — professional tennis's geography, measured at **69.3%
  Europe and 3.5% Africa** — and Canada held a SEPARATE 5% share against that
  slice's 5%, so **half of every non-US name in Jefferson was Canadian**. The
  slice exists to make the association diverse and did the opposite: "i don't
  know why it only draws white people names that's not what i intended at all".
  From `intl_era()` on, cohorts draw `_broad_intl_weights` (the owner's
  `global_college` preset minus us/canada — 92 regions against 36, Europe 29 /
  Africa 23 / Asia 22 / Americas 17 / Oceania 8) and Canada is `NAME_V3_CANADA`
  1.5%, so ~85% of foreign names come from the world rather than 50%.
  **‼️ THE US HEAD (90%) IS UNTOUCHED AND WAS NEVER THE PROBLEM** — it is
  Census-frequency weighted, so its top surnames already run Martinez, Lopez,
  Garcia, Hernandez, Lee, Perez, Rivera, Torres, Nguyen, Rodriguez. Raising the
  foreign share overall is a separate decision nobody has asked for.
  **‼️ IT NEEDED ITS OWN ERA GATE** (`intl_era`, the `name_era` idiom): a JHSAA
  name is regenerated from seed on every roster build, so widening the mix
  renames every already-archived cohort that draws from it — and
  `world_jhsaa_dual.lines` archives NAMES, which `_jh_line_records` keys off.
  `name_era` protects cohorts predating the 90/5/5 draw; this protects those
  predating the WIDENING of its international slice. Both the mix AND the
  Canada share are gated, since moving either changes the same roll.
  ‼️ This is the ORDINARY cohort — immigrant families, four-year students born
  here. It is NOT `_exchange_weights` (see below), which starts from the same
  preset and re-cuts the Americas. Two populations, two mixes, one preset.
- **‼️ EXCHANGE STUDENTS — a ONE-SEASON arrival, flag and nothing else (owner
  rule 2026-09, `jhsaa.exchange_student`,
  `docs/AAR-jhsaa-exchange-students.md`).** ~4% of programs gain one extra player
  for ONE year; the next year they are simply not generated, "like a senior that
  graduates in terms of how the game treats them the next year" — the season they
  played still rebuilds with them in it, so box scores, honours and their player
  page keep resolving, and nothing is stored, migrated or expired.
  **‼️ GRADE 11, ALWAYS, AND THAT IS LOAD-BEARING**: `jhsaa_recruit_class` takes
  `grade == 12`, so an eleventh-grader never reaches `apply_to_class` and a real
  exchange student goes home with NO filter written. Allow grade 12 and that
  exclusion has to be hand-built. Fully eligible (league, postseason, individual
  draws) and free to displace a domestic player down the ladder — both owner
  rules.
  **‼️ IT IS ALL BEHIND THE SCENES.** No badge, no roster label, no record
  column, no `Prospect` field: "they're like any other student to the UI except
  they have a flag on their player profile" (owner). The only thing that
  distinguishes one is `country` — which ~10% of ORDINARY players already carry,
  since `_draw_name`'s new-era cohort mix is ~90/5/5 US/Canada/international
  (1,722 of 17,718 in the owner's 2075 boys season). That cohort draw is a
  different thing — four-year seats, born here — and is UNTOUCHED: it is
  era-gated because widening it renames every archived roster.
  **‼️ NOTHING PREDATES `exchange_era()`** (the `name_era` idiom, gating on the
  SEASON rather than an entry-year cohort). Every archived JHSAA season is REBUILT
  from seed — the school page, the player page and the research export all replay
  history through `build_roster` — so an ungated arrival grows an extra player on
  ~5% of rosters in EVERY already-played year, whose duals, ladders and honours
  were archived without them. **In this section a new roster ingredient is
  retroactive by default: anything that changes who is on a roster needs an era
  gate before it needs anything else.**
  **‼️ IT IS NOT A SMALL-SCHOOL MECHANIC** (owner rule 2026-09: "any school from
  Group 3 to 9A can roll an exchange student … it's not exclusively a mechanic for
  smaller programs"). `EXCHANGE_RATE` is ONE number (0.05) for the association and
  there is no class term anywhere; `EXCHANGE_EXCLUDED_ARCHETYPES` (blue_blood,
  coaching, neglect, turnout — never `upstart`, a rolled run the owner did not
  name) are the only programs that never host. ‼️ The retired per-class table was
  also WRONG: it keyed on `school.group`, the CHAMPIONSHIP a program enters, so a
  played-up 3A drew 7A's rate — **anything reading a program's class must read
  `classification` (what it IS), never `group` (where it plays)**, the `_TALENT`
  distinction exactly.
  **‼️ THE ROLL IS PER SCHOOL** (`(school, year, salt)`), the `upstart` idiom and
  for its stated reason: a draw over the whole pool is NON-LOCAL, so adding or
  dropping one program would change which OTHERS host and retroactively rewrite
  archived rosters. That locality is what lets the whole mechanic exist with no
  table.
  **The lift** (`EXCHANGE_MEAN` +6.0, `EXCHANGE_SPREAD` ×1.35 on the program's own
  `mod`, the `blue_blood` lever) is the same everywhere. Measured: arrivals land at
  a median 80th percentile of their class and 19% arrive as their team's No. 1; a
  flat lift would make nearly all of them No. 1 and turn the mechanic into a
  championship lottery. Appended after the `ROSTER_FLOOR` top-up
  like a transfer (a floor is what a program fields on its OWN);
  `EXCHANGE_SEAT_BASE` 900 keeps the pid clear of every cohort seat.
  **Nationality is DERIVED from the owner's `global_college` preset** (the widest,
  Africa-full one) — never `_intl_weights`'s pro-tour `tennis_global`, which
  carries Africa at ~3%. The Americas are 14% of the mix: **1% Canada** ("they
  almost never are exchange students"), **8% West Indies**, **5% Latin America**,
  country-by-country South America dropped. Lands Europe 30 / Africa 23 / Asia 23
  / Americas 14 / Oceania 8. `EXCHANGE_ENABLED` is the kill switch.
- **‼️ FAMILY TIES ARE OWNER-AUTHORED METADATA (owner rule 2026-08, `jhsaa.family_add`
  / `overrides` kind `jhsaa_family`).** A tie links two PIDS and never touches a name —
  required, since `world_jhsaa_dual.lines` archives NAMES and `_jh_line_records` keys
  off them, so a surname rewrite silently zeroes an archived record. Cousins and
  parents are authored by hand on the player page (roster picker, not a search — no
  suggestion pass, no same-surname candidate scan). One row per family, opaque id,
  members carry denormalised name/school/entry (a parent need not be enrolled). Works
  cross-gender, cross-school and cross-era by construction.
  - **‼️ SIBLINGS ALSO ROLL AT GENERATION (owner rule 2026-09, `jhsaa.sibling_link`,
    `docs/AAR-jhsaa-generated-siblings.md`) — this REVERSED the "no generator" rule for
    siblings only.** Tagging them by hand on a real save became too tedious to keep
    up. The reason behind the old rule survives intact: **a surname is NOT evidence**.
    A freshman seat rolls (`SIBLING_RATE` 0.06) to be the younger sibling of an older
    player (`SIBLING_MAX_GAP` 1-3 entry years) at the SAME school, either gender, or —
    for the rest of the hits (`SIBLING_HOME_SHARE` 0.70) — at another school in the
    same TOWN, same locality first; never further. The younger TAKES the older's
    surname, so the roll is the cause and the shared name the consequence: two
    Johnsons at one school are strangers unless the roll tied them (pinned). The tie
    is DERIVED on read, never stored — `Prospect.jhsaa["sibling"]` off the same roll,
    unioned with the authored ties in `district_teams` (both ends, same roster only,
    so the pairing sees it) and shown by `generated_siblings` on the player page
    (older off the seat's own link, younger by scanning the town's later cohorts —
    rng rolls, cheap). Exported as `sibling_id` on `players.csv`.
    ‼️ **ERA-GATED ON THE ENTRY COHORT** (`sibling_era`, in `ERA_SETTINGS`) because it
    renames a player and the archive keys on names. ‼️ The DECISION to roll reads no
    school list (local, pinned); only the PICK on a hit reads the town index
    (`_town_index`, memoised on the play-up fingerprint), so adding a program to a
    town can move which older player an existing hit lands on — accepted, same
    trade-off as `_playup_league_cache`. `_seat_full_name` is the ONE naming path
    (`_gen_seat` and the ledger's `_seat_name`); the surname swap runs on its own
    rng streams after `_draw_name`, so no attribute roll moves (pinned).
    `extra=0` in the older-cohort size is a safe UNDER-estimate (turnout only raises
    the target the same gauss draw scales), so every picked seat exists. Exchange
    seats (≥ `EXCHANGE_SEAT_BASE`) never roll. `SIBLING_ENABLED` is the kill switch.
  - **‼️ A RELATION BELONGS TO THE PAIR, NOT THE HOUSEHOLD (owner rule 2026-08,
    `jhsaa.family_links`).** It was one `relation` per family, so a household begun
    as cousins made every later member a cousin of everyone — "it doesn't let you
    connect siblings if the cousin relationship was started". Each `family_add`
    records ONE `{a, b, relation}` link; a family is the connected component and
    holds siblings, their cousins and a parent at once. Families written before
    `links` existed carry only `relation` and are read back as the complete graph at
    that relation (**derived on READ, never migrated** — the section's own idiom).
    The page therefore claims a relation ONLY where one was stated and lists the rest
    as "also in this family": a sibling's cousin is not your cousin, and the old
    model said it was.
  - **‼️ AND A PERSON CAN BE TIED MORE THAN ONCE.** Two members of one family used to
    be refused outright ("already in the same family"), so a second, different fact
    about them could never be stated; and two people who each had a family were
    refused too, leaving no way to say a tie you had just decided on. The first adds
    a link, the second MERGES the households (union members + links, absorbed row
    deleted) — a pid must still resolve to exactly ONE family or `families()` returns
    whichever row it met last and half the household disappears. Only a duplicate of
    an existing link is refused. Removing a member takes their links with them.
  - **‼️ NO older/younger/twin (owner rule 2026-08).** It was derived from entry years
    — correctly, an earlier entry year is the older player — and still read backwards,
    because the derivation describes THEM while the template's sentence ("older
    sibling of Jane") describes the page's player. The relation is now a label ON the
    member it describes ("Jane Doe · sibling"), which has no perspective to invert,
    and seniority is not stated at all. PARENT keeps its direction: that asymmetry is
    the content of the tie.
  - **‼️ REMOVING A MEMBER MAY SPLIT THE FAMILY.** A family IS the connected
    component of the tie graph, so dropping a BRIDGE (A-B, B-C, C-D, remove B) leaves
    two households, not one row of three: `family_remove` re-splits, gives each
    surviving component its own row, and drops anyone left with no ties (they are not
    a household of one). And `family_links` tests for an ABSENT `links` key, never a
    falsy one — an empty list is a real new-format family with no stated ties, and
    reading it as legacy synthesised a tie nobody made, then refused the genuine one
    as a duplicate.
  - **‼️ THE DOUBLES NUDGE IS SIBLINGS ONLY** (owner rule 2026-08: "only siblings get
    the bonus NOT family connections at all"). `_family_pairs` asked whether two pids
    shared a family ID, so under the per-pair model cousins — and anyone merely
    reachable through a third member's tie — drew it. `TeamSeason.sibling_ids` is
    therefore `{pid: {sibling pids}}`, not `{pid: family_id}`, still resolved once per
    team from one `families()` read. Low stakes by construction (owner: "you only get
    the bump if you're a doubles pairing anyway") — but it is a stated fact or nothing.
  - **‼️ SIBLINGS ON ONE ROSTER PARTNER AUTOMATICALLY (owner rule 2026-09,
    `_sibling_units`).** `FAMILY_CHEMISTRY` alone is a TIEBREAK, so two brothers
    partnered when the ratings were already close and not otherwise — and the owner
    could only find out which by opening every dual of every program ("i can't track
    them all the time and it's easier to see it that way"). The bonus stays and still
    decides which COURT the pair takes; **whether they are a pair is no longer a rating
    question.** The SEARCHING arrangers take it as a constraint (`_legal_partitions`
    drops the partitions that split a pair, so the best LEGAL arrangement is played and
    the anti-stacking rank-sum boundary still binds after); `_arrange_regular` pairs by
    direct decision (owner rule 2027-08 — do not put the 105-partition search back), so
    it takes a partner SWAP after the fact (`_force_pairs`), in all three strategies.
    Two siblings in the 1S/4D top three ARE D1 and the third plays S1 — S1+D1 consume
    ranks #1-#3, so nothing is left to choose. Three siblings cannot all partner: the
    ladder decides and the third plays on. ‼️ **A pair straddling a boundary the format
    FIXES is not honoured** (S1 vs the doubles pool in 3S/4D; the top-three pool vs
    #4-#9 in 1S/4D) — the anti-stacking rule outranks this and **a lineup is never
    rearranged to put two siblings together**. It decides pairing INSIDE a pool, never
    who is in which pool.
  Doubles:
  `FAMILY_CHEMISTRY` (0.025, ~¼ sd of pair-rating spread) is the COURT tiebreak in both
  arrangers, applied under the anti-stacking boundary; `TeamSeason.sibling_ids` is
  resolved once in `district_teams`, never per dual. ‼️ `_resolve_member` NEVER
  defaults the salt — the name draw is salted but `make_pid` is not, so the wrong salt
  resolves the same pid to a DIFFERENT PERSON and stores the stranger's name. ‼️ A
  JHSAA POST route reads gender off the FORM: `_jh_scope_args` reads `request.args`,
  which a POST does not have. See `docs/AAR-jhsaa-family-ties-and-honours-tabs.md`.
- **Team trophies and player honours are TWO TABS, and team-level text goes in
  `team_honors`** (`_season_row`): a TOC finish short of the title is a TEAM result and
  must never ride in the individual `honors` list. The active tab is the one with
  content — `jh_tabs` activates the first pane, and most programs have player honours
  but no trophy. Same AAR.
- **An empty-state route test cannot see a page.** `tests/test_jhsaa_routes.py` renders
  every JHSAA surface with nothing archived and stayed green through four faults that only
  exist once there is data. `tests/test_jhsaa_toc.py` runs a REAL season (two districts per
  classification via a `load_schools` patch, ~10s a gender), archives it through
  `run_jhsaa`, and asserts on the HTML. Add data-bearing coverage there, not another
  empty-state route.
- **`FIDELITY = "fast"`, always.** Full point-by-point put 103s on the request thread.
- **‼️ UPSETS FALL AWAY SHARPLY PAST A MARGIN-OF-ERROR GAP (owner rule 2027-08,
  `engine.fast.effective_gap`).** The fast model plays on a HINGED gap: identical below
  `gap_knee` 0.06 overall-units (~1 UTR — near-equal matches keep their 2026-rule
  volatility, 3-2 upsets stay common), accelerated ×2.8 beyond it, shared by singles
  hold/tiebreak AND the doubles fast model so a dual's curves steepen together. Fix for
  a materially weaker team ripping consecutive 5-0/4-1 postseason upsets (state 1S/4D
  underdog rate at a 0.10-0.15 gap 12.7%→4.6%, 0.15+ ≈0 and 3-2 only). Do NOT delete
  the hinge to "restore upsets" (sub-knee never changed) and do NOT raise `gap_accel`
  past 1.8 (it already saturates). Seeds/TOSS still never touch a match — TOSS rank ≠
  strength (corr ~0.76), so diagnose "upsets" on eff gaps via
  `scripts/jhsaa_upset_calibration.py` first. See
  `docs/AAR-jhsaa-upset-variance-recalibration.md`.
- **‼️ THE HS GAP-RESPONSE CURVE IS A PER-POINT SLOPE ARRAY, CUMULATIVE (owner spec
  2026-09, `engine.fast.PER_POINT_SLOPES` / `get_effective_delta`).** It replaced the
  3-wide banded table (`BAND_EDGES_OVR`/`BAND_SLOPES`, gone). Index 0 is gap 1; the
  effect at gap g is the SUM of the marginal slopes 1..g (checkpoints 1→1.05, 3→3.39,
  5→6.34, 10→15.74, 15→27.54, 30→69.36); fractional gaps interpolate linearly (a
  doubles pair averages two ratings); past 35 the RATE holds at 2.85 a point and the
  total is never clamped. **The peer band is deliberately soft** (1.05 / 1.10 at gaps
  1-2 — close matches stay close by intent). `band_gap` keeps its name as the entry
  point `effective_gap(bands=True)` routes to; `_hold_prob`/`_tb_prob`/`doubles.
  _fast_gap`, the gap computation, the formats and the scoreline generator are all
  untouched. **The win rate is a MEASUREMENT of the array through `skill_slope` 0.9
  and ~20 games of compounding, not a setting** — describe it with
  `scripts/jhsaa_band_calibration.py` (describe-only now; nothing is fitted). See
  `docs/AAR-jhsaa-per-point-gap-slopes.md`.
- **‼️ THE REALISM TAB (`/jhsaa/realism`) COMPARES THIS SEASON TO LAST; OREGON IS A
  BASELINE, NOT A TARGET (owner rule 2026-09, `world.scoreline_compare`).** The
  page opened as a fit against the real-Oregon set-score distribution; the banded
  matchup curve then superseded that fit by decision, so a page framed as "distance
  from target" read as broken while folding the archive faithfully. It was reported
  as "the same numbers every season regardless of the data" — and identical
  PERCENTAGES season after season are the expected reading: ~200k sets a season
  puts sampling error at ~0.1 point and the shape is a property of the engine and
  the talent scale, so only the COUNTS move until the engine does. The fold is
  per-season (pinned) and memoised on `(world_id, year, gender)` (`_scoreline_cache`,
  an archived season is immutable; cleared by `reset()`). Do not put the pass/fail
  colouring or the target framing back. **The check a curve change shows up in is
  BY OVR GAP BAND** (`world.jhsaa_gap_bands` / `OVR_GAP_BANDS`, the owner's five
  competitive bands): favourite win % and set decisiveness per band, this season vs
  last — peers should barely move while clear/strong turn more favourite wins. It
  rebuilds both seasons' rosters to resolve the archive's NAMES to OVRs (~20 s
  cold), so it is ON DEMAND behind the route's deferred job (`_jh_deferred`), never
  on the plain page load. See `docs/AAR-jhsaa-scoreline-realism.md`.
- **`Prospect.jhsaa` is a real dataclass field** — `prospect_to_dict` is `asdict()`, so an
  ad-hoc attribute would erase a recruit's entire high-school past the moment they sign.

## ⚠️ A READ-ONLY JHSAA PAGE NEVER SIMULATES OR RECONSTRUCTS THE ASSOCIATION (owner directive 2026-09)
`docs/reports/AUDIT-jhsaa-read-paths-2026-09.md` is the audit; `scripts/jhsaa_read_audit.py
--db <copy of a save>` re-measures it (count, don't guess). The rule: opening a program,
player, coach, rankings or portal page reads what the SEASON RUNG already derived; the
rung is where roster and coach calculations happen. Four stores/fixes carry it:
1. **`world.get_jhsaa` is memoised** per (world, year, gender), bounded (`_ARC_CACHE_MAX`),
   invalidated by the rung's write, `reset()` and `jhsaa.reset_schools()` (the relabel
   reads today's names). The returned dict is SHARED — never mutate it.
2. **Per-program season rows** (`world_jhsaa_season_row`, above).
3. **The preseason state** (`app/jhsaa_preseason.py`, `world_jhsaa_preseason_state`): per
   program per season, the roster in COACH ORDER with display fields, each seat's ladder
   `eval` and its parts, the V1 cut and **V1 FLOOR**, and the staff effect. Written by
   the rung for the played season (`record`, in its transaction) AND for the NEXT
   season as `provisional=1` (`write_provisional`, after the commit — the one
   whole-association build the rising-freshman portal needs, paid at the rung).
   The program page renders an archived roster from it (`stored_roster`/`StoredPlayer`;
   a season archived before the store still builds). ‼️ The portal is PLAYER-FIRST:
   origins built live, every destination eliminated against its stored floor with one
   key and a bisect (`newcomer_key`/`seat_on`), only a program that seats the player on
   the stored ladder is built and confirmed live, and a placement's live ladder
   replaces the stored one for that school. The store is a filter, never the answer.
4. **The sibling index** (`world_jhsaa_sibling` + `_cover`): the rung writes every
   generated tie younger→older; `generated_siblings` reads it and scans (builds the
   town's next cohorts) only for a cohort season the index does not cover.
5. **The school page builds ONLY the tab it renders** (`jhsaa_school_view(hq=)`,
   owner report 2026-10: a school click "takes several minutes" on an 85-season
   save). The hero needs the materialised season rows and the individual-champion
   COUNT on every tab; the latter came from `jhsaa_individual_champions` called
   THREE times per archived season per click, each deserialising every draw of the
   class in Python (~85 MB of bracket JSON a click). It now reads ONE key of
   `world._school_champion_index` — a gender-wide `json_extract` fold (the repeat
   roll's idiom), memoised on the newest archived year. Schedule + calendar are
   Overview/Roster/Schedule only; roster (injuries, captains, badges)
   Overview/Roster; `jhsaa_program_wins` Records; coach history + reclass History;
   staff Overview/Staff. `scripts/jhsaa_school_profile.py --db <copy>` times every
   section and every tab, cold and warm — run it on the real save before and after
   touching this page.
Also: `dbpath.connect` sets WAL once per path per process (a page opens 40-160
connections). Never add a page-side fold over every season or every program without
asking what it costs on FIFTY seasons and ~860 programs; if the rung can write it,
the rung writes it.

## ⚠️ THE SUITE MUST NOT SHARE A DATABASE WITH THE APP (it isn't about the save)
`app.dbpath.resolve_db_path()` returns `$TENNIS_DB_PATH` or the repo's `./tennis.db`, and
**`world.WORLD_DB` resolves to the SAME file** (one database, separate tables). The
`played_season` fixture calls `world.reset()` (`DELETE FROM world`) and then plays a
season into that file. So the suite READ AND WROTE whatever `./tennis.db` happened to
contain, and its results depended on local state rather than on the code.
> ⚠️ Do NOT write this up as save protection. **The owner never keeps a `tennis.db`** —
> they rebuild the sim from scratch on every reload, so a wiped world costs them nothing
> and is not a reason to do anything. The reason is HERMETICITY: a test that reads a file
> the app also writes passes or fails on leftovers.
The root `conftest.py` now points `TENNIS_DB_PATH` at a throwaway temp file BEFORE any
`app` import. That guard is load-bearing — without it a test result is a statement about
the developer's disk.
- **This is what broke the awards test.** A world reset with the played SEASON rows left
  behind means the season's ~4,600 pids name people `build_roster` no longer produces.
  `awards._eligible` `continue`d past every one, returned `[]`, and every All-American
  tier came back empty on a fully played season — no error, no log, a clean and
  completely wrong "nobody was honored". Diagnosed by measuring the two pid sets (4,596
  each, **zero** overlap), not by reading the selector, which was correct. `_eligible`
  now logs loudly when nothing resolves, because an empty honors board on a played season
  is a FAULT and not a result. **If awards are empty, check that log before the selection
  code.**
- **"Pre-existing" describes WHEN a failure started, not whether it matters.** This one
  was correctly bisected to "not mine" and was still a real bug in the suite.

## ⚠️ TYPE SCALE — a scale that is not used is not a scale (owner rule 2027-08)
The app had **768 px font-size declarations against a 12-token scale used SEVEN times**:
78% of all type under 14px, 34% under 12px, 31 distinct sizes with seven half-pixel
steps. Raised across the board with a hard floor of 11px (uppercase tracked labels only);
`tokens/typography.css` owns SIZES and weights, `tokens/fonts.css` owns FAMILIES (they
both declared families once and typography, importing second, silently won). **Use a
token; a literal is how the scale drifted from 12 values to 31.**
- **‼️ FIXED-SIZE BOXES ARE EXEMPT AND MUST CLIP.** A crest is an ICON, not prose:
  `.bl-crest.xs` is a 20px square, and four glyphs of 800-weight display type only fit it
  at ~9px, so the sweep's 9→11px raise pushed WAKE/TAMU/MICH/NCST out over the school
  name on every bracket, standings, portal and search row. Raising it means widening
  every crest box and so every dense row in the app. Compact sizes + `overflow: hidden`,
  which is a guarantee rather than an assumption about label length. Same for the recruit
  crest and the almanac rank pip.
- **Fixed grid columns are sized against the type they were designed with** — seven
  column sets needed widening.

## ⚠️ COLOUR — ten light schemes, and components read ALIASES ONLY
`tokens/colors.css` is three layers: palette slots → structural slots → semantic aliases.
A scheme (`[data-theme="…"]`) overrides the first two only, which is what lets ten
palettes exist without touching a component rule. **Never write a raw colour outside this
file.** `color-scheme: only light` is deliberate (Chromium's Auto Dark Theme re-inverts a
page that never asked). Schemes are shared with `prep-network/site/style.css`; the picker
list is `server.SCHEMES`.
- **‼️ THE DEFAULT LOOK IS "CLINCH" (owner rule 2026-11: "it becomes the new default
  look").** `:root` is the owner's palette: midnight violet ink and masthead, dust grey
  ground, carrot orange mast rule and bar action, emerald detail, pine `#186038` for
  links and secondary text, deep red `#ae2529` for live and rank. Large areas behind
  text take TINTS (orange `#e8c799` = `--linen`, the JHSAA hero band; emerald
  `#cedbcd` = hover), never the full colours. The old default is `[data-theme="ensign"]`.
  Every scheme now also sets `--mast-action`/`--on-mast-action` (the advance button on
  the dark bar). Type roles: Author display, Hanken Grotesk text, RX100 numbers
  (`--font-num`, one weight, so every rule using it turns weight synthesis off).
  Both `tokens/fonts.css` AND `tokens/colors.css` declare the type roles and colors
  loads second, so change both. See `docs/AAR-clinch-default-look.md`.
- **Measure every slot against its own ground before writing it down.** The `clay` scheme
  contains NO colour dark enough to be ink — the darkest is 1.8:1 — so its ink and link
  are derived by pushing the palette's hues down. Dropped in as sent it would have
  rendered unreadable body text with no error anywhere.
- **‼️ THE TEXT TIERS ARE CHROMATIC (owner, 2026-11: "still too gray").**
  `--text-secondary` / `--text-muted` / `--text-faint` are the scheme's INK mixed
  toward its LINK colour (`--brand-strong`), never a grey; `--text-kicker` (the
  accent pulled toward ink) is for uppercase section labels, eyebrows and nav group
  headings. All four live in the alias layer, so the ten schemes follow. The
  `--gray-*` slots are for borders, rules and disabled states — do not read them
  for text.
- **‼️ NO GRIDS (owner rule 2026-11: "I just hate the grids all over the pages").**
  `--border-subtle` (the hairline behind ~200 row rules, panel outlines and card
  boxes) is TRANSPARENT, `--surface-th` is the page colour, and the app background
  is the card colour, so panels no longer read as boxes. Three patterns, in
  `app.css`: SCOREBOARD (big status numbers on the open page), LEDGER (`.bl-row`,
  `.bl-ledger`: zebra + hover, no rule under rows, no outer box), WORKSPACE
  (controls keep their edges via `--border-control`; the area around them gets
  none). Never point a row or panel rule at `--border-control`; separate with
  spacing and type. See `docs/AAR-shell-two-row-bar-clubhouse-season-hub.md`.
- **Win/loss stays green/red in every scheme**: those carry MEANING, not identity.
- **A swatch is keyed on the scheme NAME** — rename a scheme and its chip goes blank
  while everything else still works. Every key in `SCHEMES` needs a `.fm-theme-sw.s-*`
  rule.
- A token that is referenced but never DEFINED silently keeps its hard-coded fallback and
  ignores every scheme (`--surface`, `--border`, `--text`, `--pos`, `--neg` all did).
  `grep -o 'var(--[a-z-]*' | sort -u` against the defined set after any token change.
See `docs/AAR-design-port-readability-and-suite-hermeticity.md`.

## ⚠️ TENNIS VOCABULARY — use the sport's actual language (owner rule 2026-09)

Agents repeatedly import generic sports / UI language into tennis prose. Stop doing that.
This is not an owner-specific house style; these are ordinary team-tennis terms.

### Competitive structure
Use:
- **dual / dual match** = the team competition between two programs
- **format / dual format** = the competitive shape, e.g. **3S/4D**, **1S/4D**, **4S/5D**
- **lineup** = the players assigned to the format
- **singles lineup / doubles lineup** when referring to one discipline
- **playoff roster / postseason roster** = the eligible group available to be dressed
- **state lineup / postseason lineup** = the actual lineup used in that event

Do **NOT** call the competitive structure a **card**. "Lineup card" can mean paperwork or
a submitted form, and **UI card** is ordinary interface language, but neither makes
"state card", "4S/5D card", or "championship card" acceptable tennis prose.

| Wrong | Right |
|---|---|
| state card | state format · state lineup · 1S/4D format |
| regular-season card | regular-season format · 3S/4D format · league lineup |
| doubles-forward card | doubles-forward format |
| championship card | postseason format · state lineup |
| nine-court card | nine-flight format · 4S/5D format |

### Flights, positions, and courts
A **flight** or **position** is a competitive slot in the lineup:
**No. 1 singles (S1), No. 2 singles (S2), No. 1 doubles (D1),** etc.

Use **flight** when talking about the ordered competitive slot, its weight, its result,
or its place in a format:
- "D5 is the ninth flight."
- "S4 and D5 are the new flights."
- "Flight weights decline down the lineup."
- "The 4S/5D format has nine flights."

Use **position** or the explicit tennis name when that reads more naturally:
- "the No. 1 singles position"
- "she moved from No. 3 singles to No. 2 singles"
- "the top doubles position"

A **court** is the physical playing surface, or occasionally shorthand for the match
being played on that physical court. Do not use *court* as the default synonym for a
flight/position in analysis or rules prose. Say "winning S4", "the D3 flight", or
"five doubles flights", not "winning the S4 court" or "five doubles courts" unless the
physical court allocation is actually what is being discussed.

### Team-tennis phrasing
Prefer:
- "8A/9A move from a 1S/4D postseason format to 4S/5D."
- "The 4S/5D lineup uses 14 players."
- "An 8A champion reverts to the 1S/4D TOC format."
- "S1 and D1 are the highest-weighted flights."
- "The dual finished 5-4."
- "The team swept the doubles flights."
- "The postseason adds S4 and D5."

Avoid generic imports such as **card**, **matchup slot**, **lane**, or **court** when the
tennis term is **format**, **lineup**, **flight**, or **position**.

‼️ **"card" still has valid non-lineup senses in this repo.** A **UI card** (bracket
card, player card, matchup card, `.brk-card`/`.jh-card`) is correct interface language.
A scorecard / lineup card may also exist as paperwork. Never do a blanket
find-and-replace: rewriting `cv.cards`, `card_w`, bracket cards, etc. would break or
misdescribe unrelated UI machinery.

**Not worth a migration on its own** — fix tennis prose in files already being edited
and use the correct vocabulary in all new comments, AARs, prompts, tests, microcopy,
and analysis. Do not open a vocabulary-only rename PR unless the owner asks.

## ⚠️ NAMES — the pools are curated data with THREE authorities that must agree
`generators/names.py` draws a player's name from `regions.json` (regions, subregions
and the owner's international-distribution PRESETS) over three bucket-keyed pools
(`male_first.json`, `female_first.json`, `surnames.json`).
See `docs/AAR-international-distribution-and-name-pools.md`.
- **‼️ DIASPORA IS DIRECTED, never a second roll on the world mix.** A region may only
  receive a name from a heritage it DECLARES (`diaspora` in `regions.json`); a region
  that declares none is monocultural. The 2026 blend drew the donor culture from the
  whole world mix, so **11.4%** of players had a name with no link to their country —
  Russian names on Dominicans, Chinese names on Africans ("the pool is a sieve … it's
  breaking my immersion"). Nothing errors: generated names are real names, so it reads
  as an odd squad, not a bug. `DIASPORA_SHARE` (0.12) is now ONLY the default RATE for
  a region that has declared sources — not licence to restore the undirected draw.
- **‼️ THE SCRUBBER IS AUTHORITATIVE — a name added only to the JSON is deleted on the
  next run.** `scripts/scrub_name_pools.py` rewrites several buckets wholesale from
  in-script allowlists (`KOREAN_SURNAMES`, `CHINESE_SURNAMES`, `KOREAN_FEMALE_GIVEN`,
  `TAIWAN_SURNAME_ADD`) and strips any token that is also a city or a scraped club
  name. Additions to a scrubbed bucket go IN THE SCRUBBER; place-name collisions that
  are genuine family names go in `SURNAME_CITY_KEEP` (Rosario, Jerez, Ramsay,
  Grandison, Toledo, Pickering…). **Always finish with `--check` and read the diff.**
  Write JSON the way the scrubber does — `indent=2`, `ensure_ascii=False`, trailing
  newline, **insertion key order (no `sort_keys`)** — or a four-name change reformats
  16,800 lines.
- **Repetition is measured as PRESSURE, not pool size**: expected draws per 10k ÷
  bucket size, at each bucket's HEAVIEST preset weight. A 200-name bucket at 4% is
  under more strain than a 40-name one at 0.1%. Target ≤1.5×; currently ≤1.1×.
  The exhaustion path returns the last valid (name, country), NEVER a
  `f"Player {randint}"` placeholder with an empty country — a repeated real name is
  cosmetic, `Player 447` is a visible defect.
- **The five owner presets each sum to EXACTLY 100.0 with `us` pinned at 30.0.** That
  anchor is what makes them comparable — fund any change from somewhere else. The
  Caribbean (12 regions) and `pacific_islands` were boosted 2–4× in 2027-08 (owner
  rule: warm-weather, high-sun, emergent), funded from `anzac` down to a floor and
  then Europe pro-rata — deliberately NOT from Africa or Asia, which the owner had
  just raised.
- **‼️ `region_weights()` IS NOT A PICKER MAP — it omits `us` by contract** (its share
  is the domestic split, not a region weight). Hand it straight to
  `make_name_picker` and the picker renormalizes over the international regions
  alone, so the world generates **100% international** players whatever split the
  owner chose; nothing errors and every name is real. `worldconfig.with_domestic
  (weights, share)` is the ONE place that scales an international mix and restores
  `us`; `full_region_weights()` is it applied to the world's own `intl_share()` (for
  generators with no per-program share — the pro league, free agents, rookies), and
  `ncaa.region_weights_for` is it applied to a program's level-derived share. The pro
  league shipped the bare map for a release.
- **‼️ A RETIRED REGION ID IS A SILENT LOSS OF SHARE, not an error.** `_draw_from_region`
  returns nothing for an id the table lacks and the picker just retries, so a
  persisted `region_w` naming an old id quietly redistributes that share — and a mix
  made ONLY of old ids burns all 500 retries into the `Player NNN` placeholder.
  `region_w` outlives the build that wrote it, so retired ids are folded into their
  successors in `worldconfig._LEGACY_REGIONS`, applied on READ (`region_weights_custom`,
  `parse_region_mix`) rather than by a one-shot migration nobody will run. **Renaming
  or removing a region id means adding a row there**, splitting by what the old region
  actually contained.
- **‼️ NEVER read `worldconfig` while holding a GTT/world SQLite transaction.** They
  share ONE file; `worldconfig.get()` opens its own connection and runs `CREATE TABLE
  IF NOT EXISTS`, which takes a write lock → "database is locked". Call
  `gtt_seasonmode._prime_world_config()` at the entry point BEFORE the transaction.
  This was latent for as long as the picker needed one config key (a warm cache meant
  the second connection was never opened); adding a second key fired it at once.
- **A new region needs a row in THREE files or it half-works silently**:
  `regions.json` (pools), `worldconfig._CONTINENTS` (editor grouping — anything
  unlisted is filed under "Other", which is how China, Japan and France ended up
  there) and `coaches.COUNTRY_REGIONS` (an unmapped ISO code becomes `"global"`).
  **A fourth consequence:** a renamed or new region id silently changes what an
  exported mix means, which is why `parse_region_mix` REPORTS `unknown`/`missing`
  instead of dropping them.
- **‼️ A REGION MIX IS A FILE FIRST, a saved row second (owner rule 2027-08).** The
  ~90 authored weights are the owner's most-retyped input — they rebuild the sim on
  every reload, so a mix stored in `world_setting` dies with the save it was meant to
  outlive. `/start` therefore DOWNLOADS a `*.ptc-mix.json` (`worldconfig.
  PRESET_FORMAT`/`PRESET_VERSION`, built client-side from the LIVE grid so it works
  before a world exists) and loads one back; "Save to this world" is a within-save
  convenience and the UI says so. Do not make the saved copy the primary and do not
  drop the download for it.
  - **Weights in a document are the EDITOR's integers, not fractions.** Normalising
    on save round-trips the MIX but not the DISPLAY — 160 comes back as 561, and the
    owner is authoring by eye. `applyWeights(map, fractions)` is the ONE apply path:
    bands pass fractions, files and saved mixes pass raw. A region at 0 is OMITTED
    (a missing key already reads as zero; ~60 explicit zeros would triple the file).
  - Loading sets the band `<select>` **silently** — firing its change event would run
    `applyBand` and clobber the mix you just loaded.
  - Coverage is a real browser (`node` + `playwright-core` against
    `/opt/pw-browsers/chromium-1194`), because the whole feature is client-side and a
    Flask test client cannot see a Blob download. `tests/test_region_mix_presets.py`
    covers the document, the drift report and the routes.
- Names are not save state — this changes future-generated worlds only.
- **‼️ US NAMES ARE FREQUENCY-WEIGHTED (owner rule 2026-08, OOTP-style).**
  `generators.names.draw_us_weighted` blends a real-frequency HEAD
  (`us_freq.json` — Census 2010 surname counts + SSA rank-shares, regenerate with
  `scripts/build_us_name_freq.py`, never hand-edit; the scrubber never touches it)
  at `US_FREQ_SHARE` 0.80 over the untouched curated buckets (the long tail). The
  curated pools were NOT removed — do not "dedupe" them against the freq file.
- **‼️ JHSAA NAMES ARE ERA-GATED BY ENTRY YEAR (`jhsaa.name_era()`).** Players are
  regenerated deterministically, so a draw change RENAMES every archived roster
  unless gated: cohorts entering ≥ the era draw the new ~90% weighted-US / 5%
  Canada / 5% international (exchange students) mix; earlier cohorts keep their
  exact old names. The era self-configures once per save (latest archived JHSAA
  year + 1, else 0) and persists in `worldconfig`; memoised, cleared by
  `reset_schools()`. ‼️ `_gen_seat` consumes EXACTLY ONE main-rng draw for naming
  in both eras, and always calls `generate_prospect` with country "US" (stamping
  `p.country` after) — passing the real country shifts talent/academic/hometown
  rolls and changes attributes, which the gate exists to prevent. Verified by
  byte-comparing rosters across the change.

## ⚠️ HOMETOWNS — generated from real place data, never hand-typed (owner rule 2027-08)
`generators/data/names/hometowns.json` holds two tiers with DIFFERENT key spaces that
collide (`us_states["CA"]` is California, `cities["CA"]` is Canada — 14 such keys; the
tiers are kept apart only by which function reads them). `scripts/build_hometowns.py`
rebuilds both from GeoNames (population) × the US Census Gazetteer (legitimacy —
GeoNames alone classes DC neighbourhoods like "NoMa" as towns; New England's
municipalities are cousub TOWNS and Hawaii's are CDPs, invisible in the place file).
Curated cities are a UNION on top (campus towns matter and sit under the floor). Do
NOT hand-type city lists back in — 33 of 55 states drew more recruits per class than
they had cities and nothing errored; regenerate instead. ~5,100 distinct US cities.
- **The floor is GRADUATED, per state (owner rule 2027-08)**: each state keeps the
  HIGHEST of (10k, 5k, 2k) that still yields ~`TARGET_PLACES` (40) places — "i don't
  need tiny places in big states but other ones should be represented more wholly."
  CA/TX/FL sit at 10k with no hamlets; VT/WY/MT/ME go to 2k and field their real
  small towns (VT 40, ME 124). The point is NARRATIVE DIVERSITY, not realism (owner:
  "the more the better — realism isn't the issue, it's interestingness").
- **Repeats ARE the weighting, in BOTH tiers** (`roll_us_hometown` and
  `roll_hometown` are flat `rng.choice`): one slot per 25k residents capped at 12 —
  the `import_jefferson` rule, ONE idiom. `ncaa.towns_in_region` DEDUPES, so repeats
  never distort the 70% local-roster draw; only distinct counts count there.
- **JF exports all 272 cities UNCAPPED** (owner rule 2027-08 — see the Jefferson §
  above; ~27% of the ~1,000-city west vs a 23% population share, accepted). The old
  cap defended a ~150-city pool that no longer exists; `import_jefferson`'s share
  report is the tripwire (warns past 35%) that lets it stay uncapped.
- **‼️ `scrub_name_pools.py --check` IS A REAL RUN, not a dry-run** (scrub, then
  verify idempotency). The rebuild's new Canada/Mexico cities deleted curated
  surnames TWICE — 38 at the first pass (García, Thompson, Brooks, Mercier…), 38
  more at the graduated-floor pass (King and Almonte are Ontario townships,
  Armstrong/Merritt BC towns, Alvarado/Hidalgo Mexican municipios) — each time
  before the keep-set caught up. Restore from git, extend `SURNAME_CITY_KEEP`,
  re-run. Only the `cities` tier feeds the scrubber; `us_states` never does.
- **The curated baseline lives in `hometowns_curated.json`, NOT the live file.** The
  generator unions THAT over its output; unioning the live file (mostly generated
  after one rebuild) would grandfather every generated town in forever — a place
  GeoNames drops or a tightened floor excludes could never leave. Add hand-picked
  cities to the BASELINE and they survive every rebuild. The dump cache is validated
  by member name (a stale zip from a different dump shadowed the download once).
- `flavor.py` defines `_load_us_states`/`roll_us_hometown` TWICE (the first pair is
  dead code — Python keeps the second); hometown caches are module-global and cleared
  by NOTHING, so a data change needs a process restart. A player's hometown is
  materialised at generation and persisted — expansions change new players only.

## ⚠️ SCHOOL NAMES carry NO institutional suffix (owner rule 2027-08)
"You don't need to have HS or High School ever, or even 'School' because nobody uses
it" — a day school reads "X Day" ("usually it just says Day"), and **"School of
SUBJECT" collapses to the subject, truncated at "and"**: "San Cordero Commerce",
"Calder Science", and — the validating real case — "Bronx Science". This REVERSED
the original rule, which APPENDED " High School" to bare names and, not knowing "HS"
was a school marker, shipped "Baptist HS High School".
- **PLACE of-phrases collapse too** (owner correction: "Jesuit Sacramento is exactly
  what it'd be called. Just like Chicago or Boston Latin"): normally PRE + PLACE
  ("Jesuit Sacramento", "Jesuit Dallas" — "College Preparatory School of" collapses
  like "School of"), but the classic type-named schools read PLACE + TYPE
  ("Chicago Latin", "Boston English", "Wilmington Charter") — `_TYPE_FIRST` in both
  import scripts. **"of the X" where X is not a subject stays whole** ("Jewish
  Community High School of the Bay", "Carnahan High School of the Future") — no
  colloquial collapse exists for those. New subject/type words go in BOTH copies.
- Enforced in THREE places that must agree: `import_jefferson.high_school_name`
  (strips + collapses, never appends), `import_jhsaa._display_name` (at EMIT,
  exactly like `RENAMES` — dice/districts/identity all run on the source name), and
  the one-time pass applied to all 56 states of `high_schools.json` (13,800+
  suffixes stripped, 16 School-of names collapsed).
- **‼️ FETCH BEFORE YOU CONCLUDE THE SOURCE IS GONE.** `data/jhsaa/schools.json` IS
  regenerable: prep-network carries **1,111 schools across nine classifications
  (9A-1A), enrollment 56-2,597**, and `scripts/import_jhsaa.py` reproduces the
  association from it (852 girls'/767 boys' programs, every 40-field class clear of
  `jhsaa.sponsor_floor` in both genders).
  > ⚠️ An agent concluded the opposite in 2027-08 and wrote it down as a rule — that
  > the nine-class records "were never committed to prep-network", so the file was the
  > de-facto source of record and changes had to be applied as transforms. It was
  > checked with `git log --all` against a LOCAL clone that was **eight commits behind
  > on main**, and `--all` does not see what has not been fetched. The records had
  > landed in "Nine counties settled, and one classification ladder for the whole
  > state". Two transform scripts and an enrollment cascade were built on that
  > mistake. **`git fetch` first; "not in any ref" is a statement about your clone.**
  `scripts/jhsaa_apply_renames.py` and `scripts/jhsaa_reclassify.py` survive that
  episode as targeted transforms and hold **zero names or numbers of their own** —
  every table comes from `import_jhsaa`, which stays the one authority — but the
  importer is the primary path and a re-import supersedes them.
- **‼️ RIVALRIES — pairs that must NEVER be separated (owner rule 2027-08,
  `import_jhsaa.RIVALRIES`).** A rivalry is a fact about two programs, not about their
  enrollments, so it outranks reclassification, league assignment and playing up alike.
  It NEEDS a rule because a district is `(classification, name)`: once two rivals sit
  in different classes there is no league either could join to be with the other, so
  the split is unrepairable. Condotti Vanguard Academy (1,666) and Romero-Finniski
  (1,526) — both Ashbury, both always Metro League — were split by a 1,638 cut line
  with every individual number correct.
  - **A pair is promoted only if EVERY member clears the cut**, and **the whole class
    is decided BEFORE any of it moves**: checked row by row it splits the pair the
    OTHER way when both qualify, because the first is promoted and the second then
    reads its already-moved rival as no longer being in the source class.
  - **`draw_districts` sorts a pair adjacently AND walks the block boundary past it.**
    Adjacency alone is not enough — the boundary landing exactly between them is what
    split those two on a 7A redraw, with nothing having moved either school.
  - `jhsaa_reclassify.check_rivals` ASSERTS the invariant rather than repairing it: a
    drifted pair means the mechanism that moved them is broken, and quietly pulling
    them back together hides that.
- **‼️ PLAYING UP — a school competes ONE class above its enrollment class (owner rule
  2027-08).** 13 blue-bloods, seeded by `scripts/jhsaa_playup.py` from the archetype
  list with `overrides.set_jhsaa_playup` / `/editor/jhsaa-playup` layered on top, the
  archetype pattern exactly ("yes" promotes, "no" holds, clearing reverts to the file).
  - **‼️ `/jhsaa/programs` IS ONE TABLE, SLICED — the PROGRAM EXPLORER (owner rule
    2026-09, `jhsaa.program_explorer`, `docs/AAR-jhsaa-program-explorer.md`).** Every
    program is ONE ROW — School · Class · Archetype · Talent tier · Plays up — and
    everything else is a way of slicing the rows in the browser: group by (class, tier,
    archetype, play-up), faceted filters that COMBINE (8A+9A × Abysmal/Poor × any
    archetype), a search, and a PERSISTENT multi-selection (localStorage, per browser,
    survives filter changes and every save's redirect) with a sticky action bar — Set
    tier · Set archetype · Plays up · Clear. The single-program editor is a SIDE PANEL
    off a row (the reversible per-save overrides); the tier TABLE is its own page,
    `/jhsaa/programs/tiers` (it defines the ladder, it is not a slice of it).
    ‼️ **NO GEOGRAPHY COLUMNS** (owner: league/county/area are "not relevant
    information" here — class was only ever named to assess play-up and the bands).
    ‼️ **THE ACTION BAR WRITES THE SEED FILES** (`bulk_edit_band_seed`,
    `bulk_edit_archetype_seed`, `bulk_edit_playup_seed` via `/editor/jhsaa-programs-bulk`)
    — the owner starts fresh databases and a per-save override cannot survive that; a
    touched school's per-save override is CLEARED so the row shows what the pass asked
    for rather than an older override winning on read. The panel keeps the per-save
    override for a one-off. This RETIRED the board → type → program directory (which
    obeyed "narrow before you show" and was still tedious: it needed you to know what
    you were looking for) and the paste-school-names forms (a selection is the list).
    ‼️ "Never render the association as a list to scroll" (owner, 2026-08) is NOT
    contradicted: that rule was about a board of ~13 editable ROWS OF FORMS; a
    filterable table you slice to 17 is the opposite of scrolling 860. Former
    (non-sponsoring) programs are behind a "show" switch, not in the default view.
    `archetype_board` / `playup_board` survive as the old boards' read models
    (tests use them) but no page renders them.
  - **‼️ THE PROGRAM COEFFICIENT (owner spec 2026-09, `app/jhsaa_coefficient.py`,
    `/jhsaa/coefficient` on the Rankings sub-rail, `docs/AAR-jhsaa-program-coefficient.md`).**
    A UEFA-style nine-season strength score from ROAD and STATE results only (the
    regular season is never an input), weighted 1.0/0.6/0.3 by recency, **ranked
    within one classification and never across classes** — no "overall" board may
    exist. Fewer than 3 archived seasons in the whole save → seeded at the class Q1
    (a class change is never a bootstrap trigger). ONE pass per season, pure over
    the archive dict, road wins priced by the round's ARCHIVED NAME via `jhsaa`'s
    constants. **It feeds the explorer's Suggested tier** (`jhsaa.suggested_bands`):
    within-class percentile averaged over the sponsored genders, dealt onto the
    non-volatile tiers by ROLL WEIGHT; volatile tiers are never suggested; a class
    with no established program suggests nothing. The tier is still the owner's to
    set — the suggestion is a column and a facet, applied through the ordinary
    selection.
    ‼️ **PRICED BY SIGNIFICANCE, AND THE ROAD MUST NOT IMITATE DEPTH (owner rule
    2026-09, `road_points` / `state_points`).** The first schedule priced every
    road rung at 1, 2 or 3, so ELEVEN rungs AGGREGATED into a number that rivalled
    a real State run — measured on the owner's 2090 girls export, **4.5% of
    ordered pairs had the program with the SHALLOWER State run outscoring the
    deeper one**, and the deepest road haul banked before State was 11 against a
    first-round exit's 4. Owner: the prices "ought to be at levels of significance
    and then cumulative rather than aggregating as if each round is somehow equal
    prior to state." The road still ACCUMULATES; the rungs are GRADED, then
    **HALVED in a second pass** —
    **Areas 0.05 · Sectionals/Wards 0.125 · Regionals 0.5 · Zonals 1 ·
    Epiregional 0.5 · Super Regionals/Semi-State/Semi-Conference 0.25 ·
    Divisionals/Conference 0.5 · Special Challengers 1 · State Specials 0.25 ·
    Metastate 0.5**, and State reads **Parastate 3 · first round 5 · Octofinals 9 ·
    Quarterfinals 14 · Semifinals 22 · Final 42 · Champion 52**, TOC entry 4.
    ‼️ The top was re-priced in the first pass because it was nearly FLAT
    (20 · 22 · 30): reaching the FINAL beat losing the semifinal by 2 while the
    semifinal beat the quarters by 8, so the schedule stopped separating teams
    exactly where the season is decided — and that flatness was what the road could
    still invert. Measured after: **0 inversions in either gender** (from 4.5%
    girls / 5.1% boys).
    ‼️ **THEN: MAKING STATE IS WORTH MORE THAN ANY ROAD WALKED WITHOUT IT (owner
    rule 2026-09, the second pass).** Grading the rungs fixed the ORDER and left
    the SCALE — a legal road chain still reached 4.10 against a State bottom that
    started at 1, so the bottom of the table still measured how a program ARRIVED.
    Every road price is **exactly half** its first-pass value (a uniform scale
    change, so every relative judgement above survives to the bit: recovery below
    the round it answers, the local rungs below one State dual, a Zonal title as
    the road's peak) and the State schedule is lifted by 2, which makes the
    association's boundary ARITHMETIC: **the most a program can score and MISS
    State is 1.80; the least it scores having MADE State is 3.** No route closes
    that, and structurally rather than by arithmetic — **every road win rich enough
    to push a program higher IS ITSELF A BERTH** (a Zonal title, Semi-State,
    Divisionals, a won State Special), so banking one makes you a qualifier and
    takes you out of the comparison. Road ceiling over every route, qualifiers
    included: **2.30** (the clean Zonal + Epiregional road), also under the floor.
    The 3 for a Parastate loss is a **QUALIFICATION FLOOR**, not a
    reward for anything done inside the tournament — the points above it measure
    what a program did after arriving. The lower steps also stopped lurching
    (1 · 2 · 8 was one point then six; now +2 · +4 · +5 · +8 · +20 · +10). Pinned
    by `test_making_state_outscores_every_road_without_it`.
    ‼️ **A ROUTE BOUND MUST BE ENUMERATED AS A ROUTE, AND THE FIRST ONE WAS NOT.**
    That test shipped pinning a hand-assembled 2.05 chain — local rungs + Super
    Regionals + Semi-Conference + Conference + State Specials + Metastate — which is
    ILLEGAL: a Wards WINNER cannot enter the Semi-Conference, which takes Ward
    LOSERS. It was conservative by luck, so the guarantee held without being
    derived. The naive `sum(road_points().values())` is obviously wrong and gets
    caught; a plausible chain mixing two sides of the ladder does not. Enumerate
    routes, and say which ones end in a berth.
    ‼️ **ONE BEST ROAD AWARD WAS CONSIDERED AND REJECTED** (score only a program's
    deepest road accomplishment, ~0-1.5). It needs the coefficient to interpret a
    whole qualification PATH — principal route or recovery, one result chosen —
    which is a new kind of logic for a small distinction, and it drops the owner's
    own rule that road results accumulate. Halving is a scale change and needed no
    new concept. ‼️ It was also proposed with recovery priced LEVEL with a Zonal
    title, which contradicts the rule below; if it is ever revisited, recovery goes
    under the rung it answers.
    ‼️ **`TOC_BONUS` stays 4 through both passes**: champions only, so it can never
    lift a weaker State finisher past a stronger one.
    ‼️ The gaps do NOT widen monotonically (entry→octo 6, octo→quarter 4) and must
    not be asserted to; what is guaranteed is `FINAL − SEMI > SEMI − QUARTER`. ‼️ Recovery rungs are
    priced BELOW the round they are a second chance at — that inequality IS the
    correction, and a ladder of consolation wins must never out-earn winning.
    ‼️ The road bound is a LEGAL PATH, never `sum(road_points().values())`: the
    ladder is a route (Super Regionals takes Regional LOSERS), so the naive sum is
    11.6 and nobody can reach it, while the longest assemblable chain is 4.10.
    Pinned by `test_the_road_can_no_longer_imitate_depth_at_state` and
    `test_every_road_round_the_association_plays_is_priced` — a rung with NO price
    scores nothing and reads exactly like a program that never played it, which is
    what the Metastate did.
    **It is in the research export** (`jhsaa_coefficient.csv`, every JHSAA bundle):
    same memo as the page, `program_id` on the roster identity, the export's SEASON
    year mapped to the archive world-year before it becomes `as_of`, and the
    manifest sentence derives its prices from the module — never retype them.
    Archive path ONLY (an injected season beside a live save must not package
    another archive's standing), and only programs with a `programs.csv` row,
    re-ranked among them — a former sponsor's id would join nothing.
  - **`jh_school`, not `school`**, on every JHSAA POST — `school` is the COLLEGE program
    `_editor_redirect` reads to come back, so a JHSAA name in it sends the editor to a
    school its division has never heard of. The POST routes keep their `/editor/jhsaa-*`
    paths (they are the same writes) and carry `back=jhsaa` (+ `g`) so
    `_editor_redirect` returns to the JHSAA page instead of the college one.
  - **‼️ SMALL SCHOOLS ONLY — `PLAY_UP_MAX_GROUP` 4A and below, enforced at RUNTIME
    (`jhsaa.can_play_up`), not just at import.** The constant lived only in
    `scripts/import_jhsaa.py`, so the rule bound the SEED LIST and nothing else — the
    editor would promote an 8A program into 9A, and a crafted POST anything. It is now
    checked in `plays_up()` (the read, so a stale or crafted row cannot promote), in the
    picker (`playup_board` offers 366 of 857) and in the route. "no"/clear stay legal for
    every school: holding a program in its own class is always allowed.** (owner correction
    2027-08): "play up is for schools at the 4A or under level to play with teams at
    their competitive level, not already big schools". An 8A blue-blood moving to 9A is
    not playing up, it is a big school in a slightly bigger class — and the first pass
    shipped exactly that. 9A's exclusion falls out of the same rule.
  - **‼️ IT MOVES `group`, NEVER `classification`.** `group` is the championship you
    enter — leagues, the ladder, State, All-State; `classification` is how many students
    you have, and `_TALENT` reads THAT (`School.talent_group`). Keyed on `group`, a 5A
    blue-blood playing up to 6A is silently GENERATED with 6A talent: a free roster
    upgrade that inverts the whole choice, since playing up must cost you a harder field.
    Pinned by measurement in `tests/test_jhsaa_playup.py` — hold one in its own class via
    the override and its twelve players come out identical to six decimals. Nothing else
    catches it; the rosters look fine either way.
  - **The LEAGUE moves with the program** (a district is `(classification, name)`, so a
    6A competitor carrying its 5A league name is alone in a 6A district — no league
    season at all), and **all play-ups are placed in ONE pass**: applied per school
    independently, two 8A blue-bloods both picked the same 9A league and took it from 11
    to 13, because neither could see the other. The running count must include the
    play-ups already placed.
  - **‼️ A PLAY-UP JOINS A LEAGUE; IT NEVER CREATES ONE (owner rule 2026-09,
    `PLAY_UP_LEAGUE_MIN` = 6).** SIZE GATES, GEOGRAPHY ONLY ORDERS: a league under the
    floor is not a candidate at all and the program travels instead — "it should never
    invent a one-team or two-team or 4-team or whatever conference … **none of this is
    real so they can be wherever**". If nothing in the class clears the floor the
    BIGGEST league takes it ("just put a team in a bigger league if needed"), never the
    nearest and never a new one. Every live league measures 8-10, so 6 absorbs a lost
    sponsor or two. ‼️ **It is a FLOOR and must never grow a mirror**: `MAX_DISTRICT`
    is deliberately not importable on this path, a league one program larger just plays
    a longer valid double round robin, and `DISTRICT_TARGET` 10 is a drawing guide for
    a fresh map — owner: "the 10 is not a hard cap, it's just a guide, if it needs to
    go bigger it always can."
  - **‼️ A LEAGUE IS ONLY A LEAGUE IF SOMEBODY PLAYS IN IT.** `_compute_playup_league`
    reads `_rows()`, and since `former_school` (2026-08) a program that stops
    sponsoring KEEPS ITS DATA ROW while dropping out of `load_schools` — so a league
    can be fully populated in the rows and completely empty on the field. **Ten are,
    across six classifications.** Counting those ghosts as settled members, the
    placement could put a played-up program into a league with nobody in it, arriving
    at the exact one-team league the bullet above exists to prevent: Copperview (3A,
    sponsors neither gender) is the lone member of Coastal Range League and sits in
    Puerto Alma's own county, so it beat every real 3A league on the county term —
    Puerto Alma played **0-0 in district, 2-12 overall** and was crowned champion of a
    league of one. `_sponsors_any` is the filter, gender-agnostic because the
    placement is (a girls-only sponsor is a real league member). **`load_schools`'s
    sponsorship filter is what makes a program real: anything reading `_rows()` to ask
    who PLAYS — rather than about a school's page — has to apply it too.** ‼️ The
    existing coverage checked only the SEEDED play-ups (six placed on this data), none
    of which happens to sit near a dead league, which is why it shipped; the property
    belongs to the PLACEMENT, so it is now swept over every one of the 373 eligible
    schools. See `docs/AAR-jhsaa-playup-league-placement.md`.
  - **`jhsaa_playup_version()` keys the season cache beside the archetype one**, and
    `jhsaa.reset_schools()` exists because `load_schools` bakes group and league into the
    School objects — `reset_all()` alone does not clear them.
- **‼️ THE PRIVATE-SCHOOL LAYER — VARIED INSTITUTIONAL GRAMMAR (owner rule 2027-08).**
  25 of the most obvious generated-person schools became institutions, spread EVENLY
  across all eight classifications ("about 15-25 institutional private-school names,
  not hundreds" — never a mass rename; 297 person-named schools remain and that is
  fine). The register lives in the MIX — Academy · Cathedral · Prep · College Prep ·
  Catholic · Christian · bare — because a layer built from one template reads as one.
  **Prelate names come from Jefferson's OWN surname pool** (Bishop Valera, Archbishop
  Valois, Cardinal Mercier, Cardinal Echevarria); never coin a fresh surname.
  Archbishop Gregory is an owner mandate. Sinkford is a UU boarding school in the
  Juniper Highlands with an inexplicably serious tennis program, and it exists so the
  layer is not Catholic prep and evangelical academy and nothing else.
  - **‼️ AND STILL NO SUFFIX.** Asked directly whether these keep "High School", the
    owner said no — "you say Archbishop Gregory, I know what you're talking about …
    you don't have to go to school after it". `_SUFFIX_RE` is UNTOUCHED and there is
    no exemption list; the names are simply written bare. Academy, Prep, Cathedral and
    Catholic were never suffixes and survive on their own, which is the whole reason
    the varied grammar needs no rule change. **Prep, never Preparatory** (owner).
  - `MASCOTS`/`COLORS`/`PRIVATE_SCHOOLS` key on the **DISPLAY** name, so a rename
    silently orphans a mascot entry and the school reverts to its source record's
    (`MASCOTS["Oskar Bellini"]` did exactly that). Move the key with the name.
  - **‼️ NAMES ARE THE OWNER'S TO PICK — PROPOSE, NEVER APPLY.** An agent asked
    to find redundant names renamed fifteen programs on its own initiative and
    had to revert all fifteen: "Baptist" and "Jesuit" ARE those schools' names,
    and the owner had not chosen any of the rest. A naming survey is a LIST
    handed back, not a commit. When the owner then names replacements, apply
    exactly those and hold anything that collides rather than substituting a
    guess. ‼️ And answer the question that was asked: the ask was about the
    St./Saint/Bishop register specifically, and the survey returned generic
    near-duplicates instead.
  - **‼️ THE OWNER RENAMES ANYTHING (owner rule 2026-09).** A rule once stood here
    saying a real person's school must never be renamed. It is RETIRED: the map is
    the owner's and any name on it is theirs to change, real person or not. What
    survives is the MECHANICS — a rename must move `MASCOTS`/`COLORS`/
    `PRIVATE_SCHOOLS`/`archetypes.json` keys with it, stamp `source` so the roster
    identity does not move, and record the old name in `former_names.json` — plus
    `OWNER_EDICTS`, which protects names the owner DICTATED, not names that merely
    look like people. An agent still does not rename on its own initiative.
- **‼️ A PROGRAM THAT STOPS SPONSORING KEEPS ITS PAGE (owner rule 2026-08,
  `jhsaa.former_school` / `sponsors_sport`).** `load_schools` filters on the
  `girls`/`boys` flag — correct for every CURRENT-season surface (the directory, the
  leagues, the ladder, the rankings) and it also meant the program page and every
  player page 404'd the moment the flag went off. The archive is untouched by a
  sponsorship change, so the school's state title went on standing on the title board
  and the champions grid with a DEAD LINK under it: the trophies stayed and the pages
  that explain them died. Measured, not theorised.
  - The two views fall back to `former_school`, which builds the School from its data
    row whatever the flag says; `None` still means a name no row carries, which is a
    real 404. **Resolved on READ, nothing migrated** — the same answer a rename gets
    (`world._relabel`), for the same reason.
  - **It opens on the LAST SEASON THEY PLAYED.** The default year is the newest the
    association has archived, which a former program has no row in, so the page would
    render its header over an empty season and read as a bug. An explicit `year` is
    still honoured.
  - `former_school` is deliberately NOT part of `load_schools`: that is the hot path
    (~1,600 roster builds a season) and every caller of it means "the programs playing
    this year". It is a fallback, and the only way a non-sponsor is ever built.
  - Sponsorship is per SPORT — dropping the girls' team leaves the boys' program live.
  - A sponsorship change still redraws the leagues of the classes it touches
    (`scripts/jhsaa_sponsors.py`); that is unavoidable and is the section's own rule.
    An incoming 1:1 replacement is a new row with a new name, so it generates twelve
    new players and inherits nothing — which is what an expansion program should do.
    `tests/test_jhsaa_former_program.py`.
- **‼️ MASCOTS: THE FOREIGN-FAUNA CLEANUP (owner rule 2026-08,
  `import_jhsaa.MASCOT_FIXES` + `scripts/jhsaa_mascots.py`).** An earlier pass was
  asked to forage the world's animals so the state would not be five hundred Eagles.
  It worked at the head of the list and left ~130 programs named after animals no
  American high school has ever used — Muntjac (7), Sitatunga, Bogongs, Serows,
  Saiga, Takin, Markhor, Hamerkops, Kookaburras, Quolls, plus a shelf of foraged
  insects. 134 schools changed, 70 names retired; the head is untouched (Eagles 19).
  - **‼️ THE BAR IS "WOULD A US HIGH SCHOOL PUT THIS ON A JERSEY", NOT "IS IT
    OBSCURE".** The genuinely strange AMERICAN names are the best thing in the file
    and none was touched — Beetdiggers, Cornjerkers, Whistlepunks, Shingle Weavers,
    Highclimbers, Tie Hackers, Gandy Dancers, Cheesemongers, Onion Toppers, Hop
    Pickers, Sugarbeeters, Hardrockers, Orediggers, Lava Bears, Vaudevillians, Poets,
    Pelotaris, Bar Pilots, Fogbells all have real counterparts (Jordan HS
    Beetdiggers, Hoopeston Cornjerkers, Shelton Highclimbers, Bend Lava Bears,
    Whittier Poets, Alva Goldbugs). Local fauna stays too, however unusual —
    Ensatinas, Giant Salamanders, Kokanee, Chukars, Sage Grouse, Rockchucks,
    Skookums, Chinook — because it belongs to this ground. Overlaps are fine and
    expected ("like real life").
  - **Keyed on the MASCOT, not the school**: the offending NAME is what is wrong, so
    one entry fixes every program carrying it and any future import that draws it.
    Each maps to a POOL, picked per school on a stable hash, so seven Muntjac do not
    become seven of anything else — check the script's "names that grew by 4+" line
    after any retune, which is what caught Goldbugs +11 and Hornets +14 in drafts.
  - Per-school OWNER PICKS go in `MASCOTS` (keyed on the display name) and outrank the
    table: Plainfield are the Cardinals, Condotti Vanguard Academy the Valiant.
  - Nothing keys on a mascot string and no archive stores one — it is read live off
    the school row — so this is display-only and cannot disturb a played season.
- **‼️ A JHSAA display rename MUST stamp `School.source`** with the pre-rename name
  (generation keys pids on `source or name` — move the name without it and the
  program gets twelve strangers and archived awards point at nobody), and
  `data/jhsaa/archetypes.json` keys on the DISPLAY name, so its keys move too.
- **‼️ OWNER EDICTS ARE NOT UP FOR REVISION** (`import_jhsaa.OWNER_EDICTS`, 2027-08).
  57 names — schools, towns and two areas — were dictated BY NAME rather than
  arrived at by a generator or proposed by an agent. A later pass may rename
  anything it finds bland; it may NOT "improve" one of these, fold it into a
  naming family, or trade it away to settle a collision. **If one collides, the
  OTHER thing moves.** The list exists because this map has been swept a dozen
  times and the failure mode of a sweep is treating a deliberate name as noise.
  Verified against the data: all 57 are live.
- **‼️ A JHSAA DISPLAY NAME MUST BE UNIQUE — it IS the archive identity.** It keys
  `run_season`'s teams dict, `world_jhsaa_dual.school`, the routes and the pids; two
  schools sharing one name silently merge into one archive slot while the standings
  keep both rows, so a record stops covering the duals played and NOTHING errors
  (shipped once: a split campus's "…Science and Technology North" collapsed to the
  same "Jefferson Science" as its sibling — the collapse now keeps a trailing
  campus qualifier, `import_jhsaa.build` refuses to emit a collision, and
  `test_display_names_are_unique_identities` pins the data).
- **‼️ AND `source or name` — THE ROSTER IDENTITY — MUST BE UNIQUE TOO (2026-08).**
  The display name is one identity; the SOURCE is the other, and it is the one that
  keys `RENAMES` and seeds the RNG that builds a program's players. Two consequences,
  both live faults that shipped:
  - **Two rows sharing one identity string** are two schools that a single `RENAMES`
    entry catches together and that generate the same twelve people. One school kept
    `source: "Wheatley"` from a rename whose source prep-network had since renamed
    away, while a DIFFERENT school was simply CALLED Wheatley.
  - **A `RENAMES` key that is a live school's own name** reaches that school. It lies
    dormant until some school carries the string and fires the day one does — so a
    DEAD entry (key matching neither prep-network nor any school here) is not history
    worth keeping, it is a loaded gun; 16 were removed. Prune them.
  `scripts/jhsaa_apply_renames.py` asserts both BEFORE renaming (`check_identities`,
  `check_rename_keys`) and exits naming the offender. The Wheatley case surfaced only
  because the two then collided on a DISPLAY name; had the targets differed it would
  have been silent.
- **‼️ LOCALITY — the settlement inside the city, and NOT a second city (owner spec
  2026-08, `import_jhsaa.LOCALITIES` → the row's `locality` → `jhsaa.School`).** The
  five big metros carried 28-44 tennis programs each, which no single municipality
  does; in life those schools sit in CDPs, unincorporated places and absorbed towns.
  So `city` stays the metro — every district cut, geography lookup and non-district
  pairing reads it and none of them change — and `locality` names the settlement,
  shown ahead of the city in the address line. Keyed on the DISPLAY name like MASCOTS,
  so it moves with a rename. **Empty means a CORE CITY school**, a real distinction
  rather than a missing value, so there is no default. Localities REPEAT by design,
  within a metro (Natchez Prep and Natchez Cliff) and across two of them; nothing keys
  on one. 121 of 862 programs carry one.
- **‼️ WHO SPONSORS TENNIS IS A MAP DECISION** (`import_jhsaa.EXTRA_SPONSORS` /
  `NEVER_SPONSOR`, applied in `sponsors()` AFTER the draw beside `SUBSTITUTIONS`, and
  to the committed data by `scripts/jhsaa_sponsors.py`). 83 Jefferson towns had a high
  school and no tennis at all while five cities carried 28-44 programs. ‼️ Both tables
  must be applied in `sponsors()` and not only in the transform, or a full rebuild
  silently drops a forced-in school the dice never drew. **A sponsorship change redraws
  the leagues of the classes it touches** and that is not avoidable: a district is a cut
  of a geographic ORDER into blocks of `MAX_DISTRICT`, so there is no seat to slot into
  — measured, every league a new school belonged in was already full at 12 and every
  league with room was elsewhere in the state. The script redraws the affected groups
  through `draw_districts` and checks `MAX_DISTRICT` after, leaving other classes alone.
- **‼️ A SCHOOL HAS THREE IDENTITIES AND THEY ARE ALL `str`** (owner rule 2026-08,
  four faults — `docs/AAR-jhsaa-identity-names-and-redistricting.md`): `source or name`
  is the ROSTER identity (seeds the players and their pids), the DISPLAY name is the
  ARCHIVE identity (keys `world_jhsaa`, the routes), and prep-network's name is the
  SOURCE identity (what `RENAMES` and `AREA_RENAMES` are keyed on). Nothing tells them
  apart at runtime.
  - **A rename must not cost a school its history.** The archive keys on the display
    name at the moment a season was written, so a rename orphans everything the program
    already earned — a 2031 state champion vanished from its own page. Archived seasons
    are RELABELLED INTO TODAY'S NAMES ON READ (`world._relabel`, in `get_jhsaa` and the
    dual rows), never migrated: the archive stays the record of what was written and the
    next rename needs no migration. ‼️ The relabel is KEY-DRIVEN, not a blanket string
    swap — ten former school names are also live TOWN names (Port Veles, Ashbury,
    Telfair, Orellana), so matching on the string alone rewrites addresses. A missed
    shape keeps an old name (a visible broken link); a blanket swap moves a school to
    another town silently.
  - **The alias table cannot be typed** — renaming twice REWRITES the target in place,
    so intermediate names live only in git. `scripts/jhsaa_former_names.py` walks every
    revision of `import_jhsaa.py` and emits `data/jhsaa/former_names.json` (the app reads
    data files, not `scripts/`). ‼️ **A LIVE NAME ALWAYS WINS** (`jhsaa.current_name`):
    a retired name reissued to another program must never serve the wrong record.
  - **A DEAD KEY IS A LOADED GUN, not history.** A `RENAMES` key matching neither
    prep-network nor any school here cannot fire — until some school is named that
    string, which is exactly what "Wheatley" did (one entry reached two schools; it
    surfaced only because they then collided on a display name, and would otherwise have
    had both generate the same twelve people). 16 were pruned;
    `jhsaa_apply_renames.check_identities` / `check_rename_keys` assert it now.
  - ‼️ **A GUARD WRITTEN FROM ONE INCIDENT TENDS TO FORBID THE INCIDENT, NOT THE FAULT.**
    The first version of that check refused any key that was a live school's own name —
    which is the ORDINARY path, since a school never renamed IS its own identity — and
    it blocked four legitimate renames.
  - **A rename table keyed on ANOTHER repo's names is a foreign reference with no
    constraint behind it.** prep-network renamed Mother Lode to Siskiyou Valley and the
    `AREA_RENAMES` entry silently stopped firing; the committed data already held the
    right string, so only a re-import would have shown it. `jefferson_gazetteer.py`
    compares the two area sets on every run and caught it immediately.
- **‼️ REDISTRICTING: LEAGUES REALIGN **AND REBRAND**, AND SIZE OUTRANKS GEOGRAPHY**
  (`scripts/jhsaa_redistrict.py`, owner rule 2026-08). Leagues are cut from a geographic
  ORDER into blocks, which leaves the REMAINDER as geographic leftovers: ten leagues in
  6A/7A/8A spanned over 250 miles, the worst about 400. A block still INHERITS the name
  it most OVERLAPS — a league keeps its historical core, which is what makes most of a
  realignment read as a realignment — but the first version held the names FIXED as an
  absolute, and that is half the rule. Real associations redraw on a cycle and names
  come and go: the OSAA runs a four-year classification-and-districting period, and its
  2026-30 redraw created a brand-new seven-team 6A/5A **Southwest Hybrid** rather than
  merely reshuffling membership. So a class that GAINS leagues draws new names from
  `LEAGUE_NAMES` (the same authority the importer names from, same rules — unused in
  the class, no two sharing a LEADING WORD) and a class that loses them retires names;
  a block with no free overlap rebrands rather than reaching for an unrelated leftover.
  **‼️ AND STRICT GEOGRAPHY IS NOT THE CONSTRAINT** (same rule): distance is a cost,
  not a rule — the OSAA puts Bend's schools in leagues that involve real driving. The
  redraw minimises span, but SIZE wins: a league near `DISTRICT_TARGET` with one distant
  member beats a tight one with six, because **league size IS the schedule**. Assignment
  order is REGRET, not nearest-centroid (which hands one metro every seat while its
  neighbour starves); the floor pass pulls a short league up to strength using its
  NEAREST available member; rivalries are repaired last and outrank geography.
- **‼️ AN AFFILIATE'S LEAGUE CAN BE WRONG WITHOUT THE AFFILIATE BEING THE CAUSE
  (owner rule 2026-08, `scripts/jhsaa_affiliate_leagues.py` +
  `scripts/jhsaa_border_realignment.py`).** The 13 out-of-state affiliates
  (`School.state`) inherited whatever league their donor's classification
  happened to occupy, unchecked against real coordinates. Most were fine —
  measured with-and-without-the-affiliate league span, Baker/Bend/Caldera add
  **0 miles** to their league, Money/Spring Harvest 5 — so **diagnose the cause
  before spending a redraw on the symptom**, same lesson as everywhere else in
  this file. Only Lower Lake (adds 194 mi) and a couple of genuinely
  mis-grouped clusters needed fixing.
  - **"These schools should be together" is usually a GROUP mismatch, not a
    geography problem.** The four Bend schools, the three Wyoming affiliates,
    and eight Emigrant County Jefferson schools were each split across two
    `group`s — a league is `(classification, name)`, so schools in different
    groups cannot share one however close they stand. The fix is a `group`
    override, **never `classification`** (which stays the talent/enrollment
    basis `_TALENT` reads — moving it would hand a relocated school a free
    upgrade instead of a harder field it plays UP into and earns, same
    distinction as `PLAY_UP`/`COMPETITIVE_MOVES`).
  - **Filling a vacated league from the nearest Jefferson pool is not always
    the cheapest fix — check whether the displaced schools can be THEIR OWN
    league first.** Backfilling costs one displaced Jefferson school per
    vacated seat; the Emigrant County eight, grouped together instead, needed
    zero. A cluster that was dragging two different leagues to 400+ miles is
    usually tight *among itself* — that's the whole reason it was dragging
    both leagues wide.
  - **Reclassification is explicit, not a `play_up` flag**, when the owner
    says so: Lower Lake's `classification`, `group` AND `enrollment` all moved
    together (the `COMPETITIVE_MOVES` idiom — the number follows the decision).
  - **A revived EMPTY league is a free seat, not a new invention.** Sunkist
    League (8A) and Sage Plains League (Group 1) were both down to a single
    `RETIRE_AND_REPLACE` donor row sponsoring nothing (kept per
    `former_school`) — reviving them to hold a relocated cluster costs no new
    league name and no `MAX_DISTRICT` pressure elsewhere.
  See `docs/AAR-jhsaa-affiliate-league-geography.md`.
- **‼️ `MAX_DISTRICT` (12) IS A CAP, `DISTRICT_TARGET` (10) IS THE SIZE** (owner rule
  2026-08). `draw_districts` took `k = ceil(n / MAX_DISTRICT)` — the FEWEST blocks that
  fit under the cap — which quietly turned a ceiling into a target: every class packed
  its leagues to 11-12 and the cap became the design. Owner: "no conference should be
  over 12 teams like I said before, with 40 teams there's no reason for some weird cap
  on districts when smaller ones (around 10 teams) would be fine." `import_jhsaa.
  district_count(n)` is now the ONE authority on how many leagues a pool wants — aim at
  ten, never exceed twelve — and both the importer and the redistricter read it. A class
  is redrawn whenever its league count no longer matches it **in EITHER direction**: the
  old condition was "does it still fit under the cap", which only ever fires on GROWTH,
  so the class a realignment takes schools OUT of kept whatever leagues it had at
  whatever sizes were left. Every class now runs 9-12.
- **‼️ THE 2033 2A/3A REALIGNMENT — a RECLASSIFICATION, not a competitive move**
  (`import_jhsaa.RECLASSIFY_TO_2A`, owner rule 2026-08). 2A carried 63 programs to 3A's
  125, so 3A crowned from 40 and 2A from 24 — and 2A was the class the 1A/2A split was
  meant to leave viable. 32 named schools moved down; 2A is 95 programs in 10 leagues
  with a 40-team field, 3A is 93 in 9, 1A is untouched. **It moves `classification` AS
  WELL AS `group`, and that is the whole distinction from `COMPETITIVE_MOVES`**:
  `_TALENT` generates from `classification`, so a school moved on `group` alone keeps
  its old class's players — right for a program petitioning down on RESULTS, wrong here,
  where the association is saying these schools are 2A-SIZED. They are: every one
  already sat inside 2A's committed enrollment band (306-375 against 86-431), so nothing
  needed scaling. It is a NAMED TABLE rather than a moved cut line because the owner
  named the schools — a line at ~380 takes a different 32 (3A's smallest is 303 and
  stays 3A), and the association's judgement is the input, not a threshold
  reverse-engineered to approximate it. Keyed on the DISPLAY name (everything else in
  `reclassify()` is on prep-network's canonical name), and it runs LAST, because every
  school it names sits above `PROMOTE_2A_ABOVE` and would otherwise be promoted straight
  back.
- **‼️ THE COLUMBIA GORGE DISTRICT AND COLUMBIA RANGE LEAGUE ARE 1A (owner rule
  2026-09, `scripts/jhsaa_columbia_to_1a.py`).** Both 2052 affiliate leagues (18
  sponsoring programs plus the dormant Nixyaawii row, Mt Jacqueline included)
  reclassified DOWN from 2A as INTACT leagues — a district is `(classification,
  name)`, so the names travelled with the rows and nothing was redrawn (1A 7→9
  leagues, 2A 10→8, both what `district_count` wants). A RECLASSIFICATION, the
  Lower Lake idiom: `classification`, `group` AND `enrollment` moved (all but Mt
  Jacqueline already sat inside 1A's band). These leagues are not in the
  importer — they exist through the 2052/affiliate/border scripts — so replay
  this script after those on a re-import.
- **‼️ RECLASSIFICATION IS A FOUR-SEASON CYCLE, RUN FROM A BUTTON (owner spec
  2026-09, `app/jhsaa_reclass.py`, `docs/DESIGN-jhsaa-reclassification.md`,
  `docs/AAR-jhsaa-reclassification.md`).** At week 0, every `cycle` archived
  seasons, `advance_week` HOLDS on a proposal (`jhsaa_reclass_pending`, the
  fall-portal pattern) until it is committed or dismissed on
  `/jhsaa/reclassification`; "Run now" opens it off-cycle. Geography first
  (Group territory is the five eastern areas + the approved 1A repatriation
  areas; ladder schools NEVER enter the Groups on territory — Baptist, Mater Dei
  and Minnesota City were moved out in 2046 and stay out — EXCEPT the owner's
  two join tables (2026-09): `GROUP_JOIN_AREAS` (Blue Mountain Country, Columbia
  Gorge — every ladder class joins) and `GROUP_JOIN_SCHOOLS` (Canal View by
  name; its 44 Boise Frontier neighbours stay). Both editable on the page; a
  joiner's area counts as territory after, so it is never bounced back), then ONE sort per pool
  (9A-5A, 4A-1A, Groups) on `effective_size = enrollment + success − futility`,
  cut into EQUAL bands. **NO one-class-per-cycle guard** (owner: an agent added
  one and it was withdrawn). School-level, both genders, always. A commit moves
  `classification` AND `group` on the seed file (band era: only roster depth and
  the championship entered change), pops moved schools' `play_up`, redraws the
  touched classes' leagues through `app/jhsaa_districting.py` (the script's
  clustering, moved; positions from `data/jhsaa/coords.json`, bank and constants
  from `data/jhsaa/districting.json` — asserted equal to the importer's), and
  records every move with its evidence in `world_jhsaa_reclass_move`. The 2046
  "never cut-line rebands" note is SUPERSEDED. `tests/test_jhsaa_reclass.py`.
  ‼️ **THE CYCLE KNOWS 10B/11B — A FOURTH POOL, AND PRIVATES ARE CONTAINED IN IT
  (owner rule 2026-10, `rc.POOL_N` / `_cls`).** The cycle predated the Non-Public
  classes and pooled every private by its `classification`, so a private read as a
  7A on the page, was proposed into 6A, and the ledger said it changed class while
  its championship never moved ("realignment just doesn't recognize 11B and 10B").
  Like the Groups, the privates are their own pool: pooled by `group` (never
  classification or area), sorted against privates only on the same effective size,
  cut into two equal bands, moving between 10B and 11B or not at all;
  nothing is pinned by name (`NONPUBLIC_PLAYUP` is empty, owner rule 2026-10).
  `_move` on a Non-Public class touches
  `group` ONLY — a private's `classification` (roster depth, the early-participation
  gate, its old league) is never the cycle's to move. `_cls(r)` is the one reader of
  "which class does the cycle sort this row in"; every count, snapshot, `reapply`
  check and ledger line goes through it (`ALL_CLASSES` = `GROUPS` + `NONPUBLIC`).
  ‼️ **THE CUT SEEDS A PRIVATE ONCE; THE CYCLE MOVES IT AFTER.** `ensure_nonpublic`
  re-cut every private to the 550 rule on EVERY load, which undid each committed
  10B/11B move the next time the file was read — it now places only a private found
  in a PUBLIC group (and re-cuts everything under `force`, the script's path).
  ‼️ **A DISMISSAL CLOSES THE CYCLE** (owner: "dismissing doesn't make it not fire
  again"): `last_cycle_year` reads committed OR dismissed, so Dismiss means "skip
  this cycle" and the next is due `cycle` seasons later; `jhsaa_reclass_enabled`
  (the Coefficients form's checkbox) is the kill switch — off, nothing is ever due
  and the advance never holds, while "Run now" still opens one by hand.
  ‼️ **A FOLDED LEAGUE'S NAME IS RETIRED FOR GOOD**: `redistrict` excludes every
  `consolidated_leagues` name from the bank — handed out again by a redraw, the
  load's fold took it straight back and the committed map and the loaded map
  disagreed on two leagues.
  ‼️ **THE HISTORY IS AN INDEX PLUS ONE CYCLE, AND A FILE (owner rule 2026-09).**
  A cycle is ~400 moves; `/jhsaa/realignments` lists cycles (`rc.cycle_index`,
  counts only) and renders ONE (`rc.cycle`, `?cycle=<season>`, newest by default)
  with the moves folded — never every cycle's moves stacked, which "will not
  survive a 2nd realignment". Every commit also writes
  `data/jhsaa/realignments/<season>.json` + `.md` and regenerates `LEDGER.md`
  from the cycle files (never appended), and the research export carries
  `jhsaa_realignments.csv` (every cycle, gender-blind, archive path only) — the
  owner tracks class changes with a model across seasons from those, not from
  the page.
  ‼️ **THE MAP OUTLIVES THE SEED FILE (owner incident 2026-09).** A committed
  cycle rewrote `schools.json`, a code update brought the checkout back to the
  repo's copy, the lab database kept the cycle, and the next season played on
  the old map with nothing raised. The commit snapshots the whole post-commit
  map on the cycle row (`data["map"]`) and `jhsaa._rows()` re-applies it — in
  memory and on disk, one read-only query per cache fill — whenever a moved
  school still sits in the class it left (`rc.reapply`; a legacy cycle is
  reconstructed from its rows + the seeded redraw). `advance_jhsaa_lab` holds on
  a pending/due proposal (`ReclassHold`) exactly as `advance_week` does; the
  cycle records `first_season` (a lab world's is one later than a college
  world's). After a commit the owner still has to `git add` the seed file and
  `data/jhsaa/realignments/` for them to survive a fresh checkout.
- **‼️ `COMPETITIVE_MOVES` is the mirror of PLAY_UP** — a program may be placed BELOW its
  enrollment class when it cannot compete where enrollment puts it, and the ENROLLMENT is
  scaled to match rather than the other way round (the numbers are fictional; the number
  follows the decision instead of blocking it). Like play-up it moves `group`, NEVER
  `classification`: keyed on `group` a demoted school would also be GENERATED with the
  weaker class's talent, turning a fairer field into a self-fulfilling collapse.
- **‼️ WHERE A SCHOOL IS: `docs/GAZETTEER-jefferson.md`, generated by
  `scripts/jefferson_gazetteer.py`.** Read it before working on a school. The
  geography is REAL — each fictional county stands on a real one in southern
  Oregon / northern California / northern Nevada / western Idaho and every town has
  real coordinates — so bearings and distances are answerable, and are COMPUTED in
  the document rather than asserted (a hand-written "X is in the south" rots the
  moment a county moves). Four layers that are not interchangeable: **area** →
  **county** → **town** (`city`) → **locality** (a settlement INSIDE a big city). A
  DISTRICT is a fifth thing and is NOT geography — drawn per classification over a
  geographic order and named from an independent bank.
  ‼️ prep-network has its own, richer gazetteer, but under ITS names — which is
  exactly why one was needed here; a reader looking a town up there will not find
  what the app shows. The generator asserts the two AREA sets agree on every run,
  and that check immediately caught a dead `AREA_RENAMES` key: prep-network had
  renamed Mother Lode to Siskiyou Valley, so the entry no longer fired and a full
  import would have emitted the wrong area name for Southern Jefferson. Nothing
  else could have shown it — the committed data already held the right string.
- **The mapping prep-network carries is generated too** —
  `scripts/prep_network_name_map.py` writes `docs/JHSAA-name-map.txt` into that repo.
  Run it beside the two above after any rename batch.
- **The current name list is GENERATED, never hand-kept** — `scripts/jhsaa_name_list.py`
  → `docs/JHSAA-school-names.txt`. Renaming is an ongoing owner pass, so a typed list is
  stale the moment one lands. It groups by city and leads with the NEAR-DUPLICATES,
  because a name is a problem when it fails to DIFFERENTIATE, which is a property of a
  pair. ‼️ A compass point on the CITY's own name (Belmonte North) is how real districts
  name schools and is deliberately NOT the target; the fault is the same words plus a
  word carrying no identity (Harrow Works beside Harrow). Re-run after any batch.
- `flavor._HS_SUFFIX` (the no-list fallback) says "Day", never "Day School".

## ⚠️ THE MENU BAR IS THE ONLY WAY AROUND (owner brief 2027-01, `server.NAV_GROUPS`)
The game ships only as a desktop program: the window has no address bar and no
browser buttons. The map is `docs/information-architecture.md`; the story is
`docs/AAR-menu-bar-desktop-getting-around.md`. The model is the one the owner approved
for Viperball (Tony La Russa Baseball's one bar of named menus, plus an always-present
play button), with the rules of the owner's Scrumptious UI guide (`scrumptious-ui` on npm).
- **One row, on every page**: Back, Forward, the court mark (title screen), the menus,
  the division picker, the date, THE play button. Do not bring back a second row, the
  hover-only menus or the drawer with its three-line button. **Words, not signs**: no
  arrows, carets or chevrons anywhere in the bar.
- **A screen with no parent record must be in a menu**, or nobody can reach it. Search
  was a field the bar dropped at the 1220px desktop window; Polls, the portals, Job
  offers and Plan schedule had no way in. `tests/test_menu_bar.py` pins them.
- **‼️ `{% block title %}` HOLDS WORDS ONLY.** `base.html` prints it into `<title>` and
  two social-card attributes. The fall portal's pro table was pasted into it, so the
  table drew twice ABOVE the bar and pushed the bar and Commit 1,850px down: the
  season could not be moved on. Nothing raised. Render a page after moving a block.
- **The play button never points at the page you are on.** During a hold it opens the
  review; on the fall portal page it commits. After a step you stay where you were
  (`back=1`). **A page in a menu is open all year**: the fall portal is read-only
  outside its week and `fall_portal_commit` refuses a late commit.
- **An error is a screen too** (`error.html`, in the shell, with Back). Never `abort(404)`
  for "this league has not been started": send the player to the page that starts it.
- Check at **1220 by 752** (the window) and 800 by 540 (its minimum), not 1440.
- **A long page is split by the QUESTION, never drawn whole.** Six pages ran 12,000 to
  50,000px and now show one part at a time, each with its own address: the coach
  directory and a recruit's match record are fifty a page on the server; the school
  directory shows one county, class or letter (its search box must still reach EVERY
  program); the program explorer draws fifty rows while its filters and Select all act
  on every match; the guide shows one chapter by the page's own `#address`. **A page
  that builds a `Page` loops `p.items`**: Transfer targets looped the whole list beside
  its pager. A single fifty-row table stays whole.
- **The high school section's rows fit one line each at 1220px**: eleven tabs (Players
  holds Mismatches, Lineup Lab and Cohorts on a sub-rail; Realism is on the Rankings
  rail) and no sub-rail label may break inside itself. Adding a tab or a rail entry
  means measuring the row, not assuming it fits.

## ⚠️ The title screen and the waiting pictures (`/title`, `static/photos/`)
The desktop game opens on `/title` (picture, name, Continue / New game / Save a
copy). The cold-start loader and base.html's loading overlay show the owner's
pictures from `app/web/static/photos/` — every file in the folder is used, so a new
picture needs no code. `--font-wordmark` (PP Pangram Compressed, owner's pick) is
the game's name face. See `docs/AAR-title-screen-and-waiting-pictures.md`.
- **A page that must answer while the league is cold cannot use `render_template`**:
  the context processor builds the shell and reads the world. `/title` renders via
  `app.jinja_env.get_template(...).render(...)`.
- `title` and `export_db` pass through `_prime_world`'s cold branch, BELOW the
  JHSAA-only check (same ORDER rule as the `/jhsaa` bypass). Opening the title
  screen starts the background warm.
- The pictures, the court mark and the face are the owner's choices. Do not swap
  them or add a tagline. Credits live on `/credits`, never on the logo or as a
  footer line.
- **White type over a picture always sits on dark glass** (the title column, the
  loader and overlay message boxes). A gradient shade read fine on dark pictures
  and failed on bright ones; do not go back to one.
- **Credits, copyright and the desktop version come from `about.json`** (repo
  root). `/credits`, the Mac About panel (`Credits.rtf`) and the Windows file
  details are all built from it by `desktop/about.py`; the version is the build
  date plus build number. Edit that file, never the template. The wording of the
  owner's credit is the owner's: do not write one for them.
- Both desktop workflows build on every push to main and replace the public
  downloads (`windows-beta-1`, `mac-beta-1`). The website is offline (owner,
  2026-12): `deploy.yml` runs by hand only.
- **The desktop game's first screen is `desktop_game.picker`, in the game window —
  never a native dialog.** College or High School must be chosen before any game
  module is imported (mode and save are process-wide), so the chooser is a tiny
  stdlib server over the bundled static files; `play()` then starts the chosen
  game and points the same window at it. It was an osascript/tkinter prompt in
  front of the window, and the owner got a system box where a title screen belonged.

## Other notes
- **‼️ STYLE MATCHUPS ARE A CROSS TERM ON A SEMANTIC STYLE PLANE, IN BOTH FIDELITIES
  (owner rule 2026-09, `engine.fast.style_vector` / `style_edge`,
  `docs/AAR-style-matchup-cross-term.md`).** `play_style` was a label the engine never
  read as a matchup: the fast model's serve/return/rally lanes are LINEAR, so at equal
  overall every style-vs-style cell measured 47-52% — and no cluster shift could fix
  that (a transitive ranking cannot make A > B > C > A; the `_pair_synergy` lesson).
  Now each player is a point on a plane — X = defence (return + movement) vs serve,
  Y = net vs baseline, over attribute-cluster deviations — and the edge is the
  antisymmetric product `y_a·x_b − x_a·y_b`: zero-sum in a match, zero-mean over a
  league, faded to zero as the overall gap reaches `style_fade` (~9 OVR). A style
  beats every style within a half-turn BEHIND it, so the whole set is ONE rotation:
  counterpuncher 0° · junkballer ~51° · all_court ~103° · serve_and_volley ~154° ·
  serve_first ~206° · aggressive_baseliner ~257° · pusher ~309° (seven shaped styles
  evenly spaced; `balanced` at the origin, neutral). On the four cardinals that is the
  owner's rotation — counterpuncher > aggressive_baseliner > serve_first > all_court >
  counterpuncher — with opposites even.
  - **‼️ EIGHT STYLES, WEIGHTED DRAW, ERA-GATED.** `development.STYLE_DRAW_V2` adds the
    styles real tennis has always had — serve_and_volley, pusher (the heavy-defensive
    moonballer), junkballer (slice, drops, lobs) — drawn weighted (`rng.choices`, ONE
    draw like `rng.choice`); `STYLES_V1` is the flat five every archived JHSAA roster
    carries. `_STYLE_BIAS_V2` places each style at its angle (a sixth `touch` cluster
    for the junkballer's tools). JHSAA cohorts regenerate from seed → `jhsaa.style_era()`
    gates the whole v2 draw+table (`generate_prospect(shape=)`, in `ERA_SETTINGS`);
    college/pro rosters are persisted, so no gate there. Nothing in the UI names a
    style; the research export's `style` column carries the new labels.
  - **‼️ THE STYLES MUST STAY EVENLY SPACED.** With four cardinals at 90° and the three
    added styles squeezed between two of them, serve_and_volley/serve_first sat at
    59-61% against the field and counterpuncher/pusher at 40% — a rotation is only
    fair when every style has the same number behind it as ahead. Check
    `scripts/style_matchup_calibration.py --angles-only` after any table edit; the
    realised angle drifts +5-10° in Y from the net-specialist roll, so aim low.
  - **‼️ NET PLAY IS PRICED IN SINGLES POINTS NOW** (`engine.rally` `approach_base` /
    `net_slope`, `Player.net_game` / `approach_game` / `passing_game`). Seven of the
    49 attributes counted toward the grade and decided nothing in a singles point, so
    any net trade was a free singles upgrade for the net− styles (all_court measured
    39-47% at ZERO cross term). A rally now goes to the net at a per-player rate and the
    exchange is `net_game − passing_game` as DEVIATIONS from each player's own rally
    level — read raw it lifted the favourite ~4 points across the 3-12 OVR bands and
    re-steepened the calibrated curve. Approach counts land in `PlayerStats.net_points`
    / `net_points_won` (`npt`/`npw`). The fast model's rally composite carries 10% net.
  - **‼️ THE COLLEGE SEASON RUNS THE POINT ENGINE**, so the term is wired FOUR places
    with their own dials: `fast.TUNE["style_k"]`/`d_style_k` (+ the HS profile's),
    `rally.TUNE["style_k"]`, `doubles.TUNE["style_k"]`. Calibrate with
    `scripts/style_matchup_calibration.py` (`--fidelity full`, `--doubles`, `--k 0` for
    the "strength vs field" line). ‼️ **THAT LINE IS A READOUT, NOT A TARGET (owner rule
    2026-09): "imbalances are good, that is REALISTIC — stop trying to optimize against
    some play styles working better than others."** Net- and serve-built shapes convert
    a few points better in the point engine (all_court/serve_and_volley ~55, the
    defensive styles ~46 at zero cross term) and that stands; a player's ATTRIBUTES are
    what mitigate it, ceteris paribus, and nothing else should. Do not retune
    `net_slope` / `serve_plus_swing` / the shift rows to flatten it.
  - Synthetic `random_player`s have no rich table, sit at the origin and are net-neutral
    — every pre-existing engine test is byte-identical.
  - **‼️ STYLE IS COMPOSITIONAL: PRIMARY + SECONDARY TRAIT (owner rule 2026-09).** A
    player is one of the eight primaries plus, ~60% of the time, one `style_trait`
    (`development.TRAIT_DRAW_V2`: net_rusher · chip_and_charge · first_strike · grinder ·
    retriever · heavy_topspin · flat_hitter · slice_specialist · return_specialist ·
    big_server; else `none`) — "aggressive baseliner + net rusher", never a 25-bucket
    label. A trait does TWO things: `_TRAIT_BIAS` shifts the clusters (half a primary's
    size, summed with the primary's before the one normalisation, so it MOVES the
    player on the plane), and `_TRAIT_TENDENCY` / `_STYLE_TENDENCY` set engine
    TENDENCIES summed onto `Player.tend` (`development.tendencies`) — behaviour, read by
    `engine.rally` only (`TENDENCY_KEYS`: approach · sv · chip · strike · grind · cover ·
    slice · retspec · bigserve · topspin). Every tendency term is a DEVIATION or a
    matchup, never a level bonus, so the favourite-rate curve holds; `tend_share` only
    tilts how a won point is LABELLED (winners/errors). The pairs the owner named apart
    behave apart: counterpuncher redirects (grind 0.25), grinder refuses to miss (0.6);
    aggressive_baseliner sustains (strike 0.3), first_strike ends it (0.6); all_court
    adapts (approach 0.06), net_rusher seeks the net (0.12); serve_first's serve creates
    an edge (bigserve 0.15), big_server's wins the point (0.5), serve_and_volley's is the
    way in (sv 0.30). `serve_plus_swing` prices the RETURN in the rally (deviations) —
    without it a return-built player measured ~44% against the field. The fast model
    reads the trait only through the plane. v1 cohorts carry `none` (gated with the
    table); the research export carries `style_trait` beside `style`.
- **‼️ FLIGHT EFFICIENCY — `/jhsaa/flights` and the sidecar's `metrics/flights.html`
  (owner request 2026-09, from the 2083 export audit).** One row per program and
  flight: actual win rate beside the rate the two sides' grades predicted, and the
  difference, with who held the flight most. In the game (`world.jhsaa_flight_
  efficiency`) the expectation is a logistic on the OVR gap plus home court FITTED on
  the season's own varsity flights, rosters rebuilt to resolve the archive's names (the
  `jhsaa_gap_bands` idiom: ~20 s cold, behind `_jh_deferred`, memoised in
  `_flighteff_cache`, never on the request thread). In the sidecar
  (`ability.flight_table`) it is the same fitted `WinCurve` the Talent view uses, kept
  at the flight. ‼️ A row of 25-35 matches has a ~9-point standard error and a season
  is thousands of rows — the pages say so, show N, and default to a 10-match floor;
  a program moving the same way across several flights is the credible case.
- **⚠️ TOSS flight weights are PER-DIVISION, and there is NO fallback (`app/rating.py`)** —
  the dual is per-division, so the weight table is too: `rating.DIVISION_WEIGHTS` has one
  per format and `weights_for(division)` raises on a division nobody has weighted. The
  module-level `FLIGHT_WEIGHTS` is the engine's CLASSIC 6+3 (cups, tests, bare calls) —
  **not** what D1-D4 play; never let a division fall back to it. `_flight_score` raises on
  an unrecognised flight for the same reason: a missing weight is a missing DECISION, and
  the caller must stop rather than be served a number nobody chose. This is not
  hypothetical — a `.get(slot, 0.3)` default was **26% of a D1 dual's flight weight** for a
  release, with #10 singles counting **1.5× #6**, so the index ran backwards across the
  bottom half of every D1 lineup while nothing errored. If you add a division or change a
  dual's shape, add its table. See `docs/AAR-toss-per-division-flight-weights.md` (and
  `docs/BLOG-toss-in-a-third-format.md`). **Validate a rating change on the SEEDS, not the
  cutline**: `committee_seed_score` is only 45% Power Index rank, so that inversion moved
  92% of D1 programs and 61% of the field's seeds while changing tournament membership by
  exactly one team — checking who made the field would have called it a rounding error.
- **Coach development multiplier is STRONG (±30%) and anchored on the OBSERVED
  score band (owner rule 2027-07)** — `coaches.development_multiplier` maps
  development_score 35..65 → 0.70×..1.30× growth in `world.developed_rosters`.
  Generated scores cluster ~40-65, so anchoring on the theoretical 20-80 scale
  compresses the real spread to ~±12% and silently reverts the owner's choice —
  don't "fix" the anchors back. Juniors and pro decline stay coach-free. See
  `docs/AAR-coach-development-growth.md`.
- **Postseason lineups are strict best-six (owner rule 2027-07)** — CT/NCAA duals
  field the healthy top six by results STR, no rotation/resting/coach noise
  (`coach_lineup best_six`); ITA events deliberately KEEP rotation (everyone
  plays). See `docs/AAR-postseason-best-six-lineups.md`.
- **D3/D4 play "play-play" — every match finishes (owner rule 2026-07)** — D3/D4
  **regular-season + ITA** duals play ALL singles to completion instead of
  abandoning dead rubbers at the 4-point clinch (`simulate_dual play_all`, gated
  in `season.dual_between` on both-D3/D4 + `not best_six`). Real ITA D3 format;
  the point is fuller player stats for portal/move-up. It NEVER changes the winner
  (4th point locks it; loser caps at 3) — only fills the margin, so a D3 dual
  showing **6–2/7–0 is correct, not a bug**. D1/D2 and D3/D4 **postseason** keep
  clinch-play. See `docs/AAR-d3-d4-play-play-format.md`.
- **NCAA bracket is TRUE-SEEDED (owner rule 2026-07): no conference separation** —
  the draw is never rearranged to keep same-conference teams apart, for BOTH genders
  and every division. `_pair_penalty` deliberately has no same-conference term; do
  not add one back. Only rematch and AQ-vs-AQ avoidance shape the draw. See
  `docs/AAR-true-seed-no-conference-separation.md`.
- **The NCAA field is SELECTED ONCE AND LOCKED (`ncaa_draw`) — never re-derived** —
  the seeds and the four S-curve regions are the same computation, so anything that
  moves `committee_seed_score` moves teams between regions. The field used to be
  recomputed on every read while one input (`team_form`) counted the very bracket it
  was seeding, so the labels drifted mid-tournament: 67–80 of 96 seed positions moved,
  most duals showed no region and some teams no seed at all (the bracket itself was
  always correct — only the labels lied, which is why it hid for so long). Never feed
  `committee_seed_score` anything outside `SEED_ROUNDS`, and read the field back from
  the lock (`_load_draw`) instead of re-selecting. The bracket page is a real
  elimination tree positioned SERVER-SIDE (`state._bracket_canvas`): cards and the SVG
  elbows share one coordinate system, so never "fix" bracket alignment in CSS — resize
  through that function's `card_w`/`card_h`/`gutter`/`leaf_gap`. See
  `docs/AAR-ncaa-bracket-region-drift.md`.
- **ONE bracket surface — the Preseason NIT draws on the NCAA's tree** — a Kickoff site
  is a region ladder and the Team Indoor is the draw they feed, so `/season/ita` and
  `/ncaa` share `_bracket_canvas`, `templates/_bracket.html` (the `brk_row`/`brk_canvas`/
  `brk_toolbar`/`brk_script` macros) and the `.brk-*` block in `static/css/bracket.css`.
  Don't fork the markup for a third bracket — import it. NIT seeds are read back off the
  PERSISTED DRAW (sites pair 1v4/2v3; the Indoor uses `bracket._seed_positions`), never
  re-derived from `_ita_ranking` — that's a live Power Index, so re-reading it would
  relabel a week-1 bracket all season, exactly the drift above. See
  `docs/AAR-preseason-nit-bracket.md`.
- International roster share is by division + gender + academics + a coach dice roll;
  academics damps it (academic schools are US-heavy). See
  `docs/AAR-base-roster-nationality-by-level.md`. Tuned for playability, not 1:1 realism.
- **‼️ THE INTERNATIONAL ROSTER CAP IS A PER-SAVE SWITCH, OFF BY DEFAULT (owner request
  2026-12, `worldconfig.intl_cap_*`, `docs/AAR-international-roster-cap.md`).** Modelled on the
  Protect College Sports Act's 20%, with the size editable on the World page (`/world/intl-cap`).
  On, no team carries more than `ncaa.intl_limit(size, share)` internationals (rounded down,
  never below one; 0% is a ban), read on the roster the rollover GUARANTEES (the lineup floor
  `refill_walkons` tops up with Americans). It is checked in every pipeline the service-academy
  gate covers (recruiting drip + decommits via `market["intl_avail"]`, year-end portal, fall
  portal `deny`, coach followers, `_normalize`, pool walk-ons, auto-gen walk-ons) and enforced at
  every rollover by `world.enforce_intl_cap` — no grandfathering: each roster keeps its BEST
  internationals and the rest relocate to a program with room or leave the sim. Read the share
  ONCE per operation (`worldconfig.active_intl_cap()`, None = off, every helper then admits
  everyone); `advance_week` warms it before any transaction. US territories (PR, USVI, Guam,
  American Samoa, N. Mariana Is.) are DOMESTIC (`ncaa.US_TERRITORIES`), whether a player
  carries US + a territory flag or the bare code — owner correction 2026-12. Hand-picked portal/pro moves are
  not gated (owner god-mode) — the next rollover brings that roster into line. Programs never
  close, so the sim shows talent dilution, not folding.
- **Service academies are US-citizens-ONLY — a HARD gate, not a low share (owner rule
  2026-07)** — `ncaa.SERVICE_ACADEMIES` (Army, Navy, Air Force, Coast Guard, Merchant
  Marine) can NEVER roster an international, through ANY pipeline: base roster, recruiting
  drip, fall/pre-season/year-end portals, `_normalize`, coach carousel, pro free agents,
  walk-on fill. Every path calls one authority (`ncaa.admits_nationality` /
  `blocked_schools_for`); if you add a pipeline that places a player at a program, wire it
  too. The Citadel/VMI are state military colleges, NOT federal academies — deliberately
  ungated, don't add them. The `/editor` move is the owner's god-mode and stays ungated.
  See `docs/AAR-service-academy-us-only-rosters.md`.
- **The hosted Clinch Report (`/clinch/`, `app/clinch.py`) is a STATIC SITE rendered
  once and never follows the world.** The rebuild form is `/clinch/manage` ("Rebuild
  Report" under Tools; the hosted site's masthead links back to it via
  `render.build_site(manage_url=)`), and the form states how many seasons the rendered
  window trails the world. After the first build nothing linked to that form and the
  report froze at its first season (owner, 2026-09) — any surface that renders a
  snapshot must carry its own way back to what refreshes it.
- Pre-existing test fragility: `test_roster` `strong > weak` is a borderline
  calibration check that can flip with RNG shifts — investigate, don't blindly edit.
- Run the full suite with `python3 -m pytest -q` (≈10 min).
