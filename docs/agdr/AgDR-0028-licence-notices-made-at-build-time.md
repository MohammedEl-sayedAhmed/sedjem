---
id: AgDR-0028
timestamp: 2026-12-23T14:26:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# Licence notices made at build time, with a checked table for what wheels leave out

> In the context of desktop builds that bundle about a hundred other projects, facing licences that only partly come with the packages and dependencies that change often, I decided to make the notices at build time from what was really bundled, with a small table for what the packages don't say, to achieve a list that can't fall behind without a failing build, accepting that a new version of eleven packages needs somebody to look at its libraries again.

## Context

- Issue [#129](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/129). A build must have an entry for every
  package and native library in it, on Windows and on Linux.
- PyInstaller's analysis decides what a build contains. The list differs per system, and it includes libraries of the
  Linux system that the build runs on.
- Most wheels have their licence files. Five that a build can bundle have none: ctranslate2, sherpa-onnx-core,
  tokenizers, flatbuffers and proxy-tools.
- Wheels also carry other projects' libraries, such as FFmpeg and x264 in PyAV and cuDNN in CTranslate2. Their own
  licences are often not in the wheel, and code compiled into a library can't be seen from outside.

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| Made at build time from PyInstaller's records, with a table for the rest | Lists what is really there; a new package with its licence needs no work; a gap fails the build | The table has to be looked at again for new versions of some packages |
| A notices file written by hand and committed | Simple to read and to ship | Nothing ties it to the build; it differs per system; it is wrong after the first update |
| A tool that lists installed packages, such as pip-licenses | No code of our own | Lists what is installed, not what is bundled; doesn't know the native libraries or the system's |
| Table entries tied to the package's version | A new version always gets a look, so versions and licences stay true | Fails for a new version even when nothing changed |
| Table entries tied to the exact file names | Fails only when a library's file changed | Says nothing about code compiled in; every wheel has new hashes in its names |

## Decision

Chosen: notices made at build time, with table entries tied to the package's version, because the records are the only
true list of a build's contents, and a version is the one thing that always changes when a wheel's contents do.

- A native library must match a name in the table, so a new one can't get in unseen.
- A text in the repository is copied from the project's own source at the bundled version, and the table says from
  where.
- The Microsoft runtime files match by name wherever they come from, since several wheels and Windows bring them.
- The system's libraries on Linux get the copyright file of the package that `dpkg` names.

## Consequences

- Dependabot's pull requests for these packages fail until the table has been looked at: av, cryptography, ctranslate2,
  faster-whisper, flatbuffers, proxy-tools, pywebview, sherpa-onnx with sherpa-onnx-core, soundfile and tokenizers.
- A Linux build on a system without `dpkg` stops at the system's libraries.
- What is compiled into a library is listed as far as its project's build files name it. Rust crates are not listed
  one by one.
- The facts about FFmpeg's licence in PyAV are in [the desktop document](../10-desktop.md#ffmpeg-in-pyav), and a test
  reads them from the wheel.

## Artifacts

- `desktop/notices.py`, `desktop/licences/`, `desktop/build.py`, `desktop/installer.iss`.
- Tests: `tests/test_notices.py`.
- Issue [#129](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/129).
