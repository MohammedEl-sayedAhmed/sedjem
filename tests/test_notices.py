"""Tests for THIRD-PARTY-NOTICES (desktop/notices.py), the licences of what a desktop build bundles: every package of
the lock has a licence text and every native library in it a known project; the table in desktop/licences/ is whole
and is about the locked versions; a build with a package, library or file that has no entry fails, and so does one with
something under the GPL alone, or under the LGPL without the address of its source; the texts go in word for word; and
FFmpeg's libraries report what the table says of them.
PyInstaller is not run: small made-up builds stand in, with the records it would have written.
Run: .venv/bin/python -m unittest discover -s tests -v
"""
import importlib.util
import itertools
import re
import sys
import tempfile
import types
import unittest
from importlib import metadata
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("sedjem_notices", ROOT / "desktop" / "notices.py")
assert spec and spec.loader
notices = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notices)

# what the desktop build installs
LOCK = (ROOT / ".github/locks/source.txt").read_text(encoding="utf-8")
LOCKED = dict(re.findall(r"^([\w.-]+)==([^\s;\\]+)", LOCK, re.M))
# a wheel of our own is there by its address, which ends in its name: av-18.1.1%2Blgpl1-cp311-abi3-win_amd64.whl
LOCKED.update((name, unquote(version)) for name, version in re.findall(r"^([\w.-]+) @ \S+/[^/\s-]+-([^/\s-]+)-\S+\.whl", LOCK, re.M))


def installed(name):
    """The installed package at the locked version, or None: a development copy may have another."""
    try:
        dist = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        return None
    return dist if dist.version == LOCKED[name] else None


class Table(unittest.TestCase):
    def setUp(self):
        self.table = notices.table()
        self.libraries = self.table["libraries"] + [lib for p in self.table["packages"].values() for lib in p.get("libraries", [])]

    def test_every_text_is_there_used_and_has_a_source(self):
        files = {p.relative_to(notices.LICENCES).as_posix() for p in notices.LICENCES.rglob("*.txt")}
        used = {t for part in (*self.libraries, *self.table["packages"].values()) for t in part.get("texts", [])}
        self.assertEqual(set(self.table["texts"]), files, "[texts] says where each file is from")
        self.assertEqual(used, files)
        for name, source in self.table["texts"].items():
            self.assertRegex(source, r"^(https://\S+|PyPI's |NuGet's )", name)
            self.assertTrue(notices.read(notices.LICENCES / name), name)

    def test_what_was_checked_is_the_locked_version(self):
        for name, part in self.table["packages"].items():
            with self.subTest(package=name):
                if "version" in part:
                    self.assertEqual(part["version"], LOCKED.get(name), "a new version: look at its libraries and "
                                     "licences again (docs/10-desktop.md, Third-party notices)")
                elif name != "python":
                    self.assertFalse({"texts", "licence"} & set(part), "a text or a licence needs the version it was taken for")
                    self.assertFalse([lib["name"] for lib in part.get("libraries", []) if "version" in lib or "texts" in lib],
                                     "so does a library")

    def test_a_library_has_a_name_a_licence_and_patterns_in_lower_case(self):
        for lib in self.libraries:
            with self.subTest(library=lib.get("name")):
                self.assertTrue(lib["name"] and lib["licence"])
                self.assertLessEqual(set(lib), {"name", "version", "licence", "files", "texts", "note", "source"})
                self.assertFalse(notices.gpl_only(lib["licence"]), "nothing under the GPL alone goes into a build")
        patterns = [f for part in (*self.libraries, *self.table["packages"].values())
                    for f in part.get("files", []) + part.get("own", [])]
        self.assertEqual(patterns, [f.lower() for f in patterns], "they are compared in lower case")

    def test_which_licences_are_the_gpl_alone(self):
        for licence in ("GPL-2.0-or-later", "GPL-3.0-only", "AGPL-3.0-or-later", "MIT AND GPL-2.0-or-later",
                        "GNU General Public License v2 (GPLv2)", "GPL version 3, or any later version",
                        "GPL-2.0 WITH Classpath-exception-2.0 AND GPL-3.0-only", "BSD-3-Clause, and GPL-2.0 for parts",
                        "GPL version 2 or (at your option) any later version", "GPLv3 or newer", "GPLv3 or any higher version",
                        "GPL v2 or a later version", "GPLv2 or (at your choice) any later version", "GPL v2 or v3", "GPL 2 or 3",
                        "GNU General Public Licence", "GNU General\n   Public License"):
            self.assertTrue(notices.gpl_only(licence), licence)
        for licence in ("MIT", "", "LGPL-2.1-or-later", "GNU Lesser General Public License v2 or later (LGPLv2+)",
                        "LGPL-3.0-or-later OR GPL-2.0-or-later", "MIT or GPL", "GPL-3.0-or-later WITH GCC-exception-3.1",
                        "GNU Library General Public Licence", "GPL v2 or later or MIT"):
            self.assertFalse(notices.gpl_only(licence), licence)
        self.assertFalse([n for n, licence in self.table["system"].items() if notices.gpl_only(licence) or n != n.lower()])


