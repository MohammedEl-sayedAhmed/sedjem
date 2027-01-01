---
id: AgDR-0037
timestamp: 2026-12-31T09:16:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# A disk image for macOS, signed ad hoc, for Apple silicon

> In the context of a Sedjem that already runs on macOS from source, facing Mac users who have nothing to download, I decided to pack the PyInstaller app into a disk image with macOS's own tools and to sign it ad hoc to achieve a download that installs by dragging, accepting that macOS blocks its first start until the user allows it.

## Context

- Issue [#270](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/270). PyInstaller makes a `Sedjem.app` on macOS
  without a change, and its self-test passes on an Apple silicon Mac with macOS 27.
- A Mac with Apple silicon starts no program without a signature. An ad hoc one is enough for that, and names nobody.
- For a download without a warning, macOS wants a signature of a paid Apple developer account and Apple's check of each
  version (notarisation). The Windows installer isn't signed either.
- The App Store isn't wanted. Its sandbox would also stop Sedjem from reading recordings where they are.

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| A disk image made with `hdiutil` | Nothing to install or to pin; what Mac users know | A plain window, without a picture that shows where to drag |
| A disk image made with create-dmg or dmgbuild | A window with a picture | One more tool to pin, and Finder scripting that can fail on a runner |
| A zip of the app | The simplest | People start the app from the Downloads folder, where macOS runs it from a random read-only place |
| A `.pkg` installer | Can install for all users | macOS blocks an unsigned one as well, and it asks for an administrator |

| Option | Pros | Cons |
|--------|------|------|
| Signed ad hoc | Costs nothing | The first start needs *Privacy & Security → Open Anyway*, once for each version |
| Signed and notarised | Opens as any other app | A yearly fee, and an account and its keys, which are the maintainer's to decide |

## Decision

Chosen: a disk image made with `hdiutil`, of an app signed ad hoc, because it needs no new tool, account or secret, and
signing can be added later without changing the rest.

- `desktop/build.py` finishes the app: the version, the oldest macOS, the notices, and then the signature.
  `desktop/dmg.py` packs it, and refuses an app that the build didn't finish.
- The identifier is `app.sedjem.Sedjem`, from the website's domain. macOS keeps permissions by it, so it doesn't change.
- Only Apple silicon. Intel Macs would need a second build, and nobody has tried Sedjem on one.
- The workflow tests the app from the finished image. The `release` job takes the image by name, so that a version without
  it isn't published, as for the other two systems.

## Consequences

- The build needs a PyAV wheel for macOS without x264 and x265, as the other systems have
  ([AgDR-0035](AgDR-0035-pyav-wheels-without-the-gpl-encoders.md)). Until `av.in` names one, the licence check stops it.
- A release and a nightly preview now wait for a third system, and fail when it fails.
- *Update now*, the tray icon, notifications and the start at sign-in don't exist on macOS.
