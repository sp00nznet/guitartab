"""guitartab app: capture what Windows is playing, queue it through tabgen, serve the play-along UI.

A local web page (stdlib http.server on 127.0.0.1) because a scrolling tab, a fretboard and an
audio element with half-speed playback are a few lines each in a browser and a project in tkinter.
The API is in docs/api.md. Songs live in ~/Music/guitartab/<id>/ (docs/data-model.md).
"""
import json
import mimetypes
import os
import queue
import re
import shutil
import sys
import threading
import time
import traceback
import webbrowser
import wave
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import numpy as np

import tabgen

VERSION = "0.2.0"
LIB = Path(os.environ.get("GUITARTAB_LIB") or Path.home() / "Music" / "guitartab")
STATIC = Path(__file__).with_name("static")
PORT = int(os.environ.get("GUITARTAB_PORT") or 8765)
IDLE = 0.1  # seconds without a callback before the stream counts as idle and silence is padded


# ---------------------------------------------------------------- capture (from audiosort)

def list_sources():
    """[(label, device index)] for every WASAPI output (as loopback) and input; default output first."""
    import pyaudiowpatch as pa
    p = pa.PyAudio()
    try:
        wasapi = p.get_host_api_info_by_type(pa.paWASAPI)
        default_out = p.get_default_wasapi_loopback()["index"]
        default_in = wasapi["defaultInputDevice"]
        outs, ins = [], []
        for i in range(p.get_device_count()):
            d = p.get_device_info_by_index(i)
            if d["hostApi"] != wasapi["index"] or d["maxInputChannels"] < 1:
                continue
            name = d["name"].removesuffix(" [Loopback]")
            if d.get("isLoopbackDevice"):
                outs.append((f"Output: {name}" + (" (default)" if i == default_out else ""), i))
            else:
                ins.append((f"Input: {name}" + (" (default)" if i == default_in else ""), i))
    finally:
        p.terminate()
    outs.sort(key=lambda s: s[1] != default_out)
    return outs + ins


class Recorder:
    """Streams a WASAPI capture device into a 16-bit WAV. Copied from audiosort (same author, MIT).

    WASAPI loopback sends nothing while nothing plays, so idle time is padded with zeros from the
    wall clock; otherwise a paused song would splice together (audiosort docs/loopback.md).
    """

    def __init__(self, path, index=None):
        import pyaudiowpatch as pa
        self.pa = pa.PyAudio()
        try:
            dev = (self.pa.get_default_wasapi_loopback() if index is None
                   else self.pa.get_device_info_by_index(index))
            self.rate, self.ch = int(dev["defaultSampleRate"]), dev["maxInputChannels"]
            self.name = dev["name"]
            self.wav = wave.open(str(path), "wb")  # noqa: SIM115 -- open for the whole recording
            self.wav.setnchannels(self.ch)
            self.wav.setsampwidth(2)
            self.wav.setframerate(self.rate)
            self.lock = threading.Lock()
            self.last = time.perf_counter()
            self.idle = max(IDLE, 3 * 1024 / self.rate)
            self.peak = 0
            self.running = True
            self.stream = self.pa.open(format=pa.paInt16, channels=self.ch, rate=self.rate, input=True,
                                       input_device_index=dev["index"], frames_per_buffer=1024,
                                       stream_callback=self._cb)
        except Exception:
            if getattr(self, "wav", None):
                self.wav.close()
            self.pa.terminate()
            raise
        with self.lock:
            self.last = time.perf_counter()
        threading.Thread(target=self._pad_loop, daemon=True).start()

    def _cb(self, data, n, _info, _status):
        with self.lock:
            if self.running:
                self.wav.writeframes(data)
                self.peak = max(self.peak, int(np.abs(np.frombuffer(data, np.int16)).max(initial=0)))
                self.last = time.perf_counter()
        return (None, 0)

    def _pad_loop(self):
        while self.running:
            time.sleep(0.05)
            with self.lock:
                now = time.perf_counter()
                if self.running and now - self.last > self.idle:
                    self.wav.writeframes(bytes(int((now - self.last) * self.rate) * self.ch * 2))
                    self.last = now

    def take_peak(self):
        p, self.peak = self.peak, 0
        return p

    def stop(self):
        with self.lock:
            self.running = False
        self.stream.stop_stream()
        self.stream.close()
        self.pa.terminate()
        self.wav.close()


