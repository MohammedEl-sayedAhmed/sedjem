"""Browser tests of Settings while a model downloads: the page checks the status every 1.5 s then and
redraws Settings, which used to throw the panel back to the top (scrolling seemed to hang) and wipe a
field being typed in. Headless Chromium against a Sedjem server (see tests/ui_support.py); the download
is reported by rewriting the status replies, so nothing is downloaded.
Run: .venv/bin/python -m unittest discover -s tests -p "test_ui*.py" -v
"""
import unittest

from ui_support import UiTestCase


class DownloadingCase(UiTestCase):
    def setUp(self):
        super().setUp()
        self.page.set_viewport_size({"width": 1280, "height": 620})  # short enough for the panels to scroll

        self.download = {"state": "downloading", "done": 300_000_000, "total": 1_600_000_000}  # a test may change it

        def downloading(route):
            r = route.fetch()
            st = r.json()
            m = next(m for m in st["models"] if m["kind"] == "local" and m.get("download"))
            m["download"] = {**m["download"], **self.download}
            st["power"] = "balanced"  # the power modes show on every system
            route.fulfill(response=r, json=st)
        self.page.route("**/api/status", downloading)

    def tearDown(self):
        self.page.unroute_all(behavior="ignoreErrors")
        super().tearDown()

    def wait_for_redraws(self, n=2):
        """Until Settings has been rebuilt n times by the download checks."""
        self.page.evaluate("() => { window.__panel = document.querySelector('#set-panel'); window.__redraws = 0;"
                           " new MutationObserver(() => { if (document.querySelector('#set-panel') !== window.__panel)"
                           " { window.__panel = document.querySelector('#set-panel'); window.__redraws++; } })"
                           ".observe(document.querySelector('#settingsBody'), { childList: true }); }")
        self.page.wait_for_function(f"() => window.__redraws >= {n}", timeout=8000)


class SettingsWhileDownloading(DownloadingCase):
    def test_the_panel_keeps_its_scroll_position(self):
        self.open()
        self.open_settings("add")
        panel = "#set-panel"
        self.assertGreater(self.page.eval_on_selector(panel, "p => p.scrollHeight - p.clientHeight"), 150, "the panel scrolls")
        self.page.eval_on_selector(panel, "p => { p.scrollTop = 150; }")
        self.wait_for_redraws()
        self.assertEqual(self.page.eval_on_selector(panel, "p => p.scrollTop"), 150)

    def test_another_tab_starts_at_the_top(self):
        self.open()
        self.open_settings("add")
        self.page.eval_on_selector("#set-panel", "p => { p.scrollTop = 150; }")
        self.page.click("#settings [data-set-tab='models']")
        self.page.wait_for_selector("#settings #tab-models[aria-selected='true']")
        self.assertEqual(self.page.eval_on_selector("#set-panel", "p => p.scrollTop"), 0)

    def test_a_field_being_typed_in_is_not_wiped(self):
        self.open()
        self.open_settings("hosted")
        self.page.click("#key-deepgram [data-key-toggle]")
        field = self.page.locator("#key-deepgram input[data-key]")
        field.click()
        field.press_sequentially("dg-key-being-typed")
        self.page.wait_for_timeout(3500)  # two status checks while typing
        self.assertEqual(field.input_value(), "dg-key-being-typed")
        self.assertTrue(field.evaluate("e => e === document.activeElement"), "still the field being typed in")
        self.page.click("#settings .dlg-head")  # leaving the field lets the progress redraw again
        self.wait_for_redraws(1)

    def test_a_list_being_chosen_from_is_not_redrawn(self):
        """The default model's list (Settings → Models): a redraw would close it while it is open. Drawn in the app's
        style (appearance: base-select), an open list has the focus on one of its options."""
        self.open()
        self.open_settings("models")
        self.page.evaluate("() => (window.__list = document.querySelector('#settings select[data-setting=\"default_model\"]'))")
        self.page.click("#settings select[data-setting='default_model']")
        is_open = "() => { try { return window.__list.matches(':open'); } catch (e) { return null; } }"
        opened = self.page.evaluate(is_open)
        self.page.wait_for_timeout(3500)  # two status checks while it is open
        self.assertTrue(self.page.evaluate("() => window.__list.isConnected"), "the same list, not redrawn")
        if opened is not None:  # an engine that has :open for a select
            self.assertTrue(opened, "the click opened the list")
            self.assertTrue(self.page.evaluate(is_open), "still open")
        self.page.keyboard.press("Escape")
        self.page.click("#settings .dlg-head")  # leaving the list lets the progress redraw again
        self.wait_for_redraws(1)


