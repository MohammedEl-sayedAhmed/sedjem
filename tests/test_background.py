"""Tests for the desktop app in the tray (#155, app/background.py): what the window's X does, when the window opens
again, Quit in the tray's menu, what happens without a tray, which ends of a transcription give a notification, and
the texts of the icon and the notifications. The tray, the window, the settings, the jobs and the clock are
stand-ins, so nothing here touches the desktop.
Run: .venv/bin/python -m unittest tests.test_background -v
"""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import background as B  # noqa: E402

AR = "اجتماع الفريق الأسبوعي"


class Tray:
    """A tray backend that only notes what it is asked."""

    def __init__(self, present=True):
        self.present, self.calls, self.texts, self.shown, self.stops = present, None, [], [], 0
        self.fail = set()  # the calls that raise

    def start(self, on_open, on_quit, on_click, on_change):
        if "start" in self.fail:
            raise RuntimeError("no session bus")
        self.calls = {"open": on_open, "quit": on_quit, "click": on_click, "change": on_change}

    def set_status(self, text):
        self.texts.append(text)

    def notify(self, summary, body, key):
        if "notify" in self.fail:
            raise RuntimeError("no notification server")
        self.shown.append((summary, body, key))

    def stop(self):
        self.stops += 1

    def comes(self):
        self.present = True
        self.calls["change"](True)

    def goes(self):
        self.present = False
        self.calls["change"]()  # a backend may pass the new value, or nothing


class Window:
    """A window that notes what it is asked. can_show, can_activate: what its calls answer."""

    def __init__(self):
        self.calls, self.can_show, self.can_activate = [], True, True

    def show(self, job=None):
        self.calls.append(("show", job))
        return self.can_show

    def activate(self, job=None):
        self.calls.append(("activate", job))
        return self.can_activate

    def hide(self):
        self.calls.append(("hide",))


class Timers:
    """The clock: each timer waits until a test fires it."""

    def __init__(self):
        self.all = []

    def __call__(self, seconds, fn):
        t = Timer(seconds, fn)
        self.all.append(t)
        return t

    def waiting(self, seconds):
        return [t for t in self.all if t.seconds == seconds and not t.cancelled and not t.fired]

    def fire(self, seconds):
        (t,) = self.waiting(seconds)
        t.fired = True
        t.fn()


class Timer:
    def __init__(self, seconds, fn):
        self.seconds, self.fn, self.cancelled, self.fired = seconds, fn, False, False

    def cancel(self):
        self.cancelled = True


def job(n, status="done", **extra):
    return {"id": f"20261209-1000{n:02d}-ab{n:02d}", "title": f"Lecture {n}", "status": status, "audio_s": 2880,
            "created": f"2026-12-09T10:00:{n:02d}+00:00", **extra}


class Case(unittest.TestCase):
    system = "linux"

    def setUp(self):
        self.tray, self.window, self.timers = Tray(), Window(), Timers()
        self.settings = {"notifications": True, "close_to_tray": True, "tray_notice_shown": True}
        self.jobs, self.asked, self.quits, self.locked = [], [], [], False
        self.c = B.Controller(self.tray, self.window, settings=lambda: dict(self.settings),
                              save=self.settings.update, jobs=lambda: list(self.jobs),
                              ask_quit=lambda: self.asked.append(1), on_quit=lambda: self.quits.append(1),
                              locked=lambda: self.locked, timer=self.timers, system=self.system)
        errors = io.StringIO()  # the failures a test makes on purpose are reported on stderr
        stack = contextlib.ExitStack()
        stack.enter_context(contextlib.redirect_stderr(errors))
        self.addCleanup(stack.close)
        self.errors = errors

    def hidden(self):
        """Started, then closed to the tray."""
        self.c.start()
        self.assertFalse(self.c.closing())
        self.window.calls.clear()
        return self.c


class Start(Case):
    def test_a_normal_start_counts_the_window_as_shown(self):
        self.c.start()
        self.assertEqual(self.c.state, B.SHOWN)
        self.assertEqual(set(self.tray.calls), {"open", "quit", "click", "change"})
        self.assertEqual(self.tray.texts, ["Sedjem"])
        self.assertEqual(self.window.calls, [], "the desktop app opens its window itself")
        self.assertEqual(self.timers.waiting(B.START_WAIT), [])
        self.assertIs(self.c.tray, True)

    def test_a_hidden_start_opens_no_window_while_a_tray_exists(self):
        self.c.start(hidden=True)
        self.assertEqual((self.c.state, self.window.calls), (B.NONE, []))
        self.assertEqual(self.timers.waiting(B.START_WAIT), [])

    def test_a_hidden_start_waits_for_a_tray_that_comes_late(self):
        self.tray.present = False
        self.c.start(hidden=True)
        self.assertEqual(len(self.timers.waiting(B.START_WAIT)), 1)
        self.tray.comes()
        self.assertEqual(self.timers.waiting(B.START_WAIT), [])
        self.assertEqual((self.c.state, self.window.calls), (B.NONE, []))

    def test_a_hidden_start_without_a_tray_opens_the_window_after_30_seconds(self):
        self.tray.present = False
        self.locked = True  # not asked at the start
        self.c.start(hidden=True)
        self.assertEqual(B.START_WAIT, 30)
        self.timers.fire(B.START_WAIT)
        self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("show", None)]))

    def test_a_backend_that_fails_to_start_counts_as_no_tray(self):
        self.tray.fail.add("start")
        self.c.start()
        self.assertIs(self.c.tray, False)
        self.assertEqual(self.tray.texts, [])
        self.assertTrue(self.c.closing(), "the X quits, as without a tray")
        self.assertIn("no session bus", self.errors.getvalue())

    def test_a_backend_that_cant_say_counts_as_no_tray(self):
        class Broken(Tray):
            present = property(lambda self: 1 / 0, lambda self, value: None)

        self.c.backend = Broken()
        self.assertIs(self.c.tray, False)


