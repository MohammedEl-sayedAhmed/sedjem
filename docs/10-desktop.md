# The desktop app (Windows, Linux and macOS)

Sedjem ([the app](09-app.md)) also runs as a desktop application, with its own window, a Start menu
or application menu entry, models downloaded from inside the app, a Windows build and installer, and an app for macOS.
It is the same code, the local server and the web interface, shown in a native window, so every
feature works the same way in the browser and on the desktop.

It builds, installs and runs on Windows and Linux, and the checks below pass. macOS is newer and has
[less](#the-disk-image-for-macos). It can update itself
([updates](12-updates.md)), and on Windows it is on winget too
([winget](#winget)). Code signing, updating the Linux build in place and Linux packages are not done yet (see the
end of this page).

## Run it

| | From source | Desktop build |
|---|---|---|
| Linux | `./app.sh --desktop` | `dist/Sedjem/Sedjem` |
| Windows | `.\app.cmd` (after the one-time setup below) | Start menu → Sedjem (installer), or `Sedjem.exe` |
| macOS | `./app.sh --desktop` | Sedjem in *Applications*, from the [disk image](#the-disk-image-for-macos) |

To set up on Windows from source, once: install Python 3.12, then in the project folder, in PowerShell
or the Command Prompt, run `py -3.12 -m venv .venv` and
`.venv\Scripts\pip install -r requirements.txt -r requirements-desktop.txt`. With uv, run
`uv venv .venv --python 3.12` and `uv pip install --python .venv -r requirements.txt -r requirements-desktop.txt`.
`.\app.cmd` starts Sedjem without a console, so when nothing opens, `.venv\Scripts\python -m app.desktop`
shows the reason.

Sedjem picks the first of these that works:

1. A native window (pywebview) using the system's web engine: Edge WebView2 on Windows (part of
   Windows 10 and 11), WebKit on macOS, GTK WebKit or Qt on Linux. It adds native *Open* and *Save*
   dialogs: recordings picked with *choose files* are read in place rather than copied (several become a course),
   *Choose folder* adds a folder's recordings as a course, read in place too, and exports are saved where you
   choose (the dialog opens in the folder of the recordings for a folder course, and *Into a folder* never
   replaces a file that is already there). On Windows, Sedjem first checks that the WebView2 runtime is
   installed, because without it pywebview would quietly fall back to the old Internet Explorer
   engine, which can't run the app.
2. An app-mode browser window: Edge, Chrome, Chromium or Brave with `--app` (no tabs or address bar)
   and a profile of its own. On Linux this is used when neither GTK WebKit nor Qt is available, as on
   the test laptop.
3. A tab in the default browser.
4. If no window of any kind can be opened, the server keeps running and Sedjem shows its address
   (in a message box on Windows), so any browser can use it.

On Linux the desktop app keeps `~/.local/share/applications/sedjem.desktop` current, so Sedjem is
in the application menu and its window shows the Sedjem icon: the browser window gets the window class
`Sedjem` (`--class`), which the entry names. Only X11 keeps that class, so on a Wayland desktop the
browser window is drawn through XWayland; otherwise the taskbar would show the browser's icon. On
Windows the built `Sedjem.exe` carries the icon, and from source the window takes it from
`desktop/sedjem.ico`.

Closing the window leaves Sedjem running in the tray ([the tray](#the-tray)); *Quit Sedjem* in *Settings* and *Quit*
in the tray's menu quit it. `--browser` skips the native window, `--server` (or `--no-window`) runs only the
server, with no tray, and `--port N` picks the port (by default a new free one at each start). `--hidden` starts
Sedjem in the tray without a window, which is what the start at sign-in runs. `--quit` starts nothing: it asks the
Sedjem that is running to quit, as *Quit Sedjem* does, waits until it has stopped, and ends with status 0, or with 1
when Sedjem still answers after a minute; with none running it ends at once with 0. The Windows installer also adds
a *Sedjem (browser window)* shortcut, which starts it with `--browser`. `Sedjem --mcp` opens nothing: it is the
command an assistant such as Claude Desktop runs to read the transcriptions over MCP, answering on standard input
and output ([assistants](11-assistants.md)).

On Linux the native window needs Python bindings for one of the two engines. On KDE the simplest
is Qt: `pip install "pywebview[qt]"` (about 150 MB). On GNOME it is GTK WebKit, which needs the
system package `gir1.2-webkit2-4.1` and PyGObject in the virtual environment. Without either, the
app-mode browser window is used, which works just as well apart from the native dialogs.

## The tray

The desktop app keeps running after its window is closed, with an icon in the tray, so that long transcriptions go
on, and assistants and your other computers still reach it
([#155](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/155)). Every desktop start gets the icon, with any of
the windows above, `--browser` included; `--server` and `python -m app` get none. The three switches are in
*Settings → Desktop* ([the Desktop tab](09-app.md#the-desktop-tab)).

| | Windows | Linux |
|---|---|---|
| Where the icon is | beside the clock, at first under the `^` arrow; Windows lets you drag it out | the top bar on GNOME, the system tray on KDE Plasma |
| A click | opens the window | on GNOME it opens the menu, and a double click opens the window; where the tray passes a single click on, as KDE Plasma does, that opens the window |
| The menu | a right click: *Open Sedjem* and *Quit* | *Open Sedjem* and *Quit*, and above them, while transcriptions run or wait, a grey line that says how many |
| The tooltip | Sedjem, and how many transcriptions run and how many wait | the same where the tray shows one; GNOME shows none |
| How it is made | `NotifyIcon` through pythonnet, which the native window uses already (`app/tray_windows.py`) | the StatusNotifierItem protocol over D-Bus, through jeepney (`app/tray_linux.py`) |

[AgDR 27](agdr/AgDR-0027-tray-icon-and-notifications-on-windows-and-linux.md) says why these two.

Closing the window hides it, and Sedjem leaves the taskbar. The first time, a notice says that Sedjem is still
running, where its icon is and how to quit. A click on the icon, *Open Sedjem*, a click on a notification or
starting Sedjem again brings the window back as it was. With *Keep running when the window is closed* off, closing
the window quits Sedjem, as it did before. When Windows shuts down or signs you out, Sedjem closes without holding
it up.

*Quit* in the tray's menu quits at once when nothing runs. While transcriptions run or wait, those for [other
computers](15-remote-runs.md) too, it opens the window, which asks the same question as *Quit Sedjem* in
*Settings*. Either way it is a proper exit, as every other way out is: a recording that is being read then
starts again at the next start and doesn't count as a crash ([what the app does](09-app.md#what-it-does)).

A browser window (2 above) works the same: closing it leaves Sedjem in the tray, and the icon opens a new one. A
tab in the default browser (3), and a browser window that an already running browser took over, are windows that
Sedjem can't see, so it can't learn that they were closed. They count as open until *Quit*, and no notification
shows meanwhile.

Sedjem can't bring any browser window to the front. So while one is open, perhaps behind other windows, a click on
the icon or *Open Sedjem* opens one more; within 5 seconds of the last one it doesn't, so a double click opens one.
Sedjem hides when the last of its windows closes, and *Quit* closes them all, except the default browser's tabs.

### Without a tray

A Linux desktop may show no tray icons: GNOME does only with the AppIndicator extension, which Ubuntu turns on.
Sedjem asks the desktop whether a tray exists, at the start and whenever that changes. Without one, closing the
window quits Sedjem, as before, so that nothing is left running out of sight, and the switches in *Settings →
Desktop* say why they can't be turned; a start at sign-in that is on can still be turned off. A desktop that has
only the older kind of tray (XEmbed) counts as having none.

A start with `--hidden` waits up to 30 seconds for a tray, then opens the window. When the tray goes away while the
window is hidden, Sedjem keeps running and the icon comes back with the tray; GNOME takes the tray away while the
screen is locked. After two minutes without a tray, with the screen not locked, the window opens.

### Notifications

While the window is hidden, or was never opened after a start with `--hidden`, a transcription that finishes, fails
or is cancelled gives a notification, unless *Show notifications* is off. A minimised window counts as open and
gives none.

- The title is the transcription's title, never its file's name or path. Below it: *Transcribed* with the length
  and the number of speakers, *Failed* with a short reason, or *Cancelled*. A reason that has a path, an address
  (of a website or a computer), a file's name or what could be a key in it is replaced with where the transcription
  stopped, since a notification can show on the lock screen.
- A course gives one notification, about two seconds after its last lecture ended, with how many lectures were
  transcribed, failed and were cancelled. A lecture that was tried again counts once, as it ended last.
- A recording that Sedjem gave up at its start, because Sedjem had closed twice while it read it
  ([what the app does](09-app.md#what-it-does)), gives one too when Sedjem started hidden.
- A transcription run here for another computer gives one too. One that an assistant started gives none: the
  assistant follows it.
- A click opens that transcription, or a course's first lecture. On Windows the click works only while the
  notification's banner shows; from the notification centre later it does nothing.

### Start at sign-in

*Start Sedjem when you sign in* writes a start-up entry for your own account, which starts Sedjem with `--hidden`.
Turning it off removes the entry.

| | The entry | What it starts |
|---|---|---|
| Windows | the value `Sedjem` under `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run` | `"<folder>\Sedjem.exe" --hidden`, or `app.cmd --hidden` from source (a console window can flash for a moment then) |
| Linux | `~/.config/autostart/sedjem.desktop` (`$XDG_CONFIG_HOME/autostart` when that is set) | the build with `--hidden`, or from source Python in the project folder with `-m app.desktop --hidden` |

The command holds the full path, quoted, and nothing that Windows or the desktop would expand. Each desktop
start with the switch on writes the entry again when it is missing or points elsewhere, so it follows a Sedjem
folder that moved. On Windows the command must be shorter than 260 characters, and Sedjem says so when the
folder's path is too long. Task Manager's *Startup apps* lists the entry and can turn it off, and the switch in
Sedjem then still says on. A Linux desktop's own start-up settings can turn it off the same way (`Hidden=true`
or `X-GNOME-Autostart-enabled=false` in the file), and Sedjem leaves such an entry alone; turning the switch in
Sedjem off and on again writes a working one. Sedjem already running when the entry starts it changes nothing:
the second start ends at once.

### What was checked, and what not yet

The tests run the Linux tray, its menu and its notifications against stand-ins on a D-Bus daemon of their own, and
the desktop app itself on it: started hidden, opened from the tray's menu, and stopped in each of its ways while a
recording is read. On the workflows' Windows runner the tests make the real icon and run its menu by code, and the
installer test covers `--quit` and the uninstaller.

After each Desktop build a script installs it on GitHub's Windows 11 machine and on Windows Server and clicks with a
real mouse, with another program in front ([the pipeline](14-pipeline.md#clicks-on-the-tray)): the notice at the first
close, the icon, its menu, a transcription's notification, *Quit* with its question, and the start-up entry, which
Windows' list of startup apps must have as on.

On 24 and 25 December 2026 the same was tried on a laptop with Windows 10. With the preview 0.3.11-preview.20261224.2:
the icon, its menu, *Quit* with its question, the start-up entry, and a restart of the computer with *Start Sedjem when
you sign in* on. Sedjem didn't hold up the restart, and after signing in it started by itself, with its icon and
without a window. With the build of pull request #265: the clicks on the first notice and on a transcription's
notification, and on the icon once more.

On 23 December 2026 the app ran from source in a GNOME Shell 50.1 of its own, without a screen, with Ubuntu's
AppIndicator extension, a mouse driven by code and Brave as the window. The icon and its menu, a single and a double
click, the window hidden and brought back, the first notice, the notifications with their click (also later, from
GNOME's list), *Quit* with its question, the start-up entry, the desktop without the extension, the icon's return
after the state GNOME has while the screen is locked, and an update's restart all worked.

What nobody has checked yet: on Windows 11, a restart with the switch on, and a computer with an x64 processor
(GitHub's Windows 11 machine has an ARM one, which emulates it); on GNOME, a real sign-out and sign-in, a real lock of
the screen and a shut-down; the packaged Linux build; and KDE Plasma, which was not run at all.

## Where things are kept

| | Data folder (transcriptions, keys, downloaded models, `sedjem.log`) |
|---|---|
| From source | the project folder, as before (`app_data/`, `models/`) |
| Windows build | `%LOCALAPPDATA%\Sedjem` |
| Linux build | `~/.local/share/sedjem` |
| macOS build | `~/Library/Application Support/Sedjem` |

`SEDJEM_HOME=<folder>` overrides it. Uninstalling keeps this folder.

## Uninstall

- Windows: in *Settings → Apps → Installed apps* (*Apps & features* on Windows 10), choose *Uninstall* beside
  Sedjem, or right-click Sedjem in the Start menu and choose *Uninstall*.
  `winget uninstall MohammedElsayedAhmed.Sedjem` does the same. This removes the program and its shortcuts. The
  uninstaller first asks a Sedjem that is running to quit, also one in the tray with no window, and waits for it;
  the transcriptions that run are stopped. It also removes the entry that starts this installation when you sign
  in. The data folder, `%LOCALAPPDATA%\Sedjem`, stays with the transcriptions, keys and models; delete it to remove
  them too.
- Linux build: quit Sedjem from its tray icon, or with `Sedjem --quit`, then delete the unpacked `Sedjem` folder,
  `~/.local/share/applications/sedjem.desktop`, the menu entry that Sedjem keeps, and
  `~/.config/autostart/sedjem.desktop`, the start-up entry, when *Start Sedjem when you sign in* was on. The data
  folder, `~/.local/share/sedjem`, stays until it is deleted.
- macOS build: quit Sedjem and move it from *Applications* to the Bin. The data folder,
  `~/Library/Application Support/Sedjem`, stays until it is deleted.
- From source: delete the project folder, which holds the data too
  ([disk space and cleanup](08-disk-and-cleanup.md)).

## Models are downloaded in the app

A fresh installation has no local models. *Settings → Models*, or the button on a
model's card, downloads them:

| Model | Download | Source (pinned revision) |
|---|---|---|
| whisper-medium code-switching | 778 MB | Hugging Face `Seif-Eldeen-Sameh/whisper-medium-arabic-codeswitched-ct2`, plus the Whisper tokenizer |
| Cohere Transcribe Arabic | 1.6 GB | Hugging Face `handy-computer/cohere-transcribe-arabic-07-2026-gguf` |
| Whisper large-v3 | 3.1 GB | Hugging Face `Systran/faster-whisper-large-v3` (a copy already in the Hugging Face cache is used instead) |
| TitaNet-small, the default speaker model (speaker labels) | 40 MB | sherpa-onnx release, fetched together with the first model |

The other speaker models are downloaded only when asked, under *Speaker labels* on the same tab, which
shows their sizes and chooses the one that labels the speakers: TitaNet-large and 3D-Speaker CAM++ from
the same sherpa-onnx release, and NVIDIA's Nemotron-3-Diarization from Hugging Face
(`nvidia/Nemotron-3-Diarization`), a folder of three files
([speaker models](09-app.md#speaker-models)).

Every file is pinned in `app/config.toml` by URL (at a fixed revision), size and SHA-256. A download
resumes after a dropped connection (HTTP range requests) and only becomes the real file once the size
and checksum match. When the server gives a size other than the pinned one, or sends more bytes than that,
the file has changed at its source, and the download stops with a message that says so, since trying again
can't help ([#149](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/149)). Files can be deleted again
from the same screen. The nine hosted services (ElevenLabs,
Google, Deepgram, AssemblyAI, Microsoft Azure, Speechmatics, OpenAI, Groq and Mistral) need no download, only an
API key.

## Build it

```sh
pip install --require-hashes -r .github/locks/setuptools.txt
pip install --require-hashes --no-build-isolation -r .github/locks/source.txt
python desktop/build.py              # dist/Sedjem/ (Sedjem.exe on Windows); --console to debug
dist/Sedjem/Sedjem --self-test     # on Windows add --report selftest.json (a windowed app has no console)
iscc desktop/installer.iss           # Windows only (Inno Setup 6): dist/Sedjem-<version>-setup.exe
python desktop/dmg.py               # macOS only: dist/Sedjem-<version>-macos-arm64.dmg
```

Build on the system you are building for, since PyInstaller doesn't cross-compile. The build is one
folder, about 420 MB on Linux (CTranslate2, onnxruntime, sherpa-onnx, the FFmpeg libraries,
transcribe.cpp with its CPU and Vulkan backends, numpy); models and NVIDIA's CUDA libraries are not
included, and the app downloads them when asked. The same executable
runs the model worker (`Sedjem --transcribe …`), so each transcription still gets its own process,
and the assistants' MCP server (`Sedjem --mcp`).

The two locks are made for Python 3.12 and have the packages of the released app. A setup from source with `requirements.txt`
can't build it, because PyAV's own wheel has x264 and x265 ([FFmpeg in PyAV](#ffmpeg-in-pyav)). On macOS the locks still
have that wheel, so the build stops at the licence check until there is one of our own for macOS.

Build in an environment without the packages of `requirements-dev.txt`. PyInstaller follows every import it can:
with the tests' MCP SDK installed, huggingface_hub would bring it into the app, with pydantic, starlette and others.
The build stops, with their names, when it has a package that only the tests need. It doesn't recognise the ones that
Debian or Ubuntu installed, which an environment made with `--system-site-packages` can use. It also leaves out Python's
modules for a prompt (`readline`, with GNU Readline) and for dbm files (`_gdbm` and `_dbm`), which the app doesn't use.

On Linux the build also removes the debug symbols that many packages leave in their libraries, with PyInstaller's
`--strip`. That takes about 150 MB off the folder and 45 MB off the download. The code in the libraries stays the same,
but a debugger shows fewer function names when one of them crashes. One file, `libctranslate2`, stays exactly as its
package has it, because the licences of Intel's MKL and NVIDIA's CUDA runtime, which are inside it, allow no change.
Stripping it would save less than 1 MB of the download. `strip` can also leave a library in a state that Linux refuses
to load. The self-test wouldn't notice it in a library that only other processors or graphics cards need, so the build
checks every library, and stops with the names of the broken ones.

The Tests workflow ([`.github/workflows/tests.yml`](../.github/workflows/tests.yml)) runs the tests on
Windows and Linux for every push to main and pull request, and on Windows also sets Sedjem up from source
with the two locks, in PowerShell: with pip, checking that `.\app.cmd` starts it, and with uv, checking
that its self-test passes. [The pipeline](14-pipeline.md) describes all the workflows.

The GitHub Actions workflow [`.github/workflows/desktop.yml`](../.github/workflows/desktop.yml)
builds and checks the app on Windows, Linux and macOS. It runs the unit tests, then, in another environment
without the test tools ([locks](14-pipeline.md#locks)), a self-test from source and the build, and a
self-test of the build; on Windows also the real-model test, a native-window test and the installer,
which it uploads and keeps for 7 days. It runs when started by hand
(*Actions → Desktop build → Run workflow*, or `gh workflow run desktop.yml`), for a pull request that
changes how the app is built or started, for a release from the Release workflow
([cutting a release](14-pipeline.md#cutting-a-release)) or a version tag pushed by hand, and for the
nightly previews below, so it doesn't use Actions minutes on every push. A release or a preview also
publishes the Windows installer, the Linux archive, the disk image for macOS and `SHA256SUMS.txt` on GitHub, as a release or a
pre-release.

## The disk image for macOS

On macOS `desktop/build.py` also makes `dist/Sedjem.app`, and `desktop/dmg.py` packs it into
`Sedjem-<version>-macos-arm64.dmg`. Open the image and drag Sedjem onto the *Applications* folder in it. It is for Macs
with Apple silicon and macOS 14 or later, which is what the libraries of PyAV and ONNX Runtime are built for.

The app isn't signed with an Apple developer account, nor checked by Apple (notarised). So when the image comes from a
browser, macOS blocks the first start and says that it could not verify the app. To open it anyway, choose *Done*, open
*System Settings → Privacy & Security*, and choose *Open Anyway* beside Sedjem. That is needed once for each version. The
build signs the app ad hoc, without a name, since a Mac with Apple silicon starts no program without a signature.

macOS may also ask whether Sedjem can receive the keys you press in other apps (*Input Monitoring*). Sedjem doesn't need
it, and works when you refuse.

What the app doesn't have on macOS yet:

- a tray icon, so closing the window quits Sedjem, and stops a transcription that is running;
- notifications, and *Start Sedjem when you sign in*;
- *Update now*: download the new image, and replace the app in *Applications*. The data folder stays.

Cohere can run on the Mac's GPU, through Metal. Whisper runs on the processor, since CTranslate2 has no support for
Apple's GPUs.

The icon, `desktop/sedjem.icns`, is `docs/brand/sedjem-icon-colour.svg` at 824 of 1024 pixels, the margin of macOS's own
icons, in the ten sizes that `iconutil` takes.

## Third-party notices

Every build has the file `THIRD-PARTY-NOTICES` beside Sedjem's `LICENSE`, in the `_internal` folder. It lists every
package and native library in the build, with its version, its licence and the full text. Settings → About shows
where the file is, and the installer's licence page names it. [`desktop/notices.py`](../desktop/notices.py) writes
it at the end of the build, from PyInstaller's own records of what it put in. The licences come from the installed
packages, from Python and, for the libraries a Linux build takes from the system, from Debian's or Ubuntu's
copyright files.

A new package that brings its licence needs no work. [`desktop/licences/`](../desktop/licences/) has what the
packages don't say themselves: `bundled.toml` names the other projects inside them, and beside it are the texts that
some wheels leave out, each with the address it was copied from. The table also states a package's licence where the
package's own metadata is wrong or too long for a line, as PyInstaller's is.

The build stops, with a list, when it finds one of these:

- a package without a licence text, or a file that belongs to no package;
- a native library that `bundled.toml` doesn't name;
- a package at another version than the one its entry was checked at;
- a package, a library in one, or a library of the Linux system, that is under the GPL alone, with no exception and no
  other licence to choose. A package whose metadata names no licence needs one in `bundled.toml`, and so does every
  library of the system, under `[system]`;
- a package, or a library in one, that is under the LGPL and has no address for its source in `bundled.toml`;
- a part of PyInstaller that its exception for programs isn't for. `bundled.toml` lists the folders that can be in a build.

`tests/test_notices.py` checks the packages for the same before any build. What is compiled into a library has no
such check, so it needs the look described below. A Linux build needs Debian or Ubuntu, since it asks `dpkg` who owns
the system's libraries.

For everything under the LGPL, the notices say where its source is, at the version in the build. For a library of the
system, that is the page of its version at Launchpad or, for a build on Debian, at snapshot.debian.org. One version isn't
known: mpg123 in soundfile's Windows library. The notices say so, and name the page with all of its versions.

### What is listed

Every package and native library has an entry, and so has a project whose code is compiled or copied into one of them.
That is a project which its build takes in as files of its own: a download, a submodule, a folder, or a single file or
header. JavaScript counts too, such as meriyah and astring in yt-dlp-ejs.
It is also one that shows under its own name in the finished library, as PyTorch's kernels do in CTranslate2. A small
one inside a bundled library has an entry of its own, such as Darts-clone, or is in that library's note with its text,
such as x264's `x86inc.asm` in dav1d. A package that ships a notice file for what is inside it needs nothing more, as
onnxruntime does.

These are left out:

- the Rust crates inside tokenizers and cryptography, and the C and C++ code that the crates bring: Oniguruma and
  esaxx in tokenizers. OpenSSL in cryptography is listed;
- headers that only describe something outside the build, such as those of Vulkan, CUDA, MPI and Windows. The
  nv-codec-headers and AMD's AMF headers in FFmpeg are listed, since its build downloads each as a project;
- what a compiler or a generator adds to its output, such as GCC and Cython;
- code that a project adapted in its own source files, where that source has the notice.

### A new version of a package

For a new version of a package in the table, look at its wheels for Windows and for Linux. These show the libraries
and notice files in a wheel, the libraries that one loads, and the traces of what is compiled in:

```bash
unzip -l PACKAGE.whl | grep -iE '\.(so|pyd|dll)|licen|notice|copying'
objdump -p LIBRARY | grep -E 'NEEDED|DLL Name'
strings -a LIBRARY | grep -iE 'copyright|version [0-9]|third_party|_deps/'
```

Not every project leaves a trace. Its build files at the version's tag name the rest: `CMakeLists.txt`, `.gitmodules`,
the folders for other projects' code, and the workflow that makes the wheels. Compare that with the package's part of
`bundled.toml`. Change the entries and the texts that changed, and then the version.

### FFmpeg in PyAV

The builds and the checks use PyAV wheels of our own, whose FFmpeg has no x264 and no x265. Both are under the GPL.
Sedjem's author also offers it under commercial licences ([ADR 4](adr/0004-agpl-with-commercial-licences.md)), so a build
can't contain parts that are under the GPL alone. A setup from source with `requirements.txt` gets PyAV's own wheel from
PyPI, with both ([AgDR-0035](agdr/AgDR-0035-pyav-wheels-without-the-gpl-encoders.md)). A build with PyAV's own wheel stops.

These are the facts for 18.1.1+lgpl1, our build of PyAV 18.1.1:

- The FFmpeg libraries are version 8.1.3, and each reports "LGPL version 3 or later". The text is in the library files.
- Their configuration, also in the files, has `--enable-version3`. It has none of `--enable-gpl`, `--enable-nonfree`,
  `--enable-libx264` and `--enable-libx265`, and no x264 or x265 library is in the wheel.
- The wheels are made with PyAV's own build,
  [pyav-ffmpeg 8.1.3-1](https://github.com/PyAV-Org/pyav-ffmpeg/tree/8.1.3-1), without the two packages. FFmpeg's own
  `configure` counts both as GPL libraries. PyAV's build moves them to the libraries that need only `--enable-version3`,
  and ours leaves that change out, so a build that asks for x264 again stops.
- The wheels, the source of every library in them and the script that changes PyAV's build are in
  [their release](https://github.com/MohammedEl-sayedAhmed/pyav-lgpl-wheels/releases/tag/18.1.1-1).
  The notices of each Sedjem build name that address.

A test reads the licence and the options from the installed wheel on both systems.

For a new version of PyAV or of its FFmpeg, the wheels are built first. Then `.github/locks/av.in` gets their addresses,
`bundled.toml` the version and the address of the release, and the locks are made again. Dependabot sees neither the
wheels nor a new PyAV that the range in `requirements.txt` already allows.

## Releases and nightly previews

Each build carries a stamp, `app/_build.json`, which tells Sedjem what it is running when it looks
for [updates](12-updates.md): the version, the commit it was built from and that commit's date, the
channel (`stable` for a release, `preview` for a nightly preview) and when it was built.
`desktop/build.py` writes it for the build and removes it again, so a copy run from source never has
one; from source, Sedjem reads the commit from `.git`. The workflow sets the version and the channel
with `SEDJEM_VERSION` and `SEDJEM_CHANNEL`; without them they come from `app/__init__.py`.

On Windows, `desktop/build.py` also gives `Sedjem.exe` a version resource, which Windows shows in the file's
properties: Sedjem as the product, the author, the copyright, and the version in full (`0.3.1-preview.20261030`
for a preview) and as the four numbers an .exe holds (0.3.1.0). `desktop/installer.iss` gives the installer the
same product and version, and the workflow checks both files.

The Windows installer has an update mode for Sedjem's own updates:
`Sedjem-<version>-setup.exe /SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /UPDATE=1`
installs over the existing installation without asking anything, closes Sedjem if it is still
running, and starts the new version when it is done. It first removes the program files of the
version it replaces (the `_internal` folder), so nothing of the old version is left beside the new
one, and it never touches the data folder. A silent installation without `/UPDATE=1` still starts
nothing. Every installation over an existing one first runs `Sedjem.exe --quit`, since Sedjem can be running in
the tray with no window to close; a version from before the tray doesn't know the flag and ends at once.

The Desktop build workflow tries this on Windows: it installs the new installer into a
temporary folder, installs it again over itself in update mode, and checks that the old files are
gone, the data folder is kept, and Sedjem started from the installed folder and answers. It checks that
`Sedjem.exe --quit` stops a Sedjem that runs, and that the uninstaller, started while Sedjem runs with a start-up
entry written, stops Sedjem and removes the program and the entry. It then installs the newest release, starts
it, and runs the new installer over it the way *Update now* does (setup starts in its update mode and Sedjem
quits), and checks that the new version starts from the installed folder with the data kept.

The Nightly preview workflow ([`.github/workflows/preview.yml`](../.github/workflows/preview.yml))
runs once a day. It takes the newest commit on main whose Tests workflow passed on Windows and Linux,
and builds it only when neither the newest release nor the newest preview contains it already. The
build goes through the Desktop build workflow, with all its checks, and is published as a
pre-release with the same files as a release and notes that link to its commit. Its version is the
next patch after the newest release and the date: after 0.2.0 comes `0.2.1-preview.20261021`, and a
second preview on the same day is `0.2.1-preview.20261021.2`, so a preview sorts after the release
before it and before the next one. Previews are removed together with their tags after a week,
except the newest, and releases are never touched. `gh workflow run preview.yml` runs it at once. A
preview tag pushed by hand is published the same way, once the Desktop build workflow has checked
that it follows the newest release. The script that decides all this,
[`.github/scripts/preview_plan.py`](../.github/scripts/preview_plan.py), describes the rules at its
top.

## The installer's Privacy page

Installed by hand, the installer shows a Privacy page after the licence: what Sedjem sends, a link to the
[privacy policy](privacy.md), and the box *Send anonymous usage counts*, ticked unless the counts were turned off
before. The page counts as Sedjem's first-start notice. Its choice goes into `installer.json` beside `Sedjem.exe`,
which Sedjem applies on its next start to whichever data folder it uses (`SEDJEM_HOME` included), then deletes:
unticked, the counts are turned off; left ticked, they are on unless a choice was made before. In an installation
for all users the file stays in *Program Files*, where it can only turn the counts off, for each user who hasn't
chosen yet. A silent installation, as winget and *Update now* run it, shows no page and changes nothing, unless
`/USAGECOUNTS=0` turns the counts off.

## winget

Sedjem is on winget, Windows' package manager, as `MohammedElsayedAhmed.Sedjem`:

```powershell
winget install MohammedElsayedAhmed.Sedjem
winget upgrade MohammedElsayedAhmed.Sedjem
```

winget downloads the installer from the release page and checks its SHA-256. Microsoft reviews each version before
winget offers it, so a new one can arrive there later than on the release page.

winget accepted the first version, 0.3.1, on 14 December 2026. [`packaging/winget/`](../packaging/winget/) has its
manifests, written by `packaging/winget/make.py` from the version and the installer's SHA-256. Since then, the Desktop
build workflow's winget job sends each release to winget with wingetcreate, as a pull request to
microsoft/winget-pkgs. The job runs only while the `WINGET_TOKEN` secret exists, a classic token with the
`public_repo` scope, and never for a preview.

## Self-test

`Sedjem --self-test [--window] [--models] [--report file.json]` checks an installation without
touching your data. It checks that the tray's library loads (pythonnet on Windows, jeepney on Linux), which a build
must carry, that the icon's file is there, and reports whether this desktop has a tray; none is no failure. It
starts the model process and has it import everything a local run needs,
checks that the interface and API answer, then uploads a generated tone, converts it to 16 kHz FLAC
and has it "transcribed" by a stand-in for the ElevenLabs API on 127.0.0.1. It also converts a
generated MPEG-4 clip to the video the job page shows. That fails if the video isn't H.264, but on Linux
VP9 is right too. It starts the assistants' server (`Sedjem --mcp`) the way an assistant does, on a data
folder with one transcription, and checks over pipes that it answers in both versions of the MCP
protocol with nothing else on its output. It checks assistants over HTTP too, on a free port: a search in both versions,
and that a request without the token is refused. With `--window`, a native window opens, loads the app and closes, and
where a tray exists its icon is made first and removed after. With `--models`
(about 820 MB of downloads into a temporary folder), whisper-medium and the voiceprint model are fetched with the app's own downloader, and a
public 11-second speech sample (JFK, from the openai/whisper repository) is transcribed with speaker
labels. On the test laptop that gave *"and so my fellow americans, ask not what your country can do
for you…"* in 16 s.

## What changed to make it cross-platform

- No ffmpeg program is needed. Recordings are converted with PyAV, using the FFmpeg libraries that
  faster-whisper already ships, which takes about 7 s for 30 minutes of audio on the test laptop.
- Model runs start in their own process group on Linux, or with `CREATE_NO_WINDOW` on Windows, and
  are stopped the right way on each, so *Cancel* works on both.
- Text files are UTF-8 everywhere, including the model process's output. Windows would otherwise use
  a code page and fail on Arabic.
- Windows file locking: replacing a file that another thread is reading is retried, and progress
  updates that collide are skipped.
- `transcribe.py` works without the Unix-only `resource` module (peak memory is then not recorded).

## Verified so far

On the Linux test laptop:
- The unit tests: the app's API, the hosted-service parsers, downloads (resume, a server that ignores
  ranges, a checksum mismatch, a file that changed at its source, cancel), paths, the worker command and the
  forced-alignment path.
- The desktop build: `--self-test` passes, and it transcribed the public demo clip with Cohere (51 s)
  and whisper-medium (65 s), with 7 speakers told apart by voice, the same results as from source.
- A real model download (the 40 MB voiceprint model) through the build, with its checksum. Every
  other pinned URL was checked: the small files downloaded and verified, the large ones by their
  published size.

On Windows (GitHub Actions, `windows-latest`, 25 September 2026) all checks passed: the unit tests,
the self-test from source and of the built `Sedjem.exe`, the real-model test (whisper-medium and the
voiceprint model downloaded in 15 s, and the speech sample transcribed in 13 s: *"and so my fellow
americans, ask not what your country can do for you…"*), the native window (it opened, loaded the
app and closed, through Edge WebView2), and the installer (`Sedjem-0.1.0-setup.exe`, 77 MB). The
first Windows run found one real bug: reading a job's status file while another thread replaced it
failed on Windows, never on Linux. Such reads are now retried. The whole run took about 4 minutes.

Not yet tested on Windows: the native open and save dialogs, and a long local transcription by
hand. The tray has [a section of its own](#what-was-checked-and-what-not-yet).

## Not done yet

- Code signing. The installer isn't signed, so when it comes from a browser, Windows SmartScreen warns that its
  publisher is unknown ("Windows protected your PC"); *More info*, then *Run anyway*, installs it. Sedjem's own
  updates don't show this warning ([updates](12-updates.md#the-windows-installer)).
- Smaller updates. Each update downloads the whole installer or archive, not only the files that
  changed ([updates](12-updates.md)).
- Updating in place on Linux. *Update now* runs the new installer on Windows, but on Linux it unpacks the
  new build beside the old one ([updates](12-updates.md)).
- macOS: a signature of an Apple developer account, a tray icon, notifications, the start at sign-in, *Update now*, and a
  build for Intel processors ([the disk image for macOS](#the-disk-image-for-macos)).
- Linux packages. There is no AppImage or .deb yet.
- Windows before 10 may lack WebView2, and the installer doesn't bundle its bootstrapper; Sedjem
  then opens in a browser window.
- GPU on real NVIDIA hardware. Cohere runs on any GPU through the bundled Vulkan backend, and Whisper on
  NVIDIA GPUs once the NVIDIA libraries are downloaded ([the command line](05-command-line.md#gpu)). The
  Vulkan path was measured on an integrated Intel GPU; the CUDA path is covered by tests with stand-ins
  but hasn't run on an NVIDIA card yet.
- Size: about 420 MB unpacked on Linux and 350 MB on Windows, which could shrink by dropping the
  unused CPU variants of transcribe.cpp.
