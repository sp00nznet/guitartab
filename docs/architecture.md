# Architecture

One Python process, one browser tab.

| Part | File | Owns |
|---|---|---|
| Server | `app.py` | HTTP on `127.0.0.1:8765`, the song library on disk, recording, the job queue |
| Recorder | `app.py` `Recorder` | WASAPI capture (loopback of an output, or an input) into a WAV. Copied from [audiosort](https://github.com/sp00nznet/audiosort) |
| Now playing | `app.py` `now_playing` | Spotify's window title, via `EnumWindows` and the owning process's image name |
| Worker | `app.py` `worker` | One thread, one job at a time: `full` (prepare + `tabgen.process`) or `retab` (`tabgen.make_tab`) |
| Pipeline | `tabgen.py` | Audio to tab, no UI. See [pipeline.md](pipeline.md); guitar isolation on ONNX in [onnx.md](onnx.md), beats and bars in [rhythm.md](rhythm.md), chord names in [chords.md](chords.md) |
| Model export | `tools/export_demucs.py`, `tools/export_beat_this.py` | Dev only: demucs and Beat This! on PyTorch to ONNX. Not used by the app |
| Accuracy harness | `harness.py` | Scores the pipeline against GuitarSet, learns `fingering.json`. Not used by the app. See [accuracy.md](accuracy.md) |
| Windows build | `tools/build_windows.ps1`, `tools/screenshots.py` | Dev only: the download (PyInstaller, models included) and the README screenshots. See [building.md](building.md) |
| UI | `static/index.html` | Library, capture bar, player, scrolling tab, fretboard, tab editor and versions, settings. Plain HTML/CSS/JS, no build step |

## Data flow

1. **Record**: `POST /api/record/start` makes a song folder, opens the device and writes
   `input.wav`. The page polls `/api/state` (four times a second while recording) for the level,
   elapsed time and the Spotify title, which becomes the song's title.
2. **Stop**: the WAV is closed and the song queued. Import does the same with an uploaded file.
3. **Worker**: decodes and trims to `audio.wav`, then runs the pipeline. Each step writes
   `status`, `step` and `progress` into `meta.json`, which the page shows in the library.
4. **Play along**: the page loads the song's `tab.json`, fetches the audio as a blob (so seeking
   works without HTTP range support) and redraws the tab and fretboard every animation frame from
   `audio.currentTime`.

## Why a local web page and not tkinter

audiosort is tkinter, and the first version here was planned that way. The play-along view needs
a smoothly scrolling canvas, half-speed playback that keeps pitch (`preservesPitch` on an
`<audio>` element), and a drawn fretboard. In a browser those are a few lines each. In tkinter,
pitch-preserving slow playback alone would mean a time-stretch library and an audio output stream.
The server is stdlib `http.server`, so the page costs no dependency.

## Why one worker thread

demucs and the note model each use every core (or the whole GPU). Two songs at once run no faster than one after the
other, and use twice the memory. Jobs that were queued or running when the app closed are queued
again at the next start.

## Restarting

The library lives in `meta.json` files, not memory, so quitting at any point loses at most the
job in progress, which restarts. A recording cut off by a crash leaves a WAV with an unfinished
header; prepare reads what it can.
