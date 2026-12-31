"""Check an installation (source or desktop build): `Sedjem --self-test [--window] [--report out.json]`.

1. tray      what the tray icon needs is here: its library loads (pythonnet on Windows, jeepney on Linux) and
             its icon file exists. "tray" says whether a tray exists now: always on Windows; on Linux when the
             desktop has one (KDE Plasma, GNOME with the AppIndicator extension), and none is no failure. With
             --window the icon is also made, before the window as the desktop app does it, and removed after
2. worker    the model process starts and imports everything a local run needs
3. server    the interface and the API answer
4. job       a generated tone is uploaded, converted to 16 kHz FLAC and "transcribed" by a stand-in
             for the ElevenLabs API on 127.0.0.1 (nothing leaves the computer)
5. video     a generated MPEG-4 clip is converted to the job page's video (app/video.py): H.264, or VP9 on a
             Linux where no H.264 encoder works
6. mcp       the assistants' server (app/mcp.py) is started as an assistant starts it (Sedjem --mcp, or
             python -m app.mcp from source) on a data folder with one transcription, and answers over
             real pipes: the 2026-07-28 discover and a search, then the initialize handshake and the tools
7. mcp_http  assistants over HTTP (app/mcp_http.py), listening in this process on a free port of 127.0.0.1, never
             the real one: a search in each version of the protocol, and a request without the token is refused
8. window    (--window) a native window opens, its page is let in through the bridge as the desktop app's is, loads the
             app and closes
9. models    (--models, downloads about 820 MB) whisper-medium and the voiceprint model are
             downloaded with the app's own downloader, and a public 11 s speech sample (JFK, from
             the openai/whisper repository) is transcribed with speaker labels through the app

Exit code 0 when every check passed. A windowed build has no console, so --report is the way to
see the results there.
"""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np
import soundfile as sf

import recordings

from . import __version__, assistants
from .config import FROZEN, ROOT, Config
from .downloads import Downloads
from .engines import worker_command
from .server import make_server
from .session import LOCAL

SAMPLE = "https://github.com/openai/whisper/raw/main/tests/jfk.flac"

REPLY = {"language_code": "ara", "text": "تمام test", "words": [
    {"text": "تمام", "start": 0.1, "end": 0.5, "type": "word", "speaker_id": "speaker_0"},
    {"text": " ", "start": 0.5, "end": 0.6, "type": "spacing", "speaker_id": "speaker_0"},
    {"text": "test", "start": 0.6, "end": 1.0, "type": "word", "speaker_id": "speaker_1"}]}


class FakeElevenLabs(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.dumps(REPLY).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()


def check_tray(results, icon=False, platform=None):
    """What the tray icon needs (see the top), into results["tray"]. Returns the icons that were made (icon, and a
    tray exists), for remove_icons() once the window check is over. A build must carry the library; from source it
    may be missing (requirements-desktop.txt is not installed for a run in a browser), which is said, not failed."""
    platform = platform or sys.platform
    if platform == "win32":
        from . import tray_windows as backend
        file, library = ROOT / "desktop" / "sedjem.ico", "pythonnet"
        loads, exists = backend.load_clr, (lambda: True)  # Windows always has a notification area
    elif platform.startswith("linux"):
        from . import tray_linux as backend  # type: ignore[no-redef]  # one of the two is imported
        file, library = ROOT / "app" / "static" / "icon-512.png", "jeepney"
        loads, exists = (lambda: importlib.import_module("jeepney.io.blocking")), backend.tray_exists  # type: ignore[attr-defined]  # tray_linux's
    else:
        results["tray"] = {"ok": True, "tray": False, "note": "no tray icon on this system"}
        return []
    out = results["tray"] = {"ok": False, "library": library, "loads": False, "icon_file": file.is_file(),
                             "tray": False}
    try:
        loads()
        out["loads"] = True
    except Exception as e:  # noqa: BLE001 — into the report
        out["error"] = f"{type(e).__name__}: {e}"
    out["tray"] = bool(out["loads"] and exists())
    out["ok"] = out["icon_file"] and (out["loads"] or not FROZEN)
    if not (icon and out["tray"]):
        return []
    tray = backend.Tray(file).start()
    tray.set_status("Sedjem self-test")
    out["icon"] = bool(tray.present)
    out["ok"] = out["ok"] and out["icon"]
    return [tray]


def remove_icons(results, icons):
    for tray in icons:
        tray.stop()
        results["tray"]["removed"] = not tray.present
        results["tray"]["ok"] = results["tray"]["ok"] and results["tray"]["removed"]


def check_worker(tmp):
    log = Path(tmp) / "worker.log"
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT),
           "SEDJEM_LOG": str(log)}
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # type: ignore[attr-defined]  # Windows only
    r = subprocess.run(worker_command(Config()) + ["--check-imports"], cwd=ROOT, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=600, creationflags=flags)
    output = (r.stdout or "") + (r.stderr or "") + (log.read_text(encoding="utf-8") if log.exists() else "")
    return {"ok": r.returncode == 0, "output": output.strip()[-3000:]}


