"""Assistants over HTTP on this computer (MCP's Streamable HTTP transport), in the running app: one address,
http://127.0.0.1:8767/mcp, for an assistant that connects to an address instead of starting `Sedjem --mcp` itself.

Off until the user turns it on in Settings → Assistants (mcp_http): until then there is no port and no token. The
port is the same at each start, since an assistant's setting names it ([assistants] http_port in config.toml sets
another). When another program has it, Endpoint.view says so, and Sedjem never moves to another port by itself.

This is only a transport. app/mcp.py answers each request, with a Server made for it, so the tools, the switches,
what is hidden and the log are the same as over stdio. The tools that start, follow and cancel transcriptions still
ask the app's own API (mcp.AppApi), which checks the assistant rules itself.

Who may ask, checked in this order before anything else is read (Handler.guard); a request that fails gets a short
JSON-RPC error, and its connection is closed:
  403  Host isn't 127.0.0.1:<port> (DNS rebinding; also "localhost", where another program could hold [::1]:<port>)
  403  the request comes from a web page: it has an Origin, or the browser's marks of one
  404  any path but /mcp
  401  no token, or a wrong one, with the same answer for both
  405  any method but POST: there is no stream to open with GET, and no session to end with DELETE
  415, 406, 411, 413  not JSON, an answer in JSON not accepted, no Content-Length, over 8 MB (mcp.MAX_MESSAGE)
No answer has a header that lets a web page read it (CORS), and none is a page or a file. Each says that only its own
origin may load it, so a page's request fails as on a port where nothing listens, and none names Sedjem in a header.
Nothing of a request is written to any log here; the token is never in an address, an answer to an assistant
or an error.

The token is 32 random bytes, in secrets.json under "mcp:http" (Config.save_key), made when the switch is first
turned on. The page gets it only when the user asks for it (app/server.py, assistants_token), and a new one takes
the place of the old at once: also a request that is being answered then goes no further (Handler.still_open).

The versions of the protocol:
  2025-03-26 to 2025-11-25  the client starts with initialize, and only then says its name. The answer carries a
                            session id, which later requests send back: the agreed version and the name, signed with
                            a key made from the token (Keys). So nothing is kept here: a session goes on after Sedjem
                            was closed and opened again, and a new token ends them all. It only labels the log: every
                            request needs the token as well
  2026-07-28                each request says everything itself, and repeats its version, method and name in headers,
                            which must be the same as in the body
2024-11-05 has another HTTP transport, which isn't served: a client that asks for it is offered 2025-11-25.
"""
import base64
import errno
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import socketserver
import threading
import time
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler

from . import mcp

HOST, PORT, PATH = "127.0.0.1", 8767, "/mcp"
WINDOWS = os.name == "nt"
KEY = "mcp:http"                                         # the token's name in secrets.json
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")                 # secrets.token_urlsafe(32)
BEARER = re.compile(r"bearer +([!-~]{1,500})", re.I)
HANDSHAKE = tuple(v for v in mcp.LEGACY if v != "2024-11-05")  # the versions with initialize that have this transport
BATCHES = "2025-03-26"                                   # the only version in which one POST can hold several messages
MAX_BATCH = 100                                          # and how many
HEADER_MISMATCH = -32020                                 # 2026-07-28: a header that isn't what the body says
# The HTTP status of a JSON-RPC error in 2026-07-28; the others are answered with 200, as in the versions before
STATUS = {mcp.PARSE_ERROR: 400, mcp.INVALID_REQUEST: 400, mcp.INVALID_PARAMS: 400, mcp.UNSUPPORTED_VERSION: 400,
          mcp.NO_METHOD: 404}
NAMED = {"tools/call": "name", "prompts/get": "name", "resources/read": "uri"}  # what Mcp-Name repeats, by method

MAX_CONNECTIONS = 16    # at one time; one more is closed
RECEIVE_SECONDS = 60    # for a whole request to come, from the connection or from the answer before it
START_WAIT = 3.0        # for a port in use: a Sedjem that was just closed, or this one's own, can hold it for a moment
LINGER_SECONDS, LINGER_BYTES = 10, 64 << 20  # what is still read of a request that was refused (Handler.linger)


class Trouble(Exception):
    """Why Sedjem can't listen, without a full stop. fix, for what the page advises: "program" (another one has the
    port, or may have it), "port" (another number is needed) or "token" (it couldn't be saved)."""

    def __init__(self, fix, text):
        super().__init__(text)
        self.fix = fix


