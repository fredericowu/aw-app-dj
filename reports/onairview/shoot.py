import subprocess, sys, time, json
from pathlib import Path
HERE = Path(__file__).resolve().parent
from playwright.sync_api import sync_playwright
UI, OUT = sys.argv[1], sys.argv[2]
EXE = "/opt/aw-workspace/.aw-workspace/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-linux64/chrome-headless-shell"
CHECK = """() => { const r = {}; const vw = innerWidth, vh = innerHeight;
  const st = document.getElementById('stage').getBoundingClientRect();
  r.stage_fits = st.left >= -1 && st.top >= -1 && st.right <= vw + 1 && st.bottom <= vh + 1;
  r.overflow = [];
  for (const id of ['now','title','next','requests','history']) { const e = document.getElementById(id);
    if (e.scrollWidth > e.clientWidth + 1) r.overflow.push(id + ':w'); }
  for (const sel of ['.now','.side','.history','.panel']) document.querySelectorAll(sel).forEach((e,i)=>{ const b=e.getBoundingClientRect();
    if (b.right > st.right + 1 || b.bottom > st.bottom + 1) r.overflow.push(sel+i); });
  r.clipped_rows = [];
  for (const id of ['next','requests','history']) { const ul = document.getElementById(id), pb = ul.closest('.panel').getBoundingClientRect();
    const lis = [...ul.children].filter(li => !li.classList.contains('out') && li.style.display !== 'none'); r[id + '_rows'] = lis.length;
    lis.forEach((li, i) => { const b = li.getBoundingClientRect(); if (b.bottom > pb.bottom + 0.5 || b.right > pb.right + 0.5) r.clipped_rows.push(id + i); }); }
  r.doc_scroll = document.documentElement.scrollWidth > vw || document.documentElement.scrollHeight > vh;
  r.title = document.getElementById('title').textContent;
  r.hist_clipped = [...document.querySelectorAll('#history .h-title')].filter(t => t.offsetParent && (t.scrollWidth > t.clientWidth + 1 || t.scrollHeight > t.clientHeight + 1)).length; r.buttons = document.querySelectorAll('button,input,form,select,textarea').length;
  r.mute_opacity = getComputedStyle(document.getElementById('mute')).opacity;
  return r; }"""
res = {}
for mode, port in (("normal", 8765), ("long", 8766)):
    srv = subprocess.Popen([sys.executable, str(HERE / "harness.py"), UI, mode, str(port)])
    time.sleep(2.5)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=EXE, args=["--autoplay-policy=no-user-gesture-required"])
            for w, h in ((1920, 1080), (1280, 720), (1080, 1920)):
                pg = b.new_page(viewport={"width": w, "height": h})
                errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
                reqs = []; pg.on("request", lambda r: reqs.append(r.method + " " + r.url.split("?")[0]))
                pg.goto(f"http://127.0.0.1:{port}/api/apps/dj/onair/?chrome=0&autoplay=1")
                pg.mouse.move(-1, -1)             # nobody hovering, as in an OBS capture: the mute button must not show
                pg.wait_for_timeout(2500)
                tag = f"{mode}-{w}x{h}"
                pg.screenshot(path=f"{OUT}/onair-{tag}.png")
                if mode == "normal" and w == 1920:
                    pg.wait_for_timeout(5200)     # track change at T0+7 and the new request at T0+4
                    pg.screenshot(path=f"{OUT}/onair-{tag}-trackchange.png")
                r = pg.evaluate(CHECK); r["errors"] = errs; r["methods"] = sorted({x.split(" ")[0] for x in reqs})
                res[tag] = r
                pg.close()
            b.close()
    finally:
        srv.kill()
print(json.dumps(res, indent=1))
bad = {k: v for k, v in res.items() if not v["stage_fits"] or v["overflow"] or v["clipped_rows"] or v["hist_clipped"] or v["errors"]
       or v["methods"] != ["GET"] or v["mute_opacity"] != "0" or v["history_rows"] < 1 or v["requests_rows"] < 1}
sys.exit(1 if bad else 0)
