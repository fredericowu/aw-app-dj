import sys, time, resource
sys.path.insert(0, "/tmp/dj-c")
import numpy as np, soundfile as sf, torch
torch.set_num_threads(2)
from demucs.apply import apply_model
from demucs.states import load_model
t0 = time.time()
model = load_model("/tmp/dj-c/htdemucs.th") if hasattr(__import__("demucs.states", fromlist=["x"]), "load_model") else None
model.eval()
x, sr = sf.read(sys.argv[1], dtype="float32", always_2d=True)
assert sr == 44100
wav = torch.from_numpy(x.T.copy())
with torch.no_grad():
    out = apply_model(model, wav[None], device="cpu", split=True, overlap=0.1, progress=False)
print("stems", tuple(out.shape), model.sources, "audio_s", round(x.shape[0]/sr,1), "wall_s", round(time.time()-t0,1),
      "peak_rss_mb", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1))
