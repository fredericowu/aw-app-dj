"""Copper Wire: offline scsynth (NRT) score, SynthDefs built with supriya.

96 BPM, A minor, 24 bars (60 s) plus a short tail. Original composition.
Progression Am | C | G | Dm. Hook: a sliding sub-bass riff (the bass line IS
the tune), doubled by a detuned saw two octaves up in the drop.

    python -I song.py --out score.osc --seed N   ->  scsynth -N score.osc _ out.wav 44100 WAV float
No sclang, no Qt: the score is a binary OSC file written here.
"""
import argparse
import random
import struct

from supriya import synthdef
from supriya.ugens import (BPF, CombL, FreeVerb, HPF, In, LFNoise2, LFTri, Limiter, Line, LPF, Out, Pan2,
                           Pulse, ReplaceOut, RLPF, Saw, SinOsc, WhiteNoise, XLine)

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True)
ap.add_argument("--seed", type=int, default=1)
args = ap.parse_args()
rnd = random.Random(args.seed)

BPM = 96.0
BEAT = 60.0 / BPM
STEP = BEAT / 4
BAR = BEAT * 4
SWING = 0.2
NBARS = 24
TOTAL = NBARS * BAR + 1.6      # 60 s of music plus the fade/reverb tail
REVBUS, ECHOBUS = 16, 18


def env(attack, dur):
    a = Line.kr(start=0, stop=1, duration=attack)
    r = Line.kr(start=1, stop=0, duration=dur, done_action=2)
    return a * r * r


@synthdef()
def kick(amp=0.9):
    f = XLine.kr(start=190.0, stop=46.0, duration=0.1)
    click = Line.kr(start=1, stop=0, duration=0.006)
    e = Line.kr(start=1, stop=0, duration=0.42, done_action=2)
    sig = LPF.ar(source=SinOsc.ar(frequency=f) * e * e + WhiteNoise.ar() * click * 0.2, frequency=5500) * amp
    Out.ar(bus=0, source=[sig, sig])


@synthdef()
def snare(amp=0.6, pan=0.0, rev=0.25):
    e = Line.kr(start=1, stop=0, duration=0.2, done_action=2)
    body = SinOsc.ar(frequency=XLine.kr(start=320, stop=170, duration=0.06)) * Line.kr(start=1, stop=0, duration=0.09)
    noise = HPF.ar(source=WhiteNoise.ar(), frequency=1700) * e * e
    l, r = Pan2.ar(source=(body * 0.45 + noise * 0.8) * amp, position=pan)
    Out.ar(bus=0, source=[l, r])
    Out.ar(bus=REVBUS, source=[l * rev, r * rev])


@synthdef()
def hat(amp=0.2, pan=0.0, dur=0.04):
    e = Line.kr(start=1, stop=0, duration=dur, done_action=2)
    l, r = Pan2.ar(source=HPF.ar(source=WhiteNoise.ar(), frequency=7800) * e * e * amp, position=pan)
    Out.ar(bus=0, source=[l, r])


@synthdef()
def hook_bass(freq=55.0, amp=0.5, dur=0.3, glide_from=55.0, cutoff=900.0):
    # the riff voice: sub sine plus a filtered saw, with a short pitch slide into each note
    f = XLine.kr(start=glide_from, stop=freq, duration=0.05)
    e = env(0.004, dur)
    saw = RLPF.ar(source=Saw.ar(frequency=f), frequency=cutoff * (0.35 + e), reciprocal_of_q=0.45)
    sig = (SinOsc.ar(frequency=f) * 0.75 + saw * 0.4) * e * amp
    Out.ar(bus=0, source=[sig, sig])


@synthdef()
def hook_lead(freq=440.0, amp=0.15, dur=0.3, pan=0.0):
    e = env(0.008, dur)
    s = Saw.ar(frequency=freq * 0.996) + Saw.ar(frequency=freq * 1.005) + Pulse.ar(frequency=freq, width=0.35) * 0.6
    s = LPF.ar(source=s, frequency=XLine.kr(start=4200, stop=1600, duration=dur))
    l, r = Pan2.ar(source=s * e * amp, position=pan)
    Out.ar(bus=0, source=[l, r])
    Out.ar(bus=ECHOBUS, source=[l * 0.6, r * 0.6])
    Out.ar(bus=REVBUS, source=[l * 0.25, r * 0.25])


@synthdef()
def pad(freq=220.0, amp=0.1, dur=2.5, cutoff=1300.0, pan=0.0):
    e = env(min(dur * 0.35, 0.9), dur)
    s = Saw.ar(frequency=freq * 0.997) + Saw.ar(frequency=freq * 1.004) + LFTri.ar(frequency=freq) * 0.8
    s = LPF.ar(source=s, frequency=cutoff + LFNoise2.kr(frequency=0.25) * 300)
    l, r = Pan2.ar(source=s * e * amp, position=pan)
    Out.ar(bus=0, source=[l, r])
    Out.ar(bus=REVBUS, source=[l * 0.45, r * 0.45])


