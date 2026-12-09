"""Screenshots of a running guitartab for the README: docs/screenshots/*.png.

Imports two GuitarSet recordings (CC-BY 4.0, PROVENANCE.md) into a throwaway library, waits for
their tabs, and photographs the page in a headless browser, so no window opens.

    python tools/screenshots.py [guitartab.exe]

With an exe (the Windows build) it shoots that; without, app.py in the repo's .venv. Needs Playwright
(`pip install playwright && playwright install chromium`) and the corpus (`harness.py fetch`).
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"
DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
AUDIO = DATA / "guitartab" / "guitarset" / "audio_mono-mic"
PORT = 8799
URL = f"http://127.0.0.1:{PORT}"
SONGS = [  # (file, title shown, seconds to show)
    ("00_Rock1-130-A_comp_mic.wav", "GuitarSet: rock comping in A", 9.0),
    ("03_Jazz2-187-F#_solo_mic.wav", "GuitarSet: jazz solo in F#", 6.0),
]


def api(path, data=None, headers=None):
    with urlopen(Request(URL + path, data=data, headers=headers or {}), timeout=30) as r:
        return json.loads(r.read())


def main():
    venv = ROOT / ".venv" / "Scripts" / "python.exe"  # the app's own environment; Playwright's may lack its packages
    cmd = ([str(Path(sys.argv[1]).resolve())] if sys.argv[1:]
           else [str(venv if venv.exists() else sys.executable), str(ROOT / "app.py")])
    lib = tempfile.mkdtemp(prefix="guitartab-shots-")
    env = dict(os.environ, GUITARTAB_LIB=lib, GUITARTAB_PORT=str(PORT))
    app = subprocess.Popen([*cmd, "--no-browser"], env=env)
    try:
        for _ in range(120):
            try:
                api("/api/state")
                break
            except OSError:
                time.sleep(1)
        ids = []
        for name, title, _ in SONGS:
            sid = api("/api/import", (AUDIO / name).read_bytes(),
                      {"X-Filename": quote(title + ".wav"), "X-Separate": "1"})["id"]
            ids.append(sid)
            time.sleep(1.1)  # song folders are named by the second
        for _ in range(600):
            st = {s["id"]: s["status"] for s in api("/api/state")["songs"]}
            if all(st.get(i) in ("ready", "error") for i in ids):
                break
            time.sleep(1)
        assert all(st[i] == "ready" for i in ids), st
        tab = api(f"/api/song/{ids[0]}")["tab"]  # a saved version, so the library shows one
        api(f"/api/song/{ids[0]}/save", json.dumps({"name": "My version 1", "base": None, "events": tab["events"],
                                                    "chords": tab["chords"]}).encode())
        OUT.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            browser = p.chromium.launch()

            def blank_now_playing(route):  # the header shows what this PC's Spotify is playing: not for the README
                state = json.loads(route.fetch().text())
                route.fulfill(json={**state, "now_playing": None})

            def shoot(hash_):
                page = browser.new_page(viewport={"width": 1400, "height": 860})
                page.route("**/api/state", blank_now_playing)
                page.goto(f"{URL}/#{hash_}")
                page.wait_for_timeout(2500)
                return page

            for name, sid, (_, _, at) in zip(("play-along.png", "solo.png"), ids, SONGS, strict=True):
                shoot(f"{sid}@{at}").screenshot(path=OUT / name)
            page = shoot(f"{ids[0]}@{SONGS[0][2]}")
            page.click("#viewSeg [data-v=text]")
            page.wait_for_timeout(1000)
            page.screenshot(path=OUT / "text-tab.png")
            page = shoot(f"{ids[0]}@{SONGS[0][2]}")  # the editor, on the saved version, one note picked
            page.click("#songs li.ver")
            page.wait_for_timeout(1000)
            page.click("#editBtn")
            page.evaluate(f"""S.pick = (() => {{ const ev = S.tab.events.find(e => e.t > {SONGS[0][2]} + 0.4);
                                               return {{ ev, s: ev.n[0][0] }}; }})(); draw();""")
            page.wait_for_timeout(500)
            page.screenshot(path=OUT / "editor.png")
        print("saved", *sorted(f.name for f in OUT.glob("*.png")))
    finally:
        app.terminate()


if __name__ == "__main__":
    main()
