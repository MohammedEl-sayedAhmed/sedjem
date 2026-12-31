# Working on Sedjem

This file is for coding agents, and for anyone new to the repository: the commands, the layout, the rules and the
traps. [docs/README.md](docs/README.md) has the full story, and [the pipeline](docs/14-pipeline.md) has the rules for
every change.

## What Sedjem is

Sedjem makes transcripts of Egyptian Arabic–English meetings and calls on the user's own computer, and labels each
speaker by voice. It is a Python 3.12 app: a local web server with a plain HTML, CSS and JavaScript UI, shown in a
desktop window (pywebview) or a browser tab. Local models run in a separate worker process, and nine hosted services
can be used with the user's own API key. It ships for Windows and Linux, and for macOS on Apple silicon.
[How Sedjem fits together](docs/16-architecture.md) has diagrams of the parts.

## Set up

```sh
# Linux
uv venv .venv --python 3.12
uv pip install --python .venv -r requirements.txt
uv pip install --python .venv -r requirements-dev.txt   # tests: Playwright, the MCP SDK, PyYAML, coverage, ruff, mypy

# Windows
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-desktop.txt
```

The native window on Linux also needs `requirements-desktop.txt` and GTK WebKit, or `pywebview[qt]`
([the desktop app](docs/10-desktop.md)). CI installs from the hash locks in `.github/locks/` instead.

## Run

```sh
SEDJEM_HOME=/tmp/sedjem-try SEDJEM_NO_USAGE=1 ./app.sh   # a throwaway data folder, and no usage counts
./app.sh --desktop                                      # the desktop window
.venv/bin/python transcribe.py meeting.m4a --speakers 3 # the command line, without the app
```

The app listens on 127.0.0.1, on a new free port at each start. [The app](docs/09-app.md) lists its options and
settings.

## Test and check

