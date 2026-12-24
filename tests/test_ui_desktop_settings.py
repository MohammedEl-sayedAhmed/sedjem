"""Browser tests of Settings → Desktop (#155): the desktop app in the tray, start at sign-in and notifications. The
tab's three states come from the status's "background" (null in a browser and with --server, else whether a tray
exists), the start-up entry is a stand-in that can be made to fail, and the question of the tray's Quit is started on
the server as the tray does (App.ask_quit). Nothing here writes a real start-up entry or quits the test server.
Headless Chromium against a Sedjem server (see tests/ui_support.py).
Run: .venv/bin/python -m unittest discover -s tests -p "test_ui_desktop_settings.py" -v
"""
import threading
import types
import unittest

from ui_support import UiTestCase

from app.startup import StartupError

KEYS = {"start_at_sign_in": False, "notifications": True, "close_to_tray": True}
TITLES = {"start_at_sign_in": "Start Sedjem when you sign in", "notifications": "Show notifications",
          "close_to_tray": "Keep running when the window is closed"}


class Entry:
    """A start-up entry in memory, with the two calls the server uses. fail: the reason it can't be changed."""

    def __init__(self, on=False):
        self.on, self.fail, self.calls = on, None, []

    def exists(self):
        return self.on

    def apply(self, on):
        self.calls.append(on)
        if self.fail:
            raise StartupError(self.fail)
        self.on = on


class DesktopCase(UiTestCase):
    jobs = ({"jid": "20260925-220000-a1b2", "title": "Sprint review"},)

    def setUp(self):
        super().setUp()
        self.app.background = self.app.startup = self.app.quit_asked = None
        self.app.cfg.save_settings(**KEYS)
        self.quits = []
        self.app.on_quit = lambda: self.quits.append(threading.current_thread().name)  # the test server stays up

    def tearDown(self):
        self.app.background = self.app.startup = self.app.quit_asked = self.app.on_quit = None
        super().tearDown()

    def desktop(self, tray=True, entry=None):
        """As a desktop start leaves the app: its controller, of which the server reads `tray`, and the entry."""
        self.app.background = types.SimpleNamespace(tray=tray)
        self.app.startup = entry or Entry()
        return self.app.startup

    def open_desktop_tab(self):
        """Settings, then the Desktop tab with the keyboard: from About, one step back. Opening the tab reads the
        status again and draws the panel a second time, which could come between a key's press and its release."""
        self.open()
        self.open_settings("about")
        self.page.focus("#settings #tab-about")
        self.page.evaluate("""() => { const load = loadDesktop;
            loadDesktop = async () => { await load(); window.desktopDrawn = true; }; }""")
        self.page.keyboard.press("ArrowUp")
        self.page.wait_for_selector("#settings #tab-desktop[aria-selected='true']")
        self.page.wait_for_function("() => window.desktopDrawn")
        self.assertEqual(self.focused(), "tab-desktop")

    def switch(self, key):
        return self.page.locator(f"#settings #desk-{key}")

    def focused(self):
        """The id of what has the focus, read in one step: a redraw gives the focus to the new copy of a tab or a
        switch, so one looked up first can be the old copy by the time it is compared."""
        return self.page.evaluate("() => document.activeElement.id")


