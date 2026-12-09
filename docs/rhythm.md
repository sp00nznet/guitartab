# Rhythm: beats, bars and the text tab's grid

Code: `tabgen.py` (`beats`, `logmel`, `beat_logits`, `track_beats`, `meter`, `columns`, `ascii_tab`) and
`tools/export_beat_this.py`. Model: `%LOCALAPPDATA%\guitartab\models\beat_this_final0.onnx`
(78 MB), downloaded with the isolation model by `python tabgen.py fetch-model`.

## The problem

v0.1.0 ran librosa's beat tracker, took its single tempo, laid a 16th-note grid from the first
beat it found, and called that beat bar 1. Scored against GuitarSet's beat annotations, that put
**5% of notes in the right 16th of the bar** (dev 0.052, test 0.036), which is chance (1 in 16).
Three things went wrong at once:

- one tempo for the whole song, so the grid drifts away from the playing;
- the first detected beat is beat 1 only a quarter of the time;
- librosa's beats on solo guitar are weak (beat F 0.56 dev, 0.44 test).

## What it does now

1. **Beat This!** (Foscarin, Schlüter, Widmer, ISMIR 2024; CPJKU, MIT code and weights) finds
   beats and downbeats. Its `final0` model is exported to ONNX by `tools/export_beat_this.py` and
   runs on onnxruntime like the other two models. tabgen does what `beat_this.inference` does
   around the network in numpy: the log-mel spectrogram (matches its torchaudio front end to 2e-5),
   30 s chunks overlapping by 6 frames, and peak picking. On a 90 s clip it gives the same 116
   beats and 73 downbeats as the reference code; DirectML matches CPU.
2. **A beat tracker on top of the network** (`track_beats`). Beat This!'s own peak picking takes
   every peak, so a weak beat goes missing and a strong off-beat note becomes a beat. Running
   librosa's dynamic-programming tracker over the network's beat activation instead keeps the
   beats evenly spaced. It follows a tempo *curve*, not one number: the local tempo in 8 s windows,
   folded into the octave of the song's overall tempo (so it can't flip to double or half time
   halfway through) and median-smoothed over 10 s. That took bar placement from 0.261 to 0.436 on
   dev and 0.207 to 0.347 on test, for 0.5 s a song.
3. **The bars come from downbeat strength, not downbeat times.** On solo guitar the downbeat
   output fires on beats 1 *and* 3 of most bars, so counting gaps between downbeats read 71 of 90
   dev tracks as 2/4. `meter` instead takes the downbeat logit at every beat and picks the bar
   length (3 or 4) and phase whose bar lines stand out most from the other beats. That took bar
   placement on dev from 0.221 to 0.261.
4. **The grid follows the beats.** `columns` places each note between the two beats around it,
   so a band that drifts from 120 to 86 bpm still lands every beat on a beat column
   (`test_tabgen.py`: "grid follows tempo drift"). The text tab and the play-along view both draw
   bar lines from the same meter and phase.

Without the model, `beats` falls back to librosa (tighter tracking, `tightness=400`) with every
fourth beat as a bar line.

## Numbers

Solo tracks only (see the caveat below). "Bar slot" is the share of true note onsets that the
grid puts in the right 16th of the bar, the right beat of the bar included; the note times are the
annotated ones, so this scores the grid and not the note detection.

| | Beat F dev | Beat F test | Bar slot dev | Bar slot test |
|---|---|---|---|---|
| v0.1.0 (librosa, one tempo, first beat = bar 1) | 0.560 | 0.435 | 0.052 | 0.036 |
| librosa, grid follows its beats | 0.560 | 0.435 | 0.087 | 0.047 |
| Beat This! `small0` (8 MB), downbeat times | 0.617 | 0.514 | 0.202 | 0.199 |
| Beat This! `final0` (78 MB), downbeat times | 0.697 | 0.545 | 0.260 | 0.200 |
| `final0`, bars from downbeat strength | 0.697 | 0.545 | 0.261 | 0.207 |
| + librosa tracker, one tempo for the song (tightness 1600) | 0.790 | 0.664 | 0.470 | 0.345 |
| + tracker along the local tempo, raw | 0.760 | 0.617 | 0.392 | 0.336 |
| + madmom-style tempo HMM (numpy), best setting | 0.749 | 0.591 | 0.430 | 0.293 |
| **+ tracker along the folded, smoothed tempo curve (shipped)** | **0.770** | **0.627** | **0.436** | **0.347** |
| shipped beats with the right bar phase given (ceiling for bar finding) | | | 0.63 | 0.51 |

`final0` costs about a second per 30 s of audio on CPU and less on a GPU; finding the beat in a
3:16 song went from 6 s (librosa) to 3.3 s on DirectML. `small0` is 10x smaller and clearly worse.

