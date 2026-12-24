---
id: AgDR-0034
timestamp: 2026-12-24T08:00:00Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# A code scan with Bandit, zizmor and Opengrep, and no findings allowed

> In the context of code that one security scanner reads so far, facing tools that report many things that are right as they are, I decided to run Bandit, zizmor and Opengrep in a job of their own with no findings allowed on main to achieve a second look with other rules at every change, accepting 51 marks in the code, that a mark also hides a later value that reaches its line, and that none of the three reads the JavaScript.

## Context

- Bandit reads Python, zizmor reads workflows and ESLint reads JavaScript. All three match patterns.
- The server opens files whose paths come from requests. A pattern can't tell a checked path from an unchecked one.
  Opengrep can follow a value from a request to a path, through functions and files, with a rule that names both ends.
- Every program the workflows run is pinned by hash ([ADR
  14](../adr/0014-everything-the-builds-install-is-pinned-by-hash.md)). So these tools find something new only when
  a commit changes something. That isn't true of CodeQL, whose queries grow by themselves
  ([AgDR-0015](AgDR-0015-codeql-ratchet-on-a-baseline-branch.md)).
- The page's policy ([AgDR-0028](AgDR-0028-a-strict-policy-and-eval-in-the-native-window-only.md)) stops a script
  that got into the page as text, and in a browser it stops `eval` too. `tests/test_ui_policy.py` puts such scripts
  into the page and sees them stopped. `tests/test_session.py` checks the policy that the server sends.
- The tools' findings on the code as it was were read through:

| Tool | With its own settings | What they are |
|---|---|---|
| Bandit 1.9.4 | 244, of them 148 in the tests | One small mistake: two invisible characters written as themselves in `app/youtube.py`. The rest is right as it is |
| zizmor 1.33.1, offline | 6 | Two say that Dependabot should wait longer before it proposes a new release. The rest is right as it is |
| Opengrep 2.2.0 with a rule of our own | 24 | None is a problem. 20 are files and folders that the user chooses or allows, and 4 are in the app's own folders |
| ESLint 10.17.0 with eslint-plugin-no-unsanitized 4.1.5 | 48, or 46 with `esc()` known as safe | None is a problem. Each is a place that puts HTML into the page |
| ESLint 10.17.0 with eslint-plugin-security 4.2.1 | 114 | None is a problem. 106 are a value read from an object by a name in a variable |

## Options Considered

How a finding that is right as it is gets accepted:

| Option | Pros | Cons |
|--------|------|------|
| No findings on main, with a mark and a reason at each accepted place | Nothing to keep beside the code; the mark moves with its line; the review sees it where it counts; works the same in every tool | 51 marks at the start; a change inside an accepted line isn't looked at again |
| A committed file with the known findings | No marks in the code | Bandit goes by the rule and the file and doesn't count, so a second finding like a known one goes unnoticed. zizmor goes by line and column, so a line added above brings a finding back. No reasons |
| A baseline branch, as for CodeQL | Copes with rules that change by themselves | These rules don't. It needs a script, a job that may write, a guard and a ruleset |

What follows a request's text to a file's path:

| Option | Pros | Cons |
|--------|------|------|
| Opengrep on the whole app, with marks | One scan, and the reason stays beside the code | 24 marks. A new value that reaches a marked line isn't reported |
| Opengrep with `--baseline-commit`, which reports only what a branch adds | No marks | It reports only places in files that the branch changes. In a test, a new handler that gave a request's text to a helper in another file passed without a word |
| Two scans of the whole app, before and after, and a script that compares them | No marks, and it sees that case | A script to look after, and no reason is written down for what is there |
| Nothing | Nothing to look after | Bandit doesn't see this kind of mistake |

What reads the JavaScript:

| Option | Pros | Cons |
|--------|------|------|
| Nothing in this job | No npm packages and no marks in the app's files | This job doesn't see a new place that shows text as HTML |
| ESLint with no-unsanitized, by Mozilla, and its own rules on `eval` | Reports each place that puts text into the page as HTML, and knows `esc()` | 78 npm packages for 6 rules, and 46 marks. It doesn't look inside the functions that build the HTML, so it misses the likelier mistake, a forgotten `esc()` |
| ESLint with eslint-plugin-security | Many rules | Made for Node.js: 114 findings here and no problem among them |
| ESLint with a rule of our own for every value put into HTML | Would find a forgotten `esc()` | 452 values to look at, still 251 with 64 helper functions listed as safe, and a rule to look after |

## Decision

