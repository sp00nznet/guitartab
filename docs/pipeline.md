# The pipeline: audio to tab

Code: `tabgen.py`. Driven by `app.py`'s worker thread, one song at a time.

```
input (capture WAV or imported file)
  -> prepare        app.py     decode to 44.1 kHz audio.wav, trim leading/trailing silence
  -> isolate        demucs     htdemucs_6s "guitar" stem, ONNX -> guitar.wav    (optional)
  -> note model     basic-pitch ONNX on guitar.wav (or audio.wav) -> model.npz   (cached)
  -> beats          Beat This! beats and downbeats on the full mix, ONNX -> beats.json
  -> notes          basic-pitch note_creation on model.npz, with the user's thresholds
  -> frets          tabgen     chord grouping, overtone filter, Viterbi fingering
  -> tab.json, tab.txt, notes.mid
```

"Regenerate tab" in the UI reruns only the last three steps from `model.npz`, which takes about a
second. "Re-analyze" deletes the stem and the cache and runs everything again.

## Why basic-pitch is installed with `--no-deps`

basic-pitch 0.4.0 declares `tensorflow>=2.4.1,<2.15.1` for every non-Mac Python 3.11+. TensorFlow
2.15 has no wheel for Python 3.13, so a plain `pip install basic-pitch` on 3.13 backtracks to
0.2.6, then asks for `numpy<1.24`, which has no 3.13 wheel either, and fails to build. The wheel
ships its model as ONNX (`saved_models/icassp_2022/nmp.onnx`), and basic-pitch picks the ONNX
backend whenever `onnxruntime` imports. So the package goes in with `--no-deps` and
`requirements.txt` lists what its ONNX path really imports: librosa, pretty_midi, mir_eval,
resampy, scipy, onnxruntime. resampy 0.4.3 is outside basic-pitch's `<0.4.3` pin and works.

At import basic-pitch logs a warning for every backend it doesn't find (CoreML, TFLite,
TensorFlow). `run_model` turns logging off around the import.

## Why separate the guitar first

basic-pitch is an instrument-agnostic polyphonic transcriber. On a full mix it transcribes the
bass, the vocal melody and the piano too, and every one of those turns into frets. demucs'
`htdemucs_6s` is the one public model with a guitar stem. It is not perfect (keys and synth pads
leak into the guitar stem), but it removes the vocal and the bass, which are the loudest wrong
notes.

It runs as an ONNX model on onnxruntime, on the GPU through DirectML (Windows), CUDA or CoreML
when one is there: 8.7 s for a 3:16 song on an RTX 5070, against 96 s for demucs on PyTorch's CPU
build. How it was converted and checked: [onnx.md](onnx.md). With no ONNX model but demucs and
PyTorch installed, `isolate_guitar` falls back to PyTorch.

## Note cleanup

- **Range folding.** A pitch below the low string moves up by octaves, one above the top fret
  moves down. Bass that leaks through the stem keeps its harmonic role instead of vanishing.
- **Overtones.** A Karplus-Strong pluck at E3 produced a 0.33-amplitude D6 at the same instant
  (the self-check's own test case). Notes under `GHOST` (0.6) of the loudest note in their chord
  are dropped. Tuned on GuitarSet; guitar chord tones land at similar amplitudes.
- **Chords.** Notes whose onsets fall within 20 ms are one chord (`CHORD_MS`). 35 ms merged fast
  runs into fake chords. More notes than strings drops the quietest.

The thresholds (`DEFAULTS`: onset 0.6, frame 0.4, shortest note 70 ms) were tuned on GuitarSet's
dev players; [accuracy.md](accuracy.md) has the numbers.

## Fret assignment

Every pitch can be played in up to five places on a guitar, so a tab is a choice. `assign_frets`
runs Viterbi where the state is the **hand position**: the fret under the index finger, so the
hand covers that fret to three above it. For each event (a note or chord) and each position, the
cost is the cheapest playable fingering's:

- the **learned string preference**, `-log P(string | pitch)`, from `fingering.json`;
- `W["out"]` per fret a note sits outside the hand's window;
- `W["open"]` per open string.

Moving between positions costs `W["move"]` per fret plus `W["shift"]`, divided by
`1 + rest / W["rest"]`, so a shift during a rest is cheap and one between two fast notes is dear.

Why this shape: GuitarSet players sit mostly between frets 3 and 8, and in a solo the hand stays
in a position while the fingers pick strings. v0.1.0's cost pulled every note toward the nut and
got 37% of solo notes on the right string. Hand-tuned weights on a position model barely helped
and did not carry over to unseen players. What did was learning, per pitch, which string players
actually choose (`py harness.py learn`, players 00-02 only), then letting the position model keep
the hand still. Held-out right-string accuracy went from 0.536 to 0.73.

`fingering.json` is stored per string and fret rather than per pitch, so it applies to alternate
tunings: the pull toward the 5th fret of the G string doesn't depend on what the string is tuned to.

## Beats and bars

Beat This! runs on the full mix (the drums are there, not in the guitar stem) and finds beats and
downbeats. `meter` picks 3/4 or 4/4 and where bar 1 falls from how strongly each beat looks like a
downbeat; `tab.txt` and the play-along view draw bars from that, on a 16th-note grid that follows
the beats rather than one tempo. A beat tracker that follows the tempo curve keeps the beats evenly
spaced. Before, 5% of notes landed in the right 16th of the bar; now 44% (dev) and 35% (test) on
solo guitar. [rhythm.md](rhythm.md) has how and why.
