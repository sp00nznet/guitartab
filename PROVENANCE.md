# Provenance

Data in this repo that was derived from someone else's work.

| File | What | Source | License | Made by |
|---|---|---|---|---|
| `fingering.json` | Which string players choose for each pitch, as `-log P(string \| pitch)` per string and fret: 150 numbers, no audio or annotations | [GuitarSet](https://guitarset.weebly.com/) 1.1.0, [Zenodo 3371780](https://zenodo.org/records/3371780), note annotations of players 00-02 (34,150 notes) | CC-BY 4.0. Credit: Q. Xi, R. Bittner, J. Pauwels, X. Ye, J. P. Bello, "GuitarSet: A Dataset for Guitar Transcription", ISMIR 2018 | `py harness.py learn` |

GuitarSet itself is not in the repo. `harness.py fetch` downloads it to `%LOCALAPPDATA%\guitartab\guitarset`
(or `GUITARSET`) for the accuracy harness.

Test corpora are downloaded by `harness.py fetch` to `%LOCALAPPDATA%\guitartab`, never into the repo:

| Corpus | Source | License |
|---|---|---|
| GuitarSet 1.1.0 | Zenodo 3371780 | CC-BY 4.0 |
| GTZAN beat and downbeat annotations | CPJKU/beat_this_annotations (originally Marchand & Peeters, via superbock/ISMIR2019) | MIT |
| GTZAN audio (1000 30 s clips) | Hugging Face `marsyas/gtzan` | Copyrighted recordings, a research benchmark; local use only, never redistributed |

`CHORD_BASS` in `tabgen.py` (24 numbers: how often the guitar's lowest note is each interval above
the chord's root) was counted from GuitarSet's dev comps (players 00-02), CC-BY 4.0, credited in NOTICE.

`docs/screenshots/` show tabs made from two GuitarSet recordings (`00_Rock1-130-A_comp`,
`03_Jazz2-187-F#_solo`), CC-BY 4.0, credited above; made by `tools/screenshots.py`.

Models are not in the repo:

| Model | Where it comes from | License |
|---|---|---|
| basic-pitch `nmp.onnx` | inside the basic-pitch wheel on PyPI | Apache-2.0 |
| `htdemucs_6s.onnx` | release asset `models-1` of this repo, made by `tools/export_demucs.py` from demucs 4.1.0's `htdemucs_6s` weights (graph changes: spectrogram steps removed, GLU written as slices; weights unchanged) | MIT, NOTICE and LICENSES/demucs-MIT.txt |
| `beat_this_final0.onnx` | release asset `models-1`, made by `tools/export_beat_this.py` from Beat This! 1.1.0's `final0` checkpoint (CPJKU, downloaded from cloud.cp.jku.at); weights unchanged | MIT, NOTICE and LICENSES/beat_this-MIT.txt |