@synthdef()
def pluck(freq=440.0, amp=0.12, pan=0.0):
    e = Line.kr(start=1, stop=0, duration=0.3, done_action=2)
    s = Saw.ar(frequency=freq) + Pulse.ar(frequency=freq * 1.004, width=0.4)
    s = RLPF.ar(source=s, frequency=XLine.kr(start=4800, stop=800, duration=0.26), reciprocal_of_q=0.45)
    l, r = Pan2.ar(source=s * e * e * amp, position=pan)
    Out.ar(bus=0, source=[l, r])
    Out.ar(bus=ECHOBUS, source=[l * 0.5, r * 0.5])
    Out.ar(bus=REVBUS, source=[l * 0.3, r * 0.3])


@synthdef()
def riser(amp=0.32, dur=5.0):
    up = Line.kr(start=0, stop=1, duration=dur, done_action=2)
    sig = BPF.ar(source=WhiteNoise.ar(), frequency=XLine.kr(start=300, stop=9500, duration=dur), reciprocal_of_q=0.8) * up * up * amp * 2
    Out.ar(bus=0, source=[sig, sig])
    Out.ar(bus=REVBUS, source=[sig * 0.3, sig * 0.3])


@synthdef()
def echo():
    # dotted-eighth feedback comb on the echo bus
    s = In.ar(bus=ECHOBUS, channel_count=2)
    Out.ar(bus=0, source=[CombL.ar(source=s[0], maximum_delay_time=1.0, delay_time=BEAT * 0.75, decay_time=2.2) * 0.5,
                          CombL.ar(source=s[1], maximum_delay_time=1.0, delay_time=BEAT * 0.75 * 1.02, decay_time=2.2) * 0.5])


@synthdef()
def reverb():
    s = In.ar(bus=REVBUS, channel_count=2)
    Out.ar(bus=0, source=[FreeVerb.ar(source=s[0], mix=1.0, room_size=0.86, damping=0.45),
                          FreeVerb.ar(source=s[1], mix=1.0, room_size=0.9, damping=0.5)])


@synthdef()
def master(amp=1.5):
    # hot into a limiter: dynamics are fixed here, the render contract only applies gain afterwards
    s = HPF.ar(source=In.ar(bus=0, channel_count=2), frequency=25) * amp
    ReplaceOut.ar(bus=0, source=Limiter.ar(source=s, level=0.9, duration=0.01))


DEFS = [kick, snare, hat, hook_bass, hook_lead, pad, pluck, riser, echo, reverb, master]


def osc_string(s):
    b = s.encode() + b"\x00"
    return b + b"\x00" * (-len(b) % 4)


def osc_message(address, *a):
    tags, payload = ",", b""
    for v in a:
        if isinstance(v, bytes):
            tags += "b"; payload += struct.pack(">i", len(v)) + v + b"\x00" * (-len(v) % 4)
        elif isinstance(v, float):
            tags += "f"; payload += struct.pack(">f", v)
        elif isinstance(v, int):
            tags += "i"; payload += struct.pack(">i", v)
        else:
            tags += "s"; payload += osc_string(str(v))
    return osc_string(address) + osc_string(tags) + payload


def bundle(t, msg):
    sec = int(t); frac = int((t - sec) * 2 ** 32)
    if t == 0:
        frac = 1
    return b"#bundle\x00" + struct.pack(">II", sec, frac) + struct.pack(">i", len(msg)) + msg


def mtof(n):
    return 440.0 * 2 ** ((n - 69) / 12)


# Am | C | G | Dm : root (bass register), chord tones for the pad and arp
ROOTS = [33, 36, 31, 38]
CHORDS = [[57, 60, 64, 67], [55, 60, 64, 67], [55, 59, 62, 69], [57, 62, 65, 69]]
# The hook riff, 16 steps per bar, semitones above the bar's root (None = rest).
RIFF = [0, None, 0, 3, None, 7, 5, None, 3, None, 0, None, 10, None, 7, None]
RIFF_LEN = [2, 0, 1, 2, 0, 1, 2, 0, 2, 0, 2, 0, 1, 0, 3, 0]

# 24 bars: intro 4 | groove 4 | hook 4 | build 2 | drop 6 | outro 4
SECTIONS = [("intro", 4), ("groove", 4), ("hook", 4), ("build", 2), ("drop", 6), ("outro", 4)]

ev = []   # (time, order, bytes)
nid = [1000]


def new(name, t, **kw):
    nid[0] += 1
    a = []
    for k, v in kw.items():
        a += [k, float(v)]
    ev.append((t, 5, osc_message("/s_new", name, nid[0], 0, 2, *a)))


ev.append((0.0, 0, osc_message("/g_new", 1, 0, 0)))
ev.append((0.0, 0, osc_message("/g_new", 2, 0, 1)))
for d in DEFS:
    ev.append((0.0, -1, osc_message("/d_recv", d.compile())))
