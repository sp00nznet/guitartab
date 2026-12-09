# Security

## What guitartab touches

- **Records** the selected source while Record is on: everything playing through that output
  device (calls, notifications, anything else playing at the time), or a microphone.
- **Reads** window titles to find Spotify's (the song name). Only the title of a window owned
  by `Spotify.exe` is kept.
- **Writes** songs under `%USERPROFILE%\Music\guitartab\` (or `GUITARTAB_LIB`).
- **Deletes** only: a song you delete (its whole folder), the raw capture or uploaded copy after
  it has been converted, the stem and cached analysis when you choose Re-analyze, and the empty
  folder a recording that failed to start leaves behind.
- **Serves** an HTTP page on `127.0.0.1:8765` only, not reachable from the network. It has no
  login, so any program on this PC can use it, including starting a recording. Web pages can't:
  a request whose `Host` isn't `127.0.0.1:8765`/`localhost:8765`, or whose `Origin` is another
  site, gets a 403 (cross-site POSTs and DNS rebinding).
- **Network**: none, except downloading the guitar isolation and beat models (190 MB) from this
  repo's GitHub release when Setup asks to, checked against a SHA-256 pinned in `tabgen.py` before it is
  used. (A dev machine running demucs on PyTorch instead downloads demucs' weights from Meta.) No telemetry.

## Reporting a problem

Open a GitHub issue. For something that shouldn't be public, use GitHub's private vulnerability
reporting on this repo (Security tab > Report a vulnerability).