CI requires eight checks before a pull request can merge, with the branch up to date with main: `checks`, the tests
on Ubuntu and Windows, `windows-source`, the setup from source on Windows, `dependency-review`, `codeql-ratchet`
(no CodeQL finding that main doesn't have), `code-scan` (no finding of Bandit, zizmor or Opengrep) and `footprints`
(no AI-tool attribution, see Rules). Run the first four with the virtual environment active
(`. .venv/bin/activate`); the `checks` job also runs actionlint on the workflows. A pull request is merged by
squashing, and its branch is deleted after.

```sh
python -m unittest discover -s tests -v                              # every test; hosted services are local stand-ins
python .github/scripts/run_tests.py --coverage                       # as CI runs them, with coverage
python -m unittest tests.test_docs_links tests.test_public_text -v   # links in the docs, and the public-text rules
ruff check .                                                         # syntax errors and the pyflakes rules
mypy                                                                 # types, in all the Python but the tests
python .github/scripts/locks.py check                                # the locks match the requirement files
git ls-files -z '*.js' | xargs -0 -n 1 node --check
git ls-files -z '*.sh' | xargs -0 shellcheck
```

The job `code-scan` looks for security mistakes, and passes only without a finding. Correct what it finds. When the
code is right as it is, accept the finding on its line, with the rule and the reason
([how](docs/14-pipeline.md#the-code-scan)).

```sh
# two of its tools, once, from their lock; Opengrep is one program (docs/14-pipeline.md, The code scan)
python -m pip install --require-hashes -r .github/locks/tools.txt
# the Python, and no file that bandit had to skip (-x '': in a git worktree it would leave out .github/scripts)
git ls-files -z '*.py' ':!tests/' | xargs -0 bandit -x '' -c bandit.yaml |
  awk '{print} /^\tNo issues identified/ {ok++} /^Files skipped \(0\)/ {ok++} END {exit ok != 2}'
# the workflows
zizmor --offline --strict-collection .
# a request's text in a file's path, in the files that git knows
opengrep scan --config .github/opengrep.yml --enable-interfile --interfile-depth=-1 --timeout=0 --strict --error app
```

The browser tests (`tests/test_ui*.py`) skip without Playwright or a browser, unless `SEDJEM_UI_REQUIRED=1` is set.
The Linux tray's tests (`tests/test_tray_linux.py`) skip without `dbus-daemon` or jeepney, unless
`SEDJEM_DBUS_REQUIRED=1` is set, and the Windows icon's (`tests/test_tray_windows.py`) run on Windows only.
`RUN_MODEL_TESTS=1` also runs a real model on a public clip.

## Layout

- `app/`: the app. `server.py` is the local server and its JSON API, `jobs.py` the queues and the job state,
  `engines.py` the local worker and the hosted services, `config.py` and `config.toml` the settings and the models,
  `remote.py` the jobs for other computers, `mcp.py` the MCP server, `mcp_http.py` the same over HTTP, and
  `static/` the UI.
- `recordings.py`: opens every recording, for the app and for `transcribe.py`.
- `transcribe.py`, `speakers.py`, `nemotron.py` and `align.py`: the speech and speaker code. The worker runs
  `transcribe.py`. Only `transcribe.py` runs from the command line, and it reaches the other three through
  `--speakers`, `--voiceprint-model` and `--align`.
- `tests/`: the unittest suites. `tests/test_ui*.py` drive a browser with Playwright.
- `desktop/`: the PyInstaller build (`desktop/build.py`), the Windows installer (`desktop/installer.iss`) and the disk image
  for macOS (`desktop/dmg.py`).
- `site/`: the website, built by `site/build.py` and published by the Pages workflow.
- `docs/`: the numbered pages, the decision records in `docs/adr/` and `docs/agdr/`, and raw material in
  `docs/research/`.
- `bench/`: the benchmarks. `packaging/winget/`: the winget manifest. `.github/`: the workflows, locks and scripts.

## Rules

- Every change an agent makes goes through a pull request. Commit titles start with the area they change, such as
  "Docs: ...", "Pipeline: ..." or "Website: ...", because the release notes are drafted from them.
- Tests come with the change, and the checks above pass.
- No AI-tool attribution in the history: no co-author trailer for an assistant, no "Generated with" note, no robot
  emoji, in a commit message, in the lines a commit adds, or in a pull request's title or description. Using an AI
  tool is fine; attributing it is not. The `footprints` check fails a pull request that has one
  ([ADR 15](docs/adr/0015-no-ai-tool-attribution-in-the-history.md)). Only `.github/scripts/check_footprints.py` and
  its test may name the patterns.
- A changed requirement file comes with its locks: run `python .github/scripts/locks.py` and commit `.github/locks/`.
  Dependabot can't make the locks, so they are pushed by hand on its pull requests.
- Docs say what changed, in plain prose: no bold, no em dashes (en dashes are fine), British spelling, and lines
  wrapped at about 116 characters, as in the existing docs. The pipeline page lists the rules that the tests check.
- Nothing private: no recordings, transcripts or keys, and no names or paths from a personal computer. Write
  `/home/you/...` in examples. `tests/test_public_text.py` checks every tracked file and every new one.
- When an agent picks between real options, it writes an AgDR in the same pull request
  ([agent decisions](docs/agdr/README.md)). Records that have been carried out are never edited.
- Anything new that goes online is added to [the privacy policy](docs/privacy.md), and a recording leaves the computer
  only after the user allows it
  ([ADR 0002](docs/adr/0002-recordings-and-transcripts-stay-on-the-computer.md)).

## Traps

- From source, the data folder is the repository itself, so running the app writes `app_data/` and `models/` into
  it. Use `SEDJEM_HOME` for a scratch folder.
- Private data sits in ignored folders: `app_data/`, `data/`, `audio-test/`, `courses/`, most of `results/`, and
  `models/`. Never read, list, quote or commit them.
- A local job needs its model downloaded first, in Settings → Models: faster-whisper runs with
  `local_files_only=True`.
- Open a recording only with `recordings.open_recording` or `recordings.decode_audio`, never with `av.open` or
  faster-whisper's `decode_audio`: they take only the formats of recordings, and say so when a file is something else.
- Keep heavy libraries out of the app process: the models and the GPU probe run in the worker subprocess. Only the
  worker (`app/worker.py`) imports `transcribe.py`, which loads the engines; the app reads the style hint from
  `style_hint.py`. A module that is imported dynamically needs `--hidden-import` or `--collect-*` in
  `desktop/build.py`.
- CI runs the tests on Ubuntu and Windows. Keep the retries for replacing and deleting files on Windows, and stay on
  Python 3.12.
- Every scripted request needs the secret in the `X-Sedjem-Token` header (from `session.key` in the data folder,
  beside `port`, both new at each start; tests use `app.session.secret`), a request that changes something also needs
  the `X-Sedjem: 1` header, and every request must be addressed to the app's own host and port
  ([the app](docs/09-app.md#api-for-scripts)).
- In the MCP server, only protocol messages may reach stdout, transcript text is untrusted data, and writes are off
  by default. Over HTTP (`app/mcp_http.py`) the checks at the top of the module run before anything else, in that order,
  and the token goes into no log, error or answer but that of its own route. Tests set `http_port = 0` under
  `[assistants]`, for a free port.
- Set `SEDJEM_NO_USAGE=1` when you run the app yourself, so that no usage counts are sent. The tests never send them.
- The safety net is thin in places: ruff checks only for errors, mypy isn't strict and leaves out the tests and the
  calls into other packages, and coverage is measured but not enforced. Run the tests near your change, and add tests
  with it. A false alarm of mypy gets `# type: ignore[code]`, with the reason where it isn't obvious.
