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

## Addendum — the first screen was still a system prompt

The owner opened the rebuilt Mac app and got a macOS dialog ("College Tennis
… High School Tennis … Quit / High School / College") before any window:
"why isn't the tennis game with a loading screen". `/title` was only reached
after clicking College. The prompt lived in `desktop_mac.choose_mode`
(osascript) and `desktop_windows.choose_mode` (tkinter) and ran before the
window existed, because the mode and save file are process-wide and must be
set before any game module is imported.

- **`desktop_game.picker`** is now the first screen: a tiny stdlib server that
  reads only the bundled static files and shows the picture, the name and the
  two games in the game window. `play()` opens the window on it; a worker
  thread waits for the pick, starts the chosen game's server and points the
  same window at it (`/title` for college, `/jhsaa-lab` for high school).
- Both `choose_mode` functions are deleted, with their smoke-test calls.
- The packaged smoke test fetches the chooser, its stylesheet and mark, and a
  pick, so a bundle that cannot find its static files fails the build.

**Checked:** `play()` end to end for both games with a stand-in window object
(chooser → pick → server up → window pointed at the game → game page 200 →
window closed → threads gone); the failure path (a missing package) raised to
the caller; the chooser in a real browser; wrong `Host` 403, path escape 404.
**Not checked:** the real window on a Mac or Windows machine. The window calls
used (`create_window(url)`, `load_url`, `set_title`, `events.closed`) are
standard pywebview 6 API, but nobody has seen this launch on real hardware.

Also: `deploy.yml` no longer runs on every update. The owner took the website
offline, so each run failed against a host that is gone.

**The Mac build failed its smoke test on the first try, and that was the test
working.** The chooser compared each file's RESOLVED path with an UNRESOLVED
static folder. In a Mac `.app` the bundled data is a symlink (Frameworks →
Resources), so every static file answered 404; Windows has no such link and
passed. The folder is resolved now, and a test builds a symlinked folder to
pin it. Nothing broken was published: the publish job only runs after both
builds pass.

## Addendum — the About panel read 0.0.0 and credits had one home too many

The owner: the desktop About "shows 0.0.0", and the credits do not name them.
Nobody had set a version, and PyInstaller's default for a Mac app is 0.0.0.

- **`about.json` at the repo root is the one place credits live** (name,
  company, copyright, credit blocks). `/credits` reads it (`server._about`),
  and `desktop/about.py` turns the same file into `Credits.rtf` (what the Mac
  About panel shows) and a Windows version resource (Properties, Details).
- **The version is the build date plus the build number** (2026.12.31,
  build 57), so it is always current and nobody bumps a number.
  `build-info.json` rides in the bundle and `/credits` shows it.
- Mac: the PyInstaller command line cannot set a version, so
  `build-mac.sh` stamps Info.plist after the build and signs again
  (the signature covers Info.plist). The smoke tests run after that.
- The packaged smoke test fetches `/credits` and requires a version.

**The owner then gave the credit: "A Game by Ron Bronson"**, and asked for
the colophon too, on a better credits screen. `about.json` now carries `by`
(the lead credit) and sections of [what, who] rows: art, typefaces, data,
built with. Only things found in the repo are listed, and a foundry is named
only where it is certain. `/credits` is a credits screen in the manner of a
game's: the name large in the wordmark face, then "what ..... who" rows.

Not checked on real hardware: the Mac About panel and the Windows details
tab. The files they read are checked by test and by the build.

The owner then said the pictures may be noted as made with Midjourney, and the
Art section says so.

The Mac build for that change passed its checks and then failed to upload
(GitHub timed out receiving the file), so nothing was published. A build can
only be started again by a new commit from here, which is what this note is.

## Addendum: the Releases page hid that the downloads were current (2027-01-01)

The owner published release 5.00 and asked whether the game files were up to
date, because the Releases page did not show it. They were: both downloads
had been built from the exact commit 5.00 points at. The page hid it three
ways.

- The two entries that hold the downloads were first made on December 30,
  and the page shows that day however new the files inside are.
- Both are marked as pre-releases, so neither is the one marked Latest.
- The one marked Latest, 5.00, held no game files.

Each build now writes its date, version and commit at the top of its entry's
notes and in its title, and points the entry's tag at the commit it built.
The release marked Latest gets the game files when it has none. A release
published from now on gets the game built from it, attached to it
(`on: release` in both build jobs).

`tests/test_mac_publish.py` had been failing since the publish step stopped
naming the `desktop-mac` branch: it still expected that name. It now covers
the new steps as well. It was not run at the time because the owner had
asked for no more test runs; a single test that reads the file being changed
should still have been run.

