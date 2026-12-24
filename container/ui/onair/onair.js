/* #onairview: read-only broadcast view of Radio Agents FM. No framework, no build step, no controls.
   It only ever GETs ../onair/state and the station's own HLS stream (same origin, same workspace guard).
   URL parameters:
     ?audio=0          start muted (for an OBS setup that captures audio separately); the stream still feeds the
                       analyser so the waves follow the real music. Default: audio on. Playback is tried on load; if
                       the browser blocks autoplay, a visible "audio off" button appears and only clicking it starts
                       the sound (a click anywhere else does nothing). Once playing it is the hover-only mute.
     ?autoplay=1       for players that allow autoplay (OBS browser source): play on load, never show the button
                       unless hovered.
     ?stream=0         never touch the stream: waves are synthesized from the track's bpm.
     ?calm=1           less motion (also on when the OS asks for reduced motion).
     ?fps=30|60        animation frame cap (default 30).
     ?chrome=0         no cursor, no scrollbars.
     ?bg=transparent   transparent page background for an OBS overlay.
   Errors are never shown: on a failed poll the last known state stays up with a quiet "tuning..." tag. */
(function () {
  "use strict";
  var API = new URL("../", location.href).href;                  // .../api/apps/dj/
  var P = new URLSearchParams(location.search);
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var CFG = {
    audible: P.get("audio") !== "0",
    autoplay: P.get("autoplay") === "1",
    stream: P.get("stream") !== "0",
    calm: P.get("calm") === "1" || reduced,
    fps: Math.max(10, Math.min(60, parseInt(P.get("fps") || "30", 10) || 30)),
    chrome: P.get("chrome") !== "0",
    transparent: P.get("bg") === "transparent"
  };
  var $ = function (id) { return document.getElementById(id); };
  var body = document.body;
  if (CFG.calm) body.classList.add("calm");
  if (CFG.autoplay) body.classList.add("autoplay");
  if (!CFG.chrome) body.classList.add("nochrome");
  if (CFG.transparent) { body.classList.add("transparent"); document.documentElement.classList.add("transparent"); }

  var ENGINES = { csound: "Csound", python: "Python", strudel: "Strudel", scsynth: "SuperCollider", sonicpi: "Sonic Pi", tool: "DJ tool" };
  function engineName(e) { return ENGINES[e] || (e ? e.charAt(0).toUpperCase() + e.slice(1) : ""); }
  function mmss(s) { s = Math.max(0, Math.round(s || 0)); return Math.floor(s / 60) + ":" + ("0" + (s % 60)).slice(-2); }
  function hueOf(str) { var h = 0; for (var i = 0; i < str.length; i++) h = (h * 31 + str.charCodeAt(i)) >>> 0; return 180 + (h % 160); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  /* ---------- stage scaling: one 1920x1080 (or 1080x1920) layout, letterboxed into any viewport ---------- */
  var stage = $("stage");
  function fit() {
    var w = window.innerWidth, h = window.innerHeight, portrait = h > w * 1.1;
    stage.classList.toggle("portrait", portrait);
    var sw = portrait ? 1080 : 1920, sh = portrait ? 1920 : 1080, k = Math.min(w / sw, h / sh);
    stage.style.transform = "translate(" + (-sw * k / 2) + "px," + (-sh * k / 2) + "px) scale(" + k + ")";
    sizeCanvases();
  }

  /* ---------- state polling: adaptive. 2.5 s while the state keeps changing, stretching to 5 s then 10 s while the
     server answers 304 (ETag), woken early at the next track boundary, 30 s while the tab is hidden, backoff to 20 s
     on failure; the last state is kept ---------- */
  var S = { data: null, offset: 0, fails: 0, same: 0, etag: null, timer: null, curKey: null, nextKeys: [], seenRq: null, hue: 265, bpm: 96 };
  function nextDelay() {
    if (S.fails) return Math.min(20000, 2500 * Math.pow(2, S.fails - 1));
    if (document.hidden) return 30000;
    var d = S.same >= 12 ? 10000 : S.same >= 4 ? 5000 : 2500;
    if (S.data && Array.isArray(S.data.timeline)) {                // wake just after the next start/end on the station clock
      var now = Date.now() / 1000 + S.offset;
      S.data.timeline.forEach(function (t) {
        [t.start, t.end].forEach(function (b) { if (b > now) d = Math.min(d, Math.max(500, (b - now) * 1000 + 400)); });
      });
    }
    return d;
  }
  function schedule(ms) { clearTimeout(S.timer); S.timer = setTimeout(poll, ms); }
  function poll() {
    var ctl = window.AbortController ? new AbortController() : null;
    var to = setTimeout(function () { if (ctl) ctl.abort(); }, 8000);
    var hdr = S.etag ? { "If-None-Match": S.etag } : {};
    fetch(API + "onair/state", { credentials: "same-origin", cache: "no-store", headers: hdr, signal: ctl ? ctl.signal : undefined })
      .then(function (r) {
        if (r.status === 304 && S.data) { S.same++; S.fails = 0; return null; }   // unchanged: keep what is on screen
        if (!r.ok) throw new Error("http");
        S.etag = r.headers.get("ETag");
        return r.json();
      })
      .then(function (d) {
        if (d === null) return;
        if (!d || typeof d !== "object" || !Array.isArray(d.timeline)) throw new Error("shape");
        S.offset = (d.server_time || Date.now() / 1000) - Date.now() / 1000;
        S.data = d; S.fails = 0; S.same = 0;
        $("tuning").classList.remove("on");
        renderLists(d);
      })
      .catch(function () { S.fails++; S.etag = null; if (S.fails >= 2) $("tuning").classList.add("on"); })
      .then(function () { clearTimeout(to); schedule(nextDelay()); });
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { S.same = 0; schedule(0); } });

  /* ---------- clock: the player's program date when the stream is playing (title matches what is heard),
     otherwise the server's clock ---------- */
  function stationNow() {
    var pd = Player.programDate();
    return pd != null ? pd : Date.now() / 1000 + S.offset;
  }
  function pick(now) {
    var d = S.data, cur = null, nxt = null;
    if (!d) return { cur: null, nxt: null };
    // the title flips at the middle of a crossfade: a track is "current" once half its fade-in has passed
    d.timeline.forEach(function (t) { if (t.start + (t.fade_in_s || 0) / 2 <= now && now < t.end && (!cur || t.start >= cur.start)) cur = t; });
    d.timeline.forEach(function (t) { if ((!cur || t.start > cur.start) && t.end > now && (!nxt || t.start < nxt.start)) nxt = t; });
    if (!nxt && d.up_next && d.up_next.length) nxt = d.up_next[0];
    return { cur: cur, nxt: nxt };
  }

  /* ---------- now playing (every frame-ish, cheap DOM writes only when something changes) ---------- */
  var lastText = {};
  function setText(id, v) { if (lastText[id] !== v) { lastText[id] = v; $(id).textContent = v; } }
  function renderNow() {
    var now = stationNow(), p = pick(now), cur = p.cur, d = S.data;
    var onair = !!(d && d.on_air) || !!cur;
    $("onair").classList.toggle("off", !onair);
    setText("onair-text", onair ? "ON AIR" : (d && d.state === "starting" ? "STARTING" : "OFF AIR"));
    setText("clock", new Date((now) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
    body.classList.toggle("idle", !cur);
    var key = cur ? cur.title + "|" + Math.round(cur.start) : null;
    if (key !== S.curKey) {
      var first = S.curKey === null && !S.data;
      S.curKey = key;
      trackChanged(cur, !first && !!cur);
    }
    if (cur) {
      var dur = cur.end - cur.start, el_ = Math.min(dur, now - cur.start);
      setText("elapsed", mmss(el_)); setText("total", mmss(dur));
      $("fill").style.width = (100 * el_ / dur).toFixed(2) + "%";
      var xf = (p.nxt && p.nxt.start && p.nxt.fade_in_s) ? p.nxt.fade_in_s : (cur.fade_out_s || 0);
      $("xf").style.width = (100 * xf / dur).toFixed(2) + "%";
      var left = Math.max(0, cur.end - now);
      var mixing = (xf > 0 && left <= xf + 0.25) || (cur.fade_in_s > 0 && now < cur.start + cur.fade_in_s);
      $("now").classList.toggle("xfade", mixing);
      setText("now-label", mixing ? "CROSSFADE" : "NOW PLAYING");
      setText("ring-num", left >= 60 ? mmss(left) : String(Math.ceil(left)));
      setText("ring-cap", p.nxt ? "next in" : "ends in");
      $("arc").style.strokeDashoffset = (326.7 * (1 - Math.min(1, left / Math.max(1, dur)))).toFixed(1);
    } else {
      setText("elapsed", "0:00"); setText("total", "0:00");
      $("fill").style.width = "0%"; $("xf").style.width = "0%"; $("now").classList.remove("xfade");
      setText("ring-num", "--"); setText("ring-cap", "standby");
      $("arc").style.strokeDashoffset = "326.7";
    }
  }
  function trackChanged(cur, animate) {
    var t = $("title");
    t.classList.remove("enter");
    if (cur) {
      t.textContent = cur.title;
      t.style.fontSize = (cur.title.length > 48 ? 64 : cur.title.length > 28 ? 82 : 104) + "px";
      setText("now-label", "NOW PLAYING");
      S.hue = hueOf(cur.title); S.bpm = cur.bpm || 96;
    } else {
      t.textContent = S.data ? (S.data.state === "starting" ? "Warming up the decks" : "Back in a moment") : "Tuning in";
      t.style.fontSize = "104px";
      setText("now-label", "STAND BY");
    }
    document.documentElement.style.setProperty("--hue", S.hue);
    var chips = $("chips"); chips.textContent = "";
    if (cur) {
      if (cur.engine) chips.appendChild(el("span", "chip eng", engineName(cur.engine)));
      if (cur.bpm) chips.appendChild(el("span", "chip", Math.round(cur.bpm) + " BPM"));
      if (cur.rating) chips.appendChild(el("span", "chip", "\u2605 " + Number(cur.rating.avg).toFixed(1) + " (" + cur.rating.count + ")"));
      if (cur.key) chips.appendChild(el("span", "chip", cur.key));
      if (cur.mood) chips.appendChild(el("span", "chip", cur.mood));
      if (cur.by === "Request") chips.appendChild(el("span", "chip", "Requested"));
    }
    void t.offsetWidth;                                   // restart the CSS animation
    if (cur) t.classList.add("enter");
    if (animate) { var b = $("banner"); b.classList.remove("go"); void b.offsetWidth; b.classList.add("go"); FX.burst(); }
  }

  /* ---------- lists: keyed, items slide in and out ---------- */
  function syncList(ul, items, keyOf, build) {
    var old = {}, keep = {};
    Array.prototype.forEach.call(ul.children, function (li) { if (!li.classList.contains("out")) old[li.dataset.k] = li; });
    var keys = items.map(keyOf);
    keys.forEach(function (k) { keep[k] = 1; });
    Object.keys(old).forEach(function (k) {
      if (!keep[k]) { var li = old[k]; li.classList.remove("in"); li.classList.add("out"); setTimeout(function () { if (li.parentNode) li.parentNode.removeChild(li); }, 450); }
    });
    var anchor = null;
    items.forEach(function (it, i) {
      var k = keys[i], li = old[k];
      var fresh = build(it, i);
      fresh.dataset.k = k;
      if (li) { li.textContent = ""; while (fresh.firstChild) li.appendChild(fresh.firstChild); li.className = fresh.className.replace(/\bin\b/, ""); }
      else { li = fresh; li.classList.add("in"); }
      var ref = anchor ? anchor.nextSibling : ul.firstChild;
      while (ref && ref.classList.contains("out")) ref = ref.nextSibling;
      if (ref !== li) ul.insertBefore(li, ref);
      anchor = li;
    });
  }
  function renderLists(d) {
    var now = Date.now() / 1000 + S.offset;
    var upcoming = (d.up_next || []).slice(0, 5);
    syncList($("next"), upcoming, function (t, i) { return t.title + "|" + (t.eta ? Math.round(t.eta) : "q" + i); }, function (t, i) {
      var li = el("li"); li.appendChild(el("span", "num", String(i + 1)));
      var m = el("div", "li-main"); m.appendChild(el("div", "li-title", t.title));
      var sub = [engineName(t.engine), t.bpm ? Math.round(t.bpm) + " BPM" : "", t.key || ""].filter(Boolean).join(" · ");
      m.appendChild(el("div", "li-sub", sub)); li.appendChild(m);
      li.appendChild(el("span", "badge", t.eta ? "in " + mmss(t.eta - now) : (t.by || "Queued")));
      return li;
    });
    $("next-empty").style.display = upcoming.length ? "none" : "";
    var rqs = (d.requests || []).slice(0, 5);
    syncList($("requests"), rqs, function (r) { return String(r.at); }, function (r) {
      var li = el("li"); var m = el("div", "li-main");
      m.appendChild(el("div", "li-title", "“" + r.text + "”"));
      li.appendChild(el("span", "kind", r.kind === "other" ? "ask" : r.kind)); li.appendChild(m);
      li.appendChild(el("span", "badge " + r.status.split(" ")[0], r.status));
      return li;
    });
    $("rq-empty").style.display = rqs.length ? "none" : "";
    var newest = rqs.reduce(function (a, r) { return Math.max(a, r.at || 0); }, 0);
    if (S.seenRq !== null && newest > S.seenRq) {
      var r = rqs.filter(function (x) { return x.at === newest; })[0];
      $("toast-text").textContent = r ? r.text : "";
      var tt = $("toast"); tt.classList.remove("go"); void tt.offsetWidth; tt.classList.add("go");
    }
    if (S.seenRq === null || newest > S.seenRq) S.seenRq = newest;
    var hist = (d.history || []).slice(0, 5);
    syncList($("history"), hist, function (t) { return t.title + "|" + Math.round(t.ended || 0); }, function (t) {
      var li = el("li"); var m = el("div", "li-main");
      m.appendChild(el("div", "h-title", t.title)); m.appendChild(el("div", "li-sub", engineName(t.engine)));
      li.appendChild(m); return li;
    });
    $("hist-empty").style.display = hist.length ? "none" : "";
    fitRows();
  }
  // The side bar is fixed height: a row that does not fit whole is hidden (with every row after it), never cut.
  function fitRows() {
    ["requests", "history"].forEach(function (id) {
      var ul = $(id), panel = ul.closest(".panel"), limit = panel.clientHeight - 16, cut = false;
      Array.prototype.forEach.call(ul.children, function (li) {
        li.style.display = "";
        if (!cut && li.offsetTop + li.offsetHeight > limit) cut = true;
        if (cut) li.style.display = "none";
      });
    });
  }

  /* ---------- the stream: hls.js (or native HLS) into an analyser; audible unless ?audio=0 or muted ---------- */
  var Player = {
    el: $("audio"), hls: null, ctx: null, an: null, gain: null, muted: !CFG.audible, started: false, fbuf: null, tbuf: null, live: false, lastT: -1, lastMove: 0,
    start: function () {
      if (!CFG.stream) return;
      var self = this, a = this.el, src = API + "live.m3u8";
      a.muted = false;                                     // the gain node decides what is heard
      if (window.Hls && window.Hls.isSupported()) {
        this.hls = new window.Hls({ liveSyncDurationCount: 3, manifestLoadingMaxRetry: 6, levelLoadingMaxRetry: 6, fragLoadingMaxRetry: 6 });
        this.hls.on(window.Hls.Events.ERROR, function (ev, d) { if (d && d.fatal) self.restart(); });
        this.hls.loadSource(src); this.hls.attachMedia(a);
      } else if (a.canPlayType("application/vnd.apple.mpegurl")) { a.src = src; }
      else return;
      var srcNode = null;
      try {
        var AC = window.AudioContext || window.webkitAudioContext;
        this.ctx = new AC();
        // build the downstream graph first: once the element is attached its audio only reaches the speakers via the graph
        var an = this.ctx.createAnalyser(); an.fftSize = 2048; an.smoothingTimeConstant = 0.78;
        var g = this.ctx.createGain(); g.gain.value = this.muted ? 0 : 1;
        an.connect(g); g.connect(this.ctx.destination);
        var fbuf = new Uint8Array(an.frequencyBinCount), tbuf = new Uint8Array(an.fftSize);
        srcNode = this.ctx.createMediaElementSource(a);
        srcNode.connect(an);
        this.an = an; this.gain = g; this.fbuf = fbuf; this.tbuf = tbuf;
      } catch (e) {
        // no Web Audio: the element plays directly and is muted itself. If it was already attached, route it straight out.
        this.an = null; this.gain = null; a.muted = this.muted;
        if (srcNode) { try { srcNode.disconnect(); srcNode.connect(this.ctx.destination); } catch (e2) {} }
      }
      // Autoplay with sound is usually blocked in a normal browser (OBS allows it). Then the button shows "audio off"
      // and only a click on it starts the sound; clicks elsewhere on the page do nothing.
      // started: audio has played once. Until then only the button (or autoplay on load) may start it, so the stall
      // watchdog and HLS recovery do not retry playback (an unrelated click could otherwise let a retry through).
      a.addEventListener("playing", function () { self.started = true; });
      ["playing", "play", "pause", "ended", "emptied"].forEach(function (ev) { a.addEventListener(ev, function () { self.sync(); }); });
      if (this.ctx) this.ctx.onstatechange = function () { self.sync(); };
      this.kick();
    },
    // audio is actually playing: the element runs and, with Web Audio, the context is not suspended
    playing: function () {
      return !!this.el && !this.el.paused && !this.el.ended && (!this.ctx || this.ctx.state === "running");
    },
    sync: function () { Mute.silent(CFG.stream && !this.playing()); },
    setMuted: function (m) {
      this.muted = !!m;
      if (this.gain) this.gain.gain.value = this.muted ? 0 : 1;
      else this.el.muted = this.muted;                     // direct-playback fallback
      Mute.show(this.muted);
    },
    kick: function () {
      var self = this, pr = this.el.play(), done = function () { self.sync(); };
      if (pr && pr.then) pr.then(done, done); else done();
      if (this.ctx && this.ctx.resume && this.ctx.state === "suspended") this.ctx.resume().then(done, done);
    },
    restart: function () {
      var self = this;
      if (this._rt) return;
      this._rt = setTimeout(function () {
        self._rt = null;
        try { if (self.hls) { self.hls.stopLoad(); self.hls.loadSource(API + "live.m3u8"); self.hls.startLoad(); } else self.el.load(); } catch (e) {}
        if (self.started) self.kick();
      }, 5000);
    },
    watchdog: function () {                              // a stalled live stream is restarted silently
      if (!CFG.stream || !this.el) return;
      if (!this.started) { this.live = false; return; }  // blocked at startup is not a stall: wait for the button
      var t = this.el.currentTime;
      if (t !== this.lastT) { this.lastT = t; this.lastMove = Date.now(); this.live = !this.el.paused; }
      else if (Date.now() - this.lastMove > 12000) { this.live = false; this.lastMove = Date.now(); this.restart(); }
    },
    programDate: function () {
      if (!this.live) return null;
      if (this.hls) return this.hls.playingDate ? this.hls.playingDate.getTime() / 1000 : null;
      // native HLS (Safari): EXT-X-PROGRAM-DATE-TIME of the stream start plus the media position
      var sd = this.el.getStartDate ? this.el.getStartDate() : null, t0 = sd ? sd.getTime() : NaN;
      return isFinite(t0) && t0 > 0 ? t0 / 1000 + this.el.currentTime : null;
    },
    // true when the analyser carries real signal (context running and not silent)
    sample: function () {
      if (!this.an || !this.ctx || this.ctx.state !== "running" || !this.live) return false;
      this.an.getByteFrequencyData(this.fbuf); this.an.getByteTimeDomainData(this.tbuf);
      var sum = 0; for (var i = 0; i < 64; i++) sum += this.fbuf[i];
      return sum > 64;
    }
  };

  /* ---------- canvases: background particles + beat pulse, bars + oscilloscope ---------- */
  var bg = $("bg"), bgx = bg.getContext("2d"), wv = $("wave"), wx = wv.getContext("2d");
  var DPR = Math.min(2, window.devicePixelRatio || 1);
  function sizeCanvases() {
    bg.width = Math.round(window.innerWidth * DPR); bg.height = Math.round(window.innerHeight * DPR);
    var r = wv.getBoundingClientRect();
    wv.width = Math.max(2, Math.round(r.width * DPR)); wv.height = Math.max(2, Math.round(r.height * DPR));
  }
  var BARS = 72, bars = new Float32Array(BARS), wave = new Float32Array(256);
  var FX = {
    parts: [], level: 0, beat: 0,
    init: function () {
      var n = CFG.calm ? 40 : 110;
      for (var i = 0; i < n; i++) this.parts.push(this.spawn(true));
    },
    spawn: function (any) {
      return { x: Math.random(), y: any ? Math.random() : 1.05, r: 0.6 + Math.random() * 2.4, v: 0.0004 + Math.random() * 0.0016,
               d: (Math.random() - 0.5) * 0.0006, h: Math.random() * 60 - 30, a: 0.25 + Math.random() * 0.6 };
    },
    burst: function () {
      if (CFG.calm) return;
      for (var i = 0; i < 60; i++) { var p = this.spawn(true); p.y = 0.45 + (Math.random() - 0.5) * 0.2; p.v = 0.004 + Math.random() * 0.01; p.d = (Math.random() - 0.5) * 0.02; p.life = 1; this.parts.push(p); }
    }
  };
  function synth(t, idle) {
    // A bpm-locked stand-in for the analyser, so the screen never looks dead.
    var beatT = (t * S.bpm / 60) % 1, env = Math.exp(-beatT * 5), half = Math.exp(-((t * S.bpm / 30) % 1) * 7) * 0.4;
    var amp = idle ? 0.18 : 0.55 + 0.45 * env;
    for (var i = 0; i < BARS; i++) {
      var f = i / BARS, base = (1 - f) * 0.85 + 0.15;
      var n = 0.5 + 0.5 * Math.sin(t * (1.3 + f * 4.1) + i * 1.7) * Math.sin(t * 0.7 + i * 0.33);
      bars[i] = Math.min(1, amp * base * (0.35 + 0.65 * n) + (i < 8 ? env * 0.35 : 0) + (i > 20 && i < 40 ? half * 0.3 : 0));
    }
    for (var j = 0; j < wave.length; j++) {
      var x = j / wave.length;
      wave[j] = amp * 0.6 * (Math.sin(x * 12.6 + t * 3.1) * 0.6 + Math.sin(x * 31 + t * 5.3) * 0.25 * env + Math.sin(x * 5 - t * 1.4) * 0.3);
    }
    return idle ? 0.1 : 0.3 + env * 0.7;
  }
  function fromAnalyser() {
    var fb = Player.fbuf, tb = Player.tbuf, n = fb.length, lvl = 0;
    for (var i = 0; i < BARS; i++) {                     // log-spaced bins
      var a = Math.floor(Math.pow(n * 0.7, i / BARS)), b = Math.max(a + 1, Math.floor(Math.pow(n * 0.7, (i + 1) / BARS)));
      var m = 0; for (var k = a; k < b; k++) m = Math.max(m, fb[k]);
      var v = m / 255; bars[i] = bars[i] * 0.45 + v * 0.55;
    }
    for (var j = 0; j < wave.length; j++) wave[j] = (tb[Math.floor(j * tb.length / wave.length)] - 128) / 128;
    for (var q = 0; q < 10; q++) lvl += fb[q];
    return Math.min(1, lvl / (10 * 210));
  }
  function draw(ts) {
    var t = ts / 1000, cur = pick(stationNow()).cur;
    var level = Player.sample() ? fromAnalyser() : synth(t, !cur);
    var rise = level > FX.level + 0.18;
    FX.level = FX.level * 0.8 + level * 0.2;
    if (rise) FX.beat = 1; else FX.beat *= 0.9;
    var hue = S.hue;
    // background
    var W = bg.width, H = bg.height;
    bgx.clearRect(0, 0, W, H);
    if (!CFG.transparent) {
      var g = bgx.createRadialGradient(W * 0.35, H * 0.4, 0, W * 0.5, H * 0.5, Math.max(W, H) * 0.75);
      g.addColorStop(0, "hsla(" + hue + ",80%," + (14 + FX.beat * (CFG.calm ? 2 : 8)) + "%,1)");
      g.addColorStop(0.55, "hsla(" + (hue + 40) + ",70%,6%,1)");
      g.addColorStop(1, "#05030b");
      bgx.fillStyle = g; bgx.fillRect(0, 0, W, H);
      // a slow perspective grid on the floor (the "game" look)
      bgx.save(); bgx.strokeStyle = "hsla(" + hue + ",90%,60%," + (0.07 + FX.beat * 0.08) + ")"; bgx.lineWidth = DPR;
      var hor = H * 0.62, off = CFG.calm ? 0 : (t * 0.25) % 1;
      for (var gi = 0; gi < 14; gi++) { var z = (gi + off) / 14, y = hor + (H - hor) * z * z; bgx.beginPath(); bgx.moveTo(0, y); bgx.lineTo(W, y); bgx.stroke(); }
      for (var gx = -12; gx <= 12; gx++) { bgx.beginPath(); bgx.moveTo(W / 2 + gx * W * 0.02, hor); bgx.lineTo(W / 2 + gx * W * 0.16, H); bgx.stroke(); }
      bgx.restore();
    }
    var speed = (CFG.calm ? 0.4 : 1) * (1 + FX.level * 2.5);
    for (var i = FX.parts.length - 1; i >= 0; i--) {
      var p = FX.parts[i];
      p.y -= p.v * speed; p.x += p.d;
      if (p.life !== undefined) { p.life -= 0.012; if (p.life <= 0) { FX.parts.splice(i, 1); continue; } }
      if (p.y < -0.05 || p.x < -0.05 || p.x > 1.05) { if (p.life !== undefined) { FX.parts.splice(i, 1); continue; } FX.parts[i] = FX.spawn(false); continue; }
      var rr = p.r * DPR * (1 + FX.beat * 0.8);
      bgx.fillStyle = "hsla(" + (hue + p.h) + ",95%,70%," + (p.a * (p.life !== undefined ? p.life : 1)) + ")";
      bgx.beginPath(); bgx.arc(p.x * W, p.y * H, rr, 0, 6.283); bgx.fill();
    }
    // bars + oscilloscope
    var w = wv.width, h = wv.height; wx.clearRect(0, 0, w, h);
    var bw = w / BARS, mid = h * 0.5;
    for (var b = 0; b < BARS; b++) {
      var v = bars[b], bh = Math.max(2 * DPR, v * h * 0.88);
      var gr = wx.createLinearGradient(0, mid - bh / 2, 0, mid + bh / 2);
      gr.addColorStop(0, "hsla(" + (hue + 60) + ",95%,65%,.9)"); gr.addColorStop(0.5, "hsla(" + hue + ",95%,62%,.95)"); gr.addColorStop(1, "hsla(" + (hue + 60) + ",95%,65%,.9)");
      wx.fillStyle = gr;
      wx.fillRect(b * bw + bw * 0.18, mid - bh / 2, bw * 0.64, bh);
    }
    wx.save();
    wx.lineWidth = 4 * DPR; wx.strokeStyle = "rgba(255,255,255,.92)"; wx.shadowColor = "hsl(" + hue + ",95%,65%)"; wx.shadowBlur = 18 * DPR;
    wx.beginPath();
    for (var s = 0; s < wave.length; s++) { var x = s / (wave.length - 1) * w, y = mid + wave[s] * h * 0.38; if (s) wx.lineTo(x, y); else wx.moveTo(x, y); }
    wx.stroke(); wx.restore();
  }

  /* ---------- the loop, capped at ?fps ---------- */
  var frameMs = 1000 / CFG.fps, lastFrame = 0, lastNow = 0;
  function loop(ts) {
    requestAnimationFrame(loop);
    if (ts - lastFrame < frameMs - 1) return;
    lastFrame = ts;
    draw(ts);
    if (ts - lastNow > 200) { lastNow = ts; renderNow(); }
  }

  /* ---------- audio button (no request). While audio is not playing it is a visible "audio off" button whose click
     starts the sound. While playing it is the local mute, visible only on hover, focus, or briefly after a tap. ---------- */
  var Mute = {
    btn: $("mute"), off: false,
    show: function (m) {                                   // the name stays "Mute"; aria-pressed says whether it is on
      if (!this.btn || this.off) return;
      this.btn.classList.toggle("muted", m);
      this.btn.setAttribute("aria-pressed", m ? "true" : "false");
      this.btn.title = m ? "Unmute" : "Mute";
    },
    silent: function (s) {                                 // s: audio is not playing; the button starts it
      if (!this.btn || s === this.off) return;
      this.off = s;
      body.classList.toggle("silent", s); this.btn.classList.toggle("silent", s);
      if (s) {
        this.btn.setAttribute("aria-label", "Start audio"); this.btn.removeAttribute("aria-pressed");
        this.btn.title = "Audio is off. Click to start";
      } else { this.btn.setAttribute("aria-label", "Mute"); this.show(Player.muted); }
    },
    init: function () {
      var self = this, b = this.btn, tapT = null;
      window.addEventListener("touchstart", function () {          // a tap shows the hover-only buttons for 3 s
        body.classList.add("tapped"); clearTimeout(tapT);
        tapT = setTimeout(function () { body.classList.remove("tapped"); }, 3000);
      }, { passive: true });
      if (!CFG.stream) { b.parentNode.removeChild(b); this.btn = null; return; }
      b.addEventListener("click", function () {
        if (self.off) Player.kick();       // "audio off": this click is the gesture that starts playback; mute is kept
        else Player.setMuted(!Player.muted);                      // playing: always does what it shows
      });
      this.show(Player.muted);
    }
  };

  window.addEventListener("resize", function () { fit(); fitRows(); });
  fit();
  FX.init();
  Mute.init();
  if (!CFG.chrome) { var nb = $("topanel"); if (nb) nb.parentNode.removeChild(nb); }   // ?chrome=0 (OBS): no panel button
  Player.start();
  setInterval(function () { Player.watchdog(); }, 1000);
  poll();
  requestAnimationFrame(loop);
  window.__onair = { state: S, cfg: CFG, player: Player, mute: Mute };   // read by the browser checks; display data only
})();
