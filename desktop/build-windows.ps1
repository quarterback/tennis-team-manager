# Run on 64-bit Windows with Python 3.12.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
function Invoke-GamePython {
    & $script:python @args
    if ($LASTEXITCODE -ne 0) { throw "Python exited with code $LASTEXITCODE" }
}
$python = "python"
Invoke-GamePython -m venv .venv-windows
$python = ".\.venv-windows\Scripts\python.exe"
Invoke-GamePython -m pip install -r desktop/requirements.txt
New-Item -ItemType Directory -Force build | Out-Null
Invoke-GamePython -c "from resvg_py import svg_to_bytes; from pathlib import Path; [Path(file).write_bytes(svg_to_bytes(svg_path='app/web/static/assets/logo-mark.svg',width=size,height=size)) for file,size in [('build/logo.png',1024),('build/mark.png',48)]]"
# Version, credits and copyright (Properties, Details) come from about.json.
Invoke-GamePython desktop/about.py
Invoke-GamePython -m PyInstaller --clean --noconfirm --windowed --name "Play to Clinch" `
    --icon build/logo.png --python-option "X utf8" --paths analytics --collect-all ptc_analytics `
    --version-file build/version-info.txt --add-data about.json:. --add-data build/build-info.json:. `
    --hidden-import webview.platforms.winforms --hidden-import webview.platforms.edgechromium `
    --collect-all pythonnet --collect-all clr_loader --add-data build/mark.png:desktop `
    --add-data app/web/templates:app/web/templates --add-data app/web/static:app/web/static `
    --add-data generators/data:generators/data --add-data data:data `
    --add-data docs/press/VOICE.md:docs/press --add-data docs/paper/desk:docs/paper/desk `
    --add-data docs/JHSAA_HIGH_SCHOOL_TENNIS_REPORTING_GUIDE.md:docs `
    --add-data docs/PREPS-STYLE-GUIDE.md:docs desktop_windows.py
Copy-Item desktop/Read-me.txt "dist/Play to Clinch/Read me.txt"
Invoke-GamePython -c "import shutil; shutil.make_archive('dist/Play-to-Clinch-Windows-x64','zip','dist','Play to Clinch')"
# Test exactly what a player extracts, outside the source tree.
$check = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
Expand-Archive -LiteralPath dist/Play-to-Clinch-Windows-x64.zip -DestinationPath $check
$exe = Join-Path $check "Play to Clinch/Play to Clinch.exe"
foreach ($mode in "college", "lab") {
    Write-Host "Checking $mode on Windows"
    $process = Start-Process -FilePath $exe -ArgumentList "--smoke-test",$mode -WorkingDirectory $check -PassThru
    if (-not $process.WaitForExit(120000)) {
        $process.Kill()
        throw "Timed out starting $mode"
    }
    if ($process.ExitCode -ne 0) {
        if (Test-Path "$check/smoke-error.txt") { Get-Content "$check/smoke-error.txt" }
        throw "Game check failed for $mode"
    }
}
Write-Host "Verified dist/Play-to-Clinch-Windows-x64.zip"
