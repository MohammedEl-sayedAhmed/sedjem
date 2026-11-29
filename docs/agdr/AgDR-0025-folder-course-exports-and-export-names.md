---
id: AgDR-0025
timestamp: 2026-11-29T11:18:53Z
agent: claude-code
model: claude-opus-5-5
trigger: user-prompt
status: executed
---

# Folder course exports beside the recordings, and the model in every export name

> In the context of folder courses ([AgDR 24](AgDR-0024-folders-and-files-on-the-computer-as-courses.md)), whose transcripts the user wants next to the videos, facing files picked from one folder that became a course of "Files added on <day>", save dialogs that opened in the last folder used, course exports in a numbered subfolder, one name for two models' transcripts of a recording, an *Into a folder* that replaced files, and a VLC that shows another lecture's subtitles when names start alike, I decided that files picked together from one folder are that folder's course, that the desktop's dialogs open in the folder of the recordings, that every export name has the model's title in brackets after the title, except that *Into a folder* writes a folder course's transcripts flat with their recordings' exact names and adds the model only when that name is taken, and that *Into a folder* never replaces a file, to achieve subtitles that VLC and mpv show with the right video, a name for each model, and no lost file, accepting names that are longer, a folder course's files whose names have no model, and a VLC subtitle menu that also lists the files of other lectures whose names start alike.

## Context

- Issue [#150](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/150), from feedback on #145 in the desktop app.
- Files picked together became a course named "Files added on <day>", even when all were in one folder.
- The save dialogs opened in the last folder used. A course export put its files in a subfolder named after the
  course, numbered (`01-Lecture-1.srt`), so the transcripts couldn't sit next to the videos.
- An export was named after the transcription's title only (`slug`: spaces to `-`, all but letters, digits, `_` and
  `-` removed). Two models' transcripts of one recording had one name: the save dialog asked to replace the first, and
  *Into a folder* replaced it without asking.
- The issue asks for the model in every export name, and for *Into a folder* to write a folder course's files as
  `Lecture 1 (<model>).srt` next to `Lecture 1.mp4`, because VLC loads subtitles whose names contain the video's name.
- A test with VLC 3.0.23 on Linux (a 3-second `Lecture 1.mp4` and subtitle files in one folder, `cvlc -vv`) showed:
  - VLC finds `Lecture 1 (Cohere Transcribe Arabic).srt`, with priority 3 ("contains the video's name").
  - It finds `Lecture 10 (Whisper).srt` with the same priority 3, because "lecture 10 whisper" contains "lecture 1".
    With both in the folder, VLC showed Lecture 10's subtitles on `Lecture 1.mp4`. The right file was only in the
    subtitle menu.
  - The exact name `Lecture 1.srt` has priority 4, and VLC showed it first.
- mpv isn't installed on the test computer. Its manual gives `--sub-auto=exact` as the default: it loads the video's
  name with a subtitle extension, and possibly a language suffix such as `.en`. So by default it loads no name with the
  model in it.
- Course folders with 10 or more lectures (`Lecture 1` and `Lecture 10`) are common. The owner chose the exact name
  first, after the test.

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| Folder course *Into a folder*: the exact name first, the model when it is taken | VLC and mpv show the right file; two models still get two names | A folder course's first file has no model in its name |
| Folder course *Into a folder*: always `Lecture 1 (<model>).srt`, as the issue says | One rule for every export | VLC may show another lecture's subtitles; mpv shows none by default |
| Model in every other name | One rule; a name never changes when a second model is added | Every name is longer |
| Model only when two models exist | Shorter names | A name changes when a second transcript is made |
| Files from one folder: the folder's course, the picked ones ticked | One course for the folder and its files, with the folder's numbers | The list shows files the user did not pick, unticked |
| Files from one folder: a course of picked files | No change | The course has the wrong name, and the folder's course isn't found again by its folder |

## Decision

Chosen: the exact name first for a folder course's *Into a folder*, the model in every other name, and the folder's
course for files from one folder, because VLC and mpv show a subtitle file with the video's exact name first, two
models' transcripts still get two names, and a folder and the files picked from it are then one course. The owner chose
the exact name first after the VLC test; the issue set the other rules:

- Files from one folder: `POST /api/local/inspect` with `{"paths"}` answers as for the folder (`"kind": "folder"`,
  its name, real path, and list with the folder's own numbers) when every recording picked is directly in one folder (real
  paths, links followed) and no folder is among the paths; other files picked are skipped either way. It adds `"picked"`, the ids of the entries that were picked, and the page ticks only those.
  `POST /api/local` with `{"paths"}` and no `title` does the same; with a `title`, which the page sends for a list
  of files from several folders, the files stay a course of picked files with that name, even when the ones left
  ticked are all in one folder. The course is found by the folder's real path, as in AgDR 24, so
  files picked later from the folder, and the folder itself, join it. When the folder can't be listed, or a picked
  file isn't in its list (a folder of more than 300 recordings), the files stay a course of picked files, so none is
  left out. Files from different folders, and files from a browser (`{"names"}`, which have no folder), stay a course
  of picked files named "Files added on <day>".
