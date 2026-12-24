"""Tests for assistants over HTTP (app/mcp_http.py), on demo data folders made here. Each listener takes a free port
of 127.0.0.1, never the real one (8767), and nothing touches your own data or the network.

  Checks        who may ask, each check with its answer and their order; no answer that a web page could read, none
                that is a page; what a request that isn't HTTP gets
  Version2026   2026-07-28: headers that must repeat the body, and the status of each error
  Handshake     2025-03-26 to 2025-11-25: initialize, notifications, batches
  Sessions      the session id: signed, with nothing kept, good after a restart, ended by a new token
  Ended         a request, or a batch, that is being answered when the switch goes off or a new token is made
  OfficialSdk   the official MCP SDK (requirements-dev.txt) as the client, in both
  Listening     the switch, a port in use, the bind, the limits, and the connections that are open when it stops
  Token         made at the first switch-on, kept, replaced, in one private file, in no log and no answer
  SameRules     the switches, hiding, saving and the log hold as they do over stdio
  TheApp        the job tools, through the app's own API, the two entry points, and the check of --self-test

What each tool answers is tested in tests/test_mcp.py.
Run: .venv/bin/python -m unittest discover -s tests -p "test_mcp_http.py" -v
"""
import base64
import contextlib
import errno
import hmac
import http.client
import io
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_mcp as stdio  # noqa: E402  (its demo data folder; imported as a module, so its tests don't run twice)

from app import __main__ as cli  # noqa: E402
from app import assistants, desktop, engines, mcp, mcp_http, selftest, server  # noqa: E402
from app.config import Config  # noqa: E402
from app.jobs import Store  # noqa: E402

try:
    import anyio
    from mcp import types as sdk_types
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared._httpx_utils import create_mcp_http_client
    from mcp.shared.exceptions import MCPError
except ImportError:  # the SDK is only for these tests: pip install -r requirements-dev.txt
    ClientSession = None

MEETING = stdio.MEETING
CLIENT = {"name": "sedjem-tests", "version": "1.0"}
MODERN = "2026-07-28"
SEARCH = {"name": "search", "arguments": {"query": "deadline"}}
# A Sedjem of its own on the data folder given: it listens, runs one tool that doesn't end, and quits when stdin ends
RUNNING = """
import sys, time
from pathlib import Path
from app import mcp, mcp_http
from app.config import Config
from app.jobs import Store
cfg = Config(home=Path(sys.argv[1]))
mcp.TOOL["list_courses"]["run"] = lambda lib, call: (print("running", flush=True), time.sleep(60))[1]
endpoint = mcp_http.Endpoint(cfg, Store(cfg.storage))
endpoint.start()
print("listening" if endpoint.view()["listening"] else endpoint.view(), flush=True)
sys.stdin.read()
endpoint.stop()
"""


def rpc(method, params=None, rid=1):
    return {"jsonrpc": "2.0", "id": rid, "method": method, **({} if params is None else {"params": params})}


def meta(version=MODERN):
    return {mcp.VERSION_KEY: version, mcp.CAPABILITIES_KEY: {}, mcp.CLIENT_KEY: CLIENT}


class Case(unittest.TestCase):
    """A demo data folder, and its listener on a free port with the switch on."""
    on = True

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-mcp-http-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        stdio.demo(self.home)
        self.config_port(0)
        self.cfg = Config(home=self.home)
        self.endpoint = self.new_endpoint()
        if self.on:
            self.cfg.save_settings(mcp_http=True)
            self.endpoint.start()
            self.assertTrue(self.endpoint.view()["listening"], self.endpoint.view())

    def config_port(self, port):
        (self.home / "app_data" / "config.toml").write_text(f"[assistants]\nhttp_port = {json.dumps(port)}\n", encoding="utf-8")

    def new_endpoint(self, cfg=None):
        endpoint = mcp_http.Endpoint(cfg or self.cfg, Store(self.cfg.storage))
        self.addCleanup(endpoint.stop)
        return endpoint

    @property
    def port(self):
        return self.endpoint.listener.server_address[1]

    def connection(self, port=None):
        c = http.client.HTTPConnection("127.0.0.1", port or self.port, timeout=20)
        self.addCleanup(c.close)
        return c

    def ask(self, body=None, headers=None, method="POST", path="/mcp", connection=None):
        """(status, headers, answer) of one request. body: a message, or bytes as they are. headers: on top of the
        right ones; None leaves one out, and a list sends it more than once."""
        data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
        c = connection or self.connection()
        host = f"127.0.0.1:{c.port}"
        send = {"Host": host, "Authorization": f"Bearer {self.endpoint.token()}", "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream", "Content-Length": str(len(data or b"")), **(headers or {})}
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for name, value in send.items():
            for v in value if isinstance(value, list) else [] if value is None else [value]:
                c.putheader(name, v)
        c.endheaders(data)
        r = c.getresponse()
        got = r.read()
        return r.status, r.headers, json.loads(got) if got else None

    def refused(self, status, code=mcp.INVALID_REQUEST, **request):
        got, headers, answer = self.ask(request.pop("body", rpc("server/discover", {"_meta": meta()})), **request)
        self.assertEqual(got, status, answer)
        if answer is not None:
            self.assertEqual((answer["jsonrpc"], answer["error"]["code"]), ("2.0", code))
        return headers, answer

    def modern(self, method, params=None, headers=None, version=MODERN, **request):
        """A 2026-07-28 request with the headers it needs."""
        params = {**(params or {}), "_meta": meta(version)}
        named = params.get(mcp_http.NAMED.get(method, ""))
        return self.ask(rpc(method, params), {"MCP-Protocol-Version": version, "Mcp-Method": method, "Mcp-Name": named,
                                              **(headers or {})}, **request)

    def hello(self, version="2025-11-25", **request):
        """(the headers a session's requests send, the answer to initialize)."""
        status, headers, answer = self.ask(rpc("initialize", {"protocolVersion": version, "capabilities": {},
                                                              "clientInfo": CLIENT}), **request)
        self.assertEqual(status, 200, answer)
        return {"Mcp-Session-Id": headers["Mcp-Session-Id"]}, answer["result"]


