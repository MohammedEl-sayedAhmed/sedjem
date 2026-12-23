---
id: AgDR-0028
timestamp: 2026-12-23T14:26:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# Licence notices made at build time, with a checked table for what wheels leave out

> In the context of desktop builds that bundle about a hundred other projects, facing licences that only partly come with the packages and dependencies that change often, I decided to make the notices at build time from what was really bundled, with a small table for what the packages don't say, to achieve a list that can't fall behind without a failing build, accepting that a new version of eighteen packages needs somebody to look at its libraries again.

## Context

- Issue [#129](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/129). A build must have an entry for every
  package and native library in it, on Windows and on Linux.
- PyInstaller's analysis decides what a build contains. The list differs per system, and it includes libraries of the
  Linux system that the build runs on.
- Most wheels have their licence files. Five that a build can bundle have none: ctranslate2, sherpa-onnx-core,
  tokenizers, flatbuffers and proxy-tools.
- Wheels also carry other projects' libraries, such as FFmpeg and x264 in PyAV and cuDNN in CTranslate2. Their own
  licences are often not in the wheel, and code compiled into a library can't be seen from outside.
- A package's metadata can state its licence wrongly. PyInstaller's License field has "or later" and an exception, and
  its classifier has neither.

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
- A project compiled or copied into a package or library is listed when the build of that takes it in as files of its
  own, or when it shows under its own name in the library. Left out are Rust crates and what they bring, headers that
  only describe something outside the build, what compilers and generators add, and code that a project adapted in its
  own source files. [The desktop document](../10-desktop.md#what-is-listed) has the rule with examples.
- The table can state a package's licence. A classifier is used only for a package that states no licence itself.
- The Microsoft runtime files match by name wherever they come from, since several wheels and Windows bring them.
- The system's libraries on Linux get the copyright file of the package that `dpkg` names.

## Consequences

- Dependabot's pull requests for these packages fail until the table has been looked at: av, cffi, cryptography,
  ctranslate2, faster-whisper, flatbuffers, proxy-tools, pyinstaller, pyinstaller-hooks-contrib, pywebview, pywin32,
  pyyaml, sherpa-onnx with sherpa-onnx-core, soundfile, tokenizers, transcribe-cpp-native and yt-dlp-ejs.
- A Linux build on a system without `dpkg` stops at the system's libraries.
- Nothing fails when a project inside a package or library has no entry. It has to be found by looking at the build
  files and the library, and the desktop document says how.
- The facts about FFmpeg's licence in PyAV are in [the desktop document](../10-desktop.md#ffmpeg-in-pyav), and a test
  reads them from the wheel.

## Artifacts

- `desktop/notices.py`, `desktop/licences/`, `desktop/build.py`, `desktop/installer.iss`.
- Tests: `tests/test_notices.py`.
- Issue [#129](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/129).
