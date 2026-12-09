# Accuracy: the GuitarSet harness

Code: `harness.py`. Baselines: `harness/baseline.json`. Every recorded run: `harness/history.csv`.

## Current figures

| Split | Tracks passing | Note F1 | Precision | Recall | Right string (detected notes) | Right string (true notes) |
|---|---|---|---|---|---|---|
| all | 144 / 360 | 0.814 | 0.821 | 0.824 | 0.714 | 0.725 |
| dev (players 00-02) | 67 / 180 | 0.802 | 0.813 | 0.808 | 0.713 | 0.721 |
| test (players 03-05, never tuned on) | 77 / 180 | 0.827 | 0.829 | 0.839 | 0.715 | 0.729 |
| comp (chords) | 63 / 180 | 0.756 | 0.801 | 0.735 | 0.751 | 0.769 |
| solo (single lines) | 81 / 180 | 0.873 | 0.841 | 0.912 | 0.676 | 0.680 |

Rhythm, solo tracks only ([rhythm.md](rhythm.md) says why): beat F 0.770 dev, 0.627 test; notes
in the right 16th of the bar 0.436 dev, 0.347 test (v0.1.0: 0.052 and 0.036). Songs with a band
(GTZAN, 997 clips): beat F 0.838, bar lines on downbeats F 0.718, beats on the right beat of the
bar 0.670.

Chord names, comping tracks only ([chords.md](chords.md)): root 0.843 dev, 0.703 test; major/minor
0.771 dev, 0.650 test. The lowest note sounding is what reads jazz voicings (test root was 0.549
without it).

v0.1.0, scored the same way, for comparison: 47 / 360 passing, note F1 0.788, right string 0.513 on
detected notes and 0.536 on true notes (solos 0.367).

## The corpus

[GuitarSet](https://guitarset.weebly.com/) 1.1.0 (CC-BY 4.0): 360 excerpts of about 30 s, six
players, each playing 30 lead sheets twice (`comp`: accompaniment, `solo`: a single-line
improvisation) in five styles. A hexaphonic pickup recorded each string separately, so every note
is annotated with the string it was played on; the fret follows from the pitch. We score the
`audio_mono-mic` recordings (a microphone in front of the guitar), the closest thing in the set
to a song captured from speakers.

`py harness.py fetch` downloads the annotations (39 MB) and mic audio (657 MB) from Zenodo into
`%LOCALAPPDATA%\guitartab\guitarset` (`GUITARSET` overrides). That took about 15 minutes; Zenodo
is slow. The corpus is not in the repo. Without it `run` prints `SKIP` and exits 0.

## Metrics

- **Note F1**: mir_eval's onset-only rule, the standard in transcription papers. A detected note
  matches a true one when the pitch is within 50 cents and the onset within 50 ms. The mean over
  tracks is reported.
- **Right string, detected notes**: of the notes that matched, how many sit on the string the
  player used. This is what a user sees: the full pipeline, audio to tab.
- **Right string, true notes**: the fret assignment fed the annotated notes, with detection
  taken out. This isolates the fingering algorithm, which is what it was tuned on.
- **Beat F** (solos): mir_eval's beat F-measure, 70 ms window, against GuitarSet's beat annotations.
- **Bar slot** (solos): of the true note onsets, how many the tab's grid puts in the right 16th of
  the bar. Bar 1, beat 3 and bar 2, beat 3 count the same: a bar off is still readable.
- **Chord root, major/minor** (comps): mir_eval's chord scores against the lead sheet, time-weighted;
  time where the app shows no chord counts as wrong.
- **Band beat F, downbeat F, bar slot** (GTZAN): the same rhythm questions on songs with a band;
  bar slot uses the true beats as the events.
- **A track passes** when note F1 >= 0.75 and right string on true notes >= 0.75. The pass count
  is the headline number: it only moves when whole tracks get usable.

`run` fails (exit 1) when any mean drops more than 0.005 below the baseline, or the pass count
drops. `run --update` accepts the new figures; do that only for a change that was meant to trade
one metric for another, and say so in the commit.

## Dev and test split

Players 00-02 are **dev**: every weight and threshold was tuned on them, and `fingering.json` was
learned from their annotations. Players 03-05 are **test** and were looked at once per change, after
tuning, to check it generalizes. A change that helps dev and hurts test is overfitting.

That check mattered: hand-tuning the first position model's weights on dev raised dev from 0.675 to
0.688 and dropped test from 0.547 to 0.524. Those weights were thrown away.

## How the numbers moved (2026-12-07)

| Change | Right string, true notes (test) | Note F1 (test) |
|---|---|---|
| v0.1.0: Viterbi over fingerings, pull toward the nut | 0.536 (all) | 0.809 |
| Hand-position Viterbi (index-finger fret as the state) | 0.547 | |
| Learned string preference alone, no movement model | 0.692 | |
| Hand position + learned preference, weights grid-searched on dev | 0.733 | |
| Note thresholds tuned on dev (onset 0.6, frame 0.4, 70 ms, overtone cut 0.6, chord window 20 ms) | 0.729 | 0.827 |

The last row gives up 0.004 of string accuracy for 0.018 of note F1. The chord window going from
35 to 20 ms splits some fast runs that had been grouped as chords, which helps detection and costs
the fingering a little.

## What's left

- **Solos sit at 0.68 right string.** A run can usually be played in two positions, and the
  player's choice depends on what comes next and on habit. The learned table knows habit by pitch,
  not by phrase.
- **Comp recall is 0.735.** Strummed chords bury inner voices. The two worst tracks
  (`04_BN3-154-E_comp`, `04_Jazz1-200-B_comp`, F1 about 0.3) are fast, dense comping.
- **This is solo guitar.** GuitarSet has no band, so the harness does not measure demucs
  isolation. Real songs score lower than this; how much lower needs a corpus with a band and tab.

## Tried and dropped: bends, slides, hammer-ons (2026-12-07)

The plan was to mark techniques in the tab. GuitarSet has ground truth for two of them: its
per-string pitch curves show a **bend** as a sustained rise inside one note, and a **slide** as two
notes on one string joined by a pitch glide. Hammer-ons and pull-offs leave no mark in the
annotations (a re-picked note looks the same), so those can't be measured at all.

Definitions used, on the 180 solo tracks (comping parts showed "bends" that were crosstalk between
strings): a bend rises at least 0.75 semitone above the note's start and holds it for 40 ms,
ignoring the note's last quarter, where the move to the next note shows up. 188 bends on dev, 2%
of solo notes. A slide is a same-string pair at least 2 semitones apart, under 20 ms apart, whose
pitch passes through the notes between. 216 on dev.

What came out:

- **basic-pitch's pitch-bend output finds none of them** (bend F1 0.02 on dev at any threshold).
  It doesn't bend the note; it ends it and starts a new one 1-2 semitones up, with an onset about
  as strong as a fresh pick. A bend, a slide, a hammer-on and a re-pick all come out as "note,
  then another note right after".
- Its pitch curve (1/3 semitone bins, 86 frames a second) doesn't show the glide either: the number
  of frames between the two pitches is the same for bends, slides and ordinary pairs (median 0).
- pyin on the mic audio around each join (5.8 ms hop) does see slides, weakly. The best threshold
  found 14% of slides at 49% precision; catching a third of them meant three wrong marks for
  every right one. Bends still didn't separate.

A tab that marks slides wrongly half the time is worse than one that doesn't mark them, so none of
this shipped. A model trained for techniques (with labeled data GuitarSet doesn't have) is the way
to revisit it. Scripts were scratch; the definitions above are enough to redo the numbers.
