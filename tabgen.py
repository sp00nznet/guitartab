"""tabgen: audio in, guitar tab out. No UI here; app.py drives it.

Pipeline (docs/pipeline.md has the why):
  audio.wav -> [demucs htdemucs_6s guitar stem, optional] -> basic-pitch note model (ONNX)
  -> notes -> fret assignment (Viterbi over playable fingerings) -> tab.json / tab.txt / notes.mid

Non-obvious constraint: basic-pitch 0.4.0 pins TensorFlow < 2.15.1, which has no Python 3.13
wheel, so it is installed with --no-deps and runs its bundled ONNX model through onnxruntime.
The raw model output is cached (model.npz), so re-tabbing with other settings skips the model.
"""
import itertools
import json
import logging
import os
import sys
from pathlib import Path

import numpy as np

TUNINGS = {  # low string first, MIDI note numbers
    "Standard (EADGBE)": [40, 45, 50, 55, 59, 64],
    "Drop D (DADGBE)": [38, 45, 50, 55, 59, 64],
    "Half step down (Eb)": [39, 44, 49, 54, 58, 63],
    "Whole step down (D)": [38, 43, 48, 53, 57, 62],
    "Open G (DGDGBD)": [38, 43, 50, 55, 59, 62],
    "DADGAD": [38, 45, 50, 55, 57, 62],
}
DEFAULTS = {"tuning": "Standard (EADGBE)", "max_fret": 19, "onset": 0.6, "frame": 0.4, "min_ms": 70}  # harness-tuned
CHORD_MS = 20   # notes starting this close together are one chord (harness-tuned; 35 merged runs)
MAX_SPAN = 4    # frets one hand covers without open strings (index to pinky, plus a stretch)
GHOST = 0.6     # a note under this fraction of its chord's loudest is an overtone, not a string
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(midi):
    return NAMES[midi % 12] + str(midi // 12 - 1)


# ---------------------------------------------------------------- audio

def load_audio(path, sr=44100):
    """(channels, samples) float32 at sr, any format librosa/soundfile can read."""
    import librosa
    y, _ = librosa.load(str(path), sr=sr, mono=False)
    return np.atleast_2d(y).astype(np.float32)


def save_audio(path, y, sr=44100):
    import soundfile as sf
    sf.write(str(path), y.T, sr, subtype="PCM_16")


MODELS = Path(os.environ.get("GUITARTAB_MODELS")
              # the Windows build (tools/build_windows.ps1) carries its models next to guitartab.exe
              or (Path(sys.executable).parent / "models" if getattr(sys, "frozen", False) else None)
              or Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "guitartab" / "models")
DEMUCS_ONNX = MODELS / "htdemucs_6s.onnx"  # made by tools/export_demucs.py; docs/onnx.md
BEAT_ONNX = MODELS / "beat_this_final0.onnx"  # made by tools/export_beat_this.py; docs/rhythm.md
MODEL_BASE = os.environ.get("GUITARTAB_MODEL_URL") or "https://github.com/sp00nznet/guitartab/releases/download/models-1/"
MODEL_SHA256 = {  # release assets; re-exporting a model changes its hash, so bump the release with it
    DEMUCS_ONNX.name: "915e333712b036993b17cdb2de914b33e525c581f2b781ca7e53433104dfb42f",
    BEAT_ONNX.name: "921acd8056470de492cd6e8b4f83716992329c6c4263e57518a0d60e7ae3084b",
}
SOURCES = ["drums", "bass", "other", "vocals", "guitar", "piano"]  # htdemucs_6s output order
SR, NFFT, HOP, SEGMENT = 44100, 4096, 1024, 343980  # the model's rate, STFT and 7.8 s training length


def fetch_model(path, progress=lambda f: None):
    """Download one model to MODELS from the release, checking its SHA-256. Returns the path."""
    import hashlib

    import requests  # not urllib: on some machines its downloads from GitHub's CDN stall short of the end
    if path.exists():
        return path
    MODELS.mkdir(parents=True, exist_ok=True)
    url, part, h = MODEL_BASE + path.name, path.with_suffix(".part"), hashlib.sha256()
    try:  # timeout: a connection that stalls for a minute fails instead of hanging Setup forever
        with requests.get(url, stream=True, timeout=60) as r, open(part, "wb") as f:
            r.raise_for_status()
            size, done = int(r.headers.get("Content-Length") or 0), 0
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                progress(done / size if size else 0)
    except OSError as e:  # timeouts, dropped connections and HTTP errors (requests' are OSErrors)
        part.unlink(missing_ok=True)
        raise OSError(f"the model download from {url} stopped ({e}); run it again") from e
    if h.hexdigest() != MODEL_SHA256[path.name]:
        part.unlink()
        raise ValueError(f"the model download from {url} is corrupt (SHA-256 mismatch); try again")
    part.replace(path)
    return path


def demucs_available():
    """Guitar isolation can run: the ONNX model is installed, or demucs + PyTorch are."""
    if DEMUCS_ONNX.exists():
        return True
    try:
        import demucs.api  # noqa: F401
        return True
    except ImportError:
        return False


_demucs = {}


def _hann(n):
    return (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float32)  # periodic, like torch


def stft(x):
    """torch.stft(x, 4096, 1024, hann, normalized, center, reflect) in numpy: (..., L) -> (..., 2049, frames)."""
    xp = np.pad(x, [(0, 0)] * (x.ndim - 1) + [(NFFT // 2, NFFT // 2)], mode="reflect")
    frames = 1 + (xp.shape[-1] - NFFT) // HOP
    idx = np.arange(NFFT)[None, :] + HOP * np.arange(frames)[:, None]
    return np.swapaxes(np.fft.rfft(xp[..., idx] * _hann(NFFT), axis=-1), -1, -2) / np.sqrt(NFFT)


def istft(z, length):
    """torch.istft counterpart of stft(): overlap-add with the window, divided by the window-squared sum."""
    frames = z.shape[-1]
    fr = np.fft.irfft(np.swapaxes(z, -1, -2), n=NFFT, axis=-1) * np.sqrt(NFFT) * _hann(NFFT)
    n = NFFT + HOP * (frames - 1)
    y = np.zeros(z.shape[:-2] + (n,), np.float32)
    wsum = np.zeros(n, np.float32)
    for i in range(frames):
        y[..., i * HOP:i * HOP + NFFT] += fr[..., i, :]
        wsum[i * HOP:i * HOP + NFFT] += _hann(NFFT) ** 2
    y = y / np.where(wsum > 1e-11, wsum, 1.0)
    return y[..., NFFT // 2:NFFT // 2 + length]


def _spec(x):
    """HTDemucs' padded spectrogram: frames line up exactly with length / hop."""
    le = -(-x.shape[-1] // HOP)
    pad = HOP // 2 * 3
    x = np.pad(x, [(0, 0)] * (x.ndim - 1) + [(pad, pad + le * HOP - x.shape[-1])], mode="reflect")
    return stft(x)[..., :-1, 2:2 + le]


def _ispec(z, length):
    z = np.pad(z, [(0, 0)] * (z.ndim - 2) + [(0, 1), (2, 2)])
    pad = HOP // 2 * 3
    return istft(z, HOP * -(-length // HOP) + 2 * pad)[..., pad:pad + length]


def _onnx_session(path=DEMUCS_ONNX):
    """One onnxruntime session per model, on the best provider installed (GPU first)."""
    import onnxruntime as ort
    if path not in _demucs:
        want = ["DmlExecutionProvider", "CUDAExecutionProvider", "CoreMLExecutionProvider", "CPUExecutionProvider"]
        have = [p for p in want if p in ort.get_available_providers()]
        _demucs[path] = ort.InferenceSession(str(path), providers=have)
    return _demucs[path]


def separate_segment(mix, sources=SOURCES):
    """Stems of one SEGMENT-long stereo chunk (2, SEGMENT) -> (len(sources), 2, SEGMENT), via ONNX.
    The iSTFT is the slow part on a GPU, so only the stems asked for get one."""
    z = _spec(mix)                                                    # (2, 2048, T) complex
    mag = np.stack([z.real, z.imag], 1).reshape(1, 4, *z.shape[-2:])  # complex as channels: L re, L im, R re, R im
    spec, wave = _onnx_session().run(None, {"mix": mix[None].astype(np.float32), "mag": mag.astype(np.float32)})
    pick = [SOURCES.index(s) for s in sources]
    spec = spec[0].reshape(len(SOURCES), 2, 2, *spec.shape[-2:])[pick]  # (S, ch, re/im, F, T)
    return _ispec(spec[:, :, 0] + 1j * spec[:, :, 1], SEGMENT) + wave[0][pick]


def separate(y, progress=lambda f: None, overlap=0.25, sources=SOURCES):
    """Stems of a whole (2, n) mix: 7.8 s segments, overlapping, cross-faded with triangle weights.

    Same scheme as demucs' apply_model(split=True): a short last segment takes real audio from
    before it as context rather than zero padding.
    """
    n = y.shape[-1]
    stride = int((1 - overlap) * SEGMENT)
    weight = np.minimum(np.arange(1, SEGMENT + 1), np.arange(SEGMENT, 0, -1)).astype(np.float32)
    weight /= weight.max()
    out = np.zeros((len(sources), 2, n), np.float32)
    total = np.zeros(n, np.float32)
    offsets = list(range(0, n, stride))
    for k, off in enumerate(offsets):
        length = min(SEGMENT, n - off)
        start = off - (SEGMENT - length) // 2  # center the chunk in a full segment, context both sides
        lo, hi = max(0, start), min(n, start + SEGMENT)
        chunk = np.zeros((2, SEGMENT), np.float32)
        chunk[:, lo - start:hi - start] = y[:, lo:hi]
        res = separate_segment(chunk, sources)[..., off - start:off - start + length]
        w = weight[:length]
        out[..., off:off + length] += res * w
        total[off:off + length] += w
        progress((k + 1) / len(offsets))
    return out / total


def isolate_guitar(src, dst, progress=lambda f: None):
    """Write the guitar stem of src to dst. ONNX model if installed (any GPU via DirectML/CUDA/CoreML),
    else demucs on PyTorch (a dev machine with torch and no model yet). Returns what it ran on."""
    y = load_audio(src, SR)
    if y.shape[0] == 1:
        y = np.repeat(y, 2, axis=0)
    y = y[:2]
    ref = y.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    y = (y - mean) / std
    if DEMUCS_ONNX.exists():
        stem = separate(y, progress, sources=["guitar"])[0]
        used = {"Dml": "GPU (DirectML)", "CUDA": "GPU (CUDA)", "CoreML": "GPU (CoreML)", "CPU": "CPU"}.get(
            p := _onnx_session().get_providers()[0].removesuffix("ExecutionProvider"), p)
    else:
        import torch
        from demucs.apply import apply_model
        from demucs.pretrained import get_model
        if "m" not in _demucs:  # ~85 MB download on first use, cached by torch hub
            _demucs["m"] = get_model("htdemucs_6s").eval()
        used = "cuda" if torch.cuda.is_available() else "cpu"
        with torch.no_grad():
            out = apply_model(_demucs["m"], torch.from_numpy(y)[None], device=used, split=True, overlap=0.25,
                              progress=False)[0]
        stem = out[SOURCES.index("guitar")].cpu().numpy()
        used = f"PyTorch {used}"
    save_audio(dst, stem * std + mean, SR)
    return used


def run_model(path):
    """basic-pitch posteriorgrams {note, onset, contour} for an audio file."""
    logging.disable(logging.WARNING)  # basic-pitch warns at import about every backend it doesn't find
    from basic_pitch import ICASSP_2022_MODEL_PATH
    from basic_pitch.inference import Model, run_inference
    logging.disable(logging.NOTSET)
    if "bp" not in _demucs:
        _demucs["bp"] = Model(ICASSP_2022_MODEL_PATH)
    return run_inference(str(path), _demucs["bp"])


def model_to_notes(out, onset=0.5, frame=0.3, min_ms=90, lo_hz=70, hi_hz=1400):
    """[(start_s, end_s, midi, amplitude)] from the cached model output."""
    from basic_pitch.note_creation import model_output_to_notes
    _, events = model_output_to_notes(out, onset_thresh=onset, frame_thresh=frame,
                                      min_note_len=max(1, round(min_ms / 1000 * 86)),  # 86 frames/s
                                      min_freq=lo_hz, max_freq=hi_hz, include_pitch_bends=False,
                                      melodia_trick=True)
    return sorted((float(s), float(e), int(p), float(a)) for s, e, p, a, _ in events)


def logmel(y):
    """Beat This! input from mono 22050 Hz audio: (frames, 128) log-mel, 50 frames a second.
    Same numbers as its torchaudio front end (to 2e-5): periodic Hann, |STFT| / sqrt(1024),
    Slaney mel 30-11000 Hz, log1p(1000 x)."""
    import librosa
    n_fft, hop = 1024, 441
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(y, n_fft // 2, mode="reflect"), n_fft)[::hop]
    mag = np.abs(np.fft.rfft(frames * _hann(n_fft), axis=1)) / np.sqrt(n_fft)
    fb = librosa.filters.mel(sr=22050, n_fft=n_fft, n_mels=128, fmin=30, fmax=11000, norm=None)
    return np.log1p(1000 * mag @ fb.T).astype(np.float32)


def beat_logits(spect, chunk=1500, border=6):
    """Beat and downbeat logits per frame. 30 s chunks overlapping by `border` frames, earlier
    chunks winning, as beat_this.inference.split_predict_aggregate does."""
    sess = _onnx_session(BEAT_ONNX)
    n = len(spect)
    out = np.full((2, n), -1000.0, np.float32)
    starts = np.arange(-border, n - border, chunk - 2 * border)
    if n > chunk - 2 * border:
        starts[-1] = n - (chunk - border)
    for st in reversed(starts):
        piece = np.pad(spect[max(st, 0):st + chunk], ((max(0, -st), max(0, min(border, st + chunk - n))), (0, 0)))
        b, d = sess.run(None, {"spect": piece[None]})
        keep = out[:, st + border:st + chunk - border]
        keep[:] = np.stack([b[0], d[0]])[:, border:border + keep.shape[1]]
    return out


def _peaks(logit):
    """Frames that are the maximum within +-3 frames and above 0, adjacent ones averaged."""
    from scipy.ndimage import maximum_filter1d
    pk = np.flatnonzero((logit == maximum_filter1d(logit, 7, mode="constant", cval=-np.inf)) & (logit > 0))
    groups = np.split(pk, np.flatnonzero(np.diff(pk) > 1) + 1) if len(pk) else []
    return np.array([g.mean() for g in groups])


def track_beats(act, fps=50, tightness=1600):
    """Beat times from a beat activation (0..1 per frame) by dynamic programming (librosa's
    beat_track) along a tempo curve. The curve is the local tempo (8 s windows) folded into the
    octave of the song's overall tempo and median-smoothed over 10 s, so it follows a band that
    drifts or changes tempo without jumping to double or half time. Peak picking alone scored
    bar placement 0.261 dev / 0.207 test on GuitarSet solos; this 0.436 / 0.347 (docs/rhythm.md)."""
    import librosa
    from scipy.ndimage import median_filter
    kw = {"sr": 22050, "hop_length": 22050 // fps}
    if len(act) < 4 * fps:
        return np.array([])
    song = float(np.atleast_1d(librosa.feature.tempo(onset_envelope=act, **kw))[0])
    local = librosa.feature.tempo(onset_envelope=act, aggregate=None, ac_size=8.0, **kw)
    local = median_filter(local * 2.0 ** np.round(np.log2(song / local)), size=10 * fps, mode="nearest")
    _, frames = librosa.beat.beat_track(onset_envelope=act, bpm=local, tightness=tightness, trim=False, **kw)
    return frames / fps


def beats(path):
    """{tempo, beats, downbeats} in seconds. Beat This! (beats and downbeats) if its model is
    installed, else librosa, which finds no downbeats: every 4th beat from the first stands in."""
    import librosa
    y, sr = librosa.load(str(path), sr=22050, mono=True)
    if BEAT_ONNX.exists():
        return beats_from_logits(*beat_logits(logmel(y)))
    _, frames = librosa.beat.beat_track(y=y, sr=sr, tightness=400)
    bt = librosa.frames_to_time(frames, sr=sr)
    return _beats_dict(bt, bt[::4])


def beats_from_logits(bl, dl):
    """beats() from Beat This!'s beat and downbeat logits (50 per second)."""
    bt, db = track_beats(1 / (1 + np.exp(-bl))), _peaks(dl) / 50
    if len(bt) and len(db):  # a downbeat sits on its nearest beat
        db = np.unique(bt[np.abs(bt[:, None] - db[None]).argmin(0)])
    # how strongly each beat looks like a downbeat; meter() picks the bars from these
    at = np.clip(np.round(bt * 50).astype(int), 0, len(dl) - 1)
    strength = np.max([dl[np.clip(at + o, 0, len(dl) - 1)] for o in range(-2, 3)], axis=0) if len(bt) else None
    return _beats_dict(bt, db, strength)


def _beats_dict(bt, db, strength=None):
    tempo = 60 / float(np.median(np.diff(bt))) if len(bt) > 1 else 120.0
    out = {"tempo": tempo, "beats": np.round(bt, 3).tolist(), "downbeats": np.round(db, 3).tolist()}
    if strength is not None:
        out["downbeat_strength"] = np.round(strength, 2).tolist()
    return out


def meter(bt):
    """(beats per bar, index of a beat that starts a bar) for a beats dict from beats().

    With Beat This!'s downbeat strength per beat: the bar length (3 or 4) and phase whose bar
    lines score highest against the other beats. Its downbeat output alone fires on beats 1 and 3
    of most solo-guitar bars, which reads as 2/4. Without strengths (librosa, or annotations):
    the most common gap and phase between the listed downbeats."""
    beat_times = np.asarray(bt["beats"])
    if bt.get("downbeat_strength") and len(beat_times) >= 8:
        st = np.asarray(bt["downbeat_strength"], float)
        i = np.arange(len(st))
        return max(((per, ph) for per in (3, 4) for ph in range(per)),
                   key=lambda m: st[(i - m[1]) % m[0] == 0].mean() - st[(i - m[1]) % m[0] != 0].mean())
    idx = np.searchsorted(beat_times, np.asarray(bt.get("downbeats", beat_times[::4])) - 1e-3)
    if len(idx) < 2:
        return 4, int(idx[0]) if len(idx) else 0
    gaps = np.diff(idx)
    ok = gaps[(gaps >= 2) & (gaps <= 7)]
    per = int(np.bincount(ok).argmax()) if len(ok) else 4
    return per, int(np.bincount(idx % per).argmax())


def columns(times, beats_dict, sub=4):
    """Each time's 16th-note column, counted from the first bar line, and the columns per bar.
    Follows the beats (tempo drift and all), extrapolating at the ends with the edge beat lengths."""
    per, phase = meter(beats_dict)
    bt = np.asarray(beats_dict["beats"], float)
    if len(bt) < 2:
        bt = np.array([0.0, 0.5])
    k = np.clip(np.searchsorted(bt, times, side="right") - 1, 0, len(bt) - 2)
    beat_no = k + (np.asarray(times) - bt[k]) / (bt[k + 1] - bt[k])
    first = phase - per * int(np.ceil(max(0.0, phase - beat_no.min(initial=phase)) / per))  # bar line before every note
    return np.floor((beat_no - first) * sub + 0.5).astype(int), per * sub


# ---------------------------------------------------------------- chords

CHORD_FPS, CHORD_STAY = 10, 0.95  # 0.1 s frames; staying put is 19x likelier than changing
# How often the guitar's lowest note is each interval above the chord's root (0 = root, 7 = fifth),
# for major and minor chords, from GuitarSet's dev comps (players 00-02, CC-BY 4.0; 7th chords
# counted as major, half-diminished as minor). It tells C6 (C E G A, C in the bass) from Am7.
CHORD_BASS = {
    "": [0.7124, 0.0036, 0.0118, 0.0077, 0.0532, 0.0117, 0.0072, 0.1517, 0.0036, 0.0093, 0.015, 0.0128],
    "m": [0.7325, 0.004, 0.0083, 0.0296, 0.0073, 0.0167, 0.0127, 0.1371, 0.006, 0.0047, 0.0331, 0.0079],
}
CHORD_BASS_WEIGHT = 0.5


def chords(out, events=None):
    """[{t, d, name}] for the harmony, from basic-pitch's note posteriorgram: 12-note chroma every
    0.1 s, matched against the 24 major and minor triads, plus how likely the lowest note sounding
    is for each chord (CHORD_BASS), smoothed by Viterbi so a chord holds about 2 s unless the notes
    say otherwise. The bass prior is what reads rootless jazz voicings: GuitarSet comps root 0.887
    dev, 0.728 test (0.840 / 0.569 without). Adding 7th chords made it much worse (docs/chords.md).

    With `events` (assign_frets output), a chord is kept only where the guitar plays chords: at
    least a quarter of its events have two or more notes. Over single-note lines a name is mostly
    a guess (root right 0.27 on GuitarSet solos); this hides it on 94% of solos, 1% of comps."""
    n = np.asarray(out["note"])  # (frames at 86.13/s, 88 keys from MIDI 21)
    step = max(1, int(round(22050 / 256 / CHORD_FPS)))
    m = len(n) // step
    if m == 0:
        return []
    keys = n[:m * step].reshape(m, step, 88).mean(1)
    chroma = np.zeros((m, 12))
    for k in range(88):
        chroma[:, (21 + k) % 12] += keys[:, k]
    lowest = np.zeros((len(n), 12))  # the lowest note sounding, per posteriorgram frame
    on = n > 0.3
    hit = np.flatnonzero(on.any(1))
    lowest[hit, (21 + on[hit].argmax(1)) % 12] = 1
    lowest = lowest[:m * step].reshape(m, step, 12).mean(1)
    lowest /= np.maximum(lowest.sum(1, keepdims=True), 1e-9)  # rows with no note stay zero
    labels, tmpl, bass = [], [], []
    for quality, shape in (("", (0, 4, 7)), ("m", (0, 3, 7))):
        for root in range(12):
            v = np.zeros(12)
            v[[(root + i) % 12 for i in shape]] = 1 / np.sqrt(3)
            labels.append(NAMES[root] + quality)
            tmpl.append(v)
            bass.append(np.roll(np.log(CHORD_BASS[quality]), root))
    score = 10 * (chroma / (np.linalg.norm(chroma, axis=1, keepdims=True) + 1e-9)) @ np.array(tmpl).T
    score += CHORD_BASS_WEIGHT * lowest @ np.array(bass).T
    score -= np.logaddexp.reduce(score, axis=1, keepdims=True)
    trans = np.full((24, 24), np.log((1 - CHORD_STAY) / 23))
    np.fill_diagonal(trans, np.log(CHORD_STAY))
    v, back = score[0].copy(), np.zeros((m, 24), int)
    for t in range(1, m):
        c = v[:, None] + trans
        back[t], v = c.argmax(0), c.max(0) + score[t]
    path = [int(v.argmax())]
    for t in range(m - 1, 0, -1):
        path.append(back[t, path[-1]])
    path = path[::-1]
    starts = [0, *(t for t in range(1, m) if path[t] != path[t - 1])]
    dt = step / (22050 / 256)
    silent = chroma.sum(1) < 0.05  # no notes: no chord
    out = [{"t": round(a * dt, 2), "d": round(round(b * dt, 2) - round(a * dt, 2), 2), "name": labels[path[a]]}
           for a, b in zip(starts, [*starts[1:], m], strict=True) if not silent[a:b].all()]
    if events is not None:
        def chordal(c):
            inside = [len(e["n"]) >= 2 for e in events if c["t"] <= e["t"] < c["t"] + c["d"]]
            return len(inside) >= 2 and np.mean(inside) >= 0.25
        out = [c for c in out if chordal(c)]
    return out


# ---------------------------------------------------------------- fret assignment

def group_chords(notes, ms=CHORD_MS):
    """Group notes into events: [(t, dur, [(midi, amp)])]. Duplicate pitches in one event merge."""
    events = []
    for s, e, p, a in notes:
        if events and s - events[-1][0] <= ms / 1000:
            t, d, ps = events[-1]
            if p not in (q for q, _ in ps):
                ps.append((p, a))
            events[-1] = (t, max(d, e - t), ps)
        else:
            events.append((s, e - s, [(p, a)]))
    return [(t, d, [(p, a) for p, a in ps if a >= GHOST * max(q for _, q in ps)]) for t, d, ps in events]


def fit_range(p, tuning, max_fret):
    """Fold a pitch into the guitar's range by octaves (bass notes up, whistle notes down)."""
    while p < tuning[0]:
        p += 12
    while p > tuning[-1] + max_fret:
        p -= 12
    return p


def fingerings(pitches, tuning, max_fret, limit=200):
    """Playable ways to fret a chord: tuples of (string, fret), one note per string, span <= MAX_SPAN.

    A chord with more notes than strings, or no playable voicing, drops its quietest notes
    until it fits. Capped at `limit` (a six-note chord rarely has more than a few dozen).
    """
    pitches = sorted(pitches, key=lambda pa: -pa[1])  # loudest first, so drops take the quiet ones
    for n in range(min(len(pitches), len(tuning)), 0, -1):
        ps = sorted({fit_range(p, tuning, max_fret) for p, _ in pitches[:n]})
        options = [[(s, p - o) for s, o in enumerate(tuning) if 0 <= p - o <= max_fret] for p in ps]
        found = []
        for combo in itertools.product(*options):
            strings = [s for s, _ in combo]
            fretted = [f for _, f in combo if f]
            if len(set(strings)) == len(strings) and (not fretted or max(fretted) - min(fretted) <= MAX_SPAN):
                found.append(combo)
                if len(found) == limit:
                    break
        if found:
            return found
    return []


# Hand-position model weights, tuned on GuitarSet players 00-02 with harness.py (docs/accuracy.md).
W = {
    "out": 2.0,     # per fret a note sits outside the hand's window (index p .. pinky p+3)
    "open": 0.3,    # per open string, on top of the learned preference
    "move": 0.8,    # per fret the hand shifts between events
    "shift": 0.5,   # any shift at all
    "rest": 0.5,    # seconds of gap that halve the cost of a shift (you move during rests)
    "low": 0.0,     # per fret of hand height, a pull toward the nut (tuning found none helps)
}
# Which string players choose for a pitch: -log P(string | pitch), learned from GuitarSet by
# `harness.py learn`, stored per [string][fret] so it applies to any tuning. See PROVENANCE.md.
STRING_COST = json.loads(Path(__file__).with_name("fingering.json").read_text())["cost"]


def window_cost(fing, positions):
    """Cost of playing one fingering from each hand position (index finger fret) in `positions`."""
    cost = np.zeros(len(positions))
    for s, f in fing:
        cost += STRING_COST[s][min(f, len(STRING_COST[s]) - 1)]
        if f == 0:
            cost += W["open"]
        else:
            cost += W["out"] * (np.maximum(0, positions - f) + np.maximum(0, f - (positions + 3)))
    return cost + W["low"] * positions


def assign_frets(notes, tuning, max_fret):
    """Viterbi over the hand's position: one state per index-finger fret.

    Each event costs what its cheapest fingering costs from that position; moving the hand
    costs per fret plus a flat shift, cheaper when there's a rest before the note. Returns
    [{"t", "d", "n": [[string, fret, midi]]}], string 0 = low E.
    """
    events = group_chords(notes)
    cands = [fingerings(ps, tuning, max_fret) for _, _, ps in events]
    keep = [i for i, c in enumerate(cands) if c]
    events, cands = [events[i] for i in keep], [cands[i] for i in keep]
    if not events:
        return []
    pos = np.arange(1, max(2, max_fret - 2), dtype=float)
    dist = np.abs(pos[:, None] - pos[None, :])
    move = W["move"] * dist + W["shift"] * (dist > 0)
    best_fing = []  # per event: index of the cheapest fingering at each position
    total, back = None, []
    for k, c in enumerate(cands):
        costs = np.array([window_cost(f, pos) for f in c])  # (fingerings, positions)
        best_fing.append(costs.argmin(0))
        here = costs.min(0)
        if total is None:
            total = here
            continue
        gap = max(0.0, events[k][0] - (events[k - 1][0] + events[k - 1][1]))
        step = total[:, None] + move / (1 + gap / W["rest"])
        back.append(step.argmin(0))
        total = step.min(0) + here
    p = int(total.argmin())
    path = [p]
    for ptr in reversed(back):
        p = int(ptr[p])
        path.append(p)
    path.reverse()
    return [{"t": round(t, 3), "d": round(d, 3),
             "n": sorted([s, f, tuning[s] + f] for s, f in cands[k][best_fing[k][path[k]]])}
            for k, (t, d, _) in enumerate(events)]


# ---------------------------------------------------------------- output

def ascii_tab(events, tuning, bt, title="", bars_per_line=4, chord_list=()):
    """Plain-text tab on a 16th-note grid that follows the beats, bar lines on the downbeats, chord
    names above the column where each chord starts."""
    cols = {}
    cs, per_bar = columns([ev["t"] for ev in events], bt)
    for c, ev in zip(cs, events, strict=True):
        while c in cols:  # two events on one 16th: push the later one right
            c += 1
        cols[c] = ev
    chord_at = {}
    if chord_list:
        for c, ch in zip(columns([ch["t"] for ch in chord_list], bt)[0], chord_list, strict=True):
            chord_at.setdefault(int(c), ch["name"])
    last = max([*cols, *chord_at]) if cols or chord_at else 0
    n = (last // per_bar + 1) * per_bar
    sig = f"{per_bar // 4}/4"
    lines = [title, f"Tuning: {' '.join(note_name(p) for p in tuning)}   Tempo: ~{bt['tempo']:.0f} bpm   {sig}", ""]
    width = per_bar * bars_per_line
    for start in range(0, n, width):
        rows = []
        names = [ch for ch in sorted(chord_at.items()) if start <= ch[0] < start + width]
        if names:
            row = [" "] * (3 + width * 2 + bars_per_line)
            for c, name in names:
                at = 2 + (c - start) * 2 + (c - start) // per_bar + 1
                if all(x == " " for x in row[max(0, at - 1):at + len(name)]):  # never overprint a name
                    row[at:at + len(name)] = name
            rows.append("".join(row).rstrip())
        for s in reversed(range(len(tuning))):
            label = NAMES[tuning[s] % 12]
            cells = []
            for c in range(start, min(start + width, n)):
                if c % per_bar == 0:
                    cells.append("|")
                ev = cols.get(c)
                fret = next((f for st, f, _ in ev["n"] if st == s), None) if ev else None
                cells.append(f"{fret}".ljust(2, "-") if fret is not None else "--")
            rows.append(f"{label:<2}" + "".join(cells) + "|")
        lines += [*rows, ""]
    return "\n".join(lines)


def write_midi(path, notes):
    import pretty_midi
    pm = pretty_midi.PrettyMIDI()
    inst = pretty_midi.Instrument(program=25, name="Guitar")  # acoustic guitar (steel)
    inst.notes = [pretty_midi.Note(velocity=int(np.clip(a * 127, 30, 127)), pitch=p, start=s, end=e)
                  for s, e, p, a in notes]
    pm.instruments.append(inst)
    pm.write(str(path))


def make_tab(song_dir, settings):
    """Build tab.json, tab.txt and notes.mid from the cached model output. Fast: no model run."""
    song_dir = Path(song_dir)
    st = {**DEFAULTS, **settings}
    tuning = TUNINGS.get(st["tuning"], TUNINGS[DEFAULTS["tuning"]])
    raw = np.load(song_dir / "model.npz")
    notes = model_to_notes({k: raw[k] for k in raw.files}, st["onset"], st["frame"], st["min_ms"])
    title = json.loads((song_dir / "meta.json").read_text(encoding="utf-8"))["title"]
    bt = json.loads((song_dir / "beats.json").read_text())
    events = assign_frets(notes, tuning, int(st["max_fret"]))
    per, phase = meter(bt)
    tab = {"tuning": tuning, "tuning_name": st["tuning"], **bt, "meter": per, "bar_phase": phase,
           "settings": st, "events": events, "chords": chords(raw, events)}
    (song_dir / "tab.json").write_text(json.dumps(tab))
    (song_dir / "tab.txt").write_text(ascii_tab(events, tuning, bt, title, chord_list=tab["chords"]),
                                      encoding="utf-8")
    write_midi(song_dir / "notes.mid", notes)
    return tab


def process(song_dir, separate=True, progress=lambda step, msg: None):
    """Full run on song_dir/audio.wav: stem, model, beats, tab. Returns the device demucs used."""
    song_dir = Path(song_dir)
    src = song_dir / "audio.wav"
    used = None
    if separate and demucs_available():
        progress(1, "Isolating guitar")
        used = isolate_guitar(src, song_dir / "guitar.wav",
                              lambda f: progress(1 + f * 0.9, f"Isolating guitar {f:.0%}"))
    target = song_dir / "guitar.wav" if (song_dir / "guitar.wav").exists() else src
    progress(2, "Detecting notes")
    np.savez_compressed(song_dir / "model.npz", **run_model(target))
    progress(3, "Finding the beat")
    (song_dir / "beats.json").write_text(json.dumps(beats(src)))
    progress(4, "Writing tab")
    make_tab(song_dir, json.loads((song_dir / "meta.json").read_text(encoding="utf-8")).get("settings", {}))
    return used


if __name__ == "__main__":
    if sys.argv[1:] == ["fetch-model"]:  # Setup.cmd: download the guitar isolation and beat models
        for p in (DEMUCS_ONNX, BEAT_ONNX):
            print(f"downloading {MODEL_BASE + p.name}")
            print(f"saved {fetch_model(p)}")
    else:
        sys.exit("usage: python tabgen.py fetch-model")