class NoToken(Exception):
    """There is no token to show: none was made yet."""


class Refused(Exception):
    """A request that isn't answered by the MCP server, and the answer it gets."""

    def __init__(self, status, text, code=mcp.INVALID_REQUEST, headers=(), rid=None, close=True):
        super().__init__(text)
        self.status, self.code, self.headers, self.rid, self.close = status, code, headers, rid, close


# ---- the token and the session ids -------------------------------------------------------------------

def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Keys:
    """What a token opens: the check of the token itself, and the session ids signed with a key made from it."""

    def __init__(self, token):
        self.token = token
        self.digest = hashlib.sha256(token.encode()).digest()
        self.key = hmac.new(token.encode(), b"sedjem mcp session", hashlib.sha256).digest()

    def ok(self, header):
        """Whether an Authorization header carries the token, compared in constant time."""
        m = BEARER.fullmatch(header or "")
        return m is not None and hmac.compare_digest(hashlib.sha256(m.group(1).encode()).digest(), self.digest)

    def sign(self, body):
        return b64(hmac.new(self.key, body.encode(), hashlib.sha256).digest())

    def session(self, version, client):
        """A new session id for the version and the client that initialize agreed on: letters, digits, - _ and a dot."""
        body = b64(json.dumps({"v": version, "c": client, "n": secrets.token_hex(8)}, separators=(",", ":")).encode())
        return f"{body}.{self.sign(body)}"

    def read(self, sid):
        """(version, client) of a session id signed with this token, else None."""
        body, _, signature = sid.partition(".")
        if not hmac.compare_digest(signature.encode(), self.sign(body).encode()):
            return None
        said = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))  # it is ours: whole and well formed
        return said["v"], said["c"]


# ---- the switch, the port and the token ---------------------------------------------------------------

def taken(error, port):
    """What to say when a bind failed because another program has the port, or may have it; None for another reason.
    Windows gives "access denied" (10013, which Python also calls EACCES) for a port that another account's program has
    on all addresses, and also for one that it keeps for itself, such as for its virtual machines."""
    if error.errno in (errno.EADDRINUSE, 10048):
        return f"port {port} is in use by another program"
    if WINDOWS and error.errno in (errno.EACCES, 10013):
        return f"port {port} is in use by another program, or Windows keeps it"
    return None


