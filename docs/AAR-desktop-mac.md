# Play to Clinch on macOS

Unzip the file for your Mac and move Play to Clinch to Applications. Open the
game and choose College to coach or follow a league. Choose High School to
simulate Jefferson seasons. To switch modes, quit and reopen the game.
Command–[ and Command–] go back and forward.

Each Mac user has a separate game in each mode. A new player starts with no
seasons. The app saves progress automatically. Starting over replaces that
mode’s history. Wait until the simulation finishes before quitting.

## Save locations

- College uses `~/Library/Application Support/Play to Clinch/tennis.db`.
  A developer checkout's college database stays separate.
- High School uses `~/.tennis-team-manager/jhsaa_lab.db` and shares it with
  the existing JHSAA launcher. Quit one before opening the other.
- The app keeps generated reports and the most recent launch log in
  `~/Library/Application Support/Play to Clinch/`.

## Building

Run `bash desktop/build-mac.sh` on a Mac with Python 3.11 or newer. The first
build downloads the build tools. The app in `dist/` includes the game and its
runtime. It needs no server account or Python installation on a player's Mac.
The desktop-mac branch also builds on Apple silicon and Intel GitHub runners.
These are test builds without Apple notarization.

The launcher selects the database before importing game modules. It reuses
`resolve_db_path`, the high school preflight and `create_app`. A single
loopback server keeps the game's caches together. Separate ports keep each
mode's preferences between launches. High School blocks college actions,
including the college reset. The simulation and schemas are unchanged.

Run `python3 -m pytest tests/test_desktop_mac.py` to check both first-run
screens and save selection in temporary homes. Each Mac build also starts
the packaged app against temporary saves, requests its bundled logo and
checks the first heading in a real WebKit window for each mode.

## Publishing overlapping builds

An older build could finish last and replace both public ZIPs and the release
notes. The publish job now queues writers to `mac-beta-1` while both Mac builds
can still run in parallel. Keep the queue shared across runs. Replacing a
pending job could discard the newest build if a slower one finishes later.

Once a publisher has its turn, it checks the current `desktop-mac` commit
before making release changes. A stale build keeps its workflow artifacts
and skips publication. A failed lookup stops the job. This also applies to
manual runs. If the newest build fails, the previous downloads stay available.

Run `python3 -m pytest tests/test_mac_publish.py` to exercise the release
commands with a simulated GitHub CLI and no network access.
