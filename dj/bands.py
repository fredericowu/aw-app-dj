"""The six named bands of the song editor's visualizer and band audition (card 4455bf3b, slices S1/S2).

Pure constants, mirrored by one constant in container/ui/app.js (tests/test_visual_ui.py pins that they agree). Deliberately NOT
scorecard.BAND_EDGES_HZ: that is the 12-band scoring grid, and pairing its bands would start "bass" at 131 Hz."""
from __future__ import annotations

# (name, low edge Hz, high edge Hz); the first starts at 0 and the last is open-ended (None)
BANDS = (
    ("sub", 0, 60),
    ("bass", 60, 250),
    ("low-mid", 250, 500),
    ("mid", 500, 2000),
    ("presence", 2000, 6000),
    ("air", 6000, None),
)
BAND_NAMES = tuple(b[0] for b in BANDS)