class FocusWhileDownloading(DownloadingCase):
    """The keyboard focus, and a press that begins before a drawing and ends after it (#230)."""
    # what has the focus, read in one step: an element looked up before a drawing is the old copy
    FOCUS = """() => { const e = document.activeElement;
        return { on: e.tagName, text: e.textContent.trim(), row: e.closest(".set-item, .set-row")?.querySelector("b")?.textContent || "",
                 isRow: e.matches(".set-item"), data: { ...e.dataset }, href: e.getAttribute("href") }; }"""

    def focused(self):
        return self.page.evaluate(self.FOCUS)

    def status_checks(self, n=2):
        """Until the page has the answers of n more status checks (each draws Settings, unless something holds it)."""
        self.page.evaluate("() => { window.__status = S.status; window.__checks = 0; clearInterval(window.__watch);"
                           " window.__watch = setInterval(() => { if (S.status !== window.__status)"
                           " { window.__status = S.status; window.__checks++; } }, 20); }")
        self.page.wait_for_function(f"() => window.__checks >= {n}", timeout=8000)
        self.page.wait_for_timeout(100)  # and the drawing that follows

    def details(self, nth=1):
        """The Details button of a model other than the one that downloads (the first)."""
        return self.page.locator("#set-panel [data-details]").nth(nth)

    def test_the_focus_stays_on_every_control(self):
        """Each control of each tab, by the focus it has before and after a drawing."""
        self.open()
        self.open_settings("models")
        tabs = self.page.eval_on_selector_all("#settings [role=tab]", "ts => ts.map((t) => t.dataset.setTab)")
        kinds = set()
        for tab in tabs:
            self.page.click(f"#settings #tab-{tab}")
            self.page.wait_for_function("() => !$('#set-panel').textContent.includes('Loading…')")
            self.page.evaluate("""() => { const row = $("#set-panel [data-details]"); if (row) row.click(); }""")  # its links too
            lost = self.page.evaluate("""() => {
                const all = () => $$("#set-panel :is(a[href], button, input, select, pre[tabindex])")
                  .filter((e) => !e.disabled && e.getClientRects().length);
                const lost = [], seen = [];
                for (let i = 0; i < all().length; i++) {
                  const e = all()[i];
                  e.focus();
                  renderSettings();
                  seen.push(e.tagName);
                  if (e.isConnected || document.activeElement !== all()[i]) lost.push(e.outerHTML.slice(0, 160));
                }
                return { lost, seen };
            }""")
            kinds.update(lost["seen"])
            with self.subTest(tab=tab):
                self.assertEqual(lost["lost"], [])
        self.assertLessEqual({"A", "BUTTON", "INPUT", "SELECT", "PRE"}, kinds)

    def test_a_button_without_an_id_keeps_the_focus(self):
        self.open()
        self.open_settings("models")
        self.details().focus()
        before = self.focused()
        self.assertTrue(before["data"].get("details"))
        self.wait_for_redraws()
        self.assertEqual(self.focused(), before)
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector(f"#set-panel [data-details='{before['data']['details']}'][aria-expanded='true']")

    def test_a_link_keeps_the_focus(self):
        self.open()
        self.open_settings("about")
        self.page.locator("#set-panel .links a").nth(2).focus()
        before = self.focused()
        self.assertIn("Discussions", before["text"])
        self.wait_for_redraws()
        self.assertEqual(self.focused(), before)

    def test_space_held_over_a_drawing_still_presses(self):
        self.open()
        self.open_settings("models")
        self.details().focus()
        self.page.keyboard.down("Space")
        self.download["done"] = 800_000_000
        self.status_checks()
        self.page.keyboard.up("Space")
        self.assertEqual(self.details().get_attribute("aria-expanded"), "true")
        self.page.wait_for_selector("#set-panel .dl-row:has-text('Downloading 50%')")

    def test_a_click_held_over_a_drawing_still_presses(self):
        self.open()
        self.open_settings("models")
        for what, target in (("button", self.details()), ("row", self.page.locator("#set-panel [data-row] .set-item-text b").nth(2))):
            with self.subTest(what=what):
                target.hover()
                self.page.mouse.down()
                self.status_checks()
                self.page.mouse.up()
                self.page.wait_for_timeout(100)
                self.assertEqual(self.details(1 if what == "button" else 2).get_attribute("aria-expanded"), "true")
        self.wait_for_redraws(1)

    def test_a_press_that_presses_nothing_lets_settings_be_drawn_again(self):
        """The pointer leaves the button before the release, or the window loses the keyboard while Space is down:
        the progress that waited shows."""
        self.open()
        self.open_settings("models")
        self.details().hover()
        self.page.mouse.down()
        self.download["done"] = 800_000_000
        self.status_checks(1)
        self.assertNotIn("Downloading 50%", self.page.inner_text("#set-panel"), "it waits")
        self.page.mouse.move(5, 5)
        self.page.mouse.up()
        self.page.wait_for_selector("#set-panel .dl-row:has-text('Downloading 50%')", timeout=1000)
        self.assertEqual(self.details().get_attribute("aria-expanded"), "false")
        self.details().focus()
        self.page.keyboard.down("Space")
        self.page.evaluate("() => window.dispatchEvent(new Event('blur'))")
        self.wait_for_redraws(1)
        self.page.keyboard.up("Space")

    def test_a_control_that_is_gone_leaves_the_focus_in_its_row(self):
        """The download ends while its Cancel has the focus: the row has it, also after more drawings, and Tab goes on
        to the row's own controls."""
        self.open()
        self.open_settings("models")
        self.page.focus("#set-panel [data-dl-cancel]")
        title = self.focused()["row"]
        self.download = {"state": "idle", "installed": True, "missing": 0, "partial": 0}
        self.page.wait_for_selector("#set-panel [data-dl-cancel]", state="detached")
        now = self.focused()
        self.assertEqual((now["isRow"], now["row"]), (True, title))
        self.page.evaluate("() => { renderSettings(); renderSettings(); }")
        self.assertEqual(self.focused(), now)
        self.page.keyboard.press("Tab")
        now = self.focused()
        self.assertEqual((now["on"], now["row"]), ("BUTTON", title))

    def test_the_focus_stays_on_a_list_after_a_choice(self):
        """Drawn in the app's style, an open list has the focus on one of its options."""
        self.open()
        self.open_settings("add")
        files = self.page.locator("#set-panel [data-catalog-file]").first
        key, was = files.get_attribute("data-catalog-file"), files.input_value()
        files.focus()
        for k in ("Space", "ArrowDown", "Enter"):
            self.page.keyboard.press(k)
        self.page.wait_for_function("([key, was]) => HUB.pick[key] && HUB.pick[key] !== was", arg=[key, was])
        now = self.focused()
        self.assertEqual((now["on"], now["data"]), ("SELECT", {"catalogFile": key}))

    def test_a_control_that_is_gone_with_its_row_leaves_the_focus_in_the_panel(self):
        self.open()
        self.open_settings("models")
        self.details().focus()
        self.page.evaluate("""() => { const id = document.activeElement.dataset.details;
            S.status.models = S.status.models.filter((m) => m.id !== id); renderSettings(); }""")
        self.assertEqual(self.page.evaluate("() => document.activeElement.id"), "set-panel")


