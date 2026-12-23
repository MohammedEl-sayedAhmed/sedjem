---
id: AgDR-0028
timestamp: 2026-12-23T16:58:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# A strict policy for the page, with eval in the native window only

> In the context of a page that shows text from many outside sources and had a Content-Security-Policy for frames only (issue #125), facing pywebview's bridge, which runs new Function and eval inside the page and stops working under a policy that forbids them, I decided to serve one strict policy to browsers and the same policy with 'unsafe-eval' at the address that only the native window opens, to achieve a page where no injected script runs and which connects only to the app, accepting two policies that differ in one word, inline style attributes, and a native window where eval stays possible.

## Context

- Issue [#125](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/125) asks for a policy with scripts, styles and
  connections from the app only, and for a refusal of requests from other sites.
- The page loads its own scripts, styles, images and API, a `data:` image in `app.css` (the tick of a checkbox), a
  `blob:` address for a recording picked to upload, and YouTube's player in a frame. It loads no font, no worker and
  nothing else from another host.
- The page had one inline script, which sets the theme before the page is drawn. It has no inline event handler and no
  `<style>` element. Its code writes about 40 `style` attributes, most with a value that changes, such as a progress
  bar's width or a speaker's colour.
- The page that answers `/api/login` has an inline script with the secret in it, so it can't be a file.
- pywebview 6.2.1 puts its own scripts into the page through the web engine, which the policy doesn't stop. Inside
  them, `finish.js` makes each function of the bridge with `new Function`, and `Window.evaluate_js` runs its text with
  `eval`. Each answer of the bridge goes through `evaluate_js` too. The page's policy applies to both.
- A trial ran pywebview 6.2.1 in a GTK window with WebKitGTK 2.52. Under the strict policy every `evaluate_js` failed
  with an `EvalError`, so the window can't get the secret. With `'unsafe-eval'` the window signed in, showed a
  transcript and loaded its sound. pywebview's scripts gave the same two results in Chromium 153, the engine family of
  WebView2.

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| One policy for every window, with `'unsafe-eval'` | The simplest: one policy, and the tests' policy is the one every window has | Browsers allow eval for nothing, and the whole Linux build uses a browser |
| A strict policy, and `'unsafe-eval'` only at `/?window=native`, which the native window opens | A browser gets the strictest policy that works; the address needs no state in the server and works for a second start's window too | Two policies; a new place that opens a native window must use the address, or its bridge is dead |
| A strict policy everywhere, and changes to pywebview's scripts | No eval anywhere | Sedjem would own a changed copy of the bridge and of `evaluate_js`, to follow at every pywebview update |
| The theme script inline, allowed by a hash | No extra request | The hash must follow every change of the script, or the theme is wrong without a clear reason |
| The theme script in a file in the page's head | No hash; the browser waits for it before it draws the page, so the wrong theme never shows | One more small request to the local server |

## Decision

Chosen: the strict policy with `'unsafe-eval'` only at `/?window=native`, and the theme script in
`app/static/theme.js`, because each window then has the strictest policy it works with, and nothing in the policy can go
stale when a script changes.

- The policy starts from `default-src 'none'`. It allows scripts, styles, images, media and connections from the app
  itself, `data:` images, `blob:` media and frames from `https://www.youtube-nocookie.com`. It allows no `<base>`, no
  form that the browser sends itself, and no other page that frames this one.
- `style-src-attr 'unsafe-inline'` allows `style` attributes only. A `<style>` element is still refused. Rewriting the
  page's `style` attributes would touch most views, and a style can't run script.
- The page that answers `/api/login` gets a policy of its own that allows nothing but its one script, by a hash that
  the server computes from the page it sends.
- `native_address()` in `app/desktop.py` makes the native window's address, and the self-test's window uses it too.
- Outside `/api/` the server refuses every request that the browser marks `Sec-Fetch-Site: cross-site`, except a
  top-level opening of the page at `/`. That page holds no data, and a link on another site may open it. Opened so, it
  gets the policy without eval, also at `/?window=native`.
- Under `/api/`, except the login, it refuses `cross-site`, `same-site` and every request with a `Sec-Purpose` header.
  Chromium sends that header when a page has it ask for an address ahead (a speculation rule), and marks the request
  `none`. To allow only `same-origin` would be simpler, but a trial in Chromium 153 showed that the browser's own
  *Save video as* sends `none`. *Open video in new tab*, seeking and a reload send `same-origin`.

## Consequences

- Script that got past the escaping doesn't run, in any window, and the page connects only to the app. In the native
  window eval works, but only for script that already runs.
- Another site can't tell from an image or a frame whether Sedjem answers with its own files, since those are refused
  too.
- A new thing in the page, such as a font, a worker or a picture from another host, needs a change of the policy.
  Every browser test fails when a page goes against it.
- `Sec-Fetch-Site` treats every port of 127.0.0.1 as the same site. So a page from another local server can load the
  app's own files, such as the logo, but no data.
- A browser that doesn't know `style-src-attr` (Firefox before 108, Safari before 15.4) shows the page without its
  `style` attributes: it works, with some widths and colours missing.
- A browser without `Sec-Fetch-Site`, a script, the MCP server and a paired computer send no such header, and nothing
  changes for them.

## Artifacts

- `app/server.py`, `app/desktop.py`, `app/selftest.py`, `app/static/theme.js`, `app/static/index.html`.
- Tests: `tests/test_ui_policy.py`, `tests/test_session.py`, `tests/ui_support.py`.
- [The threat model](../17-threat-model.md#the-local-server-and-its-page) has the checks of the server and the page.
- Issue [#125](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/125).