class Endpoint:
    """The address assistants connect to: listening while the switch is on and the app runs (start, apply, stop)."""

    def __init__(self, cfg, store):
        self.cfg, self.store = cfg, store
        self.lock = threading.RLock()     # one start, stop or new token at a time; the requests never take it
        self.quitting = threading.Event()
        self.listener = None
        self.trouble = None               # why it isn't listening while the switch is on: a Trouble
        self.closed = float("-inf")       # when it last stopped listening (time.monotonic)
        self.keys = None                  # of the token in use, once the switch was on

    def on(self):
        return self.cfg.setting("mcp_http") is True

    def port(self):
        """The port to listen on (0, for the tests: any free one). Trouble when config.toml has none."""
        port = (self.cfg.data.get("assistants") or {}).get("http_port", PORT)
        if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port < 65536:
            raise Trouble("port", "http_port in config.toml must be a port number, from 1 to 65535")
        return port

    def start(self):
        """At the app's start (its entry points call it)."""
        self.apply()
        if self.on() and self.listener is None:
            threading.Thread(target=self.apply, args=(START_WAIT,), daemon=True, name="sedjem-mcp-http-start").start()

    def apply(self, wait=0.0):
        """Listen or stop, as the switch says; already listening, nothing changes. wait: how long to go on trying a
        port that is in use; just after this listener stopped, the port can be its own, still busy with a connection
        that is ending (Windows says so). The first time, the token is made."""
        with self.lock:
            if time.monotonic() - self.closed < START_WAIT:
                wait = max(wait, START_WAIT)
            if not self.on():
                self.close()
                self.trouble = None
            elif self.listener is None and not self.quitting.is_set():
                try:
                    self.listen(wait)
                    self.trouble = None
                except Trouble as e:
                    self.trouble = e

    def listen(self, wait):
        """Start listening; Trouble when it can't."""
        port = self.port()
        try:
            self.keys = self.saved() or self.make()
        except OSError as e:
            raise Trouble("token", f"the token couldn't be saved ({e.strerror or type(e).__name__})") from None
        deadline = time.monotonic() + wait
        while True:
            try:
                self.listener = Listener(port, self)
                break
            except OSError as e:
                in_use = taken(e, port)
                if in_use is None:
                    raise Trouble("port", f"Sedjem isn't allowed to use port {port}" if e.errno == errno.EACCES
                                  else f"port {port} can't be used ({e.strerror or type(e).__name__})") from None
                if time.monotonic() >= deadline or self.quitting.wait(0.2):
                    raise Trouble("program", in_use) from None
        threading.Thread(target=self.listener.serve_forever, daemon=True, name="sedjem-mcp-http").start()

    def close(self):
        """Stop listening and end the connections that are open, so nothing is answered once the switch is off."""
        listener, self.listener = self.listener, None
        if listener is not None:
            listener.shutdown()
            listener.server_close()
            listener.hang_up()
            self.closed = time.monotonic()

    def stop(self):
        """The app is quitting."""
        self.quitting.set()
        with self.lock:
            self.close()

    # ---- the token ------------------------------------------------------------------------------------
    def saved(self):
        """The keys of the token in use, or of the one in secrets.json; None when there is none yet."""
        token = self.cfg.secrets().get(KEY)
        return self.keys or (Keys(token) if isinstance(token, str) and TOKEN.fullmatch(token) else None)

    def make(self):
        token = secrets.token_urlsafe(32)
        self.cfg.save_key(KEY, token)
        return Keys(token)

    def token(self, new=False):
        """The token, for the page when the user asks for it. new: make one that takes the place of the one in use,
        which ends every session. NoToken before the switch was ever on; OSError when a new one can't be saved."""
        with self.lock:
            keys = self.saved()
            if keys is None:
                raise NoToken
            self.keys = self.make() if new else keys
            return self.keys.token

    # ---- for the page ---------------------------------------------------------------------------------
    def view(self):
        """What Settings shows, without the token: {"on": the switch, "listening", "error": why not, or None,
        "fix": what kind of trouble that is (Trouble), "url": the address}."""
        # Without the lock, which a start can hold for seconds. In this order, since apply clears the trouble after the
        # listener is there: an old one is still read with it, and then it doesn't count
        trouble, listener = self.trouble, self.listener
        if listener is not None:
            trouble = None
        try:
            port = listener.server_address[1] if listener else self.port()
        except Trouble:
            port = PORT
        return {"on": self.on(), "listening": listener is not None, "error": str(trouble) if trouble else None,
                "fix": trouble.fix if trouble else None, "url": f"http://{HOST}:{port}{PATH}"}


# ---- the listener ---------------------------------------------------------------------------------------

