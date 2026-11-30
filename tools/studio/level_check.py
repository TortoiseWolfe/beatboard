"""Level check for repaired gaps (beatboard issue 27): is a span as loud as the music around it?

The blank-echo test (echo_check.py) looks at the model's latents. This one looks at the sound: for a span of a wav it
compares the span's level with the level of the music just before and just after it.

  diff = span level (dB RMS) - reference level (dB)
  reference = the two neighbour levels averaged in dB (neighbour = the NEIGH_S seconds right before / right after the span)
  PASS when abs(diff) <= TOL_DB

Plain Python (wave + array), no numpy, so the unit tests run in CI. Usage:
  python3 level_check.py WAV START-END [START-END ...]          one wav, spans in seconds
  python3 level_check.py --old-gaps WAV                          the 12 old gap spans of a render (seed from the file's folder name)
Exit 1 when any span fails.
"""
import array
import math
import os
import sys
import wave

TOL_DB = 3.0      # the line: a repaired span must sit within 3 dB of its neighbours. Do not loosen it to make a run pass.
NEIGH_S = 0.5     # seconds of music on each side that count as "the neighbours"

# The old gaps of the unpatched base renders (start, end in seconds), from the audio scan of 29 Nov (gaps/scan-before.log).
OLD_GAPS = {
    "s101": [(1.284, 1.678), (2.756, 3.151), (5.116, 5.527), (6.612, 6.986), (57.056, 57.513)],
    "s303": [(11.082, 11.240), (14.598, 14.813), (14.892, 15.046), (79.066, 79.560), (82.625, 82.898),
             (134.618, 134.798), (135.227, 135.750)],
}


def read_mono(path, t0, t1):
    """Samples of seconds [t0, t1) of a wav, channels averaged, scaled to -1..1 (list of floats), and the sample rate."""
    w = wave.open(path, "rb")
    sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
    code = {2: "h", 4: "i"}[sw]
    i0 = max(int(round(t0 * sr)), 0)
    i1 = min(int(round(t1 * sr)), w.getnframes())
    w.setpos(i0)
    raw = array.array(code)
    raw.frombytes(w.readframes(max(i1 - i0, 0)))
    scale = float(2 ** (8 * sw - 1))
    n = len(raw) // ch
    return [sum(raw[k * ch:(k + 1) * ch]) / (ch * scale) for k in range(n)], sr


def db_rms(x):
    if not x:
        return -120.0
    return 10.0 * math.log10(max(sum(v * v for v in x) / len(x), 1e-12))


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


def passes(diff, tol=TOL_DB):
    return abs(diff) <= tol


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "--old-gaps":
        path = argv[1]
        seed = "s303" if "s303" in path else "s101"
        spans = OLD_GAPS[seed]
    else:
        path = argv[0]
        spans = [tuple(float(v) for v in a.split("-")) for a in argv[1:]]
    bad = 0
    print(f"{os.path.basename(os.path.dirname(path))}: span / before / after / reference dB, diff, verdict (line {TOL_DB} dB)")
    for s0, s1 in spans:
        s, b, a, ref, diff = score_span(path, s0, s1)
        ok = passes(diff)
        bad += 0 if ok else 1
        print(f"  {s0:8.3f}-{s1:8.3f}  {s:7.1f} {b:7.1f} {a:7.1f} {ref:7.1f}  diff {diff:+6.1f}  {'PASS' if ok else 'FAIL'}")
    print(f"{len(spans) - bad} of {len(spans)} pass")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
