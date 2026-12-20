"""Factory VST3 instruments for isolated Python songs.

instrument("Dexed", program=0..31)         pick one of the 32 voices of the installed cartridge
instrument("Surge XT", recipe="bass")      parameter-level sound design, see SURGE_RECIPES
instrument("Surge XT", params={...})       any Surge parameter (scene A), applied after the recipe
instrument("Grand Piano")                  a sampled real instrument, see SAMPLED (25 names). Same call shape.

Param values: a string picks an enum entry exactly ("Sine", "LP 24 dB"). A number is snapped to the nearest
entry of the parameter's own scale: times in ms, detune in cents, filter EG amount in semitones, cutoff in Hz,
percentages 0-100, unison voices and octave as plain numbers. Loaded names are printed to stderr.
"""
import re
import struct
import sys
from pathlib import Path

from ctypes import c_int, c_void_p

import numpy as np
from pedalboard import load_plugin

INSTRUMENT_DIR = Path("/usr/share/dj-instruments")
# name -> (bank directory, file, GM bank, GM program, level trim). One preset per FreePats bank; the MuseScore
# General entries are General MIDI programs of one shared .sf3. The trim lands a velocity-100 note near -12 dBFS
# (median peak over the middle half of each bank's sounding range; tests/test_synth.py asserts the band).
_MS = ("musescore-general", "musescore-general.sf3")
SAMPLED = {
    "Grand Piano": ("grand-piano", "grand-piano.sf2", 0, 0, 1.43),
    "Upright Piano": ("upright-piano", "upright-piano.sf2", 0, 0, 1.15),
    "Nylon Guitar": ("nylon-guitar", "nylon-guitar.sf2", 0, 0, 1.64),
    "Steel Guitar": ("steel-guitar", "steel-guitar.sf2", 0, 0, 1.45),
    "Electric Guitar Clean": ("electric-guitar-clean", "electric-guitar-clean.sf2", 0, 0, 1.62),
    "Electric Guitar Jazz": ("electric-guitar-jazz", "electric-guitar-jazz.sf2", 0, 0, 1.62),
    "Electric Bass": ("electric-bass", "electric-bass.sf2", 0, 0, 1.62),
    "Tenor Sax": ("tenor-sax", "tenor-sax.sf2", 0, 0, 1.64),
    "Clarinet": ("clarinet", "clarinet.sf2", 0, 0, 1.65),
    "Drum Kit": ("drum-kit", "drum-kit.sf2", 0, 0, 1.28),
    "Violin": (*_MS, 0, 40, 2.76),
    "Viola": (*_MS, 0, 41, 2.96),
    "Cello": (*_MS, 0, 42, 2.43),
    "Contrabass": (*_MS, 0, 43, 3.6),
    "Strings": (*_MS, 0, 49, 2.72),
    "Pizzicato Strings": (*_MS, 0, 45, 3.42),
    "Trumpet": (*_MS, 0, 56, 1.6),
    "Trombone": (*_MS, 0, 57, 1.59),
    "French Horn": (*_MS, 0, 60, 2.03),
    "Brass Section": (*_MS, 0, 61, 2.06),
    "Alto Sax": (*_MS, 0, 65, 2.39),
    "Flute": (*_MS, 0, 73, 2.93),
    "Oboe": (*_MS, 0, 68, 2.63),
    "Bassoon": (*_MS, 0, 70, 2.72),
    "Upright Bass": (*_MS, 0, 32, 1.66),
}
# MuldjordKit note map (read from the bank's own key ranges). Play these MIDI notes on "Drum Kit".
DRUMS = {
    "kick": 48, "kick_2": 49, "snare": 50, "snare_2": 51, "hat_closed": 52, "hat_open": 53,
    "ride": 54, "ride_bell": 55, "ride_2": 56, "ride_2_bell": 57, "crash": 58, "crash_2": 59, "china": 60,
    "tom_1": 61, "tom_2": 62, "tom_3": 63, "tom_floor": 64, "snare_soft": 65, "snare_soft_2": 66,
}
_CC_HONOURED = {1, 7, 11, 64, 120, 123}