class Close(Case):
    def test_with_a_tray_the_window_is_hidden_and_sedjem_keeps_running(self):
        self.c.start()
        self.assertIs(self.c.closing(), False)
        self.assertEqual((self.c.state, self.window.calls), (B.HIDDEN, [("hide",)]))
        self.assertEqual((self.quits, self.tray.stops, self.c.quitting), ([], 0, False))

    def test_without_a_tray_it_quits_as_before(self):
        self.tray.present = False
        self.c.start()
        self.assertIs(self.c.closing(), True)
        self.assertEqual(self.window.calls, [], "nothing is hidden: the close goes on")
        self.assertEqual((self.c.quitting, self.tray.stops), (True, 1))
        self.assertEqual(self.tray.shown, [])

    def test_with_the_switch_off_it_quits_as_before(self):
        self.settings["close_to_tray"] = False
        self.c.start()
        self.assertIs(self.c.closing(), True)
        self.assertEqual((self.window.calls, self.c.quitting), ([], True))

    def test_a_close_by_the_system_always_goes_on(self):
        self.c.start()
        self.assertIs(self.c.closing(user=False), True)
        self.assertEqual(self.window.calls, [], "nothing is hidden")

    def test_a_shutdown_that_is_stopped_leaves_everything_working(self):
        """Windows asks every window first, and another program can say no: Sedjem's window then stays open."""
        self.c.start()
        self.c.closing(user=False)
        self.assertEqual((self.c.quitting, self.tray.stops, self.c.tray), (False, 0, True))
        self.assertIs(self.c.closing(), False, "the X hides it")
        self.assertIs(self.c.open(), True)
        self.c.quit()
        self.assertEqual(self.quits, [1])

    def test_the_first_close_says_that_sedjem_still_runs_once(self):
        self.settings["tray_notice_shown"] = False
        self.c.start()
        self.c.closing()
        self.assertEqual(self.tray.shown, [("Sedjem is still running", "Transcriptions keep going. Click its icon in "
                                           "the top bar to open Sedjem or quit.", None)])
        self.assertIs(self.settings["tray_notice_shown"], True)
        self.c.open()
        self.c.closing()
        self.assertEqual(len(self.tray.shown), 1)

    def test_the_first_notice_shows_with_notifications_off(self):
        self.settings.update(tray_notice_shown=False, notifications=False)
        self.c.start()
        self.c.closing()
        self.assertEqual([s for s, _, _ in self.tray.shown], ["Sedjem is still running"])

    def test_a_notice_that_couldnt_show_is_tried_at_the_next_close(self):
        self.settings["tray_notice_shown"] = False
        self.tray.fail.add("notify")
        self.c.start()
        self.assertIs(self.c.closing(), False)
        self.assertIs(self.settings["tray_notice_shown"], False)
        self.tray.fail.clear()
        self.c.open()
        self.c.closing()
        self.assertEqual(len(self.tray.shown), 1)

    def test_a_settings_file_that_cant_be_read_keeps_the_defaults(self):
        self.c.settings = lambda: 1 / 0
        self.c.start()
        self.assertIs(self.c.closing(), False, "close_to_tray is on by default")
        self.assertEqual(len(self.tray.shown), 1, "and the notice counts as not shown yet")


class WindowsNotice(Case):
    system = "windows"

    def test_the_notice_names_the_arrow_beside_the_clock(self):
        self.settings["tray_notice_shown"] = False
        self.c.start()
        self.c.closing()
        self.assertEqual(self.tray.shown, [("Sedjem is still running", "Transcriptions keep going. Its icon is beside "
                                           "the clock, or under ^. Right-click it to quit.", None)])


