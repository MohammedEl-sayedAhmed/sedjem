"""Browser tests of assistants over MCP in the app (app/static/assistants.js): Settings → Assistants with its two
switches (kept after a reload), the switch that lets assistants save versions and the ones that let them start jobs
(each off until turned on), the folders they may transcribe files from (added with a text field in a browser or the
folder picker in the desktop window, and removed, by keyboard too), what is hidden one by one and Show again, the four
connection snippets and Copy, and what assistants asked (written here with assistants.log, as app/mcp.py does, a saved
version standing out) and Clear; hiding a transcription from its page and a course from a lecture's course bar, and a
page that says an assistant started it; the dark theme and a narrow window. The connection over HTTP (OverHttp): the
switch, the token hidden, shown, copied and replaced, a port in use, and Settings drawn again meanwhile. Headless Chromium against a Sedjem server
with demo transcripts (see tests/ui_support.py).
Run: .venv/bin/python -m unittest discover -s tests -p "test_ui_assistants.py" -v
"""
import json
import socket
import threading
import unittest
from unittest import mock

from ui_support import UiTestCase  # (puts the project on the path)

from app import assistants, mcp_http

MEETING, INTRO, LOOPS, TALK = "20261019-100000-a001", "20261019-110000-c001", "20261019-110000-c002", "20261019-090000-d001"
GONE = "20261001-090000-eeee"  # a transcription deleted since
COURSE = {"id": "PLpython", "title": "Python for beginners", "url": "https://www.youtube.com/playlist?list=PLpython",
          "count": 3, "folder": "Python for beginners"}
LECTURE = lambda n: {"course": {**COURSE, "index": n}, "youtube_id": f"vidpython0{n}",
                     "source_url": f"https://www.youtube.com/watch?v=vidpython0{n}", "created": "2026-10-19T11:00:00+03:00"}
CLIENTS = ["Claude Desktop", "Claude Code", "Cursor", "VS Code"]
REMOVE_FIRST = "If sedjem is set up there already, run claude mcp remove --scope user sedjem first."


def clipboard(page):
    """The text in the clipboard. Windows' own gives \\r\\n for every line end."""
    return page.evaluate("() => navigator.clipboard.readText()").replace("\r\n", "\n")