class Tab(DesktopCase):
    def test_desktop_comes_just_before_about(self):
        self.open()
        self.open_settings()
        tabs = self.page.eval_on_selector_all("#settings [role=tab]", "ts => ts.map((t) => t.dataset.setTab)")
        self.assertEqual(tabs[tabs.index("desktop") + 1], "about")
        self.assertEqual(self.page.inner_text("#settings #tab-desktop").strip(), "Desktop")

    def test_the_focus_stays_when_the_status_comes_late(self):
        """Opening the tab reads the status again and draws the panel a second time: the focus is on the tab before
        and after it, or on the switch the user went on to while waiting."""
        self.desktop()
        for on in ("tab-desktop", "desk-start_at_sign_in"):
            with self.subTest(on=on):
                self.page.goto("about:blank")
                self.open()
                self.open_settings("about")
                self.page.focus("#settings #tab-about")
                held = []
                self.page.route("**/api/status", lambda route: held.append(route))
                self.page.keyboard.press("ArrowUp")
                for _ in range(100):
                    if held:
                        break
                    self.page.wait_for_timeout(50)
                self.assertTrue(held, "the tab asked for the status")
                self.assertEqual(self.focused(), "tab-desktop", "at once, without the answer")
                if on != "tab-desktop":
                    self.page.keyboard.press("Tab")
                self.assertEqual(self.focused(), on)
                self.page.evaluate("() => { window.first = document.querySelector('#set-panel'); }")
                for route in held:
                    route.continue_()
                self.page.unroute("**/api/status")
                self.page.wait_for_function("() => document.querySelector('#set-panel') !== window.first")
                self.assertEqual(self.focused(), on, "after the second drawing")

    def test_in_a_browser_one_line_and_no_switches(self):
        self.open_desktop_tab()
        note = self.page.inner_text("#set-panel #desktopNote")
        self.assertIn("These settings are in the desktop app.", note)
        self.assertEqual(self.page.locator("#set-panel input").count(), 0)

    def test_with_a_tray_three_switches_as_saved(self):
        self.desktop()
        self.app.cfg.save_settings(start_at_sign_in=True)
        self.app.startup.on = True
        self.open_desktop_tab()
        self.assertIn("keeps Sedjem running in the tray", self.page.inner_text("#desktopNote"))
        for key, title in TITLES.items():
            with self.subTest(key=key):
                sw = self.switch(key)
                self.assertTrue(sw.is_enabled())
                self.assertEqual(sw.is_checked(), {**KEYS, "start_at_sign_in": True}[key])
                self.assertIn(title, sw.locator("xpath=..").inner_text())
        self.assertEqual(self.page.locator("#desktopEntry").count(), 0, "the entry is there as the switch says")

    def test_without_a_tray_the_switches_are_off_with_the_reason(self):
        self.desktop(tray=False)
        self.open_desktop_tab()
        note = self.page.inner_text("#desktopNote")
        self.assertIn("This desktop shows no tray icons", note)
        self.assertIn("AppIndicator extension", note)
        for key in KEYS:
            with self.subTest(key=key):
                self.assertTrue(self.switch(key).is_disabled())
        self.assertEqual(self.page.locator("#set-panel .set-row.off").count(), 3)
        self.page.click("#settings label:has(#desk-notifications)", force=True)  # a click on the row changes nothing
        self.assertTrue(self.switch("notifications").is_checked())
        self.assertIs(self.app.cfg.setting("notifications"), True)

    def test_without_a_tray_a_start_at_sign_in_that_is_on_can_be_turned_off(self):
        entry = self.desktop(tray=False, entry=Entry(True))
        self.app.cfg.save_settings(start_at_sign_in=True)
        self.open_desktop_tab()
        self.assertEqual([self.switch(key).is_enabled() for key in KEYS], [True, False, False])
        self.page.click("#settings label:has(#desk-start_at_sign_in) b")
        self.page.wait_for_function("() => document.querySelector('#desk-start_at_sign_in').disabled")
        self.assertFalse(self.switch("start_at_sign_in").is_checked())
        self.assertEqual((entry.calls, self.app.cfg.setting("start_at_sign_in")), ([False], False))

    def test_the_missing_entry_is_told(self):
        """The user removed the start-up entry by hand: the switch still shows the choice, and a line says so."""
        self.desktop(entry=Entry(False))
        self.app.cfg.save_settings(start_at_sign_in=True)
        self.open_desktop_tab()
        self.assertTrue(self.switch("start_at_sign_in").is_checked())
        self.assertIn("The start-up entry is missing", self.page.inner_text("#desktopEntry"))

    def test_closing_to_the_tray_turned_off_changes_the_line(self):
        self.desktop()
        self.app.cfg.save_settings(close_to_tray=False)
        self.open_desktop_tab()
        self.assertIn("Closing the window quits Sedjem", self.page.inner_text("#desktopNote"))


class Saving(DesktopCase):
    def test_each_switch_is_saved_with_a_click(self):
        entry = self.desktop()
        self.open_desktop_tab()
        for key, was in KEYS.items():
            with self.subTest(key=key):
                self.page.click(f"#settings label:has(#desk-{key}) b")  # the row's title, as a person clicks it
                self.page.wait_for_function(f"() => S.status.settings.{key} === {str(not was).lower()}")
                self.assertIs(self.app.cfg.setting(key), not was)
                self.assertEqual(self.switch(key).is_checked(), not was)
                self.page.wait_for_selector("#toasts .toast:has-text('Saved')")
        self.assertEqual(entry.calls, [True], "start at sign-in wrote the entry")

    def test_each_switch_is_saved_with_the_keyboard(self):
        entry = self.desktop()
        self.open_desktop_tab()
        self.page.keyboard.press("Tab")  # from the tab to the panel's first switch
        for key, was in KEYS.items():
            with self.subTest(key=key):
                self.assertEqual(self.focused(), f"desk-{key}")
                self.page.keyboard.press("Space")
                self.page.wait_for_function(f"() => S.status.settings.{key} === {str(not was).lower()}")
                self.assertIs(self.app.cfg.setting(key), not was)
                self.assertEqual(self.focused(), f"desk-{key}", "the focus stays")
                self.page.keyboard.press("Tab")
        self.assertEqual(entry.calls, [True])

    def test_an_entry_that_cant_be_written_puts_the_switch_back(self):
        entry = self.desktop()
        entry.fail = "the autostart folder is read-only"
        self.open_desktop_tab()
        self.page.click("#settings label:has(#desk-start_at_sign_in) b")
        toast = self.page.wait_for_selector("#toasts .toast.error")
        self.assertEqual(toast.inner_text(), "Couldn't turn on start at sign-in: the autostart folder is read-only")
        self.page.wait_for_function("() => !document.querySelector('#desk-start_at_sign_in').checked")
        self.assertIs(self.app.cfg.setting("start_at_sign_in"), False)
        self.assertEqual(entry.calls, [True])
        self.errors = [e for e in self.errors if "500" not in e]  # the failed request, as the browser logs it

    def test_a_tray_that_came_later_is_seen_when_the_tab_opens(self):
        self.desktop(tray=False)
        self.open()
        self.open_settings("about")
        self.app.background.tray = True
        self.page.click("#settings [data-set-tab='desktop']")
        self.page.wait_for_function("() => !document.querySelector('#desk-notifications').disabled")


