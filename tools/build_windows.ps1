# Builds build\guitartab-<version>-windows-x64.zip: Python, every package, the page and both
# models in one folder; unzip it and double-click guitartab.exe. docs/building.md.
#
#   powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1
#
# Needs Python 3.13 (py -3.13) and the two models in %LOCALAPPDATA%\guitartab\models
# (python tabgen.py fetch-model, or tools/export_*.py). About 5 minutes the first time.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot)
$root = (Get-Location).Path
$version = (Select-String -Path app.py -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value
$py = "build\venv\Scripts\python.exe"

# its own environment, from requirements.txt, so the build carries exactly what the app needs
if (-not (Test-Path $py)) {
    py -3.13 -m venv build\venv
    if ($LASTEXITCODE) { throw "py -3.13 -m venv failed: install Python 3.13" }
}
& $py -m pip install -q --disable-pip-version-check -r requirements.txt pyinstaller==6.22.3
& $py -m pip install -q --disable-pip-version-check --no-deps basic-pitch==0.4.0
if ($LASTEXITCODE) { throw "pip install failed" }

# the models, checked against the hashes the app downloads them by
$models = if ($env:GUITARTAB_MODELS) { $env:GUITARTAB_MODELS } else { "$env:LOCALAPPDATA\guitartab\models" }
& $py -c @"
import hashlib, sys, tabgen
from pathlib import Path
for name, want in tabgen.MODEL_SHA256.items():
    p = Path(sys.argv[1]) / name
    if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != want:
        sys.exit(f'{p} missing or not the release model: python tabgen.py fetch-model')
"@ $models
if ($LASTEXITCODE) { throw "models missing" }

# --collect-data basic_pitch: its note model ships inside the package (saved_models\icassp_2022\nmp.onnx).
# torch, demucs and tensorflow are optional fallbacks the build never uses (basic-pitch needs mir_eval, so it stays).
& $py -m PyInstaller --noconfirm --clean --console --noupx --name guitartab `
    --distpath build\dist --workpath build\work --specpath build `
    --add-data "$root\static;static" --add-data "$root\fingering.json;." `
    --collect-data basic_pitch `
    --exclude-module torch --exclude-module demucs --exclude-module tensorflow `
    --exclude-module matplotlib --exclude-module tkinter `
    app.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }

$out = "build\dist\guitartab"
New-Item -ItemType Directory -Force "$out\models" | Out-Null
Copy-Item "$models\htdemucs_6s.onnx", "$models\beat_this_final0.onnx" "$out\models"
Copy-Item LICENSE, NOTICE "$out"
Copy-Item -Recurse -Force LICENSES "$out"
# every bundled package's own license files (numpy, scipy, librosa, onnxruntime, libsndfile's LGPL...),
# from what pip installed, into LICENSES\python\<package>
& $py -c @"
import shutil, sys
from importlib.metadata import distributions
from pathlib import Path
out = Path(sys.argv[1])
for d in distributions():
    name = d.metadata['Name']
    if name.lower() in ('pip', 'pyinstaller', 'pyinstaller-hooks-contrib', 'altgraph', 'pefile', 'pywin32-ctypes', 'setuptools'):
        continue
    for f in d.files or []:
        if any(k in f.name.upper() for k in ('LICENSE', 'LICENCE', 'COPYING', 'NOTICE')) and not f.name.endswith('.py'):
            dst = out / name / f.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f.locate(), dst)
shutil.copy(Path(sys.base_prefix) / 'LICENSE.txt', out / 'Python-LICENSE.txt')
"@ "$out\LICENSES\python"
@"
guitartab $version for Windows 10 and 11 (64-bit)

Double-click guitartab.exe. Your browser opens on the app; close the black window to quit.
Songs are kept in your Music folder, under guitartab.

Windows may say "Windows protected your PC" the first time, because this build isn't signed:
click "More info", then "Run anyway".

Source, docs and how it works: https://github.com/sp00nznet/guitartab
Licenses: LICENSE (guitartab, MIT), NOTICE and LICENSES\ (the models and libraries).
"@ | Set-Content -Encoding utf8 "$out\README.txt"

$zip = "build\guitartab-$version-windows-x64.zip"
Remove-Item -ErrorAction SilentlyContinue $zip
# not Compress-Archive: PowerShell 5.1 writes backslashes into the paths, which other unzippers mangle
& $py -c "import shutil; shutil.make_archive('build/guitartab-$version-windows-x64', 'zip', 'build/dist', 'guitartab')"
"built $zip ({0:N0} MB)" -f ((Get-Item $zip).Length / 1MB)
