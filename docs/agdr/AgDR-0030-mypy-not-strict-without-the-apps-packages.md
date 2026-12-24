---
id: AgDR-0030
timestamp: 2026-12-23T20:37:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# mypy, not strict, without the app's packages

> In the context of quick checks that look for syntax errors and undefined names only (issue #53), facing functions without type annotations and a pipeline that installs only files pinned by hash, I decided to run mypy with its None checks off and other packages left out to achieve a check of a few seconds that finds wrong calls and missing attributes, accepting that it misses values that may be None and wrong calls into other packages.

## Context

- Issue [#53](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/53) asks for mypy or pyright in the `checks` job,
  not strict, pinned the way ruff is.
- The app and the scripts it is built with have about 1,500 functions, and none of them has type annotations. So a
  checker must work from what it can infer.
- Every program the workflows run is pinned by hash
  ([ADR 14](../adr/0014-everything-the-builds-install-is-pinned-by-hash.md)). The `checks` job installs the pipeline's
  tools and none of the app's packages.
- Measured on one laptop, on the app, the modules beside it, `desktop/` and `.github/scripts/` (48 files), without the
  app's packages:

| | mypy 2.5.0 | pyright 1.1.414 | basedpyright 1.40.3 |
|---|---|---|---|
| Installed size | 57 MB | 39 MB, and 232 MB of Node.js that it downloads when the computer has none | 282 MB, with Node.js as a pinned package |
| Time, without a cache | 2 s | 6 to 10 s | 6 s |
| Findings in the basic mode | 231 | 268, 65 of them packages that aren't installed | 275, 67 of them such packages |

- The findings of mypy and pyright were read through, and none is a mistake that a user could meet. Most say that a
  value may be None where the code has already made sure that it isn't, or ask for an annotation on an empty list or
  dict.
- 125 small mistakes were put into the code one at a time: a wrong name of a function or method, an argument left out
  and a wrong name of an argument. mypy found 101 and pyright 103. With the None checks and the requests for
  annotations off, mypy had 74 findings to begin with instead of 231, and found the same 101.
- With the app's packages installed, mypy has 51 more findings, all about how those packages describe their own types,
  takes 13 s instead of 2, and the job would have to install them first.

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| mypy | Python packages only, pinned by hash like ruff; the fastest of the three; also checks the code behind `os.name == "nt"` on Linux | Reports a call such as `f(*pair, x)` as having too many arguments, and knows Windows' own functions only on Windows |
| pyright, from PyPI | Infers a little more; understands `os.name` | Runs whichever Node.js the computer has, or downloads one when it starts, so no lock pins it; skips folders that start with a dot, also when its settings name them, so it can't check `.github/scripts/`; on Linux it skips the code for Windows |
| pyright with its `nodejs` extra, or basedpyright | As pyright, with Node.js from a lock | Four to five times mypy's size; the rest as pyright |
| The None checks on | Would find a None that the code forgot | 115 more findings in the 75 files to mark at the start, and no real one among them |
| The tests checked too | Wrong calls in the tests | About 1,600 findings, nearly all of them attributes that a `setUpClass` sets |

## Decision

Chosen: mypy, with the settings in `mypy.ini`, because it finds as much as pyright here, fits the locks as it is and
takes the least time.

- It checks every Python file but the tests. `bench/`, `site/`, `docs/`, `tools/` and `packaging/` are in too: they
  gave 21 findings together, and several of their scripts have no tests.
- It checks the bodies of functions without annotations, which mypy skips by default. The None checks
  (`strict_optional`) and the requests for annotations (`var-annotated`) are off.
- It looks at no installed package and always checks as if on Linux with Python 3.12, so the findings are the same on
  the runner and on any computer.
- What it reports by mistake is marked on its line with `# type: ignore[code]`, and with the reason where it isn't
  obvious. An ignore that is no longer needed is an error.
- mypy is in `requirements-dev.txt` like ruff, so it is in the lock that the Desktop build installs. PyInstaller then
  packed it into the app, because pydantic, which the tests' MCP SDK needs, imports it. `desktop/build.py` leaves it
  out by name.

## Consequences

- A call with a wrong argument or a name that doesn't exist fails the `checks` job, before the tests start. The 75
  files take about 4 s on the same laptop.
- 44 lines carry an ignore at the start. On the 8 lines with a call such as `f(*pair, x)`, a wrong number of arguments
  isn't found.
- A value that may be None isn't reported, and neither is a wrong call into another package, such as PyAV or requests.
  The tests are what finds those.
- New code that uses a function of Windows needs an ignore. `winreg` and `msvcrt` don't: `mypy.ini` treats both as
  unknown.

## Artifacts

- `mypy.ini`, `.github/workflows/tests.yml`, `.github/locks/tools.in`, `requirements-dev.txt`, `desktop/build.py`.
- Tests: `tests/test_pipeline.py`, `tests/test_build_stamp.py`.
- [The pipeline](../14-pipeline.md#what-runs-when) lists the check.
- Issue [#53](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/53).
