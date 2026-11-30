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

The latent test says nothing about how loud the sound is. `level_check.py` has three modes. Pass = within 3 dB (`TOL_DB`, do not loosen it to make a run pass).

1. **Same span against a reference render** (`--ref REF.wav TEST.wav START-END ...`, or the word `old-gaps` for the 12 known spans). The reference is another render of the same seed, so it holds the same notes at the same moment. This is the mode that gives a verdict.
2. **Whole take** (`--take REF.wav TEST.wav [--allow-pct P]`). Every 0.2 s window of TEST against REF; a window is skipped when either render has a dip frame (a 20 ms frame more than 25 dB under the 25 frames either side) within 0.3 s, because a dip is a gap and that is mode 1's question. Exit 1 when the flagged share is above `--allow-pct` (default 0).
3. **Neighbours, diagnostic** (`WAV START-END ...` or `--old-gaps WAV`). The span against the 0.5 s of music right before and after it. Music changes level across a second, so a good span can sit more than 3 dB from its neighbours (10 to 25% of ordinary short spans do: `gaps/calib-level.log`). A FAIL here is not proof of a gap; it was this mode that called three good gap fills bad.

Proof on the real renders (`gaps/prove-level2.log`, `gaps/prove-level2-after.log` in the lane notes; seeds 101 and 303):

- A render against itself: 0 flags. Two unpatched renders that differ only in tiling (`base` vs `untiled`): 0 flags, level difference under 0.1 dB at p5 and p95.
- All 24 old gap spans (12 spans, base and untiled) of the unpatched renders against the guarded render `e6`: all FAIL, by 27 to 39 dB.
- The late guard (`after`, fills from the last steps) against the unpatched render: 2 of 561 and 1 of 547 kept windows flagged (0.36% and 0.18%), so it leaves the rest of the song alone.
- The guard from step 0 (`e6`, the one in this change) against the unpatched render: 7.4% and 8.0% of kept windows flagged. The guard changes the sampler's path, so ordinary music moves in level. This is the cost of the fix, not a defect of the check.

Limit: no clean render of these seeds exists (all six renders of both seeds carry the defect), so no reference can say what level a filled gap should have. Mode 1 shows the gap is gone, not that the fill is the right loudness. Guarded runs with different settings disagree on the fill level by 0 to 14 dB (`gaps/rescore12.log`).

## The guard, second version

The first version (fill from sampler step 3, lerp) cleared the latent test but 10 of 12 old gaps still decoded 20 to 30 dB under their neighbours. The sampler pulls a filled frame back toward the blank on the next step, so by the last step the frames sat at distance 7.6 from the blank (an ordinary frame is 11) and the guard's line (0.65 of the median) no longer saw them. Now the guard runs from the first step (`T_MAX` 1.0) and acts at 0.85 of the median (`GUARD_RATIO`), while the latent test keeps judging at 0.65 (`RATIO`).

