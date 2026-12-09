"""Accuracy harness: score tabgen against GuitarSet, the 360 annotated recordings with string/fret ground truth.

  py harness.py fetch                 download GuitarSet (~700 MB) and GTZAN (~1.2 GB, rhythm on band music) once
  py harness.py run                   score every track, compare with harness/baseline.json, exit 1 on regression
  py harness.py run --split dev       players 00-02 only (what tuning is done against); test = 03-05
  py harness.py run --update          accept the current figures as the new baseline
  py harness.py learn                 rebuild fingering.json (string preferences) from the dev split

The corpora live outside the repo (GUITARSET and GTZAN, default %LOCALAPPDATA%/guitartab/guitarset and
.../gtzan); without one, `run` prints SKIP for it and scores the rest. Model output is cached per track,
so a rerun after changing anything downstream of the note model takes seconds.
Metrics and why they were chosen: docs/accuracy.md.
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys
import zipfile
from datetime import date
from pathlib import Path
from urllib.request import urlopen

import numpy as np

import tabgen

CORPUS = Path(os.environ.get("GUITARSET")
              or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "guitartab" / "guitarset")
ZENODO = "https://zenodo.org/api/records/3371780/files/{}/content"  # GuitarSet 1.1.0, CC-BY 4.0
BAND = Path(os.environ.get("GTZAN") or CORPUS.parent / "gtzan")  # rhythm on songs with a band
GTZAN_AUDIO = "https://huggingface.co/datasets/marsyas/gtzan/resolve/main/data/genres.tar.gz"
GTZAN_BEATS = "https://codeload.github.com/CPJKU/beat_this_annotations/tar.gz/refs/heads/main"  # MIT
HERE = Path(__file__).with_name("harness")
BASELINE, HISTORY = HERE / "baseline.json", HERE / "history.csv"
STD = tabgen.TUNINGS["Standard (EADGBE)"]  # GuitarSet is all standard tuning
PASS_F1, PASS_STRING = 0.75, 0.75  # a track passes when both hold; see docs/accuracy.md
SLACK = 0.005  # a mean may drift this much from the baseline before it counts as a regression


def fetch():
    CORPUS.mkdir(parents=True, exist_ok=True)
    for name, folder in (("annotation.zip", "annotation"), ("audio_mono-mic.zip", "audio_mono-mic")):
        if (CORPUS / folder).is_dir():
            continue
        z = CORPUS / name
        if not z.exists():
            print(f"downloading {name} ...", flush=True)
            with urlopen(ZENODO.format(name)) as r, open(z.with_suffix(".part"), "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            z.with_suffix(".part").replace(z)
        zipfile.ZipFile(z).extractall(CORPUS / folder)
        z.unlink()
    print(f"GuitarSet ready in {CORPUS}")
    fetch_band()


def fetch_band():
    """GTZAN, for rhythm on real songs: 1000 30 s clips of ten genres (1.2 GB) and the beat and
    downbeat annotations CPJKU keeps for Beat This!, which left GTZAN out of training. The clips are
    copyrighted music used as a research benchmark: local use only, never in the repo."""
    import tarfile
    for folder in ("audio", "beats"):
        (BAND / folder).mkdir(parents=True, exist_ok=True)
    if len(list((BAND / "beats").glob("*.beats"))) < 999:
        print("downloading GTZAN beat annotations ...", flush=True)
        with urlopen(GTZAN_BEATS) as r, tarfile.open(fileobj=r, mode="r|gz") as tar:
            seen = False
            for m in tar:
                if m.isfile() and "/gtzan/annotations/beats/" in m.name and m.name.endswith(".beats"):
                    (BAND / "beats" / Path(m.name).name).write_bytes(tar.extractfile(m).read())
                    seen = True
                elif seen and "/gtzan/" not in m.name:
                    break  # past the gtzan folder; the rest of the archive is other datasets
    if len(list((BAND / "audio").glob("*.wav"))) >= 999:
        print(f"GTZAN ready in {BAND}")
        return
    print("downloading GTZAN audio (1.2 GB) ...", flush=True)
    with urlopen(GTZAN_AUDIO) as r, tarfile.open(fileobj=r, mode="r|gz") as tar:
        for m in tar:  # genres/blues/blues.00000.wav -> gtzan_blues_00000.wav (skips macOS ._ files)
            hit = re.fullmatch(r"([a-z]+)\.(\d{5})\.wav", Path(m.name).name)
            if m.isfile() and hit:
                (BAND / "audio" / f"gtzan_{hit[1]}_{hit[2]}.wav").write_bytes(tar.extractfile(m).read())
    print(f"GTZAN ready in {BAND}")


def band_tracks(split):
    """GTZAN clips with both audio and annotations. Even clip numbers are dev, odd are test."""
    import soundfile

    def readable(p):  # GTZAN's jazz.00054 is a known broken file
        try:
            return soundfile.info(str(p)).frames > 0
        except RuntimeError:
            return False
    have = {p.stem for p in (BAND / "audio").glob("*.wav") if readable(p)} if (BAND / "audio").is_dir() else set()
    out = sorted(p for p in (BAND / "beats").glob("*.beats") if p.stem in have) if have else []
    return [p for p in out if split is None or (int(p.stem[-5:]) % 2 == 0) == (split == "dev")]


def score_band(beats_path):
    """Beat F, downbeat F of the tab's bar lines, and bar slot with the true beats as the events:
    how many of them the tab's grid puts on the right beat of the bar."""
    import mir_eval
    ann = np.loadtxt(beats_path, ndmin=2)
    gb = ann[:, 0]
    which = tabgen.BEAT_ONNX.stem if tabgen.BEAT_ONNX.exists() else "librosa"
    cache = BAND / "cache" / f"{beats_path.stem}.{which}.v3.json"
    if not cache.exists():
        cache.parent.mkdir(exist_ok=True)
        cache.write_text(json.dumps(tabgen.beats(BAND / "audio" / (beats_path.stem + ".wav"))))
    est = json.loads(cache.read_text())
    bt = np.array(est["beats"])
    trim = mir_eval.beat.trim_beats
    out = {"band_beat_f": mir_eval.beat.f_measure(trim(gb), trim(bt))}
    if ann.shape[1] < 2:  # six jazz clips are annotated with beats only
        return out
    gd = ann[ann[:, 1] == 1, 0]
    per, phase = tabgen.meter(est)
    bars = bt[phase % per::per] if len(bt) else bt
    gc, gper = tabgen.columns(gb, {"beats": gb, "downbeats": gd})
    ec, eper = tabgen.columns(gb, est)
    return {**out, "band_downbeat_f": mir_eval.beat.f_measure(trim(gd), trim(bars)) if len(gd) > 1 else 0.0,
            "band_bar_slot": float(np.mean(gc % gper == ec % eper))}


