# Chord names

Code: `tabgen.chords`. Shown above the staff in the play-along view, above the bars in `tab.txt`,
and stored as `chords` in `tab.json`.

## How

The note model already says, every 12 ms, how likely each of the 88 piano keys is sounding
(`model.npz`, the `note` posteriorgram). `chords` averages that over 0.1 s, folds it into 12
pitch classes, and compares each frame with the 24 major and minor triads (cosine similarity, times
10, as a log-probability). It adds half the log-probability of the lowest note sounding, given
each chord (`CHORD_BASS`: how far above the root the guitar's lowest note was, learned from the
dev players). That is what tells C6 (C E G A over C) from Am7 (the same notes over A), and a
rootless Cmaj7 from Em. A Viterbi pass with a 0.95 chance of staying on the same chord each
frame smooths it, so a chord lasts about 2 s unless the notes clearly change. Stretches with no
notes get no chord. No extra model, and it reruns with "Regenerate tab".

**Only where the guitar plays chords.** Over a single-note line a chord name is mostly a guess:
the root was right 0.27 of the time on GuitarSet's solos. So a chord is shown only if at least a
quarter of the tab events inside it have two or more notes. Per track, that cut separates the two
cleanly (comps: median 52% chord events, 5th percentile 33%; solos: median 2%), and it shows
names on 99% of comps and 6% of solos. It works per chord, so a song with strummed verses and a
single-note solo gets names on the verses only.

## Numbers

GuitarSet's lead-sheet chords, scored with mir_eval (time-weighted): **root** is the chord's root
note right, **major/minor** is root and third right (a 7th chord counts as its triad;
half-diminished chords are left out of that score).

| Comping tracks | Root | Major/minor |
|---|---|---|
| **Shipped: triads + learned bass prior, hidden over single notes, dev** | **0.843** | **0.771** |
| **Shipped, test (held out: prior learned on dev)** | **0.703** | **0.650** |
| The same without hiding, dev / test | 0.887 / 0.728 | 0.808 / 0.672 |
| Bass prior weight 0.25 / 1.0, test | 0.696 / 0.708 | 0.651 / 0.651 |
| Triads only, no bass prior (v0.1 of this feature), dev / test | 0.840 / 0.569 | 0.772 / 0.539 |
| Templates learned per quality from the other players, dev / test | 0.501 / 0.398 | 0.454 / 0.270 |
| The same, centered (correlation), dev / test | 0.858 / 0.613 | 0.782 / 0.482 |
| Chroma from the audio (librosa CQT), dev | 0.804 | 0.708 |
| Notes, with 7, maj7 and min7 chords too, dev | 0.602 | 0.554 |
| The same, 7th chords penalized 0.5 / 1 / 2, dev | 0.794 / 0.842 / 0.834 | 0.729 / 0.773 / 0.766 |
| Notes, lowest note weighted toward the root (weight 2 / 5 / 10), dev | 0.842 / 0.762 / 0.719 | 0.762 / 0.681 / 0.638 |
| Notes, stickier (0.99) or looser (0.9) smoothing, dev | 0.830 / 0.842 | 0.763 / 0.772 |

Hidden stretches count as wrong in these scores, which is why hiding costs 0.04 on dev comps:
some comping is arpeggiated or single-note funk. Rows without "test" are dev only. The bass prior
weight (0.5) was picked by cross-validation: learned on dev and scored on test, then the other way
round (dev scored 0.887 with the prior learned on test players too).

**Jazz voicings, and the fix.** Without the bass prior, rock and singer-songwriter comps got the
root right about 0.90 of the time, but jazz and bossa nova only 0.38 on test (0.75 on dev). The
test players lean on 6th and major-7th voicings: on their jazz and bossa comps, 13% of the time a
major chord read as the minor chord a 6th up (C6 = Am7) and 9% as the minor chord a 3rd up (Cmaj7
without its root = Em). The notes alone can't separate those; the lowest note can, and with it
jazz and bossa test comps went from 0.38 to 0.68.

Why the earlier "weight the lowest note toward the root" try hurt and this doesn't: that rewarded
only the root. The learned prior also knows the fifth is a common bass note (15%) and, most of all,
makes a chord whose bass note isn't in it very unlikely (under 1-5%), which is the C6 / Am7 case.

Learned chord templates (averaging what the dev players' chords actually look like) did worse: the
averages are nearly flat (root 0.45, everything else about 0.25), so every chord fits about
equally. Centered they help root a little but hurt major/minor. A prior favoring root motion by a
fourth (V to I) changed nothing.

The note model beats a chromagram from the audio because it already separates the guitar's notes
from their overtones. Seventh chords made everything worse: a four-note template matches almost
any strummed chord with an added note, so it took over. Weighting the bass note hurt because in
bossa nova and jazz comping the lowest note often isn't the root (alternating bass, inversions).

The harness scores comps only, since solos mostly show no chords.

## Not done

- Using the song's other instruments: in a band mix, the bass guitar would settle the root even
  better, but tabgen reads chords from the isolated guitar.
- 7th, sus and other chord qualities. GuitarSet's performed-chord annotations have them; a
  quality only gets shown if it can be detected reliably, and the plain templates can't.
- Chord diagrams (finger shapes). The tab already says which frets.
