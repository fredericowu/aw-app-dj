"""scsynth (supriya) textures: vinyl crackle (Dust2) + hiss, tape wow/flutter (DelayC modulated by two sines),
bit-crush (Round = fewer bits) + sample-rate reduction (Latch on an Impulse), rain (BrownNoise bed + Dust droplets).
Run: song.py --out score.osc --seed N
"""
import argparse
import struct

from supriya import synthdef
from supriya.ugens import BrownNoise, DelayC, Dust, Dust2, FreeVerb, HPF, Impulse, LPF, Latch, Line, Out, SinOsc, WhiteNoise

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


def chord():
    return sum(SinOsc.ar(frequency=mtof(m)) * 0.1 for m in (57, 60, 64, 67))


def gate(dur):
    return Line.kr(start=0, stop=1, duration=0.2) * Line.kr(start=1, stop=0, duration=dur, done_action=2).sqrt()


@synthdef()
def vinyl(dur=3.0):
    wow = DelayC.ar(source=chord(), maximum_delay_time=0.02,
                    delay_time=0.005 + SinOsc.kr(frequency=0.5) * 0.0025 + SinOsc.kr(frequency=7) * 0.00025)
    clicks = HPF.ar(source=Dust2.ar(density=9) * 0.4, frequency=1200)
    hiss = HPF.ar(source=WhiteNoise.ar() * 0.006, frequency=4000)
    s = (wow + clicks + hiss) * gate(dur)
    Out.ar(bus=0, source=[s, s])


@synthdef()
def crushed(dur=3.0, bits=6, hold_hz=8000):
    s = chord().round(2 ** (1 - bits))                                            # quantise to `bits` bits
    s = Latch.ar(source=s, trigger=Impulse.ar(frequency=hold_hz)) * gate(dur) * 0.8  # sample-rate reduction
    Out.ar(bus=0, source=[s, s])


@synthdef()
def rain(dur=3.0):
    bed = LPF.ar(source=BrownNoise.ar(), frequency=900) * 0.4
    drops = HPF.ar(source=Dust.ar(density=35) * 0.5, frequency=2500)
    s = (bed + drops) * gate(dur)
    Out.ar(bus=0, source=[FreeVerb.ar(source=s, mix=0.35, room_size=0.7), FreeVerb.ar(source=s * 0.9, mix=0.35, room_size=0.75)])


new("vinyl", 0); new("crushed", 3); new("rain", 6)
write([vinyl, crushed, rain], 9.0)