def get(url, data=None, headers=None, method=None, token=None):
    """A request to the app's server; token is its secret (app/session.py), which every /api request needs."""
    auth = {"X-Sedjem-Token": token} if token else {}
    req = urllib.request.Request(url, data=data, headers={"X-Sedjem": "1", **auth, **(headers or {})}, method=method)
    with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310  # the app's own address
        body = r.read()
        return json.loads(body) if "json" in r.headers.get("Content-Type", "") else body.decode("utf-8", "replace")


def check_server_and_job(tmp, results, window):
    mock = ThreadingHTTPServer(("127.0.0.1", 0), FakeElevenLabs)
    threading.Thread(target=mock.serve_forever, daemon=True).start()
    storage = Path(tmp) / "app_data"
    storage.mkdir()
    (storage / "config.toml").write_text(
        f'[[models]]\nid = "elevenlabs"\nbase_url = "http://127.0.0.1:{mock.server_address[1]}"\n', encoding="utf-8")
    cfg = Config(storage=storage, home=tmp)
    cfg.save_key("elevenlabs", "self-test")
    server, app = make_server(cfg, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        token = app.session.secret
        page, status = get(base + "/"), get(base + "/api/status", token=token)
        results["server"] = {"ok": "Sedjem" in page and status.get("app") == "sedjem",
                             "models": {m["id"]: m["ready"] for m in status["models"]}}
        t = np.arange(int(44100 * 2)) / 44100
        wav = Path(tmp) / "tone.wav"
        sf.write(wav, np.stack([0.2 * np.sin(2 * np.pi * 440 * t)] * 2, axis=1).astype(np.float32), 44100)
        job = get(base + "/api/jobs?model=elevenlabs&speakers=auto&name=tone.wav&confirm_upload=1",
                  data=wav.read_bytes(), headers={"Content-Type": "audio/wav"}, token=token)
        r, end = None, time.time() + 120
        while time.time() < end:
            r = get(f"{base}/api/jobs/{job['id']}", token=token)
            if r["job"]["status"] in ("done", "failed", "cancelled"):
                break
            time.sleep(0.3)
        info = sf.info(str(storage / "jobs" / job["id"] / "audio.flac"))
        results["job"] = {"ok": r["job"]["status"] == "done" and len(r["lines"]) == 2 and info.samplerate == 16000
                          and info.channels == 1, "status": r["job"]["status"], "error": r["job"].get("error"),
                          "lines": len(r["lines"]), "audio": f"{info.samplerate} Hz, {info.channels} ch, {info.duration:.1f} s"}
        if window:
            results["window"] = check_window(base + "/", token)
    finally:
        app.runner.shutdown()
        server.shutdown()
        server.server_close()
        mock.shutdown()
        mock.server_close()


def check_video(tmp):
    """The encoder that the job page's video is made with (app/video.py), tried on a clip made with FFmpeg's own
    MPEG-4 encoder (in every build). Windows and macOS have an H.264 encoder; on Linux VP9 is right too."""
    import av

    from . import video
    clip, out = Path(tmp) / "clip.avi", Path(tmp) / "video.mp4"
    with av.open(str(clip), "w") as c:
        s = c.add_stream("mpeg4", rate=10)
        s.width, s.height, s.pix_fmt = 64, 48, "yuv420p"
        for i in range(10):
            frame = av.VideoFrame.from_ndarray(np.full((48, 64, 3), i * 20, np.uint8), format="rgb24")
            frame.pts = i
            c.mux(s.encode(frame))
        c.mux(s.encode(None))
    shown = video.make(clip, out, lambda t: None, lambda: False)
    with recordings.open_recording(out) as c:
        codec = c.streams.video[0].codec_context.name
    right = ("h264", "vp9") if sys.platform.startswith("linux") else ("h264",)
    return {"ok": shown == {"width": 64, "height": 48} and codec in right, "encoder": video.encoder(), "codec": codec}


def one_transcription(home):
    """A data folder with one transcription, for the checks of the assistants' server: its id."""
    jid = "20260101-120000-abcd"
    folder = home / "app_data" / "jobs" / jid
    folder.mkdir(parents=True)
    (folder / "job.json").write_text(json.dumps({
        "id": jid, "title": "Self-test meeting", "status": "done", "created": "2026-01-01T12:00:00+00:00",
        "finished": "2026-01-01T12:00:05+00:00", "audio_s": 4.0, "model": "elevenlabs", "model_title": "ElevenLabs"}),
        encoding="utf-8")
    said = {"start": 0.5, "end": 2.0, "speaker": "1", "text": "تمام، the self-test deadline is today"}
    (folder / "transcript.json").write_text(json.dumps({"lines": [said]}, ensure_ascii=False), encoding="utf-8")
    return jid


def check_mcp(tmp):
    """The assistants' server on a data folder with one transcription, started with the command and environment
    the connection snippets give an assistant (assistants.launch) and only the variables an assistant passes on,
    and talked to over pipes. Each run sends its messages and closes stdin: the server must answer each one with
    a line of JSON, print nothing else on stdout, and exit."""
    from . import mcp
    home = Path(tmp) / "mcp-home"
    jid = one_transcription(home)
    command, args, extra = assistants.launch(Config(home=home))
    passed = ("APPDATA", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA", "PATH", "PATHEXT", "PROCESSOR_ARCHITECTURE",
              "SYSTEMDRIVE", "SYSTEMROOT", "TEMP", "USERNAME", "USERPROFILE") if os.name == "nt" else \
        ("HOME", "LOGNAME", "PATH", "SHELL", "TERM", "USER")  # what the MCP SDK's stdio client passes on
    env = {**{k: os.environ[k] for k in passed if k in os.environ}, **extra}
    client = {"name": "sedjem-self-test", "version": __version__}
    meta = {"_meta": {mcp.VERSION_KEY: "2026-07-28", mcp.CAPABILITIES_KEY: {}, mcp.CLIENT_KEY: client}}
    runs = {"modern": [{"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": meta},
                       {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                        "params": {**meta, "name": "search", "arguments": {"query": "deadline"}}}],
            "legacy": [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client}},
                       {"jsonrpc": "2.0", "method": "notifications/initialized"},
                       {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]}
    out: dict = {"command": [command, *args]}
    for era, messages in runs.items():
        r = subprocess.run([command, *args], input=b"".join(json.dumps(m).encode() + b"\n" for m in messages),  # type: ignore[attr-defined]  # messages is a list
                           capture_output=True, env=env, cwd=tmp, timeout=180,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)  # type: ignore[attr-defined]  # Windows only
        try:
            answers = [json.loads(line) for line in r.stdout.decode("utf-8").splitlines()]
        except ValueError:
            return {**out, "ok": False, "error": f"{era}: stdout has more than JSON",
                    "stdout": r.stdout[-1500:].decode("utf-8", "replace")}
        results = [a.get("result") or {} for a in answers]
        whole = r.returncode == 0 and len(answers) == 2
        if era == "modern":
            versions = results[0].get("supportedVersions") or [] if results else []
            found = "self-test deadline" in ((results[1].get("content") or [{}])[0].get("text", "") if whole else "")
            out[era] = {"answers": len(answers), "exit": r.returncode, "versions": versions, "found": found,
                        "ok": whole and "2026-07-28" in versions and results[0].get("resultType") == "complete"
                        and not results[1].get("isError") and found}
        else:
            tools = [t.get("name") for t in results[1].get("tools", [])] if whole else []
            out[era] = {"answers": len(answers), "exit": r.returncode, "tools": tools,
                        "ok": whole and results[0].get("protocolVersion") == "2025-06-18"
                        and tools == [t["name"] for t in mcp.listed_tools(Config(home=home).settings())]}  # (saving off)
        if not out[era]["ok"]:
            out[era]["stderr"] = r.stderr.decode("utf-8", "replace")[-1500:]
    logged = assistants.read_log(Config(home=home))
    out["logged"] = bool(logged) and logged[0]["action"] == "search" and logged[0]["ids"] == [jid]
    out["ok"] = out["modern"]["ok"] and out["legacy"]["ok"] and out["logged"]
    return out