Result (renders `gaps/e4`, seeds 101 and 303): blank-echo runs 0 in all six renders (base, untiled, no DCW). Level check on the 12 old gaps of the base renders: seed 101 passes 5 of 5 (diff -2.9 to +2.2 dB), seed 303 passes 2 of 7. In 11 of the 12 spans no 40 ms frame is under -40 dB any more and the nearest frame to the blank is 9.2 or more (3 to 6 before). The five seed 303 misses: 11.1 s is louder than its neighbours (+3.8), 14.9 s has a 2-frame pocket down to -46 dB (shorter than the guard's 4-frame minimum), and 79.1 s, 82.6 s and 135.2 s are quiet spans (lowest frame -24 to -27 dB) between loud neighbours, which is what ordinary music does. So the 12-of-12 line is not reached; 7 of 12 pass. A mirror fill and a guard line of 0.90 were also tried and are no better (0.90 merges neighbouring runs past the 40-frame limit and leaves runs).

### Pockets (third change, renders `gaps/e6`)

The 80 ms pocket at 14.892 s of seed 303 is only 2 frames long, under `MIN_LEN`, so neither the guard nor the test saw it. `pocket_runs` now finds 1 to 3 frame pockets under 0.70 of the median distance (`POCKET_RATIO`); a pocket needs 2 frames of song on each side (`SIDE`, at 0.75 of the median) so the fade-out at the end of a take, which slides down to the blank, is never filled. The guard fills them with the long runs (`guard_runs`) and the gap test (`echo_check.py`) counts them with the long runs (`found_runs`). Tests in `test_blank_echo.py` class `Pockets`, with the real distance traces of seeds 101 and 303 in `fixtures/`.

Result: blank-echo runs and pockets 0 in all six renders; the 14.892 s pocket now reads +0.3 dB against its neighbours (diagnostic mode). The twelve old gap spans, scored by the neighbour diagnostic: 9 of 12 within 3 dB (seed 101 5 of 5, seed 303 4 of 7). The three misses (79.066, 82.625, 135.227 s) have no dip frame; they are quiet music between loud neighbours. Against another guarded run (`e5`) the same spans agree within 3 dB in 8 of 12; with `T_MAX` 0.6 (run `e7`, rejected) the fills come out up to 14 dB louder (2 of 12 spans within 3 dB of e6), so the fill level moves with the guard's settings and there is no clean reference to say which is right. The late guard (`after`) leaves all but two of the 12 spans 20 to 54 dB down.

Cost: the guard from step 0 changes the sampler's path in 7 to 8% of ordinary 0.2 s windows (more than 3 dB), against 0.2 to 0.4% for the late guard. That is the price of removing the gaps; it is not a defect of the check.

### Untiled decode and "CUDA error: device not ready"

What happened: twice the gap test (`echo_check.py ... --variants base,untiled,nodcw`, seeds 101 then 303) printed `untiled seed 303: render FAILED Error: CUDA error: device not ready` in the VAE decode (`conv1d`). What the repeats show (lane notes `gaps/repro.log`, RTX 3060 Ti, 8 GB):

- An untiled decode of a 150 s take peaks at 14.4 GB allocated (`max=` in the logs), nearly twice the card, so the driver pages the rest to system memory. The tiled decode the studio uses peaks near 5.8 GB.
- Untiled seed 303 as the only render of a fresh process: 5 of 5 runs fine on an idle card, and 2 of 2 with another process holding 5.5 GB (the driver paged that process out, the card read 0.3 GB used again, so this is not a real squeeze). Not reproduced in these 7 tries.
- Across the lane's logs, the first untiled decode of a process worked 15 of 15 times (8 runs of the two-seed test plus the 7 fresh single-seed runs above). The second untiled decode of a process (seed 303 after seed 101) worked 5 times (`before`, `e4`, `e5`, `e6`, `e7`), failed with `device not ready` 2 times (`e3`, `after`) and, in one run (`repro-two1`), found 0.31 GB free, fell back to the CPU decode (`Only 0.31 GB free VRAM; auto-enabling CPU VAE decode`) and had not finished after 20 minutes, so it was stopped. The free-VRAM line before the decode read 1.96 GB in the passing and the failing runs alike, so it does not tell them apart.

So it is intermittent, and it is tied to the second full-length decode in one process, not to the seed. My reading: the first decode leaves the card oversubscribed (14.4 GB peak on 8 GB), the driver is already paging, and the second decode sometimes stalls long enough for the driver to give up; that is a reading, not something a run showed. Run each untiled render in its own process, and never use `untiled` for anything but this test; the studio's own path is tiled and never needs the room. No tiled render has failed this way.

Not shown: whether the take sounds right to an ear; the guard also changes the rest of the song (each fill changes the sampler's path), so the music at an old gap's time is not the same music as before.

## Run it

Unit tests (no GPU): `cd tools/studio && python3 -m unittest discover -s . -p "test_*.py"`.
Gap test (GPU, inside the studio image only): `python echo_check.py OUTDIR 101,303 --variants base,untiled,nodcw`.