class Installed(unittest.TestCase):
    """The packages a build would take from here, which on the CI runners are the locked ones, on both systems."""

    def test_every_package_has_its_licence_and_every_library_a_project(self):
        table, checked = notices.table(), 0
        for name in LOCKED:
            dist = installed(name)
            if not dist:
                continue
            checked += 1
            with self.subTest(package=name):
                problems = []
                files = [str(f) for f in dist.files or []
                         if not any(notices.matches(f.name, lib["files"]) for lib in table["libraries"])]
                entries = notices.package(dist, files, table["packages"], problems)
                self.assertEqual(problems, [])
                self.assertTrue(entries[0].texts and entries[0].licence)
        if not checked:
            self.skipTest("no package is installed at its locked version")

    def test_pyinstaller_has_its_exception_and_its_hooks_both_licences(self):
        for name, licence in {
                "pyinstaller": "GPL-2.0-or-later WITH Bootloader-exception, and Apache-2.0 for the run-time hooks and modules",
                "pyinstaller-hooks-contrib": "GPL-2.0-or-later for the standard hooks, Apache-2.0 for the run-time hooks, "
                                             "the ones in a build"}.items():
            with self.subTest(package=name):
                dist = installed(name)
                if not dist:
                    self.skipTest(f"{name} isn't installed at its locked version")
                entry = notices.package(dist, [], notices.table()["packages"], [])[0]
                self.assertEqual(entry.licence, licence)
                text = " ".join(" ".join(t for _, t in entry.texts).split())
                self.assertIn("either version 2 of the License, or (at your option) any later version", text)
                self.assertRegex(text, r"(?i)run-?time hooks.{0,400}Apache")
                if name == "pyinstaller":
                    self.assertIn("unlimited permission to link or embed compiled bootloader", text)

    def test_python_has_its_licence(self):
        problems = []
        entry = notices.python([], notices.table()["packages"], problems)[0]
        self.assertEqual(problems, [])
        self.assertIn("PYTHON SOFTWARE FOUNDATION LICENSE", entry.texts[0][1])

    def test_ffmpeg_reports_what_the_notices_say(self):
        """The licence and the options that FFmpeg's libraries in PyAV's wheel carry, read without loading them."""
        dist = installed("av")
        if not dist:
            self.skipTest("PyAV isn't installed at its locked version")
        table = notices.table()["packages"]["av"]["libraries"][0]
        libs = [Path(f.locate()) for f in dist.files or [] if notices.matches(f.name, table["files"])]
        self.assertGreaterEqual(len(libs), 6)
        for lib in libs:
            data = lib.read_bytes()
            with self.subTest(library=lib.name):
                self.assertIn(b" license: LGPL version 3 or later\0", data)
                options = [o for o in re.findall(rb"[^\0]*--enable-[^\0]*", data) if b"--enable-version3" in o][0].decode().split()
                self.assertIn("--enable-version3", options)
                self.assertFalse({"--enable-gpl", "--enable-nonfree", "--enable-libx264", "--enable-libx265"} & set(options))
                self.assertNotRegex(data, rb"libx26[45][\w.-]*\.(?:so|dll|dylib)", "no library that it loads")
        self.assertFalse([f.name for f in dist.files or [] if re.match(r"libx26[45]", f.name)])
        # the release of our wheels, which has the source of every library in them
        self.assertRegex(notices.table()["packages"]["av"]["source"],
                         rf"^https://\S+/{re.escape(LOCKED['av'].split('+')[0])}-\d+$")


