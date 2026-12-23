"""The start-up entry: what starts Sedjem, hidden in the tray, when the user signs in (Settings → Desktop).

The setting start_at_sign_in is the source of truth and the entry follows it: the server writes or removes the entry
when the setting changes (app/server.py, POST /api/settings), and answers with the reason when it can't. A desktop
start with the setting on writes the entry again when it differs (repair()), which mends it after the folder moved;
with the setting off, a start leaves the entry alone.

  Windows   the value Sedjem under HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run, the user's own start-up
            entries, so no admin rights are needed. Windows runs no command there of 260 characters or more.
  Linux     sedjem.desktop in $XDG_CONFIG_HOME/autostart (~/.config/autostart), which the desktop reads at sign-in.

What the entry runs (command()):

  the desktop build   "<folder>/Sedjem" --hidden          (Windows: "<folder>\\Sedjem.exe" --hidden)
  from source         Linux: sh -c "<SCRIPT>" sedjem "<root>" "<python>", where SCRIPT changes to the project folder
                      and starts app.desktop with the flag. Windows: "<root>\\app.cmd" --hidden

On Linux the flag is inside the quoted script: after it, sh would take the flag as its own $0 and Python would never
see it. The two paths are arguments of their own ($1 and $2), so nothing in a path is read as part of the script.

An entry that is wrong fails at sign-in without a message, so each system has one function that quotes a path, and a
path that can't be quoted is refused with the reason.
"""
import ntpath
import os
import re
import sys
from pathlib import Path

from .config import FROZEN, ROOT, replace_file

NAME = "Sedjem"  # the Run value's name on Windows, and in lower case the autostart file's on Linux
FLAG = "--hidden"  # app/desktop.py: start without a window (app/updates.py leaves it out when it starts Sedjem again)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_LIMIT = 260  # Windows runs a command of this key only when it is shorter
SCRIPT = f'cd "$1" && exec "$2" -m app.desktop {FLAG}'  # from source on Linux: $1 the project folder, $2 Python
ENTRY = """[Desktop Entry]
Type=Application
Name=Sedjem
Comment=Start Sedjem in the tray when you sign in
Exec={exec}
Icon={icon}
Terminal=false
"""
# What no entry can hold: a control character, or a byte of a name that isn't UTF-8 (Python has it as half a pair)
CONTROL = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]")
OFF = re.compile(r"^(Hidden\s*=\s*true|X-GNOME-Autostart-enabled\s*=\s*false)\s*$", re.MULTILINE | re.IGNORECASE)


class StartupError(Exception):
    """Why the start-up entry couldn't be written or removed, in words for the user."""


# ---- the command ----------------------------------------------------------------------------------

def windows_quote(path):
    """A path as one argument of a Windows command line. A file name can't have a double quote on Windows, so one
    that has is refused, and so is a line break. Nothing else needs care: % is taken as it is."""
    path = str(path)
    if '"' in path or CONTROL.search(path):
        raise StartupError("the path of Sedjem has a character that a start-up entry can't have")
    return f'"{path}"'


def desktop_quote(arg):
    """An argument of a desktop entry's Exec line, in double quotes as the Desktop Entry Specification has it: inside
    them a backslash goes before " ` $ and \\, then every backslash is doubled, as in any string of such a file, and
    % is written twice, since Exec takes %f and its like. A line break can't be written at all."""
    arg = str(arg)
    if CONTROL.search(arg):
        raise StartupError("the path of Sedjem has a character that a start-up entry can't have")
    quoted = re.sub(r'(["`$\\])', r"\\\1", arg)
    return '"' + quoted.replace("\\", "\\\\").replace("%", "%%") + '"'


def windows_command(frozen=FROZEN, executable=None, root=ROOT):
    """What the Run value starts on Windows: the build itself, or app.cmd from source (a console window can flash
    for a moment at sign-in then)."""
    program = (executable or sys.executable) if frozen else ntpath.join(str(root), "app.cmd")
    return f"{windows_quote(program)} {FLAG}"


def linux_command(frozen=FROZEN, executable=None, root=ROOT):
    """What the autostart file's Exec line starts on Linux: the build itself, or Python in the project folder."""
    executable = executable or sys.executable
    if frozen:
        return f"{desktop_quote(executable)} {FLAG}"
    return f"sh -c {desktop_quote(SCRIPT)} sedjem {desktop_quote(root)} {desktop_quote(executable)}"


def command(platform=None, **where):
    """The command of the start-up entry on this system."""
    return windows_command(**where) if (platform or sys.platform) == "win32" else linux_command(**where)


def autostart_folder(environ=None):
    """Where a Linux desktop looks for what to start at sign-in: $XDG_CONFIG_HOME/autostart, by default
    ~/.config/autostart (a path in the variable that isn't a full one is ignored, as the specification says)."""
    base = (os.environ if environ is None else environ).get("XDG_CONFIG_HOME") or ""
    return (Path(base) if os.path.isabs(base) else Path.home() / ".config") / "autostart"


