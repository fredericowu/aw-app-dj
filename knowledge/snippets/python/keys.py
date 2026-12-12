"""Python engine keys: electric piano and pads through FluidSynth (GeneralUser GS programs) + Pedalboard FX, plus a
numpy detuned-saw pad and an additive bell/kalimba. Run: song.py --out raw.wav --soundfont SF2 --seed N
GM programs worth knowing (0-based): 4 EP1 (Rhodes-like), 5 EP2 (FM/DX), 11 vibraphone, 108 kalimba, 88-95 pads,
89 warm pad, 46 harp, 0 piano. Drums: is_drum=True, channel 10 kit.
"""
import argparse

import fluidsynth
import numpy as np
import pretty_midi
import soundfile as sf
from pedalboard import Chorus, Compressor, Delay, HighpassFilter, LowpassFilter, Pedalboard, Reverb

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True); ap.add_argument("--soundfont", required=True); ap.add_argument("--seed", type=int, default=1)
a = ap.parse_args()
SR, BEAT = 44100, 0.5
CHORDS = [[57, 60, 64, 67, 71], [53, 57, 60, 64, 67]]     # Am9, Fmaj9 (close voicings, 9th on top)


def fs_render(program, events, seconds):
    """events: (start_s, dur_s, midi, velocity). Renders one GM program with FluidSynth (stereo float)."""
    pm = pretty_midi.PrettyMIDI(); ins = pretty_midi.Instrument(program=program)
    for s, d, m, v in events:
        ins.notes.append(pretty_midi.Note(v, m, s, s + d))
    pm.instruments.append(ins)
    audio = pm.fluidsynth(fs=SR, sf2_path=a.soundfont)               # mono float
    out = np.zeros(int(seconds * SR)); out[:min(len(audio), len(out))] = audio[:len(out)]
    return out


# EP: rhythmic comping, chords on beat 1 and the "and" of 2, velocity 70-90 for a soft Rhodes bark.
ep_ev = [(bar * 2 + off, 0.4 if off else 0.9, m, 85 if off == 0 else 70)
         for bar in range(4) for off in (0, 0.75) for m in CHORDS[bar % 2]]
ep = fs_render(4, ep_ev, 8.5)
ep2 = Pedalboard([Chorus(rate_hz=0.6, depth=0.25, mix=0.4), Compressor(threshold_db=-20, ratio=3),
                  Reverb(room_size=0.35, wet_level=0.2)])(np.stack([ep, ep]).astype(np.float32), SR)

# Detuned saw pad: 3 saws per note at -7/0/+7 cents, low-passed, slow attack.
x = np.arange(int(8.5 * SR)) / SR
pad = np.zeros_like(x)
for bar in range(4):
    seg = (x >= bar * 2) & (x < bar * 2 + 2)
    for m in CHORDS[bar % 2][:4]:
        for c in (-7, 0, 7):
            f = 440 * 2 ** ((m - 12 - 69 + c / 100) / 12)
            pad[seg] += (2 * ((f * x[seg]) % 1) - 1) * 0.04
pad *= np.minimum(1, x / 1.0)                                       # 1 s fade-in
padfx = Pedalboard([LowpassFilter(cutoff_frequency_hz=1500), Chorus(mix=0.5),
                    Reverb(room_size=0.85, wet_level=0.4, width=1.0)])(np.stack([pad, pad]).astype(np.float32), SR)

# Bell / kalimba: additive partials at inharmonic ratios, each decaying faster the higher it is.
bell = np.zeros_like(x)
for i, m in enumerate([76, 81, 84, 79, 76, 72]):
    st = 4 + i * 0.5; xs = x[x >= st] - st; f = 440 * 2 ** ((m - 69) / 12)
    tone = sum(amp * np.sin(2 * np.pi * f * r * xs) * np.exp(-xs / (0.8 / r)) for r, amp in ((1, 1), (2.76, .4), (5.4, .2), (8.9, .1)))
    bell[x >= st] += tone * 0.15
bellfx = Pedalboard([Delay(delay_seconds=0.375, feedback=0.3, mix=0.25), Reverb(room_size=0.5, wet_level=0.25)])(
    np.stack([bell, bell]).astype(np.float32), SR)
kal = fs_render(108, [(4 + i * 0.5, 0.4, m - 12, 90) for i, m in enumerate([76, 81, 84, 79])], 8.5)

mix = ep2 * 0.8 + padfx * 0.7 + bellfx + np.stack([kal, kal]) * 0.5
mix = Pedalboard([HighpassFilter(cutoff_frequency_hz=40)])(mix.astype(np.float32), SR)
mix /= np.max(np.abs(mix)) / 0.8
sf.write(a.out, mix.T, SR, subtype="FLOAT")
