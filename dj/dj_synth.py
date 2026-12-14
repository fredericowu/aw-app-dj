"""Factory VST3 instruments for isolated Python songs.

instrument("Dexed", program=0..31)         pick one of the 32 voices of the installed cartridge
instrument("Surge XT", recipe="bass")      parameter-level sound design, see SURGE_RECIPES
instrument("Surge XT", params={...})       any Surge parameter (scene A), applied after the recipe

Param values: a string picks an enum entry exactly ("Sine", "LP 24 dB"). A number is snapped to the nearest
entry of the parameter's own scale: times in ms, detune in cents, filter EG amount in semitones, cutoff in Hz,
percentages 0-100, unison voices and octave as plain numbers. Loaded names are printed to stderr.
"""
import re
import struct
import sys
from pathlib import Path

from pedalboard import load_plugin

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


def instrument(name, preset=None, sample_rate=44100, program=None, recipe=None, params=None):
    """Load a fresh instance. Surge patch names include the factory category."""
    if name not in ("Surge XT", "Dexed"):
        raise ValueError(name)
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
