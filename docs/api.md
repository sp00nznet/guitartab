# HTTP API

Served by `app.py` on `http://127.0.0.1:8765` (`GUITARTAB_PORT` overrides). Bound to loopback
only: anything that can reach it can start a recording. Errors are `{"error": "<sentence>"}` with
a 4xx/5xx status. `<id>` is a song folder name (`2026-12-07_214727`, `_2` and up if two start in
the same second); anything else is a 404.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/` | | the page |
| GET | `/api/state` | | `{recording, songs, demucs, tunings, defaults, now_playing}` |
| GET | `/api/sources` | | `[{label, index}]`, default output first |
| POST | `/api/record/start` | `{index: int or null, separate: bool}` | `{id}`. 500 if the device won't open or a recording is running |
| POST | `/api/record/stop` | `{}` | `{id}` (null if nothing was recording); the song is queued |
| POST | `/api/import` | raw file bytes; headers `X-Filename` (URL-encoded), `X-Separate: 1/0` | `{id}`. 400 for an extension that isn't audio |
| GET | `/api/song/<id>` | | `{meta, tab, has_stem, log}` (`tab` null until ready, `log` is the error trace if it failed) |
| GET | `/api/song/<id>/audio/mix` | | `audio/wav` |
| GET | `/api/song/<id>/audio/guitar` | | `audio/wav`, the demucs stem; 404 if not separated |
| GET | `/api/song/<id>/tab.txt` | | text tab, as a download named after the song |
| GET | `/api/song/<id>/notes.mid` | | MIDI, as a download |
| POST | `/api/song/<id>/rename` | `{title}` | `{ok}` |
| POST | `/api/song/<id>/retab` | any of `{tuning, onset, frame, min_ms, max_fret}` | `{ok}`; queued, fast. 409 before the first analysis |
| POST | `/api/song/<id>/redo` | `{separate: bool}` | `{ok}`; reruns separation and the model |
| POST | `/api/song/<id>/delete` | `{}` | `{ok}`; removes the folder. 409 while it's recording |
| POST | `/api/song/<id>/save` | `{name, base, events, chords, id}` | `{id}`: saves an edited tab as a version. `base` is the version it was edited from (`null`: the machine tab), whose tuning and beats it keeps; `id` overwrites that version, `null` makes a new one. Notes are checked (one per string per event, frets 0-30, pitch from the tuning) and chords cut to end where the next starts. 400 if it isn't a tab |
| GET | `/api/song/<id>/version/<vid>` | | `{name, saved, tab}` |
| POST | `/api/song/<id>/unsave` | `{id}` | `{ok}`; deletes that version |

`tab.txt` and `notes.mid` take `?v=<vid>` for a saved version's.

`recording` in `/api/state`:

```json
{"id": "2026-12-07_214728", "secs": 3.1, "db": -23.9, "title": null,
 "device": "Speakers (High Definition Audio Device) [Loopback]"}
```

A song in `songs`:

```json
{"id": "2026-12-07_214727", "title": "Bank Shot title", "status": "processing",
 "step": "Isolating guitar (demucs)", "error": null, "duration": 196.85,
 "created": 1796708847.17, "source": "import",
 "versions": [{"id": "v1796710800000", "name": "My version 1", "saved": 1796710800.0}]}
```

`status` is one of `new`, `recording`, `queued`, `processing`, `ready`, `error`.

`tab` (also `tab.json` on disk):

```json
{"tuning": [40, 45, 50, 55, 59, 64], "tuning_name": "Standard (EADGBE)", "tempo": 69.8,
 "beats": [1.324, 2.183], "downbeats": [1.324], "downbeat_strength": [3.1, -4.2],
 "meter": 4, "bar_phase": 0, "chords": [{"t": 1.2, "d": 2.4, "name": "Am"}],
 "settings": {"tuning": "...", "max_fret": 19, "onset": 0.6, "frame": 0.4, "min_ms": 70},
 "events": [{"t": 41.61, "d": 0.42, "n": [[5, 3, 67]]}]}
```

`meter` is beats per bar (3 or 4) and `bar_phase` the index in `beats` of a beat that starts a
bar; draw bar lines from those rather than from `downbeats`, which on guitar often marks beat 3
as well ([rhythm.md](rhythm.md)). `chords` are the harmony's names (major and minor only), present only where the guitar plays
chords ([chords.md](chords.md)). Each event is a note or chord starting at `t` seconds and lasting `d`. `n` lists
`[string, fret, midi]`, string 0 being the lowest.