def now_playing():
    """'Artist - Song' from Spotify's window title, or None (paused, closed, or not Spotify).

    ponytail: Spotify only. Windows' media session API (winsdk) would cover browsers too; add it
    if people capture from YouTube more than from Spotify.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        n = u.GetWindowTextLengthW(hwnd)
        if n < 4:
            return True
        title = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, title, n + 1)
        if " - " not in title.value or title.value.startswith("Spotify"):
            return True
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            exe, size = ctypes.create_unicode_buffer(512), wintypes.DWORD(512)
            if k.QueryFullProcessImageNameW(h, 0, exe, ctypes.byref(size)) and \
                    exe.value.lower().endswith("\\spotify.exe"):
                found.append(title.value)
            k.CloseHandle(h)
        return not found

    u.EnumWindows(each, 0)
    return found[0] if found else None


# ---------------------------------------------------------------- library

def song_dir(sid):
    """The folder for a song id, or None. Ids come from the URL: only our own folder names pass."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}(_[0-9]+)?", sid or ""):
        return None
    d = LIB / sid
    return d if (d / "meta.json").exists() else None


def new_song(title, source):
    LIB.mkdir(parents=True, exist_ok=True)
    base = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    sid, n = base, 1
    while (LIB / sid).exists():
        n += 1
        sid = f"{base}_{n}"
    (LIB / sid).mkdir()
    write_meta(sid, {"id": sid, "title": title, "source": source, "created": time.time(), "status": "new"})
    return sid


def read_meta(sid):
    return json.loads((LIB / sid / "meta.json").read_text(encoding="utf-8"))


meta_lock = threading.Lock()


def write_meta(sid, meta):
    tmp = LIB / sid / "meta.json.tmp"
    tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    tmp.replace(LIB / sid / "meta.json")


def update_meta(sid, **kw):
    with meta_lock:
        m = read_meta(sid)
        m.update(kw)
        write_meta(sid, m)
        return m


def songs():
    if not LIB.exists():
        return []
    out = []
    for d in sorted(LIB.iterdir(), reverse=True):
        if (d / "meta.json").exists():
            m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            out.append({k: m.get(k) for k in ("id", "title", "status", "step", "error", "duration",
                                               "created", "source", "versions")})
    return out


# ---------------------------------------------------------------- saved versions (the tab editor)
# A version is the user's corrected copy of a tab: versions/<vid>.json in the song's folder, with its
# own tab.txt and MIDI. The machine transcription (tab.json) is never overwritten, so Regenerate and
# Re-analyze leave versions alone. meta["versions"] lists them for the library.

def version_path(sid, vid):
    return LIB / sid / "versions" / f"{vid}.json" if re.fullmatch(r"v[0-9]{10,16}", vid or "") else None


def load_tab(sid, vid=None):
    """The machine tab, or a saved version's."""
    if vid:
        p = version_path(sid, vid)
        return json.loads(p.read_text(encoding="utf-8"))["tab"] if p and p.exists() else None
    p = LIB / sid / "tab.json"
    return json.loads(p.read_text()) if p.exists() else None


def clean_edit(base, events, chord_list):
    """The editor's notes and chord names, checked, on the grid and tuning of the tab they were edited
    from: the page sends only what it can change, so a bad request can't break tab.txt or the page."""
    tuning = base["tuning"]
    evs = []
    for e in events[:100_000]:
        t, d = float(e["t"]), float(e["d"])
        frets = {int(s): int(f) for s, f, *_ in e["n"]}  # one note per string
        n = [[s, f, tuning[s] + f] for s, f in sorted(frets.items()) if 0 <= s < 6 and 0 <= f <= 30]
        if n and 0 <= t < 86400:
            evs.append({"t": round(t, 3), "d": round(min(max(d, 0.02), 30.0), 3), "n": n})
    evs.sort(key=lambda e: e["t"])
    chs = sorted(({"t": round(float(c["t"]), 3), "d": round(max(float(c["d"]), 0.05), 3),
                   "name": str(c["name"]).strip()[:16]} for c in chord_list[:10_000] if str(c["name"]).strip()),
                 key=lambda c: c["t"])
    for a, b in zip(chs, chs[1:], strict=False):  # a chord lasts until the next one starts
        a["d"] = round(min(a["d"], b["t"] - a["t"]), 3)
    return {**base, "events": evs, "chords": [c for c in chs if c["d"] > 0]}


