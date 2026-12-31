#!/usr/bin/env python3
"""Build the desktop app with PyInstaller into dist/Sedjem/ (Sedjem.exe on Windows), and on macOS also dist/Sedjem.app.

  python desktop/build.py              windowed build (no console window)
  python desktop/build.py --console    with a console, to see errors while debugging

Build on the system you build for (Windows builds on Windows): PyInstaller does not cross-compile.
The models are not bundled; the app downloads them (Settings → Models). Needs the
packages in .github/locks/source.txt (docs/10-desktop.md, Build it). The Windows installer is made from the
result with Inno Setup: iscc desktop/installer.iss, and the disk image for macOS with python desktop/dmg.py

Every build carries a stamp, app/_build.json, so that the app knows what it is running (for updates):
  {"version": "0.2.1-preview.20261021", "commit": "<sha>", "date": "<commit date>",
   "channel": "stable" or "preview", "built": "<build time>"}
The version and the channel come from SEDJEM_VERSION and SEDJEM_CHANNEL when they are set (the Desktop
build workflow sets both), otherwise from app/__init__.py, and the channel from the version. The commit
and its date come from git; the times are in UTC. The file is written for the build and removed again,
so a copy run from source never has one.

Every build also gets THIRD-PARTY-NOTICES beside Sedjem's LICENSE: the licences of all it bundles, made by
notices.py from what PyInstaller put in. A build with something in it that has no licence entry fails.

A build with a package that only the tests need fails too. PyInstaller follows every import it can, also the ones
that a library makes only when the other package is there, so build in an environment without
requirements-dev.txt's packages.

On Linux, the libraries in the build lose their debug symbols, which many packages leave in: about a quarter of the
app. libctranslate2 stays as its package has it (UNCHANGED). A build with a library that Linux wouldn't load
afterwards fails.

On Windows, Sedjem.exe also gets a version resource (PyInstaller's --version-file, written to build/), which
Windows shows in the file's properties: Sedjem as the product and the description, the author as the company, the
copyright, Sedjem.exe as the original file name, the version in full as the product version
(0.3.1-preview.20261030), and as the four numbers an .exe holds (0.3.1.0).

On macOS, Sedjem.app gets what PyInstaller's options can't say (finish_app): the version, the oldest macOS it runs on,
the copyright and THIRD-PARTY-NOTICES. Any change breaks the app's signature, and a Mac with Apple silicon starts no
app without one, so it is signed again: ad hoc, which names no author (docs/10-desktop.md, The disk image for macOS).
"""
import argparse
import importlib.metadata
import json
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAMP = ROOT / "app" / "_build.json"  # bundled into app/, beside config.toml; git-ignored
LOCKS = ROOT / ".github" / "locks"
# a release, or a nightly preview of the next patch: 0.2.1-preview.20261021, then .2, .3 the same day
VERSION = re.compile(r"\d+\.\d+\.\d+(?:-preview\.\d{8}(?:\.[1-9]\d*)?)?")
AUTHOR = "Mohammed El-sayed Ahmed"
# a package, and its file with Intel's MKL and NVIDIA's CUDA runtime inside: their licences let it be passed on only as
# it is (desktop/licences/mkl and cuda)
UNCHANGED = ("ctranslate2", "ctranslate2.libs/libctranslate2-*")
BUNDLE_ID = "app.sedjem.Sedjem"  # macOS keeps permissions and settings by this name, so it never changes
OLDEST_MACOS = "14.0"  # what PyAV's and onnxruntime's libraries for Apple silicon are built for


