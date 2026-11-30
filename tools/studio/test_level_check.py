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


class ReferenceSpans(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def wav(self, name, **kw):
        p = os.path.join(self.dir, name)
        make_wav(p, 6.0, **kw)
        return p

    def test_same_render_against_itself_is_zero(self):
        p = self.wav("a.wav")
        self.assertAlmostEqual(lc.score_span_ref(p, p, 2.0, 2.4)[2], 0.0, places=6)

    def test_gap_against_a_filled_twin_fails(self):
        ref = self.wav("filled.wav")
        gap = self.wav("gap.wav", hole=(2.0, 2.4), hole_gain=0.0)
        diff = lc.score_span_ref(ref, gap, 2.0, 2.4)[2]
        self.assertLess(diff, -30.0)
        self.assertFalse(lc.passes(diff))

    def test_music_that_changes_level_is_not_a_gap(self):
        # the neighbour mode would call this a FAIL (the span is quieter than what is around it); the twin shows it is the music
        quiet = self.wav("quiet.wav", hole=(2.0, 2.4), hole_gain=0.3)
        twin = self.wav("quiet-twin.wav", hole=(2.0, 2.4), hole_gain=0.3)
        self.assertFalse(lc.passes(lc.score_span(quiet, 2.0, 2.4)[4]))
        self.assertTrue(lc.passes(lc.score_span_ref(twin, quiet, 2.0, 2.4)[2]))

    def test_six_db_off_fails_two_db_off_passes(self):
        ref = self.wav("ref.wav")
        self.assertFalse(lc.passes(lc.score_span_ref(ref, self.wav("six.wav", hole=(2.0, 2.4), hole_gain=0.5), 2.0, 2.4)[2]))
        self.assertTrue(lc.passes(lc.score_span_ref(ref, self.wav("two.wav", hole=(2.0, 2.4), hole_gain=0.794), 2.0, 2.4)[2]))

    def test_old_gaps_keyword_picks_the_seed(self):
        self.assertEqual(len(lc.parse_spans(["old-gaps"], "/x/base-s101/a.wav")), 5)
        self.assertEqual(len(lc.parse_spans(["old-gaps"], "/x/base-s303/a.wav")), 7)
        self.assertEqual(lc.parse_spans(["1.0-2.0"], "/x"), [(1.0, 2.0)])


class WholeTake(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def powers(self, name, **kw):
        p = os.path.join(self.dir, name)
        make_wav(p, 6.0, **kw)
        return lc.frame_powers(p)[0]

    def test_render_against_itself_flags_nothing(self):
        a = self.powers("a.wav")
        r = lc.compare_take(a, a)
        self.assertEqual(r["flagged"], [])
        self.assertGreater(r["kept"], 20)

    def test_a_level_shift_is_flagged_where_it_is(self):
        ref = self.powers("ref.wav")
        shifted = self.powers("shift.wav", hole=(2.0, 3.0), hole_gain=0.5)   # -6 dB for one second
        r = lc.compare_take(ref, shifted)
        starts = [t for t, _ in r["flagged"]]
        self.assertTrue(4 <= len(starts) <= 6, starts)
        self.assertTrue(all(1.9 <= t <= 3.0 for t in starts), starts)
        self.assertTrue(all(abs(d - 6.0) < 0.5 for _, d in r["flagged"]) or all(abs(d + 6.0) < 0.5 for _, d in r["flagged"]))

    def test_a_dip_and_its_surroundings_are_left_out_not_flagged(self):
        ref = self.powers("ref.wav")
        gap = self.powers("gap.wav", hole=(2.0, 2.4), hole_gain=0.0)
        r = lc.compare_take(ref, gap)
        self.assertEqual(r["flagged"], [])
        self.assertLess(r["kept"], r["total"])

    def test_dip_frames_finds_the_hole_only(self):
        gap = self.powers("gap.wav", hole=(2.0, 2.4), hole_gain=0.0)
        d = lc.dip_frames(gap)
        idx = [i for i, v in enumerate(d) if v]
        self.assertTrue(idx and all(98 <= i <= 122 for i in idx), idx)

    def test_the_line_is_three_db_in_take_mode_too(self):
        ref = self.powers("ref.wav")
        two = self.powers("two.wav", hole=(2.0, 3.0), hole_gain=0.794)
        self.assertEqual(lc.compare_take(ref, two)["flagged"], [])


if __name__ == "__main__":
    unittest.main()