class Listener(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """One thread for each connection, at most MAX_CONNECTIONS. (socketserver's own server, not http.server's, which
    looks up its own name at the start.)"""
    daemon_threads = True
    allow_reuse_address = not WINDOWS  # on Windows the option would let another program take the port too
    request_queue_size = 16

    def __init__(self, port, endpoint):
        self.endpoint = endpoint
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.open, self.open_lock = {}, threading.Lock()  # connection -> when its request must have come, or None
        super().__init__((HOST, port), Handler)
        self.name = f"{HOST}:{self.server_address[1]}"  # what Host must say

    def server_bind(self):
        if WINDOWS:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # type: ignore[attr-defined]  # Windows only
        super().server_bind()

    def due(self, connection, seconds):
        """The connection's next request must have come within this time (None: no limit, while one is answered)."""
        with self.open_lock:
            self.open[connection] = None if seconds is None else time.monotonic() + seconds

    def service_actions(self):
        """About twice a second (serve_forever): end the connections whose request takes too long to come. A time-out
        on the socket alone would start again with every byte."""
        now = time.monotonic()
        with self.open_lock:
            late = [c for c, due in self.open.items() if due is not None and due < now]
        for connection in late:
            self.end(connection)

    def hang_up(self):
        with self.open_lock:
            connections = list(self.open)
        for connection in connections:
            self.end(connection)

    @staticmethod
    def end(connection):
        try:
            connection.shutdown(socket.SHUT_RDWR)  # its thread sees the end, and closes it
        except OSError:
            pass  # it is closed already

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        self.due(request, RECEIVE_SECONDS)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.left(request)
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.left(request)

    def left(self, request):
        with self.open_lock:
            self.open.pop(request, None)
        self.slots.release()

    def handle_error(self, request, client_address):  # a connection that broke: nothing to report
        pass


class Handler(BaseHTTPRequestHandler):
    """One connection's requests, one after another."""
    protocol_version = "HTTP/1.1"
    timeout = RECEIVE_SECONDS          # also for an answer that the client doesn't read
    disable_nagle_algorithm = True     # the headers and the body are two writes: the second doesn't wait
    server: Listener
    keys: Keys                         # what the request that is being answered was let in with

    def log_message(self, fmt, *args):
        pass

    # ---- answers --------------------------------------------------------------------------------------
    def answer(self, status, message=None, headers=(), close=False):
        """A JSON answer, or none at all (202)."""
        body = b"" if message is None else mcp.encode(message)
        self.send_response_only(status)  # (send_response would add a Server header)
        self.send_header("Date", self.date_time_string())
        if message is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for name, value in headers:
            self.send_header(name, value)
        if close:
            self.send_header("Connection", "close")  # (this also sets close_connection)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        """http.server's own refusals (a request it can't read, a method it doesn't know), which would be HTML."""
        self.answer(code, mcp.error(None, mcp.INVALID_REQUEST, HTTPStatus(code).phrase), close=True)

    def linger(self):
        """After a refusal: read what the client still sends, for a while. Closing on data that wasn't read resets
        the connection, and the client would lose the answer."""
        self.server.due(self.connection, LINGER_SECONDS)
        try:
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(2)
            left = LINGER_BYTES
            while left > 0 and (chunk := self.connection.recv(1 << 16)):
                left -= len(chunk)
        except OSError:
            pass

    # ---- requests -------------------------------------------------------------------------------------
    def dispatch(self):
        try:
            message = self.guard()
            self.server.due(self.connection, None)
            answer = self.route(message)
            self.still_open()
            self.answer(*answer)
        except Refused as e:
            self.answer(e.status, mcp.error(e.rid, e.code, str(e)), e.headers, e.close)
            if e.close:
                self.linger()
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:  # noqa: BLE001 — a bug answers this request only
            mcp.say(traceback.format_exc())
            self.answer(500, mcp.error(None, mcp.INTERNAL_ERROR, "Internal error"), close=True)
        self.server.due(self.connection, RECEIVE_SECONDS)  # for the next one

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = dispatch

    def once(self, name):
        """A header's value; None when it isn't there, or is there more than once."""
        values = self.headers.get_all(name) or []
        return values[0].strip() if len(values) == 1 else None

    def guard(self):
        """The message in the body, once the request may be answered (the checks at the top, in their order)."""
        h = self.headers
        if self.once("Host") != self.server.name:
            raise Refused(403, f"Requests must be addressed to {self.server.name}")
        # An assistant's own request has no Origin. A page's request without one, such as an image's, is marked by the
        # browser: "none" is a program's own request in Chromium, and what a browser asks ahead has Sec-Purpose
        if h.get("Origin") is not None or h.get("Sec-Fetch-Site") not in (None, "none") \
                or h.get("Sec-Purpose") is not None:
            raise Refused(403, "Requests from a web page are refused")
        if self.path != PATH:
            raise Refused(404, "Not found")
        self.keys = self.server.endpoint.keys
        if not self.keys.ok(self.once("Authorization")):
            raise Refused(401, "Sedjem's token is needed: copy it from Settings, Assistants in Sedjem",
                          headers=[("WWW-Authenticate", 'Bearer realm="sedjem"')])
        if self.command != "POST":
            raise Refused(405, "Only POST is answered here", headers=[("Allow", "POST")])
        if h.get_content_type() != "application/json":
            raise Refused(415, "Content-Type must be application/json")
        accepted = {a.split(";")[0].strip().lower() for a in ",".join(h.get_all("Accept") or ["*/*"]).split(",")}
        if not accepted & {"application/json", "application/*", "*/*"}:
            raise Refused(406, "Accept must allow application/json")
        length = self.once("Content-Length") or ""
        if h.get("Transfer-Encoding") is not None or not re.fullmatch(r"[0-9]+", length):
            raise Refused(411, "Content-Length is needed")
        if len(length) > 15 or int(length) > mcp.MAX_MESSAGE:
            raise Refused(413, "The message is over 8 MB")
        raw = self.rfile.read(int(length))
        if len(raw) < int(length):
            raise ConnectionError("the client went away")
        try:
            return json.loads(raw)
        except (ValueError, RecursionError):  # also bytes that aren't UTF-8, and [[[[... too deep to read
            raise Refused(400, "Parse error", mcp.PARSE_ERROR, close=False) from None

    def still_open(self):
        """Before each message and before the answer: once the switch is off, or the token that let this request in was
        replaced, nothing more is done for it, and the connection ends without an answer."""
        endpoint = self.server.endpoint
        if endpoint.listener is not self.server or endpoint.keys is not self.keys:
            raise ConnectionError("this connection was closed in Settings")

    def mcp_server(self, version=None, client=""):
        endpoint = self.server.endpoint
        return mcp.Server(endpoint.cfg, version, client, HANDSHAKE, endpoint.store)

    def route(self, message):
        """(status, answer or None, headers) of a message, in the version of the protocol that it uses."""
        self.still_open()  # (the body can come long after the token)
        header = self.headers.get("MCP-Protocol-Version")
        meta = envelope(message)
        if isinstance(message, dict) and message.get("method") == "initialize" and "id" in message:
            server = self.mcp_server()
            answer = server.handle(message)
            agreed = [("Mcp-Session-Id", self.keys.session(server.version, server.client))]
            return 200, answer, agreed if "result" in answer else []
        if mcp.VERSION_KEY in meta or (header is not None and header not in HANDSHAKE):
            return self.modern(message, meta)
        return self.in_session(message, header)

    def in_session(self, message, header):
        """2025-03-26 to 2025-11-25, after initialize."""
        def refused(status, text):
            return Refused(status, text, close=False)
        sid = self.once("Mcp-Session-Id")
        if not sid:
            raise refused(400, "Start with initialize, and send its Mcp-Session-Id with each request")
        agreed = self.keys.read(sid)
        if agreed is None:
            raise refused(404, "This session has ended: start again with initialize")
        version, client = agreed
        if header is not None and header != version:
            raise refused(400, f"MCP-Protocol-Version must be {version}, as agreed in initialize")
        if isinstance(message, list) and version != BATCHES:
            raise refused(400, "Send one message in each request")
        if isinstance(message, list) and len(message) > MAX_BATCH:
            raise refused(400, f"Send at most {MAX_BATCH} messages in one batch")
        answer = self.mcp_server(version, client).handle(message, before=self.still_open)
        if answer is None:
            return 202, None, []
        unreadable = isinstance(answer, dict) and (answer.get("error") or {}).get("code") == mcp.INVALID_REQUEST
        return 400 if unreadable else 200, answer, []

    def modern(self, message, meta):
        """2026-07-28: no session, and headers that repeat what the body says."""
        if not isinstance(message, dict):
            raise Refused(400, "Send one message in each request", close=False)
        if mcp.VERSION_KEY in meta and "id" in message:  # without it, the server below says what is missing
            method = message.get("method")
            said = {"MCP-Protocol-Version": meta[mcp.VERSION_KEY], "Mcp-Method": method}
            if isinstance(method, str) and method in NAMED:
                said["Mcp-Name"] = message["params"].get(NAMED[method])
            for name, value in said.items():
                if not isinstance(value, str) or decoded(self.once(name)) != value:
                    rid = message["id"] if mcp.good_id(message["id"]) else None
                    raise Refused(400, f"Header mismatch: {name} must be there once and be the same as in the body",
                                  HEADER_MISMATCH, rid=rid, close=False)
        server = self.mcp_server()
        version = self.headers.get("MCP-Protocol-Version", meta.get(mcp.VERSION_KEY))
        if version not in mcp.MODERN:  # also for a ping or a notification, which the server doesn't ask for a version
            rid = message["id"] if mcp.good_id(message.get("id")) else None
            return 400, mcp.error(rid, mcp.UNSUPPORTED_VERSION, "Unsupported protocol version",
                                  {"supported": server.supported, "requested": version}), []
        answer = server.handle(message)
        if answer is None:
            return 202, None, []
        return STATUS.get(answer["error"]["code"], 200) if "error" in answer else 200, answer, []


def envelope(message):
    """A message's params._meta, or {} when it has none."""
    params = message.get("params") if isinstance(message, dict) else None
    meta = params.get("_meta") if isinstance(params, dict) else None
    return meta if isinstance(meta, dict) else {}


def decoded(value):
    """A header's value; =?base64?...?= is how 2026-07-28 sends one that a header can't hold as it is."""
    if value is None or not (value.startswith("=?base64?") and value.endswith("?=")):
        return value
    try:
        return base64.b64decode(value[9:-2], validate=True).decode("utf-8")
    except ValueError:
        return None
