# Threat model

This page weighs, for each part of Sedjem that holds secrets or talks to other programs, what could go wrong, what
already stops it, and what is left. It was made on 18 November 2026 from the code at 2585786, with STRIDE (spoofing,
tampering, repudiation, information disclosure, denial of service, elevation of privilege) applied to each place where
data crosses from one side to another. [How Sedjem fits together](16-architecture.md) shows the parts. The part on
assistants was brought up to date on 20 November 2026, when they could start transcriptions, and the part on the
tray was added on 9 December 2026. Assistants over HTTP were added on 24 December 2026.

A security problem that this page misses goes privately to the maintainer, as [the security policy](../SECURITY.md)
says.

## The local server and its page

The app's page and its API are served by a local server, which asks for no password.

- Another website open in the same browser could try to use the API (cross-site requests, or DNS rebinding). The
  server listens on this computer only and doesn't start on another host. It answers only requests addressed to
  127.0.0.1, `localhost` or `[::1]`, refuses another site's Origin, and needs the `X-Sedjem: 1` header, which another
  site can't send, on every request that changes something.
- A media element, an image or a link on another website sends no Origin, but the browser marks its request in
  `Sec-Fetch-Site`. For data the server refuses `cross-site` and `same-site`, which is a page on another port of this
  computer, before it looks at the secret or the signature. So another site can't play a recording or open it in the
  tab, even with its full address. Such a site can also have the browser ask for an address ahead (a speculation
  rule), and Chromium marks that request `none`, like one of the user's own; the server refuses it by its
  `Sec-Purpose` header. A plain `none` is allowed, since the browser's *Save video as* sends it. Two requests may come
  from another site: opening the page itself, which holds no data, from a link; and the login page's form, a local
  file, which carries the secret.
- Another program on the computer, including one that another user account runs, could connect to the server. Every
  request for data needs a secret that only the user's own window has. It is kept in a file only the user can read,
  and it never appears in a command line or an address the app opens. Before a second start trusts a copy that is
  already running on a port, that copy proves that it knows the secret
  ([AgDR 19](agdr/AgDR-0019-a-secret-between-the-server-and-its-window.md)).
- A program could take the app's port while Sedjem isn't running, and leave a page or a service worker for that
  address in the browser, which would see the next login. The port and the secret are new at each start, so such a
  program can't know where Sedjem will be; the app opens its page with a browser profile of its own when it finds a
  Chromium-family browser, and offers no installed web app. A port fixed with `--port` or `[server] port` gives that
  up. On Windows the port is opened for the app alone, so no other account can bind it too.
