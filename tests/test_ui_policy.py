"""Browser tests of what keeps other websites and injected script away from the app's page (app/server.py): another
site open in the same browser can't play a recording or frame the page, the page's Content-Security-Policy stops what
the page doesn't use, and every way of opening the app still works. That no page of the other browser tests goes
against its policy is checked by UiTestCase itself (tests/ui_support.py).
Headless Chromium against a Sedjem server with demo transcripts (see tests/ui_support.py). The other site is a server
of its own on this computer, opened as localhost, which is another site than 127.0.0.1.
Run: .venv/bin/python -m unittest discover -s tests -p "test_ui_policy.py" -v
"""
import contextlib
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest import mock

from ui_support import UiTestCase  # (puts the project on the path)

from app import desktop, server

try:
    from webview.util import load_js_files
except ImportError:  # requirements-desktop.txt isn't installed
    load_js_files = None

JOB = "20260925-220000-aaaa"
VIDEO = "20260925-220100-bbbb"


class OtherSite(BaseHTTPRequestHandler):
    page = ""

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = self.page.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Policy(UiTestCase):
    jobs = ({"jid": JOB}, {"jid": VIDEO, "title": "Sprint demo", "video": (640, 360)})

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = type("Site", (OtherSite,), {})
        cls.other = ThreadingHTTPServer(("127.0.0.1", 0), cls.site)
        threading.Thread(target=cls.other.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.other.shutdown()
        cls.other.server_close()
        super().tearDownClass()

    def fresh_page(self):
        """A page in a new browser context that has nothing stored, and the app's answers to it as [path, status]."""
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page, answers = context.new_page(), []
        page.on("response", lambda r: r.url.startswith(self.base) and
                answers.append((r.url.removeprefix(self.base).partition("?")[0], r.status)))
        return page, answers

    def other_site(self, html):
        self.site.page = f"<!doctype html><title>Another site</title>{html}"
        return f"http://localhost:{self.other.server_address[1]}/"

    def wait_for_app(self, page):
        page.wait_for_function("() => typeof S !== 'undefined' && S.status", timeout=30_000)
        self.assertEqual(page.locator("#noAccess").count(), 0)

    # ---- another site ---------------------------------------------------------------------------------
    @contextlib.contextmanager
    def noted(self, header):
        """The server's answers to requests for a job, as (path, header, status): the browser keeps a refused media
        element's, and those it asked for ahead, from the tests."""
        answers, send = [], server.Handler.send_response

        def note(handler, status, *rest):
            if "/api/jobs/" in handler.path:
                answers.append((handler.path, handler.headers.get(header), status))
            return send(handler, status, *rest)

        with mock.patch.object(server.Handler, "send_response", note):
            yield answers

    def test_another_site_cant_play_a_recording_and_the_page_can(self):
        """Even with the address the page itself uses, signature included."""
        for jid, kind in ((JOB, "audio"), (VIDEO, "video")):
            with self.subTest(kind=kind):
                address = f"/api/jobs/{jid}/{kind}?sig={self.app.session.sign(jid)}"
                page, _ = self.fresh_page()
                with self.noted("Sec-Fetch-Site") as answers:
                    page.goto(self.other_site(f'<{kind} id="m" preload="auto" src="{self.base}{address}"></{kind}>'))
                    page.wait_for_function("() => document.getElementById('m').error")
                self.assertEqual(set(answers), {(address, "cross-site", 403)})
        for jid, element in ((JOB, "audio"), (VIDEO, "video")):
            with self.subTest(element=element):
                self.open(f"#/job/{jid}")
                self.page.wait_for_selector(".line .text")
                if element == "video" and not self.page.evaluate(
                        """() => video.canPlayType('video/mp4; codecs="avc1.42E01E, mp4a.40.2"')"""):
                    self.skipTest("this browser can't play H.264 (a Chromium without its proprietary codecs)")
                self.page.wait_for_function(f"() => {element}.readyState >= 1")
                self.page.click("#playBtn")
                self.page.wait_for_function(f"() => !{element}.paused && {element}.currentTime > 0")

    def test_another_site_cant_open_a_recording_it_had_the_browser_ask_for_ahead(self):
        """A speculation rule: Chromium asks for the address before the page goes there, as if the user had, and then
        opens the tab with the answer it has. The other site is once localhost and once another port of 127.0.0.1."""
        port = self.other.server_address[1]
        for host in ("localhost", "127.0.0.1"):
            for ahead in ("prefetch", "prerender"):
                for jid, kind in ((JOB, "audio"), (VIDEO, "video")):
                    with self.subTest(host=host, ahead=ahead, kind=kind), self.noted("Sec-Purpose") as answers:
                        address = f"/api/jobs/{jid}/{kind}?sig={self.app.session.sign(jid)}"
                        rule = json.dumps({ahead: [{"urls": [self.base + address], "eagerness": "immediate"}]})
                        page, _ = self.fresh_page()
                        self.other_site(f'<script type="speculationrules">{rule}</script>')
                        page.goto(f"http://{host}:{port}/")
                        deadline = time.monotonic() + 10
                        while not answers and time.monotonic() < deadline:
                            page.wait_for_timeout(50)
                        self.assertTrue(answers, "the browser asked ahead")
                        self.assertTrue(answers[0][1].startswith("prefetch"), answers)
                        page.evaluate("(address) => { location.href = address; }", self.base + address)
                        page.wait_for_url(self.base + address)
                        self.assertEqual(page.locator("audio, video").count(), 0, "no player for the recording")
                        self.assertIn("cross-site request refused", page.inner_text("body"))
                        self.assertEqual({status for _, _, status in answers}, {403})

    def test_another_site_cant_frame_the_page(self):
        page, answers = self.fresh_page()
        page.goto(self.other_site(f'<iframe src="{self.base}/"></iframe>'), wait_until="load")
        self.assertEqual(answers, [("/", 403)])

    # ---- the ways in ----------------------------------------------------------------------------------
    def test_the_login_page_opens_the_app_and_a_transcription(self):
        """What the app opens in a browser, at a start and for a click on a notification: a local file."""
        port = self.server.server_address[1]
        for job, route in ((None, ""), (JOB, f"#/job/{JOB}")):
            with self.subTest(job=job):
                page, answers = self.fresh_page()
                page.goto(self.app.session.login_page(port, job=job).as_uri())
                page.wait_for_url(f"{self.base}/{route}", timeout=15_000)
                self.wait_for_app(page)
                page.reload()
                self.wait_for_app(page)
                if job:  # the player has the recording too
                    page.wait_for_function("() => audio.readyState >= 1")
                    self.assertIn(f"/api/jobs/{job}/audio", [path for path, _ in answers])
                self.assertIn(("/", 200), answers)
                self.assertLessEqual({status for _, status in answers}, {200, 206})  # 206: the player asks for a range

    def test_an_address_typed_and_a_link_open_the_page(self):
        """The page opens, and says that it has no access, since neither carries the secret (app/session.py)."""
        for start in (f"{self.base}/", self.other_site(f'<a href="{self.base}/">Sedjem</a>')):
            with self.subTest(start=start):
                page, answers = self.fresh_page()
                page.goto(start)
                if page.locator("a", has_text="Sedjem").count() and not start.startswith(self.base):
                    page.click("a")
                page.wait_for_selector("#noAccess", timeout=15_000)
                page.reload()
                page.wait_for_selector("#noAccess", timeout=15_000)
                self.assertNotIn(403, [status for _, status in answers])

    def test_a_link_opens_the_app_in_a_tab_that_has_access(self):
        self.open()
        self.page.goto(self.other_site(f'<a href="{self.base}/#/job/{JOB}">Sedjem</a>'))
        self.page.click("a")
        self.page.wait_for_selector(".line .text")
        self.page.go_back()
        self.page.go_forward()
        self.page.wait_for_selector(".line .text")

    # ---- the policy -----------------------------------------------------------------------------------
    def test_injected_script_and_other_hosts_are_stopped(self):
        """What a text that got past the escaping could try. It also shows that UiTestCase sees policy errors."""
        self.open()
        self.page.evaluate("""() => {
            window.ran = [];
            document.getElementById("view").insertAdjacentHTML("beforeend", `<img src="/static/none.png" onerror="ran.push('handler')">
                <img src="https://outside.invalid/x.png"><iframe srcdoc="<script>parent.ran.push('frame')</script>"></iframe>
                <a id="js" href="javascript:ran.push('link')">x</a>`);
            const s = document.createElement("script"); s.textContent = "ran.push('inline')"; document.head.append(s);
            document.getElementById("js").click();
            fetch("https://outside.invalid/").catch(() => ran.push("fetch refused"));
            setTimeout(() => { try { eval("ran.push('eval')"); } catch (e) { ran.push(e.name); } });
        }""")
        self.page.wait_for_function("() => ran.length >= 2")
        self.page.wait_for_timeout(500)
        self.assertEqual(sorted(self.page.evaluate("ran")), ["EvalError", "fetch refused"])
        seen = "\n".join(self.policy_errors)
        for rule in ("img-src", "script-src", "connect-src"):
            self.assertIn(rule, seen)
        self.policy_errors.clear()
        self.errors.clear()

    def test_the_theme_is_set_before_the_page_is_drawn(self):
        context = self.browser.new_context(color_scheme="dark")
        self.addCleanup(context.close)
        page = context.new_page()
        page.add_init_script("""new MutationObserver((_, seen) => {
            if (document.body) { window.themeAtBody = document.documentElement.dataset.theme || "none"; seen.disconnect(); }
        }).observe(document, { childList: true, subtree: true });""")
        page.goto(f"{self.base}/")
        self.assertEqual(page.evaluate("themeAtBody"), "dark")

    def test_the_bridge_of_the_native_window_works_only_at_its_address(self):
        """pywebview's own scripts, put into the page as WebView2 does (ExecuteScript: past the policy, but not the
        eval and new Function inside them). The self-test's --window opens the real window (app/selftest.py)."""
        if load_js_files is None:
            self.skipTest("pywebview is not installed (pip install -r requirements-desktop.txt)")
        stub = SimpleNamespace(uid="master", js_api_endpoint=None, text_select=True, zoomable=False, draggable=False,
                               easy_drag=False, frameless=False, state={})
        code, finish = load_js_files(stub, "edgechromium")
        functions = json.dumps([{"func": "session", "params": []}])
        # Python's side: each call comes as a message, and its answer goes back through eval (Window.evaluate_js)
        python = """(window.chrome ??= {}).webview = { postMessage: ([name, , id]) => setTimeout(() => eval(
            `window.pywebview._returnValuesCallbacks["${name}"]["${id}"]({ value: '"the secret"' })`)) }; 0"""
        for address, works in ((desktop.native_address(f"{self.base}/"), True), (f"{self.base}/", False)):
            with self.subTest(address=address):
                self.page.goto(address)
                cdp = self.context.new_cdp_session(self.page)
                results = [cdp.send("Runtime.evaluate", {"expression": text, "awaitPromise": True, "returnByValue": True,
                                                         "allowUnsafeEvalBlockedByCSP": False})
                           for text in (python, code + "\n;0", finish % {"functions": functions} + "\n;0",
                                        "window.pywebview.api.session ? window.pywebview.api.session() : null")]
                self.assertEqual("exceptionDetails" in results[2], not works, results[2])
                self.assertEqual(results[3]["result"].get("value"), "the secret" if works else None)
        self.policy_errors.clear()  # the page of a browser, which refused the bridge
        self.errors.clear()


if __name__ == "__main__":
    unittest.main()