class Assistants(UiTestCase):
    jobs = ({"jid": MEETING, "title": "Sprint planning", "created": "2026-10-19T10:00:00+03:00"},
            {"jid": INTRO, "title": "Introduction", **LECTURE(1)},
            {"jid": LOOPS, "title": "Loops", **LECTURE(2)},
            {"jid": TALK, "title": "A talk on its own", "youtube_id": "vidalone001",
             "source_url": "https://www.youtube.com/watch?v=vidalone001", "created": "2026-10-19T09:00:00+03:00"})

    def setUp(self):
        super().setUp()
        self.cfg = self.app.cfg  # each test starts with everything visible, saving and jobs off and nothing in the log
        self.cfg.save_settings(mcp_courses=True, mcp_recordings=True, mcp_hidden=[], mcp_write=False, mcp_links=False,
                               mcp_files=False, mcp_folders=[], mcp_hosted=False)
        assistants.clear_log(self.cfg)

    def open_tab(self):
        self.open_settings("assistants")
        self.page.wait_for_selector("#settings .ai-snippet")

    def texts(self, selector):
        return self.page.eval_on_selector_all(selector, "els => els.map(e => e.innerText.replace(/\\s+/g, ' ').trim())")

    def job_page(self, jid):
        self.open(f"#/job/{jid}")
        self.page.wait_for_selector("#aiPanel")

    def test_the_tab(self):
        self.open()
        self.open_tab()
        self.assertIn("Claude Desktop, Claude Code, Cursor and VS Code can read and search",
                      self.page.inner_text("#settings .ai-intro"))
        self.assertEqual(self.texts("#settings .ai-sec h4"),
                         ["What assistants can see", "What assistants can do", "Hidden from assistants",
                          "Connect an assistant", "What assistants asked"])
        self.assertNotIn("closed", self.page.inner_text("#settings .ai-intro"))
        self.assertEqual(self.texts("#settings .ai-sec .set-row .set-text b"),
                         ["Courses and YouTube videos", "Meetings and other recordings",
                          "Let assistants save new versions of transcripts", "Start jobs from YouTube and Google Drive links",
                          "Transcribe files in these folders", "Use hosted models (uploads the recording)",
                          "Let assistants connect over HTTP"])
        self.assertTrue(self.page.is_checked("#settings [data-setting=mcp_courses]"))
        self.assertTrue(self.page.is_checked("#settings [data-setting=mcp_recordings]"))
        for key in ("mcp_write", "mcp_links", "mcp_files", "mcp_hosted"):
            self.assertFalse(self.page.is_checked(f"#settings [data-setting={key}]"), f"{key} is off at first")
        self.assertIn("Each is off unless you turn it on", self.page.inner_text("#settings .ai-sec:has(#ai-do) .ai-lead"))
        self.assertIn("No folder yet", self.page.inner_text("#settings .ai-folders"))
        self.assertIn("Nothing is hidden", self.page.inner_text("#settings .ai-empty >> nth=0"))
        snippets = assistants.snippets(self.cfg)
        self.assertEqual(self.texts("#settings .ai-snippet-head b"), CLIENTS)
        self.assertEqual(self.page.eval_on_selector_all("#settings .ai-code", "els => els.map(e => e.textContent)"),
                         [s["text"] for s in snippets])
        self.assertEqual(self.texts("#settings .ai-snippet-head .hint")[1], f"Run it in a terminal. {REMOVE_FIRST}")
        self.assertEqual(self.texts("#settings .ai-snippet-head .hint")[2], "Add it to ~/.cursor/mcp.json")
        self.assertEqual(self.texts("#settings [data-ai-copy]"), ["Copy"] * 4)
        self.assertTrue(self.page.is_disabled("#aiClear"), "nothing to clear")
        self.assertIn("Nothing yet", self.page.inner_text("#settings .ai-sec:last-child .ai-empty"))

    def test_the_switches_are_kept(self):
        self.open()
        self.open_tab()
        self.page.locator("#settings [data-setting=mcp_recordings]").uncheck()
        self.page.wait_for_selector(".toast >> text=Saved")
        self.assertFalse(self.api("GET", "/api/status")["json"]["settings"]["mcp_recordings"])
        self.assertEqual(self.page.evaluate("() => document.activeElement.dataset.setting"), "mcp_recordings",
                         "the switch keeps the focus when Settings is drawn again")
        self.page.reload()
        self.page.wait_for_function("() => typeof S !== 'undefined' && S.status")
        self.open_tab()
        self.assertFalse(self.page.is_checked("#settings [data-setting=mcp_recordings]"))
        self.assertTrue(self.page.is_checked("#settings [data-setting=mcp_courses]"))

        # a meeting's page says why assistants can't read it, and leads to the switch
        self.page.keyboard.press("Escape")
        self.job_page(MEETING)
        self.assertIn("Hidden from assistants: Meetings and other recordings are switched off in Settings.",
                      self.page.inner_text("#aiPanel"))
        self.assertEqual(self.page.locator("#aiToggle").count(), 0, "its own mark changes nothing while the switch is off")
        self.page.click("#aiPanel [data-open-settings=assistants]")
        self.page.wait_for_selector("#settings[open] #tab-assistants[aria-selected=true]")
        self.page.locator("#settings [data-setting=mcp_recordings]").check()
        self.page.wait_for_selector(".toast >> text=Saved")
        self.page.keyboard.press("Escape")  # the page follows when Settings closes
        self.page.wait_for_selector("#aiPanel:has-text('Visible to assistants connected to Sedjem.')")
        self.assertTrue(self.cfg.settings()["mcp_recordings"])

    def test_saving_versions_is_off_until_turned_on_and_a_save_stands_out_in_the_log(self):
        self.open()
        self.open_tab()
        hint = self.page.inner_text("#settings label.set-row:has([data-setting=mcp_write]) .hint")
        self.assertIn("A save never deletes anything", hint)
        self.assertIn("History can undo it", hint)
        self.page.locator("#settings [data-setting=mcp_write]").check()
        self.page.wait_for_selector(".toast >> text=Saved")
        self.assertTrue(self.cfg.settings()["mcp_write"])
        self.assertTrue(self.api("GET", "/api/assistants")["json"]["settings"]["mcp_write"])
        self.page.reload()
        self.page.wait_for_function("() => typeof S !== 'undefined' && S.status")
        self.open_tab()
        self.assertTrue(self.page.is_checked("#settings [data-setting=mcp_write]"), "kept after a reload")
        self.page.locator("#settings [data-setting=mcp_write]").uncheck()
        self.page.wait_for_selector(".toast >> text=Saved")
        self.assertFalse(self.cfg.settings()["mcp_write"])

        # what an assistant saved stands out from what it read: that it was a save, the version and the transcript
        self.page.keyboard.press("Escape")
        assistants.log(self.cfg, "Cursor", "search", "planning", [MEETING])
        assistants.log(self.cfg, "Claude Desktop 1.2", "save_version", "Saved version 3 of Sprint planning", [MEETING], 3)
        assistants.log(self.cfg, "Claude Code", "save_version", "Asked to save a version of Sprint planning, refused: "
                                                                "saving versions is off", [MEETING])
        self.open_tab()
        self.page.wait_for_selector("#settings .ai-log li.ai-saved")
        self.assertEqual(self.texts("#settings .ai-log li.ai-saved .ai-entry"),
                         ["Saved version 3 Claude Desktop 1.2 Saved version 3 of Sprint planning Sprint planning"])
        self.assertEqual(self.texts("#settings .ai-log li.ai-saved .ai-saved-mark"), ["Saved version 3"])
        self.assertEqual(self.page.locator("#settings .ai-log li").count(), 3)
        self.assertEqual(self.page.locator("#settings .ai-log li.ai-saved").count(), 1, "a refused one doesn't stand out")
        marked, plain = self.page.evaluate("""() => [...document.querySelectorAll('#settings .ai-log li')].slice(0, 2)
            .map((li) => getComputedStyle(li).backgroundColor)""")[::-1]
        self.assertNotEqual(marked, plain)

    def test_starting_jobs_and_the_folders(self):
        here, gone = self.home / "recordings", self.home / "not-there"
        here.mkdir(exist_ok=True)
        self.open()
        self.open_tab()
        for key in ("mcp_links", "mcp_files", "mcp_hosted"):
            self.page.locator(f"#settings [data-setting={key}]").check()
            self.page.wait_for_function(f"() => S.status.settings.{key} === true")
        self.assertEqual({k: self.cfg.settings()[k] for k in ("mcp_links", "mcp_files", "mcp_hosted")},
                         {"mcp_links": True, "mcp_files": True, "mcp_hosted": True})
        hint = self.page.inner_text("#settings label.set-row:has([data-setting=mcp_hosted]) .hint")
        self.assertIn("uploads the recording to its service", hint)

        # in a browser, a folder is added by its path, with the keyboard
        self.assertEqual(self.page.locator("#aiFolderPick").count(), 0)
        self.assertEqual(self.page.get_attribute("#aiFolderPath", "id"), "aiFolderPath")
        self.assertEqual(self.texts("#settings .ai-folder-field > span"), ["Add a folder by its full path"])
        self.page.fill("#aiFolderPath", str(here))
        self.page.evaluate("() => renderSettings()")  # (Settings is drawn again while downloads run)
        self.assertEqual(self.page.input_value("#aiFolderPath"), str(here), "what was typed is kept")
        self.page.focus("#aiFolderPath")
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector(".toast >> text=Folder added")
        self.page.wait_for_selector("#settings .ai-folder-list li")
        self.assertEqual(self.page.input_value("#aiFolderPath"), "", "and emptied once it is added")
        self.assertEqual(self.page.evaluate("() => document.activeElement.id"), "aiFolderPath")
        self.page.fill("#aiFolderPath", str(gone))
        self.page.click("#aiFolderAdd button[type=submit]")
        self.page.wait_for_selector("#settings .ai-folder-list li:nth-child(2)")
        self.assertEqual(self.cfg.settings()["mcp_folders"], [str(here), str(gone)])
        self.page.wait_for_selector("#settings .ai-folder-list li:nth-child(2) .ai-missing")
        self.assertEqual(self.texts("#settings .ai-folder-list li"), [f"{here} Remove", f"{gone} Not found Remove"])
        self.page.fill("#aiFolderPath", str(here))
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector(".toast >> text=That folder is already listed")
        self.assertEqual(self.cfg.settings()["mcp_folders"], [str(here), str(gone)])  # (a path that isn't whole: test_assistants_api)

        # removed, and the focus goes on to the next one
        self.assertEqual(self.page.get_attribute("#settings [data-ai-folder-remove='0']", "aria-label"), f"Remove the folder {here}")
        self.page.focus("#settings [data-ai-folder-remove='0']")
        self.page.keyboard.press("Enter")
        self.page.wait_for_selector(".toast >> text=Folder removed")
        self.page.wait_for_function("() => document.querySelectorAll('#settings .ai-folder-list li').length === 1")
        self.assertEqual(self.cfg.settings()["mcp_folders"], [str(gone)])
        self.assertEqual(self.page.evaluate("() => document.activeElement.dataset.aiFolderRemove"), "0")

        # in the desktop window, the folder picker
        self.page.evaluate("""(path) => { window.pywebview = { api: { pick_folder: async () => path } }; renderSettings(); }""",
                           str(here))
        self.assertEqual(self.page.locator("#aiFolderPath").count(), 0)
        self.page.click("#aiFolderPick")
        self.page.wait_for_selector(".toast >> text=Folder added")
        self.assertEqual(self.cfg.settings()["mcp_folders"], [str(gone), str(here)])
        self.assertEqual(self.page.evaluate("() => document.activeElement.id"), "aiFolderPick")
        self.page.reload()
        self.page.wait_for_function("() => typeof S !== 'undefined' && S.status")
        self.open_tab()
        self.assertTrue(self.page.is_checked("#settings [data-setting=mcp_files]"), "kept after a reload")
        self.assertEqual(self.page.locator("#settings .ai-folder-list li").count(), 2)

    def test_a_page_says_an_assistant_started_it(self):
        self.app.store.update(MEETING, assistant={"client": "Cursor 2.0 <b>"})
        self.addCleanup(self.app.store.update, MEETING, assistant=None)
        self.job_page(MEETING)
        self.assertEqual(self.page.inner_text(".meta .ai-started").strip(), "Started by an assistant (Cursor 2.0 <b>)")
        self.job_page(INTRO)
        self.assertEqual(self.page.locator(".meta .ai-started").count(), 0, "not on one the user started")

    def test_hiding_from_a_page_and_from_a_course_bar(self):
        self.job_page(MEETING)
        self.assertIn("Visible to assistants connected to Sedjem.", self.page.inner_text("#aiPanel"))
        self.assertEqual(self.page.locator(".course-bar").count(), 0)
        self.page.click("#aiToggle")
        self.page.wait_for_selector(".toast >> text=Hidden from assistants")
        self.assertIn("Hidden from assistants.", self.page.inner_text("#aiPanel"))
        self.assertEqual(self.page.inner_text("#aiToggle"), "Show to assistants")
        self.assertEqual(self.page.evaluate("() => document.activeElement.id"), "aiToggle", "the focus stays on the button")
        self.assertEqual(self.cfg.setting("mcp_hidden"), [f"job:{MEETING}"])

        self.job_page(TALK)  # a video on its own has no course to hide
        self.assertEqual((self.page.locator(".course-bar").count(), self.page.locator("#aiCourse").count()), (1, 0))

        self.job_page(LOOPS)
        self.assertEqual(self.page.inner_text(".course-bar #aiCourse"), "Hide course from assistants")
        self.page.click("#aiCourse")
        self.page.wait_for_selector(".toast >> text=Course hidden from assistants")
        self.assertEqual(self.page.inner_text("#aiCourse"), "Show course to assistants")
        self.assertIn("Hidden from assistants with its course.", self.page.inner_text("#aiPanel"))
        self.assertEqual(self.page.inner_text("#aiCourseShow"), "Show course to assistants")

        self.open_tab()
        self.assertEqual(self.texts("#settings .ai-hidden .set-item-text"),
                         ["Python for beginners 2 of 3 lectures", "Sprint planning Recording, 19 Oct 2026"])
        self.page.click("#settings [data-ai-show='course:PLpython']")
        self.page.wait_for_selector(".toast >> text=Course shown to assistants")
        self.assertEqual(self.texts("#settings .ai-hidden .set-item-text b"), ["Sprint planning"])
        self.assertEqual(self.page.evaluate("() => document.activeElement.dataset.aiShow"), f"job:{MEETING}",
                         "the focus goes on to the next one")
        self.page.keyboard.press("Escape")
        self.assertEqual(self.page.inner_text("#aiCourse"), "Hide course from assistants", "the page behind followed")
        self.assertIn("Visible to assistants", self.page.inner_text("#aiPanel"))

        self.open_tab()
        self.page.click("#settings [data-ai-show]")
        self.page.wait_for_selector("#settings .ai-empty:has-text('Nothing is hidden')")
        self.assertEqual(self.cfg.setting("mcp_hidden"), [])

    def test_a_deleted_transcription_is_shown_by_its_key(self):
        assistants.set_hidden(self.cfg, f"job:{GONE}", True)
        self.open()
        self.open_tab()
        self.assertEqual(self.texts("#settings .ai-hidden .set-item-text"), [f"job:{GONE} This transcription was deleted"])
        self.page.click(f"#settings [data-ai-show='job:{GONE}']")
        self.page.wait_for_selector("#settings .ai-empty:has-text('Nothing is hidden')")

    def test_what_assistants_asked(self):
        assistants.log(self.cfg, "Claude Desktop 1.2", "search", "tokenizers", [INTRO, LOOPS, MEETING, TALK, GONE])
        assistants.log(self.cfg, "Cursor", "get_transcript", "Sprint planning, 00:00-10:00", [MEETING])
        assistants.log(self.cfg, "Claude Code", "search", "<b>a query</b>")
        self.open()
        self.open_tab()
        self.assertEqual(self.texts("#settings .ai-log .ai-entry"), [
            "Claude Code Searched for <b>a query</b>",
            "Cursor Read Sprint planning, 00:00-10:00 Sprint planning",
            "Claude Desktop 1.2 Searched for tokenizers Introduction, Loops, Sprint planning and 2 more"])
        self.assertEqual(self.page.locator("#settings .ai-entry b").count(), 3, "what an assistant sent is text, never markup")
        self.assertTrue(all(t.startswith("Today ") for t in self.texts("#settings .ai-log time")))

        self.page.keyboard.press("Escape")  # what assistants ask while Settings is closed shows when it opens again
        assistants.log(self.cfg, "VS Code", "course_outline", "Python for beginners", [INTRO, LOOPS])
        self.open_tab()
        self.page.wait_for_selector("#settings .ai-log li:first-child:has-text('VS Code')")
        self.assertEqual(self.texts("#settings .ai-log li:first-child .ai-entry"),
                         ["VS Code Read the outline of Python for beginners Introduction, Loops"])
        # as plain text too (copied, or read without the layout): the words stay apart without CSS's line break
        self.assertEqual(self.page.eval_on_selector("#settings .ai-log li:first-child .ai-entry",
                                                    "e => e.textContent.replace(/\\s+/g, ' ').trim()"),
                         "VS Code Read the outline of Python for beginners Introduction, Loops")

        self.page.once("dialog", lambda d: d.dismiss())
        self.page.click("#aiClear")
        self.assertEqual(self.page.locator("#settings .ai-log li").count(), 4, "nothing is cleared without a yes")
        self.page.once("dialog", lambda d: d.accept())
        self.page.click("#aiClear")
        self.page.wait_for_selector(".toast >> text=Cleared")
        self.page.wait_for_selector("#settings .ai-empty:has-text('Nothing yet')")
        self.assertTrue(self.page.is_disabled("#aiClear"))
        self.assertEqual(assistants.read_log(self.cfg), [])

    def test_copy(self):
        self.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=self.base)
        self.open()
        self.open_tab()
        self.page.click("#settings [data-ai-copy='1']")
        self.page.wait_for_selector(".toast >> text=Copied for Claude Code")
        self.assertEqual(clipboard(self.page), assistants.snippets(self.cfg)[1]["text"])

    def test_copy_without_the_clipboard(self):
        # the clipboard refused (some browsers, the desktop window): a hidden text box and the copy command instead
        self.page.add_init_script("""navigator.clipboard.writeText = () => Promise.reject(new Error('not allowed'));
            window.__copied = [];
            document.addEventListener('copy', (e) => window.__copied.push(e.target.value));""")
        self.open()
        self.open_tab()
        self.page.click("#settings [data-ai-copy='0']")
        self.page.wait_for_selector(".toast >> text=Copied for Claude Desktop")
        self.assertEqual(self.page.evaluate("() => window.__copied"), [assistants.snippets(self.cfg)[0]["text"]])
        self.assertEqual(self.page.locator(".ai-copy-box").count(), 0, "the text box is gone")
        self.assertEqual(self.page.evaluate("() => document.activeElement.dataset.aiCopy"), "0", "the focus is back on Copy")

    def test_dark_and_narrow(self):
        assistants.log(self.cfg, "Claude Desktop 1.2", "search", "a long question " * 20, [INTRO, MEETING])
        assistants.set_hidden(self.cfg, f"job:{GONE}", True)
        assistants.set_hidden(self.cfg, "course:PLpython", True)
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.page.emulate_media(color_scheme="dark")
        self.open()
        self.assertEqual(self.page.evaluate("() => document.documentElement.dataset.theme"), "dark")
        self.open_tab()
        tab = self.page.locator("#tab-assistants").bounding_box()
        self.assertTrue(0 <= tab["x"] and tab["x"] + tab["width"] <= 390, f"the tab stays in view: {tab}")
        wide = self.page.evaluate("""() => [document.documentElement.scrollWidth - innerWidth,
            ...[...document.querySelectorAll('#set-panel, #set-panel .ai-snippet, #set-panel .ai-code, #set-panel .ai-log li, #set-panel .set-item-row')]
                .map((e) => e.scrollWidth - e.clientWidth)]""")
        self.assertLessEqual(max(wide), 0, "no sideways scrolling")
        colours = self.page.evaluate("""() => ['.ai-snippet', '.ai-code', '.ai-log li']
            .map((s) => getComputedStyle(document.querySelector('#set-panel ' + s)).backgroundColor)""")
        self.assertEqual(colours, ["rgb(22, 26, 32)", "rgb(17, 21, 26)", "rgb(22, 26, 32)"], "the dark theme's surfaces")
        self.page.keyboard.press("Escape")
        self.job_page(LOOPS)
        self.assertLessEqual(self.page.evaluate("() => document.documentElement.scrollWidth - innerWidth"), 0)
        self.assertEqual(self.page.evaluate("() => getComputedStyle(document.getElementById('aiPanel')).backgroundColor"),
                         "rgb(22, 26, 32)")
        self.assertTrue(self.page.is_visible(".course-bar #aiCourse"))