**Why not the one-tempo tracker, which scores higher on dev?** GuitarSet was recorded to a click,
so one tempo is right for every track; real bands drift. On synthetic beat activations (a quarter
of the beats weak, off-beat notes scattered in) the one-tempo tracker at tightness 1600 found 0.99
of a steady 120 bpm but only 0.52 of a band slowing from 120 to 90 over a minute, and 0.59 of a
jump from 120 to 150. The tempo-curve tracker found 0.99 of all three. `test_tabgen.py`: "beat
tracker follows a slowing band" (the one-tempo tracker scores 0.52 on it and fails).

**Half time.** On 37 of 180 solos the tracker counts half as many beats as the annotation: fast
bossa nova and jazz, 130-200 bpm, styles usually felt in 2. The notes still land in readable
places, a bar of the tab spanning two of the annotation's. Pushing the tracker toward faster
tempos would fix the score here and give double-time tabs of ordinary songs, so it isn't done.

**Bars are the bigger gap now.** With the right bar phase the shipped beats would place 0.63 (dev)
and 0.51 (test) of notes. Scoring the bar candidates differently (probabilities instead of logits,
other windows, 4/4 only) changed nothing beyond noise, and adding the guitar's own note onsets or
low notes as a downbeat cue made it worse (solos don't favor beat 1). The limit is the downbeat
output on guitar without drums. GTZAN (above) shows songs with a band do much better.

Not tried: averaging Beat This!'s three training seeds (`final0-2`). It would triple the 78 MB
download and the run time, and the paper reports small gains from it.

## Songs with a band: GTZAN

GuitarSet is solo guitar. To see how real songs do, the harness also scores GTZAN: 1000 30 s clips
of ten genres with beat and downbeat annotations (CPJKU's corrected set), which Beat This! left out
of training. Even clip numbers are dev, odd are test; 997 clips are usable (`jazz.00054` is broken;
six jazz clips have beats but no downbeats and count for beat F only).

| GTZAN | dev (497) | test (500) |
|---|---|---|
| Beat F | 0.839 | 0.837 |
| Bar lines on the true downbeats (F) | 0.732 | 0.705 |
| Beats on the right beat of the bar | 0.679 | 0.660 |

So with a band, the beat is right about 84% of the time and two thirds of beats sit on the right
beat of the bar. Solo guitar is the hard case, not the typical one.

Tried there: letting the bar phase change mid-song (a small HMM over beats: position in the bar
advances by one, or jumps with a penalty, with the downbeat strength as evidence). Over nine
settings it matched the single phase on GTZAN to within 0.006 and was worse on GuitarSet, so
`meter` keeps one phase per song.

Also tried: harmonic change as a downbeat cue (chords change on beat 1). Per beat, how different
the chroma of the two beats after is from the two before (from the note model on GuitarSet, from
the audio on GTZAN), added to the downbeat strength when scoring the bar phase. On its own it
places 0.18-0.20 of solo notes; added at any weight it cost GuitarSet 0.01-0.11 and moved GTZAN by
under 0.01. Solos outline the harmony too loosely, and with a band the downbeat output already
hears the change.

Also tried: fine-tuning Beat This! itself on GuitarSet's solos (Beat This!'s own shift-tolerant
loss, speed-changed copies for augmentation, scored through tabgen's real pipeline). Settings were
picked by training on players 00-01 and validating on 02, where bar placement went 0.314 to 0.42
and beat F 0.70 to 0.78. Trained on all of 00-02 and scored once on 03-05, three runs:

| Test players 03-05 / GTZAN test | Original | Fine-tuned (three runs) |
|---|---|---|
| Solo bar slot | 0.347 | 0.311 / 0.334 / 0.360 |
| Solo beat F | 0.627 | 0.628 / 0.638 / 0.656 |
| GTZAN beat on the right beat of the bar | 0.660 | 0.546 / 0.528 / 0.526 |

No gain on held-out players, and band music got much worse. The validation gain was one player
plus picking the best checkpoint. Every variant forgot band music within 100 steps, even training
only the 1,026-weight output layer, so solo-guitar targets alone pull the outputs the wrong way for
bands; replaying band music would need annotated band audio we could train on and ship, and
GTZAN is neither (copyrighted, and the test set). Routing solo guitar to a separate model doesn't
work either without a router: brightness (energy above 5 kHz) can't tell GuitarSet's miked
acoustic from half of GTZAN.

## The caveat: Beat This! has heard GuitarSet

Beat This! was trained on 16 datasets, GuitarSet among them, but only its 180 **comping** tracks
(`guitarset/8-folds.split` in CPJKU/beat_this_annotations has no solos). So the harness scores
rhythm on the 180 solos only. Each solo is the same player, lead sheet and tempo as a comp track the
model trained on, though a different recording, so treat the rhythm figures as slightly generous.

## Not done

- **Time signatures**: 3/4 is detected (`test_tabgen.py`: "waltz reads as 3/4"), but every
  GuitarSet track is 4/4, so it isn't measured. 6/8 and odd meters read as 3/4 or 4/4.
- **Note lengths in the text tab**: ASCII tab marks where notes start, as hand-written tabs do.
  The play-along view shows lengths.