class Open(Case):
    def test_a_click_on_the_icon_shows_the_hidden_window(self):
        self.hidden()
        self.assertIs(self.tray.calls["open"](), True)
        self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("show", None)]))

    def test_it_opens_the_window_that_a_hidden_start_never_opened(self):
        self.c.start(hidden=True)
        self.c.open()
        self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("show", None)]))

    def test_a_shown_window_comes_to_the_front(self):
        self.c.start()
        self.assertIs(self.c.open(), True)
        self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("activate", None)]))

    def test_a_window_that_sedjem_cant_see_is_left_alone(self):
        """A browser tab: activate answers False, so a second start opens a tab of its own (POST /api/show)."""
        self.c.start()
        self.window.can_activate = False
        self.assertIs(self.c.open(), False)
        self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("activate", None)]))

    def test_the_icon_opens_one_more_when_the_open_one_cant_come_to_the_front(self):
        """A browser's window behind others: a click that does nothing looks broken."""
        self.window.can_activate = False
        with mock.patch.object(B.time, "monotonic", return_value=100.0) as clock:
            self.c.start()
            clock.return_value += B.JUST_OPENED
            self.assertIs(self.tray.calls["open"](), True)
            self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("activate", None), ("show", None)]))

    def test_the_icon_opens_no_other_when_the_open_one_comes_to_the_front(self):
        with mock.patch.object(B.time, "monotonic", return_value=100.0) as clock:
            self.c.start()
            clock.return_value += 3600
            self.assertIs(self.tray.calls["open"](), True)
        self.assertEqual(self.window.calls, [("activate", None)])

    def test_a_double_click_opens_one_window(self):
        """Some trays pass each click of the two on, and a browser takes a moment to show."""
        self.window.can_activate = False
        with mock.patch.object(B.time, "monotonic", return_value=100.0) as clock:
            self.hidden()
            clock.return_value += 3600
            self.tray.calls["open"]()
            clock.return_value += 0.2
            self.assertIs(self.tray.calls["open"](), False)
            self.assertEqual(self.window.calls, [("show", None), ("activate", None)])
            clock.return_value += B.JUST_OPENED  # and one more window counts as just opened too
            self.tray.calls["open"]()
            self.tray.calls["open"]()
        self.assertEqual(self.window.calls.count(("show", None)), 2)

    def test_the_icon_asks_once_for_a_hidden_window_that_cant_open(self):
        self.hidden()
        self.window.can_show = False
        self.assertIs(self.tray.calls["open"](), False)
        self.assertEqual((self.c.state, self.window.calls), (B.HIDDEN, [("show", None)]))

    def test_a_click_on_a_notification_opens_its_transcription(self):
        self.hidden()
        jid = job(3)["id"]
        self.tray.calls["click"](jid)
        self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("show", jid)]))
        self.tray.calls["click"](jid)
        self.assertEqual(self.window.calls[-1], ("activate", jid))

    def test_a_notification_without_a_transcription_opens_the_window(self):
        for key in (None, "", "../../etc", "20261209-100003-ab03/x", 7, "javascript:alert(1)"):
            with self.subTest(key=key):
                self.hidden()
                self.tray.calls["click"](key)
                self.assertEqual(self.window.calls, [("show", None)])

    def test_a_window_that_cant_open_stays_hidden(self):
        self.hidden()
        self.window.can_show = False
        self.assertIs(self.c.open(), False)
        self.assertEqual(self.c.state, B.HIDDEN)
        self.window.show = lambda job=None: 1 / 0
        self.assertIs(self.c.open(), False)
        self.assertEqual(self.c.state, B.HIDDEN)


class Quit(Case):
    def test_quit_in_the_tray_quits_at_once_when_nothing_runs(self):
        self.jobs[:] = [job(1), job(2, "failed")]
        self.hidden()
        self.tray.calls["quit"]()
        self.assertEqual(self.quits, [], "not on the tray's own thread")
        self.timers.fire(0)
        self.assertEqual((self.quits, self.tray.stops, self.c.quitting), ([1], 1, True))
        self.assertEqual((self.asked, self.window.calls), ([], []))

    def test_quit_asks_while_a_job_for_another_computer_runs(self):
        self.jobs[:] = [job(1), job(2, "running", served={"client": "c1", "name": "laptop"})]
        self.hidden()
        self.tray.calls["quit"]()
        self.assertEqual((self.asked, self.window.calls, self.quits), ([1], [("show", None)], []))
        self.assertEqual(self.c.status, "Sedjem — 1 transcribing")

    def test_closing_goes_on_once_sedjem_quits(self):
        """Quit closes the window, and that close comes back through closing(): it must not hide the window."""
        self.c.start()
        self.c.quit()
        self.assertIs(self.c.closing(), True)
        self.assertEqual((self.window.calls, self.quits), ([], [1]))

    def test_quit_is_done_once(self):
        self.c.start()
        self.c.quit()
        self.c.quit()
        self.c.stop()
        self.assertEqual((self.quits, self.tray.stops), ([1], 1))

    def test_quit_in_the_tray_asks_first_while_transcriptions_run(self):
        for status in ("running", "queued", "preparing"):
            with self.subTest(status=status):
                self.setUp()
                self.jobs[:] = [job(1), job(2, status)]
                self.hidden()
                self.tray.calls["quit"]()
                self.assertEqual((self.asked, self.window.calls), ([1], [("show", None)]))
                self.assertEqual((self.c.state, self.quits, self.c.quitting), (B.SHOWN, [], False))
                self.assertEqual(self.timers.waiting(0), [])

    def test_the_question_gets_a_window_that_sedjem_can_see(self):
        """Its window is a browser tab, which may be closed: one more opens for the question."""
        self.jobs[:] = [job(1, "running")]
        self.c.start()
        self.window.can_activate = False
        self.tray.calls["quit"]()
        self.assertEqual((self.asked, self.window.calls), ([1], [("activate", None), ("show", None)]))
        self.assertEqual(self.quits, [])

    def test_quit_in_the_tray_quits_when_no_window_can_ask(self):
        self.jobs[:] = [job(1, "running")]
        self.hidden()
        self.window.can_show = False
        self.tray.calls["quit"]()
        self.timers.fire(0)
        self.assertEqual(self.quits, [1])

    def test_nothing_opens_or_notifies_after_quit(self):
        self.hidden()
        self.c.quit()
        self.assertIs(self.c.open(), False)
        self.c.job_ended(job(1))
        self.assertEqual((self.window.calls, self.tray.shown), ([], []))
        self.assertEqual([t for t in self.timers.all if not t.cancelled and not t.fired], [])

    def test_a_quit_that_fails_is_reported_not_raised(self):
        self.c.on_quit = lambda: 1 / 0
        self.tray.stop = lambda: 1 / 0
        self.c.start()
        self.c.quit()
        self.assertIn("ZeroDivisionError", self.errors.getvalue())