def icon():
    """The icon of the autostart file: the app's own, or one every desktop has."""
    png = ROOT / "app" / "static" / "icon-512.png"
    return str(png).replace("\\", "\\\\") if png.exists() and not CONTROL.search(str(png)) else "audio-x-generic"


def why(e):
    """An OSError in a few words, without the path it names."""
    return e.strerror or type(e).__name__


# ---- the entry ------------------------------------------------------------------------------------

class Entry:
    """This user's start-up entry for Sedjem. platform: "win32" or "linux" (default: this system; on any other, the
    entry can't be written). name: the Run value's name, and the autostart file's. folder: the autostart folder.
    command: the command, in place of command(). registry: the winreg module. The tests give their own name, folder
    and registry, so they never touch the real entry."""

    def __init__(self, platform=None, name=NAME, folder=None, command=None, registry=None):
        self.platform = platform or ("linux" if sys.platform.startswith("linux") else sys.platform)
        self.name, self.folder, self.fixed, self.registry = name, folder, command, registry

    # ---- what is wanted ---------------------------------------------------------------------------
    def command(self):
        return self.fixed if self.fixed is not None else command(self.platform)

    def file(self):
        return Path(self.folder or autostart_folder()) / f"{self.name.lower()}.desktop"

    def text(self):
        """The autostart file as it is to be."""
        return ENTRY.format(exec=self.command(), icon=icon())

    def reg(self):
        if self.registry is None:
            import winreg  # (Windows only)
            self.registry = winreg
        return self.registry

    def supported(self):
        return self.platform in ("win32", "linux")

    # ---- what is there ----------------------------------------------------------------------------
    def found(self):
        """What the system has now: the Run value on Windows, the file's text on Linux; None without an entry or
        when it can't be read."""
        try:
            if self.platform == "win32":
                reg = self.reg()
                with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_QUERY_VALUE) as key:
                    value = reg.QueryValueEx(key, self.name)[0]
                return value if isinstance(value, str) else None
            if self.platform == "linux":
                return self.file().read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            pass
        return None

    def read(self):
        """The command of the entry that exists now, or None: the Run value, or the file's Exec line."""
        found = self.found()
        if found is None or self.platform == "win32":
            return found
        return next((line[5:] for line in found.splitlines() if line.startswith("Exec=")), None)

    def exists(self):
        """Whether the entry exists now. Never raises."""
        return self.found() is not None

    # ---- changing it ------------------------------------------------------------------------------
    def write(self):
        """Write the entry, over one that is there. StartupError with the reason when it can't be."""
        if not self.supported():
            raise StartupError("Sedjem can start at sign-in on Windows and Linux only")
        wanted = self.command()
        if self.platform == "win32":
            if len(wanted) >= RUN_LIMIT:
                raise StartupError(f"the command that starts Sedjem is {len(wanted)} characters long, and Windows "
                                   f"runs only one shorter than {RUN_LIMIT} at sign-in. Move Sedjem to a folder "
                                   "with a shorter path")
            try:
                reg = self.reg()
                with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
                    reg.SetValueEx(key, self.name, 0, reg.REG_SZ, wanted)
            except OSError as e:
                raise StartupError(f"Windows refused the start-up entry ({why(e)})") from None
            return
        dest = self.file()
        tmp = dest.with_name(dest.name + ".tmp")
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(self.text(), encoding="utf-8")
            replace_file(tmp, dest)
        except OSError as e:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise StartupError(f"the autostart folder can't be written ({why(e)})") from None

    def remove(self):
        """Remove the entry; one that isn't there is no error. StartupError when it is there and can't be removed."""
        try:
            if self.platform == "win32":
                reg = self.reg()
                with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
                    reg.DeleteValue(key, self.name)
            elif self.platform == "linux":
                self.file().unlink()
        except FileNotFoundError:
            pass
        except OSError as e:
            raise StartupError(f"the start-up entry can't be removed ({why(e)})") from None

    def apply(self, on):
        """Make the entry follow the setting: write it, or remove it."""
        if on:
            self.write()
        else:
            self.remove()

    def repair(self):
        """A desktop start with the setting on: write the entry again when it is missing or differs (Sedjem's folder
        moved, or a newer version starts it another way). One that the desktop's own settings turned off (OFF) is
        left alone: that is the user's choice too, and turning Sedjem's switch on writes it again. True when it was
        written. Never raises: a start goes on without it."""
        try:
            found = self.found()
            if self.platform == "linux" and found and OFF.search(found):
                return False
            if found == (self.command() if self.platform == "win32" else self.text()):
                return False
            self.write()
            return True
        except StartupError:
            return False
