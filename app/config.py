"""Settings: app/config.toml, optional overrides in <storage>/config.toml, and API keys.

Two base folders:
  ROOT  where the code and bundled files are (the project folder, or the unpacked desktop build)
  home  where data and models go: the project folder when run from source, a per-user folder in
        the desktop build (%LOCALAPPDATA%\\Sedjem on Windows, ~/.local/share/sedjem on Linux,
        ~/Library/Application Support/Sedjem on macOS); SEDJEM_HOME overrides both. The app was called
        Tafrigh before, so TAFRIGH_HOME still works and an existing Tafrigh folder is moved to the new name
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import threading
import time
import tomllib
from pathlib import Path

import sysinfo

FROZEN = bool(getattr(sys, "frozen", False))  # running from a PyInstaller build
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "app" / "config.toml"
# The speaker model used while the one chosen isn't downloaded, and the download its file has always had
FALLBACK_SPEAKER_MODEL = "titanet-small"
SPEAKER_DOWNLOADS = {FALLBACK_SPEAKER_MODEL: "voiceprints"}


def home_dir():
    for var in ("SEDJEM_HOME", "TAFRIGH_HOME"):
        if os.environ.get(var):
            return Path(os.environ[var]).expanduser()
    if not FROZEN:
        return ROOT
    if sys.platform == "win32":
        base, name, old = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"), "Sedjem", "Tafrigh"
    elif sys.platform == "darwin":
        base, name, old = Path.home() / "Library" / "Application Support", "Sedjem", "Tafrigh"
    else:
        base, name, old = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"), "sedjem", "tafrigh"
    if not (base / name).exists() and (base / old).is_dir():
        try:
            (base / old).rename(base / name)
        except OSError:
            return base / old  # in use or not allowed: keep using the old folder
    return base / name


def arch():
    """The processor family, as the config's download lists name it: "x86_64" or "arm64"."""
    machine = platform.machine().lower()
    return {"amd64": "x86_64", "x64": "x86_64", "aarch64": "arm64", "armv8": "arm64"}.get(machine, machine)


def replace_file(src, dst, tries=40):
    """os.replace, retried: on Windows it fails while another thread or process has dst open."""
    for i in range(tries):
        try:
            return os.replace(src, dst)
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.05)


def merge(base, extra):
    """Overlay extra on base: tables merge key by key, [[models]] merge by id."""
    out = dict(base)
    for key, value in extra.items():
        if key == "models":
            models = {m["id"]: dict(m) for m in base.get("models", [])}
            for m in value:
                models[m["id"]] = {**models.get(m["id"], {}), **m}
            out["models"] = list(models.values())
        elif isinstance(value, dict) and isinstance(base.get(key), dict):
            out[key] = {**base[key], **value}
        else:
            out[key] = value
    return out


def is_path(name):
    """A model given as a folder (models/..., ./x, C:\\x) rather than a faster-whisper name."""
    return "/" in name or "\\" in name or name.startswith(".") or Path(name).is_absolute()