def check_mcp_http(tmp):
    """Assistants over HTTP on a data folder with one transcription: the listener that the app starts, with a port
    of its own instead of the real one, and a search in each version of the protocol, sent as an assistant does."""
    from . import mcp
    from .jobs import Store
    from .mcp_http import Endpoint
    home = Path(tmp) / "mcp-http-home"
    jid = one_transcription(home)
    (home / "app_data" / "config.toml").write_text("[assistants]\nhttp_port = 0\n", encoding="utf-8")
    cfg = Config(home=home)
    cfg.save_settings(mcp_http=True)
    endpoint = Endpoint(cfg, Store(cfg.storage))
    client = {"name": "sedjem-self-test", "version": __version__}
    search = {"name": "search", "arguments": {"query": "deadline"}}

    def post(method, params, headers=None, token=True):
        """(status, answer, headers) of one message."""
        data = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        auth = {"Authorization": f"Bearer {endpoint.token()}"} if token else {}
        request = urllib.request.Request(endpoint.view()["url"], data=data, headers={
            "Content-Type": "application/json", "Accept": "application/json, text/event-stream", **auth, **(headers or {})})
        try:
            with LOCAL.open(request, timeout=60) as r:
                return r.status, json.loads(r.read()), r.headers
        except urllib.error.HTTPError as e:
            return e.code, {}, e.headers

    def found(answer):
        result = answer.get("result") or {}
        return "self-test deadline" in (result.get("content") or [{}])[0].get("text", "")

    try:
        endpoint.start()
        out = {**endpoint.view()}
        if not out["listening"]:
            return {**out, "ok": False}
        meta = {mcp.VERSION_KEY: "2026-07-28", mcp.CAPABILITIES_KEY: {}, mcp.CLIENT_KEY: client}
        out["modern"] = found(post("tools/call", {**search, "_meta": meta}, {
            "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/call", "Mcp-Name": "search"})[1])
        _, hello, headers = post("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client})
        agreed = (hello.get("result") or {}).get("protocolVersion") == "2025-06-18"
        session = {"Mcp-Session-Id": headers.get("Mcp-Session-Id") or "", "MCP-Protocol-Version": "2025-06-18"}
        out["legacy"] = agreed and found(post("tools/call", search, session)[1])
        out["without_token"] = post("ping", {}, token=False)[0]
        log = assistants.read_log(cfg)
        out["logged"] = [e["ids"] for e in log] == [[jid], [jid]] and log[0]["client"] == f"sedjem-self-test {__version__}"
        out["ok"] = out["modern"] and out["legacy"] and out["without_token"] == 401 and out["logged"]
        return out
    finally:
        endpoint.stop()


def check_window(url, secret):
    import webview
    from .desktop import SessionApi, native_address
    outcome: dict = {"ok": False}

    def probe(win):
        try:
            for _ in range(120):
                if win.evaluate_js("document.getElementById('noAccess') !== null"):
                    outcome["error"] = "the page wasn't let in: it says to open Sedjem from its own window"
                    break
                # S.status: the page's state, which it has only from an answer of the API
                if win.evaluate_js("document.title") == "Sedjem" and win.evaluate_js(
                        "typeof S !== 'undefined' && !!S.status && document.querySelector('#view').children.length > 0"):
                    outcome.update(ok=True, backend=getattr(webview, "renderer", None) or "")
                    break
                time.sleep(0.5)
        except Exception as e:  # noqa: BLE001
            outcome["error"] = f"{type(e).__name__}: {e}"
        finally:
            win.destroy()

    watchdog = threading.Timer(180, lambda: os._exit(3))  # never hang a build pipeline
    watchdog.daemon = True
    watchdog.start()
    try:
        webview.start(probe, webview.create_window("Sedjem self-test", native_address(url), js_api=SessionApi(secret),
                                                   width=900, height=600))
    except Exception as e:  # noqa: BLE001
        outcome["error"] = f"{type(e).__name__}: {e}"
    watchdog.cancel()
    return outcome


def check_models(tmp):
    """Download real models into an empty data folder and transcribe real speech through the app."""
    import requests
    home = Path(tmp) / "models-home"
    (home / "app_data").mkdir(parents=True)
    cfg = Config(home=home)
    downloads = Downloads(cfg)
    t0 = time.time()
    downloads.start(["whisper-medium", "voiceprints"])
    while any(downloads.busy(i) or (downloads.jobs.get(i) or {}).get("state") == "queued"
              for i in ("whisper-medium", "voiceprints")):
        if time.time() - t0 > 1800:
            return {"ok": False, "error": "downloads took over 30 minutes"}
        time.sleep(1)
    items = ("whisper-medium", "voiceprints")
    if not all(downloads.status(i)["installed"] for i in items):
        return {"ok": False, "downloads": {i: downloads.jobs.get(i) for i in items}}
    download_s = round(time.time() - t0)
    sample = home / "jfk.flac"
    sample.write_bytes(requests.get(SAMPLE, timeout=60).content)
    server, app = make_server(cfg, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        job = get(base + "/api/jobs", data=json.dumps({"path": str(sample), "model": "whisper-medium",
                                                         "speakers": "auto", "language": "en"}).encode(),
                  headers={"Content-Type": "application/json"}, token=app.session.secret)
        t1, r = time.time(), None
        while time.time() - t1 < 900:
            r = get(f"{base}/api/jobs/{job['id']}", token=app.session.secret)
            if r["job"]["status"] in ("done", "failed", "cancelled"):
                break
            time.sleep(1)
        text = " ".join(x["text"] for x in r["lines"]).lower()
        return {"ok": r["job"]["status"] == "done" and "country" in text, "status": r["job"]["status"],
                "error": r["job"].get("error"), "text": text[:300], "download_s": download_s,
                "transcribe_s": round(time.time() - t1), "log": (r.get("log") or "")[-1500:]}
    finally:
        app.runner.shutdown()
        server.shutdown()
        server.server_close()


def run(window=False, report=None, models=False):
    results = {"python": sys.version.split()[0], "platform": sys.platform, "frozen": bool(getattr(sys, "frozen", False))}
    icons = []  # the tray icon that --window makes: there while the window opens, as in the desktop app
    with tempfile.TemporaryDirectory(prefix="sedjem-selftest-") as tmp:
        checks = [("tray", lambda: icons.extend(check_tray(results, icon=window))),
                  ("worker", lambda: results.__setitem__("worker", check_worker(tmp))),
                  ("server", lambda: check_server_and_job(tmp, results, window)),
                  ("tray", lambda: remove_icons(results, icons)),
                  ("video", lambda: results.__setitem__("video", check_video(tmp))),
                  ("mcp", lambda: results.__setitem__("mcp", check_mcp(tmp))),
                  ("mcp_http", lambda: results.__setitem__("mcp_http", check_mcp_http(tmp)))]
        if models:
            checks.append(("models", lambda: results.__setitem__("models", check_models(tmp))))
        for name, fn in checks:
            try:
                fn()
            except Exception:  # noqa: BLE001 — every failure goes into the report
                results[name] = {"ok": False, "error": traceback.format_exc()[-3000:]}
    ok = all(v.get("ok") for k, v in results.items() if isinstance(v, dict))
    results["ok"] = ok
    text = json.dumps(results, ensure_ascii=False, indent=1)
    if report:
        Path(report).write_text(text, encoding="utf-8")
    if sys.stdout:
        print(text)
    return 0 if ok else 1
