# The app: Sedjem

Sedjem is a local web app for everyday use of the models the project tested. You drop in a recording and
pick a model, and you get a transcript with speaker labels that you can play back, search, correct
and export.

```sh
./app.sh                      # starts it and opens it in a browser window
./app.sh --no-browser         # starts the server only
./app.sh --desktop            # opens it in a window of its own (see the desktop notes)
./app.sh --install-launcher   # optional: adds Sedjem to the desktop's application menu
```

Stop it with Ctrl+C in the terminal or with *Quit Sedjem* at the bottom of *Settings*. Starting it
again while it runs just opens the page. It can also be built as a Windows or Linux desktop app
([desktop app](10-desktop.md)).

Local models that aren't on the computer yet can be downloaded from the app, from the model's card
or from *Settings → Models*. Downloads resume after a dropped connection and are checked against a
pinned checksum.

*Settings* has nine tabs. *Models* has the *Default model*, the one a new transcription starts with,
kept across restarts; the models on the computer, with their downloads and removal; and under *Speaker
labels* the speaker models, with the choice of the one that labels the speakers
([speaker models](#speaker-models)). A default model that isn't ready yet, with no key or not downloaded,
can still be chosen: until it is, a new transcription starts with the first ready model. *Add models* has two views: *Recommended* and *From
Hugging Face*. *Hosted services* holds the API keys, *Speed* the graphics card, power mode and
processor threads, *Assistants* what assistants connected over MCP may see and do, how to connect them and
what they asked ([assistants](11-assistants.md)), *Other computers* the pairing with another computer of yours that
runs transcriptions for this one, and the switch that lets this one run them for others
([running jobs on another computer](15-remote-runs.md)), *Desktop* the desktop app's switches for the tray
([the Desktop tab](#the-desktop-tab)), *About* the version, the licence, the folder where
the app keeps its data and the switch for the anonymous usage counts ([usage counts](13-usage-counts.md)),
and *Updates* the version that runs and what is newer ([updates](12-updates.md)).

Each model or service in *Models*, *Recommended* and *Hosted services* has a line of key facts under
its name: who made it, the engine, the licence and which graphics cards it can use, or for a service
the provider, the API model, the hourly price and what it does with your audio. Clicking the row, or
its arrow, opens everything known about it: the Hugging Face repository and pinned revision its files
come from, the file, the sizes, whether it runs on the graphics card on this computer, the project's
measured results where there are any, and for a service its privacy terms, key and region. Values the
app doesn't have are shown as not stated.

## The Desktop tab

*Settings → Desktop* has three switches for the desktop app, which keeps running in the tray:

- *Start Sedjem when you sign in*, off at first. Sedjem starts in the tray, without a window, so assistants and
  your other computers can reach it. Turning it on or off writes or removes the start-up entry at once; when that
  fails, a message says why and the switch goes back. When the entry was removed outside Sedjem, a line under the
  switch says so; turning the switch off and on again adds it back.
- *Show notifications*, on at first: a notification when a transcription finishes, fails or is cancelled while
  the window is closed. It shows the transcription's title, never its file.
- *Keep running when the window is closed*, on at first. When it is off, closing the window quits Sedjem.

On a desktop that shows no tray icons, such as GNOME without the AppIndicator extension, the switches can't be
turned, and a line says how to get a tray. A start at sign-in that is on can still be turned off. In a browser,
and with `--server`, the tab has only a line that says these settings are in the desktop app.

*Quit* in the tray's menu while transcriptions run opens the window and asks the same question as *Quit Sedjem* in
*Settings*, which says how many run and how many of them are for other computers. When more than one page is open,
only one of them asks.

## What it does

It takes any recording, audio or video (mp3, m4a, wav, ogg, opus, flac, mp4, mkv, webm and more),
dragged in or chosen, or a path to a file already on the computer, which is read in place without a
copy. Several files dropped or chosen together, or a folder of recordings, become a course
([folders and files as courses](#folders-and-files-as-courses)). Each recording is converted once to 16 kHz
mono FLAC (about 50 MB per hour), which all the models and the player use. The uploaded original is then
deleted unless `keep_original = true`.

A file is opened only when it is in one of the formats that carry a recording ([`recordings.py`](../recordings.py) has
the list). Its content counts, so an MP4 file named `.mp3` works too. A playlist (m3u8, mpd, pls and others) holds no
recording: its transcription fails and says so. Add the recordings themselves instead.
A damaged place in a recording is skipped, and the rest is read. When nothing after that place can be read, as in a
WavPack file, the transcription fails and says so. An MP3 or AAC file that was joined from two recordings is read to its
end, also when the second one has another sampling rate or another number of channels.

Each model is shown with its strengths (see below). Local ones run through
`transcribe.py`. Hosted ones upload the recording only after you tick a confirmation box.
Speaker labels can be off, estimated, or set to the number of people. For the local models they
come from the speaker model chosen in *Settings → Models*.

While a local model works you see the stage, a progress bar with the time left, and the transcript
growing chunk by chunk. You can cancel at any time, and a cancelled hosted job is deleted on the
service too.

Closing the app stops its work. At the next start, the recordings that were waiting or being prepared start again, and
one that a model was working on is marked as interrupted, to be tried again by hand. If the app itself stops without a
proper exit while it reads a recording, because of a crash or a power cut, it reads that one once more at the next
start, with no other recording being read meanwhile. If the app stops on it a second time, the next start marks that
transcription as failed and says so, and the app stays open and goes on with the others. *Try again* on its page reads
the recording again as if for the first time, as it does for any recording that couldn't be read. When it was the
video for the page that stopped the app, only the video is given up, and the transcription goes on without it.
Quitting Sedjem, an update, and on Linux a logout, a shutdown or a closed terminal are proper exits. On Windows, a
shutdown, or closing the console window of an app started from source, may count as a stop, because Windows can end
the app without telling it. Only the jobs being read count, never the ones waiting in the queue.

In the transcript, clicking a timestamp plays from there, and the line being played is highlighted
and followed. Search highlights the matches. You can rename speakers (Speaker 1 becomes a name),
merge two speakers that the model split, edit the text, change a line's speaker, and run the same
audio again with another model to compare (the runs share one audio file, so this takes no extra
space).

*Run again with* lists the models that are ready, and the ones that have not run on the recording
yet come first. A model that already made a transcript of it, or is making one, is listed below
them as already run, and choosing it opens that transcript instead of starting another run. When
the model made more than one, it opens the recording's main transcript if that is one of them, else
the newest. A run that failed or was cancelled does not count, and neither does a branch, since no
model made its text. Which transcripts belong to the same recording is decided as described in
[comparing and combining transcripts](#comparing-and-combining-transcripts). *Again with other
options*, at the end of the menu, runs this transcript's model on the recording once more, with the
speakers, language and vocabulary starting as this transcript's and open to change. It makes a new
transcript and leaves this one as it is.

A recording with a picture also gets a video on its page, at the top of the side column (above the
transcript, and kept in view, in a narrow window). The bar at the bottom then plays the video instead
of the audio, so the transcript follows it the same way: the line being played is highlighted,
clicking a timestamp moves the video there, and the keys work as before. Clicking the picture plays
or pauses it and a double click fills the screen. Its buttons make it larger (the choice is
remembered), show it in a picture-in-picture window, or fill the screen.

The video is `video.mp4` in the job's folder: normally H.264 and AAC in MP4, at most 720 pixels high, with its
index at the start so the browser can seek at once. A recording that already is H.264 up to 720p and
30 frames a second, as many meeting recordings are, is copied as it is, which takes seconds. Anything
else is converted with the FFmpeg libraries in PyAV, keeping a phone video's rotation and
thinning more than 30 frames a second to 30 or fewer. With libx264, a 1080p test clip converted at about 9 times
real time on a Core i5-12450H in balanced mode, so an hour of such video takes about 7 minutes. The
video is made on its own thread once the audio is ready, at a lower priority on Linux, so the
transcript doesn't wait for it; the page shows its progress meanwhile. An uploaded original is deleted after the video is made, and
a run with another model shares the file as it shares the audio. When the video can't be made (no
encoder that works, not enough disk space, a file it can't convert, or one that stopped the app
twice), the transcription goes on without it, and the job's log and the Video line under *More details* say why.

A setup from source with `requirements.txt` has libx264, which comes with PyAV's own packages. The Windows and Linux
builds of Sedjem don't have it ([why](10-desktop.md#ffmpeg-in-pyav)).
When FFmpeg has no libx264, the video is converted with OpenH264 if FFmpeg has that, or else with the system's own
H.264 encoder, which Windows and macOS normally have. Where no H.264 encoder works, the same `video.mp4` gets
VP9 video and Opus sound. Chromium plays that, and so does GTK WebKit on a Linux desktop without an H.264
decoder. Some older players may not open such a file when you save it. On three test clips, VP9 took 1.2 to 1.8
times the processor time of libx264.

Audio files, including mp3 and m4a files with an album cover, get no video.

Exports are plain text, SRT and WebVTT subtitles, Markdown and JSON, with your names and edits
applied, or you can copy the text. *Export…* at the foot of the sidebar exports many at once: tick
transcriptions, a whole course or all of them, pick one format, and get a zip with a file for each (a
course's lectures numbered in a folder of their own), one combined file in text, Markdown or JSON, or,
in Chrome, Edge and the desktop app, the files in a folder you pick. *Export course* on a lecture's page
opens it with the course ticked. An exported file's name has the model in brackets after the title, for
example `Sprint planning (Cohere Transcribe Arabic).srt`, so two models' transcripts of one recording have
two names. A version from *History* has its number after the title: `Sprint planning v2 (Cohere Transcribe
Arabic).srt`. The model is the transcription's model title, else the model's id; a transcript made from
YouTube's captions has `(YouTube captions)`. A name keeps its spaces. The characters that Windows, macOS or
Linux refuse (`< > : " / \ | ? *` and control characters) become spaces, a name has no dot or space at its
start or end, and the title and the model are cut so that a name stays under 255 bytes. The zip and the
combined file are named after the course when every transcript is a lecture of one course, else
`sedjem-transcripts`. *Into a folder* never replaces a file: a name that is already in the folder gives way to
another name (`-2`, `-3`), and the message says how many files got another name. A folder course's files go
beside its recordings, with the recordings' names ([folders and files as
courses](#folders-and-files-as-courses)). Arabic lines are laid out right to left automatically. There are
light and dark themes, the layout works in a narrow window, and the page loads nothing from outside
(no CDN, web fonts or analytics scripts; the app's anonymous usage counts are sent by its server, as
[privacy](#privacy) says). The one exception is YouTube's player, which the page loads only to play a
video added with *Stream it from YouTube* ([YouTube videos](#streaming-from-youtube)).

Each transcription keeps a record of how it was made: the recording (name, format, codec, sample
rate, channels, bit rate, size, length, and when it was made), the model (its engine and file, or
the service and API model), the run (processor or graphics card, power mode, threads, times, speed,
peak memory, speaker model, app version) and the computer (maker and model, operating system, processor, memory, graphics
cards). The *Details* panel shows the main lines, with the makers' logos next to the hardware and the
system, *More details* the rest, and *Copy details* copies all of it. The exports carry it too:
plain text starts with a short header, WebVTT with a `NOTE`, Markdown ends with a Details section
and JSON has a `details` object. SRT has no place for comments and stays as it was. Transcriptions
made before this was added show fewer details. In the text, subtitle and Markdown exports, a line
that is mostly Arabic starts with a right-to-left mark, so players and editors show it right to
left even when it begins with an English word.

The sidebar lists the transcriptions, newest first, under Today and a heading for each month (with
the year for another year). The search box above it filters them by title, model, course or branch
name, and the menu beside the search changes the order: newest or oldest first by the date they were
added, title A to Z or Z to A, longest or shortest first, last changed (the newest saved version
first), or the recording's own date. The date orders keep the headings for today and the months; the
title and length orders have none. A recording with several transcripts stays one item, ordered by
its main transcript when it has one, else by its newest transcript (for last changed, the one changed
last). A course stays one item too, ordered by its newest lecture, by its own title, or by the length
of its lectures together, and its lectures stay in lecture order. A recording whose length isn't known
yet comes last in both length orders. The search works on top of the order, and the order is
remembered in the browser, like the theme; an order it doesn't know goes back to newest first. The
menu is a labelled list that works with the keyboard and screen readers, and it stays beside the
search in a narrow window.

The recording's own date comes from the file's tags when they have one: the creation time that
phones, recorders and cameras write into MP4, M4A, MOV and Matroska files, or the date of a WAV or MP3
file. A bare year, a clock that was never set (before 1990) or a time still to come doesn't count, and
the file's modified time is used instead. An upload keeps the modified time the browser gives for the
file, as a copy would, and a file read in place has its own. The date is kept with the transcription
when the recording is prepared, re-runs and branches keep it, and it shows as Recorded under *More
details*. Transcriptions made before this was added sort by the date they were added.

## YouTube videos and courses

On the new transcription page, *Link* next to the file picker takes a link to a video or a playlist, or to a
Google Drive file or folder ([below](#google-drive-files-and-folders)). For YouTube, *Check* reads it and shows
the title, the uploader, the number of videos, their total length, and which of them have captions made by
people. A playlist lists its videos in order, and any of them can be left out; private, deleted and live videos
are listed but can't be picked. The model and the options are chosen as for a file, and *Start* adds one
transcription per video, named after the video.

Each video is downloaded first, one at a time in playlist order, and is then prepared and transcribed
like any recording. The downloading stage shows its progress and can be cancelled, and a download that
fails says why and can be tried again from its page. The app takes the best H.264 video stream up to 720
pixels high and the best AAC sound, and joins them into one MP4 file with PyAV without re-encoding them,
so the video can play next to its transcript. No ffmpeg program is needed. When YouTube has no such pair,
the app takes a single MP4 file that has both. When a video has no H.264 version at all, only its sound is
downloaded and its page says so.

### Streaming from YouTube

Under *The video*, the form offers two choices, and remembers the last one picked:

- *Download the video* (the first choice until another is picked): as above, so the video plays without
  internet.
- *Stream it from YouTube*: only the best AAC sound of each video is downloaded, with no video stream and
  no joining step, so a long course takes much less space and time. Each lecture of a playlist takes
  the same choice.

The page of a streamed video shows *Play from YouTube* where the video would be. Nothing is loaded from
YouTube until it plays: then the page loads YouTube's player from `www.youtube-nocookie.com`, and the
player loads the video from Google's servers. The page drives the player through messages, without
loading YouTube's own script, so the transcript follows it as it follows a downloaded video: a line's
time goes there, and *Follow playback* keeps the current line in view. When the player doesn't answer
within about 8 seconds, as without internet, or YouTube doesn't let other sites play that video, the
page says "YouTube's player couldn't load, so the sound plays from this computer" and plays the
downloaded sound instead, from the same moment. *Try again* there loads YouTube's player once more, and
*Open on YouTube* opens the video in the browser. Transcriptions made before this choice, and those that
downloaded the video, play as before.

### Captions made by people

When a video has captions made by people in its own language, Arabic or English, they become its
transcript and no model runs. The transcript is marked "YouTube captions (made by people)", has one
speaker, and has the caption cues joined into lines of about a sentence. YouTube's automatic captions are
never used. Captions in another language than the video's are a translation, so the model transcribes
that video instead. When YouTube doesn't know a video's language, Arabic or English captions are taken,
the language chosen in the options first. Using captions can be turned off for a link, and every other
video goes to the chosen model, with speaker labels as usual. A captions transcript can be edited and run
again with a model like any other.

### Courses and the courses folder

A playlist becomes a course. The sidebar shows it once, with how many of its lectures are done and the
lectures in order, and a lecture's page has its YouTube link, the lectures before and after it, and *Open
course folder*. A Google Drive folder becomes a course in the same way, but without files in the courses folder
([Drive folders as courses](#drive-folders-as-courses)), and so do a folder on the computer and files added together
([folders and files as courses](#folders-and-files-as-courses)).

Each finished lecture is also saved as files, to read or to paste into a chat assistant such as Claude,
ChatGPT or NotebookLM to make study notes; the app itself doesn't summarise. An assistant connected over
MCP reads the same text without any copying ([assistants](11-assistants.md)). The files go in `courses/`,
next to `app_data/` and `models/` in the data folder: the project folder when run from source (git ignores
`courses/`), and `~/.local/share/sedjem` or `%LOCALAPPDATA%\Sedjem` in the desktop build. `courses` under
`[storage]` in the config moves it.

```
courses/
  Python for beginners/        one folder per playlist, named after it
    01 - Introduction.md       the lecture's title, link and transcript with its times
    01 - Introduction.srt      the same as subtitles
    02 - Variables.md
    ...
    course.md                  all finished lectures in playlist order, as plain text
  Videos/
    A talk [jNQXAC9IVRw].md    a video added on its own, with its id
```

`course.md` has a short heading for each lecture, its length and link, and then its text in paragraphs,
each starting with its time. Speaker names are written when a transcript has more than one speaker or a
speaker has a name. The files are written again when a lecture's transcript, title or speaker names
change, and a lecture whose transcriptions are all deleted loses its files. When a video was transcribed
more than once, the files follow the transcription that finished last. Titles are made safe for file
names on every system, and nothing is written outside the courses folder.

### The JavaScript runtime

YouTube hides the addresses of its streams behind a small JavaScript challenge, which yt-dlp answers with
its yt-dlp-ejs scripts in a JavaScript runtime. The app uses Deno, or Node.js 22 or later, when
one is installed. Deno gives the script no permissions. Node.js keeps it from files and from starting
programs, but not from environment variables or, before version 25, from the network. QuickJS and Bun have
no limits, so the app never uses them. When neither Deno nor Node.js is found, the YouTube panel says so and offers to download Deno, pinned by
size and checksum like the models (about 40 MB, unpacked under `models/deno/`); *Settings → Models* lists
it too. Without a runtime yt-dlp still gets many videos, but YouTube may hold some formats back.

Downloading from YouTube is meant for personal use, and keeping to YouTube's terms of service and the
rights of the people who made the videos is up to you.

## Google Drive files and folders

The same *Link* field takes a Google Drive file shared with anyone who has the link. *Check* reads it in the same way
and shows its name and length; *Start* adds a transcription named after the file without its extension. The links
Drive gives to share a file all work: `drive.google.com/file/d/…/view`, the older `…/open?id=…` and `…/uc?id=…`. A
Google Docs file is refused, and so is any link that isn't Drive's. A file is refused as not audio or video only when
its name ends in the extension of another kind of file, such as a document, an image, an archive or a playlist, and
Drive gives no sign that it plays (no length, no copy made to play it). A name such as "Week 1.2" has no extension and
is taken whole; a file that turns out not to be audio or video fails when its sound is read, as an upload would.

The file is downloaded first, as it is on Drive: the file itself, never a copy that Drive made to play it. Before a
large file, Drive shows a page saying it can't scan the file for viruses; the download answers that page and goes
on. The download stops, and what came of it is deleted, when the file is too large:

- When Drive gives the file's size as the download starts (it did for the files tried), the download stops at once
  if the file is larger than the upload limit (`max_upload_gb`, 4 GB at first), or if the disk would have less than
  1 GB left after the file and the sound made from it (taken as a fifth of the file's size).
- In every case, as the bytes come, the download stops once more than the upload limit has come (a size Drive gave
  can be wrong), or when a check of the free space every 32 MB (from the start when Drive gives no size) finds less
  than 1 GB beyond room for the sound made from what came.

The download takes the file only from Drive's own hosts, also after a redirect: an answer from another site stops it
before anything of that answer is written.

From then on the file is treated as an uploaded file of its type: its sound is converted, a video gets the copy that
plays beside its transcript, and the downloaded file is deleted unless `keep_original` is set. Drive files have no
streaming choice and no captions, so every file goes to the chosen model. A Drive file sits with the single
transcriptions, like an uploaded file, and has no files in the courses folder; its page links to the file on Drive.

Sedjem doesn't sign in to Google. A file that isn't shared with anyone who has the link, or that was removed, says
"This file isn't shared with anyone who has the link. Sedjem can't sign in to Google Drive yet." A file whose owner
turned downloading off is refused too. A download that fails says why on its page and can be tried again, as a
YouTube download can.

### Drive folders as courses

A link to a Drive folder shared with anyone who has the link lists the folder's audio and video files. The forms Drive
gives all work: `drive.google.com/drive/folders/…`, with `u/0/` (any account number) or `mobile/` before `folders`,
with or without `?usp=…`; a `resourcekey=…` in the link is passed on to Drive with the folder's id. *Check* shows the
folder's name and its audio and video files in natural name order, so "Lecture 2" comes before "Lecture 10", each
with its name as Drive shows it. The files are known by the type Drive gives them (audio or video); a file whose type
Drive doesn't know counts when its name ends in the extension of a recording the app takes, such as `.mp3` or `.mkv`.
Below the list the page says how many subfolders and other files were skipped, for example "2 subfolders and 3 other
files skipped". Subfolders aren't read: a subfolder's own link can be added as a course of its own.

Any of the files can be left out, as a playlist's videos can, and *Start* adds one transcription for each file picked,
named after the file without its extension. Together they are a course named after the folder: numbered in the order
of the list (a file left out keeps its number free), shown once in the sidebar with its lectures, with the lectures
before and after it on each lecture's page, *Export course*, and the button that hides the course from assistants.
Each file is then downloaded and transcribed as a Drive file on its own (above), one at a time in the folder's order,
with the same hosts, limits and messages. A Drive folder's course has no files in the courses folder, and adds no
usage count.

Drive's page for a folder gives no sizes or lengths, so the estimate before *Start* gives the time as a share of each
recording's length, and the size limits apply as each file downloads. The list holds the first 300 audio and video
files of a folder, and says so when there were more.

A folder that isn't shared with anyone who has the link, or that was removed, says "This folder isn't shared with
anyone who has the link. Sedjem can't sign in to Google Drive yet." A folder with no audio or video files says so,
with what was skipped. The list comes from Drive's own page for a folder, read by the app, because yt-dlp can't read
Drive folders at the moment ([AgDR 23](agdr/AgDR-0023-google-drive-folders-from-the-embedded-folder-view.md)).

## Folders and files as courses

A folder of recordings on the computer becomes a course, and so do several files added together. Nothing is copied
from a folder: each recording is read where it is, as a file's path is.

- In a browser, type the folder's full path under *Or use a file or folder already on this computer*, for example
  `/home/you/Lectures` or `~/Lectures`, and choose *Use*. The same field still takes a file's path, which is read on
  its own as before. The browser's own way to pick a folder isn't used, because it would upload a copy of every file.
- In the desktop app, *Choose folder* under the drop area opens the system's folder picker. Its file picker takes one
  recording or several at once: one is read in place on its own, and several are listed as a course, also read in
  place. Files picked together that are all in one folder are that folder's course: the page lists the folder, in its
  own order and with its own numbers, and ticks only the files you picked. Files you pick later from that folder, or
  the folder itself, join the same course. Files from different folders are a course of picked files, as below; it
  keeps the name you type, even when the files left ticked are all in one folder.
- Several files dropped on the drop area, or picked together in a browser's file picker, are listed in the same way
  and become one course. They are uploaded, one after another, as one file is. A folder dropped with them is counted
  and skipped, with a note that a folder is added by its path.

The page lists the recordings in natural name order, so "Lecture 2" comes before "Lecture 10", numbered in that order,
each with its name and size. A recording is a file with one of the extensions the app takes (mp3, m4a, wav, ogg, opus,
flac, aac, amr, wma, mp4, mkv, mov, webm, avi, 3gp). Below the list the page says what was skipped, for example "2
subfolders and 3 other files skipped". Subfolders aren't read: each can be added as a course of its own, by its own
path. Hidden files, whose names start with a dot (such as the `._` files macOS leaves on other disks), count as other
files. A symbolic link counts as what it leads to: a link to a subfolder is a subfolder, a link to a file in the same
folder is that file (listed once), and a link to a file anywhere else is skipped and counted, for example "1 link to a
file outside the folder". A link that leads to nothing counts as another file. The list holds the first 300
recordings, and says so when there were more.

Any of the recordings can be left out, and *Start* adds one transcription for each one picked, named after its file
without the extension. A folder's course is named after the folder, and its lectures keep the folder's numbers (a
recording left out keeps its number free), as a Drive folder's do. Adding the same folder again, by the same real path,
adds to the same course. Files added together get the name typed in *Course name*, which starts as "Files added on"
and the day; they are numbered 1, 2, 3 among the ones picked, and each time they are added they make a new course.
When one of them fails to upload, the ones before it stay in the course and are marked as added in the list, and
*Start* adds the rest to the same course.

In the desktop app, the dialogs for a folder course's transcripts open in the folder of its recordings: *Export* on a
lecture's page, *Export course*, and *Export…* when every transcript ticked is a lecture of that course. *Into a
folder*, in the desktop app and in Chrome and Edge, writes a folder course's files flat into the folder you choose,
with no course subfolder and no number, each with its recording's name and the format's extension: `Lecture 1.mp4`
gives `Lecture 1.srt`. The name is the recording's name in the folder, not the transcription's title, which you may
change. A recording's name keeps up to 249 bytes, but a character that Windows refuses, such as `?`, becomes a space,
so that file's name isn't the video's exact name. When a file with that name is already in the folder, or the export has another transcript of the same
recording, the file has the model too: `Lecture 1 (Cohere Transcribe Arabic).srt`, then `-2`, `-3`. Video players
show a subtitle file with the video's exact name: VLC shows it first, and mpv by default loads no other name. VLC also
loads the files whose names contain the video's name, so `Lecture 1 (Whisper).srt` is in its subtitle menu for
`Lecture 1.mp4`, and so is `Lecture 10.srt`. Other courses keep the course subfolder and the numbers, and so do the
lectures of two or more folder courses exported together; a zip keeps them for every course. Why, and what was tested, is in
[AgDR 25](agdr/AgDR-0025-folder-course-exports-and-export-names.md).

The course works as a Drive folder's: shown once in the sidebar with its lectures, the lectures before and after it on
each lecture's page, *Export course*, and the button that hides the course from assistants. It has no files in the
courses folder, and adds no usage count. Each lecture is transcribed one at a time in the course's order. When the
transcription runs on a paired computer ([running jobs on another computer](15-remote-runs.md)), each lecture is
prepared here and sent there, as a single file read in place is. The list has no lengths, so the estimate before
*Start* gives the time as a share of each recording's length.

A folder that isn't there, can't be read, is empty or has no recordings says so, with what was skipped. A path must be
the full path. Why the server lists the folder, and how a course's id is made, is in
[AgDR 24](agdr/AgDR-0024-folders-and-files-on-the-computer-as-courses.md).

## Version history

Every transcript keeps its versions, as version control does. Version 0 is what the model wrote and
never changes. Each saved change after that is a new version (1, 2, and so on), and *History* (or the
`v3` next to the title) lists them, newest first, with the time, the kind of change, your message if
you gave one, and an automatic summary such as "3 lines changed, Speaker 1 renamed to Mona".

- Edit mode: everything done between *Edit* and *Done editing* (the text of lines, a line's
  speaker, names, merges, the title) becomes one version. Before it is saved, *Review your changes*
  shows it the way `git diff` does: each changed line as it was in red and as it is now in green,
  the changed words marked, with one unchanged line around each change. The message is optional,
  and Enter saves.
- Quick changes: outside edit mode, renaming a speaker, merging two and changing the title are
  saved at once with an automatic summary. Quick changes made within two minutes of each other,
  none with a message, are kept as one version.
- *View* shows a version and what changed from the version before it, or from any other version.
  *Restore* makes an older version the newest one again, and the versions in between stay.
  *Export* and *Copy text* there give that version; the rest of the app uses the newest one. A
  message can be added to any version, or changed, later.

A transcription made before the history existed gets one the first time it is opened. Version 0 is
rebuilt from the model's own output (`engine/` for a local model, `hosted.json` for a hosted one)
and version 1 holds the edits made until then. If the model's output is gone, version 0 says so and
starts from the transcript as it was. Changes made to the files outside the app are saved as a
version of their own the next time the transcript is opened.

A branch (see [main transcript and branches](#main-transcript-and-branches)) starts its history with
version 0 of kind "Branch": the copy it was made from, with a link to that transcript and the number of
that version. A version saved by an assistant ([assistants](11-assistants.md)) is marked *Assistant*,
with the assistant's name. *New branch from this version*, on every version and in its view, makes a
new transcript of the recording from it.

The versions are kept in the transcription's folder under `history/`: `index.json` lists them, and
each version is one file with its title, speaker names and lines. The newest version is also in
`transcript.json` and `job.json`, where the rest of the app reads it. The code is in
`app/history.py`.

<table>
  <tr>
    <td width="50%"><img src="images/history-review.png" alt="Review your changes: each changed line as it was and as it is now, the changed words marked, and the message field"></td>
    <td width="50%"><img src="images/history.png" alt="History: four versions, newest first, with their messages and summaries"></td>
  </tr>
</table>

For scripts: `GET /api/jobs/<id>/versions` lists the versions, `GET /api/jobs/<id>/versions/<n>`
returns one with its changes (`?against=<m>` compares it with another), `PATCH` on that path with
`{"message": …}` sets its message, and `POST /api/jobs/<id>/versions/<n>/restore` restores it.
`POST /api/jobs/<id>/diff` takes the same body as `PATCH /api/jobs/<id>` and returns what it would
change, without saving. `PATCH /api/jobs/<id>` also takes a `message`, and the exports take
`?version=<n>`. A script that read a version and changes it can pass that version's number as
`base_version` with `PATCH /api/jobs/<id>`: when the latest version is another one by then (the app or
an assistant saved one meanwhile), the answer is 409 with `{"error": …, "version": <the latest>}` and
nothing is changed. Without `base_version`, `PATCH` works as it always did. The app and the MCP server
(another process) never change a history at the same moment: each holds a lock on the transcription's
folder (`history.lock`) while it does.

## Comparing and combining transcripts

A recording is often run with more than one model. The transcriptions of one recording are shown
together: once in the sidebar, with a small label for each model, and as a row of labels under the
title of each of them, so you can switch between them. Transcriptions count as one recording when
one was made from the other with *Run again with*, or when their audio is the same. The app keeps a
fingerprint of the decoded audio of each transcription to tell, so the same file added twice is
grouped as well. For transcriptions made before this was added, the fingerprint is worked out in the
background the first time the list is shown.

*Compare* opens two of them side by side, and *Add a transcript* adds a third. The lines are put in
rows by time, so each row holds what every model wrote for the same stretch of the recording. Words
that differ are marked: strongly when no other model has them, lightly when only some do. Punctuation,
case, diacritics and the usual spelling variants (أ and ا, ة and ه, ى and ي) are not counted as
differences. *Only rows that differ* hides the rest, and clicking a row plays it. Each model numbers
the speakers its own way, so the other columns' speakers are matched to the first column's by who is
talking at the same time. The match can be changed in the Speakers panel.

The base is the recording's main transcript when it is one of the columns, else the first column. To
make your own version, press *Keep* in the rows where another model got it right, or give a time range
(from 1:05 to 2:30, say) and the model to take it from. Shift with *Keep* takes every row from the last
one kept in that column. Where the picks overlap, the later one wins, and everywhere else the base's
text stays. A line is taken or left whole, by where its middle falls. *Use as base* makes another
column the base.

*Save as a new version* shows the change first, the same way an edit is reviewed, with an optional
message. It is saved as a new version of the base transcript, so it shows in that transcript's
History as a version of kind "Combined", with a summary of what came from where, naming each
transcript by its label and the version it was at (for example "With the text of ElevenLabs Scribe v2
(version 0) for 00:03 to 00:07: 1 line changed"). The version also records each stretch's
transcript, version and time range. Version 0 is still the model's output, the other transcriptions
are not changed, and restoring an earlier version undoes the combination. Speakers keep the base's
numbers and names; a speaker the base does not have keeps the name it had in its own transcript. The
code is in `app/compare.py` and `app/static/compare.js`.

For scripts: `GET /api/jobs/<id>/group` lists the transcriptions of a recording, and `GET
/api/jobs` gives each one a `group`. `GET /api/compare?ids=<a>,<b>[,<c>]&base=<a>` returns the rows.
`POST /api/combine` with `{"ids": […], "base": …, "picks": [{"start", "end", "from"}], "speakers":
{…}, "message": …}` saves the combination, and `POST /api/combine/preview` with the same body returns
what it would change, without saving. Without `base`, both take the main transcript when it is one of
`ids`, else the first. The saved version's `combined` has `sources` (`id`, `label`, `version`) and
`ranges` (`start`, `end`, `from`, `version`).

## Main transcript and branches

A recording works like a repository with a main line and branches. The transcripts the models made
are its branches, one per run, and more branches can be made from any version of any of them. A
branch named "suggestions", say, can hold machine guesses that have not been checked yet, while the
main transcript holds only checked text.

*New branch from this version* in History (and *Branches → New branch from this version* on the page,
for the version shown) asks for a name in place and makes a new transcript of the recording that
starts as a copy of that version: its lines with their times and speakers, the speaker names and the
title. It shares the audio with the others by hardlink, as *Run again with* does, and no model runs.
Its History starts with that copy as version 0, which links to the transcript and version it came
from. A branch is edited, compared, combined, restored and exported like any transcript, and a
branch of a transcription hidden from assistants is hidden too.

*Branches → Make this the main transcript* chooses the transcript to curate. A recording has at most
one: choosing another one unmarks the first, and only a finished transcript can be chosen. It can be
a model's transcript, or a branch made for it from any of them at any version, which is then edited
or gets stretches brought in from the other branches by combining. The main transcript is listed
first with a *Main* mark, in the sidebar and in the row of transcripts on each page; the others are
named by their branch's name or their model, numbered when two have the same one. The recording's
title in the sidebar opens the main transcript, the compare view takes it as the base, *Compare* on
another transcript's page compares that one with it, and a YouTube lecture's files in the courses
folder follow it (without one, they follow the transcription that finished last, leaving out
branches that are not the main one). *Unmark as the main transcript* takes the mark off. A recording
without a main transcript works as before.

For scripts: `POST /api/jobs/<id>/branch` with `{"version": <n>, "name": …}` makes a branch and
answers with it (201). The name is required; its spaces are folded and it is cut at 60 characters.
It answers 404 when there is no such version and 409 while the transcription is running. `POST
/api/jobs/<id>/main` with `{"main": true}` (or `false`) chooses the main transcript (or unmarks it)
and answers like `GET /api/jobs/<id>/group`, which lists the main transcript first, then the others
oldest first, each with its `label` and `main`. `GET /api/jobs` says `main` and `branch` for each
transcription. In `job.json`, the main transcript has `"main": true`, and a branch has `"branch":
{"name": …, "from": {"id": …, "version": …}}` and `rerun_of` set to the transcript it was made from.

## The models and their settings

All model settings live in [`app/config.toml`](../app/config.toml). Each `[[models]]` entry has an
`id`, a `kind` (`local` or `hosted`), the engine settings and the text the app shows.

| Model | Kind | Best for | Settings |
|---|---|---|---|
| whisper-medium code-switching (default) | local | keeping English terms in English (90% on the public set, 57% on the test meetings) | `whisper_model` folder; accepts a vocabulary hint |
| Cohere Transcribe Arabic | local | Arabic-heavy meetings; of the built-in models, the fewest Arabic-word errors and the fastest (about 0.3× real time) | `cohere_model` GGUF path |
| Whisper large-v3 + hint | local | stock Whisper (slow on the test laptop) | `whisper_model = "large-v3"`; gets the Egyptian style hint, and your terms are added to it |
| ElevenLabs Scribe | hosted | minutes people rely on; the best published result for Egyptian–English | `api_model = "scribe_v2"`, `tag_audio_events`, `delete_after`, API key |
| OpenAI | hosted | keeping no copy of the audio; `gpt-transcribe` is told to expect Arabic and English | `api_model`, `diarize_model` (for speaker labels), `carry_speakers`, upload settings, API key |
| Groq Whisper large-v3 | hosted | stock Whisper with the Egyptian hint; a free plan of 8 h of audio a day | `api_model` (large-v3 or turbo), upload settings, API key |
| Mistral Voxtral | hosted | Voxtral Mini Transcribe 2, with speaker labels | `api_model`, upload settings, API key |
| Speechmatics | hosted | its Arabic–English bilingual pack (`ar_en`); doesn't train on your audio | `language`, `api_model` (enhanced or standard), `speaker_sensitivity`, `base_url` region, `delete_after`, API key |
| Google Gemini | hosted | Gemini 3.5 Transcribe, which follows Arabic–English code-switching; free tier (which trains on your audio) | `api_model`, `language_codes`, `max_minutes`, `inline_limit_mb`, `delete_after`, API key |
| Deepgram Nova-3 | hosted | fast Arabic-only transcripts (`ar-EG`); the app opts out of training | `api_model`, `language`, `diarize_model`, `mip_opt_out`, API key |
| AssemblyAI | hosted | Universal-3.5 Pro, which follows code-switching | `speech_models`, `expected_languages`, `base_url` (US or EU), `delete_after`, API key |
| Azure AI Speech | hosted | the `ar-EG` locale; Microsoft stores nothing | region (in *Settings → Hosted services*), `locale`, `max_speakers`, `max_minutes`, `endpoint`, API key |

The other sections are `[server]` (host and port; the host is 127.0.0.1, `localhost` or `::1`, since the app
has no login, and it doesn't start with any other; port 0 takes a new free one at each start), `[storage]` (the data
folder, whether to keep the original, the upload limit), `[defaults]` (model, speakers, language; the
*Default model* in *Settings → Models* wins over the model here)
`[local]` (Python, [CPU threads](#processor-threads), the speaker models and the one chosen,
`performance_while_running`) and `[assistants]` (the port for assistants
[over HTTP](11-assistants.md#over-http)).
Personal overrides go in `app_data/config.toml` with the same layout, so `app/config.toml` can stay as
shipped. A `[[models]]` entry there with the same `id` changes only the fields it lists, and
`disabled = true` hides a model.

### Speaker models

Speaker labels come from a speaker model on the computer, for the local models and for the hosted
ones that have no labels of their own (Groq, and OpenAI with `diarize_model = ""`). *Settings →
Models* lists four under *Speaker labels*. TitaNet-small (the default), TitaNet-large and 3D-Speaker
CAM++ make voiceprints that are then grouped by voice, and NVIDIA's Nemotron-3-Diarization finds who
speaks when in one model. Each row shows whether the model is downloaded, its size and a short note,
and downloads and deletes like the models above it. The radio button in front of each one chooses
the one to use, and the choice is saved at once; with the keyboard, the arrow keys move it.

A model that isn't downloaded can be chosen too. It is used once its download is done. Until then
TitaNet-small labels the speakers, and when TitaNet-small isn't downloaded either, transcriptions
have no speaker labels. The chosen row says which of the two applies, also after the chosen model is
deleted. Downloading a local model still downloads TitaNet-small too when it isn't there.
Nemotron-3-Diarization tells apart a limited number of people (`max_speakers` in its entry), so a
larger number given for a recording is lowered to it, as the new transcription page says. How the
four compare on the project's meetings is in [speaker labels](04-speaker-labels.md).

They are the `[[local.speaker_models]]` entries of `app/config.toml`. Each has an `id`, a `title`,
the `note` shown under it, a `maker` for the logo, the `path` the speaker step is given
(`--voiceprint-model`: a file, or a folder for Nemotron-3-Diarization) and its `files`, pinned by
URL, size and SHA-256 like the files of the models. `[local] speaker_model` is the one chosen until
another is picked in Settings, which saves it to `app_data/settings.json`. TitaNet-small's download
keeps its old name, `voiceprints`. Each transcription records the speaker model's file or folder,
shown under *More details*.

### Models from Hugging Face

*Settings → Add models → From Hugging Face* adds a model from Hugging Face. Paste the link to the
model's page or to one of its files, or its name (`org/name`), and choose *Check*. Sedjem reads the
model's file list from the Hugging Face API, without logging in, and shows the kind of model, its
family, the file, the size, the licence and the revision. *Add and download* saves it and downloads
it like the built-in models. It then has a card of its own, marked *From Hugging Face*, and *Remove
from the app* deletes it and its files.

*Settings → Add models → Recommended* lists the models worth trying for these meetings, from
[`app/catalog.toml`](../app/catalog.toml): the three built-in ones, Cohere at higher precision,
Cohere Transcribe 2 Nano for recordings that are mostly Arabic, the larger Cohere Transcribe 2 2B,
the Egyptian code-switching whisper-small, and Whisper large-v3 and large-v3-turbo, in GGUF for any
graphics card and for faster-whisper. Each entry gives what it is good for, the evidence (the
figures from the project's tests, or *Not tested by the project*), the download size, the licence
and which graphics cards it can use, and adds the model in one click, pinned to the revision in the file. Whisper
models in GGUF take a vocabulary like the faster-whisper ones, and large-v3 gets the Egyptian style hint
before it; large-v3-turbo gets only your terms, since the hint was measured on large-v3 alone.

| Kind | What the repository has | How it runs |
|---|---|---|
| faster-whisper | `model.bin`, `config.json` and `vocabulary.json` (or `.txt`): Whisper converted to CTranslate2 | like whisper-medium; the pinned Whisper tokenizer is added if the model has none, so it runs offline |
| GGUF | `.gguf` files of a family transcribe.cpp runs: whisper, cohere_asr, cohere_v2, parakeet, canary, moonshine, qwen3_asr, granite_speech, voxtral, sensevoice and a few more | like Cohere (`engine = "gguf"`); the family is read from the file's header before anything is downloaded |
| Transformers | a Whisper checkpoint: `config.json` with `"model_type": "whisper"`, and `.safetensors` weights | converted to CTranslate2 (float16) after the download, then like faster-whisper |

When a repository has several GGUF files, Sedjem picks Q4_K_M (else Q5_K_M, Q8_0 or the smallest),
and the others can be chosen from a list. A GGUF family that doesn't take a language setting runs
without one. Converting a Transformers checkpoint needs the `transformers` and `torch` packages. A
source installation can have them (`pip install transformers torch`), but the desktop build
doesn't, and Sedjem then says so; a faster-whisper version of the same model avoids the conversion.
A checkpoint that has only `pytorch_model.bin` is refused, because that format can run code when it is
loaded, and one added by an earlier version is no longer converted.
Gated and private repositories, language models in GGUF, adapters (LoRA) and other model types are
refused with the reason.

Each file is pinned to the commit that was checked, and verified after the download: large files by
the SHA-256 that Hugging Face lists, small ones by their git blob id. The entries are saved in
`app_data/models.json`, and the files go to `models/hf/<org>--<name>/`. The speed shown at first is
estimated from the file size; after the first run on a recording of a minute or more, the measured
speed is used. For scripts: `POST /api/hub/inspect` with `{"url", "file"}` shows what a link holds
without saving anything, `POST /api/hub/add` with the same fields adds the model and starts the
download, and `DELETE /api/models/<id>` removes an added model.

### Gemini, Deepgram, AssemblyAI and Azure Speech

These run through `app/hosted_more.py`. Their keys are entered in *Settings → Hosted services* like
the others, or set in `GEMINI_API_KEY`, `DEEPGRAM_API_KEY`, `ASSEMBLYAI_API_KEY` or
`AZURE_SPEECH_KEY`. An Azure key works only in the region of its Speech resource, so Azure's key
form also has a region field. The region is saved with the key in `secrets.json`;
`AZURE_SPEECH_REGION` overrides it, and `region` in the config is the default (`westeurope`). None
of the four has been measured on Egyptian speech by the project.

- Gemini ([keys](https://aistudio.google.com/apikey)) uses `gemini-3.5-transcribe` through the
  Interactions API, with `store: false` so Google doesn't keep the request. The app asks for verbatim
  text with word times and speaker labels when they are on (up to 8; three or more is experimental).
  For Arabic + English it sends no `language_codes`, so the model detects the language, which its
  guide says is how it follows code-switching. With word times one request takes at most 30 minutes, so
  longer recordings go in parts of up to 29 minutes, each cut at the quietest moment of its last two
  minutes. Speaker numbers restart in every part, so merge them in the transcript. A part too large
  for a 20 MB request is uploaded with the Files API and deleted after it is transcribed. The model
  can't combine key terms with word times, so it gets no vocabulary. With a general model in
  `api_model` (for example `gemini-3.8-flash`), the app sends instructions instead (Egyptian Arabic as
  spoken, English terms in Latin script, your terms if `prompt = true`) and a JSON schema for segments
  with start, end, speaker and text; those times come from the model and are less exact. The free
  tier costs nothing, but Google uses what you send to improve its products and human reviewers may
  read it, except for users in the EEA, Switzerland and the UK. With billing on it isn't used, and the
  price is about $0.30 an hour ($2 per million audio tokens in, $12 per million text tokens out).
- Deepgram ([keys](https://console.deepgram.com/)) gets the audio as the body of one request to
  `/v1/listen` with `model=nova-3`, `language=ar-EG`, `smart_format`, `utterances`, `diarize_model=latest`
  for speaker labels (`diarize=true` is deprecated), your terms as `keyterm` (up to 100) and
  `mip_opt_out=true`, which keeps the audio out of Deepgram's model training. Nova-3 has 17 Arabic
  codes, but its code-switching mode (`language=multi`) doesn't include Arabic, and with one language
  set it transcribes only that language, so English terms may come out in Arabic letters or be
  dropped. It can't detect Arabic, so auto-detect also sends `ar-EG`. There is $200 of free credit,
  then $0.0043 a minute ($0.26 an hour) with speaker labels included, and $0.0013 a minute more with
  key terms. Deepgram stores no transcripts.
- AssemblyAI ([dashboard](https://www.assemblyai.com/dashboard/home)) gets the audio through
  `/v2/upload`, then a transcript request with Universal-3.5 Pro (Universal-2 as the fallback),
  language detection expecting `ar` and `en` (how Universal-3.5 Pro follows switches between
  languages), `speaker_labels`, `speakers_expected` when you give the number (it is taken as exact)
  and your terms as `keyterms_prompt`. The app polls until it is done, then deletes the transcript,
  which also deletes the uploaded audio. After a cancel it deletes it at once or, if AssemblyAI
  refuses while the job runs, tries again every 30 seconds while the app is open. New accounts get
  $50 (up to 185 hours), then it costs $0.21 an hour, $0.02 more with speaker labels and $0.05 more
  with key terms. AssemblyAI may train on the audio; free accounts can't opt out, paid ones can under
  *Data controls*. Its data page says audio sent to the EU endpoint
  (`base_url = "https://api.eu.assemblyai.com"`) isn't used for training.
- Azure AI Speech ([portal](https://portal.azure.com/), *Keys and Endpoint* of the Speech resource)
  uses fast transcription: one multipart request to
  `https://<region>.api.cognitive.microsoft.com/speechtotext/transcriptions:transcribe?api-version=2025-10-15`
  with the key in `Ocp-Apim-Subscription-Key`, the audio, and a definition with `locales: ["ar-EG"]`,
  `diarization` (`maxSpeakers` is your number, or 10 for auto-detect; it must be 2 to 35) and
  `profanityFilterMode: "None"`. With one locale it transcribes that language, with several it picks
  one for the whole file, and its multilingual model has no Arabic, so there is no code-switching.
  Microsoft doesn't store audio or transcripts from fast transcription. It costs $0.36 an hour and
  isn't part of the free (F0) tier. The REST reference allows under 2 hours and 250 MB per request,
  while the how-to guide and the quotas page say under 5 hours and 500 MB, so the app sends parts of
  up to 115 minutes. Fast transcription runs in 22 regions, including `westeurope`, `northeurope`,
  `francecentral`, `italynorth` and `swedencentral`, but not `uaenorth` or `qatarcentral`. Phrase
  lists are off (`prompt = false`), because the language table lists them for `ar-SA` and `en-US`
  but not for `ar-EG`.

These details come from the providers' pages as they were on 25 September 2026: Gemini
[transcribe](https://ai.google.dev/gemini-api/docs/transcribe),
[Interactions API](https://ai.google.dev/gemini-api/docs/interactions) and
[reference](https://ai.google.dev/api/interactions-api), [files](https://ai.google.dev/gemini-api/docs/files),
[audio](https://ai.google.dev/gemini-api/docs/audio),
[structured output](https://ai.google.dev/gemini-api/docs/structured-output),
[models](https://ai.google.dev/gemini-api/docs/models), [pricing](https://ai.google.dev/gemini-api/docs/pricing),
[terms](https://ai.google.dev/gemini-api/terms) and [errors](https://ai.google.dev/gemini-api/docs/api-errors);
Deepgram [pre-recorded](https://developers.deepgram.com/docs/pre-recorded-audio),
[API reference](https://developers.deepgram.com/reference/speech-to-text/listen-pre-recorded),
[languages](https://developers.deepgram.com/docs/models-languages-overview),
[language detection](https://developers.deepgram.com/docs/language-detection),
[diarization](https://developers.deepgram.com/docs/diarization),
[utterances](https://developers.deepgram.com/docs/utterances),
[keyterm](https://developers.deepgram.com/docs/keyterm),
[training opt-out](https://developers.deepgram.com/docs/the-deepgram-model-improvement-partnership-program),
[errors](https://developers.deepgram.com/docs/errors) and [pricing](https://deepgram.com/pricing);
AssemblyAI [models](https://www.assemblyai.com/docs/pre-recorded-audio/select-the-speech-model),
[languages](https://www.assemblyai.com/docs/pre-recorded-audio/supported-languages),
[code switching](https://www.assemblyai.com/docs/pre-recorded-audio/code-switching),
[speaker labels](https://www.assemblyai.com/docs/pre-recorded-audio/label-speakers),
[key terms](https://www.assemblyai.com/docs/pre-recorded-audio/universal-3-5-pro/prompting), the API
reference for [upload](https://www.assemblyai.com/docs/pre-recorded-audio/api-reference/files/upload),
[submit](https://www.assemblyai.com/docs/pre-recorded-audio/api-reference/transcripts/submit) and
[delete](https://www.assemblyai.com/docs/pre-recorded-audio/api-reference/transcripts/delete),
[data and training](https://www.assemblyai.com/docs/data-retention-and-model-training),
[opt-out](https://www.assemblyai.com/docs/faq/how-to-opt-out-of-data-sharing-for-our-model-improvement-program),
[endpoints](https://www.assemblyai.com/docs/pre-recorded-audio/select-the-region),
[file limits](https://www.assemblyai.com/docs/faq/are-there-any-limits-on-file-size-or-file-duration-for-files-submitted-to-the-api),
[billing](https://www.assemblyai.com/docs/billing-and-pricing) and [pricing](https://www.assemblyai.com/pricing);
Azure [fast transcription](https://learn.microsoft.com/azure/ai-services/speech-service/fast-transcription-create),
[REST reference](https://learn.microsoft.com/rest/api/speechtotext/transcriptions/transcribe?view=rest-speechtotext-2025-10-15),
[diarization](https://learn.microsoft.com/azure/ai-services/speech-service/configure-language-identification-diarization),
[regions](https://learn.microsoft.com/azure/ai-services/speech-service/regions?tabs=stt),
[languages](https://learn.microsoft.com/azure/ai-services/speech-service/language-support?tabs=stt),
[phrase lists](https://learn.microsoft.com/azure/ai-services/speech-service/improve-accuracy-phrase-list),
[quotas](https://learn.microsoft.com/azure/ai-services/speech-service/speech-services-quotas-and-limits),
[data privacy](https://learn.microsoft.com/azure/ai-foundry/responsible-ai/speech-service/speech-to-text/data-privacy-security),
the `maxSpeakers` range in the
[SDK reference](https://learn.microsoft.com/python/api/azure-ai-transcription/azure.ai.transcription.models.transcriptiondiarizationoptions),
and the price from the [Azure Retail Prices API](https://prices.azure.com/api/retail/prices), because the
[pricing page](https://azure.microsoft.com/pricing/details/speech/) loads its prices with JavaScript. The
clients were tested against local stand-ins that follow these formats, not against the services.

Not verified: whether a Gemini language hint such as `ar-EG` would do better on code-switched speech
than detection, and what its free tier's limits are (AI Studio shows them); whether Deepgram's `keyterm`
works for Arabic (the page names Nova-3 but no languages) and what the "pricing impacts" of
`mip_opt_out` in its API reference are (the program page names none); whether AssemblyAI deletes a
transcript that is still processing, and whether a key works on its EU endpoint without changes; the
real limit per Azure request (2 or 5 hours) and how English words come out with the `ar-EG` locale.

### API keys

Enter them in *Settings → Hosted services*. Each service has a row there, and its key form opens
only when you choose *Add key* (or *Change*, once a key is saved). Keys are saved to
`app_data/secrets.json` (file mode 600, ignored by git). `ELEVENLABS_API_KEY` or
`SPEECHMATICS_API_KEY` set in the environment takes precedence.

ElevenLabs ([keys](https://elevenlabs.io/app/settings/api-keys)) gives about 4.5 h a month free,
then charges $0.22/h. It may use your audio for training unless you opt out in your profile, under
*Terms and privacy*, then *Data use*. The app sends `diarize`, `num_speakers` (as a maximum),
`language_code` (unless the language is set to detect), and your vocabulary as `keyterms`, each term
up to 5 words; requests with key terms cost about 20% more. With `delete_after`, it deletes the
transcript from your ElevenLabs history once it has been fetched.

Speechmatics ([keys](https://portal.speechmatics.com/settings/api-keys)) gives $100 of free credit
(about 250 h with the enhanced model), then charges $0.40/h. It doesn't train on your audio unless
you opt in and keeps batch data for 7 days; the app deletes the job as soon as the transcript is
fetched. Batch jobs can't be told how many speakers there are, so `speaker_sensitivity` (0 to 1)
sets how readily it splits voices. The default host is the EU region (`eu1`); `us1` and `au1` also
work. Whether the free plan includes the `ar_en` pack isn't documented, and a 403 error would say
it doesn't.

The API details were taken from the official documentation on 25 September 2026. The hosted modes
were tested against a local stand-in for each API (request fields, parsing, cancel, delete), not
against the real services, because no keys were available and no audio was to be uploaded.

### OpenAI, Groq and Mistral

The three have OpenAI-style `/audio/transcriptions` endpoints and share one client,
`app/hosted_openai.py`. Keys come from [OpenAI](https://platform.openai.com/api-keys),
[Groq](https://console.groq.com/keys) and [Mistral](https://console.mistral.ai/api-keys), or from
`OPENAI_API_KEY`, `GROQ_API_KEY` and `MISTRAL_API_KEY` in the environment.

The upload is the recording as Opus in WebM at 32 kbps (about 14 MB an hour instead of 50 MB for the
FLAC), encoded with PyAV, whose FFmpeg has the Opus and MP3 encoders; `upload_format` can also be
`ogg`, `mp3` or `flac`. A recording longer than one request may be (`max_part_mb`, `max_part_s`) is
cut at the quietest moment of the last two minutes before the limit, each part goes in its own
request, and its times get the part's start added. A part that comes out larger than planned is cut
in two again, and stretches that never get louder than -60 dBFS aren't sent. After a 429 with a
Retry-After of a minute or less, a server error or a dropped connection, a part is sent again, five
times in all; a used-up quota fails at once. Cancel works during an upload and between parts. Unlike
ElevenLabs and Speechmatics, none of the three leaves a stored job or transcript that the app could
delete afterwards.

- OpenAI uses `gpt-transcribe` ($0.27/h), which takes `languages[]` (the app sends `ar` and
  `en`) and your terms as `keywords[]`. It returns text without times, as do `gpt-4o-transcribe`
  ($0.36/h) and `gpt-4o-mini-transcribe` ($0.18/h), which get the terms as `prompt`; so these are sent
  one stretch of 10 to 25 s at a time (`piece_s`), and each stretch becomes a line. That is 150 to
  360 requests an hour of audio, one after another. With speaker labels on, the app uses
  `gpt-4o-transcribe-diarize` ($0.36/h, `response_format = diarized_json`, `chunking_strategy =
  auto`), which takes no prompt and can't be told the number of people. It gets parts of up to 10
  minutes, because a Tier 1 account (the first paid one) takes 10,000 tokens a minute for this model
  and gpt-4o-transcribe; the 4o models also stop at 2,000 output tokens, and a part whose reply
  reaches that limit is sent again in halves. Each later part is sent 3 to 8 s clips of up to four voices heard so far
  (`known_speaker_names[]` and `known_speaker_references[]` as data URLs), and a voice it recognises
  keeps its number; a fifth voice, or one it doesn't match, gets a new number, so merge those in the
  transcript. `whisper-1` ($0.36/h) returns segments with times and gets the Egyptian style hint as
  for Groq (not measured with it). With `diarize_model = ""`, labels come from the speaker model on this
  computer instead.
  There is no free tier. OpenAI doesn't train on API data, and for transcriptions it keeps no
  abuse-monitoring logs and no application state.
- Groq runs `whisper-large-v3` ($0.111/h; `whisper-large-v3-turbo` costs $0.04/h but is weaker
  on Arabic) with `response_format = verbose_json`, segment timestamps and `language`. The `prompt` is
  the Egyptian style hint that took local large-v3 from 47% to 34% WER on ArzEn, followed by your
  terms, cut to about 200 characters because Whisper prompts are limited to 224 tokens; with the
  language set to English the hint is left out. Segments Whisper itself marks as silence
  (`no_speech_prob` over 0.6 with `avg_logprob` under -1) are dropped. The free plan allows 20
  requests a minute, 2 h of audio an hour, 8 h a day and 25 MB per file (100 MB on the developer
  plan), so parts stay under 24 MB. Groq has no speaker labels; they come from the speaker model on this
  computer. It keeps no request data by default, but may log requests for up to 30 days to look into
  errors or abuse.
- Mistral runs `voxtral-mini-2602` (Voxtral Mini Transcribe 2, $0.18/h) with
  `timestamp_granularities = segment`, `diarize` when labels are on, and up to 100 terms as
  `context_bias`. Its docs say timestamps can't be combined with `language`, so the language is always
  detected, and that context bias is tuned for English. Phrases are sent with underscores for
  spaces, as in the docs' examples (whose replies keep the underscores), and get their spaces back in
  the text. Its limits page says 60 minutes per request and its transcription FAQ about 3 hours, so
  parts are kept to 58 minutes; each part has its own speaker numbers. Mistral may use API data to
  improve its models unless *Anonymous improvement data* is switched off (*Admin*, then *Privacy*).

Speaker labels for a model without them (Groq, or OpenAI with `diarize_model = ""`) are made on this
computer: when labels are on and a speaker model is downloaded, the app runs the voice
step of the local models before uploading, with the speaker model in use ([speaker
models](#speaker-models)). It runs in the model process (`app/worker.py --speaker-timeline`, which
prints the timeline as JSON), and each line gets the speaker of most windows within it, so a line
that spans a change of speaker goes to whoever talks most in it. Run once with TitaNet-small on six
public Perle clips joined together, the step took 1.3 s and gave each clip its own speaker.

Checked on 25 September 2026 in the official docs:
[OpenAI's speech-to-text guide](https://developers.openai.com/api/docs/guides/speech-to-text), the
model pages for
[gpt-transcribe](https://developers.openai.com/api/docs/models/gpt-transcribe),
[gpt-4o-transcribe](https://developers.openai.com/api/docs/models/gpt-4o-transcribe),
[gpt-4o-mini-transcribe](https://developers.openai.com/api/docs/models/gpt-4o-mini-transcribe),
[gpt-4o-transcribe-diarize](https://developers.openai.com/api/docs/models/gpt-4o-transcribe-diarize)
and [whisper-1](https://developers.openai.com/api/docs/models/whisper-1),
[pricing](https://developers.openai.com/api/docs/pricing),
[data use](https://developers.openai.com/api/docs/guides/your-data) and
[error codes](https://developers.openai.com/api/docs/guides/error-codes). The API reference pages
didn't load for the fetch tool (platform.openai.com answered 403, and the developers.openai.com page
showed only the examples), so the parameter rules and reply fields come from the
[request](https://github.com/openai/openai-python/blob/main/src/openai/types/audio/transcription_create_params.py)
and reply types in OpenAI's Python SDK, which are generated from its API spec. Groq's
[speech-to-text](https://console.groq.com/docs/speech-to-text),
[API reference](https://console.groq.com/docs/api-reference),
[rate limits](https://console.groq.com/docs/rate-limits) and
[data](https://console.groq.com/docs/your-data) pages. Mistral's
[offline transcription](https://docs.mistral.ai/studio/audio/speech_to_text/offline_transcription)
(with its source in [platform-docs-public](https://github.com/mistralai/platform-docs-public) for the
example requests and replies), [overview](https://docs.mistral.ai/studio/audio/speech_to_text),
[API reference](https://docs.mistral.ai/api/endpoint/audio/transcriptions),
[models](https://docs.mistral.ai/getting-started/models/models_overview/),
[price](https://docs.mistral.ai/models/voxtral-mini-transcribe-26-02),
[limits](https://docs.mistral.ai/resources/known-limitations),
[free mode](https://docs.mistral.ai/getting-started/quickstarts/studio/activate-and-generate-api-key)
and [training opt-out](https://help.mistral.ai/en/articles/455207-can-i-opt-out-of-my-input-or-output-data-being-used-for-training).

Not verified: how long a request the 4o models take (only the 2,000 output tokens are
documented; users report about 1,400 to 1,500 s), how many tokens a minute of audio counts for
against the per-minute limit, whether the 2,000 tokens apply per chunk or per request with
`chunking_strategy = auto`, whether the diarize model takes WebM clips as known
speakers (the guide says any upload format; its example is WAV) and how well it matches them, how
many keywords gpt-transcribe takes, whether Groq trains on API data (its data page doesn't say),
which of Mistral's two length limits holds, whether it takes phrases with spaces as context bias,
its error format, whether its free mode includes Voxtral, and the OpenAI key page link (the site
couldn't be fetched). None of the three was measured on Egyptian speech by the project, and the clients were
tested only against local stand-ins (`tests/test_providers_openai.py`: request fields, the file sent,
parts and time offsets, speaker numbers across parts, errors 401, 413 and 429, retries, cancel, and
the speaker step with a stand-in model process).

## Privacy

- The server listens on this computer only: the app doesn't start if `[server] host` names an address that other
  computers can reach, and says why. It answers only requests addressed to 127.0.0.1, and refuses changes that
  don't carry the app's own header, so other websites open in the same browser can't use it. It also refuses every
  request that the browser marks as another site's, so such a website can't play a recording either. A link to the
  page itself still opens it.
- The page runs only the app's own scripts and connects only to the app: its Content-Security-Policy tells the
  browser so ([the threat model](17-threat-model.md#the-local-server-and-its-page)).
- Every request for data needs a secret that only your own window has. The app makes a new one each time it starts,
  on a new port, and keeps it in `session.key` in the data folder, a file that only your account can read (on
  Windows, the data folder's own permissions keep it, as they keep `secrets.json` and the transcripts). So other
  programs on the computer, those of other user accounts included, can't use the app. The desktop window gets the
  secret from the app. A browser window is let in by the page the app opens, `open-sedjem.html` in the data folder,
  with a browser profile of the app's own when Edge, Chrome, Chromium or Brave is installed. The secret stops working
  when the app stops: a window opened at the address alone, or one from before the app restarted, says how to open
  Sedjem instead. The page's preferences, such as the theme and the library's order, are kept in `page.json` in the
  data folder.
- With local models, the recording and its transcript never leave the computer, unless you pick a paired computer
  under *Run on*: then the recording goes to that computer alone, over the local network and encrypted, and is deleted
  there once the transcript is back. Other computers can send recordings here only after *Run jobs for other computers*
  is turned on, which opens a port of its own that answers only private addresses
  ([running jobs on another computer](15-remote-runs.md)).
- Checking or adding a model from Hugging Face asks huggingface.co for that model's details and
  files, and nothing else.
- Checking or adding a YouTube link asks YouTube, through yt-dlp, for that video or playlist and its
  streams and captions, and nothing else. A link is rebuilt from the video or playlist id before it is
  read, and only YouTube's own pages are read. The videos and their transcripts stay on the computer;
  with a hosted model, the sound of each video without captions is uploaded after the same
  confirmation as a recording.
- Checking or adding a Google Drive link asks Google Drive, through yt-dlp, for that file's details and
  download, and nothing else. A link is rebuilt from the file id before it is read, nothing signs in to
  Google, and a file is downloaded only from Drive's own hosts. A folder's link asks `drive.google.com` for
  the folder's page (its name, and each file's name, type and id) and follows no redirect; each file picked
  is then read and downloaded as a file's link is. The files and their transcripts stay on the computer;
  with a hosted model, each file's sound is uploaded after the same confirmation as a recording.
- A video added with *Stream it from YouTube* has only its sound on the computer. Only when you play it
  on its page does the page load YouTube's player from `www.youtube-nocookie.com`, and the player load
  the video from Google's servers, which see the computer's IP address and which video plays; YouTube
  may keep data in the browser, as on its own site. The page reads only the messages of that player,
  and its Content-Security-Policy lets it show no other site in a frame.
- With hosted models, the recording is uploaded only when you pick one and also tick "Upload this
  recording to …". The server checks this again, including for re-runs. Keys go only to their own
  service.
- Checking for updates asks GitHub's API about this repository's releases and tested commits, once a
  day when the first-start question was answered with yes, or when *Check now* is clicked. GitHub sees
  the IP address and, for some checks, the commit that is running ([updates](12-updates.md)).
- Anonymous usage counts go to Aptabase, in its EU region in Germany, about six times a month: once
  for a new install; once a month with the kind of install, some settings (the update channel and
  check, the default language, the speaker model, the graphics card switch, assistants' saving), the
  computer in broad ranges (the makers of the processor and graphics card, the graphics memory, the
  memory, threads, power profile and free disk space), the size of the library, and which models are
  downloaded and which hosted services have a key (whether there is one, never the key); and once for
  each week of use with the days used and the starts, how many runs there were by model, service,
  speaker model, length, language and device, with their minutes of audio and processing, the
  failures and cancels, and how many exports, copies, compares, edits, YouTube videos, downloads and
  assistant requests. Each event also names the system and its version, the language and region set
  on it, and the versions of Sedjem and Python. No recording, transcript, title, name, file name, path,
  link, key, error message or anything an assistant asked is sent, and no identifier. Aptabase sees
  the IP address; by its terms it uses it only in memory, for the country and region and a daily
  pseudonymous hash, and doesn't store it. The counts are on by default, but nothing is sent before
  the first-start dialog has said so; its switch, the one in *Settings → About*, `DO_NOT_TRACK=1` or
  `SEDJEM_NO_USAGE=1` turns them off ([usage counts](13-usage-counts.md)).
- An assistant connected over MCP reads the transcripts that *Settings → Assistants* lets it see, and
  what it reads goes to the assistant's model, usually on its maker's servers. It never gets the
  audio, the keys or the settings ([assistants](11-assistants.md)). Assistants can also connect over HTTP on this
  computer, when that is switched on and with a token ([over HTTP](11-assistants.md#over-http)).
- Everything the app stores (audio, transcripts, logs, keys) is in `app_data/`, which git ignores.
  Deleting a transcription in the app removes its folder, and deleting `app_data/` removes
  everything.
- The details kept with each transcription name this computer's maker and model, operating system,
  processor, memory and graphics cards. They are only shown to you and written into your exports
  (all but SRT; add `?details=0` to an export's address to leave them out). Nothing sends them anywhere;
  the usage counts have their own, coarser view of the computer, described above.

## Speed

The app estimates the time from each model's measured speed (`rtf` in the config) and multiplies it
by 3.5 in power-saver mode. On Linux the top bar shows the power profile, *Settings → Speed*
switches it, and `performance_while_running = true` switches it automatically while local jobs run.
Local jobs run one at a time. Hosted jobs have their own queue and don't wait for a local one.

### Processor threads

*Settings → Speed* shows how many of the computer's processor threads a local model gets, such as "3 of 4". Until
you change it, that is one fewer than the computer has, and 10 at most:

| The computer has | The model gets |
|---|---|
| 1 or 2 | 1 |
| 4 | 3 |
| 8 | 7 |
| 11 or more | 10 |

One thread stays free because a Cohere model that uses all of them slows down a lot when another program is at work.
With more threads than the computer has, it is several times slower: on 8 threads of the test laptop, a 30-second
clip took 13 to 17 s with 10 threads, and 3 to 4 s with 7 (Cohere Transcribe 2 Nano on the processor). For Whisper
the number matters much less: on a laptop with 4 threads, Whisper medium took 85 to 88 s for that clip with 10
threads, and 76 to 93 s with 3.

A number you choose in *Settings*, or set as `threads` under `[local]` in your own `app_data/config.toml`, is used
as it is, but never more than the computer has. The step that tells the speakers apart uses the same number, but
four at most. A job's details show the number its model got. A job sent to [another computer](15-remote-runs.md) gets that
computer's number.

On Linux, only the processors that Sedjem may use are counted, so `taskset` and a container with its own set of
processors are followed. A container's limit on processor time isn't.

## Files

| Path | Role |
|---|---|
| `app.sh`, `app.cmd` | launchers for Linux and Windows |
| `app/config.toml` | settings and model definitions |
| `app/server.py` | web server and JSON API (Python standard library) |
| `app/jobs.py` | job folders; the prepare (PyAV conversion), queue and run steps; cancel; re-run |
| `app/video.py` | the job page's `video.mp4`: copied or converted to H.264 and AAC, or to VP9 and Opus, or skipped with the reason |
| `app/engines.py` | local runs (`app/worker.py` running `transcribe.py --progress-file`), and the ElevenLabs and Speechmatics clients |
| `app/hosted_more.py` | the Gemini, Deepgram, AssemblyAI and Azure Speech clients, and cutting long recordings at pauses |
| `app/downloads.py` | model downloads, resumable and checked against the pinned size and SHA-256 |
| `app/hosted_openai.py` | the OpenAI, Groq and Mistral clients: the Opus upload, parts cut at pauses, speaker numbers across parts, labels from the speaker model |
| `app/hub.py` | models added from Hugging Face: links, the API, GGUF headers, conversion, `models.json` |
| `app/youtube.py` | YouTube links with yt-dlp: reading a link, choosing the streams (only the sound, for a video streamed from YouTube), joining them into `video.mp4` with PyAV, captions made by people as transcripts |
| `app/drive.py` | Google Drive links: a file's link read and the file itself downloaded with yt-dlp's Drive extractor; a folder's audio and video files listed from Drive's embedded folder view, read with `html.parser`, in natural name order |
| `app/courses.py` | the courses folder: each lecture's Markdown and SRT files, and `course.md` |
| `app/desktop.py`, `app/selftest.py` | the desktop window and the installation check ([desktop app](10-desktop.md)) |
| `app/background.py`, `app/tray_windows.py`, `app/tray_linux.py`, `app/startup.py` | the desktop app in the tray: what closing the window does and which notifications show, the icon with its menu and notifications on Windows and on Linux, and the start-up entry ([the tray](10-desktop.md#the-tray)) |
| `app/updates.py` | checking GitHub for a newer version, *Update now* and the restart ([updates](12-updates.md)) |
| `app/usage.py` | the anonymous usage counts and their sending to Aptabase ([usage counts](13-usage-counts.md)) |
| `app/mcp.py`, `app/mcp_http.py`, `app/assistants.py` | the MCP server for assistants, over standard input and output and over HTTP on this computer; what assistants may see and do, their settings and the log ([assistants](11-assistants.md)) |
| `app/transcript.py` | lines from words, and the exports |
| `app/compare.py` | transcriptions of one recording: grouping them, their main transcript and labels, lining them up by time, and combining them into a new version |
| `app/report.py` | the details of each transcription: what a job records, and how the page and the exports word it |
| `app/remote.py` | running jobs on another computer: pairing, the serving side's HTTPS server, sending a job and collecting its transcript ([running jobs on another computer](15-remote-runs.md)) |
| `recordings.py` | the formats that Sedjem takes, and the one place that opens a recording (PyAV), for the app and for `transcribe.py` |
| `sysinfo.py` | this computer and a recording's format (PyAV), for the details and `transcribe.py`'s `.meta.json` |
| `style_hint.py` | Whisper large-v3's Egyptian style hint, which the app adds before a job's terms. It loads no speech engine, so the engines stay in the model process |
| `app/static/` | the interface (HTML, CSS and JavaScript, no build step) |
| `tests/` | unit tests: helpers, the API parsers, the HTTP API against mock services, downloads, paths, the speaker models, the details, the video (on short clips made by `tests/media.py`), and the forced-alignment path. `RUN_MODEL_TESTS=1` also runs whisper-medium on a public clip |

Run the tests with `.venv/bin/python -m unittest discover -s tests -v`.

## API for scripts

Every request needs the header `X-Sedjem-Token` with the secret in `session.key` in the data folder, and every change
also needs the header `X-Sedjem: 1`. The app's port is in `port` in the data folder. The secret is new each time the
app starts, and so is the port, unless `--port` or `[server] port` names one. `GET /api/ping` needs neither header: it
says only whether Sedjem answers. A request that a browser marks as another website's (`Sec-Fetch-Site: cross-site` or
`same-site`) or as asked ahead (`Sec-Purpose`) is refused; a script sends no such headers.

| Call | What |
|---|---|
| `GET /api/prefs`, `PATCH /api/prefs` | the page's preferences (theme, the library's order, the video size, the YouTube form's choice to download or stream the video, the update notices), kept in `page.json` in the data folder; PATCH takes `{name: text, or null to forget it}` |
| `GET /api/status` | models (ready, or what's missing), defaults, power profile, free space, and in `usage` the state of the usage counts ([usage counts](13-usage-counts.md)) |
| `POST /api/settings` with `{"usage_counts": …}` | the usage counts on (`true`) or off (`false`) |
| `POST /api/settings` with `{"start_at_sign_in": …}`, `{"notifications": …}` or `{"close_to_tray": …}` | the switches of *Settings → Desktop*, each `true` or `false`; start at sign-in writes or removes the start-up entry before the answer, and when that fails the answer is 500 with the reason and the setting stays as it was. `GET /api/status` gives in `background` whether a tray and the start-up entry exist now, or `null` in a browser and with `--server` |
| `POST /api/show` with `{}` or `{"job": id}` | the desktop app shows its window, also one hidden in the tray, at that transcription when one of the library's ids is given (any other id is refused). The answer's `shown` says whether a window is in front now: `false` in a browser, with `--server`, and for a browser tab, which Sedjem can't see. A second start of Sedjem asks this of the copy that runs ([the tray](10-desktop.md#the-tray)) |
| `POST /api/quit/question`, `POST /api/quit` | the question of the tray's *Quit*: `GET /api/jobs` says in `quit_question` that one waits, and in `served` how many jobs for other computers run or wait here; `{"ask": true}` goes to the first page that takes it, which asks and then quits |
| `POST /api/settings` with `{"default_model": …}` | the model a new transcription starts with, as in *Settings → Models*: one of the `id`s that `GET /api/status` lists under `models`, or `null` for `[defaults] model`. `GET /api/status` gives the one in use as `defaults.model`, and a job that names no model gets it |
| `POST /api/settings` with `{"speaker_model": …}` | the speaker model chosen in *Settings → Models*, one of the `id`s that `GET /api/status` lists under `speaker_models` with their downloads, the one chosen and the one used |
| `POST /api/jobs?model=&speakers=&language=&prompt=&title=&name=&modified=&confirm_upload=` | the body is the file; `modified` is the file's modified time in milliseconds, kept as the recording's date when its tags have none |
| `POST /api/jobs` with JSON `{"path": …, "model": …, …}` | a file on this computer, read in place |
| `POST /api/jobs?…&course_title=&course_index=&course_count=&course=` | an uploaded file that is one of several added together as a course: its number among them, how many there are and the course's name; the first one's answer gives the course's `id` in `course`, which the others send as `course` |
| `POST /api/local/inspect` with `{"path": …}`, `{"paths": […]}` or `{"names": […], "folders": …}` | a file's path: the file, as `POST /api/probe` gives it, with `"kind": "file"`; paths whose recordings are all directly in one folder, with no folder among the paths: that folder's listing (`"kind": "folder"`, as below), with `"picked"`, the ids of the entries picked, unless the folder can't be listed or a picked file is past its first 300, when they are paths picked together as below; a folder's full path (`"kind": "folder"`): its name, its real `path`, its recordings in natural name order, each with its real path as `id`, `name`, `title`, `index` and `size`, and in `skipped` how many subfolders (`folders`), other files (`files`) and links to files outside it (`links`) were left out, with `"cut": true` when there were more than 300; paths picked together, or the names of files to upload (`"kind": "files"`), listed in the same way, with the course's suggested name as `title` |
| `POST /api/local` with `{"path": …, "entries": […], "model": …, …}` or `{"paths": […], "title": …, …}` | one transcription for each recording of a folder (all of them without `entries`, which are their real paths), or for each of the paths, read in place and queued in the list's order with the folder, or the files, as their `course` (`id`, `title`, `count`, `index`, and `local`: `"folder"` with the folder's real `path`, or `"files"`); paths without a `title` whose recordings are all directly in one folder are that folder's course, as `{"path", "entries"}` with those files; paths with a `title` are a course of files picked together with that name; takes `run_on` and `confirm_send` as `POST /api/jobs` does |
| `"assistant": "<name>"` in `POST /api/jobs`, `POST /api/link/inspect`, `POST /api/link` and `POST /api/jobs/<id>/cancel` | a request from the MCP server for an assistant: held to the rules the user set in *Settings → Assistants*, and each job it starts has `"assistant": {"client": "<name>"}` ([starting transcriptions](11-assistants.md#starting-transcriptions)) |
| `GET /api/assistants`, `POST /api/settings` with `{"mcp_http": true}`, `POST /api/assistants/http/token` with `{"new": false}` | what *Settings → Assistants* shows, with the connection over HTTP in `http` (`on`, `listening`, `error`, why it isn't listening, `fix`, the kind of that reason: `"program"`, `"port"` or `"token"`, `url`, and `snippets`, the settings for the assistants); that connection on or off, and sent again while it is on, the port is tried again; and its token, or with `true` a new one in its place ([over HTTP](11-assistants.md#over-http)) |
| `GET /api/jobs`, `GET /api/jobs/<id>` | the list, newest first, each with `changed` (when its latest version was saved, else when it finished or was added) and `recorded` (when the recording was made, else when it was added); one job with its lines (partial while it runs), its `details`, and the same as the labelled `detail_groups` the page shows |
| `PATCH /api/jobs/<id>` | `title`, `speaker_names`, `lines`, or `merge: {from, into}`; with `base_version`, 409 and no change when that isn't the latest version |
| `POST /api/jobs/<id>/cancel`, `POST /api/jobs/<id>/rerun`, `DELETE /api/jobs/<id>` | `rerun` makes a new job on the same audio; when a job has no audio yet, as when its download or its reading failed, it starts that job again |
| `POST /api/jobs/<id>/branch` with `{"version": …, "name": …}` | a branch: a new transcript of the recording that starts as that version |
| `POST /api/jobs/<id>/main` with `{"main": true}` | the recording's main transcript (`false` unmarks it) |
| `GET /api/jobs/<id>/audio`, `GET /api/jobs/<id>/export/{txt,srt,vtt,md,json}` | `?details=0` leaves the details out of an export |
| `POST /api/export` with `{"ids": […], "format": …}` | many transcripts at once, in the order given: a zip with a file for each; with `"combined": true`, one file (`txt`, `md` or `json`); with `"as": "files"`, the files as JSON for *Into a folder*: `path`, `text`, and `other`, the name to use when `path` is taken in the folder (a folder course's lecture, which is flat and has its recording's name), else `null`. Each file's name has the model in brackets, except a folder course's lecture in `"as": "files"`, which has it only in `other`. Transcriptions without a transcript are left out |
| `GET /api/jobs/<id>/video` | the job's `video.mp4`, when its `video` field (`{"width", "height"}`) is set; both media calls answer byte ranges |
| `POST /api/link/inspect` with `{"url": …}` | a YouTube video or playlist: its videos in order, their lengths, and which have captions made by people; a Google Drive file: its name and length; or a Drive folder (`"kind": "folder"`): its name, its audio and video files in natural name order, each with its `name`, `title`, `index` and `type`, and in `skipped` how many subfolders (`folders`) and other files (`files`) were left out, with `"cut": true` when there were more than 300 (`"site"` says which site). `POST /api/youtube/inspect`, its name before Drive links, does the same |
| `POST /api/link` with `{"url": …, "model": …, "entries": […], "captions": true, "stream": false, …}` | one transcription per video (all of them without `entries`), queued in playlist order, one for a Drive file, or one for each file of a Drive folder (all of them without `entries`), queued in the folder's order with the folder as their `course` (`id`, `title`, `url`, `count`, `index`); with `"stream": true`, each YouTube video downloads only the sound, and its job has `"stream": true` so that its page plays the video from YouTube. A Drive job has `drive_id`, and ignores `captions` and `stream`. `POST /api/youtube` does the same |
| `POST /api/open-folder` with `{"job": <id>}` | shows the folder a YouTube transcription's files are in |
| `POST /api/jobs` with `run_on` and `confirm_send`, `GET /api/remote` and the rest of `/api/remote/` | a transcription on a paired computer, and the pairing ([running jobs on another computer](15-remote-runs.md#for-scripts)) |
| `GET /api/updates`, `POST /api/updates/check`, `/settings`, `/skip`, `/install` | *Settings → Updates*: the state, *Check now*, the switch and channel, *Skip this version*, *Update now* ([updates](12-updates.md)) |

## Limits

- Local transcription runs on the CPU. On the test meetings, with speaker labels, an hour of audio
  took about 16 minutes with Cohere and 32 with whisper-medium in performance mode (9–19 and 18–47
  from one meeting to another), and several times longer in power-saver mode.
- Speaker labels on a meeting of two or three people put about 8–9% of words on the wrong person
  ([speaker labels](04-speaker-labels.md)). Use rename and merge to fix what matters.
- The transcripts are drafts. On the test meetings, the local models differ from ElevenLabs on
  44–49% of words ([results](03-results.md#real-meetings)).
- Stereo recordings are mixed down to mono, so a call recorded with one person per channel doesn't
  get labels from the channels.
