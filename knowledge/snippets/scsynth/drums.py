"""scsynth (supriya) drum kit: kick (sine sweep + click), 808, clap, snare, closed/open hat, shaker, rim, conga.
Run: song.py --out score.osc --seed N ; the render runs scsynth -N score.osc _ out.wav 44100 WAV float.
"""
import argparse
import struct

from supriya import synthdef
from supriya.ugens import BPF, HPF, LPF, Line, Out, Pan2, SinOsc, WhiteNoise, XLine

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


@synthdef()
def kick(amp=0.9):
    f = XLine.kr(start=160, stop=46, duration=0.08)                           # pitch sweep
    e = Line.kr(start=1, stop=0, duration=0.45, done_action=2)
    click = WhiteNoise.ar() * Line.kr(start=1, stop=0, duration=0.005) * 0.3
    s = (SinOsc.ar(frequency=f) * e * e + HPF.ar(source=click, frequency=3000)) * amp
    Out.ar(bus=0, source=[s, s])


@synthdef()
def k808(freq=55, amp=0.7, dur=1.4):
    f = XLine.kr(start=freq * 1.6, stop=freq, duration=0.03)
    e = Line.kr(start=1, stop=0, duration=dur, done_action=2)
    s = (SinOsc.ar(frequency=f) * e * 2.2).tanh() * amp                         # saturation
    Out.ar(bus=0, source=[s, s])


@synthdef()
def clap(amp=0.6, pan=0.0):
    # three bursts 11 ms apart: sum of delayed short envelopes approximated with a fast-retriggered line
    e = Line.kr(start=1, stop=0, duration=0.2, done_action=2)
    burst = (SinOsc.kr(frequency=90) > 0) * Line.kr(start=1, stop=0, duration=0.035)
    s = BPF.ar(source=WhiteNoise.ar(), frequency=1300, reciprocal_of_q=0.8) * (burst + e * e * 0.5) * amp * 2
    l, r = Pan2.ar(source=s, position=pan)
    Out.ar(bus=0, source=[l, r])


@synthdef()
def snare(amp=0.6, pan=0.0):
    body = SinOsc.ar(frequency=XLine.kr(start=300, stop=170, duration=0.05)) * Line.kr(start=0.6, stop=0, duration=0.08)
    e = Line.kr(start=1, stop=0, duration=0.22, done_action=2)
    s = (body + HPF.ar(source=WhiteNoise.ar(), frequency=1800) * e * e * 0.8) * amp
    l, r = Pan2.ar(source=s, position=pan)
    Out.ar(bus=0, source=[l, r])


@synthdef()
def hat(amp=0.2, pan=0.3, dur=0.05):                                          # dur 0.05 closed, 0.35 open
    e = Line.kr(start=1, stop=0, duration=dur, done_action=2)
    l, r = Pan2.ar(source=HPF.ar(source=WhiteNoise.ar(), frequency=7800) * e * e * amp, position=pan)
    Out.ar(bus=0, source=[l, r])


@synthdef()
def shaker(amp=0.1, pan=-0.4):
    e = Line.kr(start=0, stop=1, duration=0.03) * Line.kr(start=1, stop=0, duration=0.08, done_action=2)
    l, r = Pan2.ar(source=BPF.ar(source=WhiteNoise.ar(), frequency=6000, reciprocal_of_q=0.6) * e * amp, position=pan)
    Out.ar(bus=0, source=[l, r])


@synthdef()
def rim(amp=0.2, pan=0.5):
    e = Line.kr(start=1, stop=0, duration=0.04, done_action=2)
    s = (SinOsc.ar(frequency=1700) + SinOsc.ar(frequency=820) * 0.5) * e * e * amp
    l, r = Pan2.ar(source=s, position=pan)
    Out.ar(bus=0, source=[l, r])


@synthdef()
def conga(freq=220, amp=0.4, pan=-0.3):
    e = Line.kr(start=1, stop=0, duration=0.3, done_action=2)
    s = SinOsc.ar(frequency=XLine.kr(start=freq * 1.15, stop=freq, duration=0.01)) * e * e * amp
    l, r = Pan2.ar(source=LPF.ar(source=s, frequency=3000), position=pan)
    Out.ar(bus=0, source=[l, r])


STEP, SW = BEAT / 4, 0.12 * BEAT / 4


def at(bar, step):
    return bar * 4 * BEAT + step * STEP + (SW if step % 2 else 0)


for bar in range(4):
    for st in range(16):
        if st % 4 == 0:
            new("kick", at(bar, st), amp=0.9 if st == 0 else 0.8)
        new("hat", at(bar, st), amp=0.22 if st % 2 == 0 else 0.1, dur=0.3 if st % 4 == 2 else 0.05)
        if bar and st in (4, 12):
            new("snare" if bar == 2 else "clap", at(bar, st))
        if bar and st % 2:
            new("shaker", at(bar, st))
        if bar == 3 and st in (3, 6, 13):
            new("rim", at(bar, st))
        if bar == 3 and st in (2, 7, 10):
            new("conga", at(bar, st), freq=196 if st == 7 else 262)
new("k808", at(2, 0), freq=55); new("k808", at(2, 7), freq=62, dur=1.0)
write([kick, k808, clap, snare, hat, shaker, rim, conga], 8.6)
