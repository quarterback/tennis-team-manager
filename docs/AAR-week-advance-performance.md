# AAR — Week-advance performance (college world)

## What was wrong

Owner report: "the lags are oppressive… absurd how long it takes to get through
any semblance of a week." Measured on a fresh four-division, both-gender world
(the owner's setup), unmodified:

- **First advance (week 0): 272 s.** Later early-season weeks: 10–13 s each, and
  rising with the week number.
- A standalone single-universe season advances a week in 1–2 s and one full
  singles match costs 1.7 ms, so the engine's raw speed was never the story.

Two different problems, found by profiling the real `world.advance_week` path
(`cProfile`, advances 3–7, then the first advance on its own):

**1. Weeks 2+ spent ~96% of their time outside tennis.** `simulate_dual` was 7 s
of 189 profiled seconds. The rest:

- `world.developed_rosters` (52%) deep-copied every player in the world and
  **replayed weeks 0..N of development on every advance**, so week N cost N
  weeks and a season was quadratic.
- `Prospect.current_overall()` built a `PlayerAttributes` (51 clamps into a
  fresh dict) on every call: ~1M calls and 58M `clamp_grade` calls in five
  advances.
- `Prospect.scouted_read()` seeded two Mersenne Twisters from strings per call
  (1.17M seedings) to read two numbers that are constants of the seed string.

**2. The first advance really is tennis** — 3,013 cross-division duals, 4.4M
points — and the point engine re-derived match constants on every point: a
doubles pair's whole `rating` 1.2M times, 67M attribute-basket reads, the style
edge / tendency terms / end shares / ace and serve-in odds once per point each.

## What changed

None of it changes a result; every formula is untouched.

- **`developed_rosters` steps a private ledger** one week forward with the same
  `develop()` call instead of replaying from week 0. The rosters handed out are
  still fresh deep copies. The ledger is dropped (full replay) when the base
  rosters reload, a coach's development multiplier moves (the replay has always
  applied today's coach to the whole season — preserved), or an earlier week is
  asked for. It lives inside `_dev_cache`, so every existing `.clear()` drops it.
- **`player_attributes.overall_of_grades`** memoises the overall on the 51 grade
  values, summed in the same order. A mutated grade dict is a different key, so
  there is nothing to invalidate. No state was added to `Prospect`
  (`prospect_to_dict` is `asdict()`).
- **`development._today_fog` / `_first_draw`** memoise the two scouting draws on
  the exact seed string.
- **`rally._serve_consts`** resolves everything a singles point reads off the two
  players and the conditions once per serving side per match, on a new
  `MatchState.memo`. **`doubles._const`** does the same for the doubles point,
  and `_DState.ratings` caches the two pair ratings beside the existing
  `style`. Only the clutch term (it reads `state.pressure`) stays live.

## Measured

Same fresh four-division world, six advances:

| | unmodified | now |
|---|---:|---:|
| advance 1 (week 0) | 272 s | 77 s |
| advances 2–6 | 12.7 / 12.5 / 10.3 / 10.7 / 11.0 s | 8.2 / 7.3 / 5.5 / 5.8 / 5.0 s |
| engine: 400 singles | 0.99 s | 0.19 s |
| engine: 200 doubles | 1.21 s | 0.23 s |

The later-week gain widens through a season, since the old cost grew every week
and the new one does not.

## How "nothing changed" was verified

A harness digests **every table of the save (61)** after six advances.

- Two unmodified runs did **not** match each other until three things were
  pinned, which is worth knowing on its own: injuries off (real entropy, by
  design); `PYTHONHASHSEED` fixed (unpinned, cross-match and signing counts
  differ run to run, so something in the sim iterates a hash-ordered
  collection); and the global `random` seeded, because the recruiting de-commit
  pass rolls on the bare `random.random()`. Those last two are pre-existing and
  were left alone.
- With those pinned: two unmodified runs and the patched run are byte-identical.
- Engine alone: a digest of the full results of 400 singles, 200 doubles and 30
  duals is identical before and after.
- New tests: `tests/test_developed_rosters_stepped.py` (stepped == full replay at
  every week, base rosters never written, coach change replays) and
  `tests/test_engine_point_constants.py` (cached constants are bitwise the live
  values; a match played with the memo cleared before every point is the same
  match).

## Not done

- **The first advance is still 77 s.** Not re-profiled after the fix; the
  remainder is the recruit-class priming plus what is left of the cross slate.
  Duals are independent and seeded, so playing a slate across CPU cores is the
  next large lever, and the biggest one for a desktop build.
- `_dev_cache` still keeps one full deep copy of the world's rosters per week
  for the whole season. That is memory, not time, and predates this change.
- The high-school (JHSAA) sim was not looked at, by owner direction.
- Page render times after an advance were not measured.