def tracks(split):
    ann = sorted((CORPUS / "annotation").rglob("*.jams"))
    keep = {"dev": ("00", "01", "02"), "test": ("03", "04", "05")}.get(split)
    return [a for a in ann if keep is None or a.name[:2] in keep]


def ground_truth(jams_path):
    """[(start, end, midi, string)] from a GuitarSet JAMS file. String 0 = low E."""
    notes = []
    for a in json.loads(jams_path.read_text())["annotations"]:
        if a["namespace"] != "note_midi":
            continue
        s = int(a["annotation_metadata"]["data_source"])
        data = a["data"]
        if isinstance(data, dict):  # JAMS allows column form too
            data = [dict(zip(data, row, strict=True)) for row in zip(*data.values(), strict=True)]
        notes += [(d["time"], d["time"] + d["duration"], round(d["value"]), s) for d in data]
    return sorted(notes)


def model_output(jams_path):
    cache = CORPUS / "cache" / (jams_path.stem + ".npz")
    if not cache.exists():
        audio = next((CORPUS / "audio_mono-mic").rglob(jams_path.stem + "_mic.wav"))
        cache.parent.mkdir(exist_ok=True)
        np.savez_compressed(cache, **tabgen.run_model(audio))
    raw = np.load(cache)
    return {k: raw[k] for k in raw.files}


