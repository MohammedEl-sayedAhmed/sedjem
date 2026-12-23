"""Tests that a recording whose channels are in an unusual order is read, and doesn't stop the app. PyAV 18.1.0 freed
the channel layout of such a file twice, which aborted the whole process; requirements.txt keeps it out for that
(PyAV-Org/PyAV#2444). Each reader runs in a process of its own, so a crash fails its test alone.
Run: .venv/bin/python -m unittest discover -s tests -p "test_channel_layouts.py" -v
"""
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RATE = 16000
# The film order of 5.1, as Apple's channel labels (CoreAudioTypes): left, centre, right, the surrounds, then the bass.
# FFmpeg's own order is left, right, centre, bass, surrounds, so it keeps this one as a custom layout.
FILM_ORDER = [1, 3, 2, 5, 6, 4]


def film_order_aiff(path, seconds=0.5):
    """A 5.1 AIFF file (96 KB for half a second) with a tone in every channel, in the film order, made without PyAV:
    making it with 18.1.0 can crash too."""
    n = int(seconds * RATE)
    tone = (0.2 * 32767 * np.sin(2 * np.pi * 440 * np.arange(n) / RATE)).astype(">i2")
    rate = struct.pack(">HQ", 16383 + 13, (RATE << 63) >> 13)  # an 80-bit float: 16000 = 1.953125 * 2 ** 13
    chunks = [
        (b"FVER", struct.pack(">I", 0xA2805140)),
        (b"COMM", struct.pack(">hIh", len(FILM_ORDER), n, 16) + rate + b"NONE" + b"\x00\x00"),
        # no layout tag and no bit map, so each channel is described: its label, flags and three coordinates
        (b"CHAN", struct.pack(">III", 0, 0, len(FILM_ORDER))
         + b"".join(struct.pack(">IIfff", label, 0, 0, 0, 0) for label in FILM_ORDER)),
        (b"SSND", struct.pack(">II", 0, 0) + np.repeat(tone, len(FILM_ORDER)).tobytes()),
    ]
    data = b"AIFC" + b"".join(name + struct.pack(">I", len(c)) + c for name, c in chunks)
    Path(path).write_bytes(b"FORM" + struct.pack(">I", len(data)) + data)
    return path


class CustomChannelLayouts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="sedjem-layouts-")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.source = film_order_aiff(Path(cls.tmp.name) / "film.aiff")

    def run_apart(self, code):
        """What the code prints in a new Python process, given the recording and a FLAC file to write."""
        done = subprocess.run([sys.executable, "-c", code, str(self.source), str(Path(self.tmp.name) / "audio.flac")],
                              cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(done.returncode, 0, f"the process stopped: {done.stderr.strip()[-400:]}")
        return done.stdout.split()

    def check_sound(self, printed):
        seconds, peak = map(float, printed)
        self.assertAlmostEqual(seconds, 0.5, delta=0.05)
        self.assertGreater(peak, 0.1, "the tone survived, not silence")

    def test_the_file_has_a_custom_layout(self):
        printed = self.run_apart("import av, sys\n"
                                 "with av.open(sys.argv[1]) as c:\n"
                                 "    print(c.streams.audio[0].layout.name)\n")
        self.assertIn("(FL+FC+FR+", " ".join(printed), "else these tests don't test what they say")

    def test_the_app_converts_it(self):
        self.check_sound(self.run_apart(
            "import sys\nfrom pathlib import Path\nimport soundfile as sf\nfrom app.jobs import convert\n"
            "convert(Path(sys.argv[1]), Path(sys.argv[2]), lambda t: None, lambda: False)\n"
            "audio, rate = sf.read(sys.argv[2])\n"
            "print(len(audio) / rate, abs(audio).max())\n"))

    def test_the_app_describes_it(self):
        self.assertEqual(self.run_apart("import sys, sysinfo\n"
                                        "found = sysinfo.recording(sys.argv[1])\n"
                                        "print(found['channels'], found['sample_rate'])\n"), ["6", str(RATE)])

    def test_the_app_makes_its_video_copy(self):
        # the film: the recording's sound, copied as it is, beside a small picture. PyAV 18.1.0 writes it without a
        # crash, so what fails there is the video copy
        self.run_apart(
            "import av, sys\nfrom pathlib import Path\nimport numpy as np\n"
            "film = Path(sys.argv[2]).with_name('film.mov')\n"
            "with av.open(sys.argv[1]) as c, av.open(str(film), 'w') as out:\n"
            "    v = out.add_stream('mpeg4', rate=10)\n"
            "    v.width, v.height, v.pix_fmt = 64, 48, 'yuv420p'\n"
            "    a = out.add_stream_from_template(c.streams.audio[0])\n"
            "    for i in range(5):\n"
            "        image = np.full((48, 64, 3), 40 * i, np.uint8)\n"
            "        out.mux(v.encode(av.VideoFrame.from_ndarray(image, format='rgb24')))\n"
            "    out.mux(v.encode(None))\n"
            "    for packet in c.demux(c.streams.audio[0]):\n"
            "        if packet.dts is not None:\n"
            "            packet.stream = a\n"
            "            out.mux(packet)\n")
        width, height, copied, peak, *layout = self.run_apart(
            "import sys\nfrom pathlib import Path\nimport av\nfrom app import video\n"
            "film = Path(sys.argv[2]).with_name('film.mov')\n"
            "copy = film.with_name('video.mp4')\n"
            "size = video.make(film, copy, lambda t: None, lambda: False)\n"
            "with av.open(str(copy)) as c:\n"
            "    name = c.streams.audio[0].layout.name\n"
            "    peak = max(abs(f.to_ndarray()).max() for f in c.decode(audio=0))\n"
            "with av.open(str(film)) as c:\n"
            "    print(size['width'], size['height'], name, peak, c.streams.audio[0].layout.name)\n")
        self.assertEqual((width, height, copied), ("64", "48", "stereo"))
        self.assertGreater(float(peak), 0.1, "the tone survived, not silence")
        self.assertIn("(FL+FC+FR+", " ".join(layout), "else the film doesn't have the custom layout")

    def test_faster_whisper_reads_it(self):  # the command line gives it the recording as it is
        self.check_sound(self.run_apart(
            "import sys\nfrom faster_whisper.audio import decode_audio\n"
            "audio = decode_audio(sys.argv[1], sampling_rate=16000)\n"
            "print(len(audio) / 16000, abs(audio).max())\n"))


if __name__ == "__main__":
    unittest.main()