def utc(moment):
    """A time as GitHub's API writes it: 2026-10-21T02:41:07Z."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(*args):
    """What a git command prints in the project folder, or None without git or a checkout."""
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


def app_version():
    text = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.M).group(1)


def stamp(env=None, now=None):
    """The build's stamp (see the top of this file). ValueError if SEDJEM_VERSION or SEDJEM_CHANNEL is wrong."""
    env = os.environ if env is None else env
    version = env.get("SEDJEM_VERSION") or app_version()
    if not VERSION.fullmatch(version):
        raise ValueError(f"version {version!r} is neither X.Y.Z nor X.Y.Z-preview.YYYYMMDD[.N]")
    channel = "preview" if "-preview." in version else "stable"
    if env.get("SEDJEM_CHANNEL") and env["SEDJEM_CHANNEL"] != channel:
        raise ValueError(f"SEDJEM_CHANNEL is {env['SEDJEM_CHANNEL']!r}, but version {version} is a {channel} version")
    commit = git("rev-parse", "HEAD")
    seconds = git("show", "-s", "--format=%ct", "HEAD") if commit else None
    return {"version": version, "commit": commit,
            "date": utc(datetime.fromtimestamp(int(seconds), timezone.utc)) if seconds else None,
            "channel": channel, "built": utc(now or datetime.now(timezone.utc))}


def version_numbers(version):
    """The four numbers of an .exe's version, each at most 65535: 0.3.1-preview.20261030 is (0, 3, 1, 0), as a
    preview's date doesn't fit. ValueError for a version that doesn't start with X.Y.Z or has a part too large."""
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", version)
    if not m:
        raise ValueError(f"version {version!r} doesn't start with X.Y.Z")
    numbers = (*(int(n) for n in m.groups()), 0)
    if max(numbers) > 0xFFFF:
        raise ValueError(f"version {version!r} has a part over 65535, which an .exe's version can't hold")
    return numbers


def version_resource(version):
    """Sedjem.exe's version resource (see the top), as the text PyInstaller's --version-file evaluates."""
    numbers = version_numbers(version)
    strings = {"CompanyName": AUTHOR, "FileDescription": "Sedjem", "FileVersion": ".".join(map(str, numbers)),
               "InternalName": "Sedjem", "LegalCopyright": f"Copyright (C) 2026 {AUTHOR}",
               "OriginalFilename": "Sedjem.exe", "ProductName": "Sedjem", "ProductVersion": version}
    table = ",\n".join(f"      StringStruct({key!r}, {value!r})" for key, value in strings.items())
    return ("# UTF-8\n"
            "# Sedjem.exe's version resource, written by desktop/build.py for one build\n"
            "VSVersionInfo(\n"
            f"  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f, flags=0x0, OS=0x40004,\n"
            "                    fileType=0x1, subtype=0x0, date=(0, 0)),\n"
            "  kids=[\n"
            f"    StringFileInfo([StringTable('040904B0', [\n{table}])]),\n"  # US English, Unicode
            "    VarFileInfo([VarStruct('Translation', [0x0409, 1200])]),\n"
            "  ])\n")


def tray_options(platform, sep=os.pathsep):
    """What the tray needs in the build (app/background.py): its modules, two of which are imported only on their
    own system; on Windows the icon's file, desktop/sedjem.ico, which the .exe's own icon doesn't give to
    NotifyIcon; on Linux jeepney, which is imported only when the tray starts. The Linux icon is
    app/static/icon-512.png, which every build has with the interface."""
    opts = ["--hidden-import", "app.background", "--hidden-import", "app.startup",
            "--hidden-import", "app.tray_linux", "--hidden-import", "app.tray_windows"]
    if platform == "win32":
        opts += ["--add-data", f"{ROOT / 'desktop' / 'sedjem.ico'}{sep}desktop"]
    elif platform.startswith("linux"):
        opts += ["--hidden-import", "jeepney.io.blocking"]
    return opts


