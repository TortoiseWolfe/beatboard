"""Level check for repaired gaps (beatboard issue 27): is a repaired span as loud as it should be?

Three modes. Only the first two give a verdict you can trust; the third is a diagnostic.

  1. REFERENCE spans (--ref REF.wav TEST.wav START-END ...)
     Same span, same seed: the level of TEST's span minus the level of REF's span, in dB. PASS when abs(diff) <= TOL_DB.
     The reference is another render of the same seed, so it holds the same notes at the same moment. Use it to show an unpatched
     render's gap spans FAIL against a guarded render (about -30 dB), and that two guarded renders agree.
     The word old-gaps in place of the spans means the 12 known gap spans of that seed (seed from the TEST file's folder name).

  2. WHOLE TAKE (--take REF.wav TEST.wav [--allow-pct P])
     Every 0.2 s window of the take, TEST against REF. A window is skipped when either render has a dip frame (a 20 ms frame more than
     25 dB under the 25 frames either side) within 0.3 s of it: a dip is a gap or the edge of one, and that is a different question.
     Flags the windows more than TOL_DB apart. Exit 1 when the flagged share is above --allow-pct (default 0: any flag fails).
     Proof it is steady: a render against itself flags 0; two renders of one seed that only differ in tiling flag 0.

  3. NEIGHBOURS, diagnostic (WAV START-END ... or --old-gaps WAV)
     The span against the average of the 0.5 s of music right before and right after it. Music changes level across a second, so a
     good span can sit more than 3 dB from its neighbours (3 of the 12 old gaps do, in a render whose gaps are filled). Read the
     numbers; do not treat a FAIL here as a gap. No clean same-seed render exists for the gap spans, so mode 1 can show the gap is
     gone (vs the unpatched render, huge diff) but not that the fill is the right level.

Plain Python (wave + array), no numpy, so the unit tests run in CI. Exit 1 when a span fails (modes 1 and 3) or the take fails (mode 2).
"""
import array
import math
import os
import sys
import wave

TOL_DB = 3.0      # the line: a repaired span must sit within 3 dB. Do not loosen it to make a run pass.
NEIGH_S = 0.5     # seconds of music on each side that count as "the neighbours" (diagnostic mode)
FRAME_S = 0.02    # whole-take mode: frame length for dip detection
WIN_S = 0.2       # whole-take mode: window length
PAD_S = 0.3       # whole-take mode: windows this close to a dip frame are skipped
DIP_DB = 25.0     # a frame this far under the frames around it is a dip
DIP_K = 25        # frames either side that make "the frames around it"

# The old gaps of the unpatched base renders (start, end in seconds), from the audio scan of 29 Nov (gaps/scan-before.log).
OLD_GAPS = {
    "s101": [(1.284, 1.678), (2.756, 3.151), (5.116, 5.527), (6.612, 6.986), (57.056, 57.513)],
    "s303": [(11.082, 11.240), (14.598, 14.813), (14.892, 15.046), (79.066, 79.560), (82.625, 82.898),
             (134.618, 134.798), (135.227, 135.750)],
}


def read_mono(path, t0=0.0, t1=None):
    """Samples of seconds [t0, t1) of a wav (to the end when t1 is None), channels averaged, scaled to -1..1, and the sample rate."""
    w = wave.open(path, "rb")
    sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
    code = {2: "h", 4: "i"}[sw]
    i0 = max(int(round(t0 * sr)), 0)
    i1 = w.getnframes() if t1 is None else min(int(round(t1 * sr)), w.getnframes())
    w.setpos(i0)
    raw = array.array(code)
    raw.frombytes(w.readframes(max(i1 - i0, 0)))
    w.close()
    scale = float(2 ** (8 * sw - 1))
    n = len(raw) // ch
    if ch == 1:
        return [v / scale for v in raw[:n]], sr
    return [sum(raw[k * ch:(k + 1) * ch]) / (ch * scale) for k in range(n)], sr


def db_rms(x):
    if not x:
        return -120.0
    return 10.0 * math.log10(max(sum(v * v for v in x) / len(x), 1e-12))


def db_pow(p):
    return 10.0 * math.log10(max(p, 1e-12))


# ---- mode 3: neighbours (diagnostic) ----

def score_span(path, start, end, neigh=NEIGH_S):
    """(span_db, before_db, after_db, reference_db, diff_db) for one span of one wav. Raises ValueError at the take's edges."""
    if start - neigh < 0:
        raise ValueError(f"span {start}-{end} is too near the start for a {neigh} s neighbour")
    span, _ = read_mono(path, start, end)
    before, _ = read_mono(path, start - neigh, start)
    after, sr = read_mono(path, end, end + neigh)
    if len(after) < 0.9 * neigh * sr:
        raise ValueError(f"span {start}-{end} is too near the end for a {neigh} s neighbour")
    s, b, a = db_rms(span), db_rms(before), db_rms(after)
    ref = (b + a) / 2.0
    return s, b, a, ref, s - ref


# ---- mode 1: same span against a reference render ----

def score_span_ref(ref_path, test_path, start, end):
    """(test_db, ref_db, diff_db) for one span: TEST's level minus REF's level, same seconds of both wavs."""
    t, _ = read_mono(test_path, start, end)
    r, _ = read_mono(ref_path, start, end)
    if not t or not r:
        raise ValueError(f"span {start}-{end} is outside a take")
    td, rd = db_rms(t), db_rms(r)
    return td, rd, td - rd


