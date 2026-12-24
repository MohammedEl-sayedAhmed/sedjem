---
id: AgDR-0035
timestamp: 2026-12-24T07:40:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# PyAV wheels of our own for the builds, without x264 and x265

> In the context of the desktop builds, facing two GPL libraries in PyAV's wheels, I decided to build the same wheels without them and to pin ours by address and hash to achieve builds without GPL parts, accepting that we build PyAV's FFmpeg ourselves for each new version.

## Context

Sedjem's author also offers it under commercial licences ([ADR 4](../adr/0004-agpl-with-commercial-licences.md)). A copy
under such a licence can't contain parts that are under the GPL alone. PyAV's wheels on PyPI bring x264 and x265, which
are under GPL version 2 or later, and FFmpeg's libavcodec loads both.

Sedjem used x264 for the video on the job page. Since
[AgDR-0031](AgDR-0031-vp9-and-opus-in-mp4.md) it makes the video without x264 too: with the system's H.264 encoder on
Windows, and in VP9 on Linux. It never used x265.

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| PyAV's own build without the two libraries | The same FFmpeg version and the same other libraries as today. Every source is pinned by its hash. | A build of about half an hour on GitHub for each new version. |
| PyAV built against a ready-made LGPL FFmpeg of another project | No FFmpeg build of our own. | A development version of FFmpeg with about 50 more projects to list. Old files get deleted there. |
| Deleting the two libraries from the finished app | No wheel of our own. | libavcodec loads both when it starts, so nothing would work. |
| Another package that has such wheels | Nothing to build. | None was found on PyPI. |

## Decision

Chosen: PyAV's own build without the two libraries, because it changes the least and can be repeated.

- The wheels have the version `18.1.1+lgpl1`, so nobody takes them for PyPI's.
- `.github/locks/av.in` has their addresses, one for each system. The locks for the tests and for the build have the
  SHA-256 of both, so the app is built from what was tested.
- `requirements.txt` stays as it is. A setup from source gets PyAV's own wheel, which has x264. Sedjem doesn't pass that one on.
- `desktop/notices.py` stops a build with anything in it that is under the GPL alone, by the licence that each part
  states. So no later change can bring such a part back without anyone noticing.
- It also stops a build with anything under the LGPL that has no address for its source. The notices name that address.

## Consequences

- The runtime libraries of GCC stay. Their GPL has an exception for the programs that contain them.
- PyInstaller's start-up program stays, for the same reason. The rest of PyInstaller has no exception. 23 of its modules
  were in every build, through pywebview's hook, and `desktop/build.py` now leaves them out.
- The check reads stated licences. GPL code inside a package that states another licence needs a look by a person, at each
  new version, as before.
- A library that a Linux build takes from Ubuntu needs its licence in `bundled.toml`, or the build stops.
- On Linux, a recording that has to be converted gets a VP9 video. On Windows it is normally made with the system's encoder.
- No workflow tests x264 now, which a setup from source still uses. When `app/video.py` or PyAV changes, someone runs
  `tests/test_video.py` with PyPI's PyAV.
- FFmpeg's libraries are under the LGPL, so whoever gets a build must be able to get their source. The release of the
  wheels has it, and the notices of each build name the address.
- Dependabot doesn't see the wheels. Someone has to look for a new PyAV, and for a new FFmpeg in its build.
- pip-audit looks up `18.1.1`, since the advisories don't know `18.1.1+lgpl1`.

## Artifacts

- `.github/locks/av.in`, `.github/scripts/locks.py`, `desktop/licences/bundled.toml`, `desktop/notices.py`
- `tests/test_pipeline.py`, `tests/test_notices.py`
- [FFmpeg in PyAV](../10-desktop.md#ffmpeg-in-pyav), [the locks](../14-pipeline.md#locks)
