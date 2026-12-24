# Agent decision records

This folder holds agent decision records (AgDRs): decisions an AI coding agent made while building Sedjem, when it
picked between real options. Each says what the situation was, which options there were with their pros and cons,
which one was chosen and why, and what follows from it. Decisions the maintainer made are architecture decision
records, in [docs/adr](../adr/README.md); [ADR 1](../adr/0001-record-decisions-as-adrs-and-agdrs.md) says which kind
goes where.

## The format

The records follow the Agent Decision Record specification by me2resh,
[github.com/me2resh/agent-decision-record](https://github.com/me2resh/agent-decision-record) (its `SPEC.md` and
`agdr-template.md`), which is licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Sedjem uses it with one change: its docs don't use bold,
so the Y-statement is one plain blockquote line and the decision reads "Chosen: X, because ..." without emphasis.

In short:

- A file is named `AgDR-NNNN-slug.md`, numbered in order, with a lowercase, hyphenated slug of at most 50
  characters.
- The frontmatter has `id` (the file's `AgDR-NNNN`), `timestamp` (ISO 8601 with the time and its zone, here UTC),
  `agent` (the tool, such as `claude-code`), `model` (the model in use), `trigger` (`user-prompt`, `hook`,
  `automation` or `self-initiated`) and `status` (`proposed`, `executed`, `superseded` or `deprecated`), and
  `supersedes` when a record replaces an earlier one.
- The first line after the title is the Y-statement: "In the context of ..., facing ..., I decided ... to achieve
  ..., accepting ...", every part of it specific.
- Options Considered is a table of at least two real options with their pros and cons, and Decision starts
  "Chosen:" with the reason after "because". Context, Consequences and Artifacts follow when they have something to
  say.

## When an agent writes one

An agent working on Sedjem writes an AgDR, in the same pull request as the change, when it picks between real
options: a library to add, a pattern, an architecture, a convention, or a tool or check to leave out. It doesn't
write one for trivial choices, such as names or formatting, for following a convention the project already has, or
for a bug fix with one obvious solution. A record isn't edited once it is executed: a later decision that replaces
it gets a new record with `supersedes`, and the old one's status becomes `superseded`.

The records below were written on 30 October 2026, after the decisions, from the commits, pull requests and docs
they cite; each timestamp is that of the commit that carried the decision out, in UTC. Records 2 to 5 come from
[PR #34](https://github.com/MohammedEl-sayedAhmed/sedjem/pull/34) and record 6 from
[PR #30](https://github.com/MohammedEl-sayedAhmed/sedjem/pull/30); PR #30 merged the same day. Records 7 to 11 come
from [PR #39](https://github.com/MohammedEl-sayedAhmed/sedjem/pull/39), running jobs on another computer. Records
12 to 14 were written with the change they record, which pins everything the pipeline installs by hash
([ADR 14](../adr/0014-everything-the-builds-install-is-pinned-by-hash.md)), each stamped with the time it was
decided. Records 15 and 16 were written with the CodeQL ratchet and the Scorecard workflow they record, record
17 with the Release workflow's job that starts the website's build, record 18 with the release days and the kept
counts of the downloads chart, record 19 with the secret between the server and its window, record 20 with the
choice to stream a YouTube video instead of downloading it, record 21 with Google Drive links, and record 22 with
assistants starting transcriptions.

## Index

| # | Title | Status | Summary |
|---|---|---|---|
| AgDR-0001 | [Update now restarts on a checkout already past the offer](AgDR-0001-update-now-restarts-on-a-checkout-past-the-offer.md) | executed | A checkout pulled by hand past the offered commit starts again on its own code, with the changed requirements installed, instead of failing as diverged. |
| AgDR-0002 | [Release notes drafted from commit titles into the notes file](AgDR-0002-release-notes-drafted-from-commit-titles.md) | executed | A draft grouped by each title's area goes into .github/release-notes/, is edited in a commit, and replaces GitHub's generated notes. |
| AgDR-0003 | [GitHub's secret scanning instead of gitleaks](AgDR-0003-github-secret-scanning-instead-of-gitleaks.md) | executed | GitHub's own scanning and push protection cover leaked keys; gitleaks would mostly flag the tests' stand-in keys. |
| AgDR-0004 | [No labeler, so no workflow runs on pull_request_target](AgDR-0004-no-labeler-and-no-pull-request-target.md) | executed | A fork's pull request never runs with the repository's secrets or a write token. |
| AgDR-0005 | [No pip cache in the workflow that publishes](AgDR-0005-no-pip-cache-in-the-publishing-workflow.md) | executed | After CodeQL's cache-poisoning alert, the Desktop build downloads its packages afresh; the test jobs keep their cache. |
| AgDR-0006 | [Small lines on the website's number cards, as monotone curves drawn at build time](AgDR-0006-monotone-sparklines-drawn-at-build-time.md) | executed | A monotone cubic through the days never overshoots a value, and build.py draws it as SVG, so the page needs no chart script. |
| AgDR-0007 | [Remote runs over HTTPS on a port of their own, to a typed address](AgDR-0007-remote-runs-over-stdlib-https-on-their-own-port.md) | executed | A standard-library HTTPS server on port 8766, polled by the sending computer, apart from the app's server on 127.0.0.1; the user types the other computer's address, and nothing announces it. |
| AgDR-0008 | [Pairing by a proof derived from a one-time code](AgDR-0008-pairing-by-a-proof-derived-from-a-one-time-code.md) | executed | Both sides prove they know an eight-character code under a PBKDF2 key salted with the certificate and a nonce, so pairing also authenticates the server, without a PAKE or a fingerprint to compare by eye. |
| AgDR-0009 | [A pinned certificate, and a token for each computer](AgDR-0009-pinned-certificate-and-a-token-for-each-computer.md) | executed | The certificate's fingerprint, pinned at pairing, is compared before anything is sent, and each computer has a revocable token kept hashed, instead of an authority or client certificates. |
| AgDR-0010 | [Serving off by default, private addresses only, with limits and quotas](AgDR-0010-serving-off-by-default-with-limits-and-quotas.md) | executed | The port opens only when turned on, refuses addresses outside private ranges before TLS, and caps connections, recordings and each computer's jobs and space; private isn't taken as trusted. |
| AgDR-0011 | [Jobs run for another computer kept apart from the library, and not resumed](AgDR-0011-served-jobs-kept-apart-and-not-resumed.md) | executed | A store of their own joined to the one job runner, so they share the local queue but never show in the library; deleted when collected or after a day, and marked interrupted after a restart. |
| AgDR-0012 | [Locks made by uv's universal resolution, checked for each system](AgDR-0012-locks-from-uv-universal-checked-per-system.md) | executed | One lock for each use, made on any computer, resolved again for Linux and Windows to add what the universal resolution missed, such as sherpa-onnx-core; proxy-tools built with a locked setuptools. |
| AgDR-0013 | [The locks kept current by a quick check and one command, not by Dependabot](AgDR-0013-locks-kept-current-by-a-check-not-dependabot.md) | executed | Dependabot makes hashed locks only from .in files, so it stays on the requirement files, and the quick checks fail with the command until the locks are made again. |
| AgDR-0014 | [Setups from source and Update now keep the requirement files](AgDR-0014-source-setups-keep-the-requirement-files.md) | executed | Copies that run from source and older versions that update stay as they are; the locks cover what is built and checked. |
| AgDR-0015 | [A CodeQL ratchet on a baseline branch that the workflow writes through the API](AgDR-0015-codeql-ratchet-on-a-baseline-branch.md) | executed | A pull request fails only on CodeQL findings that main lacks, compared with fingerprints on the `security-baseline` branch; it passes while the branch does not exist, so main's 23 open alerts do not block everything. |
| AgDR-0016 | [A weekly OpenSSF Scorecard run that reports to the Security tab](AgDR-0016-weekly-openssf-scorecard.md) | executed | An independent score of the pipeline's supply-chain practices, weekly and when the branch protection changes, published to scorecard.dev with the findings in the Security tab. |
| AgDR-0017 | [The Release workflow starts the website's build in a job of its own](AgDR-0017-the-release-workflow-starts-the-website.md) | executed | A job after the build, whatever winget's result, starts Pages on main when the release is a published stable one; only it gets `actions: write`, and the nightly preview does not change. |
| AgDR-0018 | [Release days from the list of releases, and a deleted release keeps its last count](AgDR-0018-release-days-from-the-list-of-releases.md) | executed | The site dates each release by GitHub's published_at, read from a list the Pages workflow downloads; the site, the badge and the stats charts keep a deleted preview's last count, so the total never falls. |
| AgDR-0019 | [A secret between the local server and its own window](AgDR-0019-a-secret-between-the-server-and-its-window.md) | executed | Every /api request needs a secret made new at each start, on a new free port, and kept in a file only the user can read, sent as a header from the tab's sessionStorage (media get a per-job signature); the desktop window gets it from its bridge and a browser window from a local page that posts it, with the app's own browser profile; the page's preferences move to the data folder, and a second start trusts a port only after a proof, so other accounts on the computer can't use the API or wait on its port. |
| AgDR-0020 | [Streamed YouTube videos play in YouTube's player, driven by postMessage](AgDR-0020-youtube-player-driven-by-postmessage.md) | executed | A video added with "Stream it from YouTube" downloads only its sound; its page loads youtube-nocookie.com's player in a frame only when it plays, drives it with the player's messages from the page's own code (no IFrame API script) through an object that looks like a media element, reads only that frame's messages, allows no other frame, and plays the downloaded sound when the player doesn't load. |
| AgDR-0021 | [Google Drive files through yt-dlp's Drive extractor, with allowlists of their own, and folders later](AgDR-0021-google-drive-links-through-yt-dlp.md) | executed | A shared Drive file goes in the Link field and is read with yt-dlp's GoogleDrive extractor only, through YouTube's helpers but with Drive's own lists of link hosts and download hosts, so neither the generic nor the folder extractor runs; the file is downloaded as itself and then treated as an upload, and a folder's link is refused with a message until yt-dlp reads folders again (its issue #10484). |
| AgDR-0022 | [Assistants start jobs through the running app, which checks the rules itself](AgDR-0022-assistants-start-jobs-through-the-running-app.md) | executed | The MCP server starts, follows and cancels transcriptions as a client of the running app's own API, sending the secret only after the server on the noted port proves it knows it; the app's server checks the assistant rules again for every request that names an assistant (each switch off by default, files only inside the folders the user chose, hosted models only when allowed, never another computer) and marks each job an assistant starts; an assistant may cancel only such a job; with the app closed, the job tools say Sedjem isn't open, and the MCP server never starts it. |
| AgDR-0023 | [Google Drive folders listed from Drive's embedded folder view, in natural name order](AgDR-0023-google-drive-folders-from-the-embedded-folder-view.md) | executed | A shared folder's link is read by the app from drive.google.com's embedded folder view, parsed with html.parser and following no redirect, since yt-dlp's folder extractor still fails (its issue #10484); its audio and video files, known by Drive's type, are listed in natural name order, its subfolders and other files skipped and counted, and the files picked become a course named after the folder whose lectures download as Drive files; the page can change without notice and has no sizes or lengths, and the listing moves back to yt-dlp once it reads folders again. |
| AgDR-0024 | [Folders and files on this computer as courses, listed by the server and read in place](AgDR-0024-folders-and-files-on-the-computer-as-courses.md) | executed | A folder's path, typed or picked in the desktop app, is listed by the local server by its real path (direct entries only, recordings by extension in natural name order, subfolders, other and hidden files and links to files outside it skipped and counted) and its recordings read in place; a browser's files are listed by the server from their names and uploaded one after another; each course gets a random id, a folder's found again by its real path; files picked together are numbered among the ones picked and named "Files added on <day>" unless the user types a name; assistants see a course's title and never a path. |
| AgDR-0025 | [Folder course exports beside the recordings, and the model in every export name](AgDR-0025-folder-course-exports-and-export-names.md) | executed | Files picked together from one folder are listed as that folder, the picked ones ticked, so they join its course; the desktop's dialogs open in a folder course's recordings folder; every export name has the model's title in brackets after the title, with spaces kept and only what Windows, macOS or Linux refuse left out; *Into a folder* writes a folder course's transcripts flat with their recordings' exact names (VLC shows that name first, and mpv loads only it), with the model only when the name is taken, and never over a file (then -2, -3, counted). |
| AgDR-0026 | [The website at sedjem.app, still on GitHub Pages, with one host for its counts](AgDR-0026-the-websites-own-domain.md) | executed | GitHub Pages stays the host and Cloudflare gives DNS only; the bare domain is the address and `www` redirects to it; the counts keep one host, so the visits during the switch are not counted. |
| AgDR-0027 | [The tray icon and its notifications on Windows and Linux](AgDR-0027-tray-icon-and-notifications-on-windows-and-linux.md) | executed | The desktop app's tray icon, its menu and its notifications are NotifyIcon through pythonnet on Windows, which is in the build already, and the StatusNotifierItem and notification protocols over D-Bus through jeepney on Linux, whose build has no GTK and no Qt; Sedjem knows whether a tray exists, and without one the X quits as before; start at sign-in is the user's Run key on Windows and an autostart file on Linux; on GNOME a single click opens the menu and there is no tooltip, and on Windows a notification's click works only while its banner shows. |
| AgDR-0028 | [A strict policy for the page, with eval in the native window only](AgDR-0028-a-strict-policy-and-eval-in-the-native-window-only.md) | executed | The page's Content-Security-Policy starts from nothing and allows the app's own files and API, style attributes, `data:` images, `blob:` media and YouTube's player; pywebview's bridge needs eval, so only the address that the native window opens allows it; the theme script is a file, so no hash can go stale; the server refuses what a browser marks as another site's request, except opening the page itself. |
| AgDR-0029 | [Licence notices made at build time, with a checked table for what wheels leave out](AgDR-0029-licence-notices-made-at-build-time.md) | executed | `THIRD-PARTY-NOTICES` is made by the build from PyInstaller's records and the installed packages' own licence files; a small table, tied to the package versions it was checked at, names the other projects' libraries and the code compiled into them, and has the texts and licences that wheels leave out or state wrongly; the build and the tests stop when something bundled has no entry. |
| AgDR-0030 | [mypy, not strict, without the app's packages](AgDR-0030-mypy-not-strict-without-the-apps-packages.md) | executed | The quick checks run mypy on every Python file but the tests: it found as much as pyright, is fully pinned by the locks and needs no Node.js. Its None checks are off, installed packages count as unknown, and each false alarm is marked with its code. |
| AgDR-0031 | [VP9 and Opus in the same MP4 file where no H.264 encoder works](AgDR-0031-vp9-and-opus-in-mp4.md) | executed | VP9 comes after the H.264 encoders, with Opus sound in the same `video.mp4`, so the name and the address stay; it plays on a Linux desktop without an H.264 decoder, takes 1.2 to 1.8 times the processor time of x264, and some older players may not open it. |