def hz(midi):
    return 440.0 * 2 ** ((np.asarray(midi, float) - 69) / 12)


def match(ref, est):
    """Pairs (i, j) of ref/est notes with the same pitch and onsets within 50 ms (mir_eval's rule)."""
    import mir_eval
    if not ref or not est:
        return []
    ri, ei = np.array([n[:2] for n in ref]), np.array([n[:2] for n in est])
    return mir_eval.transcription.match_notes(ri, hz([n[2] for n in ref]), ei, hz([n[2] for n in est]),
                                              offset_ratio=None)


def tab_notes(events):
    return [(e["t"], e["t"] + max(e["d"], 0.05), m, s) for e in events for s, _, m in e["n"]]


def gt_beats(jams_path):
    """(beat times, downbeat times) from GuitarSet's beat_position annotation."""
    for a in json.loads(jams_path.read_text())["annotations"]:
        if a["namespace"] == "beat_position":
            d = a["data"]
            if isinstance(d, dict):
                d = [dict(zip(d, row, strict=True)) for row in zip(*d.values(), strict=True)]
            t = np.array([x["time"] for x in d])
            return t, t[np.array([x["value"]["position"] == 1 for x in d])]
    raise ValueError(f"{jams_path.name}: no beat annotation")


def rhythm(jams_path):
    """Beat F-measure, and how many true notes the tab's grid puts in the right 16th of the bar.

    Solo tracks only: Beat This! was trained on GuitarSet's comping tracks (docs/rhythm.md).
    The note times are the true onsets, so this scores the grid, not the note detection."""
    import mir_eval
    which = tabgen.BEAT_ONNX.stem if tabgen.BEAT_ONNX.exists() else "librosa"
    cache = CORPUS / "cache" / f"{jams_path.stem}.{which}.v3.json"  # v3: DP tracker; bump when beats() changes
    if not cache.exists():
        audio = next((CORPUS / "audio_mono-mic").rglob(jams_path.stem + "_mic.wav"))
        cache.parent.mkdir(exist_ok=True)
        cache.write_text(json.dumps(tabgen.beats(audio)))
    est = json.loads(cache.read_text())
    gb, gd = gt_beats(jams_path)
    onsets = [n[0] for n in ground_truth(jams_path)]
    gc, gper = tabgen.columns(onsets, {"beats": gb, "downbeats": gd})
    ec, eper = tabgen.columns(onsets, est)
    trim = mir_eval.beat.trim_beats
    return {"beat_f": mir_eval.beat.f_measure(trim(gb), trim(np.array(est["beats"]))),
            "bar_slot": float(np.mean(gc % gper == ec % eper))}


def chord_scores(jams_path, events):
    """Chord root and major/minor accuracy against the lead sheet (mir_eval, time-weighted), of the
    chords the app shows. Comping tracks only: over solo lines the app hides chord names."""
    import mir_eval
    ann = next(a for a in json.loads(jams_path.read_text())["annotations"] if a["namespace"] == "chord")["data"]
    ri = np.array([[d["time"], d["time"] + d["duration"]] for d in ann])
    est = tabgen.chords(model_output(jams_path), events)
    if not est:
        return {"chord_root": 0.0, "chord_majmin": 0.0}
    ei = np.array([[c["t"], c["t"] + c["d"]] for c in est])
    ei[:-1, 1] = np.minimum(ei[:-1, 1], ei[1:, 0])  # rounding must not make neighbors overlap
    ei[0, 0], ei[-1, 1] = 0.0, max(ei[-1, 1], ri[-1, 1])  # cover the annotation's span
    el = [c["name"].removesuffix("m") + (":min" if c["name"].endswith("m") else ":maj") for c in est]
    none = mir_eval.chord.NO_CHORD
    ei, el = mir_eval.util.adjust_intervals(ei, el, ri.min(), ri.max(), none, none)
    sc = mir_eval.chord.evaluate(ri, [d["value"] for d in ann], ei, el)
    return {"chord_root": sc["root"], "chord_majmin": sc["majmin"]}