class Config:
    def __init__(self, path=None, storage=None, home=None):
        self.file = Path(path or DEFAULT_CONFIG)  # the settings file; <storage>/config.toml overrides it
        data = tomllib.loads(self.file.read_text(encoding="utf-8"))
        self.home = Path(home) if home else home_dir()
        self.storage = Path(storage) if storage else self.path(data["storage"]["dir"])
        override, own = self.storage / "config.toml", {}
        if override.exists():
            own = tomllib.loads(override.read_text(encoding="utf-8"))
            data = merge(data, own)
        self.data = data
        self.server = data["server"]
        self.defaults = data["defaults"]
        self.local = data["local"]
        self.own_threads = own.get("local", {}).get("threads")  # a number the user chose, as one saved in Settings
        self.keep_original = data["storage"].get("keep_original", False)
        self.max_upload = int(data["storage"].get("max_upload_gb", 4) * 1024 ** 3)
        self.courses = self.path(data["storage"].get("courses", "courses"))  # transcripts of YouTube links (app/courses.py)
        self.models = {m["id"]: m for m in data["models"] if not m.get("disabled")}
        # Models added from Hugging Face in the app (app/hub.py); they never replace a model of the config.
        self.added_models_path = self.storage / "models.json"
        for m in _read_json(self.added_models_path).get("models", []):
            if isinstance(m, dict) and m.get("hub") and m.get("kind") == "local" and str(m.get("id")).startswith("hf-") \
                    and all(m["id"] != x["id"] for x in data["models"]):
                self.models[m["id"]] = m
        self.secrets_path = self.storage / "secrets.json"
        self.secrets_lock = threading.Lock()  # save_key reads the file and writes it whole: one at a time
        self.settings_path = self.storage / "settings.json"

    def path(self, value):
        """A path from the config: absolute, or relative to the data folder (home)."""
        return Path(value) if Path(value).is_absolute() else self.home / value

    def python(self):
        """The interpreter for local model runs: [local] python if set, else the one running the app."""
        return str(self.path(self.local["python"])) if self.local.get("python") else sys.executable

    # API keys: environment first, then the ones saved from the app.
    def secrets(self):
        return _read_json(self.secrets_path)

    # Settings changed in the app (Settings → Speed) are saved to <storage>/settings.json and win over
    # the same keys in [local].
    SETTINGS = {"performance_while_running": False, "device": "auto", "threads": sysinfo.MODEL_THREADS,
                "speaker_model": FALLBACK_SPEAKER_MODEL,  # Settings → Models: an id of [[local.speaker_models]]
                "default_model": None,  # Settings → Models: the model a new transcription starts with (None: [defaults])
                "mcp_courses": True, "mcp_recordings": True, "mcp_hidden": [],  # assistants (app/assistants.py)
                "mcp_write": False,  # assistants may save new versions of transcripts (off until the user turns it on)
                # assistants may start transcriptions from links, from files in mcp_folders, and with a hosted model
                # (each off until the user turns it on)
                "mcp_links": False, "mcp_files": False, "mcp_folders": [], "mcp_hosted": False,
                "mcp_http": False,  # assistants may connect over HTTP (app/mcp_http.py): off until the user turns it on
                # updates (app/updates.py): check by itself (None: not asked yet), the channel, a version or
                # commit the user skipped
                "update_check": None, "update_channel": "stable", "update_skip": None,
                # anonymous usage counts (app/usage.py): on by default, but None (nothing counted or sent) until the
                # first-start dialog has said so
                "usage_counts": None,
                "remote_serve": False,  # Run jobs for other computers (app/remote.py): off until the user turns it on
                # the desktop app in the tray (app/background.py): start when the user signs in (app/startup.py keeps
                # the start-up entry), notifications when a transcription ends while the window is hidden, and
                # whether closing the window keeps Sedjem running; tray_notice_shown: the notice of the first close
                # has been shown (no row in Settings)
                "start_at_sign_in": False, "notifications": True, "close_to_tray": True, "tray_notice_shown": False}

    def saved_settings(self):
        return _read_json(self.settings_path)

    def setting(self, key):
        if key == "threads":  # the number really used, which fits the computer
            return sysinfo.threads_to_use(self.saved_settings().get(key, self.own_threads), self.local.get(key))
        return self.saved_settings().get(key, self.local.get(key, self.SETTINGS[key]))

    def settings(self):
        return {key: self.setting(key) for key in self.SETTINGS}

    def default_model(self):
        """The id of the model a new transcription starts with: the one pinned in Settings → Models, while it is still
        one of the models, else [defaults] model."""
        pinned = self.setting("default_model")
        return pinned if isinstance(pinned, str) and pinned in self.models else self.defaults["model"]

    def save_settings(self, **values):
        """Check and save settings from the app; returns them all. Raises ValueError on a bad value."""
        for key, value in values.items():
            if key == "performance_while_running" and isinstance(value, bool):
                continue
            if key == "device" and value in ("auto", "cpu"):
                continue
            if key == "threads" and isinstance(value, int) and not isinstance(value, bool) \
                    and 1 <= value <= sysinfo.cpu_threads():
                continue
            if key in ("mcp_courses", "mcp_recordings", "mcp_write", "mcp_links", "mcp_files", "mcp_hosted",
                       "mcp_http") and isinstance(value, bool):
                continue
            if key == "mcp_folders":
                from .assistants import folders_to_save  # (it imports this module)
                values[key] = folders_to_save(value)  # ~ saved as the home folder; a clear message for a bad path
                continue
            if key == "speaker_model" and isinstance(value, str) and value in self.speaker_models():
                continue
            if key == "default_model" and (value is None or (isinstance(value, str) and value in self.models)):
                continue
            if key == "mcp_hidden":
                from .assistants import check_hidden  # (it imports this module)
                if check_hidden(value):
                    continue
            if key in ("update_check", "usage_counts") and (value is None or isinstance(value, bool)):
                continue
            if key in ("remote_serve", "start_at_sign_in", "notifications", "close_to_tray", "tray_notice_shown") \
                    and isinstance(value, bool):
                continue
            if key == "update_channel" and value in ("stable", "latest"):
                continue
            if key == "update_skip":
                from .updates import check_skip  # (it imports this module)
                if check_skip(value):
                    continue
            raise ValueError(f"bad value for {key}: {value!r}")
        saved = {**self.saved_settings(), **values}
        from .session import write_private  # (it imports this module)
        write_private(self.settings_path, json.dumps(saved, indent=1))  # as the keys: it has the switches
        return self.settings()

    def apply_installer_choice(self, path=None):
        """The usage counts' box on the Windows installer's Privacy page (desktop/installer.iss), which leaves
        installer.json beside Sedjem.exe: {"usage_counts": the box, "changed": whether it was changed from how the page
        showed it}. Saved into this data folder, whichever it is, when it was changed or when nothing was chosen yet
        (the page counts as the first-start notice), so that a box left ticked never turns back on counts that were
        turned off. The file is deleted first, so it is applied once. In an installation for all users it can't be
        deleted from Program Files: then it only turns the counts off, for each user who hasn't chosen yet. Returns the
        value saved, or None; never raises."""
        path = path or installer_choice()
        if path is None or not path.is_file():
            return None
        choice = _read_json(path)
        try:
            path.unlink()
            once = True
        except OSError:
            once = False
        value, unset = choice.get("usage_counts"), self.setting("usage_counts") is None
        take = (choice.get("changed") is True or unset) if once else (value is False and unset)
        if not isinstance(value, bool) or not take:
            return None
        try:
            self.save_settings(usage_counts=value)
        except OSError:
            return None
        return value

    def api_key(self, model):
        env = os.environ.get(model.get("key_env", ""), "").strip()
        return env or self.secrets().get(model["id"], "").strip()

    def key_source(self, model):
        if os.environ.get(model.get("key_env", ""), "").strip():
            return "environment"
        return "app" if self.secrets().get(model["id"], "").strip() else None

    def region(self, model):
        """A hosted model's region (Azure Speech keys work only in their resource's region): the
        environment, then the one saved in Settings (next to the key), then the config."""
        env = os.environ.get(model.get("region_env", ""), "").strip()
        return (env or self.secrets().get(f"{model['id']}:region", "").strip() or model.get("region", "")).lower()

    def save_key(self, model_id, key):
        from .session import write_private  # (it imports this module)
        with self.secrets_lock:
            secrets = self.secrets()
            if key:
                secrets[model_id] = key
            else:
                secrets.pop(model_id, None)
            write_private(self.secrets_path, json.dumps(secrets))  # mode is ignored on Windows, where the folder is per-user
        # A write that was stopped leaves its temporary file, secrets.tmp in older versions, maybe with a key removed
        # since. One written in the last minute can be another Sedjem's, still being saved: that takes a few seconds
        for left in (self.secrets_path.with_suffix(".tmp"), *self.storage.glob(f"{self.secrets_path.name}.*.tmp")):
            try:
                if time.time() - left.stat().st_mtime > 60:
                    left.unlink()
            except OSError:
                pass  # none, or in use on Windows: the next save tries again

    def whisper_source(self, model):
        """What to pass as --whisper-model: the model folder if downloaded, else a faster-whisper
        name found in the Hugging Face cache (the model's `fallback`), else None."""
        for name in (model.get("whisper_model"), model.get("fallback")):
            if not name:
                continue
            if is_path(name):
                # model.bin and every file of the model's own download that goes in this folder, but a package
                # (deleted once unpacked). A download puts each file in place once it is checked, model.bin first
                # for the built-in Whisper models, so a download that stopped after it leaves model.bin without
                # the files faster-whisper also reads (#110)
                folder = self.path(name)
                own = [self.path(f["path"]) for f in model.get("files", []) if not f.get("unpack")]
                if (folder / "model.bin").exists() and all(p.exists() for p in own if p.parent == folder):
                    return str(folder)
            else:
                from huggingface_hub import try_to_load_from_cache
                if isinstance(try_to_load_from_cache(f"Systran/faster-whisper-{name}", "model.bin"), str):
                    return name
        return None

    def availability(self, model):
        """(ready, reason): whether the model can run now, and what is missing if not."""
        if model["kind"] == "hosted":
            return (True, None) if self.api_key(model) else (False, "needs an API key")
        if model["engine"] == "whisper":
            return (True, None) if self.whisper_source(model) else (False, "not downloaded")
        if model["engine"] in ("cohere", "gguf"):  # gguf: any GGUF speech model transcribe.cpp runs
            return (True, None) if self.path(model["cohere_model"]).exists() else (False, "not downloaded")
        return False, f"unknown engine {model['engine']}"

    # Speaker models (Settings → Models, [[local.speaker_models]]): the one chosen labels the speakers once it is
    # downloaded, TitaNet-small until then, and without either there are no speaker labels.
    def speaker_models(self):
        """The speaker models by id, in the config's order, each with its `files` ([] if none) and `item`, the id
        of its download."""
        out = {}
        for m in self.local.get("speaker_models", []):
            m = {**m, "files": m.get("files") or [], "item": SPEAKER_DOWNLOADS.get(m["id"], m["id"])}
            if m["id"] == FALLBACK_SPEAKER_MODEL and self.local.get("voiceprint_model"):
                m["path"] = self.local["voiceprint_model"]  # a personal config from before the choice names its file
            out[m["id"]] = m
        return out

    def speaker_model_ready(self, m):
        """Whether a speaker model is on disk: its file, or every file of its folder."""
        p = self.path(m["path"])
        if p.is_dir():
            return all(self.path(f["path"]).is_file() for f in m["files"])
        return p.is_file()

    def speaker_model_choice(self, models=None):
        """The id of the speaker model chosen in Settings (else the config's, else TitaNet-small); None without any."""
        models = self.speaker_models() if models is None else models
        for mid in (self.setting("speaker_model"), self.local.get("speaker_model"), FALLBACK_SPEAKER_MODEL):
            if isinstance(mid, str) and mid in models:
                return mid
        return next(iter(models), None)

    def speaker_model(self):
        """The speaker model in use: the one chosen if it is downloaded, else TitaNet-small if that is, else None."""
        models = self.speaker_models()
        for mid in (self.speaker_model_choice(models), FALLBACK_SPEAKER_MODEL):
            if mid in models and self.speaker_model_ready(models[mid]):
                return models[mid]
        return None

    def speakers_ready(self):
        return self.speaker_model() is not None

    def speaker_args(self, speakers):
        """The speaker step's arguments for the speakers option ("none", "auto" or a number): the number (0 estimates
        it; a model with max_speakers gets at most that many) and the path of the speaker model in use. [] when
        labels are off or no speaker model is downloaded."""
        m = None if speakers == "none" else self.speaker_model()
        if m is None:
            return []
        n = 0 if speakers == "auto" else int(speakers)
        if m.get("max_speakers"):
            n = min(n, int(m["max_speakers"]))
        return ["--speakers", str(n), "--voiceprint-model", str(self.path(m["path"]))]

    def download_items(self):
        """Everything the app can download: {id: {"title", "files": [{url, path, size, sha256}], "convert"}}
        (convert: a Transformers checkpoint turned into a faster-whisper model after the download)."""
        items = {mid: {"title": m["title"], "files": m["files"], "convert": m.get("convert")}
                 for mid, m in self.models.items() if m["kind"] == "local" and m.get("files")}
        for m in self.speaker_models().values():  # TitaNet-small's is "voiceprints", the others go by their id
            if m["files"]:
                items.setdefault(m["item"], {"title": f"{m['title']} (speaker labels)", "files": m["files"]})
        platform = "win32" if os.name == "nt" else sys.platform
        cuda = [f for f in self.local.get("cuda_files", []) if f.get("platform") == platform]
        if cuda:
            items["cuda"] = {"title": "NVIDIA GPU libraries (for Whisper)", "files": cuda}
        deno = [f for f in self.local.get("deno_files", []) if f.get("platform") == platform and f.get("arch") == arch()]
        if deno:
            items["deno"] = {"title": "Deno (for YouTube links)", "files": deno[:1]}
        return items

    def cuda_dir(self):
        """Where the NVIDIA libraries are unpacked (transcribe.py --cuda-libs)."""
        files = self.download_items().get("cuda", {}).get("files")
        return self.path(files[0]["path"]).parent if files else self.path("models/nvidia-cuda")


def installer_choice(frozen=FROZEN, executable=sys.executable):
    """Where the Windows installer leaves the choice of its Privacy page: beside Sedjem.exe. None from source."""
    return Path(executable).resolve().parent / "installer.json" if frozen else None


def _read_json(path):
    """A small JSON file as a dict ({} if missing or unreadable); retried while Windows replaces it."""
    for _ in range(20):
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (PermissionError, ValueError):  # Windows: being replaced right now
            time.sleep(0.025)
        except OSError:
            return {}
    return {}


def power_profile():
    """The current power profile (power-saver, balanced, performance), or None if unknown."""
    if not shutil.which("powerprofilesctl"):
        return None
    try:
        return subprocess.run(["powerprofilesctl", "get"], capture_output=True, text=True, timeout=5).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def set_power_profile(profile):
    try:
        return subprocess.run(["powerprofilesctl", "set", profile], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
