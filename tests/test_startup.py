"""Tests for the start-up entry (#155, app/startup.py): the command that starts Sedjem hidden at sign-in, with paths
that have spaces, quotes, % and $ in them, and the entry written, read, mended and removed on both systems: the
autostart file in a temporary folder, and the Run value in a stand-in for winreg (and, on Windows, in the registry
itself under a name of the test's own). No test touches the real entry.
Run: .venv/bin/python -m unittest tests.test_startup -v
"""
import contextlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import startup  # noqa: E402
from app.startup import Entry, StartupError  # noqa: E402

LINUX = sys.platform.startswith("linux")
# A folder name with what a shell, a desktop entry and a command line each read in their own way
ODD = "my $HOME \"quoted\" 100%f `tick` it's back\\slash"
SYSTEM_PYTHON = "/usr/bin/python3"  # where a Linux desktop has GLib's Python bindings, if it has them


def exec_argv(value):
    """The arguments of an Exec line, read as the Desktop Entry Specification says, step by step: the escapes of a
    string (only \\s \\n \\t \\r and \\\\ exist), then arguments apart at spaces, or in double quotes where a
    backslash goes before " ` $ and \\, then %% for one %. Anything the specification doesn't have fails the test."""
    text, i = "", 0
    while i < len(value):
        if value[i] == "\\":
            text += {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}[value[i + 1]]
            i += 2
        else:
            text += value[i]
            i += 1
    args, i = [], 0
    while i < len(text):
        if text[i] == " ":
            i += 1
            continue
        arg = ""
        if text[i] == '"':
            i += 1
            while text[i] != '"':
                if text[i] == "\\":
                    assert text[i + 1] in '"`$\\', f"\\{text[i + 1]} is no escape inside quotes"
                    i += 1
                else:
                    assert text[i] not in "`$", f"a bare {text[i]} inside quotes"
                arg += text[i]
                i += 1
            i += 1
            assert i == len(text) or text[i] == " ", "an argument goes on after its closing quote"
        else:
            while i < len(text) and text[i] != " ":
                assert text[i] not in "\"'\\><~|&;$*?#()`", f"a bare {text[i]} outside quotes"
                arg += text[i]
                i += 1
        assert "%" not in arg.replace("%%", ""), "a field code"
        args.append(arg.replace("%%", "%"))
    return args


class WindowsCommand(unittest.TestCase):
    def test_the_build_starts_itself_hidden(self):
        self.assertEqual(startup.windows_command(True, r"C:\Users\you\AppData\Local\Programs\Sedjem\Sedjem.exe"),
                         r'"C:\Users\you\AppData\Local\Programs\Sedjem\Sedjem.exe" --hidden')

    def test_from_source_it_is_app_cmd(self):
        self.assertEqual(startup.windows_command(False, r"C:\src\sedjem\.venv\Scripts\pythonw.exe", r"C:\src\sedjem"),
                         r'"C:\src\sedjem\app.cmd" --hidden')
        self.assertTrue((ROOT / "app.cmd").is_file())
        self.assertIn("-m app.desktop %*", (ROOT / "app.cmd").read_text(encoding="utf-8"), "which passes the flag on")

    def test_a_space_a_percent_and_a_dollar_stay_as_they_are(self):
        for folder in (r"C:\Program Files\Sedjem", r"D:\100% mine\Sedjem", r"C:\$Recycle\it's", r"C:\أدوات\Sedjem"):
            with self.subTest(folder=folder):
                exe = folder + r"\Sedjem.exe"
                self.assertEqual(startup.windows_command(True, exe), f'"{exe}" --hidden')
                self.assertEqual(startup.windows_command(False, "python.exe", folder), f'"{folder}\\app.cmd" --hidden')

    def test_a_path_that_cant_be_quoted_is_refused(self):
        for exe in ('C:\\a"b\\Sedjem.exe', "C:\\a\nb\\Sedjem.exe", "C:\\a\x00b\\Sedjem.exe"):
            with self.subTest(exe=exe), self.assertRaises(StartupError):
                startup.windows_command(True, exe)

    def test_the_command_for_this_system(self):
        self.assertEqual(startup.command("win32", frozen=True, executable=r"C:\Sedjem\Sedjem.exe"),
                         r'"C:\Sedjem\Sedjem.exe" --hidden')
        self.assertEqual(startup.command("linux", frozen=True, executable="/opt/sedjem/Sedjem"),
                         '"/opt/sedjem/Sedjem" --hidden')