class NoTray(Case):
    def test_the_tray_goes_away_while_the_window_is_hidden(self):
        self.hidden()
        self.tray.goes()
        self.assertEqual(B.GONE_WAIT, 120)
        self.assertEqual(len(self.timers.waiting(B.GONE_WAIT)), 1)
        self.assertEqual(self.window.calls, [], "it keeps running")
        self.timers.fire(B.GONE_WAIT)
        self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("show", None)]))

    def test_the_tray_comes_back_in_time(self):
        self.jobs[:] = [job(1, "running")]
        self.hidden()
        self.tray.goes()
        before = len(self.tray.texts)
        self.tray.comes()
        self.assertEqual(self.timers.waiting(B.GONE_WAIT), [])
        self.assertEqual(self.tray.texts[before:], ["Sedjem — 1 transcribing"], "the new icon gets its text")
        self.assertEqual((self.c.state, self.window.calls), (B.HIDDEN, []))

    def test_a_locked_screen_keeps_the_window_closed(self):
        self.hidden()
        self.tray.goes()
        self.locked = True
        self.timers.fire(B.GONE_WAIT)
        self.assertEqual((self.c.state, self.window.calls), (B.HIDDEN, []))
        self.locked = False
        self.timers.fire(B.GONE_WAIT)  # it looks again
        self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("show", None)]))

    def test_a_lock_check_that_fails_counts_as_not_locked(self):
        self.hidden()
        self.c.locked = lambda: 1 / 0
        self.tray.goes()
        self.timers.fire(B.GONE_WAIT)
        self.assertEqual(self.c.state, B.SHOWN)

    def test_a_window_that_cant_open_is_tried_again(self):
        self.hidden()
        self.window.can_show = False
        self.tray.goes()
        self.timers.fire(B.GONE_WAIT)
        self.assertEqual(self.c.state, B.HIDDEN)
        self.assertEqual(len(self.timers.waiting(B.GONE_WAIT)), 1)

    def test_a_shown_window_needs_no_tray(self):
        self.c.start()
        self.tray.goes()
        self.assertEqual(self.timers.waiting(B.GONE_WAIT), [])
        self.assertIs(self.c.closing(), True, "and its X quits")

    def test_the_tray_goes_away_after_a_hidden_start(self):
        self.c.start(hidden=True)
        self.tray.goes()
        self.timers.fire(B.GONE_WAIT)
        self.assertEqual((self.c.state, self.window.calls), (B.SHOWN, [("show", None)]))

    def test_opening_the_window_ends_the_wait(self):
        self.hidden()
        self.tray.goes()
        self.c.open()
        self.assertEqual(self.timers.waiting(B.GONE_WAIT), [])


class Status(Case):
    def test_the_icon_says_how_many_run_and_wait(self):
        self.c.start()
        self.jobs[:] = [job(1, "running")]
        self.timers.fire(B.IDLE_EVERY)
        self.jobs[:] = [job(1, "running"), job(2, "queued"), job(3, "preparing"), job(4, "done")]
        self.timers.fire(B.BUSY_EVERY)
        self.timers.fire(B.BUSY_EVERY)  # nothing changed: the icon isn't told again
        self.jobs[:] = [job(4, "done")]
        self.timers.fire(B.BUSY_EVERY)
        self.assertEqual(self.tray.texts, ["Sedjem", "Sedjem — 1 transcribing", "Sedjem\n1 transcribing, 2 waiting",
                                           "Sedjem"])
        self.assertEqual(len(self.timers.waiting(B.IDLE_EVERY)), 1, "and it looks less often again")

    def test_a_job_that_ends_changes_it_at_once(self):
        self.jobs[:] = [job(1, "running")]
        self.c.start()
        self.jobs[:] = [job(1, "done")]
        self.c.job_ended(self.jobs[0])
        self.assertEqual(self.tray.texts, ["Sedjem — 1 transcribing", "Sedjem"])

    def test_without_a_tray_the_text_waits_for_one(self):
        self.tray.present = False
        self.jobs[:] = [job(1, "running")]
        self.c.start()
        self.assertEqual(self.tray.texts, [])
        self.tray.comes()
        self.assertEqual(self.tray.texts, ["Sedjem — 1 transcribing"])

    def test_jobs_that_cant_be_read_count_as_none(self):
        self.c.jobs = lambda: 1 / 0
        self.c.start()
        self.assertEqual(self.tray.texts, ["Sedjem"])

    def test_a_backend_that_fails_stops_nothing(self):
        self.tray.set_status = lambda text: 1 / 0
        self.c.start()
        self.assertEqual(len(self.timers.waiting(B.IDLE_EVERY)), 1)


