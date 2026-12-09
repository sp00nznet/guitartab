# guitartab

Records whatever your PC is playing (Spotify, YouTube, anything) and turns it into guitar tab
you can play along to, with the song scrolling past a playhead and the notes lit on a fretboard.
When the machine gets a note wrong, fix it in the tab and save your version.

## Status

v0.2.0, alpha, Windows only for now: a download that runs without Python, or from source on
Python 3.10+. Recording, import, guitar isolation, note detection, fret choice, bar lines, chord
names, the play-along view, slow-down, A-B loop, a tab editor with saved versions, and text and
MIDI export all work.

Tabs are machine transcriptions. A clean single guitar comes out close; a dense band mix comes
out as a sketch that needs your ear (and the editor). Bends, slides and hammer-ons aren't marked
([why](docs/accuracy.md#tried-and-dropped-bends-slides-hammer-ons-2026-12-07)).

**How close**, measured against GuitarSet's 360 hand-annotated guitar recordings
([docs/accuracy.md](docs/accuracy.md)):

- notes: it finds 82% of the real notes, and 82% of the notes it writes are real (F1 0.814);
- strings: the note on the string the player actually used 71% of the time;
- bars: on solo guitar, 35-44% of notes land in exactly the right 16th of the bar; with a band,
  the beat is right 84% of the time on 997 songs ([docs/rhythm.md](docs/rhythm.md));
- chords: the root of the chord is right 70-84% of the time on strummed parts, jazz voicings
  included ([docs/chords.md](docs/chords.md)).

**How fast**: a 3:16 song goes from import to tab in 22 seconds with guitar isolation on a
graphics card (any make, through DirectML), about a minute and a half without one.

## Screenshots

![Play-along view: a strummed part with its chord names, bar lines, the playhead and the fretboard](docs/screenshots/play-along.png)

| A single-note solo | The text tab |
|---|---|
| ![A jazz solo in the play-along view](docs/screenshots/solo.png) | ![The same rock part as a text tab, chord names over the bars](docs/screenshots/text-tab.png) |
| **Editing, on a saved version** | **The download on a clean Windows 10 PC** |
| ![The editor: one note picked on the tab and the fretboard, the version in the library](docs/screenshots/editor.png) | ![The Windows download running in Edge on a fresh Windows 10 machine](docs/screenshots/windows-vm.png) |

The songs are GuitarSet recordings (CC-BY 4.0). Screenshots come from a running build
(`tools/screenshots.py`).

## Getting Started

### Download (Windows 10 and 11)

1. Download `guitartab-0.2.0-windows-x64.zip` (266 MB) from
   [Releases](https://github.com/sp00nznet/guitartab/releases) and unzip it anywhere.
2. Double-click `guitartab.exe`. Your browser opens on the app. Close the black window to quit.

The first time, Windows may say "Windows protected your PC", because the build isn't signed: click
**More info**, then **Run anyway**. Everything is in the folder, both models included: no Python,
no setup. It's 520 MB unzipped. How it's built: [docs/building.md](docs/building.md).

### From source, the quick way

1. Download the repo as a zip and extract it anywhere.
2. Double-click `Setup.cmd`. It checks for Python 3.10+, makes guitartab its own environment
   (`.venv`, so nothing else on your PC changes), says what it wants to install and how big it is,
   and asks first. Say yes to the **models** (190 MB) unless disk space is tight: guitar
   isolation makes tabs of full-band songs much cleaner, the beat model puts the bar lines in the
   right place, and both run on any graphics card. If something fails it prints one line and
   keeps the details in `setup.log`.
3. Double-click `GuitarTab.cmd`. Your browser opens on the app. Close the black window to quit.

### From source, step by step

Prerequisites: Windows 10 or 11, Python 3.10 or newer (tested on 3.13.14).

1. Check Python:
   ```
   > py --version
   Python 3.13.14
   ```
   If `py` isn't found, install Python from python.org (tick "Add to PATH"), or use `python` in
   place of `py` below. If `python` opens the Microsoft Store, that's Windows' alias: install real
   Python, or turn the alias off under Settings > Apps > Advanced app settings > App execution
   aliases.
2. Make guitartab's environment, install the packages into it, then basic-pitch **without its
   dependencies** (its TensorFlow pin has no Python 3.13 wheel; it runs on onnxruntime instead,
   see [docs/pipeline.md](docs/pipeline.md)). About 580 MB in `.venv`, 4 minutes:
   ```
   > py -m venv .venv
   > .venv\Scripts\python -m pip install -r requirements.txt
   > .venv\Scripts\python -m pip install --no-deps basic-pitch==0.4.0
   ```
   A plain `pip install basic-pitch` on 3.13 ends in `Cannot import 'setuptools.build_meta'`
   while trying to build numpy 1.23. That's the pin, not your machine. On Windows the requirements
   install `onnxruntime-directml`, which runs on any GPU; it can't share an environment with plain
   `onnxruntime`, which is the other reason for `.venv`.
3. Optional, the guitar isolation and beat models (190 MB, to `%LOCALAPPDATA%\guitartab\models`):
   ```
   > .venv\Scripts\python tabgen.py fetch-model
   downloading https://github.com/sp00nznet/guitartab/releases/download/models-1/htdemucs_6s.onnx
   saved C:\Users\you\AppData\Local\guitartab\models\htdemucs_6s.onnx
   downloading https://github.com/sp00nznet/guitartab/releases/download/models-1/beat_this_final0.onnx
   saved C:\Users\you\AppData\Local\guitartab\models\beat_this_final0.onnx
   ```
   Each file is checked against its SHA-256 before it's kept. To make the models yourself
   instead: `pip install demucs beat-this onnx`, then `python tools/export_demucs.py` and
   `python tools/export_beat_this.py` ([docs/onnx.md](docs/onnx.md), [docs/rhythm.md](docs/rhythm.md)).
4. Run the self-check. Each check prints a line, and the last one is the verdict:
   ```
   > .venv\Scripts\python test_tabgen.py
   PASS open E chord
   PASS scale in one position
   ...
   PASS a deleted version is gone
   PASS test_tabgen
   ```
   Without the models, `beat model finds 120 bpm` and `onnx demucs runs` are `SKIP` lines instead.
5. Start it: `.venv\Scripts\python app.py` (or double-click `GuitarTab.cmd`). It prints
   `guitartab 0.2.0 running at http://127.0.0.1:8765/` and opens that in your browser.

## Usage

**Make a tab from what's playing**

1. The source box starts on your default output, which is what you hear. Pick another `Output:`
   if your music goes somewhere else (headphones, a mixer channel), or an `Input:` to record a
   microphone or a guitar through an interface.
2. Click **● Record**, then play the song. If Spotify is playing, the song's title is picked up
   from its window. The meter should move; if it doesn't, the sound is going to another source.
3. Click **■ Stop** when the song ends. Silence before and after is trimmed. The song shows in
   the library as *waiting*, then each step, then *ready*.

Or drop an mp3, wav, flac, ogg or m4a on the library, or use **Import file…**.

**Play along**

- **Space** plays and pauses. The tab scrolls past the orange playhead; the fretboard lights the
  notes sounding now and rings the next one.
- **Speed** slows it to 50-85% without changing the pitch.
- **A** and **B** set a loop (press them at the start and end of the hard bit); **Esc** clears it.
- **Guitar only** plays the isolated guitar, handy for hearing what you're meant to play.
- Click the tab to jump; scroll over it while paused to scrub. **Zoom** spreads the notes out.
- **Text** shows the tab as plain text; **Tab .txt** and **MIDI** download it.

**Fix the tab yourself**

Click **✎ Edit** above the tab. Playback pauses and clicks on the tab edit instead of seeking.

- Click a note to pick it (it gets a blue ring, and shows on the fretboard), or click an empty
  spot on a string to add a note there, on the nearest 16th.
- Type the fret: **0**-**9**, or two digits quickly for 10-24.
- **↑** / **↓** moves the note to the next string, keeping the same pitch;
  **Shift+↑** / **Shift+↓** changes the fret by one.
- **←** / **→** moves it a 16th earlier or later; **[** and **]** make it shorter or longer.
- **Delete** removes it. **Tab** jumps to the next note.
- Click a spot on the fretboard to put the picked note there.
- Click above the staff to add a chord name on the nearest beat, or to rename or remove one.
- **Ctrl+Z** undoes. **Ctrl+S**, or **Save**, keeps your changes as a version you name.

Your versions are listed under their song in the library, and in the **Version** picker next to
**✎ Edit**. The machine's own transcription is never changed, so you can always go back to it.
**Tab .txt** and **MIDI** download the version you're looking at. **Save as new…** keeps a second
version alongside the first (say, a simpler one to learn first).

**When the whole tab is off**

Open **Tab settings**:

- **Tuning**: Standard, Drop D, half step down, whole step down, Open G, DADGAD.
- **Notes**: toward *more* catches quiet notes and adds mistakes; toward *only clear notes*
  drops ghost notes and some real ones.
- **Shortest note**: raise it if the tab is full of tiny flickers.
- **Highest fret**: cap it to keep a part in the lower positions.

**Regenerate tab** applies these in about a second. **Re-analyze** runs detection again from
the audio, with or without isolation per the header checkbox. Both remake the machine
transcription only: your saved versions stay as they are.

Songs are kept in `%USERPROFILE%\Music\guitartab\`, one folder each, versions included
([docs/data-model.md](docs/data-model.md)).

## Development

It's Python and one HTML page, with no build step to run it. Lint and test:

```
> py -m ruff check .
All checks passed!
> .venv\Scripts\python test_tabgen.py
PASS test_tabgen
```

**The Windows download**: `powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1`
writes `build\guitartab-<version>-windows-x64.zip` ([docs/building.md](docs/building.md)).

**The models** are made by `tools/export_demucs.py` and `tools/export_beat_this.py`, which need
PyTorch (`pip install demucs beat-this onnx`), so they run on a developer's machine, not a user's.
[docs/onnx.md](docs/onnx.md) covers what's in the isolation graph, the checks against PyTorch, and
the DirectML bug the exporter works around; [docs/rhythm.md](docs/rhythm.md) the beat model.

**The accuracy harness** scores the whole pipeline against GuitarSet. The corpus is about 700 MB,
downloaded once, outside the repo; without it the run prints `SKIP`:

```
> .venv\Scripts\python harness.py fetch
GuitarSet ready in C:\Users\you\AppData\Local\guitartab\guitarset
> .venv\Scripts\python harness.py run
all    144/360 pass   note F1 0.814 (P 0.821 R 0.824)   string on detected 0.714   string on true notes 0.725
       rhythm (solos): beat F 0.699   notes in the right 16th of the bar 0.392
...
PASS harness: 144/360 tracks, no regression
```

The first run takes about 7 minutes (the note and beat models on 360 recordings, cached after);
later runs about 30 seconds. It exits 1 if any figure drops below `harness/baseline.json`. Run it
before any change to `tabgen.py` lands.

How it works: [docs/architecture.md](docs/architecture.md) (the parts),
[docs/pipeline.md](docs/pipeline.md) (audio to tab, and why), [docs/onnx.md](docs/onnx.md) (guitar
isolation on any GPU), [docs/rhythm.md](docs/rhythm.md) (beats and bars),
[docs/chords.md](docs/chords.md) (chord names), [docs/api.md](docs/api.md) (the local HTTP API),
[docs/building.md](docs/building.md) (the Windows build). `GUITARTAB_LIB`, `GUITARTAB_PORT` and
`GUITARTAB_MODELS` move the library, the port and the model folder.

## Credits

- [basic-pitch](https://github.com/spotify/basic-pitch) by Spotify (Apache-2.0): note detection.
- [Demucs](https://github.com/facebookresearch/demucs) by Meta (MIT): guitar isolation. Its
  `htdemucs_6s` weights, converted to ONNX, are the `models-1` release asset.
- [Beat This!](https://github.com/CPJKU/beat_this) by Foscarin, Schlüter and Widmer, JKU Linz (MIT):
  beats and downbeats. Its `final0` weights, converted to ONNX, are a `models-1` release asset.
- [ONNX Runtime](https://onnxruntime.ai) by Microsoft (MIT): runs all three models, DirectML on Windows.
- [librosa](https://librosa.org) (ISC): decoding, mel filters, and beat tracking without the model.
- [GuitarSet](https://guitarset.weebly.com/) by Xi, Bittner, Pauwels, Ye and Bello (CC-BY 4.0): the
  accuracy harness's ground truth, and the string preferences in `fingering.json` (PROVENANCE.md).
- [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) (MIT): WASAPI loopback capture.
- The recorder comes from [audiosort](https://github.com/sp00nznet/audiosort).

From source, the libraries are installed by pip, not vendored here; the Windows download carries
them, each with its license. Third-party notices: [NOTICE](NOTICE).

## License

MIT. See [LICENSE](LICENSE).