class LinuxCommand(unittest.TestCase):
    def test_the_build_starts_itself_hidden(self):
        self.assertEqual(startup.linux_command(True, "/home/you/Sedjem/Sedjem"), '"/home/you/Sedjem/Sedjem" --hidden')

    def test_from_source_the_flag_is_inside_the_quoted_script(self):
        """After the quoted script, sh would take --hidden as its own $0 and Python would never see it."""
        line = startup.linux_command(False, "/home/you/sedjem/.venv/bin/python", "/home/you/sedjem")
        self.assertEqual(line, 'sh -c "cd \\\\"\\\\$1\\\\" && exec \\\\"\\\\$2\\\\" -m app.desktop --hidden" sedjem '
                               '"/home/you/sedjem" "/home/you/sedjem/.venv/bin/python"')
        argv = exec_argv(line)
        self.assertEqual(argv, ["sh", "-c", 'cd "$1" && exec "$2" -m app.desktop --hidden', "sedjem",
                                "/home/you/sedjem", "/home/you/sedjem/.venv/bin/python"])
        self.assertTrue(argv[2].endswith(" --hidden"))
        self.assertNotIn("--hidden", argv[3:])

    def test_every_odd_character_comes_back_as_it_was(self):
        for path in (f"/home/you/{ODD}/Sedjem", "/opt/a b/Sedjem", "/opt/%U/Sedjem", "/opt/$(reboot)/Sedjem",
                     "/opt/a\\\\b/Sedjem", '/opt/"/Sedjem', "/opt/أدوات/Sedjem", "/opt/a;b|c&d/Sedjem"):
            with self.subTest(path=path):
                self.assertEqual(exec_argv(startup.linux_command(True, path)), [path, "--hidden"])
                self.assertEqual(exec_argv(startup.linux_command(False, path, path + "/root"))[3:],
                                 ["sedjem", path + "/root", path])

    def test_a_line_break_is_refused(self):
        for path in ("/opt/a\nExec=evil/Sedjem", "/opt/a\rb/Sedjem", "/opt/a\x00/Sedjem"):
            with self.subTest(path=path):
                with self.assertRaises(StartupError):
                    startup.linux_command(True, path)
                with self.assertRaises(StartupError):
                    startup.linux_command(False, "/usr/bin/python3", path)

    @unittest.skipUnless(LINUX, "runs sh")
    def test_the_entry_really_starts_python_in_the_project_folder_with_the_flag(self):
        """The Exec line is read as the specification says, then run: a stand-in for Python notes where it was
        started and with what, in folders whose names have every odd character."""
        with tempfile.TemporaryDirectory() as tmp:
            root, bin_ = Path(tmp) / ODD / "sedjem", Path(tmp) / f"venv {ODD}" / "bin"
            root.mkdir(parents=True)
            bin_.mkdir(parents=True)
            python, seen = bin_ / "python", Path(tmp) / "seen.txt"
            python.write_text('#!/bin/sh\n{ pwd; for a in "$@"; do echo "$a"; done; } > "$SEEN"\n', encoding="utf-8")
            python.chmod(python.stat().st_mode | stat.S_IXUSR)
            argv = exec_argv(startup.linux_command(False, python, root))
            done = subprocess.run(argv, env={**os.environ, "SEEN": str(seen)}, capture_output=True, text=True, timeout=30)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(seen.read_text(encoding="utf-8").splitlines(),
                             [str(root.resolve()), "-m", "app.desktop", "--hidden"])

    @unittest.skipUnless(LINUX and os.path.exists(SYSTEM_PYTHON), "needs a Linux desktop's Python")
    def test_glib_reads_the_entry_as_the_specification_does(self):
        """GLib is what GNOME reads desktop entries with. Skipped where the system's Python has no GLib."""
        probe = ("import json, sys\nfrom gi.repository import GLib\nkf = GLib.KeyFile()\n"
                 "kf.load_from_file(sys.argv[1], GLib.KeyFileFlags.NONE)\n"
                 "print(json.dumps(GLib.shell_parse_argv(kf.get_string('Desktop Entry', 'Exec'))[1]))\n")
        if subprocess.run([SYSTEM_PYTHON, "-c", "from gi.repository import GLib"], capture_output=True).returncode:
            self.skipTest("the system's Python has no GLib")
        with tempfile.TemporaryDirectory() as tmp:
            root, python = f"/home/you/{ODD}/sedjem", f"/home/you/venv {ODD}/bin/python"
            entry = Entry("linux", folder=tmp, command=startup.linux_command(False, python, root))
            entry.write()
            done = subprocess.run([SYSTEM_PYTHON, "-c", probe, str(entry.file())], capture_output=True, text=True,
                                  timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            # (GLib takes the field codes out later, when it starts the program: %% is still there)
            self.assertEqual(json.loads(done.stdout), ["sh", "-c", startup.SCRIPT, "sedjem", root.replace("%", "%%"),
                                                       python.replace("%", "%%")])


class AutostartFile(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sedjem-startup-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.folder = self.tmp / "config" / "autostart"
        self.entry = Entry("linux", folder=self.folder, command='"/home/you/Sedjem/Sedjem" --hidden')

    def test_written_read_and_removed(self):
        self.assertEqual((self.entry.exists(), self.entry.read()), (False, None))
        self.entry.apply(True)
        file = self.folder / "sedjem.desktop"
        self.assertEqual(self.entry.file(), file)
        lines = file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "[Desktop Entry]")
        for line in ("Type=Application", "Name=Sedjem", 'Exec="/home/you/Sedjem/Sedjem" --hidden', "Terminal=false"):
            self.assertIn(line, lines)
        self.assertEqual(len([x for x in lines if x.startswith("Icon=")]), 1)
        self.assertEqual((self.entry.exists(), self.entry.read()), (True, '"/home/you/Sedjem/Sedjem" --hidden'))
        self.assertEqual([p.name for p in self.folder.iterdir()], ["sedjem.desktop"], "no temporary file is left")
        self.entry.apply(False)
        self.assertEqual((self.entry.exists(), file.exists()), (False, False))
        self.entry.apply(False)  # one that isn't there is no error
        self.entry.remove()

    def test_the_icon_is_the_apps_own(self):
        self.entry.write()
        self.assertIn(f"Icon={ROOT / 'app' / 'static' / 'icon-512.png'}".replace("\\", "\\\\"),
                      self.entry.file().read_text(encoding="utf-8").splitlines())
        with mock.patch.object(startup, "ROOT", self.tmp):
            self.assertEqual(startup.icon(), "audio-x-generic")

    def test_a_start_mends_an_entry_that_differs(self):
        self.entry.write()
        self.assertIs(self.entry.repair(), False, "nothing to do")
        moved = Entry("linux", folder=self.folder, command='"/home/you/Apps/Sedjem/Sedjem" --hidden')
        self.assertIs(moved.repair(), True)
        self.assertEqual(self.entry.read(), '"/home/you/Apps/Sedjem/Sedjem" --hidden')
        self.entry.file().write_text("[Desktop Entry]\nName=by hand\n", encoding="utf-8")
        self.assertIsNone(self.entry.read(), "no Exec line")
        self.assertIs(self.entry.repair(), True)
        self.entry.remove()
        self.assertIs(self.entry.repair(), True, "a missing one is written")
        self.assertTrue(self.entry.exists())

    def test_one_that_the_desktops_settings_turned_off_stays_off(self):
        self.entry.write()
        written = self.entry.file().read_text(encoding="utf-8")
        moved = Entry("linux", folder=self.folder, command='"/home/you/Apps/Sedjem/Sedjem" --hidden')
        for line in ("Hidden=true", "X-GNOME-Autostart-enabled=false", "X-GNOME-Autostart-enabled = false"):
            with self.subTest(line=line):
                off = f"{written}{line}\n"
                self.entry.file().write_text(off, encoding="utf-8")
                for entry in (self.entry, moved):
                    self.assertIs(entry.repair(), False)
                self.assertEqual(self.entry.file().read_text(encoding="utf-8"), off)
                self.entry.apply(True)  # Sedjem's own switch
                self.assertEqual(self.entry.file().read_text(encoding="utf-8"), written)
        for line in ("Hidden=false", "X-GNOME-Autostart-enabled=true"):  # on, so it is mended
            self.entry.file().write_text(f"{written}{line}\n", encoding="utf-8")
            self.assertIs(moved.repair(), True)

    def test_a_folder_whose_name_isnt_utf_8(self):
        """Python has such a name with halves of a pair, which no file in UTF-8 can hold."""
        odd = os.fsdecode(b"/home/you/S\xe9djem/Sedjem") if LINUX else "/home/you/S\udce9djem/Sedjem"
        entry = Entry("linux", folder=self.folder)
        with mock.patch.object(startup, "linux_command", lambda: startup.desktop_quote(odd)):
            with self.assertRaises(StartupError) as refused:
                entry.apply(True)
            self.assertIn("a character that a start-up entry can't have", str(refused.exception))
            self.assertIs(entry.repair(), False, "a start goes on without it")
        self.assertFalse(entry.exists())

    def test_a_folder_that_cant_be_written(self):
        self.folder.parent.mkdir(parents=True)
        self.folder.write_text("a file where the folder should be", encoding="utf-8")
        with self.assertRaises(StartupError) as refused:
            self.entry.apply(True)
        self.assertTrue(str(refused.exception).startswith("the autostart folder can't be written ("))
        self.assertNotIn(str(self.tmp), str(refused.exception), "the reason names no path")
        self.assertIs(self.entry.repair(), False, "a start goes on without it")
        self.assertIs(self.entry.exists(), False)

    def test_a_write_that_fails_leaves_no_temporary_file(self):
        with mock.patch.object(startup, "replace_file", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(StartupError) as refused:
                self.entry.write()
        self.assertEqual(str(refused.exception), "the autostart folder can't be written (Permission denied)")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_an_entry_that_cant_be_removed(self):
        self.entry.write()
        with mock.patch.object(Path, "unlink", side_effect=PermissionError(13, "Permission denied", "x")):
            with self.assertRaises(StartupError) as refused:
                self.entry.apply(False)
        self.assertEqual(str(refused.exception), "the start-up entry can't be removed (Permission denied)")
        self.assertTrue(self.entry.exists())

    def test_a_file_that_cant_be_read_counts_as_none(self):
        self.entry.write()
        self.entry.file().write_bytes(b"\xff\xfe not text")
        self.assertEqual((self.entry.exists(), self.entry.read()), (False, None))

    def test_the_folder_is_the_users_own_config_folder(self):
        self.assertEqual(startup.autostart_folder({"XDG_CONFIG_HOME": str(self.tmp)}), self.tmp / "autostart")
        home = Path.home() / ".config" / "autostart"
        self.assertEqual(startup.autostart_folder({}), home)
        self.assertEqual(startup.autostart_folder({"XDG_CONFIG_HOME": ""}), home)
        self.assertEqual(startup.autostart_folder({"XDG_CONFIG_HOME": "relative/config"}), home)
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.tmp)}):
            self.assertEqual(Entry("linux").file(), self.tmp / "autostart" / "sedjem.desktop")

    def test_the_command_is_this_installs_by_default(self):
        entry = Entry("linux", folder=self.folder)
        self.assertEqual(entry.command(), startup.linux_command())
        entry.write()
        self.assertEqual(exec_argv(entry.read()), ["sh", "-c", startup.SCRIPT, "sedjem", str(ROOT), sys.executable],
                         "the tests run from source")


