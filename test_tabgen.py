"""Self-check: fret assignment on known shapes, then the note model on synthesized plucks.

py test_tabgen.py  ->  one PASS/FAIL line per check, then PASS test_tabgen
"""
import sys
import tempfile
from pathlib import Path

import numpy as np

import tabgen

STD = tabgen.TUNINGS["Standard (EADGBE)"]
fails = 0


def check(name, ok, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"))
    fails += not ok


def frets(ev):
    return {s: f for s, f, _ in ev["n"]}


# open E major, all six notes struck together -> the cowboy chord, not a barre up the neck
e_major = [(0.0, 1.0, p, 0.8) for p in (40, 47, 52, 56, 59, 64)]
ev = tabgen.assign_frets(e_major, STD, 19)
check("open E chord", len(ev) == 1 and frets(ev[0]) == {0: 0, 1: 2, 2: 2, 3: 1, 4: 0, 5: 0}, ev)

# C major scale from C3: one hand position, no shifts (open or 2nd position are both how people play it)
scale = [(i * 0.3, i * 0.3 + 0.25, p, 0.7) for i, p in enumerate((48, 50, 52, 53, 55, 57, 59, 60))]
ev = tabgen.assign_frets(scale, STD, 19)
fretted = [f for e in ev for f in frets(e).values() if f]
check("scale in one position", len(ev) == 8 and max(fretted) - min(fretted) <= 3 and max(fretted) <= 5, ev)
check("pitches kept", [e["n"][0][2] for e in ev] == [48, 50, 52, 53, 55, 57, 59, 60], ev)

# a lick at the 12th fret stays there instead of bouncing to open strings
lick = [(i * 0.2, i * 0.2 + 0.15, p, 0.7) for i, p in enumerate((64 + 12, 62 + 12, 64 + 12, 67 + 12))]
ev = tabgen.assign_frets(lick, STD, 19)
check("high lick stays up the neck", all(f >= 10 for e in ev for f in frets(e).values()), ev)

check("bass folds up an octave", tabgen.fit_range(30, STD, 19) == 42)
check("whistle folds down", tabgen.fit_range(100, STD, 19) == 76)
check("7 notes fit on 6 strings", len(tabgen.fingerings([(p, 0.5) for p in range(52, 59)], STD, 19)) > 0)

txt = tabgen.ascii_tab(tabgen.assign_frets(scale, STD, 19), STD, {"tempo": 100, "beats": [0.0]})
check("ascii tab has 6 strings", sum(1 for line in txt.splitlines() if line.endswith("|")) == 6, txt)

# chords: two seconds of C major notes (C E G across octaves), then two of A minor (A C E)
post = np.zeros((345, 88))
post[:172, [48 - 21, 52 - 21, 55 - 21, 60 - 21, 64 - 21]] = 0.8
post[172:, [45 - 21, 57 - 21, 60 - 21, 64 - 21]] = 0.8
got = tabgen.chords({"note": post})
check("C then Am", [c["name"] for c in got] == ["C", "Am"] and abs(got[1]["t"] - 2.0) < 0.25, got)
post = np.zeros((345, 88))  # C E G A: C6 with C in the bass, Am7 with A in the bass
post[:, [48 - 21, 52 - 21, 55 - 21, 57 - 21]] = 0.8
c6 = tabgen.chords({"note": post})
post = np.zeros((345, 88))
post[:, [45 - 21, 48 - 21, 52 - 21, 55 - 21]] = 0.8
am7 = tabgen.chords({"note": post})
check("lowest note tells C6 from Am7", [c["name"] for c in c6] == ["C"] and [c["name"] for c in am7] == ["Am"],
      (c6, am7))
grid = {"tempo": 120, "beats": list(np.arange(0, 8, 0.5)), "downbeats": [0.0, 2.0, 4.0, 6.0]}
txt = tabgen.ascii_tab(tabgen.assign_frets([(0.0, 0.4, 48, 1.0), (2.0, 2.4, 45, 1.0)], STD, 19), STD, grid,
                       chord_list=got)
rows = txt.splitlines()
names, high_e = rows[3], rows[4]
check("chord names sit over their bars", names.index("C") == high_e.index("|") + 1
      and names.index("Am") == high_e.index("|", high_e.index("|") + 1) + 1, "\n".join(rows[3:6]))

# rhythm: the grid follows the beats, and the bars come from the downbeat strength
slowing = np.cumsum(np.linspace(0.5, 0.7, 40))  # a band dragging from 120 to 86 bpm
cols, per_bar = tabgen.columns(slowing[8:30] + 0.01, {"beats": slowing, "downbeats": slowing[::4]})
check("grid follows tempo drift", per_bar == 16 and all(c % 4 == 0 for c in cols), cols)
waltz = {"beats": list(slowing), "downbeat_strength": [3.0 if i % 3 == 1 else -2.0 for i in range(40)]}
check("waltz reads as 3/4", tabgen.meter(waltz) == (3, 1), tabgen.meter(waltz))
half = {"beats": list(slowing), "downbeat_strength": [2.0, -3.0, 0.5, -3.0] * 10}  # 1 strong, 3 medium
check("downbeats on 1 and 3 still read as 4/4 from beat 1", tabgen.meter(half) == (4, 0), tabgen.meter(half))
ramp, tb = [], 0.5  # a band slowing from 120 to 90 bpm over a minute, as a beat activation
while tb < 59:
    ramp.append(tb)
    tb += 60 / (120 - 30 * tb / 60)
act = np.full(3000, 0.03)
act[np.round(np.array(ramp) * 50).astype(int)] = 0.9
act[np.round(np.array(ramp[::3]) * 50).astype(int)] = 0.15  # every third beat barely heard
got = tabgen.track_beats(act)
hit = np.mean([np.abs(got - r).min() < 0.05 for r in ramp[2:-2]])
check("beat tracker follows a slowing band", hit > 0.95, hit)
if tabgen.BEAT_ONNX.exists():
    click = np.zeros(22050 * 12, np.float32)
    for k, i in enumerate(range(0, len(click) - 2000, 11025)):  # 120 bpm, accent every 4th
        click[i:i + 2000] = np.sin(np.arange(2000) * (0.4 if k % 4 else 0.2)) * np.exp(-np.arange(2000) / 300)
    import soundfile
    soundfile.write(Path(__file__).with_name("_click.wav"), click, 22050)
    bt = tabgen.beats(Path(__file__).with_name("_click.wav"))
    Path(__file__).with_name("_click.wav").unlink()
    check("beat model finds 120 bpm", abs(bt["tempo"] - 120) < 3, bt["tempo"])
else:
    print(f"SKIP beat model (no model in {tabgen.MODELS}: python tabgen.py fetch-model)")


# the numpy STFT pair that wraps the ONNX demucs: spectrogram then inverse gives the signal back.
# Away from the edges only, and band-limited: demucs' spectrogram drops the Nyquist bin and the
# outermost frames by design.
tt = np.arange(tabgen.SEGMENT) / tabgen.SR
x = np.stack([np.sin(2 * np.pi * 440 * tt) + 0.5 * np.sin(2 * np.pi * 3000 * tt),
              np.sin(2 * np.pi * 220 * tt)]).astype(np.float32)
back = tabgen._ispec(tabgen._spec(x), tabgen.SEGMENT)
err = np.abs(back - x)[:, 4096:-4096].max()
check("stft round trip", err < 1e-4, err)
check("spec frames line up with hop", tabgen._spec(x).shape == (2, 2048, -(-tabgen.SEGMENT // 1024)))

if tabgen.DEMUCS_ONNX.exists():
    y = np.random.default_rng(2).standard_normal((2, 44100 * 3)).astype(np.float32) * 0.1
    g = tabgen.separate(y, sources=["guitar"])
    check("onnx demucs runs", g.shape == (1, 2, y.shape[1]) and np.isfinite(g).all(), g.shape)
else:
    print(f"SKIP onnx demucs (no model in {tabgen.MODELS}: python tabgen.py fetch-model)")


def pluck(midi, sr=22050, secs=0.6):
    """Karplus-Strong plucked string: close enough to a guitar for the note model."""
    n = int(sr / (440 * 2 ** ((midi - 69) / 12)))
    buf = np.random.default_rng(midi).uniform(-1, 1, n)
    out = np.empty(int(sr * secs))
    for i in range(len(out)):
        out[i] = buf[i % n]
        buf[i % n] = 0.996 * 0.5 * (buf[i % n] + buf[(i + 1) % n])
    return out


try:
    import basic_pitch  # noqa: F401
except ImportError:
    print("SKIP note model (basic-pitch not installed)")
else:
    want = [45, 52, 57, 60, 64]
    audio = np.concatenate([np.r_[pluck(p), np.zeros(4410)] for p in want]) * 0.5
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "plucks.wav"
        tabgen.save_audio(p, audio[None].astype(np.float32), 22050)
        notes = tabgen.model_to_notes(tabgen.run_model(p))
    got = [n for e in tabgen.assign_frets(notes, STD, 19) for _, _, n in e["n"]]
    check("plucks come out as the right notes", got == want, (got, notes))

# saved versions (app.py): the editor's notes are checked, then saved next to the song with a text tab
import app  # noqa: E402

with tempfile.TemporaryDirectory() as d:
    app.LIB = Path(d)
    sid = app.new_song("Test song", "import")
    base = {"tuning": STD, "tempo": 120, "beats": list(np.arange(0, 4, 0.5)), "downbeats": [0.0, 2.0], "meter": 4,
            "bar_phase": 0, "settings": {}, "events": [], "chords": []}
    edit = app.clean_edit(base, [{"t": 0.5, "d": 0.25, "n": [[1, 3, 0], [1, 5, 0], [9, 1, 0]]},
                                 {"t": 0.0, "d": 1, "n": [[0, 99, 0]]}],
                          [{"t": 0, "d": 9, "name": "C"}, {"t": 1, "d": 1, "name": "G"}, {"t": 2, "d": 1, "name": " "}])
    check("an edit keeps one note per string, real frets, pitch from the tuning",
          edit["events"] == [{"t": 0.5, "d": 0.25, "n": [[1, 5, 50]]}], edit["events"])
    got = [(c["name"], c["d"]) for c in edit["chords"]]
    check("an edited chord lasts until the next", got == [("C", 1.0), ("G", 1.0)], got)
    vid = app.save_version(sid, "Mine", edit)
    vdir = Path(d) / sid / "versions"
    check("a saved version has its tab, text tab and MIDI",
          app.load_tab(sid, vid)["events"] == edit["events"] and "|" in (vdir / f"{vid}.txt").read_text()
          and (vdir / f"{vid}.mid").exists() and [v["name"] for v in app.read_meta(sid)["versions"]] == ["Mine"])
    app.delete_version(sid, vid)
    check("a deleted version is gone", not list(vdir.iterdir()) and app.read_meta(sid)["versions"] == [])

print("PASS test_tabgen" if not fails else f"FAIL test_tabgen ({fails})")
sys.exit(bool(fails))
