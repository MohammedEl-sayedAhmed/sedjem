"""Tests for the build on macOS: what desktop/build.py asks of PyInstaller there and adds to Sedjem.app afterwards, the
disk image that desktop/dmg.py makes of it, and how the Desktop build workflow checks and publishes the image.
PyInstaller isn't run. codesign, ditto and hdiutil are replaced, except in one test, which runs on macOS only and packs
a small app with the real ones.
Run: .venv/bin/python -m unittest discover -s tests -p "test_macos_build.py" -v
"""
import importlib.util
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import yaml
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parent.parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build = load("sedjem_build_macos", "desktop/build.py")
dmg = load("sedjem_dmg", "desktop/dmg.py")


def an_app(folder, notices=True):
    """A Sedjem.app as PyInstaller leaves it, as far as the build and the image look at it."""
    contents = Path(folder) / "Sedjem.app" / "Contents"
    for name in ("Frameworks", "MacOS", "Resources"):
        (contents / name).mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "Sedjem", "CFBundleExecutable": "Sedjem", "CFBundlePackageType": "APPL",
        "CFBundleIdentifier": build.BUNDLE_ID, "CFBundleShortVersionString": "0.0.0"}))
    (contents / "MacOS" / "Sedjem").write_text("#!/bin/sh\necho Sedjem\n", encoding="utf-8")
    (contents / "MacOS" / "Sedjem").chmod(0o755)
    if notices:
        (contents / "Resources" / "THIRD-PARTY-NOTICES").write_text("Third-party notices\n", encoding="utf-8")
    return contents.parent


@unittest.skipIf(sys.platform == "win32", "an app for macOS has symbolic links, which Windows allows only to some users")
class FinishedApp(unittest.TestCase):
    def finish(self, version):
        """finish_app on an app: (its Info.plist, its Contents folder, the commands that ran)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        app = an_app(folder.name, notices=False)
        listed = Path(folder.name) / "THIRD-PARTY-NOTICES"
        listed.write_text("The notices of this build\n", encoding="utf-8")
        ran = []

        def run(command, check):
            self.assertTrue(check, "a signature that fails stops the build")
            self.assertTrue((app / "Contents" / "Resources" / listed.name).is_file(), "signed after the last change")
            ran.append(command)
        with mock.patch.object(build.subprocess, "run", run):
            build.finish_app(app, listed, version)
        return plistlib.loads((app / "Contents" / "Info.plist").read_bytes()), app / "Contents", ran

    def test_the_version_in_full_and_as_numbers(self):
        info, _, _ = self.finish("0.3.11-preview.20261226.2")
        self.assertEqual((info["CFBundleShortVersionString"], info["CFBundleVersion"]), ("0.3.11-preview.20261226.2", "0.3.11"))
        self.assertEqual(info["LSMinimumSystemVersion"], "14.0")
        self.assertIn("Mohammed El-sayed Ahmed", info["NSHumanReadableCopyright"])
        self.assertEqual(info["CFBundleExecutable"], "Sedjem", "what PyInstaller wrote stays")

    def test_the_notices_are_where_the_app_looks(self):
        _, contents, _ = self.finish("0.3.11")
        link = contents / "Frameworks" / "THIRD-PARTY-NOTICES"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.read_text(encoding="utf-8"), "The notices of this build\n")

    def test_it_is_signed_again_and_checked(self):
        _, contents, ran = self.finish("0.3.11")
        app = str(contents.parent)
        self.assertEqual(ran, [["codesign", "--force", "--sign", "-", app],
                               ["codesign", "--verify", "--deep", "--strict", app]])


class OldestMacos(unittest.TestCase):
    def test_the_locks_are_resolved_for_the_macos_the_app_asks_for(self):
        self.assertEqual(load("sedjem_locks_macos", ".github/scripts/locks.py").OLDEST_MACOS, build.OLDEST_MACOS)


class DiskImage(unittest.TestCase):
    def test_the_name_has_the_version_and_the_processor(self):
        self.assertEqual(dmg.image_name("0.3.11", "arm64"), "Sedjem-0.3.11-macos-arm64.dmg")

    def test_an_unfinished_app_is_not_packed(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(dmg.subprocess, "run") as run:
            for made in (lambda: None, lambda: an_app(folder, notices=False)):  # no app, and one without its notices
                made()
                with self.assertRaises(SystemExit) as stop:
                    dmg.make(Path(folder))
                self.assertIn("desktop/build.py", str(stop.exception.code))
            run.assert_not_called()

    @unittest.skipUnless(sys.platform == "darwin", "hdiutil is on macOS only")
    def test_the_image_has_the_app_and_a_link_to_applications(self):
        with tempfile.TemporaryDirectory() as folder:
            app = an_app(folder)
            info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
            (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({**info, "CFBundleShortVersionString": "1.2.3"}))
            image = dmg.make(Path(folder), "arm64")
            self.assertEqual(image.name, "Sedjem-1.2.3-macos-arm64.dmg")
            volume = Path(folder) / "volume"
            subprocess.run(["hdiutil", "attach", "-quiet", "-readonly", "-nobrowse", "-mountpoint", str(volume), str(image)],
                           check=True, timeout=60)
            try:
                self.assertEqual({p.name for p in volume.iterdir() if not p.name.startswith(".")}, {"Sedjem.app", "Applications"})
                self.assertEqual(str((volume / "Applications").readlink()), "/Applications")
                out = subprocess.run([str(volume / "Sedjem.app" / "Contents" / "MacOS" / "Sedjem")], capture_output=True,
                                     text=True, timeout=30)
                self.assertEqual(out.stdout, "Sedjem\n")
            finally:
                subprocess.run(["hdiutil", "detach", "-quiet", "-force", str(volume)], check=True, timeout=60)


@unittest.skipIf(yaml is None, "no PyYAML")
class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "desktop.yml").read_text(encoding="utf-8"))["jobs"]

    def test_the_app_is_tested_from_the_image(self):
        self.assertIn("macos-15", self.jobs["build"]["strategy"]["matrix"]["os"])
        (step,) = [s for s in self.jobs["build"]["steps"] if s.get("name") == "Self-test the build (macOS)"]
        self.assertEqual(step["if"], "runner.os == 'macOS'")
        order = ('"$BUILD_PYTHON" desktop/dmg.py', dmg.image_name("$VERSION", "arm64"), "codesign --verify --deep --strict",
                 "--self-test --window")
        places = [step["run"].index(part) for part in order]
        self.assertEqual(places, sorted(places))

    def test_no_version_is_published_without_the_image(self):
        (upload,) = [s["with"] for s in self.jobs["build"]["steps"] if s.get("with", {}).get("name") == "Sedjem-macos"]
        self.assertEqual(upload["path"], "dist/" + dmg.image_name("*", "arm64"))
        taken = [s["with"]["name"] for s in self.jobs["release"]["steps"] if "download-artifact" in s.get("uses", "")]
        self.assertEqual(taken, ["Sedjem-windows-setup", "Sedjem-linux", "Sedjem-macos"])


if __name__ == "__main__":
    unittest.main()