def score(jams_path, settings=None):
    st = {**tabgen.DEFAULTS, **(settings or {})}
    ref = ground_truth(jams_path)
    events = tabgen.assign_frets(
        tabgen.model_to_notes(model_output(jams_path), st["onset"], st["frame"], st["min_ms"]), STD, st["max_fret"])
    est = tab_notes(events)
    pairs = match(ref, est)
    p = len(pairs) / len(est) if est else 0.0
    r = len(pairs) / len(ref) if ref else 0.0
    # fingering on its own: give assign_frets the true notes and see if it picks the player's strings
    fing = tab_notes(tabgen.assign_frets([(s, e, m, 1.0) for s, e, m, _ in ref], STD, st["max_fret"]))
    fpairs = match(ref, fing)
    return {
        "track": jams_path.stem,
        "note_f1": 2 * p * r / (p + r) if p + r else 0.0,
        "precision": p, "recall": r,
        "string_detected": float(np.mean([ref[i][3] == est[j][3] for i, j in pairs])) if pairs else 0.0,
        "string_true_notes": sum(ref[i][3] == fing[j][3] for i, j in fpairs) / len(ref) if ref else 0.0,
        **(rhythm(jams_path) if jams_path.stem.endswith("solo") else {}),
        **(chord_scores(jams_path, events) if jams_path.stem.endswith("comp") else {}),
    }


METRICS = ("note_f1", "precision", "recall", "string_detected", "string_true_notes", "beat_f", "bar_slot",
           "chord_root", "chord_majmin")
BAND_METRICS = ("band_beat_f", "band_downbeat_f", "band_bar_slot")


def summarize(rows):
    s = {k: round(float(np.mean([r[k] for r in rows if k in r])), 4)
         for k in METRICS if any(k in r for r in rows)}
    s["passed"] = sum(r["note_f1"] >= PASS_F1 and r["string_true_notes"] >= PASS_STRING for r in rows)
    s["tracks"] = len(rows)
    return s


def show(label, s):
    print(f"{label:<6} {s['passed']:>3}/{s['tracks']:<3} pass   note F1 {s['note_f1']:.3f} "
          f"(P {s['precision']:.3f} R {s['recall']:.3f})   string on detected {s['string_detected']:.3f}   "
          f"string on true notes {s['string_true_notes']:.3f}")
    if "chord_root" in s:
        print(f"{'':<6} chords: root {s['chord_root']:.3f}   major/minor {s['chord_majmin']:.3f}")
    if "band_bar_slot" in s:
        print(f"{'':<6} rhythm (GTZAN, {s['band_tracks']} songs with a band): beat F {s['band_beat_f']:.3f}   "
              f"bar lines on downbeats F {s['band_downbeat_f']:.3f}   beats on the right beat of the bar "
              f"{s['band_bar_slot']:.3f}")
    if "bar_slot" in s:
        print(f"{'':<6} rhythm (solos): beat F {s['beat_f']:.3f}   "
              f"notes in the right 16th of the bar {s['bar_slot']:.3f}")