- A request to transcribe a file by its path, and `POST /api/probe`, read any file the user can read. A path typed
  in the page, or picked in the desktop app, for a folder of recordings (`POST /api/local/inspect` and
  `POST /api/local`) lists any folder the user can read, and reads the recordings picked in it. That is what they are
  for, and only the user's own window can send them. The folder is read by its real path and only its direct entries,
  and a symbolic link in it that leads to a file anywhere else is skipped, so a lecture is always a file in the folder
  ([AgDR 24](agdr/AgDR-0024-folders-and-files-on-the-computer-as-courses.md)). A request that names an assistant
  reads only a file inside the folders the user chose for assistants, and can't list or add a folder
  ([assistants over MCP](#assistants-over-mcp)).
- Text from outside (YouTube titles and captions, Google Drive file names, the hosted services'
  transcripts, paired computers, Hugging Face, assistants, release notes) could carry script into the page. Every
  such text is escaped or set as plain text, and links built from data are `https://` only. A one-off review of
  every place the page builds HTML, with injected script tried in eleven views, found none that runs; the
  repository has no test for this yet.
- A video added with streaming plays in YouTube's player, a frame from `www.youtube-nocookie.com` that the page loads
  only when the video is played ([AgDR 20](agdr/AgDR-0020-youtube-player-driven-by-postmessage.md)). The frame's
  address is built from a video ID that the page checks first, the page reads only messages from that frame with
  YouTube's origin, and its policy (below) allows no other frame. The frame is another origin, so it can't
  read the page, its secret or the API.
- The page's Content-Security-Policy is a second layer behind the escaping. Only the app's own script files run, so
  script in an injected text, an event handler or a `javascript:` link doesn't, and the page connects only to the app
  and loads nothing from another host but YouTube's player. No other page can show it in a frame. Inline `style`
  attributes are allowed, since the page uses them everywhere. Every browser test fails when a page goes against the
  policy ([AgDR 28](agdr/AgDR-0028-a-strict-policy-and-eval-in-the-native-window-only.md)).
- Left: the native window's page also allows `eval`, which pywebview's bridge needs; script has to run already to use
  it. A browser too old to send `Sec-Fetch-Site` is held back by the signature in the recording's address alone, and
  so is one that asks ahead for another site without marking it.

## The tray, the start at sign-in and the installer

The desktop app keeps running in the tray, can start when the user signs in, and shows notifications
([the tray](10-desktop.md#the-tray)).

- `POST /api/show` is how a second start asks the running copy for its window. It needs the secret, like every
  request for data, and can only show the window and name a transcription to open. The id must have the form of a
  transcription's id and be one of the library's; the window's address is then made by Sedjem from that id alone,
  and the login page that a browser window opens takes the id the same way. Nothing in the request is ever used as
  an address.
- `Sedjem --quit` reads the port and the secret from the user's own data folder, as a second start does, and sends
  the secret only once the server on that port has proved that it knows it. A program that can read that folder
  runs as the user, and could stop Sedjem's process anyway.
- On Linux the icon, its menu and the notifications go over the user's session bus. Any program of the same user
  can call the menu there, so it can open the window or quit Sedjem; it gets no data that way. Such a program could
  also pose as the tray or as the notification service, and then see the titles in the notifications, or make
  Sedjem believe that a tray exists, so that a closed window is hidden with no icon to bring it back; starting
  Sedjem again shows the window. Other accounts can't reach the bus. A click on a notification gives back only a
  number that Sedjem matches with an id it sent itself.
- The start-up entry runs a command at every sign-in: a value under the user's own `Run` key on Windows, a file in
  the user's own autostart folder on Linux. Only the user's account can write either, and Sedjem needs no more
  rights for it. The command is Sedjem's own full path in quotes with `--hidden`; a path with a character that
  can't be quoted safely is refused, and on Linux every character the desktop would expand is escaped. A program of
  the same user could change the entry, as it could add one of its own.
- *Quit* also ends the browser that shows the window. Its process id comes from a lock file in the browser's profile,
  which can be old. So on Linux Sedjem signals that process only when the lock has this computer's name and the
  process was started on this profile. Otherwise it ends only the process it started itself.
- A notification shows a transcription's title on the screen, and on the lock screen where the system shows
  notifications there. It never has the file's name or path, and a failure's reason is shown only when it has no
  path, address, file name or key in it. *Show notifications* turns them off.
- The Windows installer and uninstaller run `Sedjem.exe --quit` from the installation folder before they replace
  or remove it, with the rights setup already has, and the uninstaller removes the start-up entry only when its
  command starts with this installation's `Sedjem.exe`.
- A notification's text can come from outside, such as a YouTube video's title. It is shown as plain text: on
  Linux it is escaped where the notification service reads markup, and the Windows notification reads none.
- Left: a program of the same user that poses as the tray on the session bus, as above. Nothing in this part was
  checked by hand on Windows yet.

## The model worker

Each local transcription runs in a worker process that the app starts with the recording's path and the model's
settings, and that writes its progress and output into the job's folder. It reads only local files: models that
were checked when they were downloaded, or models already in the Hugging Face cache.

## The hosted services

- A recording goes to a hosted service only after the user allows that upload, over HTTPS, with the service's API key.
  Sedjem deletes the uploaded file or the transcript afterwards where the service's API can (ElevenLabs, Speechmatics,
  Google Gemini, AssemblyAI). Each service's own terms say what it keeps ([privacy policy](privacy.md)).
- The API keys come from environment variables or from `secrets.json` in the data folder, which only its owner can
  read on Linux and macOS. On Windows the folder's permissions protect it. The installed app keeps it in the user's
  profile, where by default only the user, the system and the computer's administrators can read it; a test checks
  this on a Windows CI computer. A data folder elsewhere has that place's permissions: the project folder when Sedjem
  runs from source, or a folder set with `SEDJEM_HOME` or `[storage] dir`.
- The data folder's `config.toml` can change where a service is reached, but only someone who can already write the
  user's files can change it.

## Running jobs on another computer

[Remote runs](15-remote-runs.md) are off until *Run jobs for other computers* is switched on.

- Spoofing a computer: pairing needs an 8-character code that lasts 10 minutes and allows 5 tries, and both sides
  prove they know it without sending it. After pairing, the sender pins the other computer's certificate (TLS 1.3) and
  each request carries a token, which the sender keeps in `secrets.json` and the receiver only as a hash.
- The listener answers only private network addresses. A shared network, such as public Wi-Fi, also uses private
  addresses, so pairing and the token are what keep strangers out there. An address with 10 failed tries in 10
  minutes is blocked.
- Too many requests: 32 connections at a time, 4 from one address, time-outs, and 10 jobs and 6 GB for each paired
  computer.
- What comes back from the other computer is treated as data and checked before it is shown.
- The list of paired computers, with their pinned certificates, and the settings file are written like the API keys,
  so on Linux and macOS only their owner can read them. A file from an older version becomes private the next time
  Sedjem writes it.

## Assistants over MCP

An assistant starts the [MCP server](11-assistants.md) itself and talks to it over standard input and output, so
only programs the user runs can reach it. The connection over HTTP is another way in, off until the user turns it on.
Its own risks are [below](#assistants-over-http).

- An assistant sees only what the visibility switches allow, and its provider sees what it reads. Of a course made
  from a folder or from files on the computer, it sees the course's name and each lecture's title, never a path.
- A transcript could hold words that try to steer the assistant. Assistants may change transcripts only when that is
  switched on (it is off at first), each change is a new version that can be restored, and every tool call, read
  and prompt is logged.
  The server tells the assistant that transcript text is quoted data, not instructions.
- Assistants can also start transcriptions, which download from YouTube or Google Drive, read a file on the
  computer, or upload a recording to a hosted service, and words in a transcript, a video's title or a web page could
  steer an assistant into starting one. Each kind is off until the user turns it on: links, files in the folders the
  user chose, and hosted models. The tool descriptions and the server's description say to start a transcription
  only when the user asks for it, and every look at a link, start and cancel is logged with the transcriptions' ids;
  each transcription an assistant started says so on its page. A file is taken only when it is a recording inside
  one of the chosen folders, with every symbolic link followed in its path and in the folder's, so neither `..` nor a
  link can reach outside them. An assistant never uploads a file of its own, never sends a job to a paired computer,
  and may cancel only a transcription that an assistant started. Left: within what the user allowed, a steered
  assistant can still start transcriptions the user didn't ask for; the log and the pages show them.
- For these tools the MCP server uses the running app's own API, with the app's secret. It sends the secret only
  after the server on the port noted in the data folder proves that it knows it, so a program that took the port
  gets nothing but that check; the requests go to 127.0.0.1 through no proxy and follow no redirect, and the secret is
  never in an answer or in the log. The app's server checks the assistant rules again itself, with the settings as
  they are then, for every request that names an assistant
  ([AgDR 22](agdr/AgDR-0022-assistants-start-jobs-through-the-running-app.md)). Left: a program that already has the
  secret can name an assistant or not, as it likes; it can use the whole API anyway.

### Assistants over HTTP

While *Let assistants connect over HTTP* is on, the running app also listens on 127.0.0.1, port 8767
([over HTTP](11-assistants.md#over-http)). It has only the MCP server there, with the switches and the log above. The
app's page and API stay on their own port with their own secret
([AgDR 33](agdr/AgDR-0033-assistants-over-http-with-one-token.md)).

- Any program on the computer can connect to the port, those of other accounts included. Every request needs a token
  of 32 random bytes, compared in constant time, and nothing of a request is acted on before it was checked. A missing
  and a wrong token get the same answer.
- A web page could send requests to the port, directly or through a name that it points at 127.0.0.1 (DNS rebinding).
  `Host` must be the literal address, and a request with an `Origin`, even an empty one, is refused. So is one that the
  browser marks as a page's in `Sec-Fetch-Site` or `Sec-Purpose`. No answer has a header that lets a page read it, and
  none is a page. After DNS rebinding the page and the answer have the same origin, so the page can read the refusal
  without such a header. What stops it there is the check of `Host`. A page doesn't have the token either.
- A page could find out whether Sedjem listens, from whether a request fails. Each answer has
  `Cross-Origin-Resource-Policy: same-origin`, with which the request fails in Chromium as on a port where nothing
  listens, and no header names Sedjem.
- The token could leak from Sedjem. It is in `secrets.json`, next to the API keys and protected in the same way ([the
  hosted services](#the-hosted-services)). Only one route of the app's API gives it, for the page, and the page keeps
  it only while it is shown. A test looks for it in every other answer, in the exports, the logs and the files of the
  data folder.
- A session id only names the client for the log. It is signed with a key made from the token, and each request needs
  the token as well, so a stolen or invented id opens nothing.
- A program could hold connections open or send a large body. At most 16 connections are open, a request must arrive
  within 60 seconds, and a body over 8 MB is refused by its length. Turning the switch off, or quitting, ends the
  open connections too.
- Someone with a leaked token could go on after the user reacts, with a batch of many calls. The switch and the token are
  checked again before each message of a batch and before the answer, and a batch holds at most 100 messages. Left: a
  tool that runs already goes on to its end, but its answer isn't sent.
- Left: while Sedjem is closed, or the switch is off, another program can take the port. A client can't check who
  listens, so it sends that program the token, and the program can use it later while Sedjem listens. Settings says when
  another program has the port and offers a new token, which makes the old one worthless. It doesn't make one by itself,
  since a harmless program would then break every assistant's setting. A program that gives the port back before Sedjem
  starts, or in the 3 seconds that Sedjem then waits for a port in use, isn't shown at all. On Windows a port that
  another account has on all addresses gives "access denied" instead of "in use", and Settings offers the new token then
  too. On a computer that other people sign in to, the switch should stay off.
- Left: a client that uses `localhost` could reach a program on `[::1]`, which Sedjem doesn't hold. The settings that
  Sedjem gives have 127.0.0.1, and Sedjem refuses `localhost`, so such a setting never works.
- Left: Claude Code and Cursor keep the token in their own files, and the command for Claude Code leaves it in the
  terminal's history. While that command runs, the token is in its arguments, which other accounts on Linux can read by
  default. VS Code asks for the token instead. All clients share one token, so a new one shuts out all of them.
- Left: another account can keep all 16 connections busy, and assistants then can't connect. The app itself goes on.

## YouTube links

- Only links to YouTube's own addresses are accepted, only YouTube's extractors run, and media and captions are taken
  only from YouTube's hosts.
- yt-dlp runs a script from YouTube to read the video's address. It runs in Deno without permissions or in Node.js
  with its permission model, and never in QuickJS or Bun, which have no sandbox. Without Deno and Node.js the script
  doesn't run, and YouTube may hold some formats back. Left: Node.js's permission model isn't meant to stop malicious
  code. A tampered script could read environment variables, where an API key may be, and before Node.js 25 it could
  use the network. Deno allows neither.

## Whisper models converted from Hugging Face

- A checkpoint is converted only from safetensors weights, which hold numbers and no code. One that has only
  `pytorch_model.bin`, which can run code when it is loaded, is refused when it is added, and again before the
  conversion, for a model added by an earlier version.

## Google Drive links

- Only links to Drive files and folders on `drive.google.com` and `docs.google.com` are accepted, rebuilt from the id
  before anything is asked, and only yt-dlp's GoogleDrive extractor runs, so its generic one never reads another page
  and its folder one doesn't run either. Drive is an outside host: its playback service, its download hosts and its
  folder view are listed in the privacy policy.
- A folder's link is never given to yt-dlp. The app asks `https://drive.google.com/embeddedfolderview` for the
  folder's page, with the folder's id and a `resourcekey` checked against a short list of characters, follows no
  redirect (one to Google's sign-in reads as a folder that isn't shared, any other as a refusal), reads at most 8 MB
  of an HTML answer and refuses anything else. The page is parsed with the standard library's `html.parser`, not
  with regular expressions over it. Each entry's link is read as a pasted link is, so only a Drive file's id can
  become a lecture; its name and type are text from the web, shown escaped and never followed. The files picked are
  then read and downloaded by the file path above, with its hosts, limits and messages, one job each. Left: Google
  can change the page without notice; the app then says the answer wasn't a folder's list of files, and the tests,
  which use a copy of the real page's markup, can't see the change
  ([AgDR 23](agdr/AgDR-0023-google-drive-folders-from-the-embedded-folder-view.md)).
- A file is downloaded only as itself (yt-dlp's `source` format) and only from `drive.google.com`,
  `docs.google.com`, `drive.usercontent.google.com` or a `*.googleusercontent.com` host. The address yt-dlp read the
  link from is checked, after the redirects of that reading, and so is the answer to the download itself: yt-dlp's
  downloader opens it through the app's own check, which refuses an answer from another site before its body is read.
  Left: yt-dlp follows redirects as a browser would, so a site that Google's servers redirect to gets the request
  (the file's address, no account or cookie of the user's); only its answer is refused.
- A download is stopped, and what came is deleted, when Drive's stated size is over the upload limit (checked at the
  first block), and in any case once more bytes than the limit have come, since a stated size can be wrong. The free
  space is checked against the stated size at the first block, and as the bytes come every 32 MB (from the start
  when there is no size), with the same 1 GB margin. The file is then read as an uploaded file is, by the same code. Left: a write error's message can
  name the file's path on the computer in the job's error, as it can for YouTube.
- Nothing signs in to Google, so no account, cookie or key of the user's is sent, and a file or folder that isn't
  shared with anyone who has the link can't be read.
- The tests run yt-dlp's own Drive extractor, the virus-scan page included, against a stand-in for Google's
  servers ([AgDR 21](agdr/AgDR-0021-google-drive-links-through-yt-dlp.md)).

## Updates and models

- An update is downloaded over HTTPS, only from this repository's release files, and checked against the
  `SHA256SUMS.txt` of the same release before it is installed. A setup from source updates only by a fast-forward of
  main.
- Left: the checksums come from the same place as the installer, and the installer isn't signed, so someone who took
  over the repository's releases could replace both ([signing](14-pipeline.md#signing)).
- Each built-in model file is pinned by its revision and its SHA-256. A model added from Hugging Face is checked
  against the hashes that Hugging Face itself lists for it.

## Usage counts

[The usage counts](13-usage-counts.md) are anonymous and can be turned off. The service that receives them,
Aptabase, still sees the address they come from and the operating system and its language.

## Who changed what

Each saved version of a transcript records whether the user or an assistant made it, each transcription an assistant
started is marked with the assistant's name, and the MCP log records what assistants asked for.
