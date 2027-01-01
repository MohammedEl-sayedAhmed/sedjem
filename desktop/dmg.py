#!/usr/bin/env python3
"""Make the disk image for macOS from dist/Sedjem.app, which desktop/build.py made.

  python desktop/dmg.py       dist/Sedjem-<version>-macos-arm64.dmg

The image has the app and a link to the Applications folder, to drag the app onto. The version is the app's own, from
its Info.plist. An app without the licence notices isn't packed: desktop/build.py adds them last, so it didn't finish.
Needs hdiutil, which every Mac has. docs/10-desktop.md, The disk image for macOS, says more.
"""
import platform
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

DIST = Path(__file__).resolve().parent.parent / "dist"


def image_name(version, machine):
    """The file's name, by which the website finds a release's download for macOS (site/build.py, RELEASE_FILES)."""
    return f"Sedjem-{version}-macos-{machine}.dmg"


def make(dist=DIST, machine=None):
    """The image of the app in the folder dist, as a file there. SystemExit when there is no finished app."""
    app = dist / "Sedjem.app"
    if not (app / "Contents" / "Resources" / "THIRD-PARTY-NOTICES").is_file():
        sys.exit(f"desktop/dmg.py: no finished {app}. Run python desktop/build.py first, and see that it ends well")
    version = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())["CFBundleShortVersionString"]
    image = dist / image_name(version, machine or platform.machine())
    with tempfile.TemporaryDirectory() as folder:
        # ditto keeps the links and the signature of the app as they are
        subprocess.run(["ditto", str(app), str(Path(folder, "Sedjem.app"))], check=True)
        Path(folder, "Applications").symlink_to("/Applications")
        subprocess.run(["hdiutil", "create", "-quiet", "-volname", "Sedjem", "-srcfolder", folder, "-fs", "HFS+",
                        "-format", "UDZO", "-imagekey", "zlib-level=9", "-ov", str(image)], check=True)
    subprocess.run(["hdiutil", "verify", "-quiet", str(image)], check=True)
    return image


if __name__ == "__main__":
    made = make()
    print(f"made {made} ({made.stat().st_size / 2 ** 20:.1f} MB)")