class Registry:
    """A stand-in for winreg with the calls the entry uses: one key of values under the user's own hive."""
    HKEY_CURRENT_USER, KEY_QUERY_VALUE, KEY_SET_VALUE, REG_SZ = "HKCU", 1, 2, 1

    def __init__(self, key=True):
        self.keys = {("HKCU", startup.RUN_KEY): {}} if key else {}
        self.denied, self.opened = False, []

    @contextlib.contextmanager
    def OpenKey(self, root, path, reserved=0, access=1):
        self.opened.append(("open", root, path, access))
        if (root, path) not in self.keys:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        yield (root, path, access)

    @contextlib.contextmanager
    def CreateKeyEx(self, root, path, reserved=0, access=1):
        self.opened.append(("create", root, path, access))
        if self.denied:
            raise PermissionError(13, "Access is denied")
        self.keys.setdefault((root, path), {})
        yield (root, path, access)

    def SetValueEx(self, key, name, reserved, kind, value):
        assert key[2] == self.KEY_SET_VALUE
        self.keys[key[:2]][name] = (value, kind)

    def QueryValueEx(self, key, name):
        assert key[2] == self.KEY_QUERY_VALUE
        if name not in self.keys[key[:2]]:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        return self.keys[key[:2]][name]

    def DeleteValue(self, key, name):
        assert key[2] == self.KEY_SET_VALUE
        if self.denied:
            raise PermissionError(13, "Access is denied")
        if name not in self.keys[key[:2]]:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        del self.keys[key[:2]][name]