SURGE_PATCH_DIR = Path("/usr/share/surge-xt/patches_factory")
# The patches install-synths.sh copies out of the pinned Surge package. Names include the factory category.
SURGE_PRESETS = (
    "Leads/Classic Lead 1", "Leads/Sine Lead", "Pads/Bell Pad", "Pads/Choir Pad Thing", "Pads/Ghost Pad",
    "Basses/Sub 1", "Basses/FM Bass 1", "Basses/Rubber Bass", "Keys/EP 1", "Keys/Soft Suitcase",
    "Keys/House Organ", "Plucks/Clean", "Plucks/Bell 1", "Brass/Synth Brass 1", "Winds/Flute 1",
)

# Built only from parameters of the stock init patch, so no patch files are needed. Each recipe sets every
# parameter it relies on. Pitch hints are where the recipe sounds right, not hard limits.
SURGE_RECIPES = {
    # Saw + sub through a resonant 24 dB ladder with a short filter punch. Play MIDI 28-45.
    "bass": {
        "a_osc_1_type": "Classic", "a_osc_1_octave": -1, "a_osc_1_unison_voices": 1, "a_osc_1_sub_mix": 35,
        "a_filter_1_type": "LP 24 dB", "a_filter_1_cutoff": 330, "a_filter_1_resonance": 28,
        "a_filter_1_feg_mod_amount": 30, "a_filter_eg_attack": 0, "a_filter_eg_decay": 160,
        "a_filter_eg_sustain": 10, "a_amp_eg_attack": 0, "a_amp_eg_decay": 400, "a_amp_eg_sustain": 100,
        "a_amp_eg_release": 90,
    },
    # Bright saw whose filter and amp both decay to nothing. Play MIDI 48-84.
    "pluck": {
        "a_osc_1_type": "Classic", "a_osc_1_octave": 0, "a_osc_1_unison_voices": 2, "a_osc_1_unison_detune": 8,
        "a_osc_1_sub_mix": 0,
        "a_filter_1_type": "LP 24 dB", "a_filter_1_cutoff": 500, "a_filter_1_resonance": 15,
        "a_filter_1_feg_mod_amount": 60, "a_filter_eg_attack": 0, "a_filter_eg_decay": 260,
        "a_filter_eg_sustain": 0, "a_amp_eg_attack": 0, "a_amp_eg_decay": 700, "a_amp_eg_sustain": 0,
        "a_amp_eg_release": 200,
    },
    # Five detuned saws, slow swell, dark filter. Hold chords 2 s or more. MIDI 48-76.
    "string_pad": {
        "a_osc_1_type": "Classic", "a_osc_1_octave": 0, "a_osc_1_unison_voices": 5, "a_osc_1_unison_detune": 22,
        "a_osc_1_sub_mix": 0,
        "a_filter_1_type": "LP 12 dB", "a_filter_1_cutoff": 2400, "a_filter_1_resonance": 5,
        "a_filter_1_feg_mod_amount": 0, "a_filter_eg_attack": 0, "a_filter_eg_decay": 500,
        "a_filter_eg_sustain": 100, "a_amp_eg_attack": 700, "a_amp_eg_decay": 500, "a_amp_eg_sustain": 100,
        "a_amp_eg_release": 1000,
    },
    # Saw trio with a filter that opens after the attack, like a swelling horn. MIDI 52-79.
    "brass_lead": {
        "a_osc_1_type": "Classic", "a_osc_1_octave": 0, "a_osc_1_unison_voices": 3, "a_osc_1_unison_detune": 7,
        "a_osc_1_sub_mix": 0,
        "a_filter_1_type": "LP 24 dB", "a_filter_1_cutoff": 900, "a_filter_1_resonance": 18,
        "a_filter_1_feg_mod_amount": 48, "a_filter_eg_attack": 90, "a_filter_eg_decay": 350,
        "a_filter_eg_sustain": 55, "a_amp_eg_attack": 45, "a_amp_eg_decay": 300, "a_amp_eg_sustain": 90,
        "a_amp_eg_release": 160,
    },
    # Sine with a soft FM2 bite on the attack, low-passed, fast decay to a quiet sustain. MIDI 48-84.
    "soft_keys": {
        "a_osc_1_type": "FM2", "a_osc_1_octave": 0, "a_osc_1_unison_voices": 1, "a_osc_1_shape": -75,
        "a_osc_1_sub_mix": 0,
        "a_filter_1_type": "LP 12 dB", "a_filter_1_cutoff": 2200, "a_filter_1_resonance": 0,
        "a_filter_1_feg_mod_amount": 12, "a_filter_eg_attack": 0, "a_filter_eg_decay": 600,
        "a_filter_eg_sustain": 20, "a_amp_eg_attack": 4, "a_amp_eg_decay": 1400, "a_amp_eg_sustain": 15,
        "a_amp_eg_release": 350,
    },
}


