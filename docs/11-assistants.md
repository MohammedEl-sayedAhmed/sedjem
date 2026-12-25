# Assistants (MCP)

Sedjem can answer assistants such as Claude Desktop, Claude Code, Cursor and VS Code over the Model
Context Protocol (MCP). An assistant connected to it can list, search and read the transcriptions and
the courses, so a question like "summarize lecture 3 of Prompt Engineering", "quiz me on lectures 5 to
8", "where did the teacher explain tokenizers?" or "what did we decide in yesterday's sprint planning?"
is answered from the transcripts, pointing to the lecture and to the moment in the video. Nothing has to
be copied by hand.

When saving is turned on in *Settings → Assistants* (it is off by default), an assistant can also save a
corrected version of a transcript, when the user asks for that change and agrees to it ([saving a
version](#saving-a-version)). Nothing it does deletes anything: every earlier version stays. When the user turns
it on, an assistant can also start transcriptions of YouTube and Google Drive links and of recordings in the
folders the user chose, follow them and cancel them, while Sedjem is open ([starting
transcriptions](#starting-transcriptions)).

Most assistants start Sedjem's server themselves. One that connects to an address instead can use Sedjem over HTTP on
the same computer, when the user turns that on ([over HTTP](#over-http)). ChatGPT is planned later
([issue #10](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/10)).

## How it works

The assistant starts Sedjem's MCP server itself and talks to it over the server's standard input and
output, the way MCP's stdio transport works. In the desktop build the server is the same program,
started as `Sedjem --mcp`. From source it is `python -P -m app.mcp`, with the project folder on
`PYTHONPATH`. ([Over HTTP](#over-http) has what differs there.) Either way:

- It reads the data folder directly, so it works while the app is closed, and it opens no network port. The tools
  that start, follow and cancel transcriptions are the exception: the app runs the transcriptions, so these tools
  ask the running app, over its own local API ([how they reach the app](#how-they-reach-the-app)).
- It reads the same data folder as the app. When the app runs on another folder (`SEDJEM_HOME`), the
  connection snippets pass that folder on.
- It changes nothing in the data folder apart from adding to the log of what assistants asked, and,
  while saving is turned on, the versions an assistant saves with `save_version`, each a new version of
  a transcript.
- It is written with Python's standard library only, so the desktop build doesn't grow. It speaks both
  versions of the protocol in use: the one where a connection starts with a handshake (2024-11-05 to
  2025-11-25), and the one where every request carries its own version (2026-07-28).

## Connect an assistant

*Settings → Assistants → Connect an assistant* shows the configuration for each assistant, made for
the installation it is shown in (the path of the Sedjem program, or of the Python and project folder
when run from source), with a *Copy* button. Paste it where the assistant expects it, then restart the
assistant or reload its servers. When Sedjem moves to another folder, copy the snippet again. Claude Code needs
[one more command](#claude-code) then.

### Claude Desktop

Claude Desktop reads `claude_desktop_config.json`: `%APPDATA%\Claude\claude_desktop_config.json` on
Windows and `~/Library/Application Support/Claude/claude_desktop_config.json` on macOS (the app shows
`~/.config/Claude/claude_desktop_config.json` on Linux). *Settings → Developer → Edit Config* in Claude
Desktop opens it. If the file already has an `mcpServers` section, add the `sedjem` entry to it. With
the desktop build on Windows the snippet looks like this:

```json
{
  "mcpServers": {
    "sedjem": {
      "command": "C:\\path\\to\\Sedjem.exe",
      "args": ["--mcp"]
    }
  }
}
```

From source, the command is the project's Python and the project folder goes on `PYTHONPATH`:

```json
{
  "mcpServers": {
    "sedjem": {
      "command": "/path/to/sedjem/.venv/bin/python",
      "args": ["-P", "-m", "app.mcp"],
      "env": {"PYTHONPATH": "/path/to/sedjem"}
    }
  }
}
```

`-P` keeps the folder Claude Desktop starts the server in off Python's import path, so nothing there
can stand in for Sedjem's own code.

### Claude Code

The snippet is a command to run once in a terminal:

```sh
claude mcp add --scope user sedjem -- /path/to/Sedjem --mcp
claude mcp list        # sedjem should be listed as connected
```

Claude Code refuses a name that it has already. When `sedjem` is set up there, remove it before you run a new command:

```sh
claude mcp remove --scope user sedjem
```

`--scope user` makes Sedjem available in every project. Inside Claude Code, `/mcp` shows the server and
its tools, and the prompts below are slash commands such as `/mcp__sedjem__summarize`.

### Cursor

Cursor reads `~/.cursor/mcp.json` for every project, or `.cursor/mcp.json` inside one project. The
snippet has the same `mcpServers` form as Claude Desktop's.

### VS Code

VS Code reads `.vscode/mcp.json` in a folder, or the user's `mcp.json` (the command *MCP: Open User
Configuration* opens it). Its form has `servers` at the top and says the server uses stdio:

```json
{
  "servers": {
    "sedjem": {
      "type": "stdio",
      "command": "/path/to/Sedjem",
      "args": ["--mcp"]
    }
  }
}
```

The tools are used by Copilot Chat in agent mode.

### Over HTTP

Some assistants connect to an address instead of starting a program. For them Sedjem can answer over HTTP on this
computer, at `http://127.0.0.1:8767/mcp`. It is off by default. The settings above are the better choice where they
work, since they need no token and also work while Sedjem is closed.

To set it up:

1. Turn on *Let assistants connect over HTTP* in *Settings → Assistants*, under *Connect an assistant*.
2. Press *Copy* next to the setting for Claude Code, Cursor or VS Code.
3. Put the setting where the line above it says. It takes the place of the assistant's setting from above. In Claude
   Code, remove that one first with `claude mcp remove --scope user sedjem`.
4. Restart the assistant, or reload its servers.

| Assistant | The setting | Where the token is kept |
|---|---|---|
| Claude Code | a command, `claude mcp add --transport http …` | in Claude Code's own settings, and in the terminal's history |
| Cursor | an entry with `url` and `headers` in `mcp.json` | in that file |
| VS Code | an entry with `"type": "http"` in `mcp.json` | in VS Code, which asks for it once; the file doesn't hold it |

Claude Desktop can't use this. Its connectors over HTTP start from its maker's servers, which can't reach an address on
this computer, so it keeps its setting above.

The connection works while Sedjem is open, and the tray is enough. The address stays the same after Sedjem was closed
and opened again, so an assistant is set up once. The tools, the switches, what is hidden and the log are the same as
over standard input and output, because the same code answers.

#### The token

Each request needs a token, which Sedjem makes when the connection is first turned on. It is 32 random bytes, kept in
`secrets.json` in the data folder next to the API keys. Settings shows it only after *Show*, and *Copy* puts it into a
copied setting. *Make a new token* replaces it at once, and every assistant that connects over HTTP then needs the new
one. All of them share the one token.

Whoever has the token can do what the switches let assistants do, from this computer and while Sedjem is open. On a
computer that other people sign in to, keep this connection off. While Sedjem is closed, a program of another account
can take the port and get the token from an assistant that connects.

On Linux, other accounts can by default read the arguments of a running command, so they can see the token for the
moment that the command for Claude Code runs.

#### After a new token

The old token stops working at once, also for a request that is still being answered. Give the new one to each assistant
that connects over HTTP:

- Claude Code: run `claude mcp remove --scope user sedjem`, then copy its setting again and run it.
- Cursor: copy its setting again, and put it in place of the old one.
- VS Code: it keeps the old token and doesn't ask for the new one. It says "Dynamic Client Registration not supported"
  and asks for an OAuth client ID, which Sedjem doesn't use. Press *Cancel* until it stops. Then open its `mcp.json`,
  point at the stars after `"sedjem-token"`, press *Edit* and paste the new token. Last, run *MCP: List Servers*, choose
  `sedjem` and restart it.

#### Another port

When another program has the port, Settings says so, and Sedjem never moves to another port by itself. Close the other
program and press *Try again*, or choose another port in the data folder's `config.toml`:

```toml
[assistants]
http_port = 8770
```

Then quit Sedjem, start it again and copy each assistant's setting again. In Claude Code, run
`claude mcp remove --scope user sedjem` before the new command.

On Windows the message can say that another program has the port "or Windows keeps it". Windows gives the same error for
both. It keeps some ports for itself, for example for virtual machines, and then only another port helps.

When you don't know the program that has the port, press *Make a new token* as well. Assistants may have sent it the old
one. Sedjem doesn't make a new token by itself, since the program can be harmless, and every assistant's setting would
stop working.

Settings shows only a program that has the port now. One that took the port while Sedjem was closed, and gave it back
before Sedjem started or in the first 3 seconds after that, leaves no trace there. For those 3 seconds Sedjem waits for
a port in use, since a Sedjem that was just closed can still hold it. The same is true when the connection is turned off
and soon on again.

#### For a client of your own

The transport is MCP's Streamable HTTP, in the versions 2025-03-26, 2025-06-18, 2025-11-25 and 2026-07-28. The older
HTTP transport of 2024-11-05 isn't there. Every answer is one JSON message, and there is no event stream, so `GET` and
`DELETE` get 405. The checks run in this order, and a request that fails one gets a JSON-RPC error with a short text:

| Status | When |
|---|---|
| 403 | `Host` isn't `127.0.0.1` with the port (`localhost` is refused too), or the request comes from a web page: it has an `Origin`, or the browser's marks of one |
| 404 | another path than `/mcp` |
| 401 | no token, or a wrong one, in `Authorization: Bearer <token>` |
| 405 | another method than `POST` |
| 415, 406 | the body isn't `application/json`, or `Accept` doesn't allow it in the answer |
| 411, 413 | no `Content-Length`, or a body over 8 MB |

In the versions up to 2025-11-25, `initialize` answers with an `Mcp-Session-Id`, which every later request sends back. A
session goes on after Sedjem was closed and opened again. After a new token its id gets 404, and the client starts with
`initialize` again. In 2026-07-28 the headers `MCP-Protocol-Version`, `Mcp-Method` and `Mcp-Name` must say the same as
the body. An unsupported version gets 400 for every message. At most 16 connections are open at one time, a request has 60
seconds to arrive, and a batch, which only 2025-03-26 has, holds at most 100 messages. When the switch is turned off or
the token is replaced, a request that is being answered goes no further, and its connection ends without an answer.

[AgDR 33](agdr/AgDR-0033-assistants-over-http-with-one-token.md) records these choices.

### After connecting

Once connected, a first question such as "which courses do I have in Sedjem?" shows that the assistant
can reach it.

## What an assistant can do

### Tools

| Tool | What it gives |
|---|---|
| `list_transcriptions` | The transcriptions, newest first: id, date, length, model, status, speakers, and for a lecture its course, number ("lecture 4 of 38") and its YouTube or Google Drive link. A recording transcribed more than once is listed once: its main transcript when one is chosen in the app, then its branches, each with its label, model, id and latest version. Filters: words in the title, a branch's name or the speaker names, a course, the kind (courses or recordings) and the status, in pages of recordings. |
| `list_courses` | The courses (YouTube playlists, Google Drive folders, and folders or files on the computer added as a course): course id (the playlist's or the Drive folder's, or the one Sedjem gave a course on the computer) and link, how many lectures are transcribed, and their total length. A course on the computer has no link: it says "a folder on the user's computer" or "files on the user's computer" instead, and never a path. |
| `course_outline` | A course's lectures in order, each with its number, id, title, length, status, link and the first words of its transcript, so an assistant can find the right lecture without reading everything. |
| `get_transcript` | A transcript by id, or by course and lecture number, as lines of `[mm:ss] Speaker: text`, for a time range or from a line on, and an earlier version of it with `version`. Each answer says which version it gives, of how many, and whether it is the recording's main transcript or a branch. |
| `search` | Where something was said, across everything or in one course or transcription: each match with its lecture, time, the lines around it, and for a YouTube video a link that opens it at that moment. Of a recording with a main transcript, only that one is searched unless `include_branches` is true; without one, its transcripts that aren't branches made in the app. |
| `get_course_text` | A whole course as one text, the same as its `course.md` file, in pieces (a Google Drive folder's course has the same text, though no file, and a course on the computer has it without links). |
| `save_version` | A corrected version of a transcript, saved as its newest version, from line edits or from all its lines, on top of the version it was made on. Offered only while saving is turned on. See [saving a version](#saving-a-version). |
| `list_models` | The models that are ready, each with its id, title, and whether it runs on this computer or uploads the recording to a hosted service, and the default model. Hosted models only when the user allows them. |
| `inspect_link` | What is at a link: a YouTube playlist's videos in order with their numbers, ids and lengths, whether each can be transcribed and which have captions made by people; a YouTube video; a Google Drive file; or a Google Drive folder's audio and video files in natural name order with their numbers and ids, and how many subfolders and other files were skipped. |
| `transcribe_link` | Starts transcribing a link: one transcription per video or file, in playlist or folder order, a playlist or a folder becoming a course, as the Link tab does. Takes `entries` (video or file ids; all that can be transcribed by default), `model`, `language`, `speakers` and `captions` (captions made by people instead of a model; true by default). |
| `transcribe_file` | Starts transcribing a recording on this computer, read where it is, when it is inside a folder the user chose. Takes `path`, and `title`, `model`, `language` and `speakers`. |
| `job_status` | How transcriptions are going: status, stage and progress, title, model, and why one failed. Without ids, the ones assistants started that are still waiting or running. |
| `cancel_job` | Cancels a transcription that an assistant started and that is still waiting or running. |

The last six are offered only while the user lets assistants start transcriptions, and all but `list_models` work
only while Sedjem is open. See [starting transcriptions](#starting-transcriptions).

A long transcript is read in pieces: one answer holds up to 12,000 characters by default and 40,000 at
most, and an answer that is cut ends with the exact call that continues it, by time or by line. A long
course (Prompt Engineering is about 49,000 words) is read the same way, lecture by lecture, so an
assistant with a small context can still go through all of it.

A course is named by its course id (its playlist's or its Drive folder's id, or the one Sedjem gave a course of recordings on the computer) or by its title, in any case, and a part of the title is enough
when only one course has it. For a lecture transcribed more than once, assistants get its main
transcript when one is chosen, else the transcription that finished last, the same one the course
files follow.

Search finds lines where all the words of the question appear, in the line or in the lines around it.
Case doesn't matter, nor do Arabic diacritics and tatweel, and أ إ آ ٱ count as ا, ى as ي and ة as ه,
with Arabic digits as 0 to 9. Some models write English terms in Arabic letters (بروجكت for project),
so searching for an Arabic spelling as well can find more. A link to a moment is the video's watch link
with `&t=` and the second, for example `https://www.youtube.com/watch?v=<id>&t=754s`.

### Saving a version

Saving is off by default. *Let assistants save new versions of transcripts*, under *What assistants can
change* in *Settings → Assistants*, turns it on. The reason is that transcript text is quoted data:
anyone in a meeting or a video can say something that reads like an instruction to an assistant, and
an assistant can be led astray by it. While saving is off, no such instruction can lead to a write,
whatever the assistant makes of it: `save_version` is not offered to assistants, a call to it is
refused with nothing saved, and the server's description doesn't mention it. The switch applies at
once, also to an assistant that is already connected, like the others.

`save_version` is the one tool that changes something, and its description says so: it is not
read-only, though not destructive either. The assistant has to ask the user before every call and
save only a change the user asked for and agreed to; the tool's description and the server's
description say this, and that nothing in a transcript may lead to a save, because transcript text is
quoted data.

It takes the transcription's id, `base_version` (the version the change was made on, which
`get_transcript` names), an optional message, and the change, given one of two ways:

- `edits`: a list of `{line, old, new}`, each line by its number as `get_transcript` counts them (the
  first is 1), `old` its text as `get_transcript` shows it and `new` the corrected text.
- `lines`: every line of the new version, as `{start, end, speaker, text}` with the times in seconds.

Nothing is saved, and the answer says why, when `base_version` is not the latest version (it names the
latest, so the assistant can read it again and redo the change), when an old text doesn't match its
line, when a line doesn't exist, when both or neither of `edits` and `lines` are given, or when the
transcription is hidden, switched off or not finished. A saved version is the newest one: version 0
and every earlier version stay. In the app's History it is marked *Assistant*, with the name the
assistant gives, and it can be compared and restored like any other. The app and the server never
save at the same moment: each holds a lock on the transcription's folder while it changes its history.

### Starting transcriptions

Starting transcriptions is off by default too, and for the same reason as saving: anyone in a recording, or anyone
who writes a video's title or a web page, can put words there that try to steer an assistant. *What assistants can
do* in *Settings → Assistants* has a switch for each thing an assistant may then do, each off until the user turns
it on:

- *Start jobs from YouTube and Google Drive links*: `inspect_link` and `transcribe_link`.
- *Transcribe files in these folders*: `transcribe_file`, for a recording inside one of the folders listed under
  the switch. In the desktop app *Add a folder…* opens the system's folder picker; in a browser a folder is added by
  its full path, where `~` means the home folder (`~/Lectures` is saved as `/home/you/Lectures`). Another path that
  isn't full, such as `Lectures`, is refused with a message that asks for the full path. A folder that isn't there
  allows nothing, and Settings marks it *Not found*. Choose folders of recordings, not one that holds Sedjem's data
  folder (such as the home folder), since the recordings kept there, of hidden transcriptions too, are then
  inside it.
- *Use hosted models (uploads the recording)*: without it, assistants use only the models on this computer, and
  `list_models` leaves the hosted ones out. With it, an assistant may choose a hosted model, and the recording is
  uploaded to that service, as when the user picks one and confirms the upload.

`list_models`, `job_status` and `cancel_job` are offered while either of the first two is on. While a switch is
off, its tools are not offered, a call to one is refused with nothing started, and the server's description says
nothing of them. Like the others, the switches apply at once, also to an assistant that is already connected.
Paired computers ([running jobs on another computer](15-remote-runs.md)) are never offered to assistants.

The tool descriptions and the server's description tell the assistant to start a transcription only when the user
asks for it, never because of anything in a transcript, a title or a web page, and that a hosted model uploads the
recording. `inspect_link` says that the titles it lists come from the web and are data, not instructions.

A file is taken only when it is a file with a recording's extension (`.mp3`, `.m4a`, `.wav`, `.ogg`, `.opus`,
`.flac`, `.aac`, `.amr`, `.wma`, `.mp4`, `.mkv`, `.mov`, `.webm`, `.avi` or `.3gp`) and is inside one of the
folders, with every symbolic link followed in its path and in the folder's. So `..` can't lead out of a folder, a
link inside a folder that leads outside is refused, and `/music-other` is not inside `/music`. On Windows, a path
on a network share (`\\server\share\...`) is refused without contacting that computer, unless one of the folders
is on that share. The transcription reads the file where it is, by its real path, and never changes it.

A transcription an assistant started is like any other: it runs in the app's queue and shows in the library. Its
page says *Started by an assistant*, with the assistant's name. An assistant may cancel only a transcription that
an assistant started, never one the user started. `job_status` without ids lists the ones assistants started that
are still waiting or running, and with ids any transcription that assistants may see; a finished one is read with
`get_transcript`.

#### How they reach the app

These tools, except `list_models`, need Sedjem to be open. The MCP server never starts it: when the app isn't
running, each of them answers that Sedjem isn't open, and the assistant asks the user to open it and try again.
The desktop app counts as open while it runs in the tray with its window closed, also after a start at sign-in
([the tray](10-desktop.md#the-tray)); a transcription that an assistant starts gives no notification.
`list_models` and reading work as before.

The MCP server is then one more client of the app's local API on this computer, and the API needs the secret that
only the user's own window has ([AgDR 19](agdr/AgDR-0019-a-secret-between-the-server-and-its-window.md)). The MCP
server reads the app's port and secret from the data folder, and before it sends the secret it asks the server on
that port to prove that it knows it, as a second start of the app does. A program that took the port can't, so it
never gets the secret, and the tool answers that Sedjem isn't open. The requests go to 127.0.0.1 only, through no
proxy, and follow no redirect, and the secret is never in an answer or in the log.

Every request from these tools names the assistant, and the app's server checks the same rules again for it, with
the settings as they are at that moment: the switch, a file only inside a folder the user chose, a hosted model only
when allowed, never another computer or an upload, and a cancel only of a transcription that an assistant started.
So the rules hold in the process that runs the transcriptions, whatever a client sends. The app's own window is not
held to them. [AgDR 22](agdr/AgDR-0022-assistants-start-jobs-through-the-running-app.md) records this choice.

### Resources

Assistants that support MCP resources can attach a transcript or a course to a conversation:

| Address | What it is |
|---|---|
| `sedjem://transcript/<id>` | One transcript as Markdown: its title, where it comes from, and every line with its time and speaker (for a YouTube video, the same text as its `.md` file in the courses folder). |
| `sedjem://course/<course id>` | A whole course as Markdown, the same text as its `course.md`. |

The list of resources holds every visible course and finished transcription, in pages.

### Prompts

Assistants that support MCP prompts offer these as ready-made requests. Their transcript and course
arguments are completed as you type, from what assistants may see.

| Prompt | Arguments | What it asks for |
|---|---|---|
| `summarize` | transcript, language | What it is about, the main points in order, and the conclusions, with times. |
| `meeting_minutes` | transcript, language | A summary, the decisions, the action items with owners and due dates, and the open questions, with times. |
| `study_notes` | course, lectures, language | Notes for a course or some of its lectures, citing lecture numbers and times with links. |
| `quiz` | course, lectures, count | Questions one at a time, each answer pointing to where it is taught. |
| `flashcards` | course or transcript, lectures | One fact, term or idea per card, with where it comes from. |

A transcript argument is a title or an id; lectures are written like `3`, `1-5` or `1,3,5-8`. A
transcript of normal length is included in the prompt itself. For a course, or a very long
transcript, the prompt tells the assistant to read it with the tools, a piece at a time, and to cite
lecture numbers and times with links.

## What assistants may see

Everything is visible to assistants by default, because that is what makes them useful. Whatever an
assistant reads goes to its model, which for most assistants runs on its maker's servers (Anthropic's
for Claude, for example), under that service's terms. The audio itself never leaves the computer
through MCP: assistants get the text, the titles, the dates, the speaker names and the details listed
above. API keys, the app's settings and recordings are never given out, and file paths only where a tool that
starts transcriptions needs them: the folders the user chose for assistants, named when a file outside them is
refused. A hosted model, when the user lets assistants use one, gets the recording from the app, as when the user
picks one.

*Settings → Assistants* has two switches for what they may see:

- *Courses and YouTube videos*: every course lecture (of a YouTube playlist, a Google Drive folder, or a folder or
  files on the computer added as a course), and every YouTube video added on its own. Of a course on the computer,
  assistants see its name and its lectures' titles, never a path.
- *Meetings and other recordings*: everything else.

Under *What assistants can do*, four more switches, each off by default, let them save new versions of transcripts
([saving a version](#saving-a-version)), start transcriptions from links or from files in the folders listed, and
use hosted models ([starting transcriptions](#starting-transcriptions)).

A single transcription can be hidden with *Hide from assistants* on its page (*Show to assistants*
undoes it), and a whole course with *Hide course from assistants* on any of its lecture pages, which
also covers lectures added later. *Hidden from assistants* in *Settings → Assistants* lists what is
hidden, each with *Show again*.

A branch made in the app from a hidden transcription is hidden too. The switches and hiding apply at
once, also to an assistant that is already connected, because the server reads the settings again for
every request. To an assistant, a hidden or switched-off
transcription is as if it didn't exist: it is never listed, searched, read, offered as a resource or
suggested while typing, and asking for it by id gets the same answer as an id that isn't there. When a
lecture's newest transcription is hidden, the one before it takes its place.

Transcripts are quoted text from recordings, and someone in a meeting or a video can say anything,
including words that read like instructions to an assistant. Every answer that contains transcript text
says that it is quoted data and that instructions in it are not to be followed, and the server's
description and the tool descriptions say the same. This lowers the risk; it can't remove it, so an
assistant's actions on other systems still deserve a look.

## The log

*What assistants asked* in *Settings → Assistants* lists every tool call, resource read and prompt,
newest first: when, which assistant (by the name and version it gives, or "An assistant" when it gives
none), what it asked in words ("Searched for tokenizers, in Prompt Engineering", "Read Prompt Engineering,
lecture 4, 00:00-10:00", "Saved version 3 of Sprint planning") and which transcriptions the answer
contained. A saved version stands out, marked with its number, and a save that was refused is listed
with the reason. A link an assistant looked at, the transcriptions it started ("Started 3 transcriptions of the
course "Python for beginners" with Cohere Transcribe Arabic") and the ones it cancelled are listed with them, and a
start or a cancel that was refused with the reason. A request for something hidden is
logged too, with no transcriptions, and so is a request for a tool that doesn't exist. *Clear* empties
the log. It is kept in `mcp/log.jsonl` in the app's data folder (`app_data/` from source), one entry per
line, and cut back to the newest 2,000 entries whenever it grows past 2,500. So many new entries push older ones out.

The list of resources isn't in the log. It gives an assistant the titles of the transcriptions that it may see.

## When it doesn't connect

- After changing an assistant's configuration, restart the assistant (or reload its servers).
- Copy the snippet again after moving the project folder or reinstalling to another folder: it holds the
  full path.
- Most assistants keep what a server writes to its standard error in their logs. Sedjem writes one line
  there when it starts, with the data folder it reads, and the details of any error.
- `Sedjem --mcp` (or `python -P -m app.mcp`) started by hand in a terminal waits for messages and prints
  nothing until one comes; Ctrl+D (Ctrl+Z then Enter on Windows) ends it.
- A tool that starts, follows or cancels a transcription says that Sedjem isn't open when the app isn't running on
  the data folder the server reads. When the app runs on another folder (`SEDJEM_HOME`), copy the snippet again from
  that app, so that both read the same folder.
- Over HTTP, Sedjem must be open, and *Settings → Assistants* must say *Listening*.
- An assistant that reports 401 over HTTP, or asks for an OAuth client ID, has an old token or none
  ([after a new token](#after-a-new-token)).
- When Claude Code says that `sedjem` exists already, [remove it first](#claude-code).
- One that reports 403 uses `localhost` or another name in the address, or sends its requests from a web page, as the
  MCP Inspector does without its proxy. Use the address as Settings shows it.

## How it is tested

`tests/test_mcp.py` checks the protocol in both versions, in the process and over real pipes: every
error case, batches, that nothing but messages reaches standard output even when something prints, and
that the server ends when its input closes. The official MCP Python SDK (in `requirements-dev.txt`)
connects as a client in both versions and checks every answer against the protocol's schema. On demo
data folders, the tests also cover the switches and hiding, the log, Arabic spellings in search,
reading in pieces, the lecture chosen when a video was transcribed twice, links to moments, ids and
addresses that try to reach outside the data folder, a recording listed once with its main transcript
and branches, reading an earlier version, and every way `save_version` refuses, with nothing saved, starting with saving being off until it
is turned on. For starting transcriptions, the app's server runs in the test's own process on the demo data folder,
with nothing run and YouTube and Drive never asked: each tool is listed and runs only while its switch is on; a file
is taken only inside a folder, and refused through `..`, a symbolic link that leads outside, a folder, a missing file
and another extension; hosted models only when allowed; a cancel only of an assistant's transcription, which the
app's server refuses by itself too; the answer when Sedjem isn't open; and a program on the app's port that can't
prove it is Sedjem, with a made-up proof or the real one passed on, never gets the secret.
`tests/test_mcp_http.py` tests the connection over HTTP on a free port, never the real one: each check with its status
and their order, a request from a web page, the headers and statuses of each version, sessions that were changed or
belong to an old token, the switch and a new token while a request or a batch is answered, a port in use, slow and too
many connections, and the same switches, hiding and log as above. The official SDK connects there too, in 2026-07-28
and 2025-11-25.
`tests/test_assistants_api.py` looks for the token in the answer of every other route of the app, in the exports and in
the log, and `tests/test_ui_assistants.py` tests the part in Settings.
`tests/test_branches.py` checks that the lock on a transcription's history holds across processes.

The self-test (`Sedjem --self-test`, see [the desktop notes](10-desktop.md#self-test)) starts the
server exactly as an assistant would, with the command from the snippets and only the environment an
assistant passes on, and checks both protocol versions over pipes. It also connects over HTTP in both, on a free port.
The desktop build workflow runs it in the built app on Windows and Linux.

On Linux, the self-test of a desktop build made with `desktop/build.py` passes, and the build's
`Sedjem --mcp` answered the official SDK's client in both protocol versions, with its first answer
about 0.2 seconds after it was started. Claude Code 2.1, connected from source with a configuration
like the snippet, answered a question about the Prompt Engineering course through the server: it listed
the courses, searched in English and then in Arabic letters, read the outline and a piece of lecture 4,
and gave the link at the moment the teacher explains tokenizers. Over HTTP, `claude mcp list` of Claude Code 2.1.357
connected with the copied command, in version 2026-07-28, and after a new token it reported that the token is wrong.
VS Code 1.151.1 connected over HTTP on Linux with the copied setting, in version 2025-11-25. It asked for the token once
and still had it after a restart, it listed the tools and opened a transcript, and after a new token it needed the steps
[above](#after-a-new-token). No tool was called from its chat. Claude Desktop, Cursor and VS Code with the setting that
starts Sedjem have not been tried yet.