def finish_app(app, notices_file, version):
    """dist/Sedjem.app as it is given out (see the top): its Info.plist and the notices, and then a new signature. The
    notices go where PyInstaller puts data files, Contents/Resources, with a link in Contents/Frameworks, where the app
    looks for them."""
    plist = app / "Contents" / "Info.plist"
    info = plistlib.loads(plist.read_bytes())
    info.update(CFBundleShortVersionString=version, CFBundleVersion=".".join(map(str, version_numbers(version)[:3])),
                LSMinimumSystemVersion=OLDEST_MACOS, NSHumanReadableCopyright=f"Copyright (C) 2026 {AUTHOR}")
    plist.write_bytes(plistlib.dumps(info))
    shutil.copyfile(notices_file, app / "Contents" / "Resources" / notices_file.name)
    link = app / "Contents" / "Frameworks" / notices_file.name
    link.unlink(missing_ok=True)
    link.symlink_to(Path("..", "Resources", notices_file.name))
    # the libraries inside have PyInstaller's ad hoc signatures already; this one is for the app around them
    subprocess.run(["codesign", "--force", "--sign", "-", str(app)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=True)


def tests_only(locks=LOCKS):
    """The packages that only the tests need: in their lock, ci.txt, and not in the app's own, source.txt."""
    tests, own = (set(re.findall(r"^([\w.-]+)(?:==| @ )", (locks / name).read_text(encoding="utf-8"), re.M))
                  for name in ("ci.txt", "source.txt"))
    return tests - own


def put_back(internal):
    """The library that may only be passed on unchanged, copied again from its package over the one that strip changed."""
    package, pattern = UNCHANGED
    site = Path(str(importlib.metadata.distribution(package).locate_file("")))
    found = [path.relative_to(site) for path in site.glob(pattern)]
    if not found or not all((internal / path).is_file() for path in found):
        sys.exit(f"desktop/build.py: {pattern} isn't both in the package {package} and in the build, so it can't stay as "
                 "it came (UNCHANGED)")
    for path in found:
        shutil.copyfile(site / path, internal / path)


def misaligned(folder):
    """The ELF files under a folder that Linux refuses to load, as a segment's place in the file and its address don't
    fit the same place in a page of memory (4096 bytes), whatever alignment the segment names. strip can leave a
    library so when patchelf changed it before, as it did in most packages, and the self-test wouldn't show it for a
    library that only some processors or graphics cards need."""
    found = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()):
        with path.open("rb") as f:
            head = f.read(64)
            if head[:6] != b"\x7fELF\x02\x01":  # 64-bit and little-endian, as all of them are
                continue
            size, count = struct.unpack_from("<HH", head, 54)
            f.seek(struct.unpack_from("<Q", head, 32)[0])
            table = f.read(size * count)
        for start in range(0, size * count, size or 1):  # an object file has no table, and a size of 0
            kind, _, offset, address = struct.unpack_from("<IIQQ", table, start)
            if kind == 1 and (offset - address) % 4096:  # 1: a segment to load
                found.append(path.relative_to(folder).as_posix())
                break
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--console", action="store_true", help="keep a console window (debugging)")
    args = ap.parse_args()
    try:
        info = stamp()
        resource = version_resource(info["version"])
    except ValueError as e:
        sys.exit(f"desktop/build.py: {e}")
    import PyInstaller.__main__  # here, so that the tests can read the stamp without PyInstaller

    import notices  # the module beside this file
    sep = os.pathsep
    opts = [
        str(ROOT / "desktop" / "sedjem.py"), "--name", "Sedjem", "--noconfirm", "--clean", "--onedir",
        "--console" if args.console else "--windowed",
        "--distpath", str(ROOT / "dist"), "--workpath", str(ROOT / "build"), "--specpath", str(ROOT / "build"),
        "--paths", str(ROOT),
        # the interface and the default settings, read at run time
        "--add-data", f"{ROOT / 'app' / 'static'}{sep}app/static",
        "--add-data", f"{ROOT / 'app' / 'config.toml'}{sep}app",
        "--add-data", f"{ROOT / 'app' / 'catalog.toml'}{sep}app",  # the recommended models
        "--add-data", f"{STAMP}{sep}app",  # what this build is: version, commit, channel
        # the licence and the author credit travel with every copy
        "--add-data", f"{ROOT / 'LICENSE'}{sep}.", "--add-data", f"{ROOT / 'NOTICE'}{sep}.",
        # modules only imported inside functions or by the worker process
        "--hidden-import", "transcribe", "--hidden-import", "speakers", "--hidden-import", "sysinfo",
        "--hidden-import", "style_hint",  # Whisper's style hint: the app and the worker both read it
        "--hidden-import", "recordings",  # opens every recording, for the app and for the worker
        "--hidden-import", "nemotron", "--hidden-import", "threadpoolctl",
        "--hidden-import", "app.worker", "--hidden-import", "app.desktop", "--hidden-import", "app.selftest",
        "--hidden-import", "app.mcp",  # Sedjem --mcp, the assistants' server
        "--hidden-import", "cryptography.x509",  # the serving side's certificate (app/remote.py), made on first use
        # packages with native libraries or data files loaded at run time
        "--collect-all", "faster_whisper", "--collect-all", "ctranslate2", "--collect-all", "sherpa_onnx",
        "--collect-all", "transcribe_cpp", "--collect-all", "transcribe_cpp_native", "--collect-all", "av",
        "--collect-all", "webview",
        # YouTube and Google Drive links: yt-dlp (its own PyInstaller hook adds its modules) and the challenge
        # scripts it runs for YouTube
        "--hidden-import", "yt_dlp", "--collect-data", "yt_dlp_ejs",
        # not used; keeps the build smaller
        "--exclude-module", "tkinter", "--exclude-module", "matplotlib", "--exclude-module", "IPython",
        "--exclude-module", "pytest", "--exclude-module", "mypy", "--exclude-module", "hf_xet",
        # Python's own, for a prompt (with GNU Readline) and for dbm files: the app has neither
        "--exclude-module", "readline", "--exclude-module", "_gdbm", "--exclude-module", "_dbm",
        # pywebview's hook for PyInstaller, which --collect-all takes too, and which brings PyInstaller's own modules
        "--exclude-module", "webview.__pyinstaller", "--exclude-module", "PyInstaller",
    ]
    opts += tray_options(sys.platform, sep)
    if sys.platform.startswith("linux"):
        opts += ["--strip"]  # no debug symbols (see the top); PyInstaller advises against it on Windows
    icon = ROOT / "desktop" / "sedjem.ico"
    if sys.platform == "win32" and icon.exists():
        opts += ["--icon", str(icon)]
    if sys.platform == "darwin":
        opts += ["--icon", str(ROOT / "desktop" / "sedjem.icns"), "--osx-bundle-identifier", BUNDLE_ID]
    if sys.platform == "win32":  # the version resource (see the top), kept in build/ with PyInstaller's other files
        resource_file = ROOT / "build" / "version-info.txt"
        resource_file.parent.mkdir(parents=True, exist_ok=True)
        resource_file.write_text(resource, encoding="utf-8")
        opts += ["--version-file", str(resource_file)]
    STAMP.write_text(json.dumps(info, indent=1) + "\n", encoding="utf-8")
    try:
        PyInstaller.__main__.run(opts)
    finally:
        STAMP.unlink(missing_ok=True)  # only builds have a stamp; from source the app reads .git
    bundled = ROOT / "dist" / "Sedjem" / "_internal" / "app" / STAMP.name
    try:
        ok = json.loads(bundled.read_text(encoding="utf-8")) == info
    except (OSError, ValueError):
        ok = False
    if not ok:
        sys.exit(f"desktop/build.py: the build has no stamp, or another one, at {bundled}")
    work = ROOT / "build" / "Sedjem"
    unwanted = sorted(notices.bundled(work) & tests_only())
    if unwanted:
        sys.exit(f"desktop/build.py: the build has packages that only the tests need: {', '.join(unwanted)}. Build in "
                 "an environment with the packages of .github/locks/source.txt alone (docs/10-desktop.md, Build it)")
    if "--strip" in opts:
        put_back(ROOT / "dist" / "Sedjem" / "_internal")
    broken = misaligned(ROOT / "dist" / "Sedjem")
    if broken:
        sys.exit(f"desktop/build.py: Linux can't load these files after strip: {', '.join(broken)}")
    listed, projects = notices.write(work, ROOT / "dist" / "Sedjem" / "_internal", ROOT)
    exe = ROOT / "dist" / "Sedjem" / ("Sedjem.exe" if sys.platform == "win32" else "Sedjem")
    if sys.platform == "darwin":
        bundle = ROOT / "dist" / "Sedjem.app"
        finish_app(bundle, listed, info["version"])
        exe = bundle / "Contents" / "MacOS" / "Sedjem"
    print(f"\nbuilt {exe}: Sedjem {info['version']} ({info['channel']}), commit {info['commit'] or 'unknown'}")
    print(f"with the licences of the {projects} other projects in it, in {listed}")
    print(f"check it with: {exe} --self-test --report selftest.json")


if __name__ == "__main__":
    main()
