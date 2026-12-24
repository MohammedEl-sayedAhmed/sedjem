---
id: AgDR-0033
timestamp: 2026-12-23T23:49:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# Assistants over HTTP on a listener of the app's own, with one token

> In the context of the MCP server, which assistants reach only over standard input and output, facing phase 3 of issue #10, which asks for Streamable HTTP on this computer with a token, while the app's own port and secret are new at each start and a fixed port can be taken by another program, I decided for a listener of its own inside the running app, on 127.0.0.1 and a fixed port, off until the user turns it on, with one bearer token, answers as JSON only and a signed session id for the handshake versions, to achieve one address that stays the same for every client under the same switches and log as stdio, accepting that it works only while Sedjem is open, that Claude Desktop stays on stdio, and that a client cannot check that the listener is Sedjem.

## Context

- Issue [#10](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/10), phase 3: "Streamable HTTP on localhost with
  a token", at `http://127.0.0.1:<port>/mcp`, "for clients that prefer it". Phases 1 and 2 made the stdio server
  (`app/mcp.py`) and its job tools ([AgDR 22](AgDR-0022-assistants-start-jobs-through-the-running-app.md)).
- The app's server takes a new free port and makes a new secret at each start
  ([AgDR 19](AgDR-0019-a-secret-between-the-server-and-its-window.md)). A client's setting needs an address that
  stays the same.
- The app already runs a second listener that a setting starts and stops: the one for other computers, on port 8766
  ([AgDR 7](AgDR-0007-remote-runs-over-stdlib-https-on-their-own-port.md),
  [AgDR 10](AgDR-0010-serving-off-by-default-with-limits-and-quotas.md)).
- The MCP specification has this transport in four versions: 2025-03-26, 2025-06-18, 2025-11-25 and 2026-07-28. In
  each, the server has one address that takes POST, and it may answer each request with JSON. It must validate the
  Origin header, and it should bind to localhost only.
- In the specification, authorization is optional. The OAuth 2.1 flow is the preferred way, and a client and a server
  may agree on another way.
- The handshake versions may use a session id (`Mcp-Session-Id`) and allow 405 for GET and DELETE.
- Version 2026-07-28 has no session and no GET. It repeats the version, the method and the name in headers. A header
  that differs from the body gets 400 with error -32020, an unsupported version 400 with -32022, and an unknown method
  404 with -32601.
- `app/mcp.py` `Server` keeps the agreed version and the client's name for one connection. Over HTTP each request can
  come on a new connection, and the handshake versions name the client only in `initialize`.
- Three clients can send a fixed header: Claude Code (`claude mcp add --transport http ... --header`), VS Code
  (`mcp.json` with `headers`, and an input that asks for a secret) and Cursor (`mcp.json` with `headers`).
- Claude Desktop's connectors over HTTP start from its maker's servers and need a public address, so it can't reach
  127.0.0.1.
- A trial on 8 December 2026 wrapped `app/mcp.py` in a standard-library listener with these checks, and the official
  SDK client connected in 2026-07-28 and in 2025-11-25.
- The SDK's client (2.3.0 and 2.4.0) can't read a JSON-RPC error without an `id` member, so a refusal has `"id": null`.
- A browser marks what a page asks for in `Sec-Fetch-Site`, also where it sends no `Origin`. The app's own server uses
  this since issue [#125](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/125).
- A test on Linux 7.0 held `127.0.0.1:<port>` with one listener. A second bind of that address was refused, and so
  was a bind of `0.0.0.0:<port>`. A bind of `[::1]:<port>` was allowed.

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| A listener of its own inside the running app, on 127.0.0.1 and a fixed port, serving only `/mcp`, with one bearer token | One address that stays the same. The switch starts and stops it. It follows the pattern of the listener for other computers. That port has no page and no `/api`, so the app's own secret and port keep their rules. No new package | It works only while Sedjem is open. Another program can take a fixed port while Sedjem is closed. One more listener to test |
| `/mcp` in the app's own server, on the app's port | No second listener. The Host and Origin checks are there already | The port is new at each start, so every client's setting breaks at each start. A fixed app port gives up the defence of AgDR 19. The token and the page would share one origin. `guard` needs a branch for clients that send no `X-Sedjem` header |
| A process of its own (`Sedjem --mcp --http`) on a fixed port | It could read while the app is closed | No client starts an HTTP server, so the user starts it and keeps it open. A windowed build has no console for it. Settings can't stop it or show its state. Reading while the app is closed works over stdio already |
| The official SDK's HTTP server in the desktop build | The transport's rules come from the SDK | The build gets the SDK and a web server that it doesn't have now. The tools would have two servers with two sets of protocol code |
| The OAuth 2.1 sign-in that the specification prefers, instead of a fixed token | No token copied by hand. It works with clients that offer only OAuth | It needs an authorization server, a sign-in page and client registration, for one user on one computer. That is far more code to get right than a token check |

## Decision

Chosen: a listener of its own inside the running app, with one bearer token, because it gives every client one address
that stays the same. It leaves the app's own port, secret and page as AgDR 19 made them. It reuses the MCP server's
code, switches and log without a new package. In detail:

- The listener: `app/mcp_http.py`, standard library only, bound to 127.0.0.1 and port 8767. `[assistants] http_port`
  in the data folder's `config.toml` sets another port. The listener is off until `mcp_http` is turned on in
  *Settings → Assistants*, and it lives only while the app runs. When the port is in use, Settings says so, and the
  listener never moves to another port. On Windows it takes the port for itself (`SO_EXCLUSIVEADDRUSE`).
- The checks, in this order. Each refusal closes the connection. No answer has a CORS header or HTML.
  - `Host` is exactly `127.0.0.1:<port>`, else 403.
  - The request has no `Origin` header at all and isn't marked as a page's by the browser, else 403.
  - The path is `/mcp`, else 404.
  - The bearer token is right, else 401. A missing and a wrong token get the same answer.
  - The method is POST, else 405.
  - `Content-Type` is `application/json`, else 415.
  - `Accept` allows JSON, else 406.
  - `Content-Length` is there, else 411, and the body is at most 8 MB, else 413.
- The token: 32 random bytes (`secrets.token_urlsafe`), made when the switch is first turned on. It is kept in
  `secrets.json` under `mcp:http` and compared in constant time. *Make a new token* replaces it. Settings shows it
  only when asked. It is never in an address, a log or an error.
- The answers: JSON only. GET and DELETE get 405. The server sends no message of its own, so no stream is needed.
- The eras: `initialize` starts a handshake version (2025-03-26, 2025-06-18 or 2025-11-25). A client that asks for
  2024-11-05 gets 2025-11-25. A request with a version in `_meta`, or with a 2026 version header, is served as
  2026-07-28 with its header rules and statuses. Any other request needs a session id.
- The session id: the agreed version, the client's name and random bytes, signed with a key made from the token. The
  server keeps no table, a session survives a restart of the app, and a new token ends every session. It is a label
  for the log, not a credential: each request still needs the token.
- The rules: each request gets an `app.mcp.Server` of its own. The visibility switches, `mcp_write`, the job
  switches and the log are therefore the same as over stdio. The job tools still go through the app's own API with
  its secret (AgDR 22).
- Settings shows the address, the token and a setting for Claude Code, Cursor and VS Code. The VS Code setting asks
  for the token and holds none. Claude Desktop keeps its stdio setting. When another program has the port, Settings
  offers a new token too, since a client may have sent that program the old one.
- The limits: 16 connections, 60 seconds for a whole request to arrive, and 100 messages in a batch. Turning the switch
  off, or quitting, ends the open connections as well. A request that is being answered goes no further once the switch
  is off or its token was replaced.

## Consequences

- A client is set up once and keeps working when Sedjem is closed and opened again. While Sedjem is closed, the
  address doesn't answer, and reading works only over stdio.
- Claude Desktop gains nothing from this phase.
- A program of another account can take the port while Sedjem is closed, get the token from a client that connects,
  and use it later. The client can't check who listens. The switch is off at first, and Settings shows a port in use.
  The log shows each read until 2,000 newer entries push it out, and *Make a new token* ends a leaked one. On a
  computer that other people sign in to, the docs say to use stdio.
- A client that uses `localhost` is refused with 403, since another program could listen on `[::1]`. The settings in
  Settings use `127.0.0.1`.
- A tool that runs in a browser page and sends an Origin, such as the MCP Inspector without its proxy, is refused.
- The token sits in the files of the clients that keep it (Claude Code, Cursor). The Claude Code command also leaves
  it in the shell's history, and in the command's arguments while it runs.
- Claude Code refuses a name that it has already, and VS Code keeps the token it asked for, so a new token takes a step
  more in both. Settings says which.
- After a wrong token VS Code looks for an OAuth sign-in, which Sedjem doesn't have, and shows a dialog that doesn't help.
  An answer of 403 instead of 401 wouldn't change that: the code of VS Code 1.151.1 handles both in the same way. So a
  wrong token keeps getting 401, the status that the specification asks for, and the docs say what to press.
- All HTTP clients share one token, so one can't be shut out without the others. The name in the log is what the
  client says it is, as over stdio.
- The fixed-token check isn't the specification's OAuth flow. A client that offers only OAuth can't connect. Phase 4
  must look at sign-in again.
- A long tool call (up to 180 seconds for a link) holds its connection open until the answer, with no progress
  messages.

## Artifacts

- Issue [#10](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/10), phase 3.
- The listener and its checks: [app/mcp_http.py](../../app/mcp_http.py). Its tests:
  [tests/test_mcp_http.py](../../tests/test_mcp_http.py).
- The risks that are left: [the threat model](../17-threat-model.md#assistants-over-http).
