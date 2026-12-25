---
id: AgDR-0036
timestamp: 2026-12-25T21:00:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# Clicks on the tray after each build, on GitHub's Windows 11

> In the context of a tray icon and notifications that only a real click tests, facing no computer with Windows 11 to try them on, I decided to click through each installed build by script on GitHub's Windows 11 and Windows Server machines, and to publish a version only after that, to achieve the check on Windows 11 with every build, accepting some minutes more and a test that a new image of those machines can break.

## Context

- Issue [#267](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/267). The tray
  ([#155](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/155)) had to be checked on Windows 11.
- `tests/test_tray_windows.py` makes the real icon and calls its handlers by code. The window that opened behind the
  program in use ([#265](https://github.com/MohammedEl-sayedAhmed/sedjem/pull/265)) was found only with a real mouse, on
  Windows 10.
- GitHub has one Windows 11 machine that is free for public repositories, `windows-11-arm`. Sedjem is built for x64, and
  Windows 11 on ARM emulates x64 programs. GitHub's free x64 machines have Windows Server.
- A trial on 25 December 2026 found a signed-in user with a desktop on both machines:

| | `windows-11-arm` | `windows-latest` |
|---|---|---|
| Windows | 11 Enterprise, 25H2 (build 26200) | Server 2025, 24H2 (build 26100), with Windows 11's taskbar |
| Processor | ARM | x64 |
| Over the desktop | Windows' first-start page, and a console of GitHub's agent | a console of GitHub's agent |
| Windows that open by themselves | a console of wsl.exe, which GitHub's agent calls every minute or so, and OneDrive's | none |
| "Do not disturb" | on | on |
| Sedjem's first start, measured twice | 14 and 34 seconds | 3 seconds each time |

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| Clicks by script on GitHub's machines, after each build | Real Windows 11; runs again after every fix; no computer to keep | ARM, so with emulation; GitHub changes the image; a restart would end the job |
| A virtual machine with Windows 11 on somebody's computer | x64; signing out and a restart can be tried | A licence, or a trial copy that ends after 90 days; not with each build |
| A rented Windows 11 | x64; signing out and a restart can be tried | Costs money, and its password would be a secret of the repository |
| By hand before a release | A person sees what no script looks for | Needs such a computer; what changes after the test goes out untried |

How the script finds what to click:

| Option | Pros | Cons |
|--------|------|------|
| UI Automation through comtypes | Finds buttons and texts by their names, as a screen reader does; one package in Python alone, so it installs on ARM too | Names in English, so an English Windows |
| pywinauto | Has functions for windows and clicks | Three more packages for a few functions |
| Fixed points on the screen, or pictures to look for | No package | Break with each change of the look |

## Decision

Chosen: clicks by script on both of GitHub's machines after each build, through comtypes.

- The job `clicks` of the Desktop build installs the new installer and runs `tests/test_windows_clicks.py`. The
  `release` job needs it, so a release and a nightly preview come out only when it passed.
- comtypes has a lock of its own, `clicks.txt`. The test needs nothing else, and the packages of `ci.txt` aren't locked
  for Windows on ARM.
- The test first makes the desktop like a user's: a larger screen, no first-start page, "Do not disturb" off. It closes
  the notifications of other programs, because Windows shows one at a time.
- The job keeps wsl.exe and OneDrive from starting. A window that takes the front closes an open menu, as it does for a
  user, and the click then goes to the program behind it.
- Another program has the whole screen. A test closes Sedjem's window with its X, works in the other program, and then
  opens Sedjem in one of the ways a user has. It checks which of the two windows is above.
- A test isn't repeated when it fails. A click that works only sometimes is a mistake of Sedjem's as much as one that
  never works.
- The run keeps pictures of the screen for 7 days, also when every test passed: what a test is about to click on, and how
  it ended.

## Consequences

- A new image of a machine can make the test fail with nothing wrong in Sedjem. The nightly preview runs it too, so that
  shows within a day, and no version comes out until the test is adapted.
- Not covered: signing out and in, a restart, and Windows 11 on x64. The emulation and Windows Server's taskbar come
  close to the last one.
- Windows 10 isn't covered either, since GitHub has no such machine, and it behaves differently in places. The preview from
  before #265 passes the test on both machines: there a clicked notification lets go of the front, and on Windows 10 it
  keeps it. `tests/test_tray_windows.py` has the tests of that fix.
- The test ends programs and changes settings, so it isn't for a computer that somebody uses. It runs only when
  `SEDJEM_CLICKS` is set, and stops where Sedjem has data.
- A pull request that changes the tray's code runs the Desktop build now.

## Artifacts

- `tests/test_windows_clicks.py`, `.github/workflows/desktop.yml`, `.github/locks/clicks.in`, `.github/scripts/locks.py`.
- [The pipeline](../14-pipeline.md) and [the desktop app](../10-desktop.md#what-was-checked-and-what-not-yet) describe it.
- Issue [#267](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/267).
