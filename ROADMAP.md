# Roadmap

## Next
- Bar finding on solo guitar: bar placement would reach 0.63 dev / 0.51 test (from 0.44 / 0.35)
  with the right bar phase alone; the downbeat output is the limit (docs/rhythm.md). Harmonic
  change, note onsets, low notes and fine-tuning Beat This! on GuitarSet's solos all failed. It
  needs more annotated solo-guitar recordings than GuitarSet's 180. With a band (GTZAN) it is
  already 0.67.
- Tab techniques need a model trained for them: basic-pitch and pyin can't tell a bend, slide or
  hammer-on from a re-picked note (docs/accuracy.md). Watch for one; GuitarSet can't train it.
- Capo setting, and 7-string and bass tunings.

## Project
- CI runs ruff and `test_tabgen.py` on every push; add the accuracy harness on a cached corpus.
- Build the Windows release zip in CI instead of on a developer's machine (the models come from
  the `models-1` release).
- Prove Setup.cmd on a clean Windows VM (the Windows download is proved, docs/building.md).

## Binaries
- **Windows**: done in 0.2.0 (`tools/build_windows.ps1`, docs/building.md). Left: code signing,
  so SmartScreen stops warning; a test on a PC with an AMD or Intel GPU; recording tested on a
  clean machine.
- **Linux, macOS** builds the same way (PyInstaller, onnxruntime, both models, the page); each has
  to be built on its own OS.
- Capture per platform. Windows: WASAPI loopback (today). Linux: the PipeWire/PulseAudio monitor
  source, which PortAudio already lists as an input. macOS: no loopback without help; ScreenCaptureKit
  can capture system audio on macOS 13+ (native code), otherwise the user installs a loopback driver
  such as BlackHole. Import works everywhere.
- **Android**: possible, as its own app. Android 10+ can capture other apps' audio
  (AudioPlaybackCapture), but each app can opt out, so Spotify may refuse. basic-pitch has a TFLite
  model that runs on a phone; demucs on a phone is likely too slow. A phone can already be the
  play-along screen for tabs made on the PC if the server listens on the LAN.

## Later
- Now-playing from Windows' media session API, so YouTube and other players name the song too
  (Spotify only today).
- Split one long capture into songs when the track title changes.
- Guitar Pro / MusicXML export.

## Out of scope
- Downloading songs from streaming services. guitartab records what you play, like a tape deck.
- Hosting it as a web service. It records your sound card and stays on 127.0.0.1.
