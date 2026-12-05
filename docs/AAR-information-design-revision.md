# AAR: the information design revision (owner brief, 2026-12)

Branch `claude/jhsaa-density-pass`, PR #505 (follows the density pass in the same
PR). The brief asked for clarity and economy of information across the college
game and the JHSAA, not a restyle. The owner's answers set the scope: four screen
families in order (overviews by season phase, entity pages, comparative tables,
recruiting and portals), shared conventions rather than 210 redesigns, no new
functionality; keep the search, drop the compare tray, previews only on dense
lists; evaluate on the existing saves; editing behind an Edit control on the same
page.

## 1. The conventions (what the first three families established)

They live in two files, imported by both games:
`templates/_ov.html` (macros) and `static/css/infodesign.css` (styles).

| Convention | Rule | Where it shows |
|---|---|---|
| One fact, one place | If a number is already on the page, the second copy goes. Header strips, identity blocks and side panels each own a different question. | every entity page, the district page, the front page |
| Value with context | A rank carries its change (`mov`), a record its conference record, a conference its rank in that conference, in the same cell and quieter (`.ctx`). | dashboard, World hub, Rankings, teams index, standings |
| Columns earn their width | A column whose value is identical down every row (one school, all 0-0, Team = Record) is not printed. | player and coach ledgers, dashboard, standings, teams index |
| Colour is state | Green up, red down, gold a title, `.exc` an exceptional result. Nothing decorative. | movement marks, State finish cells |
| Density | `.bl-dense` takes the college ledger from 52px rows to about 30px; `.ov-long` does the same for long JHSAA lists. | Rankings, standings, portals, directories |
| Reading before editing | Anything that changes the save sits behind a closed `Edit` disclosure (`details.ov-edit`) on the page it belongs to. It opens itself after an edit and on `#edit`. | both player pages, both coach pages, World hub settings |
| Previews only on dense lists | A hover card opens only inside a list of ten rows or more (or a container marked `data-cards`). Everything in a card is one click away on the entity's page. | game_ui.js `denseList` |
| No help text on the page | Header sentences that explained a page are gone; where a column needs a definition it is one closed "Columns" note, not paragraphs. | JHSAA rankings, districts, district, schools, portal |
| No picker that repeats another | A division select under the masthead's universe switch, a class dropdown under the class rail, a season meta beside the season picker: each removed. | dashboard, teams, standings, transfers, recruiting, JHSAA rankings and district |

## 2. What changed, by family

**PR #505 shared additions.** The compare tray is gone (JS, CSS, pin buttons on
both card templates). Hover cards are scoped to dense lists. The Cmd/Ctrl+K search
stays. The Desk drew each trend twice (finish bars and a win-share line) and the
records a third time; it now uses the bars plus the newest season in words
(`trend_cell`). `pct_line` is no longer used by any page.

**Family 1, overviews.**
- *College dashboard*: the KPI strip repeated the masthead (season, week, signed
  class) and showed counts that never change (programs, conferences, players);
  eight link tiles duplicated the nav. Now: the ranking with movement, then a
  phase panel: this week's ranked duals, last week's results with upsets first
  (a ranked team losing to one ten or more places lower, a fact from the
  ranking, not a score), the cut line once past mid-season, NCAA top seeds once
  the bracket exists, the champion when there is one. Weeks are told as "4 weeks
  left" because the masthead shows the world clock and D1's schedule week runs
  ahead of it.
- *World hub*: the masthead's advance button no longer repeats; box stats, engine
  and high school sim moved into a Settings disclosure; each universe shows its
  top five with movement and record, ranked by the same ITA points the Rankings
  page uses (it used Power Index, so a team was No. 2 on one page and No. 5 on
  the other).
- *JHSAA front page*: every story printed its number twice ("went 45-0" plus a
  "45-0 RECORD" figure); the Programs desk restated the lead stories; the freshman
  list restated feed stories. `compile_desk` now excludes what the lead and feed
  showed, and Players of the Year are a class-by-gender table (13 rows, was 26).
  Page height 3,566 → 2,757px.
- *Class hub*: the finalist and semifinalist row repeated the last three columns
  of the bracket beneath it, and goes when the bracket renders.

