"""Tests for the number of processor threads a local model gets (#256): what sysinfo.py says this process may use, the
rule that chooses the number, and the places that use it: the settings, the command of the model process, the voice step
of the hosted models, a job's details, the status, and transcribe.py started by hand. The number of threads of the
computer is simulated, so the tests don't depend on the machine that runs them. No model is needed.
Run: .venv/bin/python -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import sysinfo  # noqa: E402
from app import engines, hosted_openai, report, worker  # noqa: E402
from app.config import Config  # noqa: E402

# (the computer's threads, the number used when the user chose none)
NOT_CHOSEN = ((1, 1), (2, 1), (3, 2), (4, 3), (8, 7), (10, 9), (11, 10), (12, 10), (16, 10), (128, 10))


def computer(threads):
    """A computer on which this process may use that many threads, on every system."""
    return mock.patch.object(os, "sched_getaffinity", lambda pid: set(range(threads)), create=True)


def after(cmd, option):
    return cmd[cmd.index(option) + 1]


class TheRule(unittest.TestCase):
    def test_not_chosen(self):
        for available, used in NOT_CHOSEN:
            with self.subTest(available=available), computer(available):
                self.assertEqual(sysinfo.threads_to_use(), used)

    def test_chosen(self):
        for available, chosen, used in ((4, 1, 1), (4, 3, 3), (4, 4, 4), (4, 10, 4), (1, 2, 1), (12, 12, 12), (16, 14, 14)):
            with self.subTest(available=available, chosen=chosen), computer(available):
                self.assertEqual(sysinfo.threads_to_use(chosen), used)

    def test_what_is_no_number_of_threads_counts_as_not_chosen(self):
        with computer(8):
            for value in (None, 0, -2, True, "4", 2.5, [4]):
                with self.subTest(value=value):
                    self.assertEqual(sysinfo.threads_to_use(value), 7)
                    self.assertEqual(sysinfo.threads_to_use(default=value), 7)

    def test_a_smaller_default(self):
        for available, used in ((4, 3), (8, 6), (16, 6)):
            with self.subTest(available=available), computer(available):
                self.assertEqual(sysinfo.threads_to_use(default=6), used)


class WhatTheComputerHas(unittest.TestCase):
    def test_the_processors_this_process_may_use(self):
        with computer(3), mock.patch("os.cpu_count", return_value=12):
            self.assertEqual(sysinfo.cpu_threads(), 3)

    def test_without_that_the_computers_own_number(self):
        for error in (AttributeError, OSError):  # Windows and macOS don't have it; a system may refuse it
            for count, threads in ((12, 12), (None, 1)):  # None: it can't be read
                with self.subTest(error=error.__name__, count=count), mock.patch("os.cpu_count", return_value=count), \
                        mock.patch.object(os, "sched_getaffinity", side_effect=error, create=True):
                    self.assertEqual(sysinfo.cpu_threads(), threads)

    @unittest.skipUnless(sys.platform == "linux", "only Linux limits a process this way")
    def test_a_process_kept_to_one_processor(self):
        code = ("import os, sysinfo; os.sched_setaffinity(0, {min(os.sched_getaffinity(0))});"
                " print(sysinfo.cpu_threads(), sysinfo.threads_to_use(), sysinfo.threads_to_use(8))")
        p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual((p.stdout.split(), p.stderr), (["1", "1", "1"], ""))


class InTheApp(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="sedjem-threads-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        titanet = self.home / "models" / "diarization" / "nemo_en_titanet_small.onnx"
        titanet.parent.mkdir(parents=True)
        titanet.write_bytes(b"stand-in")
        (self.home / "app_data").mkdir()
        self.cfg = Config(home=self.home)

    def used(self):
        """The number each part of the app has, which must be the same in all of them."""
        cmd = engines.local_command(self.cfg, self.cfg.models["cohere"], "a.flac", "out", "p.json", {})
        numbers = {self.cfg.setting("threads"), self.cfg.settings()["threads"], int(after(cmd, "--threads")),
                   report.run_facts(self.cfg, self.cfg.models["cohere"])["threads"]}
        self.assertEqual(len(numbers), 1, numbers)
        return numbers.pop()

    def voice_step(self):
        """The number in the command of the voice step for a hosted model without speaker labels."""
        with mock.patch.object(engines, "spawn", side_effect=OSError("not started")) as spawn, \
                self.assertRaisesRegex(OSError, "not started"):
            hosted_openai.voice_timeline(self.cfg, self.home, {"speakers": "auto"}, lambda state: None, lambda: False)
        return int(after(spawn.call_args[0][0], "--threads"))

    def test_never_changed_in_settings(self):
        for available, used in NOT_CHOSEN:
            with self.subTest(available=available), computer(available):
                self.assertEqual((self.used(), self.voice_step()), (used, min(4, used)))
        self.assertFalse(self.cfg.settings_path.exists(), "nothing is saved")

    def test_chosen_in_settings(self):
        with computer(12):
            self.cfg.save_settings(threads=8)
            self.assertEqual((self.used(), self.voice_step()), (8, 4))
        for available, used in ((16, 8), (8, 8), (4, 4), (2, 2), (1, 1)):  # the same data folder on another computer
            with self.subTest(available=available), computer(available):
                self.assertEqual((self.used(), self.voice_step()), (used, min(4, used)))

    def test_only_what_the_computer_has_can_be_saved(self):
        with computer(4):
            for bad in (0, 5, 10):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "threads"):
                    self.cfg.save_settings(threads=bad)
            self.assertEqual(self.cfg.save_settings(threads=4)["threads"], 4, "all of them, as the user chose")

    def test_a_personal_config_is_a_choice_too(self):
        (self.home / "app_data" / "config.toml").write_text("[local]\nthreads = 12\n", encoding="utf-8")
        self.cfg = Config(home=self.home)
        for available, used in ((16, 12), (12, 12), (8, 8)):
            with self.subTest(available=available), computer(available):
                self.assertEqual(self.used(), used)
        with computer(8):
            self.cfg.save_settings(threads=2)
            self.assertEqual(self.used(), 2, "Settings wins over it")

    def test_a_damaged_setting_counts_as_not_chosen(self):
        self.cfg.settings_path.write_text('{"threads": "all"}', encoding="utf-8")
        with computer(4):
            self.assertEqual((self.used(), self.voice_step()), (3, 3))

    def test_the_details_show_the_number_used(self):
        machine = {**dict.fromkeys(sysinfo.MACHINE_KEYS), "threads": 4}
        with computer(4), mock.patch.object(sysinfo, "machine", return_value=machine):
            job = {"status": "done", "kind": "local", **report.run_facts(self.cfg, self.cfg.models["cohere"])}
        rows = {r["label"]: r["value"] for g in report.groups(report.details(job)) for r in g["rows"]}
        self.assertEqual(rows["Threads"], "3 of 4")


class FakeEngine:
    """Stands in for a speech model, and keeps the number of threads it was given."""
    name, device, prompt = "fake", "cpu", None
    threads: list[int] = []

    def __init__(self, args):
        self.threads.append(args.threads)

    def __call__(self, audio):
        return "كلام"


class StartedByHand(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="sedjem-threads-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.wav = self.tmp / "call.wav"
        sf.write(self.wav, (0.2 * np.sin(np.arange(32000) / 8)).astype(np.float32), 16000)
        self.timeline = types.SimpleNamespace(centers=np.array([]), labels=np.array([]))

    def transcribe(self, *options):
        """The threads that transcribe.py gives the model and the voice step."""
        import transcribe
        FakeEngine.threads.clear()
        argv = ["transcribe.py", str(self.wav), "--out", str(self.tmp), "--speakers", "0", *options]
        with mock.patch.dict(transcribe.ENGINES, {"whisper": FakeEngine}), mock.patch.object(sys, "argv", argv), \
                mock.patch("speakers.diarize", return_value=self.timeline) as diarize, \
                contextlib.redirect_stdout(io.StringIO()):
            transcribe.main()
        return FakeEngine.threads[0], diarize.call_args[0][2]

    def test_transcribe_without_a_number(self):
        for available, used in ((1, 1), (2, 1), (4, 3), (8, 7), (12, 10), (16, 10)):
            with self.subTest(available=available), computer(available):
                self.assertEqual(self.transcribe(), (used, min(4, used)))

    def test_transcribe_with_a_number(self):
        for available, given, used in ((4, 10, 4), (4, 4, 4), (4, 2, 2), (16, 14, 14)):
            with self.subTest(available=available, given=given), computer(available):
                self.assertEqual(self.transcribe("--threads", str(given)), (used, min(4, used)))

    def test_transcribe_refuses_none(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            self.transcribe("--threads", "0")
        self.assertIn("--threads must be 1 or more", err.getvalue())

    def test_the_voice_step_alone(self):
        for available, options, used in ((2, [], 1), (4, [], 3), (12, [], 4), (2, ["--threads", "4"], 2), (12, ["--threads", "2"], 2)):
            out = io.StringIO()
            with self.subTest(available=available, options=options), computer(available), contextlib.redirect_stdout(out), \
                    mock.patch("speakers.diarize", return_value=self.timeline) as diarize:
                self.assertEqual(worker.speaker_timeline([str(self.wav), *options]), 0)
                self.assertEqual(diarize.call_args[0][2], used)
            self.assertEqual(json.loads(out.getvalue()), {"centers": [], "labels": []})


if __name__ == "__main__":
    unittest.main()
