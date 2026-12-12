"""scsynth (supriya) basses: sub sine, rolling saw bass (RLPF with a per-note filter envelope), 808 with a glide
(XLine from the previous pitch), reese (detuned saws). Run: song.py --out score.osc --seed N
"""
import argparse
import struct

from supriya import synthdef
from supriya.ugens import LPF, Line, Out, RLPF, Saw, SinOsc, XLine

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
def sub(freq=55, amp=0.7, dur=2.0):
    e = Line.kr(start=0, stop=1, duration=0.01) * Line.kr(start=1, stop=0, duration=dur, done_action=2).sqrt()
    s = SinOsc.ar(frequency=freq) * e * amp
    Out.ar(bus=0, source=[s, s])


@synthdef()
def roll(freq=55, amp=0.5, dur=0.12):
    e = Line.kr(start=1, stop=0, duration=dur, done_action=2)
    cut = XLine.kr(start=1600, stop=250, duration=0.12)                           # filter envelope = the "pluck"
    s = RLPF.ar(source=Saw.ar(frequency=freq), frequency=cut, reciprocal_of_q=0.3) * e * amp
    Out.ar(bus=0, source=[s, s])


@synthdef()
def b808(freq=55, from_freq=55, amp=0.6, dur=0.75):
    f = XLine.kr(start=from_freq, stop=freq, duration=0.06)                       # glide from the previous note
    e = Line.kr(start=1, stop=0, duration=dur, done_action=2)
    s = (SinOsc.ar(frequency=f) * 2.5).tanh() * e * amp
    Out.ar(bus=0, source=[s, s])


@synthdef()
def reese(freq=55, amp=0.4, dur=2.0):
    e = Line.kr(start=0, stop=1, duration=0.05) * Line.kr(start=1, stop=0, duration=dur, done_action=2).sqrt()
    s = LPF.ar(source=Saw.ar(frequency=freq) + Saw.ar(frequency=freq + 0.35), frequency=650) + SinOsc.ar(frequency=freq) * 0.6
    s = s * e * amp
    Out.ar(bus=0, source=[s, s])


new("sub", 0, freq=mtof(33)); new("sub", 2, freq=mtof(29))
for i, st in enumerate([1, 2, 3, 5, 6, 7, 9, 10, 11, 13, 14, 15]):              # off-beat 16ths, bar 3
    m = 33 if i < 6 else 29
    new("roll", 4 + st * BEAT / 4, freq=mtof(m + (12 if st in (3, 11) else 0)))
prev = 33
for t, m, d in [(6, 33, 0.75), (6.75, 36, 0.5), (7.25, 28, 0.75)]:               # 808 phrase with slides, bar 4
    new("b808", t, freq=mtof(m), from_freq=mtof(prev), dur=d); prev = m
new("reese", 8, freq=mtof(33))
write([sub, roll, b808, reese], 10.2)
