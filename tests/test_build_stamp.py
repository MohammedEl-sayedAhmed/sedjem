"""Tests for the build stamp (desktop/build.py): what a desktop build says about itself in app/_build.json,
which the app reads for updates. The version and channel come from SEDJEM_VERSION and SEDJEM_CHANNEL or from
app/__init__.py, the commit and its date from git; a wrong version or a channel that contradicts the version
stops the build. The stamp is bundled, removed from the source tree afterwards, and never committed.
Also what the build leaves out, and that a package only the tests need stops it, and so does a library that Linux
can't load.
PyInstaller is not run: its entry point is replaced.
Run: .venv/bin/python -m unittest discover -s tests -v
"""
import importlib.util
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("sedjem_build", ROOT / "desktop" / "build.py")
assert spec and spec.loader
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
sys.path.insert(0, str(ROOT))
import app  # noqa: E402

NOW = datetime(2026, 10, 21, 2, 41, 7, tzinfo=timezone.utc)
SHA = "6eb9596ce96112f41903618d0e5197d7e087a3a6"


def fake_git(*args):
    return {("rev-parse", "HEAD"): SHA, ("show", "-s", "--format=%ct", "HEAD"): "1792440160"}.get(args)


class Stamp(unittest.TestCase):
    def test_by_default_the_app_version_the_commit_and_stable(self):
        with mock.patch.object(build, "git", fake_git):
            info = build.stamp({}, NOW)
        self.assertEqual(info, {"version": app.__version__, "commit": SHA, "date": "2026-10-19T20:02:40Z",
                                "channel": "stable", "built": "2026-10-21T02:41:07Z"})

    def test_the_workflow_names_a_preview(self):
        env = {"SEDJEM_VERSION": "0.2.1-preview.20261021", "SEDJEM_CHANNEL": "preview"}
        with mock.patch.object(build, "git", fake_git):
            info = build.stamp(env, NOW)
        self.assertEqual((info["version"], info["channel"], info["commit"]), ("0.2.1-preview.20261021", "preview", SHA))
        with mock.patch.object(build, "git", fake_git):
            self.assertEqual(build.stamp({"SEDJEM_VERSION": "0.2.1-preview.20261021.2"}, NOW)["channel"], "preview",
                             "without SEDJEM_CHANNEL, the version decides")
            self.assertEqual(build.stamp({"SEDJEM_VERSION": "0.3.0", "SEDJEM_CHANNEL": "stable"}, NOW)["channel"], "stable")

    def test_a_wrong_version_or_channel_stops_the_build(self):
        for env in ({"SEDJEM_VERSION": "0.3.0-beta"}, {"SEDJEM_VERSION": "v0.3.0"},
                    {"SEDJEM_VERSION": "0.3.0-preview.2026102"}, {"SEDJEM_VERSION": "0.3.0-preview.20261021.0"},
                    {"SEDJEM_VERSION": "0.3.0", "SEDJEM_CHANNEL": "preview"},
                    {"SEDJEM_VERSION": "0.3.1-preview.20261021", "SEDJEM_CHANNEL": "stable"},
                    {"SEDJEM_CHANNEL": "nightly"}):
            with self.subTest(env=env), mock.patch.object(build, "git", fake_git):
                with self.assertRaises(ValueError):
                    build.stamp(env, NOW)

    def test_without_git_the_commit_is_unknown(self):
        with mock.patch.object(build, "git", lambda *args: None):
            info = build.stamp({}, NOW)
        self.assertIsNone(info["commit"])
        self.assertIsNone(info["date"])

    def test_the_real_checkout(self):
        try:
            head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=30)
        except OSError:
            self.skipTest("no git")
        if head.returncode != 0:
            self.skipTest("not a git checkout")
        info = build.stamp({})
        self.assertEqual(info["commit"], head.stdout.strip())
        self.assertRegex(info["commit"], r"^[0-9a-f]{40}$")
        for key in ("date", "built"):
            self.assertRegex(info[key], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class Bundle(unittest.TestCase):
    def test_the_stamp_is_bundled_and_then_removed(self):
        seen = {}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            stamp_file = root / "app" / "_build.json"
            stamp_file.parent.mkdir()

            def run(opts):  # PyInstaller: copies the stamp where a build has it
                seen["opts"] = opts
                seen["stamp"] = json.loads(stamp_file.read_text(encoding="utf-8"))
                bundled = root / "dist" / "Sedjem" / "_internal" / "app"
                bundled.mkdir(parents=True)
                (bundled / "_build.json").write_text(stamp_file.read_text(encoding="utf-8"), encoding="utf-8")

            pyinstaller = types.ModuleType("PyInstaller")
            pyinstaller.__main__ = types.SimpleNamespace(run=run)
            notices = types.ModuleType("notices")  # desktop/notices.py, with its own tests in test_notices.py
            notices.write = mock.Mock(return_value=(root / "THIRD-PARTY-NOTICES", 3))
            notices.bundled = mock.Mock(return_value={"numpy", "pyinstaller"})
            with mock.patch.object(build, "ROOT", root), mock.patch.object(build, "STAMP", stamp_file), \
                    mock.patch.object(build, "git", fake_git), mock.patch.object(sys, "argv", ["build.py"]), \
                    mock.patch.dict(sys.modules, {"PyInstaller": pyinstaller, "PyInstaller.__main__": pyinstaller.__main__,
                                                  "notices": notices}), \
                    mock.patch.dict(build.os.environ, {"SEDJEM_VERSION": "0.2.1-preview.20261021", "SEDJEM_CHANNEL": "preview"}), \
                    mock.patch.object(build, "put_back") as put_back, mock.patch.object(build, "finish_app"), \
                    mock.patch("builtins.print"):
                build.main()
                self.assertFalse(stamp_file.exists(), "a source checkout never keeps a stamp")
                self.assertEqual(put_back.mock_calls, [mock.call(root / "dist" / "Sedjem" / "_internal")]
                                 if sys.platform.startswith("linux") else [], "only strip changes a library")
                notices.write.assert_called_once_with(root / "build" / "Sedjem", root / "dist" / "Sedjem" / "_internal", root)
                # the same build, from an environment that has the test tools
                shutil.rmtree(root / "dist")
                notices.bundled.return_value = {"numpy", "pyinstaller", "mcp", "pydantic-core"}
                with self.assertRaises(SystemExit) as stop:
                    build.main()
                self.assertIn("only the tests need: mcp, pydantic-core. Build in", str(stop.exception.code))
                notices.bundled.assert_called_with(root / "build" / "Sedjem")
                # and one with a library that strip broke
                shutil.rmtree(root / "dist")
                notices.bundled.return_value = {"numpy", "pyinstaller"}
                with mock.patch.object(build, "misaligned", return_value=["_internal/libggml.so"]) as check, \
                        self.assertRaises(SystemExit) as stop:
                    build.main()
                self.assertIn("can't load these files after strip: _internal/libggml.so", str(stop.exception.code))
                check.assert_called_once_with(root / "dist" / "Sedjem")
        opts = seen["opts"]
        self.assertIn(f"{stamp_file}{build.os.pathsep}app", [opts[i + 1] for i, o in enumerate(opts) if o == "--add-data"])
        # mypy, which a developer's environment may have, and NumPy imports; and Python's modules for a prompt and dbm files
        for module in ("mypy", "readline", "_gdbm", "_dbm"):
            self.assertIn(("--exclude-module", module), list(zip(opts, opts[1:])))
        self.assertEqual("--strip" in opts, sys.platform.startswith("linux"), "the debug symbols go on Linux alone")
        self.assertEqual(seen["stamp"]["version"], "0.2.1-preview.20261021")
        self.assertEqual(set(seen["stamp"]), {"version", "commit", "date", "channel", "built"})

    def test_the_packages_that_only_the_tests_need(self):
        found = build.tests_only()
        self.assertLessEqual({"mcp", "pydantic", "pydantic-core", "starlette", "uvicorn", "opentelemetry-api", "jsonschema",
                              "playwright", "coverage", "ruff", "mypy", "pywin32"}, found)
        self.assertFalse(found & {"pyyaml", "anyio", "numpy", "pyinstaller", "pywebview"}, "the app or its build needs them")
        self.assertEqual(found, {re.sub(r"[-_.]+", "-", name).lower() for name in found}, "spelled as notices.bundled() does")

    def test_the_library_that_stays_as_its_package_has_it(self):
        with tempfile.TemporaryDirectory() as d:
            site, internal = Path(d) / "site", Path(d) / "internal"
            ours, other = (Path("ctranslate2.libs", name) for name in ("libctranslate2-1a2b.so.4", "libgomp-3c4d.so.1"))
            for root, data in ((site, b"as it came"), (internal, b"stripped")):
                (root / "ctranslate2.libs").mkdir(parents=True)
                (root / ours).write_bytes(data)
                (root / other).write_bytes(data)
            package = types.SimpleNamespace(locate_file=lambda path: site / path)
            with mock.patch.object(build.importlib.metadata, "distribution", return_value=package):
                build.put_back(internal)
                self.assertEqual([(internal / path).read_bytes() for path in (ours, other)], [b"as it came", b"stripped"])
                for gone in (internal / ours, site / ours):  # another name in the build, then in a new version
                    gone.unlink()
                    with self.assertRaises(SystemExit) as stop:
                        build.put_back(internal)
                    self.assertIn("libctranslate2-* isn't both in", str(stop.exception.code))

    def test_the_libraries_that_linux_cannot_load(self):
        def elf(*segments):
            """An ELF file's header and its table of segments, each (kind, offset, address, align)."""
            head = b"\x7fELF\x02\x01" + bytes(26) + struct.pack("<QQIHHHHHH", 64, 0, 0, 64, 56 if segments else 0,
                                                               len(segments), 0, 0, 0)
            return head + b"".join(struct.pack("<IIQQQQQQ", kind, 0, offset, address, address, 0, 0, align)
                                   for kind, offset, address, align in segments)

        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "libs").mkdir()
            for name, data in {"good.so": elf((1, 0, 0, 0x1000), (1, 0x2100, 0x5100, 0x1000)),
                               "libs/bad.so": elf((1, 0, 0, 0x1000), (1, 0x2108, 0x5100, 0x1000)),
                               "libs/not-loaded.so": elf((1, 0, 0, 0x1000), (4, 0x2108, 0x5100, 0x1000)),  # a note
                               # the loader goes by pages, whatever alignment the segment names: 1 or 16 is no way
                               # around it, and one that fits a page but not its own larger alignment loads
                               "libs/bad-1.so": elf((1, 0x2108, 0x5100, 1)), "libs/bad-16.so": elf((1, 0x2110, 0x5100, 16)),
                               "libs/fits-a-page.so": elf((1, 0x2100, 0x5100, 0x4000)),
                               "libs/object.o": elf(), "text.so": b"not a library", "empty.so": b""}.items():
                (folder / name).write_bytes(data)
            self.assertEqual(build.misaligned(folder), ["libs/bad-1.so", "libs/bad-16.so", "libs/bad.so"])

    def test_a_build_without_its_stamp_fails(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "app").mkdir()
            pyinstaller = types.ModuleType("PyInstaller")
            pyinstaller.__main__ = types.SimpleNamespace(run=lambda opts: None)  # builds nothing
            with mock.patch.object(build, "ROOT", root), mock.patch.object(build, "STAMP", root / "app" / "_build.json"), \
                    mock.patch.object(build, "git", fake_git), mock.patch.object(sys, "argv", ["build.py"]), \
                    mock.patch.dict(sys.modules, {"PyInstaller": pyinstaller, "PyInstaller.__main__": pyinstaller.__main__,
                                                  "notices": types.ModuleType("notices")}), \
                    mock.patch.dict(build.os.environ, {"SEDJEM_VERSION": "0.3.0", "SEDJEM_CHANNEL": ""}):
                with self.assertRaises(SystemExit) as stop:
                    build.main()
            self.assertIn("no stamp", str(stop.exception.code))
            self.assertFalse((root / "app" / "_build.json").exists())

    def test_git_never_sees_a_stamp(self):
        self.assertEqual(build.STAMP, ROOT / "app" / "_build.json")
        self.assertIn("app/_build.json", (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())
        try:
            ignored = subprocess.run(["git", "check-ignore", "-q", "app/_build.json"], cwd=ROOT, timeout=30)
        except OSError:
            return
        if subprocess.run(["git", "rev-parse"], cwd=ROOT, capture_output=True, timeout=30).returncode == 0:
            self.assertEqual(ignored.returncode, 0, "git check-ignore app/_build.json")


if __name__ == "__main__":
    unittest.main()
