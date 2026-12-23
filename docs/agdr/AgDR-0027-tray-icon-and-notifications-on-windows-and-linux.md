---
id: AgDR-0027
timestamp: 2026-12-09T00:28:00Z
agent: claude-code
model: claude-fable-5-2
trigger: user-prompt
status: executed
---

# The tray icon and its notifications on Windows and Linux

> In the context of a desktop app that must keep running beside the clock after its window is closed (issue #155), facing a packaged Linux build that has no GTK and no Qt, an AppIndicator library that reports itself as deprecated, and a pystray whose icon has no menu without GTK, I decided to make the tray icon with NotifyIcon through pythonnet on Windows and with the StatusNotifierItem protocol over D-Bus through jeepney on Linux, and to send the notifications the same two ways, to achieve an icon, a menu and notifications in both desktop builds with one small new package and a sure answer to whether a tray exists, accepting protocol code that Sedjem owns, a single click that opens the menu on GNOME, no tooltip on GNOME, and a Windows notification whose click works only while its banner shows.

## Context

- Issue [#155](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/155) asks for a tray icon with a menu and a
  window that hides when it is closed. It also asks for a start at sign-in and for notifications with a click. Its
  Design Notes leave the technology open. They name two ways. The first is `NotifyIcon` through pythonnet on Windows
  with AppIndicator through GTK on Linux. The second is one package for both systems, such as pystray.
- `app/desktop.py` shows the app in one of three windows: pywebview's native window, a Chromium-family browser in
  app mode, or the default browser.
- The Windows build uses pywebview 6.2.1 with WinForms through pythonnet 3.2.1. Both are in the locks.
- The Linux build has no native window. The 0.3.7 Linux archive has 931 entries, and none is a `gi`, GTK, WebKit or
  Qt file. The locks pin no PyGObject and no Qt binding. So its window is a browser in app mode or the default
  browser, and the "GTK window" of the Design Notes does not exist there.
- pywebview 6.2.1 has no tray code.
- PyGObject 3.58.1 has only a source archive on PyPI. It compiles at install and needs system headers. No workflow
  installs system packages today.
- libayatana-appindicator prints at run time that it is deprecated. The line was in another app's log on the test
  computer.
- pystray 0.19.5 is LGPL-3.0, and its last release is from 2023-09-17. It needs Pillow and six, and python-xlib on
  Linux. Without GTK bindings it loads its `xorg` backend, which has no menu (`HAS_MENU` is False). Its Linux
  notification needs `gi`, and none of its notifications has a click callback.
- jeepney 0.9.0 is MIT and pure Python. It has no dependency. Its wheel is 49 KB, and it takes 300 KB installed.
- GNOME's AppIndicator extension, which Ubuntu turns on, limits every option. Its source has no tooltip code. A left
  click opens the menu. A double click calls the item's `Activate` method, when the item lists one.
- A trial ran on Ubuntu 26.04.1 with GNOME Shell 50.1 on Wayland:
  - On a private `dbus-daemon` with no display, against a stand-in tray and notification server, 10 of 10 checks
    passed. No watcher gave "no tray". A watcher that appeared later got the icon by itself. The menu was
    *Open Sedjem*, a separator and *Quit*. `Activate` and the menu both asked for the window. A click on a
    notification gave back the id of its transcription.
  - In the real session the shell read the item's properties, its introspection data and its menu within 0.07
    seconds. The watcher listed the item. Calls made as a host ran *Open Sedjem* and *Quit*.
  - The first version of the trial lost the shell's calls. jeepney's blocking call drops the calls that arrive while
    it waits for a reply. One loop that reads every message fixed it.
  - Not checked: the icon's look, a click with a real mouse, KDE Plasma, and everything on Windows.
- Microsoft's documentation gives these limits. The text of `NotifyIcon` has at most 63 characters on .NET
  Framework. A new icon starts in the overflow area. The user's `Run` key starts a program at each sign-in, and
  its command line has at most 260 characters.
- Reports from users of `NotifyIcon`, not Microsoft's documentation, say that `BalloonTipClicked` arrives only while
  the banner is on the screen.
- After the build, the committed tests ran the Linux side on a private `dbus-daemon` with no display: the icon, the
  menu, the notifications with their click, and the desktop app itself, started hidden, opened from the tray's menu
  and stopped by `--quit`. The Windows side ran only against stand-ins on Linux. The `NotifyIcon` tests and the
  installer's steps run on the Windows runner of the workflows. The Linux side was then checked in a GNOME Shell 50.1
  of its own; the checks on Windows 11 are still to be done
  ([what was checked](../10-desktop.md#what-was-checked-and-what-not-yet)).

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| Tray: `NotifyIcon` through pythonnet on Windows, AppIndicator through PyGObject and GTK on Linux (the issue's first way) | Windows needs no new package. Each system uses its own tray library | The Linux build has no GTK. PyGObject compiles at install, CI needs system packages, and the bundle grows by GTK. A click can only open the menu. The library reports itself as deprecated. It was not tried |
| Tray: pystray on both systems | One code path. A macOS backend exists | No menu in the Linux build. It cannot tell that no tray exists. Its notifications have no click. Four packages, about 21 MB on Linux. LGPL-3.0. The last release is from 2023 |
| Tray: `NotifyIcon` through pythonnet on Windows, StatusNotifierItem over D-Bus with jeepney on Linux | It works in the Linux build as it is. It knows whether a tray exists. The same connection sends the notifications and gets the click. A private bus tests it with no display. One MIT package of 0.3 MB, for Linux only | Sedjem owns the protocol code. The trial's scripts have 353 lines. Windows and KDE were not run. A desktop with only the older XEmbed tray counts as no tray |
| Tray: Qt's tray icon | One code path for Windows, Linux and macOS | Neither build has Qt. It adds about 150 MB. A second GUI toolkit runs in the process |
| Windows notifications: the icon's own, `ShowBalloonTip` | No new package. It also works for a source install | The click works only while the banner is on the screen |
| Windows notifications: a toast that starts a `sedjem:` link | The click also works later, from the notification centre | Six new packages. An app identity on the Start-menu shortcut. A new link scheme into the app. Not for a source install |
| Start at sign-in on Windows: the user's `Run` key | `winreg` is in the standard library. No admin right. A test can write and remove it | Task Manager can turn the entry off while the setting still says on |
| Start at sign-in on Windows: a shortcut in the Startup folder | The user sees a file | It needs COM to write the shortcut, and it is harder to test |

## Decision

Chosen: `NotifyIcon` through pythonnet on Windows and StatusNotifierItem over D-Bus with jeepney on Linux, with the
icon's own notification on Windows and the user's `Run` key, because the Linux build has no GTK and no Qt, the D-Bus
way knows whether a tray exists, and it adds one small package. The owner picked these on a page that showed the
options side by side, since the pick sets what both desktop builds carry.

- The icon on Windows: `app/tray_windows.py` makes a `NotifyIcon` with a `ContextMenuStrip` on its own STA thread.
  A left click and *Open Sedjem* open the window, and *Quit* quits. The icon comes from `desktop/sedjem.ico`, which
  the build adds as data. The tooltip stays under 64 characters.
- The icon on Linux: `app/tray_linux.py` registers a StatusNotifierItem and a `com.canonical.dbusmenu` menu on one
  D-Bus connection, in one daemon thread. `Activate` and *Open Sedjem* open the window. The icon is the app's PNG.
  GNOME shows no tooltip, so while transcriptions run the menu starts with a grey line that says how many.
- Whether a tray exists: on Linux, `org.kde.StatusNotifierWatcher` has an owner and its
  `IsStatusNotifierHostRegistered` is true. The app follows `NameOwnerChanged`, so the answer changes while it runs.
  With no tray the X quits, as before.
- Notifications on Linux: `Notify` on `org.freedesktop.Notifications` with the action `default`, on the same
  connection. The app keeps the notification's id with the transcription's id, and `ActionInvoked` opens it.
- Notifications on Windows: `ShowBalloonTip`, and `BalloonTipClicked` opens the last transcription named.
- Start at sign-in: the value `Sedjem` under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` on Windows, and
  `sedjem.desktop` in the user's autostart folder on Linux. Both start Sedjem with `--hidden`.
- The window: `app/background.py` holds the state of the window and the tray. It has no system call, so the tests
  run it with a fake tray and a fake window.
- The package: `jeepney==0.9.0` for Linux only, in `requirements-desktop.txt` and the locks. Windows gets none.

## Consequences

- Both desktop builds get the icon, the menu and the notifications. The Linux build needs no GTK and no Qt.
- Sedjem owns the code for two D-Bus protocols. A test runs it against a stand-in tray on a private bus.
- On GNOME a single click opens the menu and a double click opens the window. GNOME shows no tooltip.
- A Linux desktop with no StatusNotifierItem tray counts as no tray. The X quits there, as before.
- Sedjem can't bring a browser's window to the front. So the icon and *Open Sedjem* open one more when one is open.
- On Windows a click on a notification opens its transcription only while the banner shows.
- The user can turn the start-up entry off in Task Manager. The setting then still says on.
- macOS would need a third backend. The issue puts macOS out of scope.

## Artifacts

- `app/background.py`, `app/tray_windows.py`, `app/tray_linux.py`, `app/startup.py`, `app/desktop.py`,
  `app/server.py`, `app/config.py`, `desktop/build.py`, `desktop/installer.iss`, `requirements-desktop.txt`.
- Tests: `tests/test_background.py`, `tests/test_startup.py`, `tests/test_tray_linux.py`,
  `tests/test_tray_windows.py`, `tests/test_desktop.py`, `tests/test_windows_release.py`.
- [The desktop app](../10-desktop.md#the-tray) describes the tray for users.
- Issue [#155](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/155).
