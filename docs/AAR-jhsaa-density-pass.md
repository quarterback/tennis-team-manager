# AAR — the density pass: compact header, desks, hover cards, search, graphics

Owner, 2026-12: the game "lacks information density, has too much clicking
relative to what decisions need to be made", and should borrow from other sports
sims, text sims and turn based games. Then, mid-run: "same for the college game,
it's the same sim JHSAA and college even though the paths are different."

The research behind the list (Football Manager 26/27, OOTP 27, ZenGM, Front Office
Football, the Paradox nested tooltips, Into the Breach, Slay the Spire, Dwarf
Fortress, Civilization 7) came down to five moves, and this run built all of them
on both sides of the game:

1. **Put the action in the row** (FM27's inbox): the two **Desks**.
2. **Hover before you click** (Crusader Kings 3 / Victoria 3): **hover cards**,
   nested, with a **compare tray**.
3. **Search by name from anywhere** (ZenGM's command palette): **Cmd+K / Ctrl+K**.
4. **Filters that answer as you change them**: GET forms swap the page in place.
5. **Word-sized graphics** (Edward Tufte's sparklines): form strips, season
   finish bars, win-share lines, career bars, the road to State, the flight strip.

Plus the JHSAA header, which was the single biggest density cost.

---

## 1. What was measured before touching anything

Measured in a browser at 1440×900 on a fresh lab season:

| | before | after |
|---|---|---|
| JHSAA header ends (class pages) | 383–417px | 275px |
| JHSAA header ends (front page) | 360px | 199px |
| Program page: first data panel | 818px | ~640px |
| 9A rankings: first row | 477px | 336px |

40–46% of the first screen was title and navigation. The header is now one row for
the title, sport, season, Search and the Ratings switch; one row for the class rail;
one for the tabs; the sub-rail last. Program, player and coach pages pass
`entity=true` so the band prints no title: the identity block's `<h1>` is the page
heading, and the school's name no longer appears twice.

The decisions were the bigger finding. Hiring a coach was carousel → coach page →
form → carousel commit. A transfer was Mismatches (every filter a reload) → player
page → form, or IDs pasted into a text box. In practice the owner made both outside
the game from exports. The desks bring them back.

## 2. What was built, and where

**JHSAA**
- `/jhsaa/desk` (tab beside Front page). Coaching, in tabs: open head jobs (pick a
  coach, Hire), likely openings (Retire), promotion candidates — each program with
  its last five seasons drawn. Transfers: the mismatch board, each row with its own
  destination box and a **live slot preview** ("No. 3 of 22 at X · between A and B",
  `/jhsaa/desk/slot`, a rank off the census, never a rating), sent as ONE batch to
  the transfers page's Preview. Writes go through `editor_jhsaa_coach` (now honours a
  `next=/jhsaa/desk…`) and `editor_jhsaa_transfer_batch`; the desk adds no rule.
- Cards: `/jhsaa/card/school/<s>`, `/jhsaa/card/player/<s>/<pid>`,
  `/jhsaa/card/coach/<id>` (`_jhsaa_card.html`).
- Search: `/jhsaa/palette` — programs, head coaches, and players when the census is
  warm (a keystroke must never start a full-gender build).
- Graphics (`_jhsaa_graphics.html`): form strip in the program masthead, the road to
  State atop the Overview schedule, "Every season" bars on History, a Last 6 column
  and bolded league leaders on Rankings, career bars on the player page, the flight
  strip on a dual, and record / rank / finish / bars on every Schools directory cell.
- `world.jhsaa_rows_for_years` — every program's season rows for a span of years in
  ONE query. The directory, rankings and desk all read it.

**College**
- `/desk` (Management → Desk). Coaching: longest-serving heads (Retire) and
  assistants ready to lead (Appoint to a program). Misplaced players: the underplaced
  board, each row prefilled with the program the board says the player belongs at,
  checked rows sent as one `editor/move_batch`. The coach and editor routes honour
  `next=/desk…`.
- Cards: `/card/team?school=`, `/card/player/<pid>`, `/card/coach/<id>`
  (`_card_college.html`, same `.jh-card` styles).
- Search: `/palette` — this universe's programs, players and head coaches.
- Graphics: form strip and season bars on the team page, career bars on the player
  page.

**Shared**: `static/js/game_ui.js`, loaded once by `base.html`. Cards, tray,
instant filters, desk panels, search palette and league leaders. No library: the
server already renders every fragment, so the script only decides when to ask.

## 3. Traps the next agent will hit

- **A palette must never call `search_players`.** It walks every universe and the
  recruiting class; cold, the top bar's own `/search` did not answer in 200 seconds.
  `/palette` reads ONE universe's `sm._pid_index` and caches the name list per
  universe per week (`stamp = (year, week)`).
- **Staff search costs ~55s cold** (it reads every staff in a gender). The college
  desk's panels are fragments loaded on their own with `_jh_deferred` and a 202 the
  page polls; the shell paints in half a second. Do not inline them into `/desk`.
- **A fragment's `<script>` does not run from `innerHTML`.** `loadPanel` calls
  `runScripts(box)`; the instant-filter swap does the same. A new panel with its own
  script needs nothing more, but a new loader that sets `innerHTML` does.
- **Instant filters skip any control with its own `onchange`** (the scope selects
  navigate themselves) and fall back to a full load when the response has no
  `.fm-content` (the "Building…" interstitial is exactly that).
- **`_jh_card_cached` is the threaded-cache rule 1 shape**: compute into a local,
  publish, return the local; bounded at 400 entries. Its store is
  `state._CARD_MEMO`, cleared by `reset_all()`, and every key carries the world's
  id. The first draft keyed on (year, week) alone and a test caught it serving the
  previous league's card: a new league starts at year 0, week 0 again.
- **Check a class name against the whole stylesheet before using it.** The league
  leaders' bold was first `.jh-lead`, which is the front page's lead-story grid;
  every leading cell in Rankings turned into a block and the first rows collapsed.
  It is `.jh-leader`.
- **The JHSAA player card costs 1.5–2s the first time** (`jhsaa_player_view`
  rebuilds the career). It is cached per season; the card shows "Loading" until it
  lands. Making the player view cheaper is its own job.
- **A desk's "Grade" column is the staff's `overall`**, never `rec` — on staff rows
  `rec` is the RECRUITING grade, and the first draft labelled it "Record".
- **Card links are matched by path in the script** (`CARD_RX` / `collegeCard`), so
  every existing link gets a card without template changes. A college team is a
  QUERY (`/teams?school=`), matched on the query. Links inside the header, the top
  bar, the HQ nav, crumbs and pagers are excluded on purpose.

## 4. Checked against the owner's anti-slop references

Mid-run the owner sent two UI rule sets (LeoStehlik/no-slop-ui and the antislop-ui
skill in miqdadbadjuber/anti-slop). Read against them, the first draft of this pass
had six faults, all fixed before shipping: pill-shaped Search, Pin and tray buttons
(now `--radius-sm`); uppercase tracked kind labels in the search list (now plain
muted text); the large shadow token on the card and the tray (now `--shadow-md` on
the card, none on the tray, which a border already separates); a small uppercase
"JHSAA" label printed in the entity header (an eyebrow, removed); a line of
explanatory copy under each desk panel (help text, which `app/AGENTS.md` also bans;
removed); and loading states that said only "Loading" (they now name what is
loading, and the failure text says what still works). The existing project parts
these pages reuse (`bl-pill`, the panel title stripe, uppercase column headers) are
the game's own design system and were left alone, as both references direct.

## 5. Deliberately not done

- No htmx or Alpine: one vanilla file did every job, and the owner works through the
  GitHub web interface, where a dependency is one more thing to vendor.
- No Last-N column on the college Rankings: `program_history` walks every world-year
  per program, and 75–300 rows of that on a ranking page is the cost this pass exists
  to remove. A one-query reader like `jhsaa_rows_for_years` for college seasons would
  make it free.
- No new rule anywhere. Every write goes through a route that already existed.

## 6. Tests

`tests/test_jhsaa_density_pass.py` (25 tests) reads rendered output: every new route
on a save with nothing archived, the script loaded once on a college and a JHSAA
page, one `<h1>` on a program page, the graphics drawing what their data says (a
season's depth maps to the right bar), and the college search and cards.

`tests/test_jhsaa_routes.py`'s coach test expected "Talent Tiers"; the menu has said
"Talent tiers" since the rail was written, so the test was corrected. Four failures
predate this run and fail identically on an untouched checkout of `main`:
`test_every_classification_has_its_own_class_colour` (it looks for per-class tab
rules the 2026-11 restyle removed), and three in `test_jhsaa_coaches.py`
(`test_neutral_staff_history_leaves_rosters_identical`,
`test_mentorship_grows_the_underclassmen_who_played`,
`test_program_and_coach_pages_render`). They are left for their own run.
