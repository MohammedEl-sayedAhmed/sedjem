---
id: AgDR-0032
timestamp: 2026-12-24T00:33:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# The app built in an environment of its own, without the test tools

> In the context of the Desktop build, which tests and packs the app in one environment, facing the test tools' packages in every download, I decided to make a second environment from the app's own lock and build there to achieve an app that holds only what it needs, accepting a second install in each build job.

## Context

- Issue [#241](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/241): the build installed `ci.txt`, which has 89
  packages, and 27 of them are there only for the tests. huggingface_hub imports the MCP SDK when it is installed, and
  PyInstaller follows that import. The released app had the SDK, with pydantic, starlette, uvicorn and others.
- `source.txt` has the other 62 packages: the app's and PyInstaller, at the same versions. The quick checks verify it,
  and the setup from source on Windows already installs it.
- This workflow publishes, so it restores no cache of an earlier run
  ([AgDR-0005](AgDR-0005-no-pip-cache-in-the-publishing-workflow.md)).
- In a run of 23 December 2026, installing `ci.txt` took 27 seconds on Linux and 60 on Windows. The whole workflow
  took 24 minutes, most of it the tests.
- CodeQL reports each step of this workflow that installs or runs something from the checkout, as a risk of a poisoned
  cache. The findings were triaged in [#58](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/58): the workflow
  restores no cache and builds only this repository's commits. The ratchet
  ([AgDR-0015](AgDR-0015-codeql-ratchet-on-a-baseline-branch.md)) knows each by a hash of the step's first 100
  characters, without spaces.

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| A second environment in the same job | The test tools can't get in, because they aren't there; the self-test from source also shows that the app's lock is enough; the build still waits for the tests on its system | A second install, shorter than the first: 62 packages, already downloaded in the same job |
| Leave the packages out by name, with `--exclude-module` | One line for each, no second install | The list has to follow every new dependency of the test tools; the app is still built and tested from source beside packages that it won't have |
| A job of its own for the build | The tests and the build are fully apart | A second runner with its own checkout and downloads for each system; side by side, a release has to wait for both by a rule that can be forgotten, and one after the other, each system waits for the slower one's tests |
| Remove the test tools with pip after the tests | No second environment | Needs a list of the 27 packages, and leaves whatever the tests or the removal left behind |

## Decision

Chosen: a second environment in the same job, because it needs no list of what to leave out, and a build still can't start
when the tests before it fail.

- The environment is in the runner's temporary folder. It is made from `setuptools.txt` and then `source.txt`, with
  `--require-hashes` as before.
- One step, `Install`, makes both environments, before the tests, and its first lines are the ones it had. A step of its
  own for the second would be one more finding of the kind that was triaged, and a new name for the first would make the
  known one look new. Both would fail the ratchet, with nothing new to look at.
- Made before the tests, the second environment is one that they could change. A step after the tests would rule that
  out. That is given up, because it would protect little: the tests run in the checkout that the build packs.
- pip may use the files that the same job downloaded for the first environment, and checks their hashes again. The one
  exception is proxy-tools, which comes only as source code: pip builds a wheel from the checked archive for the first
  environment, keeps it, and installs it in the second without another check. Both installs are in one step, so no test
  runs in between. Nothing comes from an earlier run.
- `desktop/build.py` compares the packages in the finished build with the two locks, and stops when one is in `ci.txt`
  alone. This also covers a build on a developer's computer. `desktop/notices.py` tells it which packages are in the
  build, from PyInstaller's records.
- The check is in `desktop/build.py` and not among the licence checks, because such a package can have a licence entry
  and still not belong in the app.
- `readline`, `_gdbm` and `_dbm` are left out by name. They are part of Python, so no lock can keep them out.

## Consequences

- A build from an environment that has the test tools fails at the end, with the names of the packages.
- The check knows only the packages in the locks. Any other package on a developer's computer that a library imports
  still gets in. So does a test package of Debian or Ubuntu, in an environment made with `--system-site-packages`:
  those have no list of their files, so the check doesn't recognise them. The workflow's builds have neither.
- CodeQL shows one finding for both installs. It no longer reports the self-test from source and the build, probably
  because they run a Python whose path is in a variable. They still run the checkout's code, as before, so what was
  decided in #58 still applies to them.
- The tests don't run with exactly the packages of the build. The self-tests, from source and of the build, are what
  shows that the app needs none of the 27.
- The table of licences no longer has pywin32, which only the MCP SDK needs.
- Each build prints its size and the projects in it, also for a pull request.

## Artifacts

- `.github/workflows/desktop.yml`, `desktop/build.py`, `desktop/notices.py`, `desktop/licences/bundled.toml`.
- Tests: `tests/test_pipeline.py`, `tests/test_build_stamp.py`, `tests/test_notices.py`.
- [The pipeline](../14-pipeline.md#locks) and [the desktop app](../10-desktop.md#build-it) describe it.
- Issue [#241](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/241).