def _number(text):
    """Leading number of a display string in ms for times, else as shown. None when there is none."""
    m = re.match(r"\s*(-?\d+(?:\.\d+)?)\s*(ms|s)?(?![a-z])", str(text))
    if not m:
        return None
    value = float(m.group(1))
    return value * 1000 if m.group(2) == "s" else value


def _set(plugin, key, value):
    if key not in plugin.parameters:
        raise ValueError(f"unknown parameter {key}")
    options = getattr(plugin.parameters[key], "valid_values", None) or []
    if isinstance(value, (int, float)) and not isinstance(value, bool) and options and isinstance(options[0], str):
        scored = [(abs(n - value), text) for text in options if (n := _number(text)) is not None]
        if not scored:
            raise ValueError(f"{key} takes a name, not a number: {list(options)[:8]}")
        value = min(scored)[1]
    setattr(plugin, key, value)


def _fluid():
    import fluidsynth

    return fluidsynth, fluidsynth._fl


def _parse(event):
    data = bytes(event.bytes()) if hasattr(event, "bytes") else bytes(event)
    if not 2 <= len(data) <= 3:
        raise ValueError(f"unsupported MIDI message {data!r}")
    kind, channel = data[0] & 0xF0, data[0] & 0x0F
    if kind in (0x80, 0x90) and len(data) == 3:
        return ("off" if kind == 0x80 or data[2] == 0 else "on", data[1], data[2], channel)
    if kind == 0xB0 and len(data) == 3 and data[1] in _CC_HONOURED:
        return ("cc", data[1], data[2], channel)
    if kind == 0xE0 and len(data) == 3:
        return ("bend", (data[2] << 7) | data[1], 0, channel)
    raise ValueError(f"unsupported MIDI message {data!r}: note on/off, CC 1/7/11/64/120/123 and pitch bend only")


class _Sampled:
    """Callable with the plugin call shape: stem = piano(events, duration=..., sample_rate=44100) -> float32 (2, n).

    Holds no bank between calls: each call loads one soundfont, renders and frees it, so a song that uses
    ten instruments never has more than one in memory."""

    def __init__(self, name):
        self.name = name
        self.path = INSTRUMENT_DIR / SAMPLED[name][0] / SAMPLED[name][1]
        if not self.path.is_file():
            raise FileNotFoundError(f"{name}: bank {self.path} is not installed")

    def __call__(self, events, duration, sample_rate=44100, **_ignored):
        _, _, bank, program, trim = SAMPLED[self.name]
        if not duration > 0:
            raise ValueError("duration must be positive")
        parsed = []
        for index, (message, at) in enumerate(events):
            if at < 0:
                raise ValueError(f"negative event time {at!r}")
            parsed.append((int(round(at * sample_rate)), index, _parse(message)))
        parsed.sort(key=lambda e: (e[0], e[1]))
        total = int(round(duration * sample_rate))
        fluidsynth, lib = _fluid()
        write = lib.fluid_synth_write_float
        write.argtypes = [c_void_p, c_int, c_void_p, c_int, c_int, c_void_p, c_int, c_int]
        out = np.zeros((2, total), dtype=np.float32)
        synth = fluidsynth.Synth(gain=0.5, samplerate=sample_rate, **{
            "synth.dynamic-sample-loading": 1, "synth.reverb.active": 0, "synth.chorus.active": 0,
            "synth.polyphony": 256, "synth.midi-channels": 16, "synth.cpu-cores": 1})
        try:
            sfid = synth.sfload(str(self.path))
            if sfid < 0:
                raise RuntimeError(f"{self.name}: cannot load {self.path}")
            # Every channel the events use gets the instrument, so channels keep independent volume, sustain and bend.
            for channel in sorted({e[2][3] for e in parsed} | {0}):
                if synth.program_select(channel, sfid, bank, program) != 0:
                    raise RuntimeError(f"{self.name}: cannot select bank {bank}, program {program} from {self.path}")
            pos = 0
            for at, _, (kind, a, b, ch) in [*parsed, (total, 0, ("end", 0, 0, 0))]:
                at = min(at, total)
                if at > pos:
                    left = np.zeros(at - pos, dtype=np.float32)
                    right = np.zeros(at - pos, dtype=np.float32)
                    write(synth.synth, at - pos, left.ctypes.data, 0, 1, right.ctypes.data, 0, 1)
                    out[0, pos:at], out[1, pos:at] = left, right
                    pos = at
                if at >= total:
                    break
                if kind == "on":
                    synth.noteon(ch, a, b)
                elif kind == "off":
                    synth.noteoff(ch, a)
                elif kind == "cc":
                    synth.cc(ch, a, b)
                elif kind == "bend":
                    fluidsynth.fluid_synth_pitch_bend(synth.synth, ch, a)
        finally:
            synth.delete()
        out *= np.float32(trim)
        return out


