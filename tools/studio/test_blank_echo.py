import json
import os
import tempfile
import unittest

import blank_echo as be
import vendor_patch as vp

HERE = os.path.dirname(os.path.abspath(__file__))


def profile(n=400, runs=(), level=4.0, base=11.0):
    """A distance profile: an ordinary frame sits `base` from the blank, frames in `runs` sit `level` from it."""
    d = [base + (i % 5) * 0.3 for i in range(n)]
    for a, b in runs:
        for i in range(a, b):
            d[i] = level
    return d


class EchoRuns(unittest.TestCase):
    def test_finds_a_short_gap(self):
        self.assertEqual(be.echo_runs(profile(runs=[(100, 110)])), [(100, 110)])

    def test_finds_every_gap(self):
        self.assertEqual(be.echo_runs(profile(runs=[(30, 40), (200, 208), (300, 305)])), [(30, 40), (200, 208), (300, 305)])

    def test_clean_song_has_none(self):
        self.assertEqual(be.echo_runs(profile()), [])

    def test_too_short_to_hear_is_left(self):
        self.assertEqual(be.echo_runs(profile(runs=[(100, 103)])), [])

    def test_long_stretch_is_a_break_the_model_meant(self):
        self.assertEqual(be.echo_runs(profile(runs=[(100, 160)])), [])

    def test_intro_and_ending_are_left(self):
        self.assertEqual(be.echo_runs(profile(runs=[(0, 12), (388, 400)])), [])

    def test_a_blip_inside_a_gap_does_not_split_it(self):
        d = profile(runs=[(100, 105), (106, 111)])
        self.assertEqual(be.echo_runs(d), [(100, 111)])

    def test_two_gaps_far_apart_stay_two(self):
        self.assertEqual(len(be.echo_runs(profile(runs=[(100, 108), (120, 128)]))), 2)

    def test_empty(self):
        self.assertEqual(be.echo_runs([]), [])

    def test_a_dip_that_is_only_a_little_nearer_is_not_a_gap(self):
        self.assertEqual(be.echo_runs(profile(runs=[(100, 110)], level=9.0)), [])


class FillWeights(unittest.TestCase):
    def test_straight_line_between_the_neighbours(self):
        w = be.fill_weights(10, 13)  # frames 10, 11, 12 between frame 9 and frame 13
        self.assertEqual([round(x, 3) for x in w], [0.25, 0.5, 0.75])

    def test_one_frame(self):
        self.assertEqual(be.fill_weights(5, 6), [0.5])


class RealProfiles(unittest.TestCase):
    """Distance profiles measured from real renders (tools/studio/fixtures, made by echo_check.py on the unpatched studio)."""

    def load(self, name):
        with open(os.path.join(HERE, "fixtures", name)) as f:
            return json.load(f)

    def test_guard_acts_wider_than_the_test_judges(self):
        self.assertGreater(be.GUARD_RATIO, be.RATIO)
        self.assertEqual(be.T_MAX, 1.0)   # from the first sampler step: the lean is already there at step 0

    def test_seed_101_has_its_gaps(self):
        runs = be.echo_runs(self.load("before-s101.json"))
        self.assertGreaterEqual(len(runs), 4)   # the sound has gaps at 1.3, 2.8, 5.1, 6.6 and 57 s

    def test_seed_303_has_its_gaps(self):
        runs = be.echo_runs(self.load("before-s303.json"))
        self.assertGreaterEqual(len(runs), 5)


ANCHORS = (
    "import copy\nimport math\nimport time\n\n"
    + vp.IMPORT_ANCHOR
    + "\nclass M:\n    def generate_audio(self):\n        x = 1\n"
    + vp.SWITCH_ANCHOR
    + "        for step_idx in range(8):\n            vt = 1\n"
    + vp.LOOP_ANCHOR
    + "            xt_before_step = xt\n"
)


class VendorPatch(unittest.TestCase):
    def test_adds_all_pieces(self):
        out = vp.patch_text(ANCHORS)
        for piece in ("\nimport os\n", "import blank_echo", "_echo_guard = (", "blank_echo.guard_velocity("):
            self.assertIn(piece, out)
        compile(out, "model", "exec")  # the patched file is still valid Python

    def test_guard_call_comes_before_the_dcw_cache_line(self):
        out = vp.patch_text(ANCHORS)
        self.assertLess(out.index("guard_velocity("), out.index(vp.LOOP_ANCHOR))
        self.assertLess(out.index("_echo_guard = ("), out.index(vp.SWITCH_ANCHOR))

    def test_second_run_changes_nothing(self):
        once = vp.patch_text(ANCHORS)
        self.assertEqual(vp.patch_text(once), once)

    def test_missing_anchor_stops_and_names_the_line(self):
        broken = ANCHORS.replace(vp.LOOP_ANCHOR, "")
        with self.assertRaises(ValueError) as cm:
            vp.patch_text(broken)
        self.assertIn("Cache pre-step latent", str(cm.exception))

    def test_cli_patches_a_checkout_and_checks_it(self):
        with tempfile.TemporaryDirectory() as root:
            model = os.path.join(root, vp.TURBO)
            os.makedirs(os.path.dirname(model))
            os.makedirs(os.path.join(root, vp.COMMON))
            with open(model, "w") as f:
                f.write(ANCHORS)
            self.assertEqual(vp.main([root, "--check"]), 1)
            self.assertEqual(vp.main([root]), 0)
            self.assertEqual(vp.main([root, "--check"]), 0)
            self.assertTrue(os.path.exists(os.path.join(root, vp.COMMON, "blank_echo.py")))
            self.assertEqual(vp.main([root]), 0)  # idempotent

    def test_cli_writes_nothing_when_an_anchor_is_gone(self):
        with tempfile.TemporaryDirectory() as root:
            model = os.path.join(root, vp.TURBO)
            os.makedirs(os.path.dirname(model))
            os.makedirs(os.path.join(root, vp.COMMON))
            broken = ANCHORS.replace(vp.SWITCH_ANCHOR, "")
            with open(model, "w") as f:
                f.write(broken)
            with self.assertRaises(ValueError):
                vp.main([root])
            with open(model) as f:
                self.assertEqual(f.read(), broken)
            self.assertFalse(os.path.exists(os.path.join(root, vp.COMMON, "blank_echo.py")))


if __name__ == "__main__":
    unittest.main()
