# Changelog

All notable changes, newest first. Format: [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Fixed
- `fetch-model` (and Setup.cmd's model step) could stall just short of the end of each model and
  hang forever: Python's urllib never got the last bytes from GitHub's download servers. It now
  downloads with `requests` (both models in seconds), and a download that gets no data for a
  minute stops, removes the partial file and says to run it again.

## [0.2.0] - 2026-12-08

### Added
- A tab editor: **✎ Edit** above the tab, then click a note to pick it or a string to add one,
  type the fret, move it to another string at the same pitch, nudge it by a 16th, change its length,
  delete it, or click the fretboard to put it there; click above the staff for chord names. Undo,
  Ctrl+S. README "Fix the tab yourself".
- Saved versions: Save keeps the edit as a named version next to the song (`versions/`), listed
  under the song in the library and in the Version picker. The machine transcription is never
  overwritten, and Regenerate and Re-analyze leave versions alone. Text and MIDI downloads follow
  the version on screen. API: `save`, `version/<vid>`, `unsave`, `?v=` on the downloads.
- A Windows download: `guitartab-0.2.0-windows-x64.zip` (266 MB), unzip and double-click
  `guitartab.exe`. Python, every package and both models are inside, so there is no setup; it was
  tested on a clean Windows 10 VM. Made by `tools/build_windows.ps1` (PyInstaller).
  docs/building.md.
- `tools/screenshots.py`: README screenshots from a running build, in a headless browser.
- The version is printed at startup.
- Accuracy harness against GuitarSet (`harness.py fetch / run / learn`): note F1 and right-string
  accuracy over 360 recordings, dev/test split by player, fails on regression. docs/accuracy.md.
- `fingering.json`: which string players choose for each pitch, learned from GuitarSet's dev
  players (CC-BY 4.0, PROVENANCE.md).

- Guitar isolation on ONNX (`htdemucs_6s.onnx`, `tools/export_demucs.py`): any GPU through
  DirectML on Windows, CUDA or CoreML elsewhere, no PyTorch. A 3:16 song isolates in 8.7 s on an
  RTX 5070 (was 96 s on CPU); import to tab in 24 s (was 106 s). Matches demucs on PyTorch to
  70 dB SDR. docs/onnx.md.
- `python tabgen.py fetch-model` downloads the model, SHA-256 checked.
- Isolation progress in percent on the song.

- Beats and downbeats from Beat This! (CPJKU, MIT) on ONNX, `tools/export_beat_this.py`. The text tab
  and the play-along view put bar lines on the downbeats, read 3/4 as well as 4/4, and the 16th grid
  follows the beats instead of one tempo. Notes in the right 16th of the bar on GuitarSet solos:
  0.261 dev / 0.207 test, was 0.052 / 0.036. docs/rhythm.md.
- A beat tracker over Beat This!'s output (librosa's dynamic programming along a smoothed,
  octave-folded tempo curve) keeps beats evenly spaced and follows bands that drift. Notes in the
  right 16th of the bar: 0.436 dev / 0.347 test, from 0.261 / 0.207 with peak picking.
- The harness scores rhythm: beat F and bar slot on the solo tracks.
- Chord names (major and minor) above the tab and in `tab.txt`, from the note model's output, shown
  only where the guitar plays chords, read from the notes plus the lowest note sounding (which
  separates C6 from Am7 and rootless maj7 voicings from minor chords). GuitarSet comps: root 0.843
  dev / 0.703 test. docs/chords.md.
- GTZAN in the harness (`fetch` downloads it, 1.2 GB): rhythm on 997 clips with a band. Beat F 0.838,
  beats on the right beat of the bar 0.670.
- `fetch-model` also downloads the 78 MB beat model.

### Fixed
- The current chord's name stays readable at the left edge of the scrolling tab, instead of being
  clipped by the string names.

### Changed
- README rewritten for players: plain accuracy figures, the editor, no internal links.
- Public: CI (ruff and the self-check on every push), CONTRIBUTING.md; `fetch-model` and the
  release downloads no longer need a GitHub login.
- Setup.cmd installs into its own `.venv` (Windows gets `onnxruntime-directml`, which can't share an
  environment with plain `onnxruntime`), and offers the 115 MB model instead of PyTorch.
  GuitarTab.cmd runs from `.venv`.
- Tried bends, slides and hammer-ons and left them out: neither basic-pitch's output nor pyin tells
  them from re-picked notes well enough (best: 14% of slides found at 49% precision).
  docs/accuracy.md.
- Fret assignment is a hand-position Viterbi with the learned string preference. Right string
  0.513 -> 0.714 on GuitarSet; solos 0.358 -> 0.676. Tracks passing 47 -> 144 of 360.
- Note defaults tuned on GuitarSet: onset 0.6, frame 0.4, shortest note 70 ms, overtone cut 0.6,
  chord window 20 ms. Note F1 0.788 -> 0.814.

## [0.1.0] - 2026-12-07

### Added
- Record any Windows output (WASAPI loopback) or input; Spotify's current song becomes the title.
- Import mp3, wav, flac, ogg and m4a files, by button or drag and drop.
- Guitar isolation with demucs `htdemucs_6s` (optional, GPU when PyTorch has CUDA).
- Note detection with basic-pitch's ONNX model, cached so tab settings re-apply in a second.
- Fret assignment: playable chord shapes, overtone filter, Viterbi over hand movement.
- Six tunings, note sensitivity, shortest note and highest fret settings.
- Play-along page: scrolling tab with playhead, live fretboard, 50-100% speed with pitch kept,
  A-B loop, full mix or guitar-only playback, click and scroll to seek.
- Text tab and MIDI export.
- `Setup.cmd` quick start, `GuitarTab.cmd` launcher, `test_tabgen.py` self-check.
