# AAR — a title screen, pictures while the game works, and a wordmark

Owner, 2026-12: the other two games open on a start screen with art; this one
opened on a table, and every wait was a spinner on a dark page. "The game still
doesn't have a loading screen like the other games … that's the most important
thing now." The owner supplied the pictures, a court icon and picked the face.

## What changed

- **`/title`** (`templates/title.html`, `server.title`). One of the owner's
  pictures full-window, the name, and Continue (season, week, team coached) /
  New game (the existing `/start` page) / Save a copy (`/export/db`) / Guide.
  The desktop game opens here (`desktop_game.serving`). Tools → Title screen
  links to it from inside the app.
- **Pictures while it works.** Every picture file in `app/web/static/photos/`
  is used; adding one to the folder is the whole job (`server._photo_names`).
  They fill the cold-start loader (`LOADING_HTML`) and base.html's loading
  overlay (week advance, world build), changing every seven seconds, with the
  message at the foot. An empty folder leaves both exactly as they were.
- **Wordmark.** `--font-wordmark` is PP Pangram Compressed (owner's pick from a
  sheet of six). It was an unused token set to Author; it now drives the title
  screen and the name in the top bar and side rail.
- **Mark.** `logo-mark.svg` / `logo-mark-white.svg` are the court the owner
  sent ("Tennis" by Asiah, Noun Project), credited on the Credits screen and
  not on the mark. The desktop builds render their app icon from `logo-mark.svg`,
  so the icon follows.

## Corrections the owner made the same day

- **White type has to read on every picture.** The first build laid the menu
  on a gradient shade, which was fine on a night match and unreadable on a
  bright painted sky. The menu is now a dark glass column (`rgba(9,14,12,.80)`
  plus blur) and the loader and overlay messages sit in a dark glass box, so
  contrast no longer depends on the picture. Checked on the two brightest
  pictures at 1440 and 390 wide.
- **Credits get a screen of their own** (`/credits`, Credits on the title
  menu and under Tools), not a line along the bottom of the title screen.
- **Both desktop builds run on every update to main**, as the other two games'
  do. The `desktop-mac` branch no longer exists (it was merged into main), so
  a branch-only trigger could no longer rebuild the Mac download at all.

## Two things that would have gone wrong

1. **A page that must answer cold cannot use `render_template`.** The context
   processor (`_inject_chrome`) builds the whole shell and reads the world.
   `/title` renders through `app.jinja_env.get_template(...).render(...)`, which
   runs no context processor. It answered in 0.7 s on a cold process while
   `/api/ready` still said false.
2. **`_prime_world` would have served the loader in place of the title screen
   and of the save file.** `title` and `export_db` now pass through the cold
   branch, and opening the title screen STARTS the background warm, so the
   league warms while the player reads the menu. The pass sits below the
   JHSAA-only check on purpose: a lab save opened through the college door
   still gets the diagnostic, never a title screen for the wrong universe.

Also: the desktop smoke test's window check reads the `/start` page's `<h1>`
and posts from it. The game now opens on `/title`, so the check is pointed at
`/start` explicitly and `/title` is fetched in the request loop.

## Checked

In a real browser against a fresh world: the title screen at 1440 and 390
wide; the cold-start loader with a picture; the advance overlay with a picture
(triggered on a page without advancing); the top bar in the new face. `/title`
200 in 0.7 s cold; Save a copy returns the database file while cold.
`test_desktop_mac`, `test_web_season`, `test_jhsaa_only_launch`,
`test_region_mix_presets`: pass. `test_universe_sync::
test_there_is_exactly_one_advance_route` fails on main as well
(`/jhsaa-lab/advance`); untouched.

## Not done

- **No save slots.** There is still one world per file. New game replaces it,
  and the title screen says so and offers Save a copy beside it. Loading a
  saved copy back in, and keeping several worlds, is the file-per-save work in
  `docs/DESIGN-file-per-save-slots.md`.
- The web game still lands on `/` (dashboard, or `/start` with no world); only
  the desktop game opens on the title screen.
- Not seen in the packaged Windows or Mac window.
