---
name: aw-dj-tool
description: Do and don't for tool songs (engine tool): reusable python tools (create_tool, add_tool_revision) and mashups or effects over CLEARED input songs. Input shape, length cap, library clutter from -v2 duplicates, a minimal tool skeleton and a pre-render checklist. Load before creating a tool or a tool song.
---

# aw-dj-tool: tools and tool songs

Read with `get_music_reference(topic="aw-dj-tool")`. A tool is a Python program stored with `create_tool(id, title, source)`;
a tool song is `create_song(engine="tool", tool={id, revision}, inputs=[{song_id, revision}], params=...)`.
Existing tools: `blend-two`, `tape-slow`.

**Original tool song from scratch (generator tool):** `inputs` is optional. Write a tool that synthesises the whole song
(numpy, `--seed`, 60-300 s), then `create_tool_song`: `create_song(engine="tool", tool={id, revision}, params=...)` with
`inputs` omitted or `[]`. In the tool, an empty `inputs.json` list is normal. A song with no inputs is never auto-cleared;
an operator clears it in Library.

## Do
- Use `list_tools` and `get_tool` first: reuse a tool (`tape-slow`, `blend-two`) before writing a new one.
- Inputs, when you pass any, must be CLEARED, rendered revisions. If one is not cleared, say "ask the operator to clear it in Library" and stop.
- Call it as `tool.py --params params.json --inputs inputs.json --out raw.wav --seed N --soundfont sf2`. Read inputs with
  `json.load`; each entry carries the input wav path (handle a dict with `inputs`, or a list of dicts or strings).
- Write float32, cap the output length yourself (a 3 s fade at the cap) and scale if the peak exceeds about 0.98.
- Change an existing tool with `add_tool_revision`, not by creating `tool-v2`.
- Give a tool song a descriptive title and an original slug (`<input>-<effect>`), and record the tool id and revision in the note.

## Don't
- Do not make a new song for each parameter try. The library has `slow-rain-study-tape-070` and `-070-v2`, `-085` and
  `-085-v2`, `glass-tide-x-neon-rain` and `-v2`, plus `slow-rain-study-tape-mashup`: eight near duplicates of three sources.
  Use `add_revision` on one tool song (a changed `params` is a new revision), and `delete_song` any test one you made.
- Do not use an uncleared input; the render refuses it.
- Do not assume a short cap: the old 62 s cap of `tape-slow` came from an older 65 s sandbox limit. Songs are now 60-300 s (1-5 min, target 3 min);
  pass `max_s` (about 180) for a station-length result, and never let output fall under 60 s or exceed 300 s.
- Do not use more memory than the sandbox gives (1024 MB, float32, one input at a time).
- Do not queue, clear or air a tool song yourself.

## Minimal tool skeleton (condensed from tape-slow)
```python
import argparse, json
import numpy as np, soundfile as sf
ap = argparse.ArgumentParser()
for k in ("--params", "--inputs", "--out"):
    ap.add_argument(k, required=True)
ap.add_argument("--seed", type=int, default=1); ap.add_argument("--soundfont", default=None)
a = ap.parse_args()
params = json.load(open(a.params)) or {}
inputs = json.load(open(a.inputs))
if isinstance(inputs, dict):
    inputs = inputs.get("inputs", list(inputs.values()))
first = inputs[0]
path = first.get("wav") or first.get("path") or first.get("file") or first.get("wav_path") if isinstance(first, dict) else first
x, sr = sf.read(path, dtype="float32", always_2d=True)
peak = float(np.max(np.abs(x))) or 1.0
sf.write(a.out, x * min(1.0, 0.98 / peak), sr, subtype="FLOAT")
```

## Pre-render checklist
1. Tool reused if one fits; otherwise a new id, with `list_tools` checked.
2. Every input is cleared and rendered.
3. Output is float32, under the sandbox limits and 60-300 s.
4. One tool song per source pair, revisions for tweaks.
5. After the render: state `done`, loudness and peak quoted from `get_render`.