Chosen: the job `code-scan` in the Security workflow, with Bandit, zizmor and Opengrep, no findings on main and a mark
at each accepted place, because it is the smallest way in which none of their findings comes in unnoticed.

- A mark names its rule and gives a reason. `tests/test_pipeline.py` checks that, and which rules are off.
- A file that a tool can't read fails the job. zizmor and Opengrep have an option for that. Bandit has none and exits
  with 0, so its command looks into the report for skipped files. Opengrep's option misses some broken files, but they
  are the app's Python, and Bandit reads all of it.
- Bandit's command has `-x ''`. By itself Bandit leaves out every path with `.git` in it, unless `.git` is a folder.
  In a git worktree it is a file, so there `.github/scripts` would go unread without a word.
- Opengrep's rule is our own, in `.github/opengrep.yml`. It follows a request's address, headers and body, what the
  handlers get from the address, and what an assistant sends to the app's tools. The parts of an address that can't
  hold a dot or a slash are left out, and a test compares that with the server's table of addresses.
- The rule trusts three checks, each read first: `Store.dir` refuses an id that isn't a transcription's, the name of
  a version's file takes only a number, and `download_items` knows only the app's own downloads. Without them 37
  more places would need a mark, and some are in helpers that all the app uses, where a mark would hide too much.
- Working out a path isn't reported, only using it. So one use is one finding.
- Opengrep is one program, so it is pinned by its version and SHA-256 in the workflow and downloaded in each run,
  without a cache.
- ESLint is left out. In a test, taking `esc()` out of a function that builds HTML wasn't found. The page's policy
  already stops what such a mistake could run, so 78 packages and 46 marks give too little.
- What the tools found was corrected. The invisible characters are written as escapes, in `app/youtube.py` and in
  `tests/test_youtube.py` and `tests/test_remote.py`. Dependabot waits 7 days before it proposes a new release,
  where it waited its default of 3. GitHub's documentation says that this waiting doesn't apply to security updates,
  and that it works for pip and for actions.
- Bandit doesn't read the tests. Its other findings there are stand-ins, such as made-up keys and local servers.
- These rules are off:

| Rule | Findings outside the tests | Reason |
|---|---|---|
| Bandit B110, an `except` that only passes | 15 | Each is on purpose, with its reason beside it |
| Bandit B404, B603, B606, B607: programs started without a shell | 54 | Every start of a program is reported, the safe way too. Those with a shell have rules of their own, which stay on |
| Bandit B406, the import of `xml.sax` | 2 | Only its escape functions are used. Its parsers have a rule of their own, which stays on |
| zizmor `self-repository` | 2 | Asks for another way to write the path of the repository's own workflows |

- zizmor runs offline. Its other rules ask GitHub, so they need a token, and their answers change without a commit.
- The results aren't sent to the Security tab. That needs `security-events: write`, and the tab would stay empty,
  since main has no findings. Dismissing a finding there would also be a second way to accept one, away from the
  code.

## Consequences

- A pull request that adds a finding fails `code-scan`. The log names the rule, the file and the line. The scans
  take 5 to 10 s on a laptop, and installing the tools takes longer than that.
- `code-scan` becomes the eighth check that main requires, once it has passed there. That is a setting of the
  repository ([the pipeline](../14-pipeline.md#before-main)).
- 25 marks are for Bandit, 24 for Opengrep and 2 for zizmor.
- A name put into the page without `esc()` isn't found by this scan. It can still change what the page shows, though
  not run a script. Building the pages' HTML with a function that escapes every value by itself would close that.
- A new value that reaches a line with a mark isn't reported. A reviewer of a new caller has to look at the marks
  below it. The shared helpers that read and write files have no mark. `probe_seconds` in `app/jobs.py`,
  which reads a recording's length for two callers, has one.
- The text of a request or an assistant is followed only to file paths, not into a program's arguments, through a
  file that was saved, through an attribute of the app or into a new thread. An assistant's isn't followed from a
  tool into a method of `lib` either, since the scan doesn't know that `lib` is a `Library`.
- The tools don't report a mark that is no longer needed.
- A new release reaches Sedjem some days later than before. A security update doesn't.
- A new version of a tool is set by hand, with its new findings looked at in the same pull request.

## Artifacts

- `.github/workflows/security.yml`, `bandit.yaml`, `.github/zizmor.yml`, `.github/opengrep.yml`,
  `.github/locks/tools.in`, `.github/dependabot.yml`.
- Tests: `tests/test_pipeline.py`.
- [The pipeline](../14-pipeline.md#the-code-scan) says what to do when the check fails.
