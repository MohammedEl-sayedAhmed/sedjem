"""Tests for opening a recording (recordings.py): the formats of recordings open and give their sound, also under a wrong
name; a playlist and other files that hold no recording are refused with a clear message; and no other code of the
project opens a recording by itself. Every file is made up here.
Run: .venv/bin/python -m unittest discover -s tests -p "test_recordings.py" -v
"""
import ast
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
import soundfile as sf
from av.format import ContainerFormat
from faster_whisper.audio import decode_audio as whispers

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import recordings  # noqa: E402
import sysinfo  # noqa: E402
from app import drive, engines, jobs, video  # noqa: E402
from app.config import Config  # noqa: E402
from app.jobs import Runner, Store  # noqa: E402

# A playlist as a media player saves it, and subtitles
PLAYLIST = "#EXTM3U\n#EXTINF:60,Lecture 1\nlecture-1.mp3\n#EXTINF:60,Lecture 2\nlecture-2.mp3\n"
SUBTITLES = "1\n00:00:01,000 --> 00:00:02,000\nhello\n\n" * 3


def write(path, container, codec, rate=16000, layout="mono", picture=None, options=None, bit_rate=None, seconds=1.0):
    """A tone of 440 Hz at path, in any container and codec that PyAV writes; picture: (codec, width, height), for a
    video."""
    with av.open(str(path), "w", format=container, options=options or {}) as c:
        if picture:
            v = c.add_stream(picture[0], rate=25)
            v.width, v.height, v.pix_fmt = *picture[1:], "yuv420p"
        a = c.add_stream(codec, rate=rate)
        a.layout = layout
        if bit_rate:
            a.bit_rate = bit_rate
        if picture:
            for i in range(int(25 * seconds)):
                frame = av.VideoFrame.from_ndarray(np.full((picture[2], picture[1], 3), 5 * i, np.uint8), format="rgb24")
                frame.pts, frame.time_base = i, Fraction(1, 25)
                c.mux(v.encode(frame))
            c.mux(v.encode(None))
        tone = (0.3 * 32767 * np.sin(2 * np.pi * 440 * np.arange(int(rate * seconds)) / rate)).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(np.repeat(tone, len(a.layout.channels)).reshape(1, -1), format="s16", layout=layout)
        frame.sample_rate = rate
        shape = av.AudioResampler(format=a.format.name, layout=layout, rate=rate, frame_size=a.codec_context.frame_size or 1024)
        for f in [*shape.resample(frame), *shape.resample(None)]:
            c.mux(a.encode(f))
        c.mux(a.encode(None))
    return Path(path)


def converted(path):
    out = path.with_name("converted.flac")
    jobs.convert(path, out, lambda t: None, lambda: False)
    return sf.info(str(out)).duration


# The seconds of sound that each reader gets out of a file: transcribe.py's, and the app's conversion
READERS = {"decode_audio": lambda path: len(recordings.decode_audio(path)) / 16000, "convert": converted}


def samples(container):
    return sum(f.samples for f in container.decode(audio=0))


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sedjem-recordings-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def text_file(self, name, text):
        path = self.tmp / name
        path.write_text(text, encoding="utf-8")
        return path


