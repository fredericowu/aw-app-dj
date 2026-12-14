"""Factory VST3 instruments for isolated Python songs."""
import struct
from pathlib import Path

from pedalboard import load_plugin


def instrument(name, preset=None, sample_rate=44100):
    """Load a fresh instance. Surge patch names include the factory category."""
    if name not in ("Surge XT", "Dexed"):
        raise ValueError(name)
    if preset is not None and (name != "Surge XT" or preset not in ("Leads/Classic Lead 1", "Pads/Bell Pad")):
        raise ValueError(preset)
    plugin = load_plugin(f"/usr/lib/vst3/{name}.vst3")
    if preset:
        # Surge's factory FXP and VST3 component share a sub3 payload.
        # Keep the host's VST3 header/class ID and rebuild the chunk table.
        fxp = Path(f"/usr/share/surge-xt/patches_factory/{preset}.fxp").read_bytes()
        if fxp[8:12] != b"FPCh" or fxp[60:64] != b"sub3":
            raise ValueError("Unexpected Surge patch format")
        chunk = fxp[60:]
        table = struct.pack("<4sI4sQQ", b"List", 1, b"Comp", 48, len(chunk))
        plugin.preset_data = plugin.preset_data[:40] + struct.pack("<Q", 48 + len(chunk)) + chunk + table
        # Surge applies queued patch changes on its first audio block.
        plugin([], duration=0.25, sample_rate=sample_rate)
    return plugin