class Build(unittest.TestCase):
    """A small build: a site-packages folder, a standard library and a source tree, and PyInstaller's records of it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.site, self.stdlib, self.root = (self.dir / n for n in ("site-packages", "lib", "src"))
        self.work, self.internal = self.root / "build" / "Sedjem", self.root / "dist" / "Sedjem" / "_internal"
        for folder in (self.site, self.stdlib, self.work, self.internal):
            folder.mkdir(parents=True)
        self.copied, self.modules = [], []
        self.table = {"packages": {}, "libraries": []}
        self.put(self.stdlib / "LICENSE.txt", "Python's licence")
        self.add("pyinstaller", {"LICENSE": "PyInstaller's licence"})
        self.bundle(self.put(self.root / "app" / "config.toml", "own"), "app/config.toml")

    @staticmethod
    def put(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def add(self, name, licences, files=(), version="1.0", meta="License-Expression: MIT\n"):
        """Install a package with these licence files and these others, the others bundled."""
        info = f"{name.replace('-', '_')}-{version}.dist-info"
        paths = {f"{info}/METADATA": f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n{meta}\n",
                 **{f"{info}/licenses/{n}": t for n, t in licences.items()}, **dict.fromkeys(files, "x")}
        for path, text in paths.items():
            self.put(self.site / path, text)
        self.put(self.site / info / "RECORD", "".join(f"{p},,\n" for p in paths))
        for f in files:
            self.modules.append((f, str(self.site / f), "PYMODULE")) if f.endswith(".py") else self.bundle(self.site / f, f)

    def bundle(self, source, dest):
        self.copied.append((dest, str(source), "DATA"))
        self.put(self.internal / dest, "x")

    def write(self, owners=None):
        """Write the notices, and give their text."""
        records = {"COLLECT-00.toc": (self.copied,), "PYZ-00.toc": ("PYZ-00.pyz", self.modules),
                   "PKG-00.toc": ("Sedjem.pkg", {"PYZ": False}, [("pyi-contents-directory _internal", "", "OPTION")])}
        for name, value in records.items():
            self.put(self.work / name, repr(value))
        dists = list(metadata.distributions(path=[str(self.site)]))
        paths = {"purelib": self.site, "platlib": self.site, "stdlib": self.stdlib, "platstdlib": self.stdlib}
        with mock.patch.object(notices, "metadata", types.SimpleNamespace(
                distributions=lambda: dists,
                distribution=lambda name: next(d for d in dists if d.metadata["Name"] == name))), \
                mock.patch.object(notices, "sysconfig", types.SimpleNamespace(get_path=lambda p: str(paths[p]))), \
                mock.patch.object(notices.sys, "base_prefix", str(self.stdlib)), \
                mock.patch.object(notices, "system_owners", lambda paths: owners or {}), \
                mock.patch.object(notices, "table", lambda: self.table):
            path, _ = notices.write(self.work, self.internal, self.root)
        self.assertEqual(path, self.internal / "THIRD-PARTY-NOTICES")
        return path.read_text(encoding="utf-8")

    def stops(self, *expected):
        with self.assertRaises(SystemExit) as stop:
            self.write()
        for text in expected:
            self.assertIn(text, str(stop.exception.code))
        self.assertFalse((self.internal / "THIRD-PARTY-NOTICES").exists())

    def test_a_new_package_with_its_licence_needs_nothing(self):
        text = "Copyright (c) 2026 Somebody\n\n  Permission is granted, “as is”.\n\tKeep this."
        self.add("jeepney", {"LICENSE": text + "\n"}, ["jeepney/__init__.py"], version="0.9.0")
        written = self.write()
        self.assertIn("  jeepney 0.9.0: MIT\n", written, "in the list at the top")
        self.assertIn(f"\n--- jeepney-0.9.0.dist-info/licenses/LICENSE\n\n{text}\n", written, "word for word")
        self.assertIn("PyInstaller's licence", written, "its start-up program is in every build")
        self.assertIn("Python's licence", written)
        self.assertNotIn("config.toml", written, "Sedjem's own files are under its own licence")

    def test_only_what_is_bundled_is_listed(self):
        self.add("unused", {"LICENSE": "x"})
        self.assertNotIn("unused", self.write())

    def test_the_packages_in_a_build(self):
        # desktop/build.py compares them with those that only the tests need
        self.add("Two.Words", {"LICENSE": "x"}, ["two_words/__init__.py"])
        self.add("native", {"LICENSE": "x"}, ["native/_c.abi3.so"])
        self.add("unused", {"LICENSE": "x"})
        self.write()
        dists = list(metadata.distributions(path=[str(self.site)]))
        with mock.patch.object(notices.metadata, "distributions", lambda: dists):
            self.assertEqual(notices.bundled(self.work), {"two-words", "native"})

    def test_a_package_without_a_licence_stops_the_build(self):
        self.add("bare", {}, ["bare.py"])
        self.stops("bare 1.0: no licence text")

    def test_a_text_of_the_table_does_for_a_package_without_one(self):
        self.add("Bare.Name", {}, ["bare.py"], meta="Classifier: License :: OSI Approved :: MIT License\n")
        self.table["packages"]["bare-name"] = {"version": "1.0", "texts": ["zlib/LICENSE.txt"]}
        written = self.write()
        self.assertIn("  Bare.Name 1.0: MIT License\n", written)
        self.assertIn(notices.read(notices.LICENCES / "zlib" / "LICENSE.txt"), written)

    def test_a_classifier_does_not_stand_in_for_a_licence_too_long_to_show(self):
        gpl = "Classifier: License :: OSI Approved :: GNU General Public License v2 (GPLv2)\n"
        self.table["packages"] = {name: {"only": ["*"]} for name in ("long", "lines", "unknown")}
        long = "GPLv2-or-later with a special exception which allows to use it to build and distribute non-free programs"
        self.add("long", {"LICENSE": "x"}, ["long.py"], meta=f"License: {long}\n{gpl}")
        self.add("lines", {"LICENSE": "x"}, ["lines.py"], meta=f"License: BSD License\n        \n        Copyright\n{gpl}")
        self.add("unknown", {"LICENSE": "x"}, ["unknown.py"], meta=f"License: UNKNOWN\n{gpl}")
        written = self.write()
        self.assertIn("  long 1.0: see the text\n", written)
        self.assertIn("  lines 1.0: see the text\n", written)
        self.assertIn("  unknown 1.0: GNU General Public License v2 (GPLv2)\n", written, "it states no other")
        self.table["packages"]["long"] = {"version": "1.0", "licence": "GPL-2.0-or-later WITH Its-exception"}
        self.assertIn("  long 1.0: GPL-2.0-or-later WITH Its-exception\n", self.write(), "the table's comes first")

    def test_a_library_nobody_named_stops_the_build(self):
        self.add("codec", {"LICENSE": "x"}, ["codec.libs/libnew-1a2b.so.3", "codec.libs/other-1.dll", "codec/_c.abi3.so",
                                             "codec/_d.cpython-312-x86_64-linux-gnu.so", "codec/_e.cp312-win_amd64.pyd"])
        self.stops("codec 1.0: whose library is libnew-1a2b.so.3?", "whose library is other-1.dll?")
        self.table["packages"]["codec"] = {"own": ["other-*.dll"], "libraries": [
            {"name": "New", "licence": "Zlib", "files": ["libnew-*"], "texts": ["zlib/LICENSE.txt"]},
            {"name": "Elsewhere", "licence": "MIT", "files": ["not-here-*"]},
            {"name": "Inside", "licence": "MIT", "version": "2"}]}
        written = self.write()
        self.assertIn("Licence: Zlib\nFiles: in codec: libnew-1a2b.so.3\n", written)
        self.assertIn("Inside 2\nLicence: MIT\nFiles: in codec: compiled into its libraries\nNote: The text is with codec", written)
        self.assertNotIn("Elsewhere", written, "a library only the other system's package has")

    def test_something_under_the_gpl_stops_the_build(self):
        self.add("free", {"LICENSE": "x"}, ["free.py"], meta="License-Expression: GPL-3.0-or-later\n")
        self.add("told", {"LICENSE": "x"}, ["told.py"],
                 meta="License: See the file\nClassifier: License :: OSI Approved :: GNU General Public License v3 (GPLv3)\n")
        self.add("codec", {"LICENSE": "x"}, ["codec.libs/libx264-1a2b.so.165"])
        self.table["packages"]["codec"] = {"libraries": [
            {"name": "x264", "licence": "GPL-2.0-or-later", "files": ["libx264-*"], "texts": ["zlib/LICENSE.txt"]}]}
        self.stops("free 1.0: under the GPL (GPL-3.0-or-later)", "told 1.0: under the GPL", "x264, in codec 1.0: under the GPL")

    def test_a_package_that_names_no_licence_stops_the_build(self):
        title = "\n        GNU GENERAL PUBLIC LICENSE\n           Version 3, 29 June 2007\n"
        self.add("silent", {"LICENSE": "x"}, ["silent.py"], meta="License: UNKNOWN\n")
        self.add("points", {"COPYING": title}, ["points.py"], meta="License: see COPYING\n")
        self.add("weaker", {"COPYING": title}, ["weaker.py"], meta="License-Expression: LGPL-3.0-or-later\n")
        self.table["packages"] = {"weaker": {"source": "https://example.org/weaker-1.0.tar.gz"}}  # its licence adds to the GPL
        self.stops("silent 1.0: its metadata names no licence", "points 1.0: under the GPL (see COPYING)")
        self.table["packages"].update(silent={"licence": "MIT"}, points={"licence": "MIT OR GPL-3.0-only"})
        self.assertIn("  silent 1.0: MIT\n", self.write())

    def test_something_under_the_lgpl_needs_the_address_of_its_source(self):
        self.add("weak", {"LICENSE": "x"}, ["weak.py"],
                 meta="Classifier: License :: OSI Approved :: GNU Lesser General Public License v3 (LGPLv3)\n")
        self.add("sound", {"LICENSE": "x"}, ["sound.libs/libwave-1a2b.so.1"])
        lib = {"name": "wave", "licence": "LGPL-2.1-or-later", "files": ["libwave-*"], "texts": ["zlib/LICENSE.txt"]}
        self.table["packages"]["sound"] = {"libraries": [lib]}
        self.stops("weak 1.0: under the LGPL, but", "wave, in sound 1.0: under the LGPL, but")
        self.table["packages"]["weak"] = {"source": "https://example.org/weak-1.0.tar.gz"}
        lib["source"] = "https://example.org/wave-1.tar.gz"
        text = self.write()
        self.assertIn("Source: https://example.org/weak-1.0.tar.gz\n", text)
        self.assertRegex(text, r"Files: in sound: libwave-1a2b\.so\.1\nSource: https://example\.org/wave-1\.tar\.gz\n")
        # one address for a package and all in it, as for our PyAV wheels
        self.table["packages"]["sound"]["source"] = lib.pop("source")
        (self.internal / "THIRD-PARTY-NOTICES").unlink()
        self.assertEqual(self.write().count("Source: https://example.org/wave-1.tar.gz\n"), 2)

    def test_only_the_named_parts_of_a_package_can_be_in_a_build(self):
        self.table["packages"]["tool"] = {"licence": "GPL-2.0-or-later WITH Tool-exception", "only": ["*/tool/loader/*"]}
        self.add("tool", {"LICENSE": "x"}, ["tool/loader/start.py"])
        self.write()
        (self.internal / "THIRD-PARTY-NOTICES").unlink()
        self.modules.append(("tool.build", str(self.put(self.site / "tool" / "build.py", "x")), "PYMODULE"))
        self.put(self.site / "tool-1.0.dist-info" / "RECORD", "tool/loader/start.py,,\ntool/build.py,,\n"
                 "tool-1.0.dist-info/METADATA,,\ntool-1.0.dist-info/licenses/LICENSE,,\n")
        self.stops("build.py is under the GPL")

    def test_a_version_nobody_looked_at_stops_the_build(self):
        self.add("codec", {"LICENSE": "x"}, ["codec.py"], version="1.1")
        self.table["packages"]["codec"] = {"version": "1.0"}
        self.stops("codec 1.1: licences/bundled.toml was checked at 1.0")

    def test_a_file_of_nobody_stops_the_build(self):
        self.bundle(self.put(self.site / "stray.py", "x"), "stray.py")
        self.bundle(self.put(self.dir / "usr" / "libmystery.so.1", "x"), "libmystery.so.1")
        self.put(self.internal / "added-later.dll", "x")
        self.stops("stray.py: in no installed package's file list", "libmystery.so.1: from no package",
                   "added-later.dll: in the build, but not in PyInstaller's records")

    def test_a_library_that_can_come_from_anywhere(self):
        self.add("codec", {"LICENSE": "x"}, ["codec.libs/msvcp140-99.dll"])
        self.bundle(self.put(self.dir / "System32" / "VCRUNTIME140.dll", "x"), "VCRUNTIME140.dll")
        self.table["libraries"] = [{"name": "Runtime", "licence": "Its own", "files": ["msvcp140*.dll", "vcruntime140*.dll"],
                                    "texts": ["zlib/LICENSE.txt"]}]
        self.assertIn("Runtime\nLicence: Its own\nFiles: VCRUNTIME140.dll, msvcp140-99.dll\n", self.write())

    def test_the_same_text_is_written_once(self):
        self.add("one", {"LICENSE": "The same words"}, ["one.py"])
        self.add("two", {"LICENSE": "The same words"}, ["two.py"])
        written = self.write()
        self.assertEqual(written.count("The same words"), 1)
        self.assertIn("--- two-1.0.dist-info/licenses/LICENSE: the same text as one-1.0.dist-info/licenses/LICENSE of one 1.0, above",
                      written)

    @unittest.skipUnless(sys.platform == "linux", "a Linux system's libraries")
    def test_a_library_of_the_linux_system(self):
        lib = self.put(self.dir / "usr" / "libz.so.1", "x")
        self.bundle(lib, "libz.so.1")
        with mock.patch.object(notices, "system", lambda name, version, pkgs, files, problems, known: notices.Entry(
                name, version, "see the text", ", ".join(sorted(pkgs)), texts=[("copyright", "zlib's")])):
            written = self.write({str(lib): ("zlib1g", "zlib", "1:1.3.1")})
        self.assertIn("  zlib 1:1.3.1: see the text\n", written)


class System(unittest.TestCase):
    def test_dpkg_names_the_owner_by_either_spelling_of_the_path(self):
        def run(args, **_):
            if args[1] == "-S":
                self.assertIn("/lib/x86_64-linux-gnu/libdemo.so.1", args)
                return types.SimpleNamespace(stdout="libdemo1:amd64: /lib/x86_64-linux-gnu/libdemo.so.1\n")
            self.assertEqual(args[-1], "libdemo1:amd64")
            return types.SimpleNamespace(stdout="libdemo1:amd64\tdemo 1.2-3\n")
        with mock.patch.object(notices.subprocess, "run", run):
            self.assertEqual(notices.system_owners(["/usr/lib/x86_64-linux-gnu/libdemo.so.1"]),
                             {"/usr/lib/x86_64-linux-gnu/libdemo.so.1": ("libdemo1", "demo", "1.2-3")})
        with mock.patch.object(notices.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(notices.system_owners(["/usr/lib/libdemo.so.1"]), {}, "a system without dpkg")

    def owners(self, paths, answers, links=None):
        """What system_owners says for each order of dpkg's lines, as a list without repeats."""
        def run(args, **_):
            if args[1] == "-S":
                self.question = args[2:]
                return types.SimpleNamespace(stdout="".join(line + "\n" for line in lines))
            facts = [f"{name}\tdemo 1.2-3\n" for name in args[4:] if " " not in name]
            return types.SimpleNamespace(stdout="".join(facts))
        found = []
        with mock.patch.object(notices.subprocess, "run", run), \
                mock.patch.object(notices.os.path, "realpath", lambda p, **_: (links or {}).get(p, p)):
            for lines in itertools.permutations(answers):
                got = {path: package for path, (package, _, _) in notices.system_owners(paths).items()}
                if got not in found:
                    found.append(got)
        return found

    def test_a_diversion_is_not_a_package(self):
        # Ubuntu 24.04's answer for libreadline8t64, which moved its file from /lib to /usr/lib
        lib = "/lib/x86_64-linux-gnu/libreadline.so.8"
        links = {lib: "/usr" + lib + ".2"}
        self.assertEqual(self.owners([lib], [
            f"libreadline8t64:amd64: /usr{lib}",
            f"libreadline8t64:amd64: /usr{lib}.2",
            f"diversion by libreadline8t64 from: {lib}",
            f"diversion by libreadline8t64 to: {lib}.usr-is-merged",
            f"diversion by libreadline8t64 from: {lib}.2",
            f"diversion by libreadline8t64 to: {lib}.2.usr-is-merged"], links), [{lib: "libreadline8t64"}])
        # made by the system's owner, and one whose new place is the bundled file's
        self.assertEqual(self.owners(["/usr/lib/libdemo.so.1"], [
            "libdemo1: /usr/lib/libdemo.so.1",
            "local diversion from: /usr/lib/libdemo.so.1",
            "local diversion to: /usr/lib/libdemo.so.1.distrib",
            "diversion by other to: /lib/libdemo.so.1"]), [{"/usr/lib/libdemo.so.1": "libdemo1"}])
        self.assertEqual(self.owners(["/usr/lib/libdemo.so.1"], ["local diversion from: /usr/lib/libdemo.so.1"]), [{}])

    def test_a_file_of_several_packages_has_the_same_owner_every_time(self):
        for names in itertools.permutations(["liba1:amd64", "liba1:i386", "libb1"]):
            self.assertEqual(self.owners(["/usr/lib/libdemo.so.1"], [", ".join(names) + ": /usr/lib/libdemo.so.1"]),
                             [{"/usr/lib/libdemo.so.1": "liba1"}])

    def test_the_file_that_a_link_points_to_decides(self):
        # the link and the file can be of two packages, and both can be in the build
        link, file = "/usr/lib/libdemo.so", "/usr/lib/libdemo.so.1.2"
        self.assertEqual(self.owners([link, file], [f"libdemo-dev: {link}", f"libdemo1: {file}"], {link: file}),
                         [{link: "libdemo1", file: "libdemo1"}])
        self.assertEqual(self.question, [file, "/lib/libdemo.so.1.2", link, "/lib/libdemo.so"])

    def test_the_copyright_file_comes_with_the_licences_it_refers_to(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            Build.put(root / "doc" / "libdemo1" / "copyright", "See /usr/share/common-licenses/LGPL-2.1.")
            Build.put(root / "common-licenses" / "LGPL-2.1", "The LGPL")
            problems = []
            files = ["/usr/lib/libdemo.so.1", "/usr/lib/libdemo++.so.1", "/usr/lib/libmore.so.1"]
            entry = notices.system("demo-14", "1.2", {"libdemo1"}, files, problems,
                                   {"libdemo.so.*": "MIT", "libdemo++.so.*": "Zlib", "libmore.so.*": "MIT"}, root)
            self.assertEqual(problems, [])
            self.assertEqual([t for _, t in entry.texts], ["See /usr/share/common-licenses/LGPL-2.1.", "The LGPL"])
            self.assertEqual(entry.licence, "Zlib, MIT", "each licence once, in the order of the files")
            for release, address in (({"ID": "ubuntu"}, "https://launchpad.net/ubuntu/+source/demo-14/1.2"),
                                     ({"ID": "debian"}, "https://snapshot.debian.org/package/demo-14/1.2/")):
                with mock.patch.object(notices.platform, "freedesktop_os_release", lambda: release):
                    self.assertEqual(notices.system_source("demo-14", "1.2"), address)
            self.assertTrue(entry.source.endswith("/demo-14/1.2") or entry.source.endswith("/demo-14/1.2/"))
            notices.system("other", "1", {"other1"}, [], problems, {}, root)
            self.assertIn("other 1: no ", problems[0])

    def test_a_library_of_the_system_needs_a_licence_that_is_not_the_gpl(self):
        with tempfile.TemporaryDirectory() as d:
            Build.put(Path(d) / "doc" / "libreadline8" / "copyright", "x")
            for known, expected in (({"libhistory.so.*": "MIT"}, "from readline 8.2 of the Linux system: its licence isn't in"),
                                    ({"libreadline.so.*": "GPL-3.0-or-later"}, "under the GPL (GPL-3.0-or-later)")):
                problems = []
                notices.system("readline", "8.2", {"libreadline8"}, ["/usr/lib/libreadline.so.8"], problems, known, Path(d))
                self.assertEqual(len(problems), 1)
                self.assertIn(expected, problems[0])
                self.assertIn("/usr/lib/libreadline.so.8", problems[0])


class Told(unittest.TestCase):
    def test_the_installer_says_where_they_are(self):
        iss = (ROOT / "desktop" / "installer.iss").read_text(encoding="utf-8")
        self.assertRegex(iss, r"\[Messages\]\n(;.*\n)*LicenseLabel3=Please read the following License Agreement\..*"
                              r"THIRD-PARTY-NOTICES, in the _internal folder")

    def test_the_status_has_the_file_of_a_build(self):
        # Settings → About shows it (tests/test_ui.py)
        server = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        self.assertIn(f'ROOT / "{notices.NAME}"', server)


if __name__ == "__main__":
    unittest.main()