ev.append((0.0, 6, osc_message("/s_new", "echo", 898, 3, 2)))
ev.append((0.0, 7, osc_message("/s_new", "reverb", 899, 3, 898)))
ev.append((0.0, 8, osc_message("/s_new", "master", 901, 1, 1)))


def st(t0, s):
    return t0 + s * STEP + (SWING * STEP if s % 2 else 0.0)


bar = 0
for name, nbars in SECTIONS:
    for b in range(nbars):
        t0 = bar * BAR
        root, chord = ROOTS[bar % 4], CHORDS[bar % 4]
        last = b == nbars - 1
        groove = name in ("groove", "hook", "drop")
        # pad: every bar except the last bar of the build (air before the drop)
        if not (name == "build" and last):
            for k, n in enumerate(chord):
                new("pad", t0, freq=mtof(n), dur=BAR * 1.03, amp=0.22, cutoff=1000 + 900 * (b / nbars if name in ("build", "intro") else 0.6),
                    pan=(-0.55, -0.2, 0.2, 0.55)[k])
        # drums: breakbeat-ish, kick 0 / 7 / 10, snare 4 / 12 with a ghost on 9
        for s in range(16):
            t = st(t0, s)
            if groove or (name == "intro" and b >= 2) or (name == "outro" and b < 2):
                if s in (0, 10) or (s == 7 and b % 2 == 0) or (s == 14 and name == "drop" and b % 2 == 1):
                    new("kick", t, amp=0.95 if s == 0 else 0.78)
                if s in (4, 12):
                    new("snare", t, amp=0.62)
                if s == 9 and name != "groove" and rnd.random() < 0.8:
                    new("snare", t, amp=0.2, rev=0.1)
                if s % 2 == 0 or (name == "drop" and rnd.random() < 0.55):
                    a = (0.4 if s % 4 == 0 else 0.26) * rnd.uniform(0.85, 1.1)
                    if s == 14 and b % 2 == 1:
                        new("hat", t, amp=0.24, dur=0.2, pan=0.3)
                    else:
                        new("hat", t, amp=a, dur=0.04, pan=0.25 if s % 4 else -0.25)
        if name == "build":
            for s in range(0, 16, 2 if b == 0 else 1):
                new("snare", st(t0, s), amp=0.2 + 0.6 * ((b * 16 + s) / 32), rev=0.3)
            if b == 0:
                new("riser", t0, dur=2 * BAR)
        # the hook riff on the bass voice (groove from bar 8 of the piece on)
        if name in ("hook", "drop") or (name == "groove" and b >= 2):
            prev = root
            for s in range(16):
                if RIFF[s] is None:
                    continue
                n = root + RIFF[s] + (12 if (name == "drop" and s in (12, 14)) else 0)
                new("hook_bass", st(t0, s), freq=mtof(n), glide_from=mtof(prev), amp=0.34,
                    dur=max(1, RIFF_LEN[s]) * STEP * 1.8, cutoff=800 + (500 if name == "drop" else 0))
                prev = n
        elif name == "outro" and b < 2:
            new("hook_bass", t0, freq=mtof(root), glide_from=mtof(root), amp=0.32, dur=BAR * 0.8)
        # detuned-saw double two octaves up, in the drop
        if name == "drop":
            for s in range(16):
                if RIFF[s] is not None:
                    new("hook_lead", st(t0, s), freq=mtof(root + RIFF[s] + 24), dur=max(1, RIFF_LEN[s]) * STEP * 1.5,
                        amp=0.2, pan=-0.2 if s % 4 else 0.2)
        # arp pluck: eighths, from the hook section on
        if name in ("hook", "drop", "outro") or (name == "intro" and b >= 1):
            seq = [chord[0] + 12, chord[2] + 12, chord[3] + 12, chord[1] + 12]
            for i, s in enumerate(range(0, 16, 2)):
                new("pluck", st(t0, s), freq=mtof(seq[i % 4]), amp=0.2 if name != "intro" else 0.24,
                    pan=-0.5 + 0.25 * (i % 5))
        bar += 1

# fade-out over the last 1.4 s: stepped master gain, 20 ms apart
FADE_START, FADE_STEPS = TOTAL - 1.4, 70
for i in range(FADE_STEPS):
    ev.append((FADE_START + i * 0.02, 8, osc_message("/n_set", 901, "amp", 1.5 * (1 - (i + 1) / FADE_STEPS))))
ev.append((TOTAL, 9, osc_message("/c_set", 0, 0)))
ev.sort(key=lambda e: (e[0], e[1]))
score = b"".join(struct.pack(">i", len(bundle(t, m))) + bundle(t, m) for t, _, m in ev)
open(args.out, "wb").write(score)
print(f"wrote {args.out} events={len(ev)} bars={bar}")