- Where the dialogs open: In the desktop app, `save_export`, `save_many` and `export_folder` give the folder of the
  recordings as the dialog's `directory` when the transcripts are lectures of one folder course and the folder still
  exists. Otherwise the call is as before.
- The model in every name: A single export, each file in a zip, and each file written into a folder are named
  `<title> (<model>).<ext>` (`exports.stem`). The model is the job's `model_title`, else the model's id; a transcript
  made from YouTube's captions has `(YouTube captions)`, not its longer title with brackets in it. A version from
  *History* has its number after the title: `Weekly sync v2 (<model>).txt`. The zip and the combined file keep the
  course's name, or `sedjem-transcripts`.
- Valid names: The `slug` rule is gone, and a name keeps its spaces (`exports.clean`). The characters
  `< > : " / \ | ? *` and control characters become spaces, whitespace becomes one space, and a name has no dot or space
  at its start or end. The title (or a recording's or course's name) is cut at 150 bytes in UTF-8 and the model at 50,
  between two characters, so that a name with a version number and `-99` stays under the 255 bytes that file systems
  allow. A name that Windows reserves for a device (`CON`, `NUL`, `COM1`…, with ASCII or superscript digits), alone
  or before spaces and a dot, gets `_` after the reserved part: `CON_`, `Con_. Law 101`, `CON_ .x`. The page names a file before it fetches it, with the same rules
  (`app.js exportStem`), and a browser test checks that both give the same names.
- Beside the recordings: *Into a folder* (the desktop's `export_folder`, and Chrome and Edge, which get the files
  from `POST /api/export` with `"as": "files"`) writes a folder course's transcripts flat, with no subfolder and no
  number, when the export's lectures are of one folder course; lectures of two or more keep the courses' subfolders
  and numbers, so that two courses don't mix in one folder. Each has its recording's name (the job's `source_name`, not the title, which the user may change), up to
  249 bytes, and the format's extension: `Lecture 1.srt`. When that name is in the folder, the file has the model too,
  `Lecture 1 (<model>).srt`; when another file of the same export has it (a transcript of the same recording by another
  model), it has the model at once. Other courses keep the subfolder and the numbers, and a zip keeps them for every
  course.
- Never replace: *Into a folder* creates each file only when no file has the name. The desktop app opens the file
  with exclusive create (`"x"`). Chrome and Edge ask the folder for the name first with the File System Access API.
  The names tried are the file's name, its name with the model (a folder course's lecture), then `-2`, `-3`. The
  message says how many files got another name.

## Consequences

- VLC and mpv show the right subtitles for a folder course's lectures written *Into a folder*, when the folder had no
  file with the name.
- A recording whose name has a character that Windows refuses (such as `?`, which Linux and macOS allow) gets a space
  there, so its subtitle file doesn't have the video's exact name, and mpv doesn't load it by default.
- VLC's subtitle menu also lists the files whose names contain the video's name: for `Lecture 1.mp4`, that includes
  `Lecture 1 (Whisper).srt` and `Lecture 10.srt`. VLC shows the exact name first.
- When the exact name was taken, the file with the model is the one VLC may not show first, and mpv doesn't load it by
  default. The user can pick it in the player.
- A name is longer than before, and it has spaces and brackets where it had `-`. A name sent in a download header also
  has an ASCII copy for clients that don't read UTF-8: `transcript` stands for a title with no ASCII letter or digit.
- Writing in a browser is not atomic: a program that creates the same name between the check and the write can still
  lose its file. The desktop app has no such gap.
- The page shows the files of the folder that were not picked, unticked.

## Artifacts

- `app/local.py` (`inspect_picked`), `app/exports.py` (`clean`, `stem`, `files`, `folder_of`, `write`, `names`),
  `app/desktop.py`, `app/server.py` (`attachment`, `export`, `export_many`, `local_add`), `app/static/local.js`,
  `app/static/exports.js`, `app/static/app.js` (`fileName`, `exportStem`).
- Tests: `tests/test_local.py`, `tests/test_exports.py`, `tests/test_history.py`, `tests/test_ui_local_course.py`,
  `tests/test_ui_export_many.py`, `tests/test_ui_history.py`, `tests/test_ui.py`.
- Issue [#150](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/150).
