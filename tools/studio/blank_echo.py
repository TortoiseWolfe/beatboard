"""Blank-echo guard for the ACE-Step music model (beatboard issue 27, short gaps in generated songs).

What goes wrong: for text-to-music the model is handed a blank "source" (frames of its own silence latent) next to the
noise it turns into the song. At a few places, chosen by the seed, its prediction of the finished song leans toward that
blank from the first sampler steps and ends a few frames (0.15 s to 0.5 s) from it, so the take has a dropout nobody asked
for. Measured on seeds 101 and 303 with DCW on and off, tiled and whole decoding, and in the lossless wav: the model's own
output holds the gap, so it is not DCW, the decoder or mp3 (tools/studio/README.md has the numbers).

The guard looks at the model's prediction of the finished song at each sampler step. A frame whose prediction sits much
nearer the blank it was given than an ordinary frame does is a blank echo. A short run of echo frames with song on both
sides is filled with a straight line between the frames on either side, pushed out until it is as far from the blank as an
ordinary frame, and the sampler carries on from a song with no hole. Long runs (a real intro or ending) and runs touching either end of the take are left alone.

This file holds the decisions, in plain Python, so the tests need no GPU and no torch. vendor_patch.py copies this file next
to the model and wires `guard_velocity` into the sampler.
"""

RATIO = 0.65      # the gap test calls a frame blank when its distance to the blank is under this share of the take's median distance
GUARD_RATIO = 0.85  # the guard acts a little wider than the test judges, so a frame sitting on the test's line is not left behind
MIN_LEN = 4       # frames (40 ms each): 0.16 s, the shortest gap a listener hears (the factory's gap check starts at 0.15 s)
MAX_LEN = 40      # frames (1.6 s); longer runs are an intro, a break or an ending the model meant
JOIN = 2          # runs this close together (frames) count as one
T_MAX = 1.0       # the guard runs from the first sampler step (t = 1.0); the lean toward the blank is already there at step 0
SOURCE_TOL = 0.05  # the guard runs only when the model's source IS the blank (text-to-music), within this per value


def median(values):
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def echo_runs(dist, ratio=RATIO, min_len=MIN_LEN, max_len=MAX_LEN, join=JOIN):
    """Frame ranges [(start, end)) of blank echo, from dist = distance of each frame's prediction to the blank it was given."""
    n = len(dist)
    if n == 0:
        return []
    limit = ratio * median(dist)
    blank = [d < limit for d in dist]
    runs, i = [], 0
    while i < n:
        if not blank[i]:
            i += 1
            continue
        j = i
        while j < n:
            if blank[j]:
                j += 1
                continue
            k = j
            while k < n and not blank[k] and k - j < join:
                k += 1
            if k < n and blank[k] and k - j <= join:
                j = k
            else:
                break
        runs.append((i, j))
        i = j
    return [(a, b) for a, b in runs if min_len <= b - a <= max_len and a > 0 and b < n]


def fill_weights(a, b):
    """For each frame f of a run [a, b), the weight w of the frame after the run: value = (1 - w) * frame[a - 1] + w * frame[b]."""
    span = b - a + 1
    return [(f - a + 1) / span for f in range(a, b)]


def source_is_blank(src, silence, tol=SOURCE_TOL):
    """True when the source the model was given is the blank (text-to-music), not real audio (cover, repaint). Tensors [B, F, C]."""
    frames = src.shape[1]
    return float((src.float() - silence[:, :frames, :].float().to(src.device)).abs().max()) <= tol


def guard_velocity(xt, vt, t, src):
    """Return (vt', runs): the sampler's velocity with the blank echo in the predicted finished song filled in.
    xt, vt, src are tensors [B, F, C]; t is the sampler time (a float above 0). The prediction x0 = xt - vt * t is changed
    where it echoes the blank, and the velocity is recomputed so that xt - vt' * t is the filled prediction."""
    import torch

    x0 = (xt.float() - vt.float() * t)
    found = []
    changed = False
    for b in range(x0.shape[0]):
        blank = src[b].float()
        dist = (x0[b] - blank).norm(dim=-1).tolist()
        runs = echo_runs(dist, ratio=GUARD_RATIO)
        found.append(runs)
        med = median(dist)
        for a, e in runs:
            w = torch.tensor(fill_weights(a, e), device=x0.device, dtype=x0.dtype).unsqueeze(-1)
            x0[b, a:e] = (1.0 - w) * x0[b, a - 1] + w * x0[b, e]
            # A straight line between two frames can still pass close to the blank, so push each filled frame away from the
            # blank along its own direction until it is as far as an ordinary frame (the take's median distance).
            v = x0[b, a:e] - blank[a:e]
            d = v.norm(dim=-1, keepdim=True).clamp_min(1e-6)
            x0[b, a:e] = blank[a:e] + v * (med / d).clamp_min(1.0)
            changed = True
    if not changed:
        return vt, found
    return ((xt.float() - x0) / t).to(vt.dtype), found
