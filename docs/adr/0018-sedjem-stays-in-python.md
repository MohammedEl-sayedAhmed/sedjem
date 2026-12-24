---
status: Accepted
date: 2026-12-24
deciders: MohammedEl-sayedAhmed
---

# 18. Sedjem stays in Python, and the desktop build gets smaller

## Context

[Issue #48](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/48) asked whether parts of Sedjem should move to
Rust. It set a rule before the test: go on only if a prototype shows a clear win in size, start time or antivirus
detections that users would notice, enough to pay for the work that remains.

The prototype is a Tauri window with transcribe.cpp's Rust binding. That is one of the five native engines in Sedjem's
download, beside CTranslate2, sherpa-onnx, ONNX Runtime and FFmpeg. It has no speech detection, no server and no saved
data, so its numbers are the best case for Rust. It was compared with the released 0.3.10 on GitHub's Windows machine
and on one Linux laptop. Start times are medians, from the launch to a usable window. The pull request that closes the
issue has the ranges and the method.

| | Sedjem 0.3.10 | Prototype | Prototype with Sedjem's page |
|---|---|---|---|
| Windows: download | 93.0 MB | 6.3 MB, without Vulkan | |
| Windows: installed | 381.4 MB | 16.8 MB, without Vulkan | |
| Windows: first start | 2.23 s | 0.52 s | 0.83 s |
| Windows: later start | 2.03 s | 0.42 s | 0.73 s |
| Windows: memory when idle | 241 MB | 123 MB | 147 MB |
| Linux: download | 200.4 MB | 24.4 MB | |
| Linux: unpacked | 599.6 MB | 71.1 MB | |
| Linux: first start | 1.82 s | 0.94 s | 2.55 s |
| Linux: later start | 1.04 s | 0.77 s | 2.18 s |
| Linux: memory when idle | 367 MB | 210 MB | 248 MB |
| Linux: memory in a transcription, without the model file | 1,802 MB | 1,523 MB | |

Memory is counted differently on the two systems, so only the apps can be compared, not Windows with Linux. The memory
in a transcription was not measured on Windows.

- Size: a Rust version needs the same native engines, and yt-dlp for YouTube. With them its download is estimated at
  about 68 MB on Windows and 130 MB on Linux. The build of
  [pull request #243](https://github.com/MohammedEl-sayedAhmed/sedjem/pull/243), for issue #241, brings the Python app
  to 89.0 MB and 152.1 MB without a rewrite.
- Start on Windows: this is a clear win for Rust, and users can notice it. With Sedjem's page, the prototype was ready
  1.3 to 1.5 s sooner. In an earlier run on another machine, a first start was 1.7 to 1.8 s sooner. Python and .NET
  take most of that time, before the page loads. The page itself takes about as long in both apps. A real Rust app
  would gain a little less, because the prototype took the page from a server that was already running.
- Start on Linux: the win is gone with Sedjem's real page. The test had no graphics card, which can slow the page.
- Antivirus: Microsoft Defender found nothing in either app, with the signatures of 24 December 2026. Other products
  were not tested.
- Transcripts: on Linux both apps gave the same text for 65 s of audio, in about the same time. This was not tested on
  Windows.
- Cost: the port is estimated at about 210 working days for one developer, plus or minus half, with few new features
  in that time. yt-dlp would still bring Python.

## Decision

Sedjem stays in Python. No part moves to Rust now, and the prototype is not kept in the repository. The faster start on
Windows is real, but less than 2 s at each start does not pay for about 210 working days. A transcription takes much
longer than that.

The desktop build gets smaller instead, with issue #241: it leaves out the packages that only the tests need and, on
Linux, the debug symbols of the libraries. A build without those symbols gave the same text as the release in three
runs, with speaker labels and on Intel graphics.

Two other ways were considered:

- Only the window in Rust, with the Python server behind it. It would add a second language and build, and keep Python
  and every engine in the download. What it would save at a start was not tested. The step from the server to the
  window takes 0.6 s on Windows.
- Only the Cohere engine in Rust. The engine is native code already, and both apps took about the same time.

## Consequences

- Features and fixes go on without a freeze, and the tests stay as they are.
- On Windows, Sedjem keeps taking about 2 s to start. Work on that start happens in the Python app.
- On Linux, Sedjem uses 3.8 s of processor time at a start, against 0.3 s for the prototype with its own small page.
  Most of it is in NumPy's math threads. With one thread, Sedjem's own part fell from 2.9 s to 0.6 s, so this can be
  improved without Rust. The process that transcribes was not tested with that limit.
- PyInstaller's known false alarms in antivirus products stay possible.
- The question can be opened again in these cases: antivirus alarms turn out to stop real users, a maintained yt-dlp
  without Python appears, or the start on Windows turns out to matter more to users than this record assumes. A new
  record then replaces this one.