class Formats(Folder):
    def test_the_list(self):
        self.assertEqual(len(recordings.FORMATS), len(set(recordings.FORMATS)))
        for name in recordings.FORMATS:
            with self.subTest(name):
                self.assertFalse(ContainerFormat(name, "r").no_file, "a device")
        names = {n for f in recordings.FORMATS for n in ContainerFormat(f, "r").name.split(",")} | set(recordings.FORMATS)
        for name in ("hls", "dash", "concat", "concatf", "imf", "sdp", "rtsp", "rtp", "sap", "image2", "image2pipe", "vobsub",
                     "mlv", "webm_dash_manifest", "lavfi", "tty", "webvtt", "srt", "ass", "data", "ffmetadata", "rawvideo",
                     "png_pipe", "svg_pipe", "gif", "alsa", "oss", "x11grab", "fbdev", "kmsgrab", "v4l2", "dshow", "gdigrab",
                     "vfwcap", "avfoundation", "avisynth", "vapoursynth", "dvdvideo"):
            self.assertNotIn(name, names)

    def test_recordings_of_each_kind_open(self):
        """What PyAV can write: the format that the function finds in each, and how much sound comes out."""
        made = (
            ("mp3", "mp3", "libmp3lame", "mp3", {}), ("mp2", "mp2", "mp2", "mp3", {}), ("m4a", "ipod", "aac", "mov", {}),
            ("mp4", "mp4", "aac", "mov", {"picture": ("mpeg4", 64, 48)}), ("mov", "mov", "pcm_s16le", "mov", {}),
            ("3gp", "3gp", "aac", "mov", {}), ("mkv", "matroska", "libopus", "matroska", {"rate": 48000}),
            ("webm", "webm", "libopus", "matroska", {"rate": 48000}), ("opus", "ogg", "libopus", "ogg", {"rate": 48000}),
            ("flac", "flac", "flac", "flac", {}), ("wav", "wav", "pcm_s16le", "wav", {}),
            ("rf64", "wav", "pcm_s16le", "wav", {"options": {"rf64": "always"}}), ("w64", "w64", "pcm_s16le", "w64", {}),
            ("aac", "adts", "aac", "aac", {}), ("latm", "latm", "aac", "loas", {}),
            ("wma", "asf", "wmav2", "asf", {"rate": 44100, "bit_rate": 64000}),
            ("wmv", "asf", "wmav2", "asf", {"rate": 44100, "bit_rate": 64000, "picture": ("wmv2", 64, 48)}),
            ("aiff", "aiff", "pcm_s16be", "aiff", {}), ("caf", "caf", "pcm_s16le", "caf", {}), ("au", "au", "pcm_s16be", "au", {}),
            ("avi", "avi", "pcm_s16le", "avi", {"picture": ("mpeg4", 64, 48)}), ("flv", "flv", "libmp3lame", "flv", {"rate": 44100}),
            ("mpg", "mpeg", "mp2", "mpeg", {}), ("ts", "mpegts", "aac", "mpegts", {}),
            ("m2ts", "mpegts", "ac3", "mpegts", {"rate": 48000, "options": {"mpegts_m2ts_mode": "1"}}),
            ("rm", "rm", "ac3", "rm", {"rate": 48000}), ("swf", "swf", "libmp3lame", "swf", {"rate": 44100, "picture": ("flv", 64, 48)}),
            ("nut", "nut", "pcm_s16le", "nut", {}), ("voc", "voc", "pcm_u8", "voc", {}), ("g722", "g722", "g722", "g722", {}),
            ("tco", "g723_1", "g723_1", "g723_1", {"rate": 8000, "bit_rate": 6300}), ("al", "alaw", "pcm_alaw", "alaw", {"rate": 44100}),
            ("ul", "mulaw", "pcm_mulaw", "mulaw", {"rate": 44100}), ("sln", "s16le", "pcm_s16le", "sln", {"rate": 8000}),
            ("dv", "dv", "pcm_s16le", "dv", {"rate": 48000, "layout": "stereo", "picture": ("dvvideo", 720, 576)}),
            ("mxf", "mxf", "pcm_s16le", "mxf", {"rate": 48000, "picture": ("mpeg2video", 64, 48)}),
            ("wtv", "wtv", "mp2", "wtv", {"rate": 48000}), ("ac3", "ac3", "ac3", "ac3", {"rate": 48000}),
            ("eac3", "eac3", "eac3", "eac3", {"rate": 48000}), ("wv", "wv", "wavpack", "wv", {}), ("tta", "tta", "tta", "tta", {}),
            ("sox", "sox", "pcm_s32le", "sox", {}), ("sf", "ircam", "pcm_s16le", "ircam", {}),
            ("spdif", "spdif", "ac3", "spdif", {"rate": 48000}))
        for ending, container, codec, expected, more in made:
            with self.subTest(ending, codec=codec):
                path = write(self.tmp / f"tone.{ending}", container, codec, **more)
                self.assertIn(expected, recordings.FORMATS)
                with recordings.open_recording(path) as c:
                    self.assertIn(expected, c.format.name.split(","))
                    rate = c.streams.audio[0].sample_rate
                    self.assertAlmostEqual(samples(c) / rate, 1.0, delta=0.12)
                audio = recordings.decode_audio(path)
                self.assertGreater(float(np.abs(audio).max()), 0.1, "the tone, not silence")
                os.replace(path, self.tmp / "tone")  # and by its content alone, as an upload whose ending is unknown
                if ending not in ("g722", "tco", "al", "ul", "sln"):  # (samples without a header: known by the name)
                    with recordings.open_recording(self.tmp / "tone") as c:
                        self.assertIn(expected, c.format.name.split(","))

    def test_recordings_from_a_few_bytes_open(self):
        """Formats that PyAV reads and doesn't write: a header, and a second of samples or of coded frames."""
        pcm = bytes(range(0, 200)) * 80  # 8000 samples of 16 bits
        sphere = (b"NIST_1A\n   1024\nchannel_count -i 1\nsample_rate -i 8000\nsample_count -i 8000\nsample_n_bytes -i 2\n"
                  b"sample_byte_format -s2 01\nsample_sig_bits -i 16\nsample_coding -s3 pcm\nend_head\n").ljust(1024)
        iff = (b"FORM" + struct.pack(">I", 4 + 28 + 8 + 8000) + b"8SVX" + b"VHDR" + struct.pack(">IIIIHBBI", 20, 8000, 0, 0, 8000, 1, 0, 65536)
               + b"BODY" + struct.pack(">I", 8000))
        dsf = (b"DSD " + struct.pack("<QQQ", 28, 92 + 4096 * 86, 0)
               + b"fmt " + struct.pack("<QIIIIIIQII", 52, 1, 0, 1, 1, 2822400, 1, 4096 * 86 * 8, 4096, 0)
               + b"data" + struct.pack("<Q", 12 + 4096 * 86))
        csl = (b"HEDR" + struct.pack("<I", 32) + b"Jan 01 2000 00:00:00" + struct.pack("<IIHH", 8000, 8000, 8000, 0xffff)
               + b"SDA_" + struct.pack("<I", len(pcm)) + pcm)
        made = (("amr", b"#!AMR\n" + (b"\x3c" + bytes(31)) * 50), ("awb", b"#!AMR-WB\n" + (b"\x44" + bytes(60)) * 50),
                ("sph", sphere + pcm), ("nsp", b"FORMDS16" + struct.pack("<I", len(csl)) + csl), ("iff", iff + bytes(8000)), ("dsf", dsf + b"\x69" * 4096 * 86),
                ("gsm", (b"\xd0" + bytes(32)) * 50), ("lbc", b"#!iLBC30\n" + bytes(50) * 33),
                ("g729", bytes(10) * 100), ("g728", bytes(5) * 400))
        for ending, data in made:
            with self.subTest(ending):
                path = self.tmp / f"made.{ending}"
                path.write_bytes(data)
                with recordings.open_recording(path) as c:
                    self.assertTrue(set(c.format.name.split(",")) & set(recordings.FORMATS))
                    self.assertGreater(samples(c) / c.streams.audio[0].sample_rate, 0.9)

    def test_a_wrong_name_doesnt_matter(self):
        m4a, m3u8, no_ending = self.tmp / "talk.m4a", self.tmp / "talk.m3u8", self.tmp / "talk"
        for path in write(self.tmp / "talk.mp3", "ipod", "aac"), *(shutil.copy(self.tmp / "talk.mp3", p) for p in (m4a, m3u8, no_ending)):
            with self.subTest(str(path)), recordings.open_recording(path) as c:
                self.assertIn("mp4", c.format.name.split(","))
                self.assertGreater(samples(c), 15000)

    def test_the_other_arguments_still_work(self):
        path = write(self.tmp / "talk.flac", "flac", "flac")
        with recordings.open_recording(path, format="flac") as c:
            self.assertGreater(samples(c), 15000)
        with self.assertRaises(FileNotFoundError):
            recordings.open_recording(self.tmp / "gone.mp3")

    def test_the_list_holds_whatever_the_caller_gives(self):
        path = self.text_file("notes.srt", SUBTITLES)
        with av.open(str(path)) as c:
            self.assertEqual(c.format.name, "srt", "FFmpeg knows it: only the list refuses it")
        for more in ({}, {"format": "srt"}, {"options": {"format_whitelist": "srt"}}, {"container_options": {"format_whitelist": "srt"}}):
            with self.subTest(more), self.assertRaises(recordings.NotARecording) as e:
                recordings.open_recording(path, **more)
            self.assertEqual(str(e.exception), recordings.NOT_ONE)

    def test_a_web_address_is_refused(self):
        with self.assertRaises(recordings.NotARecording):
            recordings.open_recording("http://127.0.0.1:9/talk.wav")

    def test_the_sound_is_as_faster_whisper_gives_it(self):
        for ending, container, codec, rate, layout in (("mp3", "mp3", "libmp3lame", 44100, "stereo"), ("m4a", "ipod", "aac", 48000, "mono"),
                                                       ("opus", "ogg", "libopus", 48000, "stereo"), ("flac", "flac", "flac", 16000, "mono"),
                                                       ("wav", "wav", "pcm_s16le", 8000, "mono")):
            with self.subTest(ending):
                path = write(self.tmp / f"tone.{ending}", container, codec, rate=rate, layout=layout, seconds=3)
                ours, theirs = recordings.decode_audio(path), whispers(str(path), sampling_rate=16000)
                self.assertEqual((ours.dtype, ours.shape), (theirs.dtype, theirs.shape))
                self.assertTrue(np.array_equal(ours, theirs))

    def test_a_damaged_packet_is_skipped(self):
        path = write(self.tmp / "tone.m4a", "ipod", "aac", rate=48000, seconds=3)
        with av.open(str(path)) as c:
            packets = [(p.pos, p.size) for p in c.demux(audio=0) if p.size]
        data, (at, size) = bytearray(path.read_bytes()), packets[len(packets) // 3]
        data[at:at + size] = b"\x55" * size
        path.write_bytes(data)
        with self.assertRaises(av.error.InvalidDataError), av.open(str(path)) as c:  # else the test shows nothing
            samples(c)
        for reader, seconds in READERS.items():
            with self.subTest(reader):
                self.assertGreater(seconds(path), 2.85, "the sound after it is there too")

    def test_a_file_joined_from_two(self):
        """The rate and the channels change on the way: all of it is read."""
        for ending, container, codec in ("mp3", "mp3", "libmp3lame"), ("aac", "adts", "aac"):
            first = write(self.tmp / f"first.{ending}", container, codec, rate=44100, layout="stereo", seconds=2)
            second = write(self.tmp / f"second.{ending}", container, codec, rate=22050, seconds=3)
            path = self.tmp / f"both.{ending}"
            path.write_bytes(first.read_bytes() + second.read_bytes())
            for reader, seconds in READERS.items():
                with self.subTest(ending, reader=reader):
                    self.assertAlmostEqual(seconds(path), 5.0, delta=0.4)

    def test_the_limits_hold_after_a_change_too(self):
        """The limits for the recording of a paired computer (app/remote.py), when only the second part is over them."""
        path, out = self.tmp / "both.mp3", self.tmp / "out.flac"
        path.write_bytes(write(self.tmp / "first.mp3", "mp3", "libmp3lame", rate=22050, seconds=2).read_bytes()
                         + write(self.tmp / "second.mp3", "mp3", "libmp3lame", rate=44100, layout="stereo").read_bytes())
        for limits in {"rate": 32000, "channels": 2}, {"rate": 44100, "channels": 1}:
            with self.subTest(limits), self.assertRaisesRegex(engines.EngineError, "too high a rate or too many channels"):
                jobs.convert(path, out, lambda t: None, lambda: False, limits)
            self.assertEqual(list(self.tmp.glob("*.flac")), [], "nothing is left of it")
        jobs.convert(path, out, lambda t: None, lambda: False, {"rate": 44100, "channels": 2})
        self.assertAlmostEqual(sf.info(str(out)).duration, 3.0, delta=0.4)

    def test_nothing_that_can_be_decoded(self):
        """FFmpeg's reason, not an empty sound file."""
        path = write(self.tmp / "tone.m4a", "ipod", "aac")
        data = bytearray(path.read_bytes())
        with av.open(str(path)) as c:
            for p in c.demux(audio=0):
                if p.size:
                    data[p.pos:p.pos + p.size] = b"\x55" * p.size
        path.write_bytes(data)
        for reader, seconds in READERS.items():
            with self.subTest(reader), self.assertRaises(av.error.FFmpegError):
                seconds(path)

    def test_a_place_that_nothing_can_be_read_after(self):
        """FFmpeg can't go on after missing bytes in a WavPack file: an error, not the first part without a word."""
        path = write(self.tmp / "tone.wv", "wv", "wavpack", rate=48000, seconds=4)
        data = path.read_bytes()
        path.write_bytes(data[:len(data) // 2] + data[len(data) // 2 + 500:])
        for reader, seconds in READERS.items():
            with self.subTest(reader), self.assertRaises(av.error.InvalidDataError):
                seconds(path)
        self.assertEqual(list(self.tmp.glob("*.flac")), [], "nothing is left of it")

    def test_a_recording_without_a_single_sample(self):
        path = self.tmp / "empty.wav"
        sf.write(str(path), np.zeros(0, np.float32), 16000)
        with self.assertRaisesRegex(engines.EngineError, "the recording is empty"):
            converted(path)
        self.assertEqual(list(self.tmp.glob("*.flac")), [], "no sound file that nothing opens")

    def test_a_title_in_an_older_encoding(self):
        """An ID3v1 tag as Arabic programs on Windows wrote it: not UTF-8, and no reason to refuse the recording."""
        path = write(self.tmp / "talk.mp3", "mp3", "libmp3lame", rate=44100, seconds=2, options={"id3v2_version": "0"})
        path.write_bytes(path.read_bytes() + (b"TAG" + "محاضرة".encode("cp1256")).ljust(127, b"\0") + b"\xff")
        with self.assertRaises(UnicodeDecodeError):  # else the test shows nothing
            av.open(str(path)).close()
        for reader, seconds in READERS.items():
            with self.subTest(reader):
                self.assertAlmostEqual(seconds(path), 2.0, delta=0.2)
        self.assertAlmostEqual(jobs.probe_seconds(path), 2.0, delta=0.2)
        self.assertEqual(sysinfo.recording(path)["codec"], "mp3", "the details on the job's page")

    def test_sound_without_a_decoder(self):
        path = write(self.tmp / "tone.wav", "wav", "pcm_s16le")
        data = bytearray(path.read_bytes())
        at = data.index(b"fmt ") + 8
        data[at:at + 2] = b"\x99\x99"  # a codec that nobody knows
        path.write_bytes(data)
        for reader, seconds in READERS.items():
            with self.subTest(reader), self.assertRaises(av.error.DecoderNotFoundError):
                seconds(path)

    def test_a_video_without_sound(self):
        from media import make_clip
        with self.assertRaisesRegex(recordings.NotARecording, "no audio track"):
            recordings.decode_audio(make_clip(self.tmp / "silent.mp4", vcodec="mpeg4", audio=False, seconds=0.5))


class NotRecordings(Folder):
    def test_a_playlist(self):
        for name in "lectures.m3u8", "lectures.m3u", *(f"lectures.{ending.upper()}" for ending in recordings.PLAYLISTS):
            for text in PLAYLIST, "":
                with self.subTest(name, text=text), self.assertRaises(recordings.NotARecording) as e:
                    recordings.open_recording(self.text_file(name, text))
                self.assertEqual(str(e.exception), recordings.IS_LIST)
        for name in "lectures.mp3", "lectures", "lectures.txt":  # the name doesn't say it: refused all the same
            with self.subTest(name), self.assertRaises((recordings.NotARecording, av.error.InvalidDataError)):
                recordings.open_recording(self.text_file(name, PLAYLIST))

    def test_other_files_that_hold_no_recording(self):
        for name, text in ("notes.srt", SUBTITLES), ("notes.vtt", "WEBVTT\n\n00:01.000 --> 00:02.000\nhello\n\n" * 3):
            with self.subTest(name), self.assertRaises(recordings.NotARecording) as e:
                recordings.open_recording(self.text_file(name, text))
            self.assertEqual(str(e.exception), recordings.NOT_ONE)
        (self.tmp / "damaged.mp3").write_bytes(bytes(range(256)) * 20)  # PyAV's own error, as before
        with self.assertRaises(av.error.InvalidDataError):
            recordings.open_recording(self.tmp / "damaged.mp3")


class InTheApp(Folder):
    """The readers of the app: what a file that holds no recording gives in each."""

    def test_each_reader_refuses_a_playlist(self):
        from app import youtube
        path = self.text_file("lectures.m3u8", PLAYLIST)
        self.assertIsNone(jobs.probe_seconds(path))
        self.assertFalse(video.has_picture(path))
        self.assertIsNone(video.size(path))
        found = sysinfo.recording(path)
        self.assertEqual((found["name"], found["codec"], found["duration"]), ("lectures.m3u8", None, None))
        out = self.tmp / "out.flac"
        for read in (lambda: jobs.convert(path, out, lambda t: None, lambda: False), lambda: video.plan(path),
                     lambda: video.make(path, out, lambda t: None, lambda: False), lambda: youtube.remux([path], out),
                     lambda: recordings.decode_audio(path)):
            with self.assertRaises(recordings.NotARecording):
                read()
        self.assertFalse(out.exists())

    def test_a_job_says_why(self):
        store = Store(self.tmp / "app_data")
        runner = Runner(store, Config(home=self.tmp))
        self.addCleanup(runner.shutdown)
        for path, why in ((self.text_file("lectures.m3u8", PLAYLIST), recordings.IS_LIST),
                          (self.text_file("notes.srt", SUBTITLES), recordings.NOT_ONE)):
            for uploaded in (False, True):  # read where it is, or a copy in the job's folder
                with self.subTest(path.name, uploaded=uploaded):
                    job = runner.new_job(title="Talk", source_name=path.name, model_id="elevenlabs", options={},
                                         **({} if uploaded else {"source_path": str(path)}))
                    if uploaded:
                        shutil.copy(path, store.dir(job["id"]) / f"source{path.suffix}")
                    runner.submit(job["id"])
                    end = time.time() + 20
                    while store.get(job["id"])["status"] not in ("failed", "done", "queued") and time.time() < end:
                        time.sleep(0.01)
                    self.assertEqual((store.get(job["id"])["status"], store.get(job["id"])["error"]), ("failed", why))
                    self.assertFalse((store.dir(job["id"]) / "audio.flac").exists())

    def test_the_reason_fits_a_notification(self):
        from app import background
        for why in recordings.IS_LIST, recordings.NOT_ONE:
            self.assertEqual(background.reason({"error": why}), why)

    def test_google_drive_refuses_playlists_before_the_download(self):
        self.assertLessEqual({"m3u8", "m3u", "mpd", "pls", "xspf", "ffconcat", "sdp"}, recordings.PLAYLISTS)
        for ending in recordings.PLAYLISTS:
            self.assertTrue(drive.clearly_not_media(f"Lecture 1.{ending.upper()}", {"formats": [{"format_id": "source"}]}), ending)
        self.assertFalse(drive.clearly_not_media("Lecture 1.m3u8", {"duration": 60}), "Drive plays it, so it is a video")
        self.assertFalse(drive.clearly_not_media("Lecture about m3u8", {}))
        for name, mime in (("a.m3u8", "audio/x-mpegurl"), ("a.pls", "audio/x-scpls"), ("a.m3u", ""), ("a.mp3", "audio/mpegurl")):
            self.assertFalse(drive.is_media(name, mime), (name, mime))


def opens_by_itself(tree):
    """The lines of a parsed Python file that read a media file without recordings.py: av.open for reading,
    faster-whisper's decode_audio, and the ffmpeg program without the list of formats."""
    found, names = [], {"av": "av"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update({a.asname: a.name for a in node.names if a.asname})
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.update({a.asname or a.name: f"{node.module}.{a.name}" for a in node.names})
            if (node.module or "").split(".")[0] == "faster_whisper" and any(a.name == "decode_audio" for a in node.names):
                found.append(node.lineno)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            called = ast.unparse(node.func)
            first, _, rest = called.partition(".")
            called = f"{names.get(first, first)}{'.' + rest if rest else ''}"
            if called in ("av.open", "av.container.open", "av.container.core.open"):
                mode = next((k.value for k in node.keywords if k.arg == "mode"), node.args[1] if len(node.args) > 1 else None)
                if not (isinstance(mode, ast.Constant) and mode.value == "w"):
                    found.append(node.lineno)
            elif called.startswith("faster_whisper.") and called.endswith(".decode_audio"):
                found.append(node.lineno)
        elif isinstance(node, ast.List) and node.elts and isinstance(node.elts[0], ast.Constant) \
                and node.elts[0].value in ("ffmpeg", "ffprobe") \
                and not any(isinstance(x, ast.Constant) and x.value == "-format_whitelist" for x in node.elts):
            found.append(node.lineno)
    return sorted(set(found))


class NoOtherReader(unittest.TestCase):
    def test_the_finder(self):
        for code, found in (("import av\nav.open(p)", [2]), ("import av\nav.open(p, 'r')", [2]), ("import av\nav.open(p, mode='r')", [2]),
                            ("import av\nav.open(p, m)", [2]), ("import av as x\nx.open(p, format='mp3')", [2]),
                            ("from av import open as look\nlook(p)", [2]), ("import av\nav.container.open(p)", [2]),
                            ("from faster_whisper import decode_audio", [1]), ("from faster_whisper.audio import decode_audio as d", [1]),
                            ("import faster_whisper\nfaster_whisper.decode_audio(p)", [2]), ("run(['ffmpeg', '-i', p])", [1]),
                            ("import av\nav.open(p, 'w')", []), ("import av\nav.open(p, mode='w', format='mp4')", []),
                            ("open(p)", []), ("import recordings\nrecordings.open_recording(p)", []),
                            ("run(['ffmpeg', '-format_whitelist', f, '-i', p])", []), ("shutil.which('ffmpeg')", [])):
            with self.subTest(code):
                self.assertEqual(opens_by_itself(ast.parse(code)), found)

    def test_every_recording_is_opened_by_recordings_py(self):
        try:
            out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "*.py"], cwd=ROOT,
                                 capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("not a git checkout")
        files = [n for n in out.decode("utf-8").split("\0") if n and not n.startswith("tests/") and (ROOT / n).is_file()]
        self.assertIn("recordings.py", files)
        found = {n: lines for n in files if (lines := opens_by_itself(ast.parse((ROOT / n).read_text(encoding="utf-8"))))}
        self.assertEqual(list(found), ["recordings.py"], f"open a recording with recordings.open_recording: {found}")
        self.assertEqual(len(found["recordings.py"]), 1)


if __name__ == "__main__":
    unittest.main()
