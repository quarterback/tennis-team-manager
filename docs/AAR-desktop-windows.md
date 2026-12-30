# Play to Clinch for Windows

Extract the entire Windows x64 ZIP. Open `Play to Clinch.exe` in the
extracted folder. The game needs the adjacent `_internal` folder. Share the
original ZIP, which contains no saves. The game uses Microsoft Edge WebView2
for its window. It does not need a Python installation or a hosted game server.

## What the build does

On a 64-bit Windows PC with Python 3.12, run `./desktop/build-windows.ps1`
in PowerShell. The script builds the app in a separate environment, creates
`dist/Play-to-Clinch-Windows-x64.zip`, extracts it in a fresh folder, runs
the launcher for each mode and checks the rendered headings, an asset and
a college form submission. The Windows workflow runs the same script.
The executable is unsigned.

The Windows and Mac launchers share `desktop_game.py`. The launcher picks the
mode before loading the database modules. It uses the existing
`resolve_db_path`, JHSAA preflight and `create_app`. Each player has a separate
college save under `%LOCALAPPDATA%\Play to Clinch`. High school still opens the
single checked `%USERPROFILE%\.tennis-team-manager\jhsaa_lab.db`. Do not run
another copy of the game against the same save. The user profile and local
app data locations both need to point at a temporary folder in Windows tests.
The schedule now displays the day from the date object because Windows does
not support the Unix day formatting flag. No simulation rules changed.
