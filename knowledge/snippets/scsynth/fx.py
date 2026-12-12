"""scsynth (supriya) FX: real sidechain (Compander keyed by the kick on its own bus), noise riser, impact,
room vs plate-ish reverb sends (FreeVerb room size), tempo-synced delay (CombL). Run: song.py --out score.osc --seed N
"""
import argparse
import struct

from supriya import synthdef
from supriya.ugens import BPF, CombL, Compander, FreeVerb, In, LPF, Line, Out, Saw, SinOsc, WhiteNoise, XLine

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

KEY, PADBUS, REV, DEL = 20, 22, 24, 26           # private audio buses (above the 2 hardware outputs)


@synthdef()
def kick(amp=0.8):
    e = Line.kr(start=1, stop=0, duration=0.4, done_action=2)
    s = SinOsc.ar(frequency=XLine.kr(start=150, stop=45, duration=0.06)) * e * e * amp
    Out.ar(bus=0, source=[s, s]); Out.ar(bus=KEY, source=s)                     # also feeds the sidechain key


@synthdef()
def pad(dur=4.0):
    e = Line.kr(start=1, stop=0, duration=dur, done_action=2).sqrt()
    s = LPF.ar(source=sum(Saw.ar(frequency=mtof(m)) for m in (45, 52, 57)), frequency=1600) * 0.12 * e
    Out.ar(bus=PADBUS, source=[s, s])


@synthdef()
def duck():
    # Compander keyed by the kick: above the threshold the pad is pushed down hard (slope_above 0.1), 180 ms release.
    s = In.ar(bus=PADBUS, channel_count=2); key = In.ar(bus=KEY, channel_count=1)
    out = [Compander.ar(source=c, control=key, threshold=0.05, slope_below=1, slope_above=0.1,
                        clamp_time=0.002, relax_time=0.18) for c in s]
    Out.ar(bus=0, source=out)


@synthdef()
def riser(dur=2.0):
    up = Line.kr(start=0, stop=1, duration=dur, done_action=2)
    s = BPF.ar(source=WhiteNoise.ar(), frequency=XLine.kr(start=300, stop=9000, duration=dur), reciprocal_of_q=0.8) * up * up
    Out.ar(bus=0, source=[s, s]); Out.ar(bus=REV, source=[s * 0.3, s * 0.3])


@synthdef()
def impact(amp=0.8):
    e = Line.kr(start=1, stop=0, duration=2.0, done_action=2)
    s = SinOsc.ar(frequency=XLine.kr(start=120, stop=35, duration=0.4)) * e * e
    s = (s + LPF.ar(source=WhiteNoise.ar(), frequency=4000) * Line.kr(start=0.6, stop=0, duration=0.05)) * amp
    Out.ar(bus=0, source=[s, s]); Out.ar(bus=REV, source=[s * 0.5, s * 0.5])


@synthdef()
def stab(rev=0.1):
    e = Line.kr(start=1, stop=0, duration=0.2, done_action=2)
    s = LPF.ar(source=Saw.ar(frequency=mtof(69)), frequency=2500) * e * e * 0.3
    Out.ar(bus=0, source=[s, s]); Out.ar(bus=DEL, source=[s, s]); Out.ar(bus=REV, source=[s * rev, s * rev])


@synthdef()
def delay():
    s = In.ar(bus=DEL, channel_count=2)
    Out.ar(bus=0, source=[CombL.ar(source=s[0], maximum_delay_time=1, delay_time=0.375, decay_time=2) * 0.4,
                          CombL.ar(source=s[1], maximum_delay_time=1, delay_time=0.5625, decay_time=2) * 0.4])


@synthdef()
def reverb(room=0.9):                                                            # 0.3 = small room, 0.9 = long plate-ish
    s = In.ar(bus=REV, channel_count=2)
    Out.ar(bus=0, source=[FreeVerb.ar(source=s[0], mix=1, room_size=room, damping=0.3),
                          FreeVerb.ar(source=s[1], mix=1, room_size=room, damping=0.35)])


new("duck", 0, group=2); new("delay", 0, group=2); new("reverb", 0, group=2, room=0.9)
new("pad", 0)
for i in range(8):
    new("kick", i * BEAT)
new("riser", 4); new("stab", 6); new("impact", 6.5)
write([kick, pad, duck, riser, impact, stab, delay, reverb], 9.0)
