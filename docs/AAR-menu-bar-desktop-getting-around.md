# AAR: one menu bar for the desktop game, and the fall portal that trapped the season

**Date:** 2027-01-01
**Scope:** `app/web/templates/base.html`, `static/css/shell.css`,
`app/web/server.py` (`NAV_GROUPS`, `_active_nav`, `_inject_chrome`, error
pages, the fall portal commit), `fall_portal.html`, `preseason_portal.html`,
`error.html`, `guide.html`, `desktop/Read-me.txt`, `tests/test_menu_bar.py`.
The screen map is `docs/information-architecture.md`.

## The report

Ron, with a picture of a page that was nothing but pro free agents: the
tennis game has no menu structure that works. Played as a desktop program,
parts of it cannot be reached and the game gets stuck, for instance on the
transfer portal. Viperball had the same report the day before and was fixed.

## What was found

The picture was not a navigation problem. It was a broken page. The fall
portal's pro free agent table had been pasted inside `{% block title %}` in
the December information design revision. `base.html` prints the title into
`<title>` and into two social-card attributes, and the table's quotation
marks closed those attributes, so the browser drew the table twice at the
top of the page. The menu bar and the Commit button sat 1,850 px down. No
error was raised and the page "worked" in every other sense.

Then the shell was counted at the desktop window's size (1220 by 752), by
opening every page a click can reach on a fresh career save.

| What was counted | Result |
| --- | --- |
| Pages with a Back button | 0 of 185 |
| Screens with no way in at this size | 7, Search among them |
| Menu entries that ended in a bare "Not Found" | 3 |
| Menus that opened only while the pointer stayed over them | 8 of 8 |
| Height of the bar | 106 px, in two rows |

The window has no address bar and no browser buttons. Windows had no way to
go back at all; the Mac had Command+[, which nothing on screen mentioned.

## What was built

The bar Ron approved for Viperball, in this game's look: Back and Forward,
the court mark (title screen), eight menus that open on a click, the division
picker, the date, and the button that plays the next step. One row, 54 px.
The menus were regrouped by what they hold (Game, My team, Season,
Recruiting, Juniors, Analytics, Pro tour, Tools), and every screen that has
no parent record was put in one.

- On the fall portal page the play button commits the portal. Everywhere
  else during that week it opens the portal.
- After a step runs you stay on the page you were on.
- A page that is not there renders inside the bar, with Back.
- Pro tour pages opened before a pro league exists go to its overview.
- The fall portal is read-only outside its week, and a late commit is
  refused. It used to keep every control all year.

Scrumptious UI supplied the rules (words, no arrows, no three-line menu
sign) and the checker, which passed on the bar at 31 widths after two fixes:
the drawn triangle on the division picker and a date link under 24 px tall.

## What went wrong along the way

- **A menu opened by moving along the bar closed when clicked.** The hover
  opened it and the click then toggled it shut. One click is now swallowed.
- **The Season menu ran 50 px past the window** at the default size. "Past
  awards" went back to being a link on Awards and the rows lost a pixel.
- **The first count of "bar not at the top" was wrong** after the change: it
  tested for the shell being the first thing in the page, and the skip link
  now comes first. The bar's own position was the honest measure.
- **One older test fails with and without this work.**
  `test_there_is_exactly_one_advance_route` predates the high school game's
  `/jhsaa-lab/advance` and was left alone.

## Second pass: the long pages and the high school rows

Ron asked for two of the open items: split the long pages, and stop the high
school section's tabs wrapping.

Two of the six long pages were faults, not designs. Transfer targets built a
pager and then looped every target beside it. The History sub-rail had no
rule against a label breaking, so eleven entries squeezed onto one line by
splitting each name in two. The rest were whole lists drawn at once.

| Page | Before | After |
| --- | --- | --- |
| High school coaches | 50,023 px | 3,041 px |
| High school schools | 40,447 px | 2,453 px |
| Transfer targets | 33,954 px | 3,066 px |
| High school programs | 33,775 px | 2,378 px |
| Guide | 20,354 px | 2,762 px |
| A recruit | 12,165 px | 3,133 px |

The rule held from Viperball: split by the question, not the height. The
directory shows one county at a time because "which programs are in this
county" is the question; its search still reaches all of them. The explorer
stays one table, since slicing it is the point, and only stops drawing after
fifty rows. A fifty-row table was left whole.

The high school tabs went from fifteen on two lines to eleven on one by
filing four player pages under one Players tab and moving Realism onto the
Rankings rail.

What went wrong: the coach directory's test pinned the old markup (a
`data-q` on every row) and had to be rewritten to what it was protecting,
every head coach being reachable. My own error-page test passed alone and
failed after another module left a cold league behind; it now runs with no
league. One older test, `test_every_classification_has_its_own_class_colour`,
fails with and without this work: the per-class colour rules it asserts were
removed from the stylesheet earlier.

## Not checked

The packaged window on a Mac or on Windows; every check ran in a browser at
the window's size. A year rollover, the awards step and the cups. The high
school game beyond its first screen on an empty save. The full test suite
was not run: the menu, desktop and advance tests were.

## Worth passing on

1. **Look at the page before designing around it.** The report said
   "menus"; the cause was a table inside a title.
2. **A title block holds words only.** Anything in it is printed into the
   head of the page three times.
3. **A website in a window is not a desktop game.** Back, an address bar
   and a second tab were doing work nobody had listed.
4. **A page in a menu is open all year.** Before adding one, check what its
   buttons do outside the week it was built for.