# ---- mode 2: whole take against a reference render ----

def frame_powers(path, frame_s=FRAME_S):
    """Mean power of each whole frame_s frame of a wav (list of floats) and the sample rate."""
    x, sr = read_mono(path)
    f = max(int(round(frame_s * sr)), 1)
    n = len(x) // f
    return [sum(v * v for v in x[i * f:(i + 1) * f]) / f for i in range(n)], sr


def dip_frames(pw, k=DIP_K, drop_db=DIP_DB):
    """List of bools: the frame is more than drop_db under the mean power of the k frames either side of it (itself left out)."""
    n = len(pw)
    cs = [0.0]
    for p in pw:
        cs.append(cs[-1] + p)
    out = []
    for i in range(n):
        lo, hi = max(i - k, 0), min(i + k + 1, n)
        cnt = hi - lo - 1
        loc = (cs[hi] - cs[lo] - pw[i]) / max(cnt, 1)
        out.append(db_pow(pw[i]) - db_pow(loc) < -drop_db)
    return out


def compare_take(ref_pw, test_pw, frame_s=FRAME_S, win_s=WIN_S, pad_s=PAD_S, tol=TOL_DB):
    """Window by window. Returns dict: total windows, kept windows, flagged list of (start_s, diff_db), diffs list."""
    m = min(len(ref_pw), len(test_pw))
    dip_r, dip_t = dip_frames(ref_pw[:m]), dip_frames(test_pw[:m])
    dip = [a or b for a, b in zip(dip_r, dip_t)]
    pad = int(round(pad_s / frame_s))
    w = max(int(round(win_s / frame_s)), 1)
    near = [False] * m
    for i, d in enumerate(dip):
        if d:
            for j in range(max(i - pad, 0), min(i + pad + 1, m)):
                near[j] = True
    total = kept = 0
    flagged, diffs = [], []
    for i in range(0, m - w, w):
        total += 1
        if any(near[i:i + w]):
            continue
        kept += 1
        d = db_pow(sum(test_pw[i:i + w]) / w) - db_pow(sum(ref_pw[i:i + w]) / w)
        diffs.append(d)
        if abs(d) > tol:
            flagged.append((i * frame_s, d))
    return {"total": total, "kept": kept, "flagged": flagged, "diffs": diffs}


def passes(diff, tol=TOL_DB):
    return abs(diff) <= tol


# ---- command line ----

def parse_spans(args, test_path):
    if args == ["old-gaps"]:
        return OLD_GAPS["s303" if "s303" in test_path else "s101"]
    return [tuple(float(v) for v in a.split("-")) for a in args]


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    label = lambda p: os.path.basename(os.path.dirname(p))
    if argv[0] == "--ref":
        ref, test, spans = argv[1], argv[2], parse_spans(argv[3:], argv[2])
        bad = 0
        print(f"{label(test)} against {label(ref)}, same spans: test / ref dB, diff, verdict (line {TOL_DB} dB)")
        for s0, s1 in spans:
            t, r, diff = score_span_ref(ref, test, s0, s1)
            ok = passes(diff)
            bad += 0 if ok else 1
            print(f"  {s0:8.3f}-{s1:8.3f}  {t:7.1f} {r:7.1f}  diff {diff:+6.1f}  {'PASS' if ok else 'FAIL'}")
        print(f"{len(spans) - bad} of {len(spans)} pass")
        return 1 if bad else 0
    if argv[0] == "--take":
        ref, test = argv[1], argv[2]
        allow = float(argv[argv.index("--allow-pct") + 1]) if "--allow-pct" in argv else 0.0
        rp, _ = frame_powers(ref)
        tp, _ = frame_powers(test)
        r = compare_take(rp, tp)
        pct = 100.0 * len(r["flagged"]) / max(r["kept"], 1)
        d = sorted(r["diffs"]) or [0.0]
        print(f"{label(test)} against {label(ref)}: windows {r['total']}, kept {r['kept']} ({100 * (1 - r['kept'] / max(r['total'], 1)):.0f}% left out near dips); "
              f"diff p5 {d[int(0.05 * (len(d) - 1))]:+.2f} p50 {d[len(d) // 2]:+.2f} p95 {d[int(0.95 * (len(d) - 1))]:+.2f}; "
              f"outside {TOL_DB} dB: {len(r['flagged'])} ({pct:.2f}%), allowed {allow}%")
        for t0, dd in r["flagged"][:20]:
            print(f"  flagged {t0:8.2f} s  {dd:+6.1f} dB")
        return 1 if pct > allow else 0
    if argv[0] == "--old-gaps":
        path = argv[1]
        spans = OLD_GAPS["s303" if "s303" in path else "s101"]
    else:
        path = argv[0]
        spans = [tuple(float(v) for v in a.split("-")) for a in argv[1:]]
    bad = 0
    print(f"DIAGNOSTIC (neighbours; a FAIL is not proof of a gap) {label(path)}: span / before / after / reference dB, diff, verdict (line {TOL_DB} dB)")
    for s0, s1 in spans:
        s, b, a, ref, diff = score_span(path, s0, s1)
        ok = passes(diff)
        bad += 0 if ok else 1
        print(f"  {s0:8.3f}-{s1:8.3f}  {s:7.1f} {b:7.1f} {a:7.1f} {ref:7.1f}  diff {diff:+6.1f}  {'PASS' if ok else 'FAIL'}")
    print(f"{len(spans) - bad} of {len(spans)} pass")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