class QuitQuestion(DesktopCase):
    QUESTION = "1 transcription is still running and will be stopped. Quit Sedjem?"

    def running(self, page):
        """The demo job reads as running, as when the tray's Quit asks: the page then reads the list every 2 s."""
        def rewrite(route):
            r = route.fetch()
            body = r.json()
            for j in body["jobs"]:
                j["status"] = "running"
            route.fulfill(response=r, json=body)
        page.route("**/api/jobs", rewrite)

    def watch(self, page, accept):
        seen = []

        def answer(d):
            seen.append(d.message)
            d.accept() if accept else d.dismiss()
        page.on("dialog", answer)
        return seen

    def test_jobs_for_other_computers_are_named(self):
        """They aren't in the page's list, and quitting stops them as well."""
        self.desktop()
        seen = self.watch(self.page, accept=False)

        def served(n):
            job = {"id": f"20260926-22000{n}-a1b2", "title": "From laptop", "status": "running", "kind": "local",
                   "created": "2026-09-26T22:00:00+00:00", "served": {"client": "c1", "name": "laptop"}}
            self.app.served.create(job)
            self.addCleanup(self.app.served.delete, job["id"])

        def asked():
            seen.clear()
            self.open()
            self.app.ask_quit()  # as the tray's Quit
            for _ in range(60):  # with a job for another computer, the page reads the list every 2 s too
                if seen:
                    return seen[0]
                self.page.wait_for_timeout(100)
        served(1)
        self.assertEqual(asked(), "1 transcription for another computer is still running and will be stopped. Quit Sedjem?")
        served(2)
        self.assertEqual(asked(), "2 transcriptions for other computers are still running and will be stopped. Quit Sedjem?")
        self.running(self.page)
        self.assertEqual(asked(), "3 transcriptions are still running and will be stopped, 2 of them for other computers. "
                                  "Quit Sedjem?")
        self.assertEqual(self.quits, [])

    def test_one_page_of_two_asks_and_quits_on_yes(self):
        self.desktop()
        self.running(self.page)
        first = self.watch(self.page, accept=True)
        self.open()
        other = self.context.new_page()
        other.on("pageerror", lambda e: self.errors.append(str(e)))
        self.running(other)
        second = self.watch(other, accept=True)
        other.goto(f"{self.base}/#/new")
        other.wait_for_function("() => typeof S !== 'undefined' && S.status")
        self.app.ask_quit()
        for _ in range(40):  # both pages read the list every 2 s
            if first or second:
                break
            self.page.wait_for_timeout(250)
        self.page.wait_for_timeout(4500)  # two more reads each: still one question
        self.assertEqual(first + second, [self.QUESTION])
        self.assertEqual(len(self.quits), 1, "quit once, after yes")
        self.assertFalse(self.app.quit_question())

    def test_no_keeps_sedjem_running_and_asks_no_more(self):
        self.desktop()
        self.running(self.page)
        seen = self.watch(self.page, accept=False)
        self.open()
        self.app.ask_quit()
        for _ in range(40):
            if seen:
                break
            self.page.wait_for_timeout(250)
        self.page.wait_for_timeout(4500)
        self.assertEqual(seen, [self.QUESTION])
        self.assertEqual(self.quits, [])
        self.assertFalse(self.app.quit_question())
        self.assertNotIn("Sedjem has stopped", self.page.inner_text("body"))

    def test_a_question_that_waits_is_asked_at_load(self):
        """A hidden start: the tray's Quit was chosen before any page was open."""
        self.desktop()
        self.running(self.page)
        seen = self.watch(self.page, accept=True)
        self.app.ask_quit()
        self.open()
        self.page.wait_for_selector("text=Sedjem has stopped")
        self.assertEqual(seen, [self.QUESTION])
        self.wait_for_quits(self.quits)
        self.assertEqual(len(self.quits), 1)

    def test_settings_quit_asks_the_same(self):
        self.running(self.page)
        seen = self.watch(self.page, accept=False)
        self.open()
        self.page.click("#settingsBtn")
        self.page.click("#quitBtn")
        for _ in range(20):
            if seen:
                break
            self.page.wait_for_timeout(100)
        self.assertEqual(seen, [self.QUESTION])
        self.assertEqual(self.quits, [])


if __name__ == "__main__":
    unittest.main()
