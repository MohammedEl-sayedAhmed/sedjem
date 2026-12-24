"""Browser tests of how the page says to start Sedjem again (#231), for an installed copy and for one that runs from
the project folder on Linux and on Windows: the page of a browser without the secret, the question of Quit Sedjem, the
page after quitting, and the page when the app gives no status. The kind of copy comes with the page (app/server.py,
COPY), and is set here. The fifth text, in the restart dialog, is in tests/test_ui_updates.py.
Headless Chromium against a Sedjem server (see tests/ui_support.py). Nothing here quits the test server.
Run: .venv/bin/python -m unittest discover -s tests -p "test_ui_start_again.py" -v
"""
import contextlib
import unittest
from unittest import mock

from ui_support import UiTestCase

from app import server

AGAIN = {"installed": ("open Sedjem again", []),
         "source": ("start it again with ./app.sh in the project folder", ["./app.sh"]),
         "source-windows": ("start it again with app.cmd in the project folder", ["app.cmd"])}


class StartAgain(UiTestCase):
    @contextlib.contextmanager
    def copy(self, kind):
        with self.subTest(copy=kind), mock.patch.object(server, "COPY", kind):
            yield

    def check(self, page, box, text, files):
        """The text of a page, with the file to start, if any, set as code."""
        self.assertEqual(" ".join(page.inner_text(f"{box} p").split()), text)
        self.assertEqual(page.locator(f"{box} code").all_inner_texts(), files)

    def test_a_browser_without_the_secret(self):
        for kind, (again, files) in AGAIN.items():
            with self.copy(kind):
                context = self.browser.new_context()
                self.addCleanup(context.close)
                page = context.new_page()
                page.goto(f"{self.base}/", timeout=30_000)
                page.wait_for_selector("#noAccess", timeout=15_000)
                self.check(page, "#noAccess", "This page has no access to Sedjem, or Sedjem has restarted since it opened. "
                           f"To get in, {again} and use the page that opens.", files)

    def test_the_question_of_quit_and_the_page_after_it(self):
        quits, asked = [], []
        self.app.on_quit = lambda: quits.append(True)  # the test server stays up
        self.addCleanup(setattr, self.app, "on_quit", None)
        self.page.on("dialog", lambda d: (asked.append(d.message), d.accept()))
        for kind, (again, files) in AGAIN.items():
            with self.copy(kind):
                asked.clear()
                self.page.goto("about:blank")  # the address stays the same, so the next open would not load the page again
                self.open()
                self.open_settings()
                self.page.click("#quitBtn")
                self.page.wait_for_selector("h1:has-text('Sedjem has stopped')")
                self.assertEqual(asked, [f"Quit Sedjem? To come back, {again}."])
                self.check(self.page, ".welcome", f"To come back, {again}.", files)
        self.wait_for_quits(quits, len(AGAIN))
        self.assertEqual(len(quits), len(AGAIN))

    def test_the_app_cannot_be_reached(self):
        self.page.route("**/api/status", lambda route: route.abort())
        for kind, (again, files) in AGAIN.items():
            with self.copy(kind):
                self.page.goto("about:blank")
                self.page.goto(f"{self.base}/", timeout=30_000)
                self.page.wait_for_selector("h1:has-text(\"Can't reach the app\")")
                self.check(self.page, ".welcome", f"If it has stopped, {again}.", files)
        self.errors = [e for e in self.errors if "net::ERR_FAILED" not in e]  # the calls stopped here


if __name__ == "__main__":
    unittest.main()
