# Studio: blank-echo guard (beatboard issue 27, short gaps in generated songs)

## What is here

- `blank_echo.py`: the guard's decisions in plain Python (finds runs of frames that lean toward the model's "silence" frame, fills them). No GPU needed to test it.
- `vendor_patch.py`: copies `blank_echo.py` next to the ACE-Step model and wires `guard_velocity` into the turbo sampler. `--check` says whether the patch is in place. The model code is upstream's, so the patch lives here and is reapplied after every update of the vendor copy.
- `echo_check.py`: the gap test. Renders a song per seed inside the studio image and reports blank-echo runs in the model's finished latents. Exit 1 if any.
- `test_blank_echo.py` + `fixtures/`: unit tests on the distances measured from the unpatched renders of seeds 101 and 303.

## What the measurements showed (seeds 101 and 303, six renders each way)

- Cause: the model's own output, before the decoder, holds a few frames close to the blank frame it was handed. Same with the wavelet correction (DCW) on or off, tiled or whole decoding, and in the lossless wav. So it is made in the model, not by DCW, the decoder or mp3.
- Unpatched: 5 / 5 / 3 runs for seed 101 and 8 / 8 / 3 for seed 303 (base / untiled / no DCW). Audio scan (silences of 0.15 s or more under -45 dB, off the sixteenth grid): 18 across the six renders.
- Patched (guard fills each run with a line between its two neighbours, pushed out to the take's median distance from the blank): 0 runs in all six renders. Audio scan: 2 off-grid silences, both at 102.9 s of seed 303 (0.21 s), a quiet break that was already there and is not an echo run.

## What is not fixed

The latent check passes, but the filled spans still decode quiet. Of the 12 old gaps in the two base renders, 2 are now at the level of the music around them (14.9 s and 82.6 s of seed 303). The other 10 sit 20 to 30 dB under it (about -44 to -54 dB against -22 dB around them); several are only just above the scan's -45 dB line, so the scan calls them fixed. A mirror fill (copy of the frames before the run) was tried on the same two base renders and is no better. So "0 runs" and "0 scan hits" are true, but "no audible dip" is not yet shown; an ear check is needed before this is called a fix. Ideas, untested: guard earlier in the sampler, or retry a take that the gap test flags with another seed.

## Run it

Unit tests (no GPU): `cd tools/studio && python3 -m unittest discover -s . -p "test_*.py"`.
Gap test (GPU, inside the studio image only): `python echo_check.py OUTDIR 101,303 --variants base,untiled,nodcw`.