def save_version(sid, name, tab, vid=None):
    """Write a version (a new one, or over vid) and its tab.txt and MIDI. Returns its id."""
    d = LIB / sid / "versions"
    d.mkdir(exist_ok=True)
    if not version_path(sid, vid):
        vid = f"v{int(time.time() * 1000)}"
        while (d / f"{vid}.json").exists():
            vid = f"v{int(vid[1:]) + 1}"
    title = read_meta(sid)["title"]
    (d / f"{vid}.json").write_text(json.dumps({"name": name, "saved": time.time(), "tab": tab}), encoding="utf-8")
    (d / f"{vid}.txt").write_text(tabgen.ascii_tab(tab["events"], tab["tuning"], tab, f"{title} ({name})",
                                                   chord_list=tab["chords"]), encoding="utf-8")
    tabgen.write_midi(d / f"{vid}.mid", [(e["t"], e["t"] + e["d"], m, 0.8)
                                         for e in tab["events"] for _, _, m in e["n"]])
    with meta_lock:
        m = read_meta(sid)
        vs = [v for v in m.get("versions", []) if v["id"] != vid] + [{"id": vid, "name": name, "saved": time.time()}]
        m["versions"] = sorted(vs, key=lambda v: v["id"])
        write_meta(sid, m)
    return vid


def delete_version(sid, vid):
    if version_path(sid, vid):
        for ext in ("json", "txt", "mid"):
            (LIB / sid / "versions" / f"{vid}.{ext}").unlink(missing_ok=True)
    with meta_lock:
        m = read_meta(sid)
        m["versions"] = [v for v in m.get("versions", []) if v["id"] != vid]
        write_meta(sid, m)


# ---------------------------------------------------------------- jobs

jobs = queue.Queue()
STEPS = 4


def prepare(sid):
    """Decode whatever came in (capture WAV, imported mp3...) to 44.1 kHz audio.wav, silence trimmed."""
    import librosa
    d = LIB / sid
    src = next((p for p in d.iterdir() if p.stem == "input"), d / "audio.wav")
    y = tabgen.load_audio(src)
    _, (a, b) = librosa.effects.trim(y, top_db=45)  # the second before you pressed play, and after
    y = y[:, max(0, a - 4410):b + 4410]
    if y.shape[1] < 44100:
        raise ValueError("Less than a second of sound was captured. Was anything playing on that source?")
    tabgen.save_audio(d / "audio.wav", y)
    if src.name != "audio.wav":
        src.unlink()
    return y.shape[1] / 44100


def worker():
    while True:
        sid, kind, settings = jobs.get()
        try:
            if not song_dir(sid):
                continue  # deleted while queued
            if kind == "retab":
                update_meta(sid, status="processing", step="Writing tab", settings=settings)
                tabgen.make_tab(LIB / sid, settings)
            else:
                update_meta(sid, status="processing", step="Preparing audio", progress=0)
                update_meta(sid, duration=prepare(sid))
                dev = tabgen.process(LIB / sid, separate=settings.get("separate", True),
                                     progress=lambda n, msg, sid=sid: update_meta(sid, step=msg, progress=n / STEPS))
                update_meta(sid, separated=dev is not None, device=dev)
            update_meta(sid, status="ready", step=None, error=None)
        except Exception as e:  # noqa: BLE001 -- shown on the song; the full trace goes to its log
            if song_dir(sid):
                (LIB / sid / "error.log").write_text(traceback.format_exc(), encoding="utf-8")
                update_meta(sid, status="error", step=None, error=str(e) or type(e).__name__)
        finally:
            jobs.task_done()


def enqueue(sid, kind="full", settings=None):
    update_meta(sid, status="queued", step="Waiting")
    jobs.put((sid, kind, settings or {}))


