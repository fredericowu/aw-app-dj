# Python cookbook

Engine: `song.py --out raw.wav --soundfont <sf2> --seed N`, run with `python -I` inside the sandbox. Available:
numpy, scipy, soundfile, pretty_midi, pyfluidsynth (GeneralUser GS soundfont), pedalboard. Write a float WAV; the
render contract normalises loudness and checks it. Every recipe below comes from a program rendered through the
real engine. Load one with `get_music_reference("snippets/python/<topic>.py")`.

## Engine contract
- Parse `--out`, `--soundfont`, `--seed` with argparse; seed numpy (`np.random.default_rng(seed)`) so renders repeat.
- Build stereo as a `(samples, 2)` float array at 44100 Hz and `sf.write(out, x, 44100, subtype="FLOAT")`.
- Normalise to about 0.8 peak before writing: `x /= np.max(np.abs(x)) / 0.8`.
- GM programs (0-based) in GeneralUser GS: 0 piano, 4 EP1 (Rhodes-like), 5 EP2, 11 vibraphone, 33 finger bass,
  38 synth bass, 46 harp, 81 saw lead, 89 warm pad, 108 kalimba. Drums: `pretty_midi.Instrument(0, is_drum=True)`.

## drums
- Kick: `f = f1 + (f0 - f1) * np.exp(-t / 0.035)`, `sin(2*pi*cumsum(f)/SR) * exp(-t/0.16)` plus a 3 ms noise click,
  then `np.tanh(1.5 * x)`.
- 808: same sweep from 1.6x the root with a 0.5 s decay through `tanh(2 * x)`.
- Clap: band-passed noise (FFT mask 900-2500 Hz) with three 8 ms bursts 11 ms apart then a 70 ms tail.
- Snare: 180 Hz pitched body + band-passed noise 1.8-9 kHz. Hats: noise 7-16 kHz, decay 12 ms closed / 120 ms open.
- Shaker: noise 4-9 kHz under a `sin^2` window. Rim: 1700 + 820 Hz sines, 6 ms decay. Conga: tuned sine with a
  15 percent upward start.
- Grid: a dict of 16-character rows (`X x g o .`) mapped to velocities, odd steps delayed by `SWING * STEP`, plus
  +/- 2 ms random timing.
- Tested program: snippets/python/drums.py

## bass
- Build per-sample frequency arrays: each note sets a target, an exponential glide from the previous note gives
  portamento (`f = tgt + (start - tgt) * exp(-t / glide)`).
- Sub: sine. Rolling: naive saw on off-beat 16ths through `LadderFilter(mode=LPF24, cutoff_hz=420, resonance=.45)`.
- 808: sine with a 60 ms glide into `Distortion(drive_db=10)`.
- Tested program: snippets/python/bass.py

## keys
- EP: FluidSynth program 4 rendered with `pretty_midi ... .fluidsynth(fs=44100, sf2_path=soundfont)`, then
  `Chorus(rate_hz=.6, depth=.25, mix=.4)`, `Compressor(-20 dB, 3:1)`, a short `Reverb`.
- Detuned saw pad: three saws per note at -7/0/+7 cents, 1 s fade-in, `LowpassFilter(1500)`, `Chorus`, big `Reverb`.
- Bell: additive partials at ratios 1, 2.76, 5.4, 8.9, higher ones decaying faster. Kalimba: FluidSynth program 108.
- Tested program: snippets/python/keys.py

## leads
- Talk-box: saw through three `scipy.signal.butter` band-passes at the vowel's formants (a: 730/1090/2440 Hz,
  e: 530/1840/2480, i: 270/2290/3010, o: 570/840/2410, u: 300/870/2240, approximate), one vowel per note.
- Portamento whistle: sine + 15 percent square, 120 ms glide, 5.5 Hz vibrato fading in, dotted-8th `Delay`.
- Tested program: snippets/python/leads.py

## textures
- Tape wow/flutter: read through a delay modulated by 0.5 Hz (2.5 ms) and 7 Hz (0.25 ms) sines.
- Crackle: about 8 random 200-sample noise clicks per second, high-passed at 1 kHz, over a -48 dB hiss.
- Bit-crush: `Bitcrush(bit_depth=6)` after a sample-hold (`np.repeat(x[::4], 4)`).
- Rain: integrated white noise (brown) high-passed by subtracting a moving average, plus random droplets, reverb.
- Tested program: snippets/python/textures.py

