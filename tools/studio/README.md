# Studio: blank-echo guard (beatboard issue 27, short gaps in generated songs)

## What is here

- `blank_echo.py`: the guard's decisions in plain Python (finds runs of frames that lean toward the model's "silence" frame, fills them). No GPU needed to test it.
- `vendor_patch.py`: copies `blank_echo.py` next to the ACE-Step model and wires `guard_velocity` into the turbo sampler. `--check` says whether the patch is in place. The model code is upstream's, so the patch lives here and is reapplied after every update of the vendor copy.
- `echo_check.py`: the gap test. Renders a song per seed inside the studio image and reports blank-echo runs in the model's finished latents. Exit 1 if any.
- `test_blank_echo.py` + `fixtures/`: unit tests on the distances measured from the unpatched renders of seeds 101 and 303.

## What the measurements showed (seeds 101 and 303, six renders each way)

- Cause: the model's own output, before the decoder, holds a few frames close to the blank frame it was handed. Same with the wavelet correction (DCW) on or off, tiled or whole decoding, and in the lossless wav. So it is made in the model, not by DCW, the decoder or mp3.
- Unpatched: 5 / 5 / 3 runs for seed 101 and 8 / 8 / 3 for seed 303 (base / untiled / no DCW). Audio scan (silences of 0.15 s or more under -45 dB, off the sixteenth grid): 18 across the six renders.
- Patched, first version (guard fills each run with a line between its two neighbours, pushed out to the take's median distance from the blank): 0 runs in all six renders. Audio scan: 2 off-grid silences, both at 102.9 s of seed 303 (0.21 s), a quiet break that was already there and is not an echo run.

## The level check (`level_check.py`)

The latent test says nothing about how loud the sound is. `level_check.py` scores a span of a wav against the 0.5 s of music right before and right after it (the two neighbour levels averaged in dB). Pass = within 3 dB (`TOL_DB`, do not loosen it to make a run pass). `--old-gaps WAV` scores the 12 old gap spans.

Proof on the unpatched renders, before it scored anything else (`gaps/prove-level.log` in the lane notes): all 24 old gap spans of the unpatched base and untiled renders FAIL, by 29 to 40 dB. Limit of the check, measured on ordinary music with no gap (`gaps/calib-level.log`): 10 to 25% of short spans (0.2 to 0.4 s) of a good take sit more than 3 dB from their neighbours (a rest or a soft note), so one miss does not by itself prove a dip. Read a miss together with the lowest 40 ms frame in the span.

## The guard, second version

The first version (fill from sampler step 3, lerp) cleared the latent test but 10 of 12 old gaps still decoded 20 to 30 dB under their neighbours. The sampler pulls a filled frame back toward the blank on the next step, so by the last step the frames sat at distance 7.6 from the blank (an ordinary frame is 11) and the guard's line (0.65 of the median) no longer saw them. Now the guard runs from the first step (`T_MAX` 1.0) and acts at 0.85 of the median (`GUARD_RATIO`), while the latent test keeps judging at 0.65 (`RATIO`).

Result (renders `gaps/e4`, seeds 101 and 303): blank-echo runs 0 in all six renders (base, untiled, no DCW). Level check on the 12 old gaps of the base renders: seed 101 passes 5 of 5 (diff -2.9 to +2.2 dB), seed 303 passes 2 of 7. In 11 of the 12 spans no 40 ms frame is under -40 dB any more and the nearest frame to the blank is 9.2 or more (3 to 6 before). The five seed 303 misses: 11.1 s is louder than its neighbours (+3.8), 14.9 s has a 2-frame pocket down to -46 dB (shorter than the guard's 4-frame minimum), and 79.1 s, 82.6 s and 135.2 s are quiet spans (lowest frame -24 to -27 dB) between loud neighbours, which is what ordinary music does. So the 12-of-12 line is not reached; 7 of 12 pass. A mirror fill and a guard line of 0.90 were also tried and are no better (0.90 merges neighbouring runs past the 40-frame limit and leaves runs).

Not shown: whether the take sounds right to an ear; the guard also changes the rest of the song (each fill changes the sampler's path), so the music at an old gap's time is not the same music as before.

## Run it

Unit tests (no GPU): `cd tools/studio && python3 -m unittest discover -s . -p "test_*.py"`.
Gap test (GPU, inside the studio image only): `python echo_check.py OUTDIR 101,303 --variants base,untiled,nodcw`.