class RealClock(unittest.TestCase):
    def test_the_default_timer_calls_later_on_a_thread_that_never_holds_the_app(self):
        import threading
        called = threading.Event()
        t = B._timer(0.01, called.set)
        self.assertTrue(t.daemon)
        self.assertTrue(called.wait(5))
        waits = B._timer(60, called.set)
        waits.cancel()
        waits.join(5)
        self.assertFalse(waits.is_alive())


class Texts(unittest.TestCase):
    def test_the_tooltip(self):
        self.assertEqual(B.status_text(0, 0), "Sedjem")
        self.assertEqual(B.status_text(1, 0), "Sedjem — 1 transcribing")
        self.assertEqual(B.status_text(1, 29), "Sedjem\n1 transcribing, 29 waiting")
        self.assertEqual(B.status_text(0, 3), "Sedjem — 3 waiting")

    def test_the_tooltip_always_fits_windows(self):
        for running in (0, 1, 7, 99999, 10 ** 12, 10 ** 40):
            for waiting in (0, 1, 30, 99999, 10 ** 12, 10 ** 40):
                with self.subTest(running=running, waiting=waiting):
                    self.assertLessEqual(B.units(B.status_text(running, waiting)), 63)
        self.assertEqual(B.status_text(10 ** 40, 10 ** 40), "Sedjem", "a text that can't fit is left out")

    def test_counts(self):
        jobs = [job(1, "running"), job(2, "queued"), job(3, "preparing"), job(4, "done"), job(5, "failed"),
                job(6, "cancelled"), job(7, "interrupted"), None, "x"]
        self.assertEqual(B.counts(jobs), (1, 2))

    def test_clip(self):
        self.assertEqual(B.clip("Lecture 3", 63), "Lecture 3")
        self.assertEqual(B.clip("  two\nlines\t here ", 63), "two lines here")
        long = "Weekly planning meeting with the whole platform team and guests from design"
        self.assertEqual(B.clip(long, 63), "Weekly planning meeting with the whole platform team and guest…")
        self.assertEqual(B.units(B.clip(long, 63)), 63)
        self.assertEqual(B.clip(AR, 63), AR)
        self.assertEqual(B.clip(AR * 4, 20), "اجتماع الفريق الأسب…")
        self.assertEqual(B.units(B.clip("🎙" * 40, 63)), 63, "an emoji is two units on Windows")
        self.assertEqual(B.clip("🎙" * 40, 63), "🎙" * 31 + "…")

    def test_a_finished_transcription(self):
        lines = [{"speaker": "1"}, {"speaker": "2"}, {"speaker": "1"}, {"speaker": "3"}, {"speaker": None}]
        self.assertEqual(B.finished_text(job(3), lines), ("Lecture 3", "Transcribed · 48 min · 3 speakers"))
        self.assertEqual(B.finished_text(job(3, title=AR), lines[:1]), (AR, "Transcribed · 48 min · 1 speaker"))
        self.assertEqual(B.finished_text(job(3), None), ("Lecture 3", "Transcribed · 48 min"))
        self.assertEqual(B.finished_text(job(3, audio_s=None), [{"speaker": None}]), ("Lecture 3", "Transcribed"))
        self.assertEqual(B.finished_text({"status": "done"})[0], "Untitled")
        self.assertEqual(B.finished_text(job(3, title="   "))[0], "Untitled")

    def test_a_recordings_length(self):
        for seconds, text in ((20, "under 1 min"), (60, "1 min"), (2880, "48 min"), (3570, "1 h"), (3900, "1 h 05 min"),
                              (7200, "2 h"), (9000.4, "2 h 30 min"), (0, None), (-5, None), (None, None), ("60", None),
                              (True, None)):
            with self.subTest(seconds=seconds):
                self.assertEqual(B.length_text(seconds), text)

    def test_the_title_never_names_the_file(self):
        j = job(3, source_name="private-meeting.m4a", source_path="/home/you/recordings/private-meeting.m4a")
        for summary, body in (B.finished_text(j), B.failed_text(j, "model"), B.cancelled_text(j)):
            self.assertEqual(summary, "Lecture 3")
            self.assertNotIn("private-meeting", body)
            self.assertNotIn("/home", body)

    def test_a_long_title_is_cut_for_windows(self):
        summary, _ = B.finished_text(job(3, title="x" * 300))
        self.assertEqual((B.units(summary), summary[-1]), (63, "…"))

    def test_a_failure_says_why_in_a_few_words(self):
        for error, body in (
                ("the model process was stopped (signal 9; out of memory?)\nTraceback (most recent call last):",
                 "Failed: the model process was stopped (signal 9; out of memory?)"),
                ("no API key for ElevenLabs: add it in Settings", "Failed: no API key for ElevenLabs: add it in Settings."),
                ("the file has no audio track", "Failed: the file has no audio track."),
                ("  the   recording\tis missing  ", "Failed: the recording is missing.")):
            with self.subTest(error=error):
                self.assertEqual(B.failed_text(job(3, "failed", error=error), "model"), ("Lecture 3", body))

    def test_a_failure_never_shows_a_path_an_address_or_a_key(self):
        secret = "sk-proj-4fJ9xQ2mB7nK1pL8"
        for error in ("could not read the recording: [Errno 2] No such file or directory: '/home/you/meeting.m4a'",
                      r"could not read the recording: C:\Users\you\Documents\meeting.m4a",
                      "could not read the recording: meeting.m4a is damaged",
                      "ElevenLabs: HTTP 401 — see https://example.com/keys",
                      f"OpenAI: HTTP 401 — Incorrect API key provided: {secret}",
                      "Deepgram: HTTP 403 — token " + "a1" * 20,
                      "could not reach api.example.com",
                      "write to you@example.com for help",
                      "~ is not a folder",
                      "office-pc is at 203.0.113.5, which isn't a private address on your network",
                      "no answer from localhost:8080", "no answer from office-pc:8080", "no route to fe80::1",
                      "no route to 2001:db8:0:1:0:0:0:7", "no answer from office-pc.internal",
                      "lecture.3gp is damaged", "Lecture.3GP is damaged", "lecture.3g2 is damaged",
                      "it stopped " + "for a long time " * 20):
            with self.subTest(error=error):
                summary, body = B.failed_text(job(3, "failed", error=error), "hosted")
                self.assertEqual((summary, body), ("Lecture 3", "Failed: the service returned no transcript."))

    def test_times_and_numbers_in_a_reason_are_shown(self):
        for error in ("the recording ends at 12:30", "it stopped at 00:12:30", "it needs 2.5 GB and 1.2 GB are free",
                      "ElevenLabs: HTTP 401 — the API key was rejected"):
            with self.subTest(error=error):
                self.assertTrue(B.failed_text(job(3, "failed", error=error), "hosted")[1].startswith(f"Failed: {error}"))

    def test_a_title_has_no_control_characters(self):
        """A NUL would make the bus close the connection, and the tray with it."""
        self.assertEqual(B.title_of(job(3, title="Lec\0ture\x1b 3\x7f\ud800")), "Lec ture 3")
        self.assertEqual(B.title_of(job(3, title="\0")), "Untitled")
        self.assertEqual(B.title_of(job(3, title=AR)), AR)

    def test_a_failure_without_a_reason(self):
        failed = job(3, "failed")
        self.assertEqual(B.failed_text(failed, "read")[1], "Failed: the recording couldn't be read.")
        self.assertEqual(B.failed_text(failed, "download")[1], "Failed: the download didn't work.")
        self.assertEqual(B.failed_text(failed, "model")[1], "Failed: the model stopped with an error.")
        self.assertEqual(B.failed_text(failed, None)[1], "Failed")
        self.assertEqual(B.failed_text(job(3, "failed", error="/tmp/x"), "elsewhere")[1], "Failed")

    def test_a_cancelled_transcription(self):
        self.assertEqual(B.cancelled_text(job(3, "cancelled")), ("Lecture 3", "Cancelled"))

    def test_a_course(self):
        self.assertEqual(B.course_text("Computer Networks", 28, 2),
                         ("Computer Networks", "Course finished · 28 lectures transcribed, 2 failed"))
        self.assertEqual(B.course_text("Computer Networks", 30)[1], "Course finished · 30 lectures transcribed")
        self.assertEqual(B.course_text(AR, 1, 0, 2), (AR, "Course finished · 1 lecture transcribed, 2 cancelled"))
        self.assertEqual(B.course_text(None, 0, 3, 1), ("Course", "Course finished · 0 lectures transcribed, 3 failed, "
                                                        "1 cancelled"))

    def test_every_fixed_text_fits_a_windows_notification(self):
        for system in ("windows", "linux"):
            summary, body = B.notice_text(system)
            self.assertLessEqual(B.units(summary), B.TITLE_LIMIT)
            self.assertLessEqual(B.units(body), B.BODY_LIMIT)
        self.assertLessEqual(B.units(B.failed_text(job(3, "failed", error="e" * 119 + "."), "model")[1]), B.BODY_LIMIT)

    def test_the_first_lecture(self):
        lectures = [job(5, course={"id": "c", "index": 3}), job(4, course={"id": "c", "index": 1}),
                    job(2, course={"id": "c", "index": 1}), job(9, course={"id": "c"})]
        self.assertEqual(B.first_lecture(lectures)["id"], job(2)["id"], "of a lecture run twice, the older one")