class RunValue(unittest.TestCase):
    COMMAND = r'"C:\Users\you\AppData\Local\Programs\Sedjem\Sedjem.exe" --hidden'

    def setUp(self):
        self.reg = Registry()
        self.entry = Entry("win32", registry=self.reg, command=self.COMMAND)
        self.values = self.reg.keys[("HKCU", startup.RUN_KEY)]

    def test_written_read_and_removed(self):
        self.assertEqual((self.entry.exists(), self.entry.read()), (False, None))
        self.entry.apply(True)
        self.assertEqual(self.values, {"Sedjem": (self.COMMAND, Registry.REG_SZ)})
        self.assertEqual((self.entry.exists(), self.entry.read()), (True, self.COMMAND))
        self.entry.apply(False)
        self.assertEqual((self.values, self.entry.exists()), ({}, False))
        self.entry.apply(False)  # a value that isn't there is no error
        self.assertEqual(startup.RUN_KEY, r"Software\Microsoft\Windows\CurrentVersion\Run")
        self.assertEqual({(root, path) for _, root, path, _ in self.reg.opened}, {("HKCU", startup.RUN_KEY)},
                         "only the user's own start-up entries, which need no admin rights")

    def test_other_values_of_the_key_are_left_alone(self):
        self.values["OneDrive"] = ("onedrive.exe /background", Registry.REG_SZ)
        self.entry.apply(True)
        self.entry.apply(False)
        self.assertEqual(self.values, {"OneDrive": ("onedrive.exe /background", Registry.REG_SZ)})

    def test_a_missing_key_is_made(self):
        reg = Registry(key=False)
        entry = Entry("win32", registry=reg, command=self.COMMAND)
        self.assertIs(entry.exists(), False)
        entry.remove()
        entry.write()
        self.assertEqual(entry.read(), self.COMMAND)

    def test_a_command_windows_wouldnt_run_is_refused(self):
        fits = '"C:\\' + "a" * (startup.RUN_LIMIT - 19) + '.exe" --hidden'
        self.assertEqual(len(fits), startup.RUN_LIMIT - 1)
        Entry("win32", registry=self.reg, command=fits).write()
        self.assertEqual(self.values["Sedjem"][0], fits)
        self.values.clear()
        long = Entry("win32", registry=self.reg, command=fits.replace("a.exe", "aa.exe"))
        with self.assertRaises(StartupError) as refused:
            long.write()
        self.assertIn("260 characters long", str(refused.exception))
        self.assertIn("shorter path", str(refused.exception))
        self.assertEqual(self.values, {}, "nothing was written")
        self.assertIs(long.repair(), False)

    def test_a_registry_that_refuses(self):
        self.reg.denied = True
        with self.assertRaises(StartupError) as refused:
            self.entry.apply(True)
        self.assertEqual(str(refused.exception), "Windows refused the start-up entry (Access is denied)")
        self.reg.denied = False
        self.entry.write()
        self.reg.denied = True
        with self.assertRaises(StartupError) as refused:
            self.entry.apply(False)
        self.assertEqual(str(refused.exception), "the start-up entry can't be removed (Access is denied)")
        self.assertTrue(self.entry.exists())

    def test_a_start_mends_a_value_that_differs(self):
        self.assertIs(self.entry.repair(), True, "a missing one is written")
        self.assertIs(self.entry.repair(), False)
        moved = Entry("win32", registry=self.reg, command=r'"D:\Apps\Sedjem\Sedjem.exe" --hidden')
        self.assertIs(moved.repair(), True)
        self.assertEqual(self.entry.read(), r'"D:\Apps\Sedjem\Sedjem.exe" --hidden')

    def test_a_value_of_another_kind_counts_as_none(self):
        self.values["Sedjem"] = (7, 4)
        self.assertEqual((self.entry.exists(), self.entry.read()), (False, None))

    def test_the_command_is_this_installs_by_default(self):
        entry = Entry("win32", registry=self.reg)
        self.assertEqual(entry.command(), startup.windows_command())
        self.assertTrue(entry.command().endswith('app.cmd" --hidden'), "the tests run from source")


