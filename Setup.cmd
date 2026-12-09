@echo off
rem guitartab Quick start: checks Python, makes a private environment (.venv) for guitartab's
rem packages, asks before installing or downloading anything, runs the self-check, then leaves
rem GuitarTab.cmd to double-click. Same commands as README "Step by step". Rerun it any time:
rem steps already done are skipped.
setlocal
cd /d "%~dp0"
set LOG=%~dp0setup.log
echo guitartab setup > "%LOG%"

set PY=
where py >nul 2>&1 && set PY=py
if not defined PY where python >nul 2>&1 && python -c "import sys" >nul 2>&1 && set PY=python
if not defined PY (
  echo Python 3.10 or newer is not installed.
  choice /m "Install Python 3.13 with winget (about 30 MB)"
  if errorlevel 2 goto :nopython
  winget install -e --id Python.Python.3.13 >> "%LOG%" 2>&1 || goto :fail
  echo Python installed. Close this window and run Setup.cmd again so the new PATH is picked up.
  pause & exit /b 0
)
%PY% -c "import sys; assert sys.version_info >= (3, 10)" >> "%LOG%" 2>&1 || (
  echo Your Python is older than 3.10. Install a newer one from python.org, then rerun.
  goto :fail
)

set VPY=.venv\Scripts\python.exe
if not exist "%VPY%" (
  echo Making guitartab's own Python environment in .venv, so its packages don't touch your others...
  %PY% -m venv .venv >> "%LOG%" 2>&1 || goto :fail
)

"%VPY%" -c "import numpy, pyaudiowpatch, librosa, soundfile, onnxruntime, pretty_midi, mir_eval, resampy, basic_pitch" >nul 2>&1 && goto :model
echo guitartab needs basic-pitch (Spotify's note detector), onnxruntime and the audio packages
echo around them, about 250 MB from PyPI, installed into .venv only.
choice /m "Install them now"
if errorlevel 2 goto :fail
echo Installing, this takes a few minutes...
"%VPY%" -m pip install -r requirements.txt >> "%LOG%" 2>&1 || goto :fail
"%VPY%" -m pip install --no-deps basic-pitch==0.4.0 >> "%LOG%" 2>&1 || goto :fail

:model
set M=%LOCALAPPDATA%\guitartab\models
if exist "%M%\htdemucs_6s.onnx" if exist "%M%\beat_this_final0.onnx" goto :check
echo.
echo Optional, recommended: two models, 190 MB to download. One pulls the guitar out of a
echo full band before finding notes, which makes tabs of real songs far cleaner. The other
echo finds the beats and bar lines, so the tab's rhythm lines up. They run on your graphics
echo card (any make) or, slower, on the processor.
choice /m "Download the models"
if errorlevel 2 goto :check
"%VPY%" tabgen.py fetch-model >> "%LOG%" 2>&1 || (
  echo The model download failed. guitartab still works without them; rerun Setup.cmd to try again.
)

:check
"%VPY%" test_tabgen.py >> "%LOG%" 2>&1 || goto :fail
echo.
echo Ready. Double-click GuitarTab.cmd to start.
pause & exit /b 0

:nopython
echo Setup needs Python. Install it from python.org, then rerun Setup.cmd.
:fail
echo Setup stopped. Details are in %LOG%
pause & exit /b 1