**Family 2, entity pages.** One hierarchy: identity block (who, where, now),
current season, career in one table with one set of totals, relationships, Edit.
- JHSAA program: the Overview's All-time panel repeated the owner's career strip
  (which stays on every tab, per the 2026-09 rule); removed, with the road-path
  graphic that repeated the table under it.
- JHSAA player: the career record was in the header, the identity block and a
  Career panel; honours were chips, a ledger column and a tab. Header stats,
  Career panel, Program panel and the ledger's Honours column are gone; the
  School column shows only when the player moved. Hire, family ties, transfer
  and coach's read are behind Edit; the family ties themselves stay as a
  read-only Family panel.
- JHSAA coach: header stats and the hero record go (the Career panel owns them);
  Program and Team columns show only when they differ from the obvious; editing
  behind Edit, and `#edit` still lands on it.
- College team: rank with movement and conference record in the identity line;
  Power 6 and the four-decimal Power Index box gone (PI at three places in the
  line); Major dropped from the roster; the injury log only when there is one;
  NIT appearances no longer restate the NIT title year.
- College player: the STR panel's number and three ranks moved into the header
  beside the STR they rank; the Bio panel lost the five rows the header already
  carries and is now "Background"; "Begin coaching career" moved from the top of
  the page to Edit.
- College coach: Profile lost Role/Program/Tenure (the header); Career path shows
  only after a move; Move/Retire behind Edit.

**Family 3, comparative tables.**
- College Rankings: dense rows; conference rank inside the conference cell;
  conference record beside the record, only once it is non-zero; points one
  decimal; PI/APR/FQI three places (`LiveRow.fmt`, so every page that prints PI
  follows).
- Standings: before any conference dual the table was alphabetical (a 0-0 tie);
  it now orders by Power 6 and says so; Pct shows a dash with no games; overall
  Pct gave way to the national rank.
- Teams index: a card grid of "PWR 0.000" became one table per conference,
  ordered by national rank.
- JHSAA Rankings: finish badges after names repeated the Finish column; the
  column now prints the full finish without a hover, champions in gold; PF/PA
  drop ".0"; five paragraphs of explanation became a closed Columns note.
- JHSAA directory: the card grid wrapped a season's line over three lines; it is
  one aligned table per group. Row class `jh-dirtr` (the old `.jh-dirrow` styles a
  flex card and broke a table row).
- JHSAA district: the four metric tiles were the first row, the row count, the
  State column and the Results tab count; removed with the explanation lines.

**Family 4, recruiting and portals.**
- Recruiting board: no initials avatar, stars and composite on one line, the
  national rank only off the national board, the commitment named instead of a
  crest with a tooltip, one line per prospect.
- Fall portal: the slate comes first and the pro free agents after it; cascade
  rows are quieter than the risers that cause them.
- JHSAA transfers: opens on Pending when moves are queued, otherwise the batch
  tool first as before (the template records the owner wanting the tools first
  and never history first; Pending is neither).
- College transfers and the JHSAA rising-freshman portal: the repeated picker and
  the explanatory header sentence went. Both were empty on these saves, so they
  got the conventions, not a populated review.

## 3. Evaluation

Desktop viewport screenshots (1440×900) on the existing saves: the JHSAA lab
(three archived seasons) and the college world, plus a copy of the college world
advanced from the fall portal to week 12 so the dashboard and hub could be read
mid-season (`scripts/advance_copy.py` in the session; about four minutes a week).
Mid-season the dashboard showed this week's 67 ranked duals (top ten shown) and a
results list led by seven upsets; the hub showed all eight universes with
movement. A browser run confirmed: a card opens on the 78-row Rankings table and
not on the program identity line or the six-row roster snapshot; `#edit` opens
the Edit control on both coach and player pages; Cmd/Ctrl+K opens search; no page
errors.

Per family, what the screen is now for:

| Screen | Know | Compare | Attention | Omitted | Evidence | Action |
|---|---|---|---|---|---|---|
| Dashboard | where the universe stands | ranks and movement | upsets, the cut line | static counts, link tiles | each row links to its team, dual or schedule | the masthead's advance |
| World hub | every universe on one clock | universes side by side | out of step, champions | the repeated advance button | universe heading opens its dashboard | Settings, behind a disclosure |
| JHSAA front | the season's stories | POY by class and gender | the lead | repeated figures and stories | each story links to its page | none |
| Entity pages | who and how they are doing | career rows | titles in gold | duplicate panels and columns | ledgers and tabs | Edit |
| Rankings / standings | order and form | value with context | movement, finishes | false precision, empty columns | team pages | sort |
| Recruiting / portals | who is available and where they go | rank, rating, commitment | risers over cascades | avatar, tooltip-only names | prospect and team pages | commit, sign, edit |

## 4. Traps

- **Dense means a property, not a list of templates.** Tagging every dense table
  would have touched dozens of files and missed the next one. `denseList` counts
  rows once per list and caches it on the element.
- **A removed function can still be called.** The tray's `renderTray()` survived in
  `boot()`; it would have thrown on every page. The new test checks the script
  for any tray name.
- **Two weeks on one screen.** The masthead's world week and a division's schedule
  week differ by design. Any page that prints a week next to the masthead should
  print weeks relative to now.
- **Same for the out-of-step note.** Listing schedule weeks per universe made an
  in-step world (four weeks left everywhere) look broken; the list was removed.
- **A just-edited test must read the request, not a default.** The player page's
  family picker defaults its school to the player's own, so "open Edit if
  fam_school" opened it on every visit; it now reads `request.args`.

## 5. Not done

- Brackets, match results, scheduling, specialist analytics, historical archives
  and admin tools (owner exclusion), apart from what they inherit (`.exc`,
  `LiveRow.fmt`, the dense modifier where they use `.bl-table`).
- Several specialist JHSAA pages still open with an explanatory header sentence
  (cohorts, lineup lab, players, coefficient, misapplied, titles, realignments).
- `pct_line` stays in `_jhsaa_graphics.html` unused.
- The college Rankings toolbar still carries its own division select; it scopes
  more than the universe there (season and tier filters ride on it), so it was
  left for the later pass.

## 6. Tests

`tests/test_information_design.py`: tray gone; previews scoped by `denseList`;
the shared stylesheet loads once; dashboard has no static KPIs or link tiles;
World hub settings behind a disclosure; `compile_desk` desks never restate the
lead or feed; a player page's editing forms sit after its Edit control and it
is closed by default; the program Overview has one career summary; Rankings
finish needs no hover; PI prints three places. `test_jhsaa_density_pass.py` and
`test_jhsaa_routes.py` updated for the removed tray and the directory's table
rows. Pre-existing failures, identical on the branch before this run:
`test_jhsaa_desk.py::test_cinderella_names_the_lowest_seed_to_reach_a_final`,
`::test_a_freshman_top_flight_champion_is_a_players_story`,
`test_jhsaa_routes.py::test_every_classification_has_its_own_class_colour`.

## 7. Review fixes (Codex review on PR #505)

- **College desk batch moved nobody.** The destination inputs carried their
  field name only in `data-name` and no script handled `data-cdesk-*`.
  `bindCollegeMoves` (game_ui.js) now names the input `dest_<pid>` for checked
  rows only, auto-checks a row when its destination is typed, keeps the count,
  and blocks an empty submit.
- **JHSAA desk was statewide.** It now follows classification → district:
  the class rail sets the classification, a district select narrows it, and
  `jhsaa_coaches.market_outlook(group=, district=)` filters before the 40-row
  cap. The transfer panel takes the same scope. Hire candidates stay statewide,
  because the coaching market is statewide by owner rule.
- **Appointing across divisions.** `coach_move` reads a bare school name as the
  coach's own division, so a program from another division created a phantom
  seat. Each desk row now offers only its own division's programs, and
  `coach_move` refuses any destination that is not a real program in the
  division it names.
- **Slot preview injected HTML.** Every query- and data-derived value in
  `/jhsaa/desk/slot` is escaped, as are the desk panels' error fragments.
- **Back after an instant filter.** The first swap marks the original history
  entry, and any marked entry reloads on popstate, so the page always matches
  its URL.
