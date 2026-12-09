# Data model: the song library

No database. Each song is a folder under `%USERPROFILE%\Music\guitartab\` (`GUITARTAB_LIB`
overrides), named for when it started: `2026-12-07_214727`. The folder name is the song id.

| File | Written by | What it is |
|---|---|---|
| `meta.json` | app | The song's record, below. Written to `.tmp` and renamed, under a lock |
| `input.<ext>` | app | The capture or upload, until prepare has turned it into `audio.wav`; then deleted |
| `audio.wav` | prepare | 44.1 kHz 16-bit, silence trimmed. What "Full mix" plays |
| `guitar.wav` | tabgen | demucs guitar stem. What "Guitar only" plays. Absent if separation was off |
| `model.npz` | tabgen | basic-pitch's raw output (`note`, `onset`, `contour` posteriorgrams). Re-tabbing reads this |
| `beats.json` | tabgen | `{tempo, beats: [seconds], downbeats: [seconds], downbeat_strength: [logit per beat]}`. Songs made before the beat model have only `tempo` and `beats`; they read as 4/4 from the first beat. `downbeat_strength` is absent without the model |
| `tab.json` | tabgen | The tab the page draws (shape in [api.md](api.md)) |
| `tab.txt` | tabgen | Plain-text tab, 16th-note grid following the beats, four bars per line, bar lines on the downbeats, chord names above |
| `notes.mid` | tabgen | The detected notes as MIDI (steel-string guitar, program 25) |
| `versions/<vid>.json` | app | A version saved in the editor: `{name, saved, tab}`, the tab in `tab.json`'s shape. `vid` is `v` and the save time in ms |
| `versions/<vid>.txt`, `.mid` | app | That version's text tab and MIDI, written when it's saved |
| `error.log` | app | Python traceback of the last failed job |

## meta.json

| Key | Meaning |
|---|---|
| `id` | Folder name |
| `title` | Shown everywhere; from Spotify, the imported file's name, or "Capture <date>". Renaming changes only this |
| `source` | `capture` or `import` |
| `created` | Unix time |
| `status` | `new`, `recording`, `queued`, `processing`, `ready`, `error` |
| `step`, `progress` | What the worker is doing, and how far (0-1), while processing |
| `error` | One-line error when `status` is `error` |
| `separate` | Whether this song was queued with guitar isolation |
| `separated`, `device` | Whether a stem was made, and on `cpu` or `cuda` |
| `duration` | Seconds of `audio.wav` |
| `settings` | The last tab settings (`tuning`, `onset`, `frame`, `min_ms`, `max_fret`) |
| `auto_title` | True while the title is the "Capture ..." placeholder |
| `versions` | The saved versions, `[{id, name, saved}]`, oldest first; absent until the first save |

Saved versions are copies, not changes: `tab.json` stays the machine transcription, and
Regenerate and Re-analyze rewrite only it. A version keeps its own tuning, beats and bar lines from
when it was saved.

Deleting a song removes its folder, versions included. Nothing else refers to it.