class LateAnswers(UiTestCase):
    """An answer that comes when another tab is open doesn't draw it: a key being typed there would be emptied, and
    the rest of it would land in the empty field (#230)."""
    KEY = "dg-key-being-typed"
    FOUND = {"repo": "org/asr-gguf", "file": "asr.gguf", "label": "GGUF for transcribe.cpp", "kind": "gguf", "size": 372,
             "licence": "MIT", "revision": "1234567890", "choices": []}

    def answer_late(self, path, ask, answer=None):
        """Ask the server for something, open Hosted services, and type a key while the answer comes."""
        held = []
        self.page.route(path, lambda route: held.append(route))
        ask()
        for _ in range(100):
            if held:
                break
            self.page.wait_for_timeout(20)
        self.assertTrue(held, "the server was asked")
        self.page.click("#settings #tab-hosted")
        self.page.click("#key-deepgram [data-key-toggle]")
        field = self.page.locator("#key-deepgram input[data-key]")
        self.page.keyboard.type(self.KEY[:6])
        with self.page.expect_response(path):
            held[0].continue_() if answer is None else held[0].fulfill(json=answer)
        self.page.wait_for_timeout(500)  # what the page does with the answer, with a status check where it asks for one
        self.page.keyboard.type(self.KEY[6:])
        self.assertEqual(field.input_value(), self.KEY)
        self.page.unroute(path)

    def test_a_check_of_a_link(self):
        self.open()
        self.open_settings("add")
        self.page.click("[data-set-add='hub']")
        self.page.fill("#hubUrl", "org/asr-gguf")
        self.answer_late("**/api/hub/inspect", lambda: self.page.press("#hubUrl", "Enter"), self.FOUND)
        self.page.click("#settings #tab-add")
        self.assertIn("GGUF for transcribe.cpp", self.page.inner_text(".hub-found"), "it shows on its own tab")

    def test_a_switch(self):
        self.open()
        self.open_settings("speed")
        self.answer_late("**/api/settings", lambda: self.page.click("#settings label:has([data-setting='device']) b"))
        self.page.click("#settings #tab-speed")
        self.assertFalse(self.page.is_checked("#settings [data-setting='device']"))

    def test_the_power_mode(self):
        self.open()
        self.page.evaluate("() => { S.status.power = 'balanced'; }")
        self.open_settings("speed")
        self.answer_late("**/api/power", lambda: self.page.click("#settings [data-power='performance']"), {})

    def test_a_folder_for_assistants(self):
        self.addCleanup(self.app.cfg.save_settings, mcp_folders=[])
        self.open()
        self.open_settings("assistants")
        self.page.wait_for_selector("#aiClear")
        self.page.fill("#aiFolderPath", str(self.home))
        self.answer_late("**/api/settings", lambda: self.page.press("#aiFolderPath", "Enter"))
        self.page.click("#settings #tab-assistants")
        self.page.wait_for_selector("#set-panel [data-ai-folder-remove]")
        self.assertEqual(self.page.input_value("#aiFolderPath"), "")

    def test_the_list_of_what_assistants_asked(self):
        self.open()
        self.open_settings("assistants")
        self.page.wait_for_selector("#aiClear")
        self.page.on("dialog", lambda d: d.accept())
        data = self.api("GET", "/api/assistants")["json"]
        self.answer_late("**/api/assistants/log/clear", lambda: self.page.evaluate("() => { aiClearLog(); }"), data)


if __name__ == "__main__":
    unittest.main()