## fx
- Sidechain: a gain curve that drops by `depth` at each kick time and recovers over `release` seconds.
- Riser: white noise through a band-pass sweeping 300 Hz to 8 kHz in 2048-sample blocks, squared volume ramp.
- Impact: sine 120 to 35 Hz with a noise crack, sent to a long plate-like `Reverb(room_size=.9, damping=.2)`.
- Room vs plate: `Reverb(room_size=.3, damping=.6)` vs `Reverb(room_size=.9, damping=.2, width=1)` as wet-only sends.
- Delay: `Delay(delay_seconds=0.75 * 60 / BPM, feedback=.4, mix=1)` as a send.
- Tested program: snippets/python/fx.py

## mix
- Sum stems in float, keep the sub mono (same signal both channels below about 120 Hz), high-pass non-bass stems.
- `Limiter(threshold_db=-3)` at most on the master; the contract normalises to -16 LUFS, peak <= -1 dBFS.
- A three-minute Python render costs about 1.7x real time: keep per-sample Python loops out of long songs; use numpy.

## Gotchas
- Humanised timing can go negative on step 0: clamp indices with `max(0, ...)`.
- Buffers: size the output for the last event plus its tail, or the silence check fails on trailing seconds.

## synths
Use `get_music_reference("cookbook/python", section="synths")`. Inside `song.py`, the installed helper `dj_synth.instrument`
calls `pedalboard.load_plugin` on a local VST3. One instance is one sound; load a second instance for a second voice.
Every load prints its name to stderr (`dj_synth: Dexed: program 5 Lavitar`). No display, account or network is needed.

```python
from dj_synth import instrument

sr = 44100
bass = instrument("Surge XT", recipe="bass")              # parameter recipe, see below
keys = instrument("Dexed", program=5)                     # Dexed voice 0-31
lead = instrument("Surge XT", "Leads/Sine Lead")          # factory patch
# MIDI bytes and absolute seconds, in time order. Include note-offs and room for tails.
events = [(bytes([144, 40, 95]), 0.0), (bytes([128, 40, 0]), 0.45)]
stem = bass(events, duration=2.0, sample_rate=sr).T
stem += 0.35 * keys(events, duration=2.0, sample_rate=sr).T
```

**Sampled real instruments.** `instrument("Grand Piano")` (or any of the 25 names below) returns a callable with the
same shape as a plugin: `stem = piano(events, duration=8.0, sample_rate=44100)` gives float32 (2, n). It is FluidSynth
rendering real recorded samples (FreePats banks plus MuseScore General), not a VST. Names: Grand Piano, Upright Piano, Nylon Guitar, Steel Guitar, Electric Guitar Clean, Electric Guitar Jazz, Electric Bass, Tenor Sax, Clarinet, Drum Kit, Violin, Viola, Cello, Contrabass, Strings, Pizzicato Strings, Trumpet, Trombone, French Horn, Brass Section, Alto Sax, Flute, Oboe, Bassoon, Upright Bass.
Each name takes no `preset`/`program`/`recipe`/`params`. Level is trimmed so a velocity-100 note peaks near -12 dBFS
(measured band -15 to -8). Honoured MIDI: note on/off, CC 1/7/11/64 (and 120/123), pitch bend; anything else raises
ValueError. Reverb and chorus are off.

| name | sounding range (MIDI) | note |
| --- | --- | --- |
| Grand Piano, Upright Piano | 21-108 | CC64 pedal works; Upright is brighter and closer |
| Nylon Guitar | 29-88 | single notes sound best |
| Steel Guitar | 39-85 | |
| Electric Guitar Clean, Electric Guitar Jazz | 35-86 | clean, no distortion |
| Electric Bass | 26-45 | finger bass; silent above 45 |
| Tenor Sax, Clarinet | 43-89, 45-91 | |
| Violin, Viola, Cello, Contrabass, Strings, Pizzicato Strings | 21-108 (Viola to 96, Contrabass to 81) | |
| Trumpet, Trombone, French Horn, Brass Section | 21-96 (Trumpet to 108) | |
| Alto Sax, Flute, Oboe, Bassoon, Upright Bass | 21-87, 21-108, 21-96, 21-84, 21-108 | real instruments only play part of that range |
| Drum Kit | 48-66 | `DRUMS`: kick 48, snare 50, hat_closed 52, hat_open 53, ride 54, crash 58, toms 61-64 |

```python
from dj_synth import instrument, DRUMS
kit = instrument("Drum Kit")
groove = kit([(bytes([153, DRUMS["kick"], 110]), 0.0), (bytes([153, DRUMS["hat_closed"], 80]), 0.25)], duration=2.0)
```

Still synthetic or weak: strummed chords (stagger note times by 10-30 ms yourself), fast repeated drum hits (no
round-robin), exposed slow solo strings and brass (use them in a section), distorted guitar (add Pedalboard `Distortion`).

