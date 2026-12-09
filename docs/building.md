# The Windows build

`tools/build_windows.ps1` makes `build\guitartab-<version>-windows-x64.zip`: unzip it anywhere and
double-click `guitartab.exe`. No Python, no setup, no download on first run. The console window
that opens is the app; closing it quits, as with `GuitarTab.cmd`.

```
> powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1
...
built build\guitartab-0.2.0-windows-x64.zip (266 MB)
```

It needs Python 3.13 (`py -3.13`) and the two models in `%LOCALAPPDATA%\guitartab\models`
(`python tabgen.py fetch-model`, or `tools/export_*.py`). It checks the models against the hashes
`fetch-model` uses, so a build never carries a stray re-export. First run about 5 minutes (it makes
its own environment, `build\venv`, from `requirements.txt`), then about 2.

## What's in it

```
guitartab\
  guitartab.exe        PyInstaller's launcher (one folder, not one file: a one-file exe would
                       unpack 300 MB to a temp folder on every start)
  _internal\           Python 3.13, the packages, the page (static\) and fingering.json  317 MB
  models\              htdemucs_6s.onnx and beat_this_final0.onnx                        188 MB
  LICENSE, NOTICE, LICENSES\   guitartab's, the models', and every bundled package's own
                       license files (LICENSES\python\<package>), Python's included
  README.txt           how to start it, and the SmartScreen warning
```

A frozen app looks for its models in `models\` next to the exe (`tabgen.MODELS`), so the folder is
self-contained and can live anywhere, a USB stick included. `GUITARTAB_MODELS` still overrides it.
The library stays in `%USERPROFILE%\Music\guitartab`, shared with a source install.

Left out: PyTorch, demucs and TensorFlow (optional fallbacks the build never uses), matplotlib and
tkinter. `mir_eval` stays in, because basic-pitch imports it.

libsndfile (LGPL-2.1) comes inside the `soundfile` package as a separate DLL
(`_internal\_soundfile_data\libsndfile_x64.dll`), with its license next to it, so it can be
swapped out as the LGPL requires.

## Things that went wrong once

- **UPX.** If an old `upx.exe` is on the PATH, PyInstaller compresses the DLLs with it, which broke
  numpy's here and makes antivirus software suspicious. The script passes `--noupx`.
- **Compress-Archive.** Windows PowerShell 5.1 writes `\` into zip paths, which unzippers other
  than Explorer's mangle. The zip is made with Python's `shutil.make_archive`.
- **Microsoft Store Python** builds fine.

## Tested

On a clean Windows 10 Pro 22H2 virtual machine (8 cores, no real GPU, no Python), the zip
unpacked and started in the logged-on desktop as a double-click would. It opened Edge on the page
and turned a 22 s GuitarSet recording into a tab in 46 s, with isolation on the CPU. A desktop PC
with an RTX 5070 does the same clip in 9 s on DirectML. The tab was the same on both (130 bpm, 4/4,
chords A D A E D A).

On the very first start on that VM, Edge showed a blank white page until it was reloaded. Every
start after that drew the page straight away; it didn't happen again.

Not tested yet: recording on the VM (the program sees the VM's audio device; nothing was played
through it), a machine with an AMD or Intel GPU, and Windows 11 on a clean machine.

## Screenshots

`python tools/screenshots.py build\dist\guitartab\guitartab.exe` starts the build on a spare port
with a throwaway library, imports two GuitarSet recordings, waits for the tabs, and photographs
the page with headless Chromium (Playwright), so nothing opens on screen. It blanks the "now
playing" line, which would otherwise show what this PC's Spotify is playing. Output:
`docs/screenshots/`. `windows-vm.png` is a capture of Edge's window on the clean VM.

## Not done

- Code signing. Unsigned, the first start shows SmartScreen's "Windows protected your PC" (More
  info, Run anyway); README.txt in the zip says so.
- An installer or Start menu entry. Unzip-and-run is the whole install.
- Linux and macOS builds (ROADMAP).