class Notifications(Case):
    def lines(self, n):
        return [{"speaker": str(i + 1), "text": "x"} for i in range(n)]

    def test_a_finished_one_while_the_window_is_hidden(self):
        self.hidden()
        j = job(3)
        self.c.job_ended(j, self.lines(3))
        self.assertEqual(self.tray.shown, [("Lecture 3", "Transcribed · 48 min · 3 speakers", j["id"])])

    def test_a_failed_and_a_cancelled_one(self):
        self.hidden()
        failed, cancelled = job(3, "failed", error="the file has no audio track"), job(4, "running")
        self.c.job_ended(failed, None, "read")
        self.c.job_ended(cancelled, None, "cancelled")  # cancelled while its model ran: it still says running
        self.c.job_ended(job(5, "cancelled"), None, "cancelled")
        self.assertEqual(self.tray.shown, [("Lecture 3", "Failed: the file has no audio track.", failed["id"]),
                                           ("Lecture 4", "Cancelled", cancelled["id"]),
                                           ("Lecture 5", "Cancelled", job(5)["id"])])

    def test_after_a_hidden_start(self):
        self.c.start(hidden=True)
        self.c.job_ended(job(3))
        self.assertEqual(len(self.tray.shown), 1)

    def test_none_while_the_window_is_shown(self):
        """A minimised window counts as shown: only the X, or a hidden start, hides it."""
        self.c.start()
        for j, stage in ((job(1), None), (job(2, "failed"), "model"), (job(3, "running"), "cancelled")):
            self.c.job_ended(j, None, stage)
        self.assertEqual(self.tray.shown, [])
        self.c.closing()
        self.c.open()
        self.c.job_ended(job(4))
        self.assertEqual(self.tray.shown, [])

    def test_none_with_notifications_off(self):
        self.settings["notifications"] = False
        self.hidden()
        self.c.job_ended(job(3))
        self.assertEqual(self.tray.shown, [])

    def test_none_for_a_job_an_assistant_started(self):
        self.hidden()
        for j, stage in ((job(1, assistant={"client": "Claude"}), None),
                         (job(2, "failed", assistant={"client": "Claude"}), "model"),
                         (job(3, "running", assistant={"client": "Claude"}), "cancelled")):
            self.c.job_ended(j, None, stage)
        self.assertEqual(self.tray.shown, [])

    def test_one_for_a_job_run_for_another_computer(self):
        """It isn't in the library, so its click opens the window, not a page."""
        self.hidden()
        served = {"client": "0123456789ab", "name": "Laptop"}
        self.c.job_ended(job(3, title="From Laptop", served=served), self.lines(2))
        self.c.job_ended(job(4, "failed", title="From Laptop", served=served), None, "model")
        self.c.job_ended(job(5, "running", title="From Laptop", served=served, course={"id": "c"}), None, "cancelled")
        self.assertEqual(self.tray.shown, [("From Laptop", "Transcribed · 48 min · 2 speakers", None),
                                           ("From Laptop", "Failed: the model stopped with an error.", None),
                                           ("From Laptop", "Cancelled", None)])

    def test_one_for_a_job_sent_to_another_computer(self):
        self.hidden()
        j = job(3, kind="remote", remote={"id": "0123456789ab", "name": "Desktop"})
        self.c.job_ended(j, self.lines(1))
        self.assertEqual(self.tray.shown, [("Lecture 3", "Transcribed · 48 min · 1 speaker", j["id"])])

    def test_none_for_what_isnt_an_end(self):
        self.hidden()
        for j in (None, "x", job(1, "running"), job(2, "interrupted"), job(3, "queued")):
            self.c.job_ended(j)
        self.assertEqual(self.tray.shown, [])

    def test_it_never_raises_into_the_thread_that_runs_the_jobs(self):
        self.hidden()
        self.tray.fail.add("notify")
        self.c.job_ended(job(3))
        self.c.jobs = lambda: 1 / 0
        self.c.job_ended(job(4, course={"id": "c", "index": 1}))
        self.c.settings = lambda: 1 / 0
        self.c.job_ended(job(5))
        self.tray.fail.clear()
        self.c.notify = lambda *a: 1 / 0
        self.c.job_ended(job(6))
        self.assertIn("a job's end failed", self.errors.getvalue())


