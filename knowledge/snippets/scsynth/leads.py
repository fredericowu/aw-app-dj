"""scsynth (supriya) leads: talk-box/formant lead (saw into three resonant band-passes per vowel) and a portamento
whistle lead (one long synth whose pitch control is changed with /n_set and smoothed by Lag). Run: song.py --out score.osc
"""
import argparse
import struct

from supriya import synthdef
from supriya.ugens import BPF, CombL, Lag, Line, Out, Pulse, Saw, SinOsc

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True); ap.add_argument("--seed", type=int, default=1)
args = ap.parse_args()
BEAT = 60 / 120          # 120 BPM; one bar = 2 s


# ---- minimal NRT score writer (same as the seed song Copper Wire) -------------------------------------------
def _s(x):
    b = x.encode() + b"\x00"; return b + b"\x00" * (-len(b) % 4)


def msg(addr, *a):
    tags, pay = ",", b""
    for v in a:
        if isinstance(v, bytes):
            tags += "b"; pay += struct.pack(">i", len(v)) + v + b"\x00" * (-len(v) % 4)
        elif isinstance(v, float):
            tags += "f"; pay += struct.pack(">f", v)
        elif isinstance(v, int):
            tags += "i"; pay += struct.pack(">i", v)
        else:
            tags += "s"; pay += _s(str(v))
    return _s(addr) + _s(tags) + pay


def bundle(t, m):
    sec = int(t); frac = int((t - sec) * 2 ** 32) or (1 if t == 0 else 0)
    return b"#bundle\x00" + struct.pack(">II", sec, frac) + struct.pack(">i", len(m)) + m


EV, NID = [], [1000]


def new(name, t, group=1, **kw):
    """Start synth `name` at time t (s). group 1 = sources, group 2 = effects (runs after sources)."""
    NID[0] += 1; a = []
    for k, v in kw.items():
        a += [k, float(v)]
    EV.append((t, 5, msg("/s_new", name, NID[0], 1, group, *a)))   # 1 = add to tail of the group


def write(defs, end):
    EV.append((0.0, 0, msg("/g_new", 1, 0, 0))); EV.append((0.0, 1, msg("/g_new", 2, 3, 1)))  # group 2 after group 1
    for d in defs:
        EV.append((0.0, -1, msg("/d_recv", d.compile())))
    EV.append((end, 9, msg("/c_set", 0, 0)))                         # last event sets the render length
    EV.sort(key=lambda e: (e[0], e[1]))
    open(args.out, "wb").write(b"".join(struct.pack(">i", len(bundle(t, m))) + bundle(t, m) for t, _, m in EV))


def mtof(m):
    return 440.0 * 2 ** ((m - 69) / 12)

# Formant centre frequencies (Hz) F1, F2, F3 per vowel (approximate adult male values).
VOWELS = {"a": (730, 1090, 2440), "e": (530, 1840, 2480), "i": (270, 2290, 3010), "o": (570, 840, 2410), "u": (300, 870, 2240)}


@synthdef()
def talk(freq=110, f1=730, f2=1090, f3=2440, amp=0.6, dur=0.5):
    e = Line.kr(start=0, stop=1, duration=0.01) * Line.kr(start=1, stop=0, duration=dur, done_action=2).sqrt()
    src = Saw.ar(frequency=freq)
    s = (BPF.ar(source=src, frequency=f1, reciprocal_of_q=0.2) + BPF.ar(source=src, frequency=f2, reciprocal_of_q=0.15) * 0.6
         + BPF.ar(source=src, frequency=f3, reciprocal_of_q=0.1) * 0.3) * e * amp * 3
    Out.ar(bus=0, source=[s, s])


@synthdef()
def whistle(note=76, amp=0.25, gate_dur=4.0):
    n = Lag.kr(source=note, lag_time=0.12)                                        # portamento
    vib = SinOsc.kr(frequency=5.5) * 0.25 * Line.kr(start=0, stop=1, duration=0.6)
    f = (n + vib).midi_to_hz()                                                     # supriya name for midicps
    e = Line.kr(start=0, stop=1, duration=0.05) * Line.kr(start=1, stop=0, duration=gate_dur, done_action=2).sqrt()
    s = (SinOsc.ar(frequency=f) + Pulse.ar(frequency=f, width=0.5) * 0.12) * e * amp
    echo = CombL.ar(source=s, maximum_delay_time=1, delay_time=0.375, decay_time=1.5) * 0.3   # dotted-8th echo
    Out.ar(bus=0, source=[s + echo, s * 0.9 + echo])


t = 0.0
for (dur, m, v) in [(0.5, 45, "a"), (0.25, 48, "e"), (0.75, 52, "o"), (0.5, 50, "i"), (0.5, 45, "a"), (0.5, 43, "u"), (1.0, 45, "a")]:
    f1, f2, f3 = VOWELS[v]
    new("talk", t, freq=mtof(m), f1=f1, f2=f2, f3=f3, dur=dur); t += dur
new("whistle", 4.0, note=76)
wid = NID[0]
for tt, m in [(4.75, 74), (5.0, 72), (6.0, 69), (6.5, 72), (7.0, 74)]:
    EV.append((tt, 6, msg("/n_set", wid, "note", float(m))))
write([talk, whistle], 8.6)
