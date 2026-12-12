"""scsynth (supriya) keys: FM electric piano, detuned saw pad, Karplus-Strong pluck (Pluck ugen), FM bell/kalimba,
through a shared reverb bus. Run: song.py --out score.osc --seed N
"""
import argparse
import struct

from supriya import synthdef
from supriya.ugens import FreeVerb, In, LFNoise2, LPF, Line, Out, Pan2, Pluck, Saw, SinOsc, WhiteNoise, XLine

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

REV = 16


@synthdef()
def ep(freq=220, amp=0.15, dur=1.8, pan=0.0):
    idx = XLine.kr(start=2.5, stop=0.4, duration=0.4)                             # FM index decay = the bark
    mod = SinOsc.ar(frequency=freq) * freq * idx
    e = Line.kr(start=1, stop=0, duration=dur, done_action=2)
    tine = SinOsc.ar(frequency=freq * 14) * Line.kr(start=0.2, stop=0, duration=0.05)
    trem = 1 - 0.15 * (SinOsc.kr(frequency=4.5) + 1) / 2
    l, r = Pan2.ar(source=(SinOsc.ar(frequency=freq + mod) + tine) * e * amp * trem, position=pan)
    Out.ar(bus=0, source=[l, r]); Out.ar(bus=REV, source=[l * 0.2, r * 0.2])


@synthdef()
def pad(freq=110, amp=0.08, dur=3.5):
    e = Line.kr(start=0, stop=1, duration=0.8).sqrt() * Line.kr(start=1, stop=0, duration=dur, done_action=2).sqrt()
    cut = 1400 + LFNoise2.kr(frequency=0.3) * 300
    l = LPF.ar(source=Saw.ar(frequency=freq * 0.9954) + Saw.ar(frequency=freq) * 0.5, frequency=cut) * e * amp
    r = LPF.ar(source=Saw.ar(frequency=freq * 1.0046) + Saw.ar(frequency=freq) * 0.5, frequency=cut) * e * amp
    Out.ar(bus=0, source=[l, r]); Out.ar(bus=REV, source=[l * 0.5, r * 0.5])


@synthdef()
def pluck(freq=440, amp=0.3, pan=0.0):
    e = Line.kr(start=1, stop=0, duration=1.2, done_action=2)
    s = Pluck.ar(source=WhiteNoise.ar(), trigger=1, maximum_delay_time=0.05, delay_time=1 / freq, decay_time=1.0, coefficient=0.3)
    l, r = Pan2.ar(source=s * e * amp, position=pan)
    Out.ar(bus=0, source=[l, r]); Out.ar(bus=REV, source=[l * 0.3, r * 0.3])


@synthdef()
def bell(freq=880, amp=0.15, pan=0.0):
    e = Line.kr(start=1, stop=0, duration=1.5, done_action=2)
    mod = SinOsc.ar(frequency=freq * 3.5) * freq * 3.5 * XLine.kr(start=3, stop=0.01, duration=1.5)   # inharmonic FM
    l, r = Pan2.ar(source=SinOsc.ar(frequency=freq + mod) * e * e * amp, position=pan)
    Out.ar(bus=0, source=[l, r]); Out.ar(bus=REV, source=[l * 0.35, r * 0.35])


@synthdef()
def reverb():
    s = In.ar(bus=REV, channel_count=2)
    Out.ar(bus=0, source=[FreeVerb.ar(source=s[0], mix=1, room_size=0.85, damping=0.4),
                          FreeVerb.ar(source=s[1], mix=1, room_size=0.88, damping=0.45)])


new("reverb", 0, group=2)
for bar, chord in enumerate([[57, 60, 64, 67, 71], [53, 57, 60, 64, 67]]):      # Am9, Fmaj9
    for i, m in enumerate(chord):
        new("ep", bar * 2, freq=mtof(m), pan=-0.3 + 0.15 * i)
for m in (45, 52, 55, 60):
    new("pad", 4, freq=mtof(m))
for i, m in enumerate([69, 72, 76, 72]):
    new("pluck", 4 + i * 0.25, freq=mtof(m), pan=0.4 * (-1) ** i)
for i, m in enumerate([81, 84, 88]):
    new("bell", 6 + i * 0.5, freq=mtof(m))
write([ep, pad, pluck, bell, reverb], 9.0)