# ---------------------------------------------------------------- recording state

rec = {"r": None, "sid": None, "t0": 0.0, "title": None, "db": -99.0}
rec_lock = threading.Lock()


def start_recording(source_index, separate):
    with rec_lock:
        if rec["r"]:
            raise RuntimeError("Already recording.")
        title = now_playing()
        sid = new_song(title or datetime.now().strftime("Capture %b %d, %H:%M"), "capture")
        try:
            r = Recorder(LIB / sid / "input.wav", source_index)
        except Exception:
            shutil.rmtree(LIB / sid, ignore_errors=True)
            raise
        update_meta(sid, status="recording", separate=separate, auto_title=title is None)
        rec.update(r=r, sid=sid, t0=time.perf_counter(), title=title, separate=separate)
        return sid


def stop_recording():
    with rec_lock:
        r, sid = rec["r"], rec["sid"]
        if not r:
            return None
        r.stop()
        rec.update(r=None, sid=None)
    enqueue(sid, settings={"separate": rec.get("separate", True)})
    return sid


def recording_state():
    r = rec["r"]
    if not r:
        return None
    p = r.take_peak()
    rec["db"] = round(20 * np.log10(p / 32768), 1) if p else -99.0
    if not rec["title"]:  # Spotify may start playing after Record was pressed
        t = now_playing()
        if t:
            rec["title"] = t
            update_meta(rec["sid"], title=t, auto_title=False)
    return {"id": rec["sid"], "secs": round(time.perf_counter() - rec["t0"], 1), "db": rec["db"],
            "title": rec["title"], "device": r.name}


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body=b"", ctype="application/json", headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def fail(self, code, msg):
        self.send(code, {"error": msg})

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def foreign(self):
        """True for a request from another site: a web page could otherwise POST here (start a
        recording, delete songs) or read the library via DNS rebinding. Answers 403 itself."""
        hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in hosts and (origin is None or origin.split("://", 1)[-1] in hosts):
            return False
        self.fail(403, "requests from other sites are refused")
        return True

    def do_GET(self):
        if self.foreign():
            return
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self.send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/state":
            return self.send(200, {"recording": recording_state(), "songs": songs(),
                                   "demucs": tabgen.demucs_available(), "tunings": list(tabgen.TUNINGS),
                                   "defaults": tabgen.DEFAULTS, "now_playing": None if rec["r"] else now_playing()})
        if path == "/api/sources":
            try:
                return self.send(200, [{"label": lb, "index": i} for lb, i in list_sources()])
            except Exception as e:  # noqa: BLE001 -- no WASAPI, driver trouble
                return self.fail(500, f"Can't list audio devices: {e}")
        m = re.fullmatch(r"/api/song/([^/]+)(?:/(.+))?", path)
        if not m:
            return self.fail(404, "not found")
        d = song_dir(m[1])
        if not d:
            return self.fail(404, "no such song")
        what = m[2]
        if what is None:
            meta = read_meta(m[1])
            tab = json.loads((d / "tab.json").read_text()) if (d / "tab.json").exists() else None
            return self.send(200, {"meta": meta, "tab": tab, "has_stem": (d / "guitar.wav").exists(),
                                   "log": (d / "error.log").read_text(encoding="utf-8")[-2000:]
                                   if (d / "error.log").exists() else None})
        vm = re.fullmatch(r"version/(v[0-9]+)", what)
        if vm:
            p = version_path(m[1], vm[1])
            if not p or not p.exists():
                return self.fail(404, "no such version")
            return self.send(200, p.read_bytes())
        files = {"audio/mix": "audio.wav", "audio/guitar": "guitar.wav", "tab.txt": "tab.txt",
                 "notes.mid": "notes.mid"}
        vid = (re.search(r"[?&]v=(v[0-9]+)", self.path) or [None, None])[1]  # a saved version's export
        if vid and what in ("tab.txt", "notes.mid") and version_path(m[1], vid):
            files[what] = f"versions/{vid}{Path(what).suffix}"
        if what not in files or not (d / files[what]).exists():
            return self.fail(404, "not there")
        f = d / files[what]
        title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", read_meta(m[1])["title"])
        dl = [("Content-Disposition", f'attachment; filename="{title}{f.suffix}"')] if "audio" not in what else []
        return self.send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream", dl)

    def do_POST(self):
        if self.foreign():
            return
        path = self.path.split("?")[0]
        try:
            if path == "/api/record/start":
                b = self.body()
                return self.send(200, {"id": start_recording(b.get("index"), b.get("separate", True))})
            if path == "/api/record/stop":
                return self.send(200, {"id": stop_recording()})
            if path == "/api/import":
                name = Path(unquote(self.headers.get("X-Filename", "import.wav"))).name
                ext = Path(name).suffix.lower()
                if ext not in (".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".opus", ".aiff"):
                    return self.fail(400, f"Can't read {ext or 'that'} files. Try mp3, wav, flac, ogg or m4a.")
                sid = new_song(Path(name).stem, "import")
                n = int(self.headers.get("Content-Length") or 0)
                with open(LIB / sid / f"input{ext}", "wb") as f:
                    while n > 0:
                        chunk = self.rfile.read(min(n, 1 << 20))
                        if not chunk:
                            break
                        f.write(chunk)
                        n -= len(chunk)
                enqueue(sid, settings={"separate": self.headers.get("X-Separate", "1") == "1"})
                return self.send(200, {"id": sid})
            m = re.fullmatch(r"/api/song/([^/]+)/(retab|rename|delete|redo|save|unsave)", path)
            if not m or not song_dir(m[1]):
                return self.fail(404, "no such song")
            sid, act, b = m[1], m[2], self.body()
            if act == "save":  # the editor: {name, base (version id, or null: the machine tab), events, chords, id?}
                base = load_tab(sid, b.get("base"))
                if base is None:
                    return self.fail(409, "That tab isn't there any more.")
                try:
                    tab = clean_edit(base, b["events"], b.get("chords", []))
                except (KeyError, TypeError, ValueError, IndexError):
                    return self.fail(400, "That edit doesn't look like a tab.")
                name = str(b.get("name") or "").strip()[:80] or "My version"
                return self.send(200, {"id": save_version(sid, name, tab, b.get("id"))})
            if act == "unsave":
                delete_version(sid, b.get("id"))
            elif act == "rename":
                title = str(b.get("title", "")).strip()[:200]
                if title:
                    update_meta(sid, title=title)
            elif act == "delete":
                if rec["sid"] == sid:
                    return self.fail(409, "Stop the recording first.")
                shutil.rmtree(LIB / sid)
            elif act == "retab":
                if not (LIB / sid / "model.npz").exists():
                    return self.fail(409, "This song hasn't been analyzed yet.")
                st = {k: b[k] for k in tabgen.DEFAULTS if k in b}
                enqueue(sid, "retab", st)
            elif act == "redo":  # run the model again, e.g. with or without separation
                for f in ("guitar.wav", "model.npz", "tab.json"):
                    (LIB / sid / f).unlink(missing_ok=True)
                enqueue(sid, settings={"separate": b.get("separate", True)})
            return self.send(200, {"ok": True})
        except Exception as e:  # noqa: BLE001 -- device errors and the like, shown in the page
            return self.fail(500, str(e))


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows SO_REUSEADDR lets a second copy bind the same port silently
    daemon_threads = True


def main():
    url = f"http://127.0.0.1:{PORT}/"
    try:
        srv = Server(("127.0.0.1", PORT), Handler)  # local only: it can record your audio
    except OSError:  # already running (double-clicked twice): show that one
        print(f"Port {PORT} is busy; opening {url}, which is probably guitartab already running.")
        webbrowser.open(url)
        return
    LIB.mkdir(parents=True, exist_ok=True)
    for s in songs():  # the app was closed mid-job, or mid-recording: pick those back up
        if s["status"] in ("queued", "processing", "recording"):
            enqueue(s["id"], settings={"separate": read_meta(s["id"]).get("separate", True)})
    threading.Thread(target=worker, daemon=True).start()
    print(f"guitartab {VERSION} running at {url}  (Ctrl+C to quit)  library: {LIB}")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if rec["r"]:
            stop_recording()


if __name__ == "__main__":
    main()
