# The pipeline

Every change to Sedjem is checked before it reaches main, and releases are built from commits whose tests
passed. The workflows are in [`.github/workflows/`](../.github/workflows/), the scripts they run in
[`.github/scripts/`](../.github/scripts/), and each workflow file says at its top what it does and why. This page
covers what runs when, how to read a failed run, how to cut a release and how to undo one, the security checks,
the rules for public text, and the choices still open.

## What runs when

| Workflow | When | What |
|---|---|---|
| Tests (`tests.yml`) | every push to main and every pull request | the quick checks, then the test suite on Linux and Windows and the setup from source on Windows |
| Desktop build (`desktop.yml`) | pull requests that change how the app is built or started, by hand, and when Release or Nightly preview calls it | the tests again, the three builds with their self-tests, the installer and its update tests, the disk image for macOS, and [clicks on the installed app](#clicks-on-the-tray); publishes only when called or for a pushed tag |
| Release (`release.yml`) | by hand, with the version | checks the version and the commit, tags it, has the Desktop build publish it, and then starts Pages on main |
| Nightly preview (`preview.yml`) | once a day | a pre-release of main's newest tested commit ([updates](12-updates.md#nightly-preview-builds)) |
| CodeQL (`codeql.yml`) | every push to main and pull request, and on Mondays | CodeQL's security queries on the Python, the JavaScript and the workflows; a pull request fails only on findings that main doesn't have (`codeql-ratchet`), and main's findings are written to the `security-baseline` branch ([the ratchet](#the-codeql-ratchet)) |
| CodeQL baseline guard (`codeql-baseline-guard.yml`) | every push to the `security-baseline` branch | puts back what anyone but the CodeQL workflow pushed there, and opens an issue |
| Scorecard (`scorecard.yml`) | on Mondays, every push to main, and when the branch protection rules change | the OpenSSF Scorecard of the repository's own supply-chain practices, with its findings in the Security tab |
| Footprints (`footprints.yml`) | every pull request, also when its title or description is edited | fails on AI-tool attribution in the commits, the title or the description ([ADR 15](adr/0015-no-ai-tool-attribution-in-the-history.md)) |
| Security (`security.yml`) | every push to main and pull request, and on Mondays | pip-audit on the locks, every package the workflows install, the dependency review of a pull request, and the scan of Sedjem's own code with Bandit, zizmor and Opengrep (`code-scan`, [the code scan](#the-code-scan)) |
| Dependabot (`.github/dependabot.yml`) | on Mondays | pull requests that update the pip requirements and the actions |
| Pages (`pages.yml`) | pushes to main that change the website or the benchmark results it shows, after each day's stats, after a release (the Release workflow starts it, also when winget failed), by hand | the website ([site/build.py](../site/build.py)), built from main; it never follows a run for a fork's pull request |
| Repository stats (`stats.yml`) | once a day | the numbers and charts on the `stats` branch |

The quick checks are one job, `checks`, of a minute or two, and the slower jobs of the Tests workflow start only
after it passes:

- the locks: each one in `.github/locks/` must have been made from the requirement files as they are
  ([Locks](#locks));
- ruff on the Python, with the rules in [`ruff.toml`](../ruff.toml): syntax errors and the pyflakes rules, such
  as undefined names and unused imports;
- mypy on the Python except the tests, with the settings in [`mypy.ini`](../mypy.ini), which aren't strict: wrong
  arguments, attributes that don't exist and values of the wrong type
  ([AgDR-0030](agdr/AgDR-0030-mypy-not-strict-without-the-apps-packages.md));
- `node --check` on every JavaScript file;
- shellcheck on the shell scripts;
- actionlint on the workflows, which also runs shellcheck on their bash steps;
- the links between the docs ([`tests/test_docs_links.py`](../tests/test_docs_links.py)) and the rules for
  public text ([`tests/test_public_text.py`](../tests/test_public_text.py)).

The Desktop build runs for a pull request that changes `desktop/`, a requirement file or a lock, how the app starts
(`app/__main__.py`, `app/desktop.py`, `app.sh`, `app.cmd`), what the clicks on the tray go through (`app/background.py`,
`app/startup.py`, `app/tray_windows.py`, `tests/test_windows_clicks.py`), a workflow, or a script the build runs. It
builds and checks, and never publishes then. Other changes wait for the nightly build.

A new push to a pull request cancels the runs it replaces. On main every commit keeps its own Tests run, since
the nightly preview and the Release workflow look for a passed run of the commit itself. The test jobs keep pip's
downloads in a cache between runs. The Desktop build doesn't: it publishes, and a cache written by an earlier run
could be restored into a release (CodeQL calls this cache poisoning), so each build downloads its packages afresh.
The browser tests drive the runner's own Chrome, so there is no Playwright browser to download or cache.

The tests of the Linux tray (`tests/test_tray_linux.py`) start a `dbus-daemon` of their own for each test, with no
display, and speak to stand-ins for the tray and the notification service on it. They need the runner's
`dbus-daemon` and jeepney, which is in the lock for Linux only. Without either they skip, unless
`SEDJEM_DBUS_REQUIRED=1` is set, which makes them fail; the Tests workflow and the Desktop build set it on Linux and
not on Windows, where neither exists. The tests of the Windows icon (`tests/test_tray_windows.py`) run where
pythonnet loads, so on the Windows runner, with the lock's pythonnet. The Desktop build's installer test also
covers `Sedjem.exe --quit` and the start-up entry after the uninstaller
([the desktop app](10-desktop.md#releases-and-nightly-previews)).

### Clicks on the tray

After the build, the job `clicks` installs the new installer on two of GitHub's machines and uses Sedjem with a real
mouse, as a person does (`tests/test_windows_clicks.py`,
[AgDR-0036](agdr/AgDR-0036-clicks-on-the-tray-on-githubs-windows-11.md)). `windows-11-arm` is Windows 11 on an ARM
processor, which emulates Sedjem's x64 build. `windows-latest` is Windows Server on x64, with Windows 11's taskbar.
With another program in front, it closes Sedjem's window and opens it again from the first notice, the icon, the
menu and the notification of a transcription. It also cancels *Quit* while a transcription runs, starts Sedjem with
its start-up entry, and quits it.

A version is published only when both passed. The run keeps pictures of the screen for 7 days, in the artifacts
`tray-windows-11-arm` and `tray-windows-latest`, so how the tray looks there can be checked too. When the job fails,
look at them first: a new version of GitHub's machine can put something over the desktop that the test doesn't know.
Everywhere else the test is skipped, since it ends programs, changes settings and moves the mouse.

GitHub has no Windows 10 machine, and Windows 10 behaves differently in places: a window that opened behind the program
in use after a click on a notification did so only there. A change of what a click does still needs a try on Windows 10.

## Before main

main is protected ([ADR 16](adr/0016-branch-protection-with-seven-checks-and-a-linear-history.md), with `code-scan`
as the eighth check since [AgDR-0034](agdr/AgDR-0034-code-scan-with-no-findings-allowed.md)): it can't be
force-pushed or deleted, and a pull request can merge only when the checks `checks`, `test (ubuntu-24.04)`,
`test (windows-latest)`, `windows-source`, `dependency-review`, `codeql-ratchet`, `code-scan` and `footprints`
have passed and its branch is up to date with main. `checks` must be among them: when it fails, the jobs that need it
are skipped, and GitHub counts a skipped check as passed. The same is why `codeql-ratchet` runs also when a CodeQL
analysis failed, and then fails. A pull request is merged by squashing, so that history stays linear, and its
branch is deleted after the merge. Administrators aren't bound by the protection, so the maintainer may push a
small fix straight to main; larger changes, and every change made by an agent, go through a pull request, and the
Tests workflow runs on main again after the merge.

Commit titles start with the area they change, such as "Updates: ..." or "Website: ...". The release notes are
drafted from them.

## Reading a failed run

The checks of a pull request list each job. A job's page shows its log, and the run's summary page shows what
each job wrote there:

- Tests: a table of the tests that passed, failed, stopped with an error or were skipped, each failure with the
  end of its traceback, the slowest tests and, on Linux, the coverage by file. The summary comes from
  [`.github/scripts/run_tests.py`](../.github/scripts/run_tests.py).
- ruff and actionlint mark the lines they object to, so their findings also show in the pull request's *Files
  changed* tab.
- `code-scan` names the rule, the file and the line in its log, for each of its tools
  ([what to do then](#the-code-scan)).
- A browser test that failed leaves its Playwright trace and a screenshot of its page in the artifact
  `ui-failures-<system>` at the bottom of the run's page (kept for 14 days). `playwright show-trace <test>.zip`
  opens the trace, and so does [trace.playwright.dev](https://trace.playwright.dev), which reads the file in the
  browser without uploading it. The trace has every step of the test with the page before and after it, its
  console and its network requests.
- The Desktop build prints the self-tests' reports, the sizes and the list of the projects in the build at the end
  of each build job, and keeps the Windows installer for 7 days, also when a later check of it failed, so that it
  can be tried by hand.
- Repository stats fails on purpose when it can't read the clones, views and referrers, after it has recorded the
  downloads, stars and forks. GitHub keeps the traffic for 14 days only, so set the `STATS_TOKEN` secret again
  within that time: a fine-grained token for this repository with "Administration: Read-only" permission.

No test is retried automatically, since a retry would hide a test that fails now and then. When a failed job
passes after *Re-run failed jobs*, that test goes into an issue as a flaky test, with a link to the failed run.
The Latest update channel and the nightly preview skip any commit whose tests failed, so a red main holds them
back until the next commit passes.

The same checks run locally:

```sh
python .github/scripts/locks.py check                 # the locks
ruff check .                                          # pip install -r requirements-dev.txt
mypy                                                  # the same findings on every system
.venv/bin/python .github/scripts/run_tests.py --coverage
.venv/bin/python -m unittest tests.test_public_text -v
```

## Coverage

coverage.py measures which lines of Sedjem the tests run, in the Linux test job, and the summary shows the share
by file. It is measured and not enforced: no number fails a run. Code that runs only on Windows, in another
process (the model worker, the MCP server started by an assistant) or in the desktop build counts as not run.

## Cutting a release

1. Draft the notes: `python3 .github/scripts/release.py notes 0.3.2` writes `.github/release-notes/v0.3.2.md`
   from the titles of the commits since the previous release, grouped by their area, between the download
   section and the licence. Edit it: a first paragraph on what the release brings, the changes that matter to
   users, and the known limits.
2. Set the version in `app/__init__.py` and `desktop/installer.iss`, commit the three files as "Sedjem 0.3.2:
   the version, and the release notes", and bring the commit to main. Wait for its Tests run on main to pass.
3. Run the Release workflow: *Actions → Release → Run workflow* with the version, or
   `gh workflow run release.yml -f version=0.3.2`. It releases main's newest commit, or the commit given.

The Release workflow ([`.github/scripts/release.py`](../.github/scripts/release.py) makes its decisions):

- checks that the version is X.Y.Z, matches `app/__init__.py` at the commit, is newer than every release and has
  no release yet, that the commit is on main and that its Tests run passed on both systems. Its summary shows the
  notes as they will be published;
- tags the commit `v0.3.2`;
- calls the Desktop build workflow with the version and the commit, since a tag made with a workflow's token
  starts no other workflow. That builds and tests all three systems, installs the Windows build over itself and over
  the newest release, both the way *Update now* does, and publishes the release with its files, its notes and a
  link to the privacy policy. Without a notes file, the draft is published as it is. Publishing also opens the
  release's post in the Discussions' Announcements, where users follow new versions (a preview opens none), so
  that category must keep its name. The release then goes to winget;
- once the build has ended, also when winget failed, starts the Pages workflow on main if the release is
  published, so that the website offers its downloads. A release published with a workflow's token starts no
  other workflow, and Pages follows the Desktop build only when that runs alone, for a pushed tag.

Publishing a stable release uses the GitHub environment `release`, which has the maintainer as its required
reviewer ([ADR 16](adr/0016-branch-protection-with-seven-checks-and-a-linear-history.md)). Running the workflow
starts the release, and the run waits at the Desktop build's release job until the maintainer approves it; the notes
can be read in the summary meanwhile, and *Review deployments* lets it go on. A nightly preview doesn't use the
environment, so it needs no approval. A tag pushed by hand
(`git push origin v0.3.2`) still publishes through the Desktop build, with the same approval, but without the
Release workflow's checks.

## Undoing a release

Before it is published (a build failed, or the approval was refused), the tag stays. Fix the problem on main and
run the Release workflow again with the same version: from the same commit it goes on from the tag. To release
another commit, delete the tag first, with `git push origin --delete v0.3.2`.

Once published, the release is what every copy of Sedjem is offered when it checks for updates. Publish a fixed
0.3.3 as soon as possible rather than replacing 0.3.2, since copies that installed 0.3.2 wouldn't be offered a new
build with the same number. Meanwhile, `gh release delete v0.3.2 --cleanup-tag` takes it back, and the release
before it becomes the newest again; a copy that already has 0.3.2 keeps it until the next version. Its post in
Announcements stays, so delete it or say there that the release was taken back. Close the pull request to
microsoft/winget-pkgs if it is still open; once it is merged, the next version's replaces it.

## Security

- A new release waits 7 days before Dependabot proposes it, so that a bad one can be found and taken back first.
  Its security updates don't wait.
- Dependabot opens a pull request a week for the actions and one for the minor and patch releases of the Python
  packages; a new major version comes alone. Each goes through the Tests workflow like any other change. The speech
  engines and the audio libraries they read with (faster-whisper, CTranslate2, PyAV, sherpa-onnx, transcribe-cpp,
  soundfile, ONNX Runtime) come in a pull request of their own, any kind of release: the tests use stand-ins for the
  models, so a passing run says nothing about the transcripts, and that pull request is merged only after the
  models have run on real recordings with the new versions. It
  leaves a range such as `av>=18.1.1,<19` alone while new releases fit it, and never proposes PyAV 19, which
  faster-whisper 1.2.1 can't use. Its pull requests change the requirement files, not the locks, so their quick
  checks fail until the locks are made again on their branch ([Locks](#locks)).
- pip-audit looks up every package of every lock, those that only Windows installs too, in the Python Packaging
  Advisory Database and OSV, also once a week, since a vulnerability can be published for a version already in
  use.
- The dependency review fails a pull request that adds a dependency with a known vulnerability of high severity
  or more.
- CodeQL's security queries run on the Python, the JavaScript and the workflows, with the results in the
  repository's Security tab. This is CodeQL's advanced setup, so its default setup in the settings stays off. A
  pull request fails the check `codeql-ratchet` only on findings that main doesn't have ([the
  ratchet](#the-codeql-ratchet)).
- The job `code-scan` runs Bandit on the Python, zizmor on the workflows and Opengrep on what the app does with the
  text of a request or an assistant, and fails on any finding ([the code scan](#the-code-scan)).
- The OpenSSF Scorecard runs every week and when the branch protection rules change, and shows what it finds in
  the Security tab. It scores the repository's own practices, such as pinned actions, token permissions, branch
  protection and dependency updates, and publishes the result to scorecard.dev
  ([AgDR-0016](agdr/AgDR-0016-weekly-openssf-scorecard.md)).
- The check `footprints` fails a pull request whose commits, title or description carry AI-tool attribution. Using
  AI tools is fine; attributing them in the history is not. [`.github/scripts/check_footprints.py`](../.github/scripts/check_footprints.py)
  holds the patterns, and only it and its test may name them.
- Nothing the workflows install or run can change without a commit that changes it
  ([ADR 14](adr/0014-everything-the-builds-install-is-pinned-by-hash.md)). Every action is pinned to a commit,
  with its version in a comment, and Dependabot updates both. Every Python package comes from a lock with the
  SHA-256 of its files ([Locks](#locks)). A program a run downloads is checked against its SHA-256 before it
  runs: actionlint, Opengrep, wingetcreate, Inno Setup 6.7.1 when the runner has no Inno Setup of its own, and the
  newest release's installer, which the update test installs, against that release's `SHA256SUMS.txt` as *Update now*
  does. The scripts the nightly preview and the stats fetch are this repository's own, at the run's commit.
  [`tests/test_pipeline.py`](../tests/test_pipeline.py) checks each of these, and that no other installer runs.
- Each workflow starts with no permissions, and each job gets only what it needs: the write permissions are in the
  jobs that use them, and [`tests/test_pipeline.py`](../tests/test_pipeline.py) lists every one. The one exception
  is the nightly preview's build, which grants `discussions: write` that it never uses: a called workflow gets no
  more than its caller grants, and the Desktop build's release job asks for it for a stable release's post.
  Checkouts don't keep the token.
- Pull requests from forks run with `pull_request`, which gives them a read-only token and no secrets. No
  workflow uses `pull_request_target`. The two secrets are used in one place each: `WINGET_TOKEN` in the winget
  job of a release, and `STATS_TOKEN` in the stats workflow.
- GitHub's own secret scanning and push protection, free for public repositories, look for leaked keys. A
  separate scanner such as gitleaks would add generic patterns, which here would mostly find the tests' stand-in
  keys and the public key of the usage counts, so there is none.

### The CodeQL ratchet

CodeQL finds 23 things in the code as it is, so requiring it as it is would block every pull request
([AgDR-0015](agdr/AgDR-0015-codeql-ratchet-on-a-baseline-branch.md)). The ratchet lets a pull request through
unless it adds a finding:

- Each analysis writes its findings (SARIF) and hands them on as an artifact kept for a day. A finding's
  fingerprint is its rule and the hash CodeQL puts on it, which comes from the code around it, so it survives lines
  added above it. Two findings with the same fingerprint count twice.
- On a pull request, the job `codeql-ratchet` compares the fingerprints with `baseline.json` on the
  `security-baseline` branch ([`.github/scripts/codeql_ratchet.py`](../.github/scripts/codeql_ratchet.py)). A
  finding that the branch has fewer times than the scan is new: the job names it in the checks and fails. It runs
  also when an analysis failed, and then fails, since a skipped job counts as passed.
- After each push to main, each Monday and each run by hand on main, the job `update-baseline` writes the findings
  of that commit as the new baseline. A write from an older commit never replaces the baseline of a newer one. The
  job writes the branch through the API with its own token, never with git, as `stats.yml` does for its branch.
  A fixed finding leaves the baseline at the next write, so main can only get cleaner.
- `codeql-baseline-guard.yml` runs on every push to the branch. The CodeQL workflow's own token starts no
  workflow, so each run is someone else's push: it adds a commit that restores the files, and opens or updates an
  issue. GitHub reads a push's workflows from the pushed commit, so each baseline commit is built on main's files
  plus `baseline.json`; a push that removes the guard file from the branch is not guarded. A ruleset on
  `security-baseline`, with no bypass actor, blocks deleting the branch and pushing to it with force; the CodeQL
  workflow and the guard only add commits on top, so it never blocks them. A ruleset that would also stop other
  pushes needs GitHub Actions as a bypass actor, which GitHub accepts only in a repository that an organisation
  owns, so the guard is what puts such pushes back. If the branch went missing all the same, the next push to main,
  the weekly run or a run by hand on main writes it again, and until then the ratchet fails every pull request.
- While the `security-baseline` branch doesn't exist, which is true until the first push to main after this
  was added, `codeql-ratchet` passes with a notice and compares nothing. Once that first baseline is written, the
  maintainer sets the repository variable `CODEQL_RATCHET_ARMED` to `true`, and a missing branch fails the check
  from then on. A branch without `baseline.json` always fails it, since only the CodeQL workflow writes the branch.

The findings stay in the Security tab: the ratchet decides only whether a pull request passes. To see main's, read
`baseline.json` on the branch or filter the alerts by `branch:main`.

### The code scan

The job `code-scan` of the Security workflow looks for security mistakes in Sedjem's own code
([AgDR-0034](agdr/AgDR-0034-code-scan-with-no-findings-allowed.md)). Its tools are pinned, so what they find
changes only with a commit:

| Tool | Reads | Looks for | Settings |
|---|---|---|---|
| Bandit | the Python except the tests | a shell started with text from elsewhere, unpacking without a check, weak hashes, parsers that are open to attack, and more | [`bandit.yaml`](../bandit.yaml) |
| zizmor | the workflows and `dependabot.yml` | a pull request's text pasted into a script, actions that aren't pinned, a checkout that keeps its token | [`zizmor.yml`](../.github/zizmor.yml) |
| Opengrep | the app's Python | the text of a request or an assistant that reaches a file's path without a check, also through other functions and files | [`opengrep.yml`](../.github/opengrep.yml), with a rule of our own |

main has no findings, so the check needs no list of known ones, and a new one always fails. When it fails, correct
the code. When the code is right as it is, accept the finding where it is, with the rule and the reason:

```
h = hashlib.sha1(name)  # nosec B324  # a short name
shell: cmd # zizmor: ignore[misfeature] this step tests the Windows command line
if not path.is_file():  # nosem: request-path  # the user chose this file
```

The mark moves with its line, and a review sees it next to the code.
[`tests/test_pipeline.py`](../tests/test_pipeline.py) refuses a mark without its rule or its reason, and a rule
turned off in the settings. The tools don't report a mark that is no longer needed, so take it out with the code it
was for.

A file that a tool can't read fails the check too. Bandit only lists such a file under *Files skipped*, so its command
asks for a report without one. The `-x ''` in that command is for a git worktree, where Bandit would leave out
`.github/scripts` without a word. zizmor names the file and shows no findings until it is corrected. Opengrep can
read past a mistake in a Python file's syntax, and the Bandit step fails on that file.

Opengrep's rule follows what a request brings to the three servers (`app/server.py`, `app/remote.py` and
`app/mcp_http.py`), and what an assistant sends to `app/mcp.py`. It trusts three of the app's own checks, such as
`Store.dir`, which refuses an id that isn't a transcription's. A new check of this kind goes into the rule, once
somebody has read that it really refuses. Opengrep runs on Linux with the program from [its
releases](https://github.com/opengrep/opengrep/releases), at the version and SHA-256 in `security.yml`. It reads
only the files that git knows, so `git add` a new one first.

What the scan doesn't see:

- A line with `nosem` hides every value that reaches it, also one that a later change sends there. So a new caller of
  code with a mark needs a look in the review, and a shared helper such as `read_json` gets no mark.
- A request's text is lost from sight when a handler keeps it in an attribute of the app and another one reads it, and
  when it is handed to a new thread. An assistant's is lost when a tool hands it to a method of `lib`, since the scan
  doesn't know that `lib` is a `Library`.
- The text is followed only to a file's path. It isn't followed into a program's arguments or an answer's headers, nor
  through a file that the app saved first. A new check in the rule is trusted, not proven.
- None of the three reads the JavaScript. A name put into the page without `esc()` has to be seen in the review. If
  one gets through, the page's own policy stops any script in it
  ([AgDR-0028](agdr/AgDR-0028-a-strict-policy-and-eval-in-the-native-window-only.md)).
- zizmor runs offline, so it doesn't look up whether an action has a known vulnerability, or whether its commit
  belongs to the version beside it. The dependency review does the first for a pull request.

A new version is set by hand: Bandit and zizmor in `.github/locks/tools.in` ([Locks](#locks)), Opengrep in
`security.yml` with its SHA-256. New rules can come with it, so its findings are looked at in the same pull request.

### Locks

The requirement files name the packages Sedjem needs, at the versions it wants. The locks in
[`.github/locks/`](../.github/locks/) add every package those need in turn, each pinned to a version and to the
SHA-256 of each of its files, for Linux, Windows and macOS (Apple silicon) on Python 3.12, the workflows' Python.
[`.github/scripts/locks.py`](../.github/scripts/locks.py) makes them with uv, in one resolution for all systems
(`uv pip compile --universal --generate-hashes`), then resolves them again for each system and adds what one needs
that the first resolution missed: sherpa-onnx's wheels need sherpa-onnx-core, which its source archive doesn't name
([AgDR-0012](agdr/AgDR-0012-locks-from-uv-universal-checked-per-system.md)). The workflows install only from the
locks, with `pip install --require-hashes`, which refuses any file whose hash isn't in the lock:

| Lock | Made from | Installed by |
|---|---|---|
| `ci.txt` | `requirements.txt`, `requirements-desktop.txt`, `requirements-dev.txt` and `av.in` | the test jobs, and the Desktop build for its tests |
| `source.txt` | `requirements.txt` and `requirements-desktop.txt`, at `ci.txt`'s versions | the Desktop build for the app, which bundles what it installs, and the setup from source on Windows (`windows-source`), with pip and with uv |
| `setuptools.txt` | setuptools, at `ci.txt`'s version | the jobs that install `ci.txt` or `source.txt`, first |
| `tools.txt` | ruff and mypy at `requirements-dev.txt`'s versions, uv, pip-audit, Bandit and zizmor at those in `tools.in` | the quick checks, the Security workflow, and `windows-source` for uv |
| `clicks.txt` | comtypes, at the version in `clicks.in` | the Desktop build's [clicks on the tray](#clicks-on-the-tray) |

The Desktop build makes the app with the first three, in two environments, each with `setuptools.txt` first. It runs the tests in
the one with `ci.txt`, and then builds the app in the one with `source.txt`, so that the test tools' packages can't
get into the app ([AgDR-0032](agdr/AgDR-0032-the-app-built-in-an-environment-of-its-own.md)). Both have the same
versions, so the app is built from what was tested. `desktop/build.py` stops when a package that is in `ci.txt` alone
is in the build.
PyAV is the one package that doesn't come from PyPI there: `av.in` has the addresses of our own wheels, one for Linux and
one for Windows, whose FFmpeg has no GPL parts ([FFmpeg in PyAV](10-desktop.md#ffmpeg-in-pyav)). The locks have the
SHA-256 of both. pip-audit gets their version without the `+lgpl1` at its end, the version that the advisories know.
One step makes both environments. Its first lines must stay as they are, since the CodeQL ratchet knows a finding by
them.

pywebview needs proxy-tools, which comes only as source code, so installing it builds it. For an isolated build pip
would fetch the newest setuptools without checking a hash, so setuptools comes first, from its lock, and pip builds
with it (`--no-build-isolation`); uv checks the build's setuptools against the same lock
(`--require-build-hashes`). The runner's pip is never upgraded. Where `tools.txt` is installed, pip comes with
pip-audit's dependencies, pinned by hash like the rest.

To change a requirement, edit its file, make the locks again, and commit both. A package keeps the version it has
in a lock while the requirements allow it, so the locks change only where the requirement files did:

```sh
python -m pip install --require-hashes -r .github/locks/tools.txt   # uv at the locks' version, once
python .github/scripts/locks.py                                     # the locks, made again
python .github/scripts/locks.py --upgrade-package urllib3           # one package to its newest version allowed
python .github/scripts/locks.py --upgrade                           # every package
```

A new version of a package that `desktop/licences/bundled.toml` has a version for also fails `tests/test_notices.py`,
until its libraries and licences have been looked at again
([how](10-desktop.md#a-new-version-of-a-package)).

The last line of each lock's header holds the SHA-256 of what it was made from and of the lock itself. The quick
checks compare it (`python .github/scripts/locks.py check`), so a requirement changed without its locks, or a lock
changed by hand, fails within a minute, with the command to run.

Dependabot proposes the requirement files' updates as before, but can't make the locks: it makes such locks only
from `.in` files that hold the pins, and Sedjem's pins are in the requirement files that setups from source and
*Update now* install ([AgDR-0013](agdr/AgDR-0013-locks-kept-current-by-a-check-not-dependabot.md)). On each of its
pull requests for the Python packages, run `python .github/scripts/locks.py` on its branch and push the locks, which
starts the checks again. `@dependabot recreate` drops that commit, and the locks have to be made again. Packages
that only a lock names, the dependencies' dependencies, get no pull request from Dependabot. pip-audit says when one
has a known vulnerability, and `--upgrade-package` moves it.

Setups from source and *Update now* still install the requirement files
([AgDR-0014](agdr/AgDR-0014-source-setups-keep-the-requirement-files.md)), so a setup from source gets the newest
versions of the dependencies' dependencies, as before. A setup from source on Windows gets the versions of the
checks instead with `.venv\Scripts\pip install --require-hashes -r .github/locks/setuptools.txt`, then
`.venv\Scripts\pip install --require-hashes --no-build-isolation -r .github/locks/source.txt`. Its PyAV is then the one
without x264 and x265.

What the repository doesn't pin is the runner's own software: Python with its pip, Node.js, Chrome, shellcheck, gh,
and Inno Setup when the image has it, which GitHub updates with the image. The speech models that the Desktop
build's real model test downloads are data that Sedjem reads, as on any computer.

## Public text

The repository is public. [`tests/test_public_text.py`](../tests/test_public_text.py) checks every file in git:

- no names of the private meetings or of the tools they came from. The test holds them as SHA-256 hashes, so
  that it doesn't name them either;
- no paths into someone's home folder; examples use a made-up user, such as `/home/you`;
- docs without bold or em dashes, in every Markdown file but the [research](research/) material, and in the
  issue forms.

## Signing

The Windows installer isn't signed, so a browser download of it shows SmartScreen's warning about an unknown
publisher ([desktop app](10-desktop.md#not-done-yet)). SignPath Foundation, which signs for open-source projects
at no cost, accepts only projects without commercial dual-licensing, and Sedjem offers commercial licences
besides the AGPL. A paid certificate isn't bought for now, so the pipeline has no signing step. Once there is
one, signing goes into the Desktop build before the installer is uploaded, so that the update tests run on the
signed file.

## Open choices

These were decided for now, and can change:

- Pull requests: required for agents and larger changes; the maintainer may push small fixes to main.
- The linter: ruff with the error rules only, the existing code fixed in one go. More rules can follow the same
  way, one set at a time.
- The type checker: mypy, not strict. It doesn't report a value that may be None, and doesn't check the calls into
  other packages. Either can be switched on later.
- Approval: the maintainer approves each stable release in the `release` environment. The review is by one
  person, who may also approve their own run; a second reviewer would need a second maintainer.
- Signing: none for now, as above.
- Provenance: the release files have no build provenance yet. GitHub's attest-build-provenance action would let
  anyone check that a download came from the Desktop build workflow (`gh attestation verify`); it can only be
  tried with a real release, so it comes in a change of its own.
