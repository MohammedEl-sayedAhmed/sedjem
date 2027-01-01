# Privacy policy

Sedjem is a transcription app that runs on your own computer. This policy says what it sends over the internet, to
whom and when, and what stays on the computer. It covers the desktop app, its Windows installer and Sedjem run from
the source code, and [the website](#the-website) has a section of its own.

## No account

Sedjem has no account and no sign-in of its own. The hosted services you may choose are used with your own API
keys, under your own accounts with them.

## What stays on the computer

Recordings, transcripts and their versions, speaker names, API keys, settings and logs stay in Sedjem's data folder
on the computer: `%LOCALAPPDATA%\Sedjem` on Windows, `~/.local/share/sedjem` for the Linux build,
`~/Library/Application Support/Sedjem` for the macOS build, and the project folder when Sedjem runs from source
([where things are kept](10-desktop.md#where-things-are-kept)). The models it downloads are kept there too. Its server answers only on the computer itself (127.0.0.1), and its interface loads
nothing from the internet, except YouTube's player when you play a video that you chose to stream from YouTube
([below](#what-sedjem-contacts-and-when)). It listens on the network only if you let it run jobs for
[another computer of yours](#another-computer-of-yours). Uninstalling keeps the data folder; deleting the folder removes everything.

A file or a folder whose path you give, or pick in the desktop app, is read where it is: Sedjem reads the folder's
list of files, and then the recordings you pick, and copies none of them. As for any recording, their sound is
converted into the data folder for the models and the player.

## What Sedjem contacts, and when

Sedjem goes online only for the following, and only when the reason given applies. Each of these services sees the
computer's IP address, as with any connection, and handles what it receives under its own privacy policy, linked
here.

- Hugging Face (`huggingface.co`, [privacy policy](https://huggingface.co/privacy)), when you download a model in
  *Settings → Models*: the speech models, the Whisper tokenizer and NVIDIA's Nemotron-3-Diarization. Adding a model
  from a Hugging Face link asks it about that model.
- GitHub ([privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)):
  `github.com` for the other speaker models, from the releases of the sherpa-onnx project, and for Sedjem's own
  releases when you update (Sedjem run from the source code fetches the main branch instead, with `git fetch` from
  the checkout's origin, which is GitHub for a clone of this repository); `api.github.com` to check for updates,
  once a day if you allowed it when Sedjem first asked, or when you click *Check now*. Some checks tell GitHub which
  version is running ([updates](12-updates.md#what-is-sent-to-github)). The self-test with `--models` also fetches a
  public speech sample from GitHub.
- PyPI, run by the Python Software Foundation
  ([privacy notice](https://policies.python.org/pypi.org/Privacy-Notice/)), in two cases:
  - its file host (`files.pythonhosted.org`), for what you download in Settings: NVIDIA's cuBLAS and NVRTC
    libraries, which Whisper uses on an NVIDIA graphics card, and Deno, which YouTube links need;
  - `pypi.org` and its file host, when you click *Update now* in Sedjem run from the source code and the new version
    changes a requirement file. Then uv or pip installs the packages in that file
    ([updates from source](12-updates.md#from-source)) from the package index that it is set to use, which is PyPI
    unless you changed it. The desktop app and the Windows installer don't do this.
- YouTube, which is Google's ([privacy policy](https://policies.google.com/privacy)), with its video hosts
  (`*.googlevideo.com`), when you add a link: Sedjem asks, through yt-dlp, for that video or playlist, its streams and
  its captions, and downloads them. With *Stream it from YouTube* on the form, only the sound of each video is
  downloaded. Then, only when you play such a video on its page, the page loads YouTube's player from
  `www.youtube-nocookie.com`, and the player loads the video and what it needs from Google's servers. They see the
  computer's IP address and which video plays, and YouTube may keep data in the browser, as it does on its own site.
  Until you play it, the page asks nothing of YouTube, and it can show no other site in its page. Videos you chose to
  download play from the computer, with no connection.
- Google Drive, which is Google's ([privacy policy](https://policies.google.com/privacy)), when you check or add a
  link to a Drive file, through yt-dlp: Sedjem asks Drive's playback service
  (`content-workspacevideo-pa.googleapis.com`) for its name and length, and Drive's download
  (`drive.usercontent.google.com`, which may send it on to a `*.googleusercontent.com` host) for the file itself,
  answering the page Drive shows before a file too large to scan for viruses. Google sees the computer's IP address
  and which file is asked for. Sedjem doesn't sign in, so it sends no account or cookie of yours, and it reads only
  files shared with anyone who has the link. For a link to a Drive folder, Sedjem asks `drive.google.com` for the
  folder's embedded view (`/embeddedfolderview`), a page with the folder's name and each file's name, type and id,
  sending the folder's id (and the link's `resourcekey`, if it has one) and nothing else of the link; Google sees the
  computer's IP address and which folder is asked for, and Sedjem keeps no cookie it sets. Sedjem follows no
  redirect from that page and asks for nothing else on it, such as its thumbnails. Each file you pick is then asked
  for as a file's link is, above.
- Aptabase ([privacy policy](https://aptabase.com/legal/privacy)), for anonymous usage counts, at `eu.aptabase.com`
  (a copy built with a key from Aptabase's US region uses `us.aptabase.com`). A few times a month Sedjem sends
  anonymous counts, so that the project knows how many installs use it and what they use: the version, the system
  and the computer in broad terms, some settings (among them whether Sedjem starts when you sign in and whether it
  shows notifications), which models are downloaded, and how many transcriptions, exports and other actions there
  were, with which models. It never sends recordings, transcripts, titles, speaker names, file names, paths, links
  or keys, and no identifier, and nothing of a notification: not its text, nor that one was shown.
  By its terms, Aptabase uses the IP address only in memory, to find the country and region and to make a
  pseudonymous hash that changes every day, and doesn't store it. [Usage counts](13-usage-counts.md) lists every
  event and value, and how the public totals are made from them.
- The hosted transcription service you choose, with your own API key. A recording goes to one only when you pick
  it and tick the box that allows the upload, each time, and that provider's own privacy policy applies to it.
  [The app notes](09-app.md#the-models-and-their-settings) say what each one keeps and whether it trains on the
  audio.

| Hosted service | Privacy policy |
|---|---|
| ElevenLabs | [elevenlabs.io/privacy-policy](https://elevenlabs.io/privacy-policy) |
| Speechmatics | [speechmatics.com/legal/privacy-policy](https://www.speechmatics.com/legal/privacy-policy) |
| Google Gemini | [policies.google.com/privacy](https://policies.google.com/privacy) |
| Deepgram | [deepgram.com/privacy](https://deepgram.com/privacy) |
| AssemblyAI | [assemblyai.com/legal/privacy-policy](https://www.assemblyai.com/legal/privacy-policy) |
| Azure AI Speech | [Microsoft's privacy statement](https://www.microsoft.com/privacy/privacystatement) |
| OpenAI | [openai.com/policies/row-privacy-policy](https://openai.com/policies/row-privacy-policy/) |
| Groq | [groq.com/privacy-policy](https://groq.com/privacy-policy) |
| Mistral | [legal.mistral.ai/terms/privacy-policy](https://legal.mistral.ai/terms/privacy-policy/) |

## Turning the usage counts off

The counts are on by default, and nothing is sent before Sedjem has said so, on its first start or on the Privacy
page of the Windows installer. Any of these turns them off:

- unticking *Send anonymous usage counts* on the installer's Privacy page, or installing silently with
  `/USAGECOUNTS=0`
- the switch *Send anonymous usage counts* in *Settings → About*, at any time
- `DO_NOT_TRACK=1` or `SEDJEM_NO_USAGE=1` in the environment Sedjem starts from

Once they are off, nothing is counted, and the counts not sent yet are deleted.

## The website

Sedjem's website, [sedjem.app](https://sedjem.app/), counts its visits anonymously, so that the project knows how
people find it and what they download. GitHub Pages serves it, and sees each visit as any web host does, under
GitHub's
[privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement). The
name sedjem.app is looked up at Cloudflare, the domain's DNS service; the pages do not pass through it. The pages load
nothing from other sites; the counts are the one thing they send elsewhere.

What is counted:

- `page_view`, each time a page is opened: which page (`en`, `ar`, or `404` for the page of a missing address), the
  size of the window as `phone` (under 700 pixels wide), `tablet` (under 1100) or `desktop`, the theme on show
  (`light`, `dark`, or `system` when the page follows the system's), the site whose link led there, as its host
  name alone, such as `github.com`, or `none`, and the tag of a shared link: a link to the website in a post can end
  in `?src=linkedin` (or `utm_source=linkedin`), since many apps don't say which site a visit came from. The tag is
  sent as `source`, only when it is one of `linkedin`, `x` (`twitter` counts as `x`), `facebook`, `reddit`,
  `youtube`, `telegram`, `whatsapp` or `email`, and as `none` otherwise
- `download`, when a download button or link is clicked: `windows`, `linux` or `source`, where it was, at the top of
  the page (`hero`) or in the *Get Sedjem* section (`get`), and which page

Each event also has its time, a session number, the browser's language (such as `ar-EG`), the system in one word
(Windows, macOS, Linux, Android, iOS or other) and the version of Sedjem the page offers. The session number is the
second the page was opened followed by eight random digits; it is drawn again each time a page is opened and kept
nowhere, so it only ties a page view to the downloads clicked on that same page.

The counts go to Aptabase ([privacy policy](https://aptabase.com/legal/privacy)) at `eu.aptabase.com`, in its EU
region, as an app of their own, apart from the desktop app's. Like any server, Aptabase sees the IP address and the
browser's `User-Agent`; by its terms it uses them only in memory, to find the country and region and to make a
pseudonymous hash that changes every day, and doesn't store them.

The website never sets a cookie and keeps nothing in the browser for the counts (only the theme picked with its
button is kept there). It never sends the full address of the page that linked to it, nor the page's own address
(of that, only a tag from the list above), anything typed or read on the page, scrolling or time spent on it, or
anything that would tie one visit to another.

Nothing is counted when the browser has Do Not Track or Global Privacy Control turned on, or when a blocker stops
requests to Aptabase. A browser that automation drives (one whose `navigator.webdriver` is true, as Playwright,
Selenium and Puppeteer set it) isn't counted either. A copy of the pages anywhere but the published address, a local
preview or a page opened from the disk sends nothing either.

Their totals are published as the app's are ([usage counts](13-usage-counts.md#public-totals)): once a month, and
while a month runs, the month so far about once a week, each newer copy replacing the last. The month so far holds
headline numbers only: page views, visitors, the number of countries, download clicks and the visits, and for the app
the active and new installs, the number of countries, the transcriptions and the hours of audio. Each copy stays in
the repository's history, and two copies of the same month can be subtracted. A breakdown in both copies would show
the values of one install that started between them, so the month so far has no breakdown. One copy, November 2026
to 9 November, went in with every breakdown before this rule. The finished November keeps its breakdowns only when at
least three installs (or, for the website, three visitors) came after that copy; with fewer, it has headline numbers
only too. The check counts those installs as one group, not each value. The difference can still show that one or two
of them have a value the finished month names, such as a country or a graphics card. It also ties that value to any
value they all share, such as their country, and to a value that goes with it, as CUDA goes with an NVIDIA card. So it
can show much of one install's values, as the totals of one month with three installs can, since the hardware counts
are not folded. A country, a system, a site that linked to the website or a tag is named only when at least three
visitors came with it that month. One part has no such rule: the visits, which the website draws as a world map, a
list of countries, a list of months and a calendar. A visit is
one session of page views and download clicks, and the totals hold only how many visits there were, how many came from
each country and how many on each day. The countries of the visits are not folded, so a country with one or two visits
shows on the map. Nothing is kept for a single visit: no hour, system or device of one, no region, no language, no tag
of a link, no IP address, no session number and no hash of a user. The desktop app's totals stay totals, with the
three-install rule.

The website shows these numbers in its section "Sedjem in numbers": the newest finished month and, beside it, the
headline numbers of the month so far, then the breakdowns of the newest finished month: those of the desktop app's
totals (countries, regions, the computers' system, graphics card and memory, how Sedjem was installed, its version, the
model, language and length of recordings) and of the website's (the visitors' countries, their devices and systems, the
sites and tags of links they came from). The visits are those of all time: the totals of every month, added up by
country on the map and by month in a list, with the days of the newest period in the calendar. One line adds up the
website's page views, visitors and download clicks of every month. Every breakdown
but the visits folds a value
into "other" when it has fewer than three of what it counts: installs for the app's, transcriptions for the runs,
visitors for the website's countries, systems, sites and tags, and page views for the devices, which the totals count
by page view.

## Another computer of yours

Sedjem can send a recording to another computer of yours on the same network, which transcribes it and sends the
transcript back ([running jobs on another computer](15-remote-runs.md)). Nothing goes to a third party, and nothing is
sent until the two computers are paired with a one-time code.

- What travels: the recording as 16 kHz FLAC, with the model and the options, from the computer that sends it; and
  back, the transcript with the facts of the run (the device, the model's file, the memory used, the version of Sedjem,
  and the other computer's maker, model, processor, memory, system and graphics cards).
- To whom: only the computer it was paired with, over the local network (private addresses, or Tailscale's), encrypted,
  with that computer's certificate checked each time. The form asks before the first recording goes to each computer.
- What stays there: the recording and its job are kept apart from that computer's own library and deleted once the
  transcript is back, or a day after the job ended.
- Switching it off: *Run jobs for other computers* in *Settings → Other computers* is off by default; turning it off
  stops the port and deletes the recordings sent there. Removing a computer from either list ends the pairing.

## Assistants

An assistant connected over MCP, such as Claude Desktop, Cursor or VS Code, reads the transcripts that
*Settings → Assistants* allows, on the computer. What it reads then goes to the assistant's own model and service,
under that service's terms. It never gets the audio, the keys, the settings or the paths of files and folders on the
computer ([assistants](11-assistants.md)).
An assistant usually starts Sedjem's server itself. When you turn on *Let assistants connect over HTTP*, Sedjem also
answers assistants at an address that only this computer can reach (127.0.0.1), and only with a token that you copy into
the assistant's setting. It is off by default, and nothing more is sent anywhere.
When you turn it on, an assistant can also start transcriptions in the app: of YouTube and Google Drive links, of
recordings in the folders you chose, and with a hosted model only if you allow that too. Such a transcription is
like one you start yourself: a link is downloaded from YouTube or Google Drive, and a hosted model gets the
recording, as described above.

## Changes and contact

This policy is kept in the repository with the code, and its history shows every change. Questions about privacy
can be asked in [the project's issues](https://github.com/MohammedEl-sayedAhmed/sedjem/issues).
