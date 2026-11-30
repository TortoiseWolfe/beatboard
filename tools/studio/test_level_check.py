"""Unit tests for level_check.py on synthetic wavs (a steady tone, with and without a hole)."""
import math
import os
import struct
import tempfile
import unittest
import wave

import level_check as lc

SR = 8000


def make_wav(path, seconds, hole=None, hole_gain=0.0, channels=1):
    w = wave.open(path, "wb")
    w.setnchannels(channels)
    w.setsampwidth(2)
    w.setframerate(SR)
    frames = bytearray()
    for i in range(int(seconds * SR)):
        t = i / SR
        v = 0.3 * math.sin(2 * math.pi * 220 * t) + 0.2 * math.sin(2 * math.pi * 330 * t + 1.0)
        if hole and hole[0] <= t < hole[1]:
            v *= hole_gain
        frames += struct.pack("<h", int(v * 32767)) * channels
    w.writeframes(bytes(frames))
    w.close()


class LevelCheck(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def wav(self, name, **kw):
        p = os.path.join(self.dir, name)
        make_wav(p, 6.0, **kw)
        return p

    def test_steady_take_passes(self):
        p = self.wav("good.wav")
        s, b, a, ref, diff = lc.score_span(p, 2.0, 2.4)
        self.assertLess(abs(diff), 0.5)
        self.assertTrue(lc.passes(diff))

    def test_hole_fails(self):
        p = self.wav("hole.wav", hole=(2.0, 2.4), hole_gain=0.0)
        diff = lc.score_span(p, 2.0, 2.4)[4]
        self.assertLess(diff, -30.0)
        self.assertFalse(lc.passes(diff))

    def test_dip_of_20_db_fails_and_dip_of_2_db_passes(self):
        deep = self.wav("deep.wav", hole=(2.0, 2.4), hole_gain=0.1)      # -20 dB
        mild = self.wav("mild.wav", hole=(2.0, 2.4), hole_gain=0.794)    # about -2 dB
        self.assertFalse(lc.passes(lc.score_span(deep, 2.0, 2.4)[4]))
        self.assertTrue(lc.passes(lc.score_span(mild, 2.0, 2.4)[4]))

    def test_the_line_is_three_db(self):
        self.assertEqual(lc.TOL_DB, 3.0)
        self.assertTrue(lc.passes(-3.0))
        self.assertFalse(lc.passes(-3.01))
        self.assertFalse(lc.passes(3.01))

    def test_stereo_is_averaged(self):
        p = os.path.join(self.dir, "st.wav")
        make_wav(p, 6.0, channels=2)
        self.assertTrue(lc.passes(lc.score_span(p, 2.0, 2.4)[4]))

    def test_edges_raise(self):
        p = self.wav("edge.wav")
        with self.assertRaises(ValueError):
            lc.score_span(p, 0.2, 0.5)
        with self.assertRaises(ValueError):
            lc.score_span(p, 5.8, 5.95)

    def test_twelve_old_gaps(self):
        self.assertEqual(sum(len(v) for v in lc.OLD_GAPS.values()), 12)


if __name__ == "__main__":
    unittest.main()
