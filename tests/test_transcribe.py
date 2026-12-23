"""Tests for transcribe.py's speaker attribution with forced alignment, using stand-ins for the
speech model, the aligner and the voice timeline (no models needed).
Run: .venv/bin/python -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import align  # noqa: E402
import transcribe  # noqa: E402

SR = transcribe.SR


class TextOnly:
    """Like Cohere: text without word timestamps."""
    name = "text-only"
    prompt = None

    def __call__(self, audio):
        return "one two three four"


class FakeAligner:
    """Splits the chunk (including its trailing silence) into four equal words."""
    name = "fake-aligner"
    failures = 0
    spread = staticmethod(align.Aligner.spread)

    def __init__(self):
        self.calls = 0

    def words(self, audio, text):
        self.calls += 1
        q = len(audio) / SR / 4
        return [(i * q, (i + 1) * q, w) for i, w in enumerate(text.split())]


class Timeline:
    """Speaker 1 until 3 s, then speaker 2."""
    def speaker_at(self, t):
        return 1 if t < 3 else 2

    def speaker_over(self, a, b):
        return self.speaker_at((a + b) / 2)

    def changes(self, a, b):
        return [3.0] if a < 3 < b else []


class StuckDecoderTests(unittest.TestCase):
    """A decoder that repeats itself: the words are kept once (transcribe.trim_loop and collapse_loops)."""

    def test_repeats_at_the_end_are_cut(self):
        self.assertEqual(transcribe.trim_loop("so we " + "go " * 40), "so we go")
        self.assertEqual(transcribe.trim_loop("well " + "I think so " * 9), "well I think so")

    def test_the_cap_can_stop_inside_a_repeat(self):
        self.assertEqual(transcribe.trim_loop("so we " + "going " * 40 + "goi"), "so we going")
        self.assertEqual(transcribe.trim_loop("well " + "I think so " * 9 + "I thi"), "well I think so")
        self.assertEqual(transcribe.trim_loop("well " + "I think so " * 9 + "I"), "well I think so")

    def test_other_words_at_the_end_are_no_loop(self):
        for text in ("we go home", "no no", "go go go home", "a b a b c", "one", ""):
            self.assertEqual(transcribe.trim_loop(text), text)

    def test_repeats_in_the_middle_are_kept_once(self):
        self.assertEqual(transcribe.collapse_loops("so we " + "go " * 400 + "home now"), "so we go home now")
        self.assertEqual(transcribe.collapse_loops("well " + "I think so " * 8 + "yes"), "well I think so yes")

    def test_words_that_a_speaker_repeats_stay(self):
        for text in ("no no no no no", "la " * 7 + "end", "yes  yes", ""):
            self.assertEqual(transcribe.collapse_loops(text), text)

    def test_a_long_text_without_loops_is_unchanged(self):
        text = " ".join(f"w{i % 97}" for i in range(5000))
        self.assertEqual(transcribe.collapse_loops(text), text)


class AlignedTest(unittest.TestCase):
    def test_spread(self):
        self.assertEqual(align.Aligner.spread("a b c", 3.0), [(0.0, 1.0, "a"), (1.0, 2.0, "b"), (2.0, 3.0, "c")])
        self.assertEqual(align.Aligner.spread("", 3.0), [])

    def test_only_chunks_with_a_speaker_change_are_aligned(self):
        aligner = FakeAligner()
        engine = transcribe.Aligned(TextOnly(), aligner)
        chunks = [(0, 2 * SR), (2 * SR, 4 * SR)]  # one voice throughout, then a change at 3 s
        with mock.patch.object(transcribe, "split_at_pauses", return_value=chunks):
            lines, words = transcribe.speaker_lines(engine, np.zeros(4 * SR, np.float32), Timeline())
        self.assertEqual((engine.skipped, aligner.calls), (1, 1))
        self.assertEqual([w[3] for w in words], [1, 1, 1, 1, 1, 1, 2, 2])
        self.assertEqual([(x["speaker"], x["text"]) for x in lines],
                         [(1, "one two three four one two"), (2, "three four")])

    def test_names_and_engine_attributes(self):
        engine = transcribe.Aligned(TextOnly(), FakeAligner())
        self.assertEqual(engine.name, "text-only-aligned")
        self.assertIsNone(engine.prompt)
        self.assertEqual(engine(np.zeros(SR, np.float32)), "one two three four")


if __name__ == "__main__":
    unittest.main()