class Checks(Case):
    def test_a_right_request_is_answered(self):
        status, headers, answer = self.modern("server/discover")
        self.assertEqual((status, headers["Content-Type"]), (200, "application/json"))
        self.assertIn(MODERN, answer["result"]["supportedVersions"])
        self.assertEqual((headers["Cache-Control"], headers["X-Content-Type-Options"]), ("no-store", "nosniff"))

    def test_only_the_literal_address_is_a_host(self):
        for host in (f"localhost:{self.port}", f"[::1]:{self.port}", f"evil.example:{self.port}", "evil.example",
                     "127.0.0.1", f"127.0.0.1:{self.port + 1}", f"127.0.0.1.nip.io:{self.port}", "", None,
                     [f"127.0.0.1:{self.port}", "evil.example"]):
            with self.subTest(host=host):
                self.refused(403, headers={"Host": host})

    def test_any_origin_is_refused(self):
        for origin in ("https://evil.example", "null", "", f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}",
                       "vscode-file://vscode-app"):
            with self.subTest(origin=origin):
                self.refused(403, headers={"Origin": origin})

    def test_a_browsers_marks_are_refused(self):
        """A page's request without an Origin (an image, a frame, a speculation rule), as the app's own server
        refuses them; what a program's own request in Chromium says is let through."""
        for headers in ({"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "same-origin"},
                        {"Sec-Fetch-Site": "none", "Sec-Purpose": "prefetch"}):
            with self.subTest(headers):
                self.refused(403, headers=headers)
                self.refused(403, headers={**headers, "Authorization": None}, method="GET", body=b"")
        self.assertEqual(self.modern("ping", headers={"Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "no-cors"})[0], 200)
        self.assertEqual(self.modern("ping", headers={"Sec-Fetch-Mode": "cors"})[0], 200, "what Node.js's fetch sends")

    def test_every_other_path_gets_404(self):
        for path in ("/", "/mcp/", "/mcp?token=x", "/MCP", "/api/status", "/api/ping", "/static/app.js", "/sse",
                     "/.well-known/oauth-protected-resource", "http://127.0.0.1/mcp"):
            with self.subTest(path):
                self.refused(404, path=path)
                self.refused(404, path=path, method="GET", body=b"", headers={"Authorization": None})

    def test_no_token_and_a_wrong_token_get_the_same_401(self):
        token = self.endpoint.token()
        answers = set()
        for value in (None, "", "Bearer", "Bearer ", f"Bearer {'x' * 43}", f"Bearer {token[:-1]}", f"Bearer {token}x",
                      f"Basic {token}", token, f"Bearer {token} {token}", f"Bearer {'x' * 5000}", "Bearer \xe9\xe8",
                      [f"Bearer {token}", "Bearer x"]):
            with self.subTest(value=value):
                headers, answer = self.refused(401, headers={"Authorization": value})
                self.assertEqual(headers["WWW-Authenticate"], 'Bearer realm="sedjem"')
                answers.add(json.dumps(answer))
        self.assertEqual(len(answers), 1)
        self.assertEqual(self.modern("ping", headers={"Authorization": f"bearer {token}"})[0], 200, "the scheme in any case")

    def test_the_token_is_compared_with_compare_digest(self):
        with mock.patch.object(mcp_http.hmac, "compare_digest", wraps=hmac.compare_digest) as compared:
            self.refused(401, headers={"Authorization": f"Bearer {'x' * 43}"})
        (given, right), _ = compared.call_args
        self.assertEqual((compared.call_count, len(given), len(right)), (1, 32, 32), "two hashes of one length")

    def test_only_post(self):
        for method in ("GET", "HEAD", "DELETE", "PUT", "PATCH", "OPTIONS"):
            with self.subTest(method):
                headers, answer = self.refused(405, method=method, body=b"")
                self.assertEqual(headers["Allow"], "POST")
                self.assertEqual(answer is None, method == "HEAD")
        headers, answer = self.refused(501, method="BREW", body=b"")
        self.assertEqual(headers["Content-Type"], "application/json", "not http.server's page")

    def test_the_content_type_must_be_json(self):
        for value in (None, "", "text/plain", "application/x-www-form-urlencoded", "text/plain; application/json"):
            with self.subTest(value=value):
                self.refused(415, headers={"Content-Type": value})
        self.assertEqual(self.modern("ping", headers={"Content-Type": "Application/JSON; charset=utf-8"})[0], 200)

    def test_the_client_must_accept_json(self):
        for value in ("text/html", "text/event-stream", ""):
            with self.subTest(value=value):
                self.refused(406, headers={"Accept": value})
        for value in (None, "*/*", "application/*;q=0.5", "text/event-stream, application/json", ["text/event-stream", "application/json"]):
            with self.subTest(value=value):
                self.assertEqual(self.modern("ping", headers={"Accept": value})[0], 200)

    def test_the_length_must_be_said(self):
        for headers in ({"Content-Length": None}, {"Content-Length": "x"}, {"Content-Length": "-1"}, {"Content-Length": ["2", "2"]},
                        {"Transfer-Encoding": "chunked"}, {"Content-Length": None, "Transfer-Encoding": "chunked"}):
            with self.subTest(headers):
                self.refused(411, headers=headers)

    def test_a_body_over_8_mb_gets_413(self):
        for length in (str(mcp.MAX_MESSAGE + 1), "9" * 400):
            self.refused(413, headers={"Content-Length": length})
        whole = json.dumps(rpc("ping")).encode()
        self.refused(413, body=whole + b" " * (mcp.MAX_MESSAGE + 1 - len(whole)))  # sent in full, and still answered
        sid, _ = self.hello()
        self.assertEqual(self.ask(whole + b" " * (mcp.MAX_MESSAGE - len(whole)), sid)[0], 200, "8 MB is taken")

    def test_a_body_that_is_not_json(self):
        for body in (b"", b"{nope", b"\xff\xfe\xfd", b"[" * 100_000):
            with self.subTest(body=body[:10]):
                self.refused(400, mcp.PARSE_ERROR, body=body)

    def test_the_order_of_the_checks(self):
        """Each request fails its check and every one after it: the first is the one that answers."""
        wrong = [(403, {"Host": "evil.example"}), (403, {"Origin": "null"}), (404, {}), (401, {"Authorization": None}),
                 (405, {}), (415, {"Content-Type": "text/plain"}), (406, {"Accept": "text/html"}),
                 (413, {"Content-Length": str(mcp.MAX_MESSAGE * 2)})]
        for i, (status, _) in enumerate(wrong):
            with self.subTest(i, status=status):
                self.refused(status, headers={k: v for _, h in wrong[i:] for k, v in h.items()},
                             path="/other" if i <= 2 else "/mcp", method="GET" if i <= 4 else "POST")

    def test_a_refusal_closes_the_connection_and_an_error_of_a_message_does_not(self):
        self.assertEqual(self.refused(401, headers={"Authorization": None})[0]["Connection"], "close")
        c = self.connection()
        self.assertIsNone(self.refused(400, mcp.PARSE_ERROR, body=b"{", connection=c)[0]["Connection"])
        sock = c.sock
        self.assertEqual(self.modern("ping", connection=c)[0], 200)
        self.assertIs(c.sock, sock, "the same connection")

    def test_a_preflight_gets_no_cors_header(self):
        for headers in ({"Origin": "https://evil.example"}, {}):
            got, _ = self.refused(403 if headers else 405, method="OPTIONS", body=b"", headers={
                **headers, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization"})
            self.assertEqual([k for k in got if k.lower().startswith("access-control")], [])

    def test_no_answer_is_a_page_or_can_be_read_by_one(self):
        def raw(sent):
            with socket.create_connection(("127.0.0.1", self.port), timeout=20) as s:
                s.sendall(sent)
                return b"".join(iter(lambda: s.recv(65536), b""))
        answers = [raw(b"NOT HTTP AT ALL <b>x</b>\r\n\r\n"), raw(b"GET /<script>x</script> HTTP/1.1\r\n\r\n"),
                   raw(b"GET / HTTP/9.9\r\n\r\n"), raw(b"BREW /mcp HTTP/1.1\r\n\r\n"), raw(b"\x16\x03\x01\x02\x00\x01\r\n\r\n"),
                   raw(b"GET /" + b"x" * 70_000 + b" HTTP/1.1\r\n\r\n"),
                   raw(b"GET / HTTP/1.1\r\n" + b"".join(b"X-%d: y\r\n" % i for i in range(200)) + b"\r\n")]
        for answer in answers:
            with self.subTest(answer[:60]):
                self.assertTrue(answer, "it is answered")
                lower = answer.lower()
                for part in (b"text/html", b"<script", b"<b>", b"<html", b"access-control", b"python/"):
                    self.assertNotIn(part, lower)
                self.assertIn(b'"jsonrpc":"2.0"', answer)

    def test_no_answer_names_sedjem_in_a_header_or_can_be_loaded_by_a_page(self):
        """A page's request without CORS then fails as it does on a port where nothing listens."""
        for name, answer in {"an answer": self.modern("ping"), "a notification": self.ask({"jsonrpc": "2.0", "method": "x"}, self.hello()[0]),
                             "another host": self.ask(headers={"Host": "x"}), "an origin": self.ask(headers={"Origin": "null"}),
                             "a method that isn't one": self.ask(method="NOPE"), "a path": self.ask(path="/x")}.items():
            with self.subTest(name):
                self.assertEqual(answer[1].get_all("Cross-Origin-Resource-Policy"), ["same-origin"])
                self.assertIsNone(answer[1]["Server"])
                self.assertIsNotNone(answer[1]["Date"])

    def test_the_app_secret_does_not_open_the_endpoint(self):
        from app import session
        secret = session.Session(self.cfg.storage).secret
        self.refused(401, headers={"Authorization": f"Bearer {secret}", session.HEADER: secret, "X-Sedjem": "1"})
        self.refused(401, headers={"Authorization": None, session.HEADER: secret})

    def test_a_bug_answers_that_request_only(self):
        with mock.patch.object(mcp_http.Handler, "route", side_effect=RuntimeError("a bug")), \
                mock.patch.object(mcp, "say") as said:
            _, answer = self.refused(500, mcp.INTERNAL_ERROR)
        self.assertEqual(answer["error"]["message"], "Internal error", "no details reach the client")
        self.assertIn("a bug", said.call_args.args[0])
        self.assertEqual(self.modern("ping")[0], 200)


class Version2026(Case):
    def mismatch(self, headers, method="tools/call", params=SEARCH):
        status, _, answer = self.modern(method, params, headers)
        self.assertEqual((status, answer["id"], answer["error"]["code"]), (400, 1, -32020), answer)
        return answer["error"]["message"]

    def test_discover(self):
        status, headers, answer = self.modern("server/discover")
        self.assertEqual(status, 200)
        self.assertEqual(answer["result"]["supportedVersions"], [MODERN, "2025-11-25", "2025-06-18", "2025-03-26"],
                         "not 2024-11-05, which has another transport")
        self.assertNotIn("Mcp-Session-Id", headers)

    def test_a_tool_call(self):
        status, _, answer = self.modern("tools/call", SEARCH)
        self.assertEqual((status, answer["result"]["resultType"]), (200, "complete"))
        self.assertIn("deadline", answer["result"]["content"][0]["text"])
        self.assertEqual(assistants.read_log(self.cfg)[0]["client"], "sedjem-tests 1.0")

    def test_the_headers_must_repeat_the_body(self):
        for name, wrong in (("Mcp-Method", "tools/list"), ("Mcp-Method", None), ("Mcp-Method", ["tools/call", "tools/call"]),
                            ("Mcp-Name", "get_transcript"), ("Mcp-Name", None), ("Mcp-Name", "Search"),
                            ("MCP-Protocol-Version", None), ("MCP-Protocol-Version", "2025-11-25"),
                            ("MCP-Protocol-Version", [MODERN, "2025-11-25"])):
            with self.subTest(name, wrong=wrong):
                self.assertIn(name, self.mismatch({name: wrong}))
        self.assertIn("Mcp-Name", self.mismatch({"Mcp-Name": "study_notes"}, "prompts/get", {"name": "summarize"}))
        self.assertIn("Mcp-Name", self.mismatch({"Mcp-Name": None}, "resources/read", {"uri": f"sedjem://transcript/{MEETING}"}))
        self.assertEqual(assistants.read_log(self.cfg), [], "nothing was asked")

    def test_a_name_in_base64(self):
        encoded = f"=?base64?{base64.b64encode(b'search').decode()}?="
        self.assertEqual(self.modern("tools/call", SEARCH, {"Mcp-Name": encoded})[0], 200)
        for bad in ("=?base64?!!!?=", "=?base64?/w==?=", f"=?base64?{base64.b64encode(b'other').decode()}?="):
            self.assertIn("Mcp-Name", self.mismatch({"Mcp-Name": bad}))

    def test_an_unknown_method_gets_404(self):
        status, _, answer = self.modern("nope/nope")
        self.assertEqual((status, answer["id"], answer["error"]["code"]), (404, 1, mcp.NO_METHOD))

    def test_an_unsupported_version_gets_the_list(self):
        for version in ("2025-11-25", "2024-11-05", "2027-01-01"):
            status, _, answer = self.modern("tools/list", version=version)
            self.assertEqual((status, answer["error"]["code"]), (400, mcp.UNSUPPORTED_VERSION), version)
            self.assertEqual(answer["error"]["data"], {"supported": [MODERN, "2025-11-25", "2025-06-18", "2025-03-26"],
                                                       "requested": version})

    def test_without_the_envelope(self):
        for params in (None, {}, {"_meta": {}}, {"_meta": 3}):
            status, _, answer = self.ask(rpc("tools/list", params), {"MCP-Protocol-Version": MODERN, "Mcp-Method": "tools/list"})
            self.assertEqual((status, answer["error"]["code"]), (400, mcp.INVALID_PARAMS), params)

    def test_a_resource_that_is_not_there(self):
        status, _, answer = self.modern("resources/read", {"uri": f"sedjem://transcript/{MEETING[:-4]}ffff"})
        self.assertEqual((status, answer["error"]["code"]), (400, mcp.INVALID_PARAMS))
        status, _, answer = self.modern("tools/call", {"name": "get_transcript", "arguments": {"id": "20200101-000000-0000"}})
        self.assertEqual((status, answer["result"]["isError"]), (200, True), "a tool's own refusal is an answer")

    def test_a_notification_gets_202(self):
        headers = {"MCP-Protocol-Version": MODERN, "Mcp-Method": "notifications/cancelled"}
        status, _, answer = self.ask({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"_meta": meta()}}, headers)
        self.assertEqual((status, answer), (202, None))

    def test_an_unsupported_version_is_refused_for_every_message(self):
        sid, _ = self.hello("2025-06-18")
        notification = {"jsonrpc": "2.0", "method": "notifications/cancelled"}
        for body, rid in ((rpc("ping"), 1), (rpc("tools/list"), 1), (notification, None),
                          ({**notification, "params": {"_meta": meta("1999-01-01")}}, None)):
            with self.subTest(body=body):
                _, answer = self.refused(400, mcp.UNSUPPORTED_VERSION, body=body, headers={**sid, "MCP-Protocol-Version": "1999-01-01"})
                self.assertEqual((answer["id"], answer["error"]["data"]["requested"]), (rid, "1999-01-01"))
        self.refused(400, mcp.UNSUPPORTED_VERSION, body={**notification, "params": {"_meta": meta("1999-01-01")}})

    def test_messages_that_are_none(self):
        headers = {"MCP-Protocol-Version": MODERN, "Mcp-Method": "ping"}
        for body in ([rpc("ping", {"_meta": meta()})], [], 7, None, "ping", {"id": 1}, {"jsonrpc": "1.0", "id": 1, "method": "ping"},
                     {**rpc("ping"), "id": None}, {**rpc("ping"), "method": ["ping"]}, {**rpc("ping"), "method": {}}):
            with self.subTest(body=body):
                self.refused(400, body=json.dumps(body).encode(), headers=headers)
        for method in (["ping"], {}, 5, None):  # with an envelope, so that the headers are compared
            self.refused(400, mcp_http.HEADER_MISMATCH, body={**rpc("ping", {"_meta": meta()}), "method": method}, headers=headers)


class Handshake(Case):
    def test_each_version(self):
        for version in ("2025-03-26", "2025-06-18", "2025-11-25"):
            with self.subTest(version):
                sid, hello = self.hello(version)
                self.assertEqual((hello["protocolVersion"], hello["serverInfo"]["name"]), (version, "sedjem"))
                self.assertRegex(sid["Mcp-Session-Id"], r"^[!-~]+$", "visible ASCII, as the specification asks")
                for headers in (sid, {**sid, "MCP-Protocol-Version": version}):  # (2025-03-26 has no such header)
                    self.assertEqual(self.ask({"jsonrpc": "2.0", "method": "notifications/initialized"}, headers)[::2], (202, None))
                    status, _, answer = self.ask(rpc("tools/list"), headers)
                    self.assertEqual(status, 200)
                    self.assertNotIn("resultType", answer["result"])
                    self.assertIn("search", [t["name"] for t in answer["result"]["tools"]])

    def test_2024_11_05_is_offered_the_newest(self):
        for asked in ("2024-11-05", "1999-01-01", MODERN):
            self.assertEqual(self.hello(asked)[1]["protocolVersion"], "2025-11-25", asked)

    def test_a_bad_initialize_gets_no_session(self):
        status, headers, answer = self.ask(rpc("initialize", {}))
        self.assertEqual((status, answer["error"]["code"]), (200, mcp.INVALID_PARAMS))
        self.assertNotIn("Mcp-Session-Id", headers)

    def test_a_batch_only_in_2025_03_26(self):
        batch = [rpc("ping", rid=3), {"jsonrpc": "2.0", "method": "notifications/initialized"}, rpc("prompts/list", rid=4)]
        for version in ("2025-03-26", "2025-06-18", "2025-11-25"):
            sid, _ = self.hello(version)
            status, _, answer = self.ask(batch, sid)
            if version == "2025-03-26":
                self.assertEqual((status, [a["id"] for a in answer]), (200, [3, 4]))
                self.assertEqual(self.ask(batch[1:2], sid)[::2], (202, None))
                self.assertEqual(self.ask([], sid)[0], 400)
            else:
                self.assertEqual((status, answer["error"]["code"]), (400, mcp.INVALID_REQUEST), version)

    def test_a_batch_has_at_most_100_messages(self):
        sid, _ = self.hello("2025-03-26")
        self.assertEqual(len(self.ask([rpc("ping", rid=i) for i in range(100)], sid)[2]), 100)
        with mock.patch.object(mcp.Server, "one") as one:
            _, answer = self.refused(400, body=[rpc("ping", rid=i) for i in range(101)], headers=sid)
        self.assertEqual(answer["error"]["message"], "Send at most 100 messages in one batch")
        one.assert_not_called()

    def test_errors_of_the_protocol_are_answers(self):
        sid, _ = self.hello()
        for method, params, code in (("nope/nope", None, mcp.NO_METHOD), ("tools/call", {"name": "nope"}, mcp.INVALID_PARAMS),
                                     ("resources/read", {"uri": "sedjem://x"}, mcp.NO_RESOURCE)):
            status, _, answer = self.ask(rpc(method, params), sid)
            self.assertEqual((status, answer["error"]["code"]), (200, code))
        for body in (7, "x", {"jsonrpc": "1.0", "id": 1, "method": "ping"}):
            self.assertEqual(self.ask(body, sid)[0], 400, body)
        self.assertEqual(self.ask({"jsonrpc": "2.0", "id": 9, "result": {}}, sid)[::2], (202, None), "an answer to nothing we asked")


class Sessions(Case):
    def test_none(self):
        for headers in (None, {"Mcp-Session-Id": ""}, {"MCP-Protocol-Version": "2025-06-18"}):
            self.refused(400, body=rpc("tools/list"), headers=headers)

    def test_one_that_was_not_signed_here(self):
        sid = self.hello()[0]["Mcp-Session-Id"]
        body, signature = sid.split(".")
        forged = mcp_http.b64(json.dumps({"v": "2025-11-25", "c": "Someone else", "n": ""}).encode())
        for bad in (sid[:-2] + ("AA" if sid[-2:] != "AA" else "BB"), body, body + ".", "." + signature, f"{forged}.{signature}", "x", "\xe9.\xe8"):
            with self.subTest(bad[:30]):
                self.refused(404, body=rpc("tools/list"), headers={"Mcp-Session-Id": bad})

    def test_another_version_than_agreed(self):
        sid, _ = self.hello("2025-06-18")
        self.refused(400, body=rpc("tools/list"), headers={**sid, "MCP-Protocol-Version": "2025-11-25"})

    def test_the_log_names_the_client_of_the_session(self):
        for name in ("Editor", "محرر", "x" * 500):
            self.ask(rpc("tools/call", SEARCH), self.hello_as({"name": name, "version": "2"}))
            self.assertEqual(assistants.read_log(self.cfg)[0]["client"], f"{name} 2"[:120])

    def hello_as(self, info):
        _, headers, _ = self.ask(rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": info}))
        return {"Mcp-Session-Id": headers["Mcp-Session-Id"]}

    def test_a_session_goes_on_after_a_restart(self):
        sid, _ = self.hello()
        self.endpoint.stop()
        self.endpoint = self.new_endpoint(Config(home=self.home))
        self.endpoint.start()
        self.assertEqual(self.ask(rpc("tools/list"), sid)[0], 200)

    def test_a_new_token_ends_the_old_one(self):
        sid, _ = self.hello()
        old, c = self.endpoint.token(), self.connection()
        self.assertEqual(self.ask(rpc("ping"), sid, connection=c)[0], 200)
        new = self.endpoint.token(new=True)
        self.assertNotEqual(old, new)
        self.refused(401, body=rpc("ping"), headers={**sid, "Authorization": f"Bearer {old}"}, connection=c)
        self.refused(404, body=rpc("ping"), headers=sid)
        self.assertEqual(self.ask(rpc("ping"), self.hello()[0])[0], 200)


@unittest.skipIf(ClientSession is None, "the MCP SDK is not installed (pip install -r requirements-dev.txt)")
class Ended(Case):
    """A request that is being answered when the switch goes off, or when a new token takes the place of its own."""

    def setUp(self):
        super().setUp()
        self.cfg.save_settings(mcp_write=True)
        self.ways = {"the switch is off": self.off, "a new token": lambda: self.endpoint.token(new=True)}

    def off(self):
        self.cfg.save_settings(mcp_http=False)
        self.endpoint.apply()

    def again(self):
        self.cfg.save_settings(mcp_http=True)
        self.endpoint.apply()

    def without_an_answer(self, body, headers):
        done, post = threading.Event(), mcp_http.Handler.do_POST
        with mock.patch.object(mcp_http.Handler, "do_POST", lambda handler: (post(handler), done.set())):
            with self.assertRaises((ConnectionError, http.client.BadStatusLine)):  # (Windows can report the end as a reset)
                self.ask(body, headers)
            self.assertTrue(done.wait(20))  # what is still done then comes after the client saw the end

    def test_a_batch_goes_no_further(self):
        save = rpc("tools/call", {"name": "save_version", "arguments": {"id": MEETING, "base_version": 1, "edits": [
            {"line": 5, "old": "Let's start the sprint planning now.", "new": "Let's start the sprint planning."}]}}, rid=2)
        for name, end in self.ways.items():
            with self.subTest(name):
                sid, _ = self.hello("2025-03-26")
                with mock.patch.dict(mcp.TOOL, {"list_courses": {**mcp.TOOL["list_courses"], "run": lambda lib, call: end() or "done"}}):
                    self.without_an_answer([rpc("tools/call", {"name": "list_courses"}), save], sid)
                self.assertNotIn("save_version", [e["action"] for e in assistants.read_log(self.cfg)])
                self.again()
        answer = self.ask([save], self.hello("2025-03-26")[0])[2]  # (the same save, when nothing ends it)
        self.assertFalse(answer[0]["result"].get("isError", False), answer)
        self.assertEqual(assistants.read_log(self.cfg)[0]["version"], 2)

    def test_what_was_running_is_not_answered(self):
        for name, end in self.ways.items():
            with self.subTest(name):
                with mock.patch.dict(mcp.TOOL, {"list_courses": {**mcp.TOOL["list_courses"], "run": lambda lib, call: end() or "done"}}):
                    self.without_an_answer(rpc("tools/call", {"name": "list_courses"}), self.hello()[0])
                self.again()

    def test_a_body_that_comes_after_the_end_is_not_acted_on(self):
        guard = mcp_http.Handler.guard
        for name, end in self.ways.items():
            with self.subTest(name):
                sid, _ = self.hello()
                with mock.patch.object(mcp_http.Handler, "guard", lambda h: (guard(h), end())[0]), \
                        mock.patch.object(mcp.Server, "one") as one:
                    self.without_an_answer(rpc("tools/call", SEARCH), sid)
                one.assert_not_called()
                self.again()


class OfficialSdk(Case):
    """The official MCP SDK connects as an assistant does, and checks every answer against the protocol's schema. It
    speaks 2026-07-28 and 2025-11-25; the requests above cover the two versions before."""

    def connect(self, era, token=None):
        got = {}

        async def session():
            headers = {"Authorization": f"Bearer {token or self.endpoint.token()}"}
            async with create_mcp_http_client(headers=headers) as client:
                async with streamable_http_client(self.endpoint.view()["url"], http_client=client) as (read, write):
                    async with ClientSession(read, write, client_info=sdk_types.Implementation(**CLIENT)) as s:
                        got["hello"] = await (s.discover() if era == "modern" else s.initialize())
                        got["version"] = s.protocol_version
                        got["tools"] = [t.name for t in (await s.list_tools()).tools]
                        got["search"] = await s.call_tool("search", {"query": "tokenizer", "course": "prompt"})
                        got["missing"] = await s.call_tool("get_transcript", {"id": "20200101-000000-0000"})
                        got["transcript"] = (await s.read_resource(f"sedjem://transcript/{MEETING}")).contents[0]
                        try:
                            await s.read_resource(f"sedjem://transcript/{MEETING[:-4]}ffff")
                        except MCPError as e:
                            got["not found"] = e.error.code
                        got["prompts"] = [p.name for p in (await s.list_prompts()).prompts]
                        got["summary"] = await s.get_prompt("summarize", {"transcript": "Sprint"})
                        got["complete"] = (await s.complete(sdk_types.PromptReference(type="ref/prompt", name="summarize"),
                                                            {"name": "transcript", "value": "spr"})).completion.values

        async def in_time():
            with anyio.fail_after(60):
                await session()
        anyio.run(in_time)
        return got

    def check(self, got):
        self.assertEqual(got["tools"], [t["name"] for t in mcp.TOOLS if t["needs"] is None])
        self.assertFalse(got["search"].is_error)
        self.assertIn("how the tokenizer cuts text", got["search"].content[0].text)
        self.assertTrue(got["missing"].is_error)
        self.assertIn("Mona: the project", got["transcript"].text)
        self.assertEqual(got["prompts"], ["summarize", "study_notes", "quiz", "flashcards", "meeting_minutes"])
        self.assertEqual([m.content.type for m in got["summary"].messages], ["text", "resource"])
        self.assertEqual(got["complete"], [f"Sprint planning ({MEETING})"])
        self.assertEqual({e["client"] for e in assistants.read_log(self.cfg)}, {"sedjem-tests 1.0"})

    def test_2026_connection(self):
        got = self.connect("modern")
        self.assertEqual((got["version"], got["not found"]), (MODERN, -32602))
        self.assertIn(MODERN, got["hello"].supported_versions)
        self.check(got)

    def test_handshake_connection(self):
        got = self.connect("legacy")
        self.assertEqual((got["version"], got["not found"]), ("2025-11-25", -32002))
        self.assertIn("quoted", got["hello"].instructions)
        self.check(got)

    def test_a_wrong_token_says_what_is_missing(self):
        for era in ("modern", "legacy"):
            with self.assertRaises(BaseExceptionGroup) as caught:
                self.connect(era, token="x" * 43)
            error = caught.exception
            while isinstance(error, BaseExceptionGroup):
                error = error.exceptions[0]
            self.assertIsInstance(error, MCPError, era)
            self.assertIn("Sedjem's token is needed", str(error))


class Watched(threading.Event):
    """An event that says when something has begun to wait for it."""

    def __init__(self):
        super().__init__()
        self.waited = threading.Event()

    def wait(self, timeout=None):
        self.waited.set()
        return super().wait(timeout)


class Listening(Case):
    on = False

    def turn(self, on):
        self.cfg.save_settings(mcp_http=on)
        self.endpoint.apply()

    def test_off_by_default(self):
        self.endpoint.start()
        self.assertEqual(self.endpoint.view(), {"on": False, "listening": False, "error": None, "fix": None,
                                                "url": "http://127.0.0.1:0/mcp"})
        self.assertFalse(self.cfg.secrets_path.exists(), "no token either")
        default = Config(storage=self.home / "elsewhere", home=self.home)
        self.assertIs(default.settings()["mcp_http"], False)
        self.assertEqual(mcp_http.Endpoint(default, None).view()["url"], "http://127.0.0.1:8767/mcp")

    def test_the_switch_starts_and_stops_it(self):
        self.turn(True)
        view, port = self.endpoint.view(), self.port
        self.assertEqual(view, {"on": True, "listening": True, "error": None, "fix": None,
                                "url": f"http://127.0.0.1:{port}/mcp"})
        listener = self.endpoint.listener
        self.turn(True)
        self.assertIs(self.endpoint.listener, listener, "saved again, nothing changes")
        self.turn(False)
        self.assertEqual((self.endpoint.view()["on"], self.endpoint.view()["listening"]), (False, False))
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", port), timeout=5)
        self.turn(True)
        self.assertEqual(self.modern("ping")[0], 200)

    def test_an_open_connection_ends_with_the_switch(self):
        self.turn(True)
        c = self.connection()
        self.assertEqual(self.modern("ping", connection=c)[0], 200)
        c.sock.settimeout(10)
        self.turn(False)
        with contextlib.suppress(ConnectionError):  # (Windows can report the end as a reset)
            self.assertEqual(c.sock.recv(1), b"", "it is closed, though it was open and quiet")

    def test_the_listener_binds_127_0_0_1_only(self):
        self.turn(True)
        self.assertEqual(self.endpoint.listener.socket.getsockname(), ("127.0.0.1", self.port))
        self.assertEqual(self.endpoint.listener.socket.family, socket.AF_INET)

    def test_a_port_in_use_is_reported_and_no_other_port_is_used(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            self.config_port(port)
            self.cfg = Config(home=self.home)
            self.endpoint = self.new_endpoint()
            self.turn(True)
            self.assertEqual(self.endpoint.view(), {"on": True, "listening": False, "url": f"http://127.0.0.1:{port}/mcp",
                                                    "error": f"port {port} is in use by another program", "fix": "program"})
        self.turn(True)  # Try again, once the other program has gone
        self.assertEqual((self.endpoint.view()["error"], self.port), (None, port))
        self.turn(False)
        self.assertIsNone(self.endpoint.view()["error"])

    def test_a_new_token_while_another_program_has_the_port(self):
        """Assistants may have sent that program the token, so a new one can be made before Sedjem listens again."""
        self.turn(True)
        old = self.endpoint.token()
        sid, _ = self.hello()
        self.turn(False)
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            self.config_port(other.getsockname()[1])
            self.cfg = Config(home=self.home)
            self.endpoint = self.new_endpoint()
            self.turn(True)
            self.assertEqual((self.endpoint.view()["listening"], self.endpoint.view()["fix"]), (False, "program"))
            self.assertEqual(self.endpoint.token(), old, "no new one by itself: every assistant's setting would break")
            new = self.endpoint.token(new=True)
        self.turn(True)
        self.assertTrue(self.endpoint.view()["listening"])
        self.refused(401, headers={"Authorization": f"Bearer {old}"})
        self.assertEqual(self.modern("ping", headers={"Authorization": f"Bearer {new}"})[0], 200)
        self.refused(404, body=rpc("ping"), headers=sid)

    def test_a_start_waits_for_a_port_that_is_let_go(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            self.config_port(port)
            self.cfg = Config(home=self.home)
            self.cfg.save_settings(mcp_http=True)
            self.endpoint = self.new_endpoint()
            began = time.monotonic()
            self.endpoint.start()
            self.assertLess(time.monotonic() - began, 1, "the app's start doesn't wait for it")
            self.assertFalse(self.endpoint.view()["listening"])
        self.wait_until_it_listens()
        self.assertEqual((self.endpoint.view()["listening"], self.endpoint.view()["error"]), (True, None))

    def test_quitting_stops_the_wait_and_nothing_listens_after(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            self.config_port(other.getsockname()[1])
            self.cfg = Config(home=self.home)
            self.cfg.save_settings(mcp_http=True)
            self.endpoint = self.new_endpoint()
            self.endpoint.quitting = Watched()
            with mock.patch.object(mcp_http, "START_WAIT", 60):
                self.endpoint.start()
                self.assertTrue(self.endpoint.quitting.waited.wait(10), "it waits for the port, and for quitting")
                began = time.monotonic()
                self.endpoint.stop()
            self.assertLess(time.monotonic() - began, 5)
        self.endpoint.apply()
        self.assertIsNone(self.endpoint.listener)

    def test_a_port_that_is_none(self):
        for port in ("8767", 70000, -1, True, 1.5):
            self.config_port(port)
            self.cfg = Config(home=self.home)
            self.endpoint = self.new_endpoint()
            self.turn(True)
            view = self.endpoint.view()
            self.assertEqual((view["listening"], view["fix"], view["error"]),
                             (False, "port", "http_port in config.toml must be a port number, from 1 to 65535"), port)

    def test_a_port_that_sedjem_may_not_use(self):
        with mock.patch.object(mcp_http, "Listener", side_effect=PermissionError(13, "Permission denied")), \
                mock.patch.object(mcp_http, "WINDOWS", False):  # (there it has another meaning, as below)
            self.turn(True)
        view = self.endpoint.view()
        self.assertEqual((view["fix"], view["error"]), ("port", "Sedjem isn't allowed to use port 0"))

    def test_a_port_that_windows_does_not_give(self):
        """Windows answers "access denied" when another account's program has the port on all addresses. That program can
        have got the token, so a new one is offered, and a start waits as for any port in use."""
        said = "port 0 is in use by another program, or Windows keeps it"
        for number in (13, 10013):  # (Python makes 13 of Windows' own number)
            denied = OSError(number, "An attempt was made to access a socket in a way forbidden by its access permissions")
            self.endpoint = self.new_endpoint()
            free = mcp_http.Listener(0, self.endpoint)
            with self.subTest(number), mock.patch.object(mcp_http, "WINDOWS", True):
                with mock.patch.object(mcp_http, "Listener", side_effect=denied):
                    self.turn(True)
                self.assertEqual((self.endpoint.view()["fix"], self.endpoint.view()["error"]), ("program", said))
                with mock.patch.object(mcp_http, "Listener", side_effect=[denied, denied, free]):
                    self.endpoint.apply(wait=20)
                self.assertEqual((self.endpoint.view()["listening"], self.endpoint.view()["error"]), (True, None))

    @unittest.skipUnless(os.name == "nt", "how Windows shares a port")
    def test_a_port_that_windows_keeps_for_itself(self):
        """A real "access denied". A socket on all addresses gives it too, but opens the computer to the network."""
        listed = subprocess.run(["netsh", "interface", "ipv4", "show", "excludedportrange", "protocol=tcp"],
                                capture_output=True, timeout=60).stdout
        # Its words are translated, so only the lines of two numbers count. A * after them marks a range that an
        # administrator added, whose ports a program can still ask for by number
        starts = [int(m[1]) for m in re.finditer(rb"^[ \t]*(\d+)[ \t]+\d+[ \t]*\r?$", listed, re.M)]
        port = next((p for p in starts if self.denied(p)), None)
        if port is None:
            self.skipTest(f"Windows denies no port here; the ranges that it keeps start at: {starts or 'none'}")
        self.config_port(port)
        self.cfg = Config(home=self.home)
        self.endpoint = self.new_endpoint()
        self.turn(True)
        view = self.endpoint.view()
        self.assertEqual((view["listening"], view["fix"], view["error"]),
                         (False, "program", f"port {port} is in use by another program, or Windows keeps it"))

    def denied(self, port):
        """Whether Windows answers "access denied" for the port on this computer's own address."""
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except PermissionError:
                return True
            except OSError:
                pass
        return False

    def test_an_old_trouble_does_not_count_once_it_listens(self):
        """The page can ask in the moment between the two."""
        self.turn(True)
        self.endpoint.trouble = mcp_http.Trouble("program", "port 1 is in use by another program")
        self.assertEqual((self.endpoint.view()["listening"], self.endpoint.view()["error"], self.endpoint.view()["fix"]),
                         (True, None, None))

    @unittest.skipUnless(os.name == "nt", "how Windows shares a port")
    def test_no_other_program_can_take_the_port_on_windows(self):
        self.turn(True)
        for option in (None, socket.SO_REUSEADDR):
            with socket.socket() as other:
                if option:
                    other.setsockopt(socket.SOL_SOCKET, option, 1)
                with self.assertRaises(OSError):
                    other.bind(("127.0.0.1", self.port))

    # Windows keeps an exclusive port busy until the connections it accepted have ended, and a tool runs to its end also
    # when its connection is closed. So these take the same port again at once, on every system
    def fixed_port(self):
        """The endpoint on a port that stays the same, switched on."""
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        self.config_port(port)
        self.cfg = Config(home=self.home)
        self.endpoint = self.new_endpoint()
        self.turn(True)
        self.assertEqual(self.port, port)

    def running(self):
        """A request whose tool goes on until the test ends, on a connection of its own."""
        started, go = threading.Event(), threading.Event()
        slow = mock.patch.dict(mcp.TOOL, {"list_courses": {
            **mcp.TOOL["list_courses"], "run": lambda lib, call: (started.set(), go.wait(60), "done")[2]}})
        slow.start()
        self.addCleanup(slow.stop)

        def ask():
            with contextlib.suppress(ConnectionError, http.client.BadStatusLine):
                self.modern("tools/call", {"name": "list_courses"})
        asking = threading.Thread(target=ask)
        asking.start()
        self.addCleanup(asking.join, 20)
        self.addCleanup(go.set)
        self.assertTrue(started.wait(20))

    def answers(self):
        self.assertEqual((self.endpoint.view()["listening"], self.endpoint.view()["error"]), (True, None))
        self.assertEqual(self.modern("ping")[0], 200)

    def test_off_and_on_again_with_an_open_connection(self):
        self.fixed_port()
        for _ in range(3):
            self.assertEqual(self.modern("ping", connection=self.connection())[0], 200)
            self.turn(False)
            self.turn(True)
            self.answers()

    def test_off_and_on_again_while_a_request_runs(self):
        self.fixed_port()
        self.running()
        self.turn(False)
        self.turn(True)
        self.answers()

    def test_off_and_on_again_waits_for_its_own_port(self):
        """As the start does; a port that this Sedjem didn't have just now is reported at once."""
        self.fixed_port()
        self.turn(False)
        busy, free = OSError(errno.EADDRINUSE, "in use"), mcp_http.Listener(self.cfg.data["assistants"]["http_port"], self.endpoint)
        with mock.patch.object(mcp_http, "Listener", side_effect=[busy, busy, free]):
            self.turn(True)
        self.answers()
        self.turn(False)
        self.endpoint.closed -= mcp_http.START_WAIT
        with mock.patch.object(mcp_http, "Listener", side_effect=busy) as tried:
            self.turn(True)
        self.assertEqual((tried.call_count, self.endpoint.view()["fix"]), (1, "program"))

    def wait_until_it_listens(self):
        deadline = time.monotonic() + 10
        while not self.endpoint.view()["listening"] and time.monotonic() < deadline:
            time.sleep(0.05)

    def test_quit_and_start_with_an_open_connection(self):
        self.fixed_port()
        for _ in range(3):
            self.assertEqual(self.modern("ping", connection=self.connection())[0], 200)
            self.endpoint.stop()
            self.endpoint = self.new_endpoint()
            self.endpoint.start()
            self.wait_until_it_listens()
            self.answers()

    def test_quit_and_start_while_a_request_runs(self):
        """In a process of its own, whose end ends the request too."""
        self.fixed_port()
        port = self.port
        self.endpoint.stop()
        other = subprocess.Popen([sys.executable, "-c", RUNNING, str(self.home)], cwd=ROOT, stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True)
        self.addCleanup(other.stdout.close)
        self.addCleanup(other.kill)
        self.assertEqual(other.stdout.readline().strip(), "listening")
        c = self.connection(port)
        body = json.dumps(rpc("tools/call", {"name": "list_courses", "_meta": meta()}))
        c.request("POST", "/mcp", body, {"Authorization": f"Bearer {self.endpoint.token()}", "Content-Type": "application/json",
                                         "MCP-Protocol-Version": MODERN, "Mcp-Method": "tools/call", "Mcp-Name": "list_courses"})
        self.assertEqual(other.stdout.readline().strip(), "running")
        other.stdin.close()  # quit
        self.assertEqual(other.wait(20), 0)
        self.endpoint = self.new_endpoint()
        self.endpoint.start()
        self.wait_until_it_listens()
        self.assertEqual(self.port, port)
        self.answers()

    def test_at_most_so_many_connections(self):
        with mock.patch.object(mcp_http, "MAX_CONNECTIONS", 2):
            self.turn(True)
        kept = [self.connection(), self.connection()]
        for c in kept:
            self.assertEqual(self.modern("ping", connection=c)[0], 200)
        with self.assertRaises((ConnectionError, http.client.BadStatusLine)):
            self.modern("ping")
        self.assertEqual(self.modern("ping", connection=kept[0])[0], 200, "the others go on")
        kept[1].close()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:  # its thread sees the end a moment later
            with contextlib.suppress(ConnectionError, http.client.BadStatusLine):
                self.assertEqual(self.modern("ping")[0], 200)
                return
            time.sleep(0.05)
        self.fail("a place that became free is not given again")

    def test_a_slow_request_is_closed(self):
        with mock.patch.object(mcp_http, "RECEIVE_SECONDS", 1):
            self.turn(True)
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
                began, ended = time.monotonic(), False
                while time.monotonic() - began < 8 and not ended:  # a byte now and then never makes it whole
                    try:
                        s.sendall(b"X")
                        s.settimeout(0.2)
                        ended = s.recv(100) == b""
                    except TimeoutError:
                        pass
                    except ConnectionError:
                        ended = True
                self.assertTrue(ended)

    def test_a_long_answer_is_not_a_slow_request(self):
        def slow(lib, call):
            time.sleep(2.5)
            return "done"
        with mock.patch.object(mcp_http, "RECEIVE_SECONDS", 1), \
                mock.patch.dict(mcp.TOOL, {"list_courses": {**mcp.TOOL["list_courses"], "run": slow}}):
            self.turn(True)
            status, _, answer = self.modern("tools/call", {"name": "list_courses"})
        self.assertEqual((status, answer["result"]["content"][0]["text"]), (200, "done"))


class Token(Case):
    on = False

    def turn_on(self):
        self.cfg.save_settings(mcp_http=True)
        self.endpoint.apply()

    def test_made_when_first_turned_on_and_kept(self):
        with self.assertRaises(mcp_http.NoToken):
            self.endpoint.token()
        with self.assertRaises(mcp_http.NoToken):
            self.endpoint.token(new=True)
        self.turn_on()
        token = self.endpoint.token()
        self.assertEqual(len(base64.urlsafe_b64decode(token + "=")), 32, "32 random bytes")
        self.assertEqual(self.cfg.secrets(), {"mcp:http": token})
        self.cfg.save_settings(mcp_http=False)
        self.endpoint.apply()
        self.assertEqual(self.endpoint.token(), token, "off, it stays for the next time")
        again = self.new_endpoint(Config(home=self.home))
        self.assertEqual(again.token(), token)
        self.turn_on()
        self.assertEqual(self.endpoint.token(), token)

    def test_replaced(self):
        self.cfg.save_key("elevenlabs", "a key")
        self.turn_on()
        old = self.endpoint.token()
        new = self.endpoint.token(new=True)
        self.assertNotEqual(old, new)
        self.assertEqual(self.cfg.secrets(), {"elevenlabs": "a key", "mcp:http": new}, "beside the keys")

    def test_a_new_token_that_cannot_be_saved_changes_nothing(self):
        self.turn_on()
        old = self.endpoint.token()
        with mock.patch.object(Config, "save_key", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                self.endpoint.token(new=True)
        self.assertEqual(self.endpoint.token(), old)
        self.assertEqual(self.modern("ping")[0], 200)

    def test_a_first_token_that_cannot_be_saved_is_said(self):
        with mock.patch.object(Config, "save_key", side_effect=OSError(28, "No space left on device")):
            self.turn_on()
        self.assertEqual((self.endpoint.view()["fix"], self.endpoint.view()["error"]),
                         ("token", "the token couldn't be saved (No space left on device)"))
        self.assertFalse(self.endpoint.view()["listening"], "it never listens without one")

    def test_a_token_changed_by_hand_to_a_weak_one_is_replaced(self):
        for weak in ("", "secret", "x" * 42, "x" * 44, 5, None):
            self.cfg.secrets_path.write_text(json.dumps({"mcp:http": weak}), encoding="utf-8")
            self.cfg.save_settings(mcp_http=True)
            endpoint = self.new_endpoint()
            endpoint.apply()
            self.assertRegex(endpoint.token(), r"^[A-Za-z0-9_-]{43}$")
            self.assertNotEqual(endpoint.token(), weak)

    @unittest.skipIf(os.name == "nt", "Windows has no such mode; the data folder's permissions keep it")
    def test_the_token_file_is_private(self):
        self.turn_on()
        self.assertEqual(stat.S_IMODE(self.cfg.secrets_path.stat().st_mode), 0o600)

    def test_the_token_is_in_no_file_but_secrets_json_and_in_no_answer(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
            self.turn_on()
            token = self.endpoint.token()
            answers = [self.modern("server/discover"), self.modern("tools/list"), self.modern("tools/call", SEARCH),
                       self.modern("tools/call", {"name": "nope", "arguments": {"query": token}}),
                       self.modern("nope/nope"), self.ask(b"{nope"), self.ask(rpc("ping")), self.ask(path="/x"),
                       self.ask(headers={"Authorization": f"Bearer {token}x"}), self.ask(headers={"Host": "x"})]
            with mock.patch.object(mcp.Library, "courses", side_effect=RuntimeError("a bug")):
                answers.append(self.modern("tools/call", {"name": "list_courses"}))
            with mock.patch.object(mcp_http.Handler, "route", side_effect=RuntimeError("a bug")):
                answers.append(self.modern("ping"))
            sid, hello = self.hello()
            self.endpoint.stop()
        self.assertIn("a bug", err.getvalue(), "the errors are there")
        self.assertNotIn(token, err.getvalue())
        self.assertNotIn(token, json.dumps([[str(h), a] for _, h, a in answers] + [sid, hello, self.endpoint.view()]))
        found = [p.name for p in self.home.rglob("*") if p.is_file() and token.encode() in p.read_bytes()]
        self.assertEqual(found, ["secrets.json"])

    def test_keys_saved_at_the_same_moment_are_all_kept(self):
        self.cfg.save_settings(mcp_http=True)
        real = Config.secrets
        slow = mock.patch.object(Config, "secrets", lambda cfg: (real(cfg), time.sleep(0.05))[0])  # read, and written later
        slow.start()
        self.addCleanup(slow.stop)
        threads = [threading.Thread(target=self.cfg.save_key, args=(f"model-{i}", "k")) for i in range(12)]
        threads.insert(6, threading.Thread(target=self.endpoint.apply))
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(set(self.cfg.secrets()), {"mcp:http", *(f"model-{i}" for i in range(12))})


class SameRules(Case):
    def names(self):
        return [t["name"] for t in self.modern("tools/list")[2]["result"]["tools"]]

    def call(self, name, **args):
        """(text, whether it was refused) of a tool."""
        status, _, answer = self.modern("tools/call", {"name": name, "arguments": args})
        self.assertEqual(status, 200, answer)
        return answer["result"]["content"][0]["text"], answer["result"].get("isError", False)

    def test_the_switches_apply_at_once_over_http(self):
        sid, _ = self.hello()
        find = lambda: self.ask(rpc("tools/call", SEARCH), sid)[2]["result"]["content"][0]["text"]  # noqa: E731
        self.assertIn("Sprint planning", find())
        self.cfg.save_settings(mcp_recordings=False)
        self.assertNotIn("Sprint planning", find())
        self.assertTrue(self.call("get_transcript", id=MEETING)[1])
        self.cfg.save_settings(mcp_recordings=True)
        self.assertIn("Sprint planning", find())

    def test_a_hidden_transcription_does_not_exist(self):
        assistants.set_hidden(self.cfg, f"job:{MEETING}", True)
        self.assertNotIn("Sprint planning", self.call("list_transcriptions")[0])
        self.assertIn("There is no transcription", self.call("get_transcript", id=MEETING)[0])
        self.assertEqual(self.modern("resources/read", {"uri": f"sedjem://transcript/{MEETING}"})[0], 400)

    def test_saving_is_off_over_http(self):
        change = {"id": MEETING, "base_version": 1, "edits": [
            {"line": 5, "old": "Let's start the sprint planning now.", "new": "Let's start the sprint planning."}]}
        self.assertNotIn("save_version", self.names())
        self.assertEqual(self.call("save_version", **change), (mcp.WRITE_OFF, True))
        self.cfg.save_settings(mcp_write=True)
        self.assertIn("save_version", self.names())
        text, failed = self.call("save_version", **change)
        self.assertFalse(failed, text)
        self.assertEqual(assistants.read_log(self.cfg)[0]["version"], 2)

    def test_the_log_is_the_same_list(self):
        self.call("search", query="deadline")
        mcp.Server(self.cfg).handle(rpc("tools/call", {**SEARCH, "_meta": meta()}))  # as over stdio
        http_entry, stdio_entry = [{k: v for k, v in e.items() if k != "time"} for e in assistants.read_log(self.cfg)]
        self.assertEqual(http_entry, stdio_entry)


class TheApp(unittest.TestCase):
    """The endpoint that the app makes, whose job tools go through the app's own API."""

    def test_a_job_tool_goes_through_the_app(self):
        home = Path(tempfile.mkdtemp(prefix="sedjem-mcp-http-"))
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        stdio.demo(home)
        (home / "app_data" / "config.toml").write_text("[assistants]\nhttp_port = 0\n", encoding="utf-8")
        folder = home / "recordings"
        folder.mkdir()
        (folder / "standup.m4a").write_bytes(b"(a recording)")
        for p in (mock.patch.object(engines, "gpu_info", return_value={"devices": [], "cuda_devices": 0, "cuda_libs": None}),
                  mock.patch.object(Config, "availability", lambda cfg, model: (True, None))):
            p.start()
            self.addCleanup(p.stop)
        http_server, app = server.make_server(Config(home=home), port=0)
        self.assertIsNone(app.mcp_http.listener, "making the app opens no port")
        threading.Thread(target=http_server.serve_forever, daemon=True).start()
        self.addCleanup(http_server.server_close)
        self.addCleanup(http_server.shutdown)
        self.addCleanup(app.mcp_http.stop)
        submit = mock.patch.object(app.runner, "submit")
        submit.start()
        self.addCleanup(submit.stop)
        app.cfg.save_settings(mcp_http=True)
        app.mcp_http.start()

        case = Case()
        case.endpoint = app.mcp_http
        self.addCleanup(case.doCleanups)

        def transcribe():
            return case.modern("tools/call", {"name": "transcribe_file", "arguments": {
                "path": str(folder / "standup.m4a")}})[2]["result"]
        said = transcribe()
        self.assertEqual((said["isError"], said["content"][0]["text"]), (True, mcp.FILES_OFF))
        app.cfg.save_settings(mcp_files=True, mcp_folders=[str(folder)])
        said = transcribe()
        self.assertNotIn("isError", said, said)
        jid = re.search(r"id (\d{8}-\d{6}-[0-9a-f]{4})", said["content"][0]["text"]).group(1)
        self.assertEqual(app.store.get(jid)["assistant"], {"client": "sedjem-tests 1.0"})
        app.runner.submit.assert_called_once_with(jid)

    def test_both_ways_to_start_sedjem_start_and_stop_it(self):
        """An assistant is set up once, so Sedjem listens again after each start, without a visit to Settings."""
        for entry, argv in ((cli, ["app", "--no-browser"]), (desktop, ["app", "--no-window"])):
            with self.subTest(entry.__name__), tempfile.TemporaryDirectory(prefix="sedjem-mcp-http-") as tmp, \
                    contextlib.ExitStack() as stack:
                (Path(tmp) / "app_data").mkdir()
                (Path(tmp) / "app_data" / "config.toml").write_text("[assistants]\nhttp_port = 0\n", encoding="utf-8")
                cfg, seen = Config(home=Path(tmp)), {}
                cfg.save_settings(mcp_http=True)

                def use_and_quit(app):
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline and not (app.mcp_http.listener and (app.on_quit or entry is cli)):
                        time.sleep(0.02)
                    seen.update(app.mcp_http.view())
                    app.quit()

                def make(cfg, port=None):
                    made, app = server.make_server(cfg, port=0)
                    for part in (app.updates, app.usage, app.remote):  # nothing in the background, nothing online
                        part.start = lambda: None
                    app.end_on_signal = lambda: None
                    seen["app"] = app
                    threading.Thread(target=use_and_quit, args=(app,), daemon=True).start()
                    return made, app

                for name, value in {"Config": mock.Mock(return_value=cfg), "make_server": make,
                                    "running_port": mock.Mock(return_value=None)}.items():
                    stack.enter_context(mock.patch.object(entry, name, value))
                stack.enter_context(mock.patch.object(desktop, "install_launcher"))
                stack.enter_context(mock.patch.object(sys, "argv", argv))
                stack.enter_context(mock.patch("builtins.print"))
                entry.main()
                self.assertEqual((seen["listening"], seen["error"]), (True, None), "its start")
                self.assertIsNone(seen["app"].mcp_http.listener, "its stop")

    def test_the_check_of_the_self_test(self):
        """What every desktop build runs (app/selftest.py, check_mcp_http): it passes here, and says so when Sedjem
        doesn't listen or answers without the token."""
        def check():
            with tempfile.TemporaryDirectory(prefix="sedjem-mcp-http-") as tmp:
                return selftest.check_mcp_http(tmp)
        self.assertEqual({k: v for k, v in check().items() if k != "url"},
                         {"on": True, "listening": True, "error": None, "fix": None, "modern": True, "legacy": True,
                          "without_token": 401, "logged": True, "ok": True})
        with mock.patch.object(mcp_http, "Listener", side_effect=OSError(98, "Address already in use")), \
                mock.patch.object(mcp_http, "START_WAIT", 0):
            self.assertFalse(check()["ok"])
        with mock.patch.object(mcp_http.Keys, "ok", return_value=True):
            self.assertFalse(check()["ok"])


if __name__ == "__main__":
    unittest.main()