COPIES = """window.__copied = [];
    document.addEventListener('copy', (e) => window.__copied.push(e.target.value));
    navigator.clipboard.writeText = () => Promise.reject(new Error('not allowed'));"""


class OverHttp(UiTestCase):
    jobs = ({"jid": MEETING, "title": "Sprint planning"},)
    config = "[assistants]\nhttp_port = 0\n"  # any free port, never the real one

    def setUp(self):
        super().setUp()
        self.endpoint = self.app.mcp_http
        self.addCleanup(self.turn, False)

    def turn(self, on):
        self.app.cfg.save_settings(mcp_http=on)
        self.endpoint.apply()

    def open_tab(self, on=True):
        """The tab, with the switch as given."""
        self.turn(on)
        self.open()
        self.open_settings("assistants")
        self.page.wait_for_selector("#aiHttpShow" if on else "#settings .ai-http")

    def show(self):
        self.page.click("#aiHttpShow")
        self.page.wait_for_selector("#aiHttpToken[type=text]")

    def focus(self):
        return self.page.evaluate("() => document.activeElement.id")

    def in_page(self, text):
        """Whether a text is anywhere in the page: its markup, or what its fields and scripts hold."""
        return self.page.evaluate("""(t) => document.documentElement.outerHTML.includes(t) || JSON.stringify(AI).includes(t)
            || [...document.querySelectorAll('input, textarea')].some((e) => e.value.includes(t))
            || JSON.stringify([{ ...localStorage }, { ...sessionStorage }]).includes(t)""", text)

    def codes(self):
        return self.page.eval_on_selector_all(".ai-http .ai-code", "els => els.map((e) => e.textContent)")

    def toast(self, text):
        self.page.wait_for_selector(f".toast >> text={text}")

    def slow_token(self):
        """The token's answer waits until the event is set."""
        go, real = threading.Event(), self.endpoint.token
        patched = mock.patch.object(self.endpoint, "token", lambda new=False: (go.wait(20), real(new))[1])
        patched.start()
        self.addCleanup(patched.stop)
        self.addCleanup(go.set)
        return go

    def test_the_switch(self):
        self.open_tab(on=False)
        self.assertFalse(self.page.is_checked("[data-setting=mcp_http]"), "off unless the user turns it on")
        self.assertEqual(self.page.locator(".ai-http :is(button, .ai-snippet, .ai-http-sub)").count(), 0, "the switch only")
        self.page.click("[data-setting=mcp_http]")
        self.page.wait_for_selector("#aiHttpShow")
        url = self.endpoint.view()["url"]
        self.toast(f"Listening on {url}")
        self.assertTrue(self.page.evaluate("() => document.activeElement.dataset.setting === 'mcp_http'"), "the focus stays")
        self.assertTrue(self.app.cfg.settings()["mcp_http"])
        self.assertEqual(self.page.input_value("#aiHttpUrl"), url)
        self.assertEqual(self.page.eval_on_selector_all(".ai-http .ai-snippet b", "els => els.map((e) => e.textContent)"),
                         ["Claude Code", "Cursor", "VS Code"])
        self.assertIn("Claude Desktop can't connect", self.page.inner_text(".ai-http-note"))
        self.assertEqual(self.page.eval_on_selector_all(".ai-http .ai-code", "els => els.filter((e) => e.scrollHeight > e.clientHeight).length"),
                         0, "each is shown whole on a wide page")
        hints = self.page.eval_on_selector_all(".ai-http .ai-snippet .hint", "els => els.map((e) => e.innerText.replace(/\\s+/g, ' ').trim())")
        self.assertEqual(hints[0], f"Run it in a terminal. The command holds the token. {REMOVE_FIRST}")
        self.assertEqual(hints[1], "Add it to ~/.cursor/mcp.json. The file then holds the token. After a new token, copy it again.")
        self.assertTrue(hints[2].endswith('After a new token, press Cancel if it asks for a client ID. Then point at the stars after '
                                          '"sedjem-token" in that file, press Edit, paste the new token, and restart the server.'), hints[2])
        self.show()
        self.page.click("[data-setting=mcp_http]")
        self.toast("Stopped listening")
        self.page.wait_for_selector("#aiHttpShow", state="detached")
        self.assertFalse(self.endpoint.view()["listening"])
        self.assertFalse(self.in_page(self.endpoint.token()), "a token that was shown has gone")

    def test_the_token_is_hidden_until_it_is_shown(self):
        self.open_tab()
        token = self.endpoint.token()
        self.assertFalse(self.in_page(token), "not even in the hidden field")
        self.assertEqual(self.page.get_attribute("#aiHttpToken", "type"), "password")
        self.assertEqual([c.count("••••••••") for c in self.codes()], [1, 1, 0])
        self.show()
        self.assertEqual(self.page.input_value("#aiHttpToken"), token)
        self.assertEqual([c.count(f"Bearer {token}") for c in self.codes()], [1, 1, 0], "VS Code asks for it")
        json.loads(self.codes()[1])
        self.assertEqual((self.focus(), self.page.get_attribute("#aiHttpShow", "aria-label")), ("aiHttpShow", "Hide the token"))
        self.page.click("#aiHttpShow")
        self.page.wait_for_selector("#aiHttpToken[type=password]")
        self.assertEqual(self.focus(), "aiHttpShow")
        self.assertFalse(self.in_page(token))

    def test_an_underscore_of_the_token_is_drawn_at_each_screen_scale(self):
        """At 1.5 it was missing in every second place of the field, by pixels of the page, so two neighbours are tried."""
        self.turn(True)
        for scale in (1, 1.25, 1.5, 1.75, 2):
            context = self.browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=scale)
            self.addCleanup(context.close)
            context.add_init_script(f"sessionStorage.setItem('sedjem-token', {json.dumps(self.app.session.secret)});")
            self.page = context.new_page()
            self.open_tab()

            def picture(token):
                """The start of the field, as the page draws it for this token."""
                with mock.patch.object(self.endpoint, "token", lambda new=False: token):
                    self.show()
                box = self.page.locator("#aiHttpToken").bounding_box()
                # cut in steps of 4, which are whole pixels at every scale: another cut can lose a row by itself
                shot = self.page.screenshot(animations="disabled", clip={
                    "x": box["x"] // 4 * 4, "y": box["y"] // 4 * 4, "width": 80, "height": 40})
                self.page.click("#aiHttpShow")
                self.page.wait_for_selector("#aiHttpToken[type=password]")
                return shot
            for margin in (18, 19):  # (a style sheet of its own, since the block is drawn again each time)
                self.page.evaluate("""(margin) => { const sheet = new CSSStyleSheet(); sheet.replaceSync(`.ai-http { margin-top: ${margin}px !important; }`);
                    document.adoptedStyleSheets = [sheet]; }""", margin)
                with self.subTest(scale=scale, margin=margin):
                    space = picture("a b")
                    self.assertTrue(picture("a b") == space, "nothing else changes in the picture")
                    self.assertFalse(picture("a_b") == space, "the underscore is missing")

    def test_another_tab_and_closing_settings_drop_the_token(self):
        self.open_tab()
        token = self.endpoint.token()
        for leave in (lambda: self.page.click("#tab-models"), lambda: self.page.keyboard.press("Escape"),
                      lambda: self.page.click("#settings [data-close] >> nth=0")):
            self.show()
            self.assertTrue(self.in_page(token))
            leave()
            self.page.wait_for_function("() => AI.token === null")
            self.assertFalse(self.in_page(token))
            if self.page.evaluate("() => document.getElementById('settings').open"):
                self.page.keyboard.press("Escape")
            self.open_settings("assistants")
            self.page.wait_for_selector("#aiHttpToken[type=password]")

    def test_an_answer_that_comes_after_closing_is_not_shown(self):
        self.open_tab()
        token, go = self.endpoint.token(), self.slow_token()
        with self.page.expect_response("**/api/assistants/http/token"):
            self.page.click("#aiHttpShow")
            self.page.keyboard.press("Escape")
            go.set()
        self.open_settings("assistants")
        self.page.wait_for_selector("#aiHttpToken[type=password]")
        self.assertFalse(self.in_page(token))

    def test_settings_drawn_again(self):
        """The progress of a download draws Settings again (#230, #235)."""
        self.page.add_init_script(COPIES)
        self.open_tab()
        token = self.endpoint.token()
        draw = lambda: self.page.evaluate("() => renderSettings()")  # noqa: E731
        self.show()
        for button in ("aiHttpShow", "aiHttpTokenCopy", "aiHttpNew", "aiHttpUrlCopy"):
            self.page.focus(f"#{button}")
            draw()
            self.assertEqual((self.focus(), self.page.input_value("#aiHttpToken")), (button, token))
        self.page.focus("[data-ai-http-copy='1']")
        draw()
        self.assertEqual(self.page.evaluate("() => document.activeElement.dataset.aiHttpCopy"), "1")

        def press(selector, key):  # drawn between the press and the release, by pointer and by Space
            if key:
                self.page.focus(selector)
                self.page.keyboard.down(" ")
                draw()
                self.page.keyboard.up(" ")
            else:
                box = self.page.locator(selector).bounding_box()
                self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                self.page.mouse.down()
                draw()
                self.page.mouse.up()
        for key in (False, True):
            self.page.locator("#aiHttpShow").scroll_into_view_if_needed()
            press("#aiHttpShow", key)
            self.page.wait_for_selector("#aiHttpToken[type=password]")
            press("#aiHttpShow", key)
            self.page.wait_for_selector("#aiHttpToken[type=text]")
            self.page.evaluate("() => { __copied.length = 0; }")
            press("#aiHttpTokenCopy", key)
            self.page.wait_for_function("() => __copied.length === 1")
            self.assertEqual(self.page.evaluate("() => __copied"), [token])
            self.page.once("dialog", lambda d: d.accept())
            press("#aiHttpNew", key)
            self.page.wait_for_function("(old) => document.getElementById('aiHttpToken').value !== old", arg=token)
            token = self.endpoint.token()
            self.assertEqual(self.page.input_value("#aiHttpToken"), token)

    def test_copy(self):
        self.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=self.base)
        self.open_tab()
        token, url = self.endpoint.token(), self.endpoint.view()["url"]
        texts = [s["text"].replace("<token>", token) for s in assistants.http_snippets(url)]
        for selector, said, text in (("#aiHttpUrlCopy", "Address copied", url), ("#aiHttpTokenCopy", "Token copied", token),
                                     ("[data-ai-http-copy='0']", "Copied for Claude Code", texts[0]),
                                     ("[data-ai-http-copy='1']", "Copied for Cursor", texts[1]),
                                     ("[data-ai-http-copy='2']", "Copied for VS Code", texts[2])):
            self.page.click(selector)
            self.toast(said)
            self.assertEqual(clipboard(self.page), text)
            self.assertFalse(self.in_page(token), "copied, and still hidden")

    def test_copy_after_a_slow_answer(self):
        self.page.add_init_script(COPIES)  # the clipboard refused, as it can be so long after the press
        self.open_tab()
        token, go = self.endpoint.token(), self.slow_token()
        self.page.click("[data-ai-http-copy='1']")
        self.page.wait_for_timeout(1500)
        self.assertEqual(self.page.evaluate("() => __copied"), [])
        self.page.evaluate("() => renderSettings()")
        go.set()
        self.toast("Copied for Cursor")
        copied = self.page.evaluate("() => __copied")
        self.assertEqual([json.loads(c)["mcpServers"]["sedjem"]["headers"]["Authorization"] for c in copied], [f"Bearer {token}"])
        self.assertEqual(self.page.evaluate("() => document.activeElement.dataset.aiHttpCopy"), "1")
        self.assertFalse(self.in_page(token), "the text box is gone too")

        self.page.evaluate("() => { document.execCommand = () => false; }")  # and the copy command as well
        self.page.click("#aiHttpTokenCopy")
        self.toast("Could not copy: the browser doesn't allow it so long after the press; press Copy again")
        self.assertIsNone(self.page.get_attribute("#aiHttpTokenCopy", "aria-disabled"), "ready for the next press")

    def test_a_new_token(self):
        self.open_tab()
        old, asked = self.endpoint.token(), []
        self.page.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
        self.page.click("#aiHttpNew")
        self.assertIn("The token in use now stops working at once", asked[0])
        self.assertTrue(asked[0].endswith("has to get the new one: the line above its setting says how."), asked[0])
        self.assertEqual(self.endpoint.token(), old, "nothing without a yes")
        self.page.once("dialog", lambda d: d.accept())
        self.page.click("#aiHttpNew")
        self.toast("New token made. The line above each setting says how that assistant gets it.")
        new = self.endpoint.token()
        self.assertNotEqual(new, old)
        self.assertFalse(self.in_page(new), "hidden before, so hidden now")
        self.assertEqual(self.focus(), "aiHttpNew")
        with mock.patch.object(self.endpoint, "token", side_effect=OSError(28, "No space left on device")):
            self.page.once("dialog", lambda d: d.accept())
            self.page.click("#aiHttpNew")
            self.toast("The new token couldn't be saved")
        self.errors = [e for e in self.errors if "500" not in e]  # the failed request, as the browser logs it

    def test_a_port_in_use(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            self.addCleanup(self.app.cfg.data.__setitem__, "assistants", self.app.cfg.data["assistants"])
            self.app.cfg.data["assistants"] = {"http_port": port}
            self.open_tab(on=False)
            self.page.click("[data-setting=mcp_http]")
            said = f"Not listening: port {port} is in use by another program"
            self.toast(said)
            alert = self.page.inner_text(".ai-http .rm-error[role=alert]")
            for part in (f"{said}.", "Close that program, then try again.", f"{self.app.cfg.storage}/config.toml",
                         "Then use Quit Sedjem in Settings, start it again with"):
                self.assertIn(part, alert)
            self.assertEqual(self.page.locator(".ai-http :is(input[readonly], .ai-snippet)").count(), 0,
                             "no address that wouldn't answer")
            self.page.click("#aiHttpRetry")
            self.page.wait_for_function("() => document.querySelectorAll('.toast').length > 1")
            self.assertEqual(self.focus(), "aiHttpRetry")
            old = self.endpoint.token()  # which assistants may have sent to the program that has the port
            self.assertIn("If you don't know that program", self.page.inner_text("#aiHttpNewHint"))
            asked = []  # and the settings aren't on the page yet
            self.page.once("dialog", lambda d: (asked.append(d.message), d.accept()))
            self.page.click("#aiHttpNew")
            self.toast("New token made. Once Sedjem listens, the line above each setting says how that assistant gets it.")
            self.assertTrue(asked[0].endswith("the new one: once Sedjem listens, the line above its setting says how."), asked[0])
            self.assertNotEqual(self.endpoint.token(), old)
            self.assertEqual(self.focus(), "aiHttpNew")
        self.page.click("#aiHttpRetry")
        self.toast(f"Listening on http://127.0.0.1:{port}/mcp")
        self.assertEqual(self.focus(), "ai-http-h", "the button has gone")

    def test_other_reasons_for_not_listening(self):
        self.open_tab(on=False)
        for fix, text, here, not_here in (("port", "http_port in config.toml must be a port number", "Set another port", "Close"),
                                          ("token", "the token couldn't be saved", "until this is solved", "http_port")):
            with mock.patch.object(self.endpoint, "listen", side_effect=mcp_http.Trouble(fix, text)):
                self.turn(True)
            self.page.evaluate("() => loadAssistants()")
            self.page.wait_for_selector(f".ai-http .rm-error >> text=Not listening: {text}")
            self.assertIn(here, self.page.inner_text(".ai-http .rm-error"))
            self.assertNotIn(not_here, self.page.inner_text(".ai-http .rm-error p"))
            self.assertEqual(self.page.locator("#aiHttpNew").count(), 0, "no other program was asked")
            self.turn(False)

    def test_copies_of_a_transcription_have_no_token(self):
        self.page.add_init_script(COPIES + "navigator.clipboard.writeText = async (t) => { window.__copied.push(t); };")
        self.turn(True)
        token = self.endpoint.token()
        self.open(f"#/job/{MEETING}")
        self.page.wait_for_selector("#aiPanel")
        self.open_settings("assistants")
        self.page.wait_for_selector("#aiHttpShow")
        self.show()
        self.page.keyboard.press("Escape")
        for selector in ("#copyDetails", "#copyBtn"):
            self.page.eval_on_selector(selector, "e => e.click()")
        self.page.wait_for_function("() => __copied.length === 2")
        self.assertIn("Sprint planning", self.page.evaluate("() => __copied[0]"))
        self.assertNotIn(token, json.dumps(self.page.evaluate("() => __copied")))

    def test_dark_and_narrow(self):
        self.page.set_viewport_size({"width": 390, "height": 800})
        self.page.emulate_media(color_scheme="dark")
        self.open_tab()

        def wide():
            return max(self.page.evaluate("""() => [document.documentElement.scrollWidth - innerWidth,
                ...[...document.querySelectorAll('#set-panel, #set-panel :is(.ai-http, .ai-http-sub, .ai-http-row, .ai-snippet, .ai-code, .rm-error)')]
                    .map((e) => e.scrollWidth - e.clientWidth)]"""))
        self.assertLessEqual(wide(), 0, "no sideways scrolling")
        self.show()
        self.assertLessEqual(wide(), 0, "with the token shown")
        self.turn(False)
        with mock.patch.object(self.endpoint, "listen", side_effect=mcp_http.Trouble("program", "port 8767 is in use by another program")):
            self.turn(True)
        self.page.evaluate("() => loadAssistants()")
        self.page.wait_for_selector("#aiHttpRetry")
        self.assertLessEqual(wide(), 0, "not listening")


if __name__ == "__main__":
    unittest.main()
