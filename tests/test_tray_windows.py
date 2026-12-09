"""Tests for the tray icon and the notifications on Windows (app/tray_windows.py): the real NotifyIcon on its own
thread, as far as a session with no person can check it. A real click is not possible here, so the tests run the
menu's lines with PerformClick and call the click handlers on the icon's thread. The texts are checked everywhere.
Run: .venv\\Scripts\\python -m unittest tests.test_tray_windows -v
Needs, on Windows: pythonnet (requirements-desktop.txt)
"""
import importlib.util
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import tray_windows  # noqa: E402

ICON = ROOT / "desktop" / "sedjem.ico"
WINDOWS = os.name == "nt"
HAS_CLR = WINDOWS and importlib.util.find_spec("clr") is not None


def wait_for(test, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return test()


class TextTests(unittest.TestCase):
    def test_the_tooltip_fits_in_63_characters(self):
        self.assertEqual(tray_windows.tooltip(""), "Sedjem")
        self.assertEqual(tray_windows.tooltip("Sedjem — 1 transcribing"), "Sedjem — 1 transcribing")
        self.assertEqual(tray_windows.tooltip("Sedjem\n1 transcribing, 29 waiting"), "Sedjem\n1 transcribing, 29 waiting")
        long = tray_windows.tooltip("Sedjem — " + "x" * 80)
        self.assertEqual(len(long), 63)
        self.assertTrue(long.endswith("x…"))
        # .NET counts UTF-16 code units: a character outside the BMP counts as 2
        wide = tray_windows.tooltip("\U0001F3A4" * 40)
        self.assertLessEqual(tray_windows.units(wide), 63)
        self.assertEqual(tray_windows.units("a\U0001F3A4"), 3)

    def test_the_balloon_never_has_an_empty_text(self):
        self.assertEqual(tray_windows.balloon("Lecture 3", "12 min · 2 speakers"), ("Lecture 3", "12 min · 2 speakers"))
        self.assertEqual(tray_windows.balloon("Lecture 3", ""), ("Sedjem", "Lecture 3"))
        self.assertEqual(tray_windows.balloon("", ""), ("Sedjem", "Sedjem"))
        title, text = tray_windows.balloon("t" * 100, "b" * 300)
        self.assertEqual((len(title), len(text)), (63, 255))

    def test_without_pythonnet_there_is_no_tray(self):
        with mock.patch.dict(sys.modules, {"clr": None}), mock.patch.object(tray_windows, "warn") as warned, \
                mock.patch.dict(os.environ):
            changes = []
            tray = tray_windows.Tray(ICON).start(on_change=changes.append)
            tray.set_status("Sedjem — 1 transcribing")
            tray.notify("Lecture 3", "12 min · 2 speakers", "job-1")
            tray.stop()
        self.assertFalse(tray.present)
        self.assertEqual(changes, [])
        self.assertIn("no tray", warned.call_args[0][0])


@unittest.skipUnless(HAS_CLR, "Windows with pythonnet only")
class NotifyIconTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.quiet = mock.patch.object(tray_windows, "warn", lambda text: self.events.append(("warn", text)))
        self.quiet.start()
        self.trays = []

    def tearDown(self):
        for tray in self.trays:
            tray.stop()
        self.quiet.stop()

    def tray(self, icon=ICON, **callbacks):
        tray = tray_windows.Tray(icon)
        self.trays.append(tray)
        on = {name: (lambda *a, name=name: self.events.append((name, *a)))
              for name in ("open", "quit", "click", "change")}
        on.update(callbacks)
        return tray.start(on["open"], on["quit"], on["click"], on["change"])

    def got(self, name):
        return [e[1:] for e in self.events if e[0] == name]

    def on_tray(self, tray, fn):
        """Run fn on the icon's thread, through the same queue as the other commands, and return its result."""
        done, out = threading.Event(), {}

        def run():
            try:
                out["value"] = fn()
            except Exception as e:
                out["error"] = e
            done.set()
        tray._commands.put(("call", run))
        self.assertTrue(done.wait(5), "the icon's thread did not run the command")
        if "error" in out:
            raise out["error"]
        return out.get("value")

    def test_the_icon_starts_on_its_own_thread(self):
        tray = self.tray()
        self.assertTrue(tray.present)
        self.assertEqual(self.got("change"), [(True,)])
        self.assertNotEqual(tray._ident, threading.get_ident())
        icon = tray._notify_icon
        self.assertTrue(self.on_tray(tray, lambda: icon.Visible))
        self.assertEqual(self.on_tray(tray, lambda: icon.Text), "Sedjem")
        self.assertEqual([e for e in self.events if e[0] == "warn"], [])  # the .ico file was read

    def test_a_missing_icon_file_still_gives_an_icon(self):
        tray = self.tray(icon=ROOT / "desktop" / "no-such.ico")
        self.assertTrue(tray.present)
        self.assertTrue(any(e[0] == "warn" and "no icon file" in e[1] for e in self.events))

    def test_the_tooltip_follows_the_status_and_stays_within_63(self):
        tray = self.tray()
        icon = tray._notify_icon
        tray.set_status("Sedjem\n1 transcribing, 29 waiting")
        self.assertTrue(wait_for(lambda: self.on_tray(tray, lambda: icon.Text) == "Sedjem\n1 transcribing, 29 waiting"))
        tray.set_status("Sedjem — " + "x" * 100)  # longer than .NET Framework allows: cut, not raised
        self.assertTrue(wait_for(lambda: len(self.on_tray(tray, lambda: icon.Text)) == 63))
        self.assertEqual([e for e in self.events if e[0] == "warn"], [])

    def test_the_menu_and_a_click_on_the_icon(self):
        tray = self.tray()
        Forms = tray._forms
        items = self.on_tray(tray, lambda: list(tray._notify_icon.ContextMenuStrip.Items))
        self.assertEqual([item.Text for item in items], ["Open Sedjem", "", "Quit"])
        self.assertTrue(items[0].Font.Bold)
        self.on_tray(tray, items[0].PerformClick)
        self.on_tray(tray, lambda: tray._icon_clicked(None, Forms.MouseEventArgs(Forms.MouseButtons.Left, 1, 0, 0, 0)))
        self.on_tray(tray, lambda: tray._icon_clicked(None, Forms.MouseEventArgs(Forms.MouseButtons.Right, 1, 0, 0, 0)))
        self.assertEqual(self.got("open"), [(), ()])  # a right click shows the menu and opens nothing
        self.assertEqual(self.got("quit"), [])
        self.on_tray(tray, items[2].PerformClick)
        self.assertEqual(self.got("quit"), [()])

    def test_a_notification_and_its_click(self):
        tray = self.tray()
        icon = tray._notify_icon
        self.on_tray(tray, lambda: tray._balloon_clicked(None, None))
        self.assertEqual(self.got("click"), [])  # nothing shown yet
        tray.notify("Lecture 3", "12 min · 2 speakers", "20261208-101500-ab12")
        self.assertTrue(wait_for(lambda: self.on_tray(tray, lambda: icon.BalloonTipTitle) == "Lecture 3"))
        self.assertEqual(self.on_tray(tray, lambda: icon.BalloonTipText), "12 min · 2 speakers")
        self.on_tray(tray, lambda: tray._balloon_clicked(None, None))
        self.assertEqual(self.got("click"), [("20261208-101500-ab12",)])
        tray.notify("Sedjem", "No key", None)
        self.assertTrue(wait_for(lambda: self.on_tray(tray, lambda: icon.BalloonTipText) == "No key"))
        self.on_tray(tray, lambda: tray._balloon_clicked(None, None))
        self.assertEqual(self.got("click")[1], (None,))
        self.assertEqual([e for e in self.events if e[0] == "warn"], [])

    def test_a_failing_callback_does_not_stop_the_icon(self):
        def broken():
            raise RuntimeError("the window is not ready")
        tray = self.tray(open=broken)
        items = self.on_tray(tray, lambda: list(tray._notify_icon.ContextMenuStrip.Items))
        self.on_tray(tray, items[0].PerformClick)
        self.on_tray(tray, items[2].PerformClick)
        self.assertEqual(self.got("quit"), [()])
        self.assertIn(("warn", "a callback failed (RuntimeError: the window is not ready)"), self.events)

    def test_stop_removes_the_icon_and_ends_the_thread(self):
        tray = self.tray()
        tray.stop()
        self.assertTrue(tray._ended.is_set())
        self.assertFalse(tray.present)
        tray.stop()  # again: nothing happens
        self.assertEqual(self.got("change"), [(True,)])

    def test_quit_can_stop_the_icon_from_its_own_callback(self):
        holder = {}
        tray = self.tray(quit=lambda: holder["tray"].stop())
        holder["tray"] = tray
        items = self.on_tray(tray, lambda: list(tray._notify_icon.ContextMenuStrip.Items))
        tray._commands.put(("call", items[2].PerformClick))
        self.assertTrue(tray._ended.wait(5))
        self.assertFalse(tray.present)


if __name__ == "__main__":
    unittest.main()