**Dexed programs (0-31).** `instrument("Dexed", program=n)`. Names: 0 Say Again, 1 LAURIE, 2 Beatmehrdr, 3 PHAROH,
4 Chroma 5, 5 Lavitar, 6 SloSwl, 7 OB Genviv, 8 SAW EM UP, 9 LFORez ++, 10 ENCOUNTERS, 11 Thunder 3, 12 EchoEcho 3,
13 -ANALOG 1-, 14 P.ICE 25.1, 15 FLEXI 4, 16 ARP 2600, 17 Arp+BuzzRs, 18 TRW, 19 MIRIDOR 1, 20 DEVIL TACK,
21 RUMBLE 1, 22 CASCADE 21, 23 C,D,Eb,F, 24 TundStatc, 25 -WOBBLE 1-, 26 FILTER-SWP, 27 SAHARA, 28 ELECTRON 1, 29 BANKS T., 30 Slow3D Pad, 31 LFO SWEEP.
Measured at A3 (spectral centroid, 1 s note): 0 about 410 Hz (dark), 5 about 2500 Hz, 1 and 20 about 3800 Hz
(bright), 10 about 410 Hz but twice the loudness of 0, 31 very quiet (rms 0.006), so raise its gain. Audition a
program with a one-note render before building a song on it.

**Surge XT recipes.** `instrument("Surge XT", recipe=name)` builds the sound from parameters, no patch file.
Pitch hints are MIDI note numbers (A3 = 57). Measured at those pitches (centroid over a 1 s note):

| recipe | sound | play | centroid |
| --- | --- | --- | --- |
| `bass` | saw + sub, resonant 24 dB low-pass with a short punch | 28-45 | about 330 Hz |
| `pluck` | bright saw, filter and level both decay to silence | 48-84 | about 2400 Hz |
| `string_pad` | five detuned saws, 0.7 s swell, 1 s release | 48-76, hold chords 2 s+ | about 1250 Hz |
| `brass_lead` | saw trio, filter opens after the attack | 52-79 | about 2800 Hz |
| `soft_keys` | FM2 sine-like tone, fast decay to a quiet sustain | 48-84 | about 360 Hz |

**Custom parameters.** `instrument("Surge XT", recipe="pluck", params={"a_filter_1_cutoff": 1200})` overrides
or extends a recipe; `params=` alone starts from the init patch (one saw, no filter). Scene A names start `a_`.
A string picks an enum entry, a number snaps to the nearest value in the parameter's own unit:
- `a_osc_1_type` (also `_2_`, `_3_`): Classic, Sine, Wavetable, FM3, FM2, Window, Modern, String, Twist, Alias.
  Also `a_osc_1_octave` (-3..3), `_shape`, `_width_1`, `_sub_mix` (0-100), `_unison_voices` (1-16), `_unison_detune` (cents).
- `a_filter_1_type`: LP 12 dB, LP 24 dB, HP 12 dB, BP 12 dB, N 12 dB, LP Vintage Ladder, LP K35, LP Diode Ladder
  and more (34 types, read `plugin.parameters["a_filter_1_type"].valid_values`). `a_filter_1_cutoff` in Hz,
  `a_filter_1_resonance` 0-100, `a_filter_1_feg_mod_amount` in semitones, `a_filter_1_keytrack`.
- Envelopes `a_amp_eg_` and `a_filter_eg_` + `attack`, `decay`, `release` in ms, `sustain` 0-100.
- `a_highpass` Hz, `a_osc_1_volume` dB, `a_noise_volume`, `a_waveshaper_type`/`_drive`, `a_volume`.
Setting a filter type with `params=` works; the helper switches the filter unit on for you. A wrong name or an
unknown recipe raises ValueError at load.

**Surge factory patches.** `instrument("Surge XT", "<Category/Name>")`, one of: Leads/Classic Lead 1, Leads/Sine Lead,
Pads/Bell Pad, Pads/Choir Pad Thing, Pads/Ghost Pad, Basses/Sub 1, Basses/FM Bass 1, Basses/Rubber Bass, Keys/EP 1,
Keys/Soft Suitcase, Keys/House Organ, Plucks/Clean, Plucks/Bell 1, Brass/Synth Brass 1, Winds/Flute 1.
Any other name raises ValueError. A patch can be combined with `params=` to adjust it.

Mix float32 stems one at a time into the stereo song buffer and release them promptly. The render worker adjusts
the mix to -16 LUFS. Keep the peak less than 13 dB above integrated loudness before that gain change. For example,
a -20 LUFS mix needs a peak below -7 dBFS. Compress or limit transients and remeasure if needed. Check the final
report for -16 LUFS, peak below -3 dBFS, no silent windows and zero clipped samples.