def run(split, update, quiet=False):
    if not (CORPUS / "annotation").is_dir():
        print(f"SKIP harness: GuitarSet not found in {CORPUS} (py harness.py fetch, or set GUITARSET)")
        return 0
    todo = tracks(split)
    rows = []
    for n, t in enumerate(todo, 1):
        rows.append(score(t))
        if not quiet and n % 20 == 0:
            print(f"  {n}/{len(todo)}", flush=True)
    result = {"all": summarize(rows)}
    for kind in ("comp", "solo"):
        sub = [r for r in rows if r["track"].endswith(kind)]
        if sub:
            result[kind] = summarize(sub)
    band = band_tracks(split)
    if band:
        brows = [score_band(b) for b in band]
        result["all"].update({k: round(float(np.mean([r[k] for r in brows if k in r])), 4) for k in BAND_METRICS})
        result["all"]["band_tracks"] = len(brows)
    else:
        print(f"SKIP band rhythm: GTZAN not found in {BAND} (py harness.py fetch)")
    for k, s in result.items():
        show(k, s)
    worst = sorted(rows, key=lambda r: r["note_f1"])[:3]
    print("lowest note F1: " + ", ".join(f"{r['track']} {r['note_f1']:.2f}" for r in worst))

    key = split or "all"
    base = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    if update or key not in base:
        base[key] = result["all"]
        HERE.mkdir(exist_ok=True)
        BASELINE.write_text(json.dumps(base, indent=1) + "\n")
        log(key, result["all"])
        print(f"PASS harness: baseline for '{key}' {'updated' if update else 'recorded'}")
        return 0
    old = base[key]
    worse = [f"{k} {old[k]:.3f} -> {result['all'][k]:.3f}" for k in METRICS + BAND_METRICS
             if k in old and k in result["all"] and result["all"][k] < old[k] - SLACK]
    if result["all"]["passed"] < old["passed"]:
        worse.append(f"passed {old['passed']} -> {result['all']['passed']}")
    if worse:
        print("FAIL harness: regression: " + "; ".join(worse))
        return 1
    print(f"PASS harness: {result['all']['passed']}/{result['all']['tracks']} tracks, no regression")
    return 0


def learn():
    """Write fingering.json: cost[string][fret] = -log P(string | pitch) over the dev players' notes.

    Stored per string and fret rather than per pitch so it carries over to other tunings: a player's
    pull toward, say, the 5th fret of the G string doesn't depend on what that string is tuned to.
    Add-one smoothing over the strings that can play each pitch. Only players 00-02, so the test
    split stays unseen.
    """
    counts = np.zeros((128, 6))
    for t in tracks("dev"):
        for _, _, m, s in ground_truth(t):
            counts[m, s] += 1
    frets = 25
    cost = [[0.0] * frets for _ in STD]
    for m in range(128):
        ok = [s for s, o in enumerate(STD) if 0 <= m - o < frets]
        if not ok:
            continue
        total = sum(counts[m, s] + 1 for s in ok)
        for s in ok:
            cost[s][m - STD[s]] = round(float(-np.log((counts[m, s] + 1) / total)), 3)
    out = {"source": "GuitarSet 1.1.0 (CC-BY 4.0, Xi et al. 2018), players 00-02, mono mic annotations",
           "made": date.today().isoformat(), "notes": int(counts.sum()),
           "meaning": "cost[string][fret] = -log P(string | pitch), string 0 = low E, standard-tuning counts",
           "cost": cost}
    p = Path(__file__).with_name("fingering.json")
    p.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print(f"wrote {p.name} from {out['notes']} notes")


def log(split, s):
    head = ["date", "commit", "split", "passed", "tracks", *METRICS, *BAND_METRICS]
    if HISTORY.exists():  # a metric was added since the file started: widen the old rows
        old = list(csv.reader(HISTORY.open(newline="")))
        if old and old[0] != head:
            with open(HISTORY, "w", newline="") as f:
                csv.writer(f).writerows([head] + [r + [""] * (len(head) - len(r)) for r in old[1:]])
    new = not HISTORY.exists()
    try:
        commit = subprocess.run(["git", "describe", "--always", "--dirty"], capture_output=True, text=True,
                                cwd=HERE.parent).stdout.strip()
    except OSError:
        commit = ""
    with open(HISTORY, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(head)
        w.writerow([date.today().isoformat(), commit, split, s["passed"], s["tracks"],
                    *(s.get(k, "") for k in METRICS + BAND_METRICS)])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=("fetch", "run", "learn"))
    ap.add_argument("--split", choices=("dev", "test"))
    ap.add_argument("--update", action="store_true")
    a = ap.parse_args()
    if a.cmd == "run":
        sys.exit(run(a.split, a.update))
    if a.cmd == "fetch":
        fetch()
    elif not (CORPUS / "annotation").is_dir():
        sys.exit(f"GuitarSet not found in {CORPUS}: py harness.py fetch first")
    else:
        learn()
