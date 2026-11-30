"""Put the blank-echo guard into the vendor copy of ACE-Step 1.5 (the music studio's code).

Usage: python3 vendor_patch.py VENDOR_DIR [--check]
  VENDOR_DIR  the ACE-Step-1.5 checkout (it has an acestep/ folder)
  --check     change nothing; exit 0 when the patch is in place, 1 when it is not

It copies blank_echo.py next to the model (acestep/models/common/) and adds three small pieces to the turbo model's sampler
(acestep/models/turbo/modeling_acestep_v15_turbo.py): an import, a switch worked out once before the step loop, and one call
inside the loop. Running it twice changes nothing the second time. If the model file has changed so an anchor line is gone,
it stops with a message and writes nothing. Switch the guard off for an A/B test with the environment variable
ACESTEP_BLANK_ECHO_GUARD=0 (the studio then behaves as it did before the patch).
"""
import os
import shutil
import sys

MARK = "blank_echo"
TURBO = os.path.join("acestep", "models", "turbo", "modeling_acestep_v15_turbo.py")
COMMON = os.path.join("acestep", "models", "common")

IMPORT_ANCHOR = "from acestep.models.common.dcw_correction import DCWCorrector\n"
IMPORT_NEW = IMPORT_ANCHOR + "from acestep.models.common import blank_echo  # beatboard issue 27: blank-echo guard\n"

SWITCH_ANCHOR = "        cover_steps = int(num_steps * audio_cover_strength)\n"
SWITCH_NEW = (
    "        # Blank-echo guard (beatboard issue 27): text-to-music only, i.e. the source is the model's own blank.\n"
    "        _echo_guard = (\n"
    "            os.environ.get(\"ACESTEP_BLANK_ECHO_GUARD\", \"1\") != \"0\"\n"
    "            and repaint_mask is None\n"
    "            and cover_noise_strength == 0.0\n"
    "            and not bool((is_covers > 0).any())\n"
    "            and silence_latent is not None\n"
    "            and blank_echo.source_is_blank(src_latents, silence_latent)\n"
    "        )\n"
    + SWITCH_ANCHOR
)

LOOP_ANCHOR = "            # Cache pre-step latent so DCW can reconstruct the predicted\n"
LOOP_NEW = (
    "            if _echo_guard and current_timestep <= blank_echo.T_MAX:\n"
    "                vt, _echo_runs = blank_echo.guard_velocity(xt, vt, current_timestep, src_latents)\n"
    "                if any(_echo_runs):\n"
    "                    logger.info(\"[blank-echo guard] step %d t=%.3f filled frames %s\", step_idx, current_timestep, _echo_runs[0])\n"
    "\n"
    + LOOP_ANCHOR
)

OS_ANCHOR = "import copy\nimport math\n"
OS_NEW = "import copy\nimport math\nimport os\n"


def patch_text(text):
    """The model file's text with the guard added; unchanged when it is already there. Raises ValueError when an anchor is missing."""
    if MARK in text and "_echo_guard" in text:
        return text
    if "\nimport os\n" not in text:
        text = _once(text, OS_ANCHOR, OS_NEW)
    text = _once(text, IMPORT_ANCHOR, IMPORT_NEW)
    text = _once(text, SWITCH_ANCHOR, SWITCH_NEW)
    text = _once(text, LOOP_ANCHOR, LOOP_NEW)
    return text


def _once(text, anchor, new):
    if text.count(anchor) != 1:
        raise ValueError(f"expected the line {anchor.strip()!r} exactly once, found {text.count(anchor)}; the model file changed, patch by hand")
    return text.replace(anchor, new)


def in_place(vendor):
    model = os.path.join(vendor, TURBO)
    copy_ = os.path.join(vendor, COMMON, "blank_echo.py")
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blank_echo.py")
    if not (os.path.exists(model) and os.path.exists(copy_)):
        return False
    with open(model) as f:
        text = f.read()
    with open(copy_) as f:
        copied = f.read()
    with open(src) as f:
        mine = f.read()
    try:
        done = patch_text(text) == text
    except ValueError:
        done = False
    return done and copied == mine


def main(argv):
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    vendor, check = argv[0], "--check" in argv[1:]
    if not os.path.isdir(os.path.join(vendor, "acestep")):
        print(f"{vendor} has no acestep/ folder")
        return 2
    if check:
        ok = in_place(vendor)
        print("patch in place" if ok else "patch NOT in place")
        return 0 if ok else 1
    model = os.path.join(vendor, TURBO)
    with open(model) as f:
        old = f.read()
    new = patch_text(old)  # raises before anything is written
    shutil.copyfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "blank_echo.py"), os.path.join(vendor, COMMON, "blank_echo.py"))
    if new != old:
        with open(model, "w") as f:
            f.write(new)
    print("patched" if new != old else "already patched", model)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