@unittest.skipUnless(sys.platform == "win32", "the Windows registry")
class RealRunValue(unittest.TestCase):
    """The same in the registry itself, under a name of the test's own, which it takes away again."""

    def test_written_read_and_removed(self):
        entry = Entry(name=f"Sedjem-test-{os.getpid()}", command=r'"C:\nowhere\Sedjem.exe" --hidden')
        self.addCleanup(entry.remove)
        self.assertIs(entry.exists(), False)
        entry.apply(True)
        self.assertEqual((entry.exists(), entry.read()), (True, r'"C:\nowhere\Sedjem.exe" --hidden'))
        self.assertIs(entry.repair(), False)
        entry.apply(False)
        self.assertIs(entry.exists(), False)
        entry.apply(False)


class OtherSystems(unittest.TestCase):
    def test_no_entry_on_a_system_without_one(self):
        entry = Entry("darwin")
        self.assertIs(entry.exists(), False)
        self.assertIsNone(entry.read())
        with self.assertRaises(StartupError) as refused:
            entry.apply(True)
        self.assertIn("Windows and Linux only", str(refused.exception))
        entry.apply(False)
        self.assertIs(entry.repair(), False)

    def test_this_system_by_default(self):
        self.assertEqual(Entry().platform, "linux" if LINUX else sys.platform)
        with mock.patch.object(startup.sys, "platform", "linux2"):
            self.assertEqual(Entry().platform, "linux")


if __name__ == "__main__":
    unittest.main()
