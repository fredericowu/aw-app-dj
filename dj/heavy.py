"""One lock for the container's heavy CPU work: a render (RenderJobs.run_one) and an audio analysis (ReverseJobs) never overlap,
so the station's own mixer keeps its headroom on a small host."""
import threading

LOCK = threading.Lock()
