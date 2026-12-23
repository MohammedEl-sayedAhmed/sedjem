"""Tests for the files that only the user may read (app/config.py, app/session.py write_private): the mode of
secrets.json and settings.json on Linux and macOS, also when an older version left them open, and on Windows, where
the mode is ignored, the access list that secrets.json really gets in the user's profile. Also the temporary files
of a stopped write, which a later save of a key deletes. remote/computers.json is checked with the rest of the pairing in
tests/test_remote.py.
Run: .venv/bin/python -m unittest tests.test_private_files -v
"""
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import config  # noqa: E402
from app.config import Config  # noqa: E402

# Who may have access to a private file on Windows besides the user: the system and the computer's administrators,
# who can take any file anyway. SDDL, the text form of an access list, writes both as two letters
EXPECTED = {"SY", "S-1-5-18", "BA", "S-1-5-32-544"}


def others(sddl, user):
    """Whom an access list (SDDL) lets in besides the user (a SID), the system and the administrators. Any access
    counts, not only reading. A file without a list is open to everyone."""
    dacl = re.search(r"D:([A-Z_]*)((?:\([^()]*\))*)", sddl)
    if not dacl or "NO_ACCESS_CONTROL" in dacl[1]:
        return ["everyone (no access list)"]
    allowed = EXPECTED | {user} | ({"LA"} if user.endswith("-500") else set())  # LA: the built-in administrator
    entries = [x.split(";") for x in re.findall(r"\(([^()]*)\)", dacl[2])]
    return [e[5] for e in entries if e[0] not in ("D", "OD", "XD") and e[5] not in allowed]  # D...: refuses access


@unittest.skipIf(os.name == "nt", "Windows ignores file modes: see WindowsAccess")
class Modes(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-private-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.addCleanup(os.umask, os.umask(0o022))  # the usual one, which leaves new files open to read
        self.cfg = Config(home=self.home)

    def save(self):
        self.cfg.save_settings(threads=1)
        self.cfg.save_key("elevenlabs", "test-key")

    def check(self):
        for path in (self.cfg.settings_path, self.cfg.secrets_path):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)
        self.assertEqual((self.cfg.setting("threads"), self.cfg.secrets()), (1, {"elevenlabs": "test-key"}))

    def test_new_files_are_private(self):
        self.save()
        self.check()
        self.assertEqual(sorted(p.name for p in self.cfg.storage.iterdir()), ["secrets.json", "settings.json"],
                         "no temporary files left")

    def test_files_left_open_become_private_at_the_next_write(self):
        self.cfg.storage.mkdir(parents=True)
        for path in (self.cfg.settings_path, self.cfg.secrets_path):
            # the file itself, and the temporary file of an older version that stopped while it wrote
            for name in (path, path.with_suffix(".tmp")):
                name.write_text("{}", encoding="utf-8")
                name.chmod(0o644)
        self.save()
        self.check()


class Leftovers(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-private-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.cfg = Config(home=self.home)

    def leave(self, name, age):
        """A file in the data folder that was written `age` seconds ago."""
        path = self.cfg.storage / name
        path.write_text('{"elevenlabs": "removed-key"}', encoding="utf-8")
        os.utime(path, (time.time() - age,) * 2)
        return path

    def test_saving_or_removing_a_key_deletes_what_a_stopped_write_left(self):
        for key in ("test-key", ""):
            with self.subTest(key=key):
                self.cfg.storage.mkdir(parents=True, exist_ok=True)
                self.leave("secrets.tmp", 120)  # an older version's
                self.leave("secrets.json.ab12cd34.tmp", 120)
                other = self.leave("settings.json.ab12cd34.tmp", 120)
                self.cfg.save_key("elevenlabs", key)
                self.assertEqual(sorted(p.name for p in self.cfg.storage.iterdir()), ["secrets.json", other.name])
                self.assertEqual(self.cfg.secrets(), {"elevenlabs": key} if key else {})

    def test_the_file_another_sedjem_is_writing_now_stays(self):
        self.cfg.storage.mkdir(parents=True)
        writing = [self.leave("secrets.tmp", 0), self.leave("secrets.json.ab12cd34.tmp", 0)]
        self.cfg.save_key("elevenlabs", "test-key")
        self.assertEqual([p.exists() for p in writing], [True, True])


class AccessLists(unittest.TestCase):
    """others(), on made-up access lists, so that the Windows check below is itself checked on every system."""
    USER = "S-1-5-21-1-2-3-1001"

    def test_the_user_the_system_and_administrators(self):
        self.assertEqual(others(f"D:AI(A;ID;FA;;;SY)(A;ID;FA;;;BA)(A;ID;FA;;;{self.USER})", self.USER), [])
        self.assertEqual(others("D:(A;;FA;;;LA)", "S-1-5-21-1-2-3-500"), [], "the built-in administrator is the user")
        self.assertEqual(others(f"D:(D;;FA;;;WD)(A;;FA;;;{self.USER})", self.USER), [], "refusing everyone lets nobody in")

    def test_anyone_else(self):
        self.assertEqual(others(f"D:AI(A;ID;0x1200a9;;;BU)(A;ID;FA;;;{self.USER})(A;ID;FR;;;WD)", self.USER), ["BU", "WD"])
        self.assertEqual(others("D:(A;;FR;;;S-1-5-21-1-2-3-1002)(A;;FA;;;LA)", self.USER), ["S-1-5-21-1-2-3-1002", "LA"])
        self.assertTrue(others("D:NO_ACCESS_CONTROL", self.USER))
        self.assertTrue(others("", self.USER), "nothing read is not a pass")


@unittest.skipUnless(os.name == "nt", "the access list of a file on Windows")
class WindowsAccess(unittest.TestCase):
    def tool(self, name, *args):
        """One of Windows' own tools, by its full path: Git's whoami comes first on the PATH in Git Bash."""
        done = subprocess.run([str(Path(os.environ["SystemRoot"]) / "System32" / name), *args], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def test_only_the_user_the_system_and_administrators_can_read_the_keys(self):
        """The installed app's data folder, in a new folder of the real %LOCALAPPDATA%, so that secrets.json gets the
        access list it gets there. The folder is made with a plain mkdir, as the app makes its own: tempfile.mkdtemp
        would give it a private list on Windows, and the check would pass whatever the profile allows."""
        local = Path(os.environ["LOCALAPPDATA"]) / f"sedjem-test-{uuid.uuid4().hex}"
        local.mkdir()
        self.addCleanup(shutil.rmtree, local, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k not in ("SEDJEM_HOME", "TAFRIGH_HOME")}
        with mock.patch.dict(os.environ, {**env, "LOCALAPPDATA": str(local)}, clear=True), \
                mock.patch.object(config, "FROZEN", True):
            cfg = Config()
        self.assertEqual(cfg.secrets_path, local / "Sedjem" / "app_data" / "secrets.json")
        cfg.save_key("elevenlabs", "test-key")
        user = re.findall(rb"S-1-[\d-]+", self.tool("whoami.exe", "/user", "/fo", "csv", "/nh"))[-1].decode()
        saved = local / "acl.txt"
        self.tool("icacls.exe", str(cfg.secrets_path), "/save", str(saved))  # the file's name, then its list as SDDL
        sddl = saved.read_bytes().decode("utf-16-le").splitlines()[1]
        shown = sddl.replace(user, "(the user)")
        print(f"\nsecrets.json in the user's profile: {shown}")  # for the test log: docs/17-threat-model.md
        self.assertEqual(others(sddl, user), [], shown)


if __name__ == "__main__":
    unittest.main()
