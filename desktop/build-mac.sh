#!/bin/bash
# Run from a source checkout on a Mac with Python 3.11+.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(uname -s) == Darwin ]] || { echo 'Run this build on macOS.' >&2; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3,11), "Use Python 3.11 or newer"'
python3 -m venv .venv-mac
source .venv-mac/bin/activate
python -m pip install -r desktop/requirements.txt
mkdir -p build
python -c "from resvg_py import svg_to_bytes; open('build/logo.png','wb').write(svg_to_bytes(svg_path='app/web/static/assets/logo-mark.svg', width=1024, height=1024))"
# Version, credits and copyright for the About panel come from about.json.
python desktop/about.py
python -m PyInstaller --noconfirm --clean --windowed --name "Play to Clinch" \
    --osx-bundle-identifier org.playtoclinch.local --icon build/logo.png \
    --add-data about.json:. --add-data build/build-info.json:. --add-data build/Credits.rtf:. \
    --hidden-import webview.platforms.cocoa --specpath . --paths analytics --collect-all ptc_analytics \
    --add-data app/web/templates:app/web/templates --add-data app/web/static:app/web/static \
    --add-data generators/data:generators/data --add-data data:data \
    --add-data docs/press/VOICE.md:docs/press --add-data docs/paper/desk:docs/paper/desk \
    --add-data docs/JHSAA_HIGH_SCHOOL_TENNIS_REPORTING_GUIDE.md:docs \
    --add-data docs/PREPS-STYLE-GUIDE.md:docs desktop_mac.py
app='dist/Play to Clinch.app'
# PyInstaller's command line cannot set a Mac app's version, so it reads 0.0.0
# in the About panel. Stamp the real one, then sign again: the signature covers
# Info.plist. The checks below run on the stamped, signed app.
python desktop/about.py --plist "$app/Contents/Info.plist"
codesign --force --deep --sign - "$app"
for mode in college lab; do
    echo "Checking $mode in WebKit"
    python -c 'import subprocess, sys; subprocess.run(sys.argv[1:], check=True, timeout=110)' \
        "$app/Contents/MacOS/Play to Clinch" --smoke-test "$mode"
done
ditto -c -k --sequesterRsrc --keepParent "$app" "dist/Play-to-Clinch-$(uname -m).zip"
echo "Built $PWD/$app"