def instrument(name, preset=None, sample_rate=44100, program=None, recipe=None, params=None):
    """Load a fresh instance. Surge patch names include the factory category."""
    if name in SAMPLED or (isinstance(name, str) and name.casefold() in {n.casefold() for n in SAMPLED}):
        if any(v is not None for v in (preset, program, recipe, params)):
            raise ValueError(f"{name} takes no preset, program, recipe or params")
        name = next(n for n in SAMPLED if n.casefold() == name.casefold())
        print(f"dj_synth: {name}: sampled", file=sys.stderr)
        return _Sampled(name)
    if name not in ("Surge XT", "Dexed"):
        raise ValueError(f"unknown instrument {name!r}; choose from {sorted(SAMPLED) + ['Surge XT', 'Dexed']}")
    if name == "Dexed":
        if preset is not None or recipe or params:
            raise ValueError("Dexed takes program=0..31")
        if program is not None and (isinstance(program, bool) or program not in range(32)):
            raise ValueError(f"program must be 0..31, got {program!r}")
    else:
        if program is not None:
            raise ValueError("program is for Dexed")
        if preset is not None and preset not in SURGE_PRESETS:
            raise ValueError(preset)
        if recipe is not None and recipe not in SURGE_RECIPES:
            raise ValueError(f"unknown recipe {recipe!r}; choose from {sorted(SURGE_RECIPES)}")
    plugin = load_plugin(f"/usr/lib/vst3/{name}.vst3")
    if name == "Dexed" and program is not None:
        # The program parameter alone changes the name but not the sound; reloading the state applies it.
        plugin.parameters["program"].raw_value = program / 31
        plugin.preset_data = plugin.preset_data
        plugin([], duration=0.25, sample_rate=sample_rate)
    if preset:
        # Surge's factory FXP and VST3 component share a sub3 payload.
        # Keep the host's VST3 header/class ID and rebuild the chunk table.
        fxp = (SURGE_PATCH_DIR / f"{preset}.fxp").read_bytes()
        if fxp[8:12] != b"FPCh" or fxp[60:64] != b"sub3":
            raise ValueError("Unexpected Surge patch format")
        chunk = fxp[60:]
        table = struct.pack("<4sI4sQQ", b"List", 1, b"Comp", 48, len(chunk))
        plugin.preset_data = plugin.preset_data[:40] + struct.pack("<Q", 48 + len(chunk)) + chunk + table
        if recipe or params:
            # The patch is only queued until the first audio block; overrides applied now would replace it.
            plugin([], duration=0.25, sample_rate=sample_rate)
    if recipe or params:
        for key, value in {**SURGE_RECIPES.get(recipe, {}), **(params or {})}.items():
            _set(plugin, key, value)
        # The init patch ships both filter units deactivated and no parameter toggles that, so a filter type set
        # above would stay silent. Flip the flag in the saved state (same length) and load it back.
        state = plugin.preset_data
        plugin.preset_data = re.sub(
            rb'(<a_filter[12]_type type="0" value="[1-9]\d*" deactivated=")1"', rb'\g<1>0"', state)
    if name == "Surge XT" and (preset or recipe or params):
        # Surge applies queued patch changes on its first audio block.
        plugin([], duration=0.25, sample_rate=sample_rate)
    label = (f"program {program or 0} {plugin.parameters['program'].string_value.strip()}" if name == "Dexed"
             else " + ".join(filter(None, [preset, recipe and f"recipe {recipe}", params and "custom params"])) or "init patch")
    print(f"dj_synth: {name}: {label}", file=sys.stderr)
    return plugin