class Courses(Case):
    def course(self, n, status="queued", **extra):
        return job(n, status, course={"id": "PL123", "title": "Computer Networks", "index": n, "count": 3}, **extra)

    def end(self, n, status="done", stage=None):
        """Lecture n ends: the store has its new status, then the runner tells of it."""
        self.jobs[:] = [self.course(n, status) if j["id"] == job(n)["id"] else j for j in self.jobs]
        self.c.job_ended(next(j for j in self.jobs if j["id"] == job(n)["id"]), None, stage)

    def wait(self):
        """The moment after a lecture's end is over, for each course that waits."""
        for t in self.timers.waiting(B.COURSE_WAIT):
            t.fired = True
            t.fn()

    def test_one_notification_when_the_last_lecture_ends(self):
        self.jobs[:] = [self.course(3), self.course(1, "running"), self.course(2)]
        self.hidden()
        self.end(1)
        self.end(2, "failed", "model")
        self.wait()
        self.assertEqual(self.tray.shown, [])
        self.end(3)
        self.wait()
        self.assertEqual(self.tray.shown, [("Computer Networks", "Course finished · 2 lectures transcribed, 1 failed",
                                            job(1)["id"])])
        self.assertEqual((self.c.courses, self.timers.waiting(B.COURSE_WAIT)), ({}, []))

    def test_two_lectures_that_end_at_the_same_moment_give_one(self):
        """On two queues, as one run here and one by a hosted service: the store has both ends before either is told."""
        self.jobs[:] = [self.course(1, "done"), self.course(2, "done")]
        self.hidden()
        self.c.job_ended(self.jobs[0])
        self.c.job_ended(self.jobs[1])
        self.wait()
        self.assertEqual(self.tray.shown, [("Computer Networks", "Course finished · 2 lectures transcribed", job(1)["id"])])

    def test_a_lecture_tried_again_holds_the_course_and_counts_once(self):
        """Try again on a recording that couldn't be read starts the same job (app/server.py retry_job)."""
        self.jobs[:] = [self.course(1), self.course(2, "running")]
        self.hidden()
        self.end(1, "failed", "read")
        self.jobs[0] = self.course(1, "preparing")
        self.end(2)
        self.wait()
        self.assertEqual(self.tray.shown, [], "it still waits")
        self.end(1)
        self.wait()
        self.assertEqual([b for _, b, _ in self.tray.shown], ["Course finished · 2 lectures transcribed"])

    def test_quit_right_after_the_last_lecture_tells_nothing(self):
        self.jobs[:] = [self.course(1, "done")]
        self.hidden()
        self.c.job_ended(self.jobs[0])
        self.c.quit()
        self.assertEqual((self.timers.waiting(B.COURSE_WAIT), self.tray.shown), ([], []))

    def test_its_click_opens_the_first_lecture(self):
        self.jobs[:] = [self.course(2, "running"), self.course(3)]
        self.jobs.append(self.course(1, "done"))  # transcribed last week
        self.hidden()
        self.end(2)
        self.end(3)
        self.wait()
        (_, body, key), = self.tray.shown
        self.assertEqual((body, key), ("Course finished · 2 lectures transcribed", job(1)["id"]))
        self.tray.calls["click"](key)
        self.assertEqual(self.window.calls, [("show", job(1)["id"])])

    def test_a_lecture_cancelled_while_its_model_ran_doesnt_hold_the_course(self):
        self.jobs[:] = [self.course(1, "running"), self.course(2)]
        self.hidden()
        self.c.job_ended(self.jobs[0], None, "cancelled")  # the store still says running
        self.wait()
        self.assertEqual(self.tray.shown, [])
        self.end(2)
        self.wait()
        self.assertEqual(self.tray.shown, [("Computer Networks", "Course finished · 1 lecture transcribed, 1 cancelled",
                                            job(1)["id"])])

    def test_a_lecture_on_its_own_is_told_like_any_transcription(self):
        """A lecture run again later, or a course of one."""
        self.jobs[:] = [self.course(1, "done"), self.course(2, "running")]
        self.hidden()
        self.end(2)
        self.wait()
        self.assertEqual(self.tray.shown, [("Lecture 2", "Transcribed · 48 min", job(2)["id"])])

    def test_a_course_that_ends_while_the_window_is_shown_gives_none(self):
        self.jobs[:] = [self.course(1, "running"), self.course(2)]
        self.c.start()
        self.end(1)
        self.end(2)
        self.wait()
        self.assertEqual((self.tray.shown, self.c.courses), ([], {}))
        self.jobs[:] = [self.course(1, "done"), self.course(2, "done"), self.course(3, "running"), self.course(4)]
        self.c.closing()  # more lectures later, with the window hidden: only they are counted
        self.end(3)
        self.end(4, "failed", "model")
        self.wait()
        self.assertEqual([b for _, b, _ in self.tray.shown], ["Course finished · 1 lecture transcribed, 1 failed"])

    def test_the_lectures_are_counted_while_the_window_is_shown(self):
        self.jobs[:] = [self.course(1, "running"), self.course(2), self.course(3)]
        self.c.start()
        self.end(1)
        self.c.closing()
        self.end(2)
        self.end(3)
        self.wait()
        self.assertEqual([b for _, b, _ in self.tray.shown], ["Course finished · 3 lectures transcribed"])

    def test_two_courses_are_counted_apart(self):
        other = lambda n, status: job(n, status, course={"id": "PL999", "title": "Databases", "index": n})  # noqa: E731
        self.jobs[:] = [self.course(1, "running"), self.course(2), other(11, "queued"), other(12, "queued")]
        self.hidden()
        self.end(1)
        self.end(2)
        self.wait()
        self.assertEqual([s for s, _, _ in self.tray.shown], ["Computer Networks"])
        self.jobs[2] = other(11, "done")
        self.c.job_ended(self.jobs[2])
        self.jobs[3] = other(12, "failed")
        self.c.job_ended(self.jobs[3], None, "model")
        self.wait()
        self.assertEqual([(s, b) for s, b, _ in self.tray.shown][1:],
                         [("Databases", "Course finished · 1 lecture transcribed, 1 failed")])

    def test_a_course_an_assistant_started_gives_none(self):
        mark = {"assistant": {"client": "Claude"}}
        self.jobs[:] = [self.course(1, "done", **mark), self.course(2, "done", **mark)]
        self.hidden()
        self.c.job_ended(self.jobs[0])
        self.c.job_ended(self.jobs[1])
        self.wait()
        self.assertEqual((self.tray.shown, self.c.courses), ([], {}))

    def test_with_notifications_off_the_count_is_still_cleared(self):
        self.settings["notifications"] = False
        self.jobs[:] = [self.course(1, "running"), self.course(2)]
        self.hidden()
        self.end(1)
        self.end(2)
        self.wait()
        self.assertEqual((self.tray.shown, self.c.courses), ([], {}))


if __name__ == "__main__":
    unittest.main()
