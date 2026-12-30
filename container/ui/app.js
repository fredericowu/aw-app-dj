/* Agents FM operator window (card 06, slices A and B; layout from the approved UX-Proto, card 4345bf3b). No framework, no
   build step. Page, stream and JSON share one origin (the API host), so the workspace session cookie authenticates all of
   it and no token is handled here. The page holds no state the server does not have: it polls. No native dialogs (an
   iframe swallows them): Revoke, Delete, Remove and turning auto-clear on ask in an in-page <dialog> element. */
(function () {
  "use strict";
  var API = new URL("../", location.href).href;           // .../api/apps/dj/
  var $ = function (id) { return document.getElementById(id); };
  var $$ = function (sel) { return [].slice.call(document.querySelectorAll(sel)); };

  function h(tag, attrs) {
    var el = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "text") el.textContent = attrs[k];
      else if (k === "class") el.className = attrs[k];
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), attrs[k]);
      else el.setAttribute(k, attrs[k]);
    });
    for (var i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c == null) continue;
      el.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    }
    return el;
  }
  function pill(text, kind) { return h("span", { class: "pill " + (kind || ""), text: text }); }
  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }
  function esc(v) { return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function fmt(n) { return n == null || isNaN(n) ? "—" : Math.floor(n / 60) + ":" + String(Math.floor(n % 60)).padStart(2, "0"); }
  function errText(r) { return (r.data && (r.data.detail || r.data.error || r.data.reason)) || "error"; }

  var toastTimer = null;
  function toast(text) {
    clearTimeout(toastTimer); $("toast").textContent = text;
    toastTimer = setTimeout(function () { $("toast").textContent = ""; }, 3800);
  }
  /* in-page confirmation (a <dialog> element, not window.confirm: the window is an iframe) */
  function ask(heading, text, label, fn, danger) {
    var dlg = $("dialog");
    clear(dlg);
    dlg.appendChild(h("h2", { id: "modal-title", text: heading }));
    dlg.appendChild(h("p", { class: "muted", text: text }));
    dlg.appendChild(h("form", { method: "dialog", class: "row" },
      h("button", { value: "cancel", autofocus: "", text: "Cancel" }),
      h("button", { value: "confirm", class: danger === false ? "primary" : "dangerbtn", text: label })));
    dlg.returnValue = "cancel";
    dlg.onclose = function () { if (dlg.returnValue === "confirm") fn(); };
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
  }

  var connLost = 0;
  function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", credentials: "same-origin", headers: {} };
    if (opts.body !== undefined) { init.body = JSON.stringify(opts.body); init.headers["Content-Type"] = "application/json"; }
    return fetch(API + path, init).then(function (r) {
      connLost = 0; $("conn").hidden = true;
      return r.text().then(function (t) {
        var data = null;
        try { data = t ? JSON.parse(t) : null; } catch (e) { data = null; }
        return { ok: r.ok, status: r.status, data: data };
      });
    }, function (e) {
      if (++connLost >= 2) $("conn").hidden = false;
      throw e;
    });
  }

  /* ---------- state ---------- */
  var S = { jobs: {}, tools: [], notes: [], requests: [], chat: [], rqBase: 0, chatAfter: 0, dj: null, sent: {}, msg: null, station: null, np: [], songs: [], deleted: [], mirror: null, after: 0, events: [], sel: null, detail: null, tab: "onair",
            section: "Overview", mobileDetail: false, drafts: {}, dangerOpen: false, loaded: false, rotation: null, lineups: [] };

  /* decorative waveform bars (the prototype's), progress shown by colouring the bars already played */
  var BARS = 92;
  function waveHtml() {
    var s = "";
    for (var i = 0; i < BARS; i++) s += '<i style="height:' + Math.round(13 + 74 * Math.abs(Math.sin(i * 1.71) * Math.cos(i * 0.19))) + '%"></i>';
    return s;
  }
  function setWave(el, progress) {
    if (!el) return;
    if (!el.firstChild) el.innerHTML = waveHtml();
    var bars = el.children;
    for (var i = 0; i < bars.length; i++) bars[i].classList.toggle("past", i / BARS < progress);
  }

  /* ---------- player: one abstraction, two adapters (hls.js, native HLS in Safari) ---------- */
  var Player = {
    el: $("audio"), hls: null, mode: null, wanted: false, lastT: -1, lastMove: Date.now(), retry: null, state: "Stopped",
    supported: function () {
      if (window.Hls && window.Hls.isSupported()) return "hlsjs";
      if (this.el.canPlayType("application/vnd.apple.mpegurl")) return "native";
      return null;
    },
    start: function () {
      this.wanted = true;
      this.attach();
      this.setState("Connecting");
    },
    stop: function () {
      this.wanted = false;
      clearTimeout(this.retry);
      this.detach();
      this.el.pause();
      this.setState("Stopped");
    },
    detach: function () {
      if (this.hls) { try { this.hls.destroy(); } catch (e) {} this.hls = null; }
      this.el.removeAttribute("src");
      try { this.el.load(); } catch (e) {}
    },
    attach: function () {
      var self = this, src = API + "live.m3u8";
      clearTimeout(this.retry);
      this.detach();
      this.mode = this.supported();
      this.lastT = -1; this.lastMove = Date.now();
      if (this.mode === "hlsjs") {
        var hls = this.hls = new window.Hls({ liveSyncDurationCount: 3, manifestLoadingMaxRetry: 2, levelLoadingMaxRetry: 2, fragLoadingMaxRetry: 3 });
        hls.on(window.Hls.Events.ERROR, function (ev, d) {
          if (!d.fatal) return;
          if (d.type === window.Hls.ErrorTypes.MEDIA_ERROR && !self._recovered) { self._recovered = true; hls.recoverMediaError(); return; }
          self.reattachSoon();
        });
        hls.on(window.Hls.Events.FRAG_CHANGED, function () { self._recovered = false; });
        hls.loadSource(src);
        hls.attachMedia(this.el);
      } else if (this.mode === "native") {
        this.el.src = src;
      } else {
        this.setState("This browser cannot play HLS. Use the playlist link in a player such as VLC.");
        return;
      }
      var p = this.el.play();
      if (p && p.catch) p.catch(function (e) {
        if (e && e.name === "NotAllowedError") self.setState("Press Listen to start audio");
      });
    },
    reattachSoon: function () {
      var self = this;
      if (!this.wanted) return;
      this.setState("Reconnecting");
      clearTimeout(this.retry);
      this.retry = setTimeout(function () { if (self.wanted) self.attach(); }, 3000);
    },
    /* The programme date (epoch seconds, station clock) of the sample being heard now, or null. */
    programDate: function () {
      if (!this.wanted || this.el.paused) return null;
      if (this.mode === "hlsjs" && this.hls && this.hls.playingDate) {
        var t = this.hls.playingDate.getTime();
        return isNaN(t) ? null : t / 1000;
      }
      if (this.mode === "native" && typeof this.el.getStartDate === "function") {
        var d = this.el.getStartDate().getTime();
        return isNaN(d) ? null : d / 1000 + this.el.currentTime;
      }
      return null;
    },
    setState: function (s) { this.state = s; $("player-state").textContent = s; },
    watchdog: function () {
      if (!this.wanted) return;
      var el = this.el, now = Date.now();
      if (el.currentTime !== this.lastT) { this.lastT = el.currentTime; this.lastMove = now; }
      var quiet = S.station && S.station.state === "standby";
      if (!el.paused && now - this.lastMove < 4000) this.setState(quiet ? "Connected, the station is silent (nothing cleared)" : "Playing");
      else if (el.paused && this.state.indexOf("Playing") === 0) this.setState("Paused");
      // Nothing moved for 20 s while we want sound (station restart, empty playlist): rebuild the player.
      if (now - this.lastMove > 20000) { this.lastMove = now; this.reattachSoon(); }
      else if (!el.paused && now - this.lastMove >= 4000 && this.state === "Playing") this.setState("Buffering");
    }
  };

  /* ---------- On Air ---------- */
  function fmtTitle(e) { return e.title || e.song_id; }
  function stationLabel(st) {
    if (!st) return ["Loading", "warn"];
    return st.state === "on_air" ? ["On air", "good"] : st.state === "standby" ? ["Standby", "warn"] : [st.state.charAt(0).toUpperCase() + st.state.slice(1), "warn"];
  }

  /* header: station state + what is on air, on every tab */
  function renderLive() {
    var st = S.station, lab = stationLabel(st), p = $("live-pill");
    p.textContent = lab[0]; p.className = "pill " + lab[1];
    $("live-title").textContent = st && st.current ? fmtTitle(st.current) : st ? "Nothing on air" : "";
  }

  function renderNow() {
    var st = S.station, pd = Player.programDate(), entries = S.np || [];
    var title = $("now-title"), sub = $("now-sub"), eb = $("hero-eyebrow"), entry = null, at = null;
    if (pd != null) {
      var live = entries.filter(function (e) { return e.start <= pd && pd < e.end; });
      eb.textContent = "Now in your speakers";
      if (live.length >= 2) {
        title.textContent = fmtTitle(live[0]) + " → " + fmtTitle(live[live.length - 1]); sub.textContent = "crossfading";
        entry = live[live.length - 1];
      } else if (live.length === 1) {
        entry = live[0]; title.textContent = fmtTitle(entry); sub.textContent = (entry.engine || "") + " · r" + entry.revision;
      } else {
        title.textContent = "Waiting for the first title…"; sub.textContent = "The stream reaches your speakers about 15 seconds after the station clock.";
      }
      at = pd;
    } else if (st && st.current) {
      entry = st.current; at = Date.now() / 1000;
      eb.textContent = "On air now";
      title.textContent = fmtTitle(entry);
      sub.textContent = (entry.engine || "") + " · r" + entry.revision + " · press Listen to hear it, about 15 seconds later";
    } else {
      eb.textContent = "Station standby";
      title.textContent = st ? (st.state === "standby" ? "Nothing cleared to air" : "Station is " + st.state) : "Loading…";
      sub.textContent = st && st.state === "standby" ? "Open Library, render a preview and clear a revision to start the station." : "";
    }
    var dur = entry ? entry.end - entry.start : 0, pos = entry ? Math.max(0, Math.min(dur, at - entry.start)) : 0;
    setWave($("hero-wave"), dur > 0 ? pos / dur : 0);
    $("live-time").textContent = entry && dur > 0 ? fmt(pos) + " / " + fmt(dur) : "";
    fbTarget(pd != null && entry && !(live2(pd, entries) >= 2) ? entry : null, pd != null && live2(pd, entries) >= 2 ? "Crossfading: rate it once one track is playing." : "Press Listen to rate what you hear.");
  }

  /* ---- like / dislike the track being HEARD (player programme date), whole-revision labels via the editor's endpoint ---- */
  function live2(pd, entries) { return entries.filter(function (e) { return e.start <= pd && pd < e.end; }).length; }
  var FB = { key: null, sid: null, rev: null, me: null, labels: [], busy: false, hint: "" };
  function fbUrl(sid, rev) { return "library/songs/" + encodeURIComponent(sid) + "/revisions/" + rev; }
  function fbMine() {
    var gone = {}, mine = null;
    FB.labels.forEach(function (l) { if (l.action === "retract") gone[l.ref] = true; });
    FB.labels.forEach(function (l) { if (l.action === "label" && l.scope === "revision" && !gone[l.id] && l.by === FB.me) mine = l; });
    return mine;
  }
  function fbPaint() {
    var m = fbMine(), on = !!FB.key && !FB.busy && FB.me != null;
    $("fb-like").disabled = $("fb-dislike").disabled = !on;
    $("fb-like").setAttribute("aria-pressed", String(!!m && m.verdict === "like"));
    $("fb-dislike").setAttribute("aria-pressed", String(!!m && m.verdict === "dislike"));
    $("fb-like").setAttribute("aria-label", FB.key ? "Like " + FB.title : "Like"); $("fb-dislike").setAttribute("aria-label", FB.key ? "Dislike " + FB.title : "Dislike");
    var msg = FB.err || (FB.key ? (m ? "You " + m.verdict + "d " + FB.title + " r" + FB.rev : "Rate " + FB.title + " r" + FB.rev) : FB.hint);
    if ($("fb-msg").textContent !== msg) $("fb-msg").textContent = msg;
  }
  function fbLoad(key) {
    return api(fbUrl(FB.sid, FB.rev)).then(function (r) {
      if (FB.key !== key) return;
      if (r.ok && r.data) { FB.labels = r.data.feedback || []; FB.me = r.data.me || null; FB.err = FB.me ? "" : "Sign in as a person to rate."; } else FB.err = "Could not load feedback (" + r.status + ")";
      fbPaint();
    }, function () { if (FB.key === key) { FB.err = "Could not load feedback"; fbPaint(); } });
  }
  function fbTarget(entry, hint) {
    var key = entry && entry.song_id != null ? entry.song_id + "#" + entry.revision : null;
    FB.hint = hint;
    if (key === FB.key) { if (!key) fbPaint(); return; }
    FB.key = key; FB.labels = []; FB.err = ""; FB.busy = false;
    if (key) { FB.sid = entry.song_id; FB.rev = entry.revision; FB.title = fmtTitle(entry); fbPaint(); fbLoad(key); } else fbPaint();
  }
  function fbClick(verdict) {
    if (!FB.key || FB.busy) return;
    var key = FB.key, m = fbMine(), url = fbUrl(FB.sid, FB.rev) + "/feedback", steps = [];
    if (m) steps.push({ retract: m.id });
    if (!m || m.verdict !== verdict) steps.push({ verdict: verdict });
    FB.busy = true; FB.err = ""; fbPaint();
    steps.reduce(function (p, body) {
      return p.then(function (ok) { return ok ? api(url, { method: "POST", body: body }).then(function (r) { if (!r.ok) FB.err = "Refused (" + r.status + "): " + errText(r); return r.ok; }) : false; });
    }, Promise.resolve(true)).catch(function () { FB.err = "Could not save"; }).then(function () {
      FB.busy = false;
      if (FB.key === key) return fbLoad(key);
    });
  }
  $("fb-like").addEventListener("click", function () { fbClick("like"); });
  $("fb-dislike").addEventListener("click", function () { fbClick("dislike"); });

  function onStation(it) {
    var st = S.station; if (!st) return false;
    return [st.current, st.next].concat(st.queue || []).some(function (q) {
      return q && q.song_id === it && (!q.state || q.state === "queued" || q.state === "locked");
    });
  }

  function renderStation() {
    var st = S.station;
    $("standby").hidden = !(st && st.state === "standby");
    $("next").textContent = "Next · " + (st && st.next ? fmtTitle(st.next) + (st.next.locked ? " (locked in)" : "") : "nothing queued");
    var items = (st && st.queue) || [], queued = items.filter(function (q) { return q.state === "queued"; });
    $$(".queue-list").forEach(function (box) {
      clear(box);
      items.forEach(function (it) {
        var kind = it.state === "failed" || it.state === "dropped" ? "bad" : it.locked || it.state === "locked" ? "good" : "";
        var right = h("div", { class: "row queue-actions" }, pill(it.state === "locked" ? "locked in" : it.state, kind));
        var qi = queued.indexOf(it);
        if (box.dataset.reorder && qi >= 0 && queued.length > 1) {
          var up = h("button", { class: "quiet", text: "↑", "aria-label": "Move " + fmtTitle(it) + " up", onclick: function () { moveItem(it.id, qi - 1); } });
          var dn = h("button", { class: "quiet", text: "↓", "aria-label": "Move " + fmtTitle(it) + " down", onclick: function () { moveItem(it.id, qi + 1); } });
          up.disabled = qi === 0; dn.disabled = qi === queued.length - 1;
          right.appendChild(up); right.appendChild(dn);
        }
        if (it.state === "queued") right.appendChild(h("button", { class: "quiet", text: "Remove", "aria-label": "Remove " + fmtTitle(it) + " from the queue",
          onclick: function () { ask("Remove from queue?", fmtTitle(it) + " r" + it.revision + " leaves the queue. The song stays in Library.", "Remove", function () { removeItem(it.id); }); } }));
        box.appendChild(h("div", { class: "row spread listitem" },
          h("div", { class: "inline" }, h("div", {}, h("strong", { text: fmtTitle(it) }), h("br"),
            h("small", { text: "r" + it.revision + (it.reason ? " · " + it.reason : "") }))), right));
      });
      if (!items.length) box.appendChild(h("p", { class: "muted listitem", text: "The queue is empty. The station rotates through cleared songs." }));
    });
    $("rotation").textContent = st ? (st.rotation_size ? st.rotation_size + " cleared revision" + (st.rotation_size === 1 ? "" : "s") +
      " in rotation. The station plays them in turn whenever the queue is empty." : "Nothing in rotation yet: clear a revision in Library.") : "Loading…";
    renderLive(); renderDjStation(); renderLineups();
  }

  /* reorder: operator only (an API key gets 403); the new order shows on the next station poll */
  function moveItem(id, to) {
    api("queue/" + id + "/move", { method: "POST", body: { to: to } }).then(function (r) {
      toast(r.ok ? "Queue order updated" : "Could not move: " + errText(r));
      pollStation(); pollActivity();
    });
  }

  /* ---------- Rotation: what the station plays when the queue is empty; an operator can take a song out ---------- */
  function renderRotation() {
    var v = S.rotation, key = JSON.stringify(v);
    if (!v || $("rotation-list").dataset.key === key) return;          // unchanged: keep focus on the buttons
    $("rotation-list").dataset.key = key;
    var list = clear($("rotation-list")), ex = clear($("excluded"));
    var bySong = {};
    v.rotation.forEach(function (x) { (bySong[x.song_id] = bySong[x.song_id] || []).push(x); });
    Object.keys(bySong).forEach(function (sid) {
      var revs = bySong[sid], t = revs[0].title || sid;
      list.appendChild(h("div", { class: "row spread listitem" },
        h("div", {}, h("strong", { text: t }), h("br"), h("small", { text: (revs[0].engine || "") + " · " + revs.map(function (x) { return "r" + x.revision; }).join(", ") })),
        h("button", { class: "quiet", text: "Take out", "aria-label": "Take " + t + " out of rotation",
          onclick: function () { ask("Take " + t + " out of rotation?", "The station stops picking it when the queue is empty. It stays cleared, nothing is deleted, and you can still queue it by hand or put it back.", "Take out", function () { setRotation(sid, false); }, false); } })));
    });
    if (!v.rotation.length) list.appendChild(h("p", { class: "muted listitem", text: "Nothing in rotation." }));
    $("excluded-count").textContent = v.excluded.length;
    v.excluded.forEach(function (x) {
      ex.appendChild(h("div", { class: "row spread listitem" },
        h("div", {}, h("strong", { text: x.title || x.song_id }), h("br"), h("small", { text: (x.by ? "by " + x.by + " · " : "") + (x.at || "").replace("T", " ") })),
        h("button", { class: "quiet", text: "Put back", "aria-label": "Put " + (x.title || x.song_id) + " back in rotation", onclick: function () { setRotation(x.song_id, true); } })));
    });
    if (!v.excluded.length) ex.appendChild(h("p", { class: "muted small", text: "Every cleared song is in rotation." }));
  }
  function setRotation(sid, include) {
    api("station/rotation", { method: "POST", body: { song_id: sid, include: include } }).then(function (r) {
      toast(r.ok ? (include ? "Back in rotation" : "Taken out of rotation") : "Refused: " + errText(r));
      setTimeout(function () { pollRotation(); pollLibrary(); }, 1200);   // the station refreshes its rotation on its next step
    });
  }

  /* ---------- Lineups: saved sets of revisions; queueing one only adds its cleared entries ---------- */
  function renderLineups() {
    var sel = $("lineups"), keep = sel.value, key = JSON.stringify(S.lineups);
    if (sel.dataset.key !== key) {
      sel.dataset.key = key; clear(sel);
      S.lineups.forEach(function (l) { sel.appendChild(h("option", { value: l.slug, text: l.name + " · " + l.entries.length + " track" + (l.entries.length === 1 ? "" : "s") })); });
      if (!S.lineups.length) sel.appendChild(h("option", { value: "", text: "No saved lineups" }));
      sel.value = keep; if (sel.selectedIndex < 0) sel.selectedIndex = 0;
    }
    var l = lineupOf(sel.value);
    sel.disabled = $("lineup-queue").disabled = !l;
    $("lineup-info").textContent = l ? l.entries.map(function (e) { return (e.title || e.song_id) + " r" + e.revision + (e.deleted ? " (deleted)" : e.cleared ? "" : " (not cleared, skipped)"); }).join(" → ") : "";
    var queued = ((S.station && S.station.queue) || []).filter(function (q) { return q.state === "queued"; });
    $("lineup-save").disabled = !queued.length;
    $("lineup-save").title = queued.length ? "" : "The queue is empty";
  }
  function lineupOf(slug) { return S.lineups.filter(function (l) { return l.slug === slug; })[0]; }
  function slugify(t) { return String(t).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "lineup"; }
  function queueLineup() {
    var l = lineupOf($("lineups").value); if (!l) return;
    var ok = l.entries.filter(function (e) { return e.cleared && !e.deleted; }).length;
    ask("Queue " + l.name + "?", ok + " of " + l.entries.length + " tracks are cleared and go to the end of the live queue. Uncleared entries are skipped.", "Queue lineup", function () {
      api("queue/lineup", { method: "POST", body: { slug: l.slug } }).then(function (r) {
        toast(r.ok ? "Queued " + r.data.queued.length + (r.data.skipped.length ? ", skipped " + r.data.skipped.length : "") : "Refused: " + errText(r));
        pollStation(); pollActivity();
      });
    }, false);
  }
  function saveLineup() {
    var name = $("lineup-name").value.trim(), msg = $("lineup-msg");
    var queued = ((S.station && S.station.queue) || []).filter(function (q) { return q.state === "queued"; });
    if (!name) { msg.textContent = "Enter a name for the lineup."; $("lineup-name").focus(); return; }
    if (!queued.length) { msg.textContent = "The queue is empty."; return; }
    var slug = slugify(name), body = { slug: slug, name: name, entries: queued.map(function (q) { return { song_id: q.song_id, revision: q.revision, crossfade_s: q.crossfade_s }; }) };
    var save = function () {
      api("lineups", { method: "POST", body: body }).then(function (r) {
        msg.textContent = r.ok ? "Saved " + name + " (" + body.entries.length + " tracks)." : "Not saved: " + errText(r);
        if (r.ok) { $("lineup-name").value = ""; pollLineups().then(function () { $("lineups").value = slug; renderLineups(); }); }
      });
    };
    if (lineupOf(slug)) ask("Replace " + lineupOf(slug).name + "?", "The saved lineup is replaced by the " + body.entries.length + " tracks queued now.", "Replace lineup", save, false);
    else save();
  }

  function removeItem(id) {
    api("queue/" + id, { method: "DELETE" }).then(function (r) {
      toast(r.ok ? "Removed from queue" : "Could not remove: " + errText(r));
      pollStation(); pollActivity();
    });
  }

  /* the "play next / add to end" form, one per Queue box */
  function clearedOptions() {
    var out = [];
    S.songs.forEach(function (s) { s.revisions.forEach(function (r) { if (r.cleared) out.push([s.id + "|" + r.revision, (s.title || s.id) + " · r" + r.revision]); }); });
    return out;
  }
  function renderPick() {
    var opts = clearedOptions(), key = JSON.stringify(opts);
    $$(".pick-form").forEach(function (box, i) {
      if (box.dataset.key === key) return;
      var old = box.querySelector("select"), keep = old ? old.value : "";
      box.dataset.key = key; clear(box);
      var id = "pick-" + i, sel = h("select", { id: id });
      opts.forEach(function (o) { sel.appendChild(h("option", { value: o[0], text: o[1] })); });
      if (!opts.length) sel.appendChild(h("option", { value: "", text: "No cleared revisions" }));
      sel.value = keep; if (sel.selectedIndex < 0) sel.selectedIndex = 0;
      sel.disabled = !opts.length;
      var nx = h("button", { class: "primary", text: "Play next", onclick: function () { enqueue(sel.value, "next"); } });
      var end = h("button", { class: "quiet", text: "Add to end", onclick: function () { enqueue(sel.value, "end"); } });
      nx.disabled = end.disabled = !opts.length;
      box.appendChild(h("div", { class: "form" }, h("label", { for: id, text: "Cleared revision" }), sel, h("div", { class: "row" }, nx, end)));
    });
  }

  function enqueue(value, position) {
    var v = String(value || "").split("|");
    if (v.length !== 2) return;
    api("queue", { method: "POST", body: { song_id: v[0], revision: parseInt(v[1], 10), position: position } }).then(function (r) {
      toast(r.ok ? (position === "next" ? "Scheduled to play next" : "Added to queue") : "Refused: " + errText(r));
      pollStation(); pollActivity();
    });
  }

  function renderActivity() {
    var evs = S.events.slice(-40).reverse();
    $$(".activity-list").forEach(function (box) {
      clear(box);
      evs.forEach(function (e) {
        var d = e.detail && typeof e.detail === "object" ? Object.keys(e.detail).map(function (k) { return k + "=" + e.detail[k]; }).join(" ") : (e.detail || "");
        var when = e.at ? new Date(e.at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
        box.appendChild(h("div", { class: "listitem" }, h("small", { text: when }), "  ",
          h("strong", { text: String(e.kind || "").replace(/_/g, " ") }), e.song_id ? " · " + songTitle(e.song_id) : "", d ? h("span", { class: "muted", text: " · " + d }) : null));
      });
      if (!evs.length) box.appendChild(h("p", { class: "muted", text: "No activity yet." }));
    });
  }

  /* ---------- Library ---------- */
  /* render state of a revision: queued, running, rendered (checks passed), failed (reason) or none */
  function renderOf(r) { return r.render || { state: r.rendered ? "rendered" : "none" }; }
  var RENDER_LABEL = { queued: "Render queued", running: "Rendering", rendered: "Rendered", failed: "Render failed", none: "Not rendered" };
  function clearLabel(r) { return r.cleared ? (r.auto_cleared ? "Auto-cleared" : "Cleared") : r.revoked ? "Revoked" : "Not cleared"; }
  /* the part of a failure that says what went wrong: the limit that stopped it, else the last line (a traceback ends with the error) */
  function whyShort(x) {
    if (x.limit_hit) return x.limit_hit;
    var parts = String(x.reason || "unknown").split(/[\n|]/).map(function (t) { return t.trim(); }).filter(Boolean);
    return parts.length ? parts[parts.length - 1] : "unknown";
  }
  function statusOf(r) {
    var rs = renderOf(r).state;
    var why = rs === "failed" ? whyShort(renderOf(r)) : "";
    if (why.length > 48) why = why.slice(0, 47) + "…";
    return [clearLabel(r) + " · " + (RENDER_LABEL[rs] || rs) + (why ? " (" + why + ")" : ""), rs === "failed" ? "bad" : r.cleared ? "good" : "warn"];
  }
  function statusHtml(r) { var s = statusOf(r); return '<span class="status ' + s[1] + '">' + esc(s[0]) + "</span>"; }
  function renderLine(x) {
    if (x.state === "rendered") {
      var c = x.checks || {};
      return "Rendered, checks passed" + (c.duration_s != null ? " · " + Number(c.duration_s).toFixed(1) + " s" : "") +
        (c.loudness_lufs != null ? " · " + Number(c.loudness_lufs).toFixed(1) + " LUFS" : "");
    }
    if (x.state === "queued") return "Render queued" + (x.requested_by && x.requested_by.indexOf("auto") === 0 ? " (automatic)" : "") + "…";
    if (x.state === "running") return "Rendering…";
    if (x.state === "failed") return "Render failed: " + (x.reason || "unknown") + (x.limit_hit ? " (" + x.limit_hit + ")" : "");
    return "Not rendered yet. A successful render is needed to preview and clear this revision.";
  }
  function newest(s) { return s.revisions.reduce(function (m, r) { return r.created_at && r.created_at > m ? r.created_at : m; }, ""); }
  function rows() {
    var t = $("f-text").value.trim().toLowerCase(), en = $("f-engine").value, fc = $("f-clear").value, fr = $("f-render").value, so = $("f-sort").value;
    var list = S.songs.filter(function (s) {
      return (!t || (s.id + " " + (s.title || "")).toLowerCase().indexOf(t) >= 0) && (!en || s.engine === en);
    });
    if (so === "title") list = list.slice().sort(function (a, b) { return (a.title || a.id).localeCompare(b.title || b.id); });
    if (so === "recent") list = list.slice().sort(function (a, b) { return newest(b).localeCompare(newest(a)); });
    var out = [];
    list.forEach(function (s) {
      s.revisions.forEach(function (r) {
        var rs = renderOf(r).state;
        if (fc && (fc === "yes") !== !!r.cleared) return;
        if (fr && (fr === "rendering" ? !(rs === "queued" || rs === "running") : rs !== fr)) return;
        out.push([s, r]);
      });
    });
    return out;
  }
  function renderSongs() {
    var engines = {};
    S.songs.forEach(function (s) { engines[s.engine] = 1; });
    var fe = $("f-engine"), cur = fe.value;
    if (fe.options.length !== Object.keys(engines).length + 1) {
      clear(fe); fe.appendChild(h("option", { value: "", text: "All engines" }));
      Object.keys(engines).sort().forEach(function (e) { fe.appendChild(h("option", { value: e, text: e })); });
      fe.value = cur;
    }
    var box = $("songs"), list = rows(), scroll = box.scrollTop, focused = document.activeElement && document.activeElement.classList.contains("track") ? document.activeElement.dataset.key : null;
    var seen = {};
    list.forEach(function (x) { seen[x[0].id] = 1; });
    $("count").textContent = Object.keys(seen).length + " songs";
    if (!list.length) {
      box.innerHTML = '<div class="pad"><h3>No matching songs</h3><p class="muted">Try another title or reset your filters.</p><button type="button" id="f-reset">Reset filters</button></div>';
      return;
    }
    box.innerHTML = list.map(function (x) {
      var s = x[0], r = x[1], c = renderOf(r).checks || {}, on = S.sel && S.sel.sid === s.id && S.sel.rev === r.revision;
      var fail = renderOf(r).state === "failed" ? ' title="' + esc(renderLine(renderOf(r))) + '"' : ' title="' + esc(s.title || s.id) + '"';
      return '<button type="button" class="track" data-song="' + esc(s.id) + '" data-rev="' + r.revision + '" data-key="' + esc(s.id + "/" + r.revision) + '" aria-current="' + on + '"' + fail + '>' +
        '<span><strong>' + esc(s.title || s.id) + '</strong><small><span class="engine">' + esc(s.engine || "?") + '</span> · r' + r.revision +
        (s.archived ? " · archived" : "") + (r.pending_manual && S.autoClear && S.autoClear.enabled ? " · needs manual clear" : "") + '</small></span>' +
        '<span>' + statusHtml(r) + (r.scorecard ? ' <small class="' + (r.scorecard.gates_pass ? "" : "bad") + '" title="Scorecard score">' + r.scorecard.score + '</small>' : "") +
        (r.rating && r.rating.count ? ' <small title="Average rating">★' + Number(r.rating.avg).toFixed(1) + '</small>' : "") + '</span><span class="time">' + fmt(r.duration_s != null ? r.duration_s : c.duration_s) + '</span></button>';
    }).join("");
    box.scrollTop = scroll;
    if (focused) { var f = box.querySelector('[data-key="' + focused.replace(/"/g, "") + '"]'); if (f) f.focus({ preventScroll: true }); }
  }
  /* library-wide render counts (one number per current revision of each live song) and the Render all action */
  function renderBar() {
    var n = { rendered: 0, none: 0, failed: 0, rendering: 0 }, bad = [];
    S.songs.forEach(function (s) {
      var r = s.revisions.filter(function (v) { return v.revision === s.current_revision; })[0]; if (!r || s.archived) return;
      var st = renderOf(r).state; st = st === "queued" || st === "running" ? "rendering" : st;
      n[st] = (n[st] || 0) + 1;
      if (st === "failed") bad.push(s.id + " r" + r.revision + ": " + whyShort(renderOf(r)));
    });
    $("rb-counts").textContent = n.rendered + " rendered · " + n.none + " not rendered · " + n.failed + " failed" + (n.rendering ? " · " + n.rendering + " rendering" : "");
    $("rb-counts").title = bad.join("\n");
    $("render-all").disabled = !!S.renderAllBusy;
  }
  function renderAll() {
    S.renderAllBusy = true; renderBar(); $("rb-msg").textContent = "Queueing renders…";
    return api("library/render-missing", { method: "POST", body: {} }).then(function (r) {
      S.renderAllBusy = false;
      if (!r.ok) { $("rb-msg").textContent = "Could not queue renders (" + r.status + ")"; renderBar(); return; }
      $("rb-msg").textContent = (r.data.queued ? "Queued " + r.data.queued + " render" + (r.data.queued === 1 ? "" : "s") + ". They run one after another."
        : "Nothing to render: every playable revision is rendered or already queued.") + (r.data.cap_warning ? " Warning: " + r.data.cap_warning + "." : "");
      toast(r.data.queued ? "Render all started" : "Nothing to render"); return pollLibrary();
    }, function () { S.renderAllBusy = false; $("rb-msg").textContent = "Connection lost"; renderBar(); });
  }
  /* auto-clear: an operator switch, off by default; turning it on asks first */
  /* read-only taste profile: counts per engine, tempo, key and element from stars and likes; only a signed-in person gets it */
  function renderTaste() {
    var t = S.taste, box = $("taste"), body = $("taste-body");
    box.hidden = !t;
    if (!t) return;
    $("taste-sum").textContent = t.enough ? "Taste profile · " + t.votes + " votes: " + t.liked + " liked, " + t.disliked + " disliked" : "Taste profile · not enough data yet";
    var key = JSON.stringify(t);
    if (body.dataset.key === key) return;
    body.dataset.key = key; body.textContent = "";
    if (!t.enough) {
      body.appendChild(h("p", { class: "muted", text: "Not enough data yet: " + t.votes + " of " + t.min_votes + " votes. Rate revisions with stars or like/dislike in Library." }));
      return;
    }
    [["engine", "Engine"], ["tempo", "Tempo (measured)"], ["key", "Key (measured)"], ["element", "Element"]].forEach(function (d) {
      var rows = t[d[0]] || [];
      if (!rows.length) return;
      body.appendChild(h("h3", { text: d[1] }));
      var ul = h("ul", {});
      rows.forEach(function (r) { ul.appendChild(h("li", { text: r.value + ": " + r.liked + " liked, " + r.disliked + " disliked" + (r.neutral ? ", " + r.neutral + " neutral" : "") })); });
      body.appendChild(ul);
    });
    body.appendChild(h("p", { class: "muted", text: t.how }));
  }
  function renderAutoClear() {
    var a = S.autoClear, btn = $("ac-btn");
    $("autoclear").hidden = !a;          // the server sends it only to a signed-in person
    if (!a) return;
    btn.textContent = a.enabled ? "● ON" : "○ OFF";
    btn.setAttribute("aria-checked", a.enabled ? "true" : "false");
    btn.style.color = a.enabled ? "var(--green)" : "var(--sub)";
    if (document.activeElement !== $("ac-scope")) $("ac-scope").value = a.scope;
    var n = a.pending_manual, p = $("ac-pending");
    p.textContent = n + " pending manual clear" + (n === 1 ? "" : "s"); p.className = "pill " + (n ? "warn" : "");
  }
  function setAutoClear(body) {
    api("library/auto-clear", { method: "POST", body: body }).then(function (r) {
      var m = $("ac-msg");
      m.className = "msg small " + (r.ok ? "ok" : "bad");
      m.textContent = r.ok ? "Saved: auto-clear " + (r.data.enabled ? "on" : "off") + ", scope " + r.data.scope + "." :
        "Refused (" + r.status + "): " + ((r.data && r.data.error) || "error");
      pollLibrary();
    });
  }
  function renderMirror() {
    var m = S.mirror;
    $("mirror").textContent = !m ? "Mirror status unavailable" :
      "Mirror · " + (m.remote_configured ? m.state + (m.unpushed_commits ? ", " + m.unpushed_commits + " unpushed" : "") +
        (m.last_ok_at ? ", last push ok" : "") : "Local only") + (m.remote_configured && m.detail ? " (" + m.detail + ")" : "");
  }

  function select(sid, rev, section) {
    if (!S.sel || S.sel.sid !== sid || S.sel.rev !== rev) stopPreview();
    S.msg = null; S.sel = { sid: sid, rev: rev }; S.detail = null; S.section = section || "Overview"; S.mobileDetail = true;
    $("detail").dataset.key = "";
    $("library-wrap").classList.add("show-detail");
    renderSongs(); renderDetail(); loadDetail();
  }
  function loadDetail() {
    if (!S.sel) return;
    var sel = S.sel;
    api("library/songs/" + encodeURIComponent(sel.sid) + "/revisions/" + sel.rev).then(function (r) {
      if (!S.sel || S.sel.sid !== sel.sid || S.sel.rev !== sel.rev) return;
      S.detail = r.ok ? r.data : null; if (r.ok) pvSync(sel.sid, sel.rev, r.data.render_token); renderDetail(r.ok ? null : "Could not load this revision (" + r.status + ")");
    }, function () {});
  }
  function fact(name, value) { return '<div class="fact"><small>' + esc(name) + '</small><strong>' + esc(value == null || value === "" ? "—" : value) + "</strong></div>"; }
  function who(a) { return !a ? "Unknown" : a.slug ? a.slug + " (" + a.kind + ")" : a.kind || "Unknown"; }
  function songRow(sid) { return S.songs.filter(function (x) { return x.id === sid; })[0]; }

  /* preview: one shared <audio> outside the detail pane, so re-drawing the pane never stops a preview */
  var PV = { audio: new Audio(), key: null, tok: "" };
  PV.audio.preload = "none";
  /* the editor's "Try it" player: its own element, never PV (Library and saved-revision Play) and never RP (DJ results) */
  var TRY = { audio: new Audio(), id: null, timer: null, seq: 0, dur: 0 };
  TRY.audio.preload = "none";
  /* ONE seek control for every on-demand player (Library sample, song editor, request/chat results): a native range input, so it is
     keyboard operable (arrows, Home/End, PgUp/PgDn) and draggable, plus an "elapsed / total" label. The live radio stream is HLS with no
     fixed length and is deliberately not seekable. */
  function seekInput(id, label, cls, key) {
    var a = { type: "range", min: "0", max: "1", step: "1", value: "0", disabled: "", "aria-label": label, class: "seek" + (cls ? " " + cls : "") };
    if (id) a.id = id;
    if (key) a["data-key"] = key;
    return h("input", a);
  }
  function seekSync(seek, timeEl, audio, mine, fallbackDur) {
    var d = audio.duration, pos = mine ? audio.currentTime : 0;
    var dur = mine && isFinite(d) && d > 0 ? d : (fallbackDur || 0);
    if (timeEl) timeEl.textContent = fmt(pos) + " / " + (dur ? fmt(dur) : "—");
    if (seek) {
      seek.max = String(Math.max(1, Math.round(dur))); seek.disabled = !dur;
      seek.setAttribute("aria-valuetext", fmt(pos) + " of " + (dur ? fmt(dur) : "unknown length"));
      if (document.activeElement !== seek) seek.value = String(Math.floor(pos));
    }
    return dur ? Math.min(1, pos / dur) : 0;
  }
  function seekAudio(audio, v) {
    var t = Number(v), d = audio.duration;
    if (!isFinite(t)) return;
    if (isFinite(d) && d > 0) t = Math.min(t, d);
    audio.currentTime = Math.max(0, t);
  }
  function pvKey() { return S.sel ? S.sel.sid + "/" + S.sel.rev : null; }
  function stopPreview() { PV.audio.pause(); PV.key = null; PV.tok = ""; PV.audio.removeAttribute("src"); try { PV.audio.load(); } catch (e) {} }
  function pvDuration() {
    var d = PV.audio.duration, c = S.detail && renderOf(S.detail.summary).checks;
    return isFinite(d) && d > 0 ? d : (c && c.duration_s) || (S.detail && S.detail.summary.duration_s) || 0;
  }
  function updatePreview() {
    var btn = $("pv-btn"); if (!btn) return;
    var mine = PV.key === pvKey();
    btn.textContent = mine && !PV.audio.paused ? "❚❚ Pause sample" : "▶ Play sample";
    setWave($("pv-wave"), seekSync($("pv-seek"), $("pv-time"), PV.audio, mine, pvDuration()));
  }
  ["timeupdate", "play", "pause", "ended", "loadedmetadata", "durationchange", "seeked"].forEach(function (ev) { PV.audio.addEventListener(ev, updatePreview); });
  PV.audio.addEventListener("error", function () { if (PV.key) toast("The preview could not be played."); PV.key = null; PV.tok = ""; });   // a failed load must not stick: the next Play reloads
  /* the URL of a revision's preview is stable but the audio behind it changes on a re-render: the render token (the audio hash from the
     detail) is part of what the <audio> has loaded, and is added to the URL so no cache can answer with the old render */
  function pvUrl(sid, rev, tok) { return API + "library/songs/" + encodeURIComponent(sid) + "/revisions/" + rev + "/preview" + (tok ? "?v=" + encodeURIComponent(tok) : ""); }
  function pvLoad(sid, rev, tok) {
    var k = sid + "/" + rev;
    if (PV.key === k && PV.tok === (tok || "")) return;
    PV.key = k; PV.tok = tok || ""; PV.audio.src = pvUrl(sid, rev, tok);
  }
  // the open revision got a different render: drop what is loaded so the next Play fetches the new audio
  function pvSync(sid, rev, tok) { if (PV.key === sid + "/" + rev && PV.tok !== (tok || "")) stopPreview(); }
  function togglePreview() {
    var k = pvKey(); if (!k) return;
    visResume();                                   // after the editor was visited PV plays through the audio graph
    if (PV.key !== k || PV.tok !== ((S.detail && S.detail.render_token) || "")) {
      pvLoad(S.sel.sid, S.sel.rev, S.detail && S.detail.render_token);
    }
    if (PV.audio.paused) { TRY.audio.pause(); RP.audio.pause(); var p = PV.audio.play(); if (p && p.catch) p.catch(function () {}); } else PV.audio.pause();
  }

  function playerHtml(d) {
    var rs = renderOf(d.summary), c = rs.checks || {};
    if (!d.preview_available && !d.older_render) {
      return '<div class="fact"><strong class="' + (rs.state === "failed" ? "bad" : "warn") + '">' + esc(RENDER_LABEL[rs.state] || rs.state) + '</strong>' +
        '<p class="muted" id="render-state">' + esc(renderLine(rs)) + '</p></div><div class="zone" id="render-slot"></div>';
    }
    var older = !d.preview_available ? '<p class="muted" id="older-render">Rendered with an earlier toolchain. You can listen, but it needs a fresh render before it can be cleared or aired.</p>' +
      '<div class="fact"><strong class="' + (rs.state === "failed" ? "bad" : "warn") + '">' + esc(RENDER_LABEL[rs.state] || rs.state) + '</strong><p class="muted" id="render-state">' + esc(renderLine(rs)) + '</p></div><div class="zone" id="render-slot"></div>' : "";
    return older + '<div class="player"><div class="wave" id="pv-wave" aria-hidden="true"></div><div class="row spread">' +
      '<button type="button" class="primary" id="pv-btn" data-action="preview">▶ Play sample</button><span class="time" id="pv-time"></span></div>' +
      '<input id="pv-seek" class="seek" type="range" min="0" max="1" value="0" step="1" aria-label="Seek preview"></div>' +
      '<div class="facts">' + fact("Duration", fmt(c.duration_s)) + fact("Loudness", c.loudness_lufs == null ? null : Number(c.loudness_lufs).toFixed(1) + " LUFS") +
      fact("Peak", c.peak_dbfs == null ? null : Number(c.peak_dbfs).toFixed(1) + " dBFS") + fact("Checks", "Passed") + '</div><span class="status good">Duration, loudness and peak checks passed</span>';
  }

  var GATE_LABEL = { renders: "Renders", not_silent: "Not silent", peak: "Peak and clipping", loudness: "Loudness", no_dead_air: "No dead air", no_long_tail: "No long silent tail", duration: "Duration" };
  function gateValue(k, g) {
    if (k === "loudness") return g.value == null ? "n/a" : Number(g.value).toFixed(1) + " LUFS (target " + g.target + " +/- " + g.tolerance + ")";
    if (k === "peak") return (g.value == null ? "n/a" : Number(g.value).toFixed(1) + " dBFS") + ", " + (g.clipped_samples || 0) + " clipped";
    if (k === "duration") return Number(g.value).toFixed(0) + " s (allowed " + g.min + "-" + g.max + " s)";
    if (k === "no_dead_air" || k === "no_long_tail") return Number(g.value).toFixed(1) + " s (max " + g.limit + ")";
    if (k === "not_silent") return Math.round(g.value * 100) + "% of frames audible";
    return g.pass ? "ok" : "failed";
  }
  function scorecardHtml(sc, sm) {
    if (!sc) return '<div class="zone" id="scorecard"><h3>Scorecard</h3><p class="muted small">' + (sm && sm.rendered ? "Not scored yet. Render all (or an idle moment) computes it for existing renders." : "Render this revision to score it.") + '</p></div>';
    var m = sc.metrics || {}, st = sc.style || {}, gates = sc.gates || {}, c = m.energy_contrast || {}, b = m.spectral_balance || {}, l = m.layers || {}, lp = m.exact_loop || {}, h = m.hook || {};
    var rows = Object.keys(gates).map(function (k) {
      var g = gates[k];
      return '<li><span class="status ' + (g.pass ? "good" : "bad") + '">' + esc((GATE_LABEL[k] || k) + ": " + (g.pass ? "pass" : "FAIL")) + '</span> <small>' + esc(gateValue(k, g)) + '</small></li>';
    }).join("");
    var fit = function (v) { return v == null ? "not declared" : v === 1 ? "match" : v === 0.5 ? "relative key" : "mismatch"; };
    return '<div class="zone" id="scorecard"><h3>Scorecard</h3><div class="facts">' +
      fact("Score", sc.score + " / 100") + fact("Hard gates", sc.gates_pass ? "All pass" : "FAILED (cannot be cleared)") + fact("Analyzer", "v" + sc.analyzer_version) + '</div>' +
      '<ul class="plain" id="sc-gates">' + rows + '</ul>' +
      '<div class="facts">' + fact("Energy contrast", (c.spread_db != null ? c.spread_db + " dB across sections" : null)) +
      fact("Spectral balance", b.low != null ? "low " + Math.round(b.low * 100) + "% · mid " + Math.round(b.mid * 100) + "% · high " + Math.round(b.high * 100) + "%" : null) +
      fact("Active layers", l.active_bands_mean) + fact("Exact loop", lp.is_loop ? "Yes (" + lp.lag_s + " s)" : "No") +
      fact("Repetition / hook", h.present ? "Yes (every " + h.lag_s + " s)" : "Weak") +
      fact("Tempo", (st.tempo && st.tempo.measured_bpm != null ? st.tempo.measured_bpm + " BPM" : "n/a") + " · " + fit(st.tempo && st.tempo.fit)) +
      fact("Key", ((st.key && st.key.measured) || "n/a") + " · " + fit(st.key && st.key.fit)) + '</div>' +
      (sc.failing && sc.failing.length ? '<p class="small bad" id="sc-failing">Failing: ' + esc(sc.failing.join(", ")) + '</p>' : '') + '</div>';
  }
  function starsHtml(sm) {
    var r = sm.rating || {}, mine = r.mine || 0, out = '<div class="row" id="rating" role="group" aria-label="Rating">';
    for (var i = 1; i <= 5; i++) {
      out += '<button type="button" data-action="rate" data-value="' + i + '" aria-pressed="' + (mine === i) + '" aria-label="' + i + ' star' + (i > 1 ? "s" : "") + '">' + (i <= mine ? "★" : "☆") + ' ' + i + '</button>';
    }
    if (mine) out += '<button type="button" data-action="rate" data-value="0">Clear my rating</button>';
    return out + '<small id="rating-summary">' + (r.count ? Number(r.avg).toFixed(1) + " average from " + r.count + " rating" + (r.count > 1 ? "s" : "") : "No ratings yet") + '</small></div>';
  }
  function rateRev(stars) {
    var sel = S.sel;
    api("library/songs/" + encodeURIComponent(sel.sid) + "/revisions/" + sel.rev + "/rating", { method: "POST", body: { stars: stars || null } }).then(function (r) {
      if (!r.ok) { toast("Rating refused (" + r.status + "): " + errText(r)); return; }
      pollLibrary(); S.detail = null; $("detail").dataset.key = ""; loadDetail();
    });
  }

  var SECTIONS = ["Overview", "Preview", "Clearance", "Revisions", "Source"];
  function sectionHtml(d) {
    var sm = d.summary, rv = d.revision || {}, pv = rv.provenance || {}, sid = S.sel.sid, evs = d.clearance || [], last = evs[evs.length - 1];
    if (S.section === "Overview") {
      var inRot = (songRow(sid) || {}).rotation !== false;
      return '<h3>Track information</h3><div class="facts">' + fact("Engine", d.song.engine) + fact("Author", who(rv.author)) + fact("Created", (rv.created_at || "").slice(0, 10)) +
        fact("Rotation", inRot ? "In rotation (when cleared)" : "Out of rotation") + '</div>' +
        '<h3>Your rating</h3>' + starsHtml(sm) + scorecardHtml(d.scorecard, sm) +
        '<p class="muted">' + esc(pv.notes || "No provenance notes recorded.") + '</p>' + (pv.source_url ? '<p class="small"><code>' + esc(pv.source_url) + '</code></p>' : "") +
        (rv.note ? '<p class="small">Revision note: ' + esc(rv.note) + '</p>' : "") + '<div class="zone"><h3>Preview</h3>' + playerHtml(d) + '</div>';
    }
    if (S.section === "Preview") return '<h3>Preview checks</h3>' + playerHtml(d) + scorecardHtml(d.scorecard, sm);
    if (S.section === "Clearance") {
      var sha = String(sm.source_sha256 || ""), canClear = d.preview_available && !sm.cleared;
      var help = sm.cleared ? "This revision is already cleared." : !d.preview_available ? "Render this revision before clearing." : "Allows this revision to go on air.";
      var s = '<h3>Revision clearance</h3>';
      if (rv.author && rv.author.kind === "agent" && !sm.cleared) s += '<p class="muted small">Written by the agent ' + esc(rv.author.slug || "?") + '. It cannot air until you clear it.</p>';
      s += '<div class="facts">' + fact("State", clearLabel(sm)) + fact("Recorded by", last ? last.by : null) + fact("Recorded at", last ? String(last.at).replace("T", " ") : null) + '</div>';
      s += '<p class="muted small">Source hash <code title="' + esc(sha) + '">' + esc(sha.slice(0, 12)) + '</code> · Clearing records the signed-in session\'s user id, the time and this exact revision.</p>';
      if (sm.auto_cleared) s += '<p class="small"><span class="pill good">Auto-cleared</span> ' + esc(sm.auto_clear_rule || "") + '</p>';
      else if (sm.auto_clear && !sm.auto_clear.eligible && sm.auto_clear.reason !== "auto-clear is off") s += '<p class="muted small">Waits for a manual clear: ' + esc(sm.auto_clear.reason) + '</p>';
      s += '<div class="form"><label for="clr-note">Operator note <span class="muted">(optional)</span></label><input id="clr-note" maxlength="200" placeholder="Add context for the clearance log"></div>';
      s += '<div class="row zone"><button type="button" id="clr-btn" class="primary" data-action="clear-rev"' + (canClear ? "" : " disabled") + '>Clear r' + sm.revision + '</button><small>' + esc(help) + '</small></div>';
      s += '<div id="clr-msg" class="msg' + (S.msg ? " " + S.msg.kind : "") + '">' + esc(S.msg ? S.msg.text : "") + '</div>';
      s += '<div class="zone"><h3>Audit history</h3>' + (evs.slice().reverse().map(function (e) {
        return '<div class="listitem small"><strong>' + esc(e.action === "clear" ? "Cleared" : e.action === "revoke" ? "Revoked" : e.action) + '</strong> · ' + esc(e.by) + ' · ' + esc(e.at) +
          '<br><code>' + esc(String(e.source_sha256 || "").slice(0, 12)) + '</code>' + (e.note ? " · “" + esc(e.note) + "”" : "") + '</div>';
      }).join("") || '<p class="muted">No clearance events yet.</p>') + '</div>';
      if (sm.cleared) s += '<div class="zone"><h3>Withdraw clearance</h3><p class="muted small">Stops this revision from being selected for future airplay.</p><button type="button" id="rev-btn" class="quiet" data-action="revoke">Revoke clearance</button></div>';
      return s;
    }
    if (S.section === "Revisions") {
      var row = songRow(sid);
      return '<h3>Revision timeline</h3>' + ((row ? row.revisions : []).slice().reverse().map(function (v) {
        return '<div class="listitem"><div class="row spread"><strong>r' + v.revision + (v.revision === (row.current_revision) ? " · current" : "") + '</strong>' + statusHtml(v) + '</div>' +
          '<p class="muted small">' + esc(v.created_at || "") + ' · ' + esc(who(v.author)) + '</p>' +
          (v.revision === S.sel.rev ? (rv.note ? '<p>' + esc(rv.note) + '</p>' : "") : '<button type="button" data-action="revision" data-value="' + v.revision + '">Open r' + v.revision + '</button>') + '</div>';
      }).join("") || '<p class="muted">No revisions.</p>');
    }
    return '<div class="row spread"><h3>Read-only source</h3><button type="button" data-action="edit">Edit this revision</button></div><p class="muted small">Seed ' + esc(rv.seed == null ? "—" : rv.seed) + ' · Parameters <code>' + esc(JSON.stringify(rv.params || {})) + '</code></p>' +
      (d.files || []).map(function (f, i) {
        return '<div class="zone"><div class="row spread"><strong>' + esc(f.name) + ' <small>(' + f.size + ' bytes)</small></strong>' +
          (f.text != null ? '<button type="button" data-action="copy" data-index="' + i + '" aria-label="Copy ' + esc(f.name) + '">Copy</button>' : "") + '</div>' +
          (f.text != null ? '<pre>' + esc(f.text) + '</pre>' : '<p class="muted small">binary or large file, not shown</p>') + '</div>';
      }).join("");
  }

  function renderDetail(err) {
    var box = $("detail"), d = S.detail;
    if (!S.sel || !d) {
      box.dataset.key = "";
      box.innerHTML = '<div class="pad"><button type="button" class="mobile-back" data-action="back">← Back to songs</button><h2>' +
        (S.sel && !err ? "Loading…" : "Select a revision") + '</h2><p class="muted">' + esc(err || "Pick a revision to see its source, provenance, preview and clearance.") + '</p></div>';
      return;
    }
    var sm = d.summary, kk = S.sel.sid + "/" + S.sel.rev;
    var blocked = onStation(S.sel.sid);
    // rebuild only when something shown changed (polls run every 10 s); typing in the note survives a rebuild
    var key = JSON.stringify([kk, S.section, sm, d.clearance, d.preview_available, d.older_render, S.msg, blocked, (songRow(S.sel.sid) || {}).revisions]);
    if (box.dataset.key === key) { updatePreview(); return; }
    var active = document.activeElement, focusId = active && box.contains(active) ? active.id : null, caret = focusId === "clr-note" ? active.selectionStart : null;
    var scroll = box.querySelector(".content") ? box.querySelector(".content").scrollTop : 0;
    box.dataset.key = key;
    var rv = d.revision || {}, pv = rv.provenance || {};
    box.innerHTML = '<div class="record"><button type="button" class="mobile-back" data-action="back">← Back to songs</button>' +
      '<div class="inline"><div class="art" aria-hidden="true"></div><div><div class="eyebrow">Revision ' + sm.revision + '</div><div class="muted small mono">' + esc(S.sel.sid) + '</div></div></div>' +
      '<h2 tabindex="-1" id="detail-title">' + esc(d.song.title || S.sel.sid) + '</h2><div class="row">' +
      '<span class="pill">' + esc(d.song.engine || "?") + '</span><span class="pill">' + esc([pv.kind, pv.licence].filter(Boolean).join(" · ") || "Provenance unavailable") + '</span>' +
      statusHtml(sm) + '<button type="button" class="primary" id="edit-btn" data-action="edit">Edit</button></div></div>' +
      '<div class="segments" role="group" aria-label="Revision sections">' + SECTIONS.map(function (v) {
        return '<button type="button" data-action="section" data-value="' + v + '" aria-pressed="' + (S.section === v) + '">' + v + '</button>';
      }).join("") + '</div>' +
      '<div class="content" aria-label="' + S.section + '" data-section="' + S.section + '">' + sectionHtml(d) + '</div>' +
      '<div class="detailfooter"><details class="zone" id="danger"' + (S.dangerOpen ? " open" : "") + '><summary>Danger zone</summary>' +
      '<p class="small muted">Delete song hides the whole song (every revision) from Library, the DJ, the queue and rotation. Nothing is removed: restore it from Deleted songs. Delete revision hides only this one (never the last one). Both are refused while queued or on air.</p>' +
      '<button type="button" id="del-btn" class="dangerbtn" data-action="delete"' + (blocked ? ' disabled title="Queued or on air"' : "") + '>Delete song</button> ' +
      '<button type="button" id="delrev-btn" class="dangerbtn" data-action="delete-rev"' + (blocked ? ' disabled title="Queued or on air"' : "") + '>Delete revision ' + sm.revision + '</button><div id="del-msg" class="msg"></div></details></div>';
    var slot = $("render-slot");
    if (slot) slot.appendChild(renderControl(S.sel.sid, S.sel.rev, renderOf(sm)));
    var note = $("clr-note");
    if (note) { note.value = S.drafts[kk] || ""; note.addEventListener("input", function () { S.drafts[kk] = note.value; }); }
    $("danger").addEventListener("toggle", function () { S.dangerOpen = $("danger").open; });
    if (focusId && $(focusId)) { $(focusId).focus({ preventScroll: true }); if (caret != null) try { $(focusId).setSelectionRange(caret, caret); } catch (e) {} }
    if (box.querySelector(".content")) box.querySelector(".content").scrollTop = scroll;
    if (!$("pv-btn")) PV.audio.pause();   // the section shown has no player: never leave a preview playing out of reach
    updatePreview();
  }
  function act(action) {
    var sel = S.sel, kk = sel.sid + "/" + sel.rev;
    api("library/songs/" + encodeURIComponent(sel.sid) + "/revisions/" + sel.rev + "/" + action,
        { method: "POST", body: { note: S.drafts[kk] || "" } }).then(function (r) {
      S.msg = { kind: r.ok ? "ok" : "bad", text: r.ok ? (action === "clear" ? "Cleared r" + sel.rev + " for air." : "Revoked r" + sel.rev + ".") :
        "Refused (" + r.status + "): " + errText(r) };
      if (r.ok) { S.drafts[kk] = ""; toast(S.msg.text); }
      pollLibrary(); S.detail = null; $("detail").dataset.key = ""; loadDetail();
    });
  }

  function delSong(sid) {
    api("library/songs/" + encodeURIComponent(sid) + "/delete", { method: "POST", body: {} }).then(function (r) {
      if (!r.ok) {
        var msg = $("del-msg");
        if (msg) { msg.className = "msg bad"; msg.textContent = "Refused (" + r.status + "): " + errText(r); }
        toast("Delete refused: " + errText(r));
        return;
      }
      stopPreview();
      S.sel = null; S.detail = null; S.msg = null; S.mobileDetail = false; $("detail").dataset.key = "";
      $("library-wrap").classList.remove("show-detail");
      renderDetail("Deleted " + sid + ". Restore it from Deleted songs below.");
      $("deleted-box").open = true;
      toast("Song moved to Deleted songs");
      pollLibrary();
    });
  }
  function delRevision(sid, rev) {
    api("library/songs/" + encodeURIComponent(sid) + "/revisions/" + rev + "/delete", { method: "POST", body: {} }).then(function (r) {
      if (!r.ok) {
        var msg = $("del-msg");
        if (msg) { msg.className = "msg bad"; msg.textContent = "Refused (" + r.status + "): " + errText(r); }
        toast("Delete refused: " + errText(r));
        return;
      }
      stopPreview();
      S.detail = null; S.msg = null; $("detail").dataset.key = "";
      S.sel = { sid: sid, rev: r.data.current_revision || null };
      toast("Revision " + rev + " deleted");
      pollLibrary();
    });
  }
  function restoreSong(sid, btn, st) {
    btn.disabled = true;
    api("library/songs/" + encodeURIComponent(sid) + "/restore", { method: "POST", body: {} }).then(function (r) {
      if (!r.ok) { btn.disabled = false; st.textContent = "Refused (" + r.status + "): " + errText(r); return; }
      toast("Restored " + sid);
      pollLibrary();
    }, function () { btn.disabled = false; st.textContent = "Connection lost"; });
  }
  function renderDeleted() {
    var box = clear($("deleted")), n = S.deleted.length;
    $("deleted-count").textContent = String(n);
    S.deleted.forEach(function (s) {
      var b = h("button", { text: "Restore", "aria-label": "Restore " + (s.title || s.id) }), st = h("span", { class: "muted small" });
      b.addEventListener("click", function () { restoreSong(s.id, b, st); });
      box.appendChild(h("div", { class: "listitem" }, h("div", { class: "row spread" }, h("div", {}, h("strong", { text: s.title || s.id }), " ", pill(s.engine || "?")), b),
        h("div", { class: "muted small", text: s.id + " · deleted " + s.deleted_at + " by " + s.deleted_by }), st));
    });
    if (!n) box.appendChild(h("p", { class: "muted listitem", text: "No deleted songs." }));
  }

  /* ---------- render control (a revision without a cached render) ---------- */
  function jobKey(sid, rev) { return sid + "/" + rev; }
  function renderControl(sid, rev, rs) {
    var wrap = h("div", { class: "row", "data-job": jobKey(sid, rev) });
    var j = S.jobs[jobKey(sid, rev)] || (rs && rs.job_id ? { id: rs.job_id, state: rs.state === "rendered" ? "done" : rs.state, reason: rs.reason, limit_hit: rs.limit_hit } : null);
    var failed = j && j.state === "failed";
    var btn = h("button", { class: "primary", text: failed ? "Retry render" : j && j.state === "done" ? "Re-render" : "Render preview" });
    var st = h("span", { class: "muted small" });
    // with rs the state line above already says it; the status here is only for places without one
    if (j && (j.state === "queued" || j.state === "running")) { btn.disabled = true; btn.textContent = "Rendering…"; if (!rs) st.textContent = "Render " + j.state + "…"; }
    else if (failed && !rs) st.textContent = "Render failed: " + (j.reason || "unknown") + (j.limit_hit ? " (" + j.limit_hit + ")" : "");
    btn.addEventListener("click", function () {
      btn.disabled = true; st.textContent = "Queued…";
      api("library/songs/" + encodeURIComponent(sid) + "/revisions/" + rev + "/render", { method: "POST", body: {} }).then(function (r) {
        if (!r.ok) { btn.disabled = false; st.textContent = "Could not start a render (" + r.status + ")"; return; }
        S.jobs[jobKey(sid, rev)] = r.data; toast("Preview render started"); pollJobs();
      }, function () { btn.disabled = false; st.textContent = "Connection lost"; });
    });
    wrap.appendChild(btn); wrap.appendChild(st);
    return wrap;
  }
  function pollJobs() {
    var open = Object.keys(S.jobs).filter(function (k) { var j = S.jobs[k]; return j.state === "queued" || j.state === "running"; });
    // a whole-library render queues dozens of jobs: follow the open revision and a few more here, the rest through the 10 s list refresh
    var selk = S.sel ? jobKey(S.sel.sid, S.sel.rev) : null;
    open = open.filter(function (k) { return k === selk; }).concat(open.filter(function (k) { return k !== selk; }).slice(0, 5));
    return Promise.all(open.map(function (k) {
      return api("renders/" + S.jobs[k].id).then(function (r) {
        if (!r.ok) return;
        var was = S.jobs[k].state; S.jobs[k] = r.data;
        // refresh the list on completion; rebuild the detail pane only for the selected revision
        if (r.data.state !== was && (r.data.state === "done" || r.data.state === "failed")) { pollLibrary(); if (S.sel && jobKey(S.sel.sid, S.sel.rev) === k) { $("detail").dataset.key = ""; loadDetail(); } }
        else if (S.sel && jobKey(S.sel.sid, S.sel.rev) === k) { $("detail").dataset.key = ""; loadDetail(); }
      }, function () {});
    }));
  }

  /* ---------- Library: music tools ---------- */
  function renderTools() {
    var box = $("tools");
    $("tools-count").textContent = String(S.tools.length);
    var key = JSON.stringify(S.tools.map(function (t) { return [t.id, t.title, t.current_revision, t.revisions.length]; }));
    if (box.dataset.key === key) return;            // keep opened tools open across polls
    box.dataset.key = key; clear(box);
    S.tools.forEach(function (t) {
      var d = h("details", { class: "listitem" }, h("summary", {}, (t.title || t.id) + " · r" + (t.current_revision || t.revisions.length) + " ",
        h("small", { text: "(" + t.revisions.length + (t.revisions.length === 1 ? " revision)" : " revisions)") })));
      var body = h("div", { class: "muted small", text: "Loading…" });
      d.appendChild(body);
      d.addEventListener("toggle", function () {
        if (!d.open || d.dataset.loaded) return;
        d.dataset.loaded = "1";
        var rev = t.current_revision || t.revisions[t.revisions.length - 1].revision;
        api("library/tools/" + encodeURIComponent(t.id) + "/revisions/" + rev).then(function (r) {
          clear(body); body.className = "";
          if (!r.ok) { body.className = "muted small"; body.textContent = "Could not load (" + r.status + ")"; return; }
          var rv = r.data.revision || {};
          body.innerHTML = '<div class="facts">' + fact("Revision", rev) + fact("Created", (rv.created_at || "").slice(0, 10)) + fact("Author", who(rv.author)) + '</div>' +
            ((r.data.tool || {}).description ? '<p class="muted small">' + esc(r.data.tool.description) + '</p>' : "") + (rv.note ? '<p class="small">' + esc(rv.note) + '</p>' : "");
          (r.data.files || []).forEach(function (f) { body.appendChild(h("small", { text: f.name })); if (f.text != null) body.appendChild(h("pre", { text: f.text })); });
        }, function () {});
      });
      box.appendChild(d);
    });
    if (!S.tools.length) box.appendChild(h("p", { class: "muted listitem", text: "The DJ has not made a tool yet." }));
  }

  /* ---------- DJ tab ---------- */
  function when(ts) { return ts ? new Date(ts * 1000).toLocaleTimeString() : ""; }
  function songTitle(sid) { var s = songRow(sid); return s ? (s.title || sid) : sid; }
  function revOf(sid, rev) {
    var s = songRow(sid);
    return s ? s.revisions.filter(function (r) { return r.revision === rev; })[0] : null;
  }
  /* inline preview of a request result: its own <audio>, the same /preview endpoint as Library (read-only) */
  var RP = { audio: new Audio(), key: null };
  RP.audio.preload = "none";
  function syncResultButtons() {
    $$(".rp-btn").forEach(function (b) { var on = b.dataset.key === RP.key && !RP.audio.paused; b.textContent = on ? "❚❚ Pause" : "▶ Play result"; });
    $$(".rp-seek").forEach(function (sk) {
      seekSync(sk, sk.parentNode.querySelector(".rp-time"), RP.audio, sk.dataset.key === RP.key, Number(sk.dataset.dur) || 0);
    });
  }
  function rpSeekNode(k, dur, label) {
    var sk = seekInput(null, label, "rp-seek", k), tm = h("span", { class: "time rp-time" });
    sk.dataset.dur = String(dur || 0);
    var n = h("div", { class: "row seekrow" }, sk, tm);
    seekSync(sk, tm, RP.audio, false, dur || 0);
    return n;
  }
  function rpLoad(sid, rev) {
    var k = sid + "/" + rev;
    if (RP.key !== k) { RP.key = k; RP.audio.src = API + "library/songs/" + encodeURIComponent(sid) + "/revisions/" + rev + "/preview"; }
  }
  ["play", "pause", "ended", "timeupdate", "loadedmetadata", "durationchange", "seeked"].forEach(function (ev) { RP.audio.addEventListener(ev, syncResultButtons); });
  RP.audio.addEventListener("error", function () { if (RP.key) toast("The preview could not be played."); });
  function toggleResult(sid, rev) {
    rpLoad(sid, rev);
    if (RP.audio.paused) {
      if (Player.wanted) { Player.stop(); $("play").textContent = "▶ Listen"; }   // never play a result over the live stream
      TRY.audio.pause(); PV.audio.pause(); var p = RP.audio.play(); if (p && p.catch) p.catch(function () {});
    } else RP.audio.pause();
  }
  function openInLibrary(sid, rev, section) { location.hash = "library"; showTab("library"); select(sid, rev, section); }
  function resultNode(res) {
    var box = h("div", { class: "result" });
    ((res && res.songs) || []).forEach(function (it) {
      var rv = revOf(it.song_id, it.revision);
      box.appendChild(h("div", { class: "row" }, h("strong", { text: songTitle(it.song_id) + " r" + it.revision }),
        rv ? pill(rv.cleared ? "cleared" : "not cleared: needs your click in Library", rv.cleared ? "good" : "warn") : null));
      var k = it.song_id + "/" + it.revision, playing = RP.key === k && !RP.audio.paused;
      box.appendChild(h("div", { class: "row" },
        rv && rv.rendered ? h("button", { class: "primary rp-btn", "data-key": k, text: playing ? "❚❚ Pause" : "▶ Play result", "aria-label": (playing ? "Pause " : "Play ") + songTitle(it.song_id) + " r" + it.revision,
          onclick: function () { toggleResult(it.song_id, it.revision); } }) : null,
        h("button", { class: "quiet", text: "Open in Library", onclick: function () { openInLibrary(it.song_id, it.revision, "Overview"); } }),
        rv && !rv.rendered ? h("button", { class: "quiet", text: "Render result", onclick: function () { openInLibrary(it.song_id, it.revision, "Preview"); } }) : null));
      if (rv && rv.rendered) box.appendChild(rpSeekNode(k, 0, "Seek " + songTitle(it.song_id) + " r" + it.revision));
    });
    if (res && res.lineup) box.appendChild(h("p", { class: "small", text: "Lineup · " + (typeof res.lineup === "string" ? res.lineup : JSON.stringify(res.lineup)) }));
    if (res && res.note) box.appendChild(h("p", { class: "muted small", text: res.note }));
    return box;
  }
  function requestNode(r) {
    var kind = r.state === "done" ? "good" : r.state === "failed" || r.state === "unavailable" ? "bad" : r.state === "working" ? "warn" : "";
    var el = h("article", { class: "listitem", "data-id": r.id },
      h("div", { class: "row" }, pill(String(r.kind || "").toUpperCase()), pill(r.state, kind), h("small", { text: "#" + r.id + " · " + when(r.created_at) })),
      h("p", { text: r.text }));
    if (r.song_ids && r.song_ids.length) el.appendChild(h("small", { text: "Songs: " + r.song_ids.map(songTitle).join(", ") }));
    (r.messages || []).forEach(function (m) { el.appendChild(h("p", { class: "muted small", text: when(m.at) + "  " + m.text })); });
    if (r.error) el.appendChild(h("div", { class: "msg bad", text: r.error }));
    if (r.result && (r.result.songs || r.result.lineup || r.result.note)) el.appendChild(resultNode(r.result));
    return el;
  }
  function sigOf(r) {
    var rend = ((r.result && r.result.songs) || []).map(function (it) { var v = revOf(it.song_id, it.revision); return v ? (v.rendered ? 1 : 0) + "" + (v.cleared ? 1 : 0) : "x"; }).join("");
    var jobs = ((r.result && r.result.songs) || []).map(function (it) { var j = S.jobs[jobKey(it.song_id, it.revision)]; return j ? j.state : ""; }).join(",");
    return JSON.stringify([r.state, r.messages, r.result, r.error, rend, jobs]);
  }
  function renderRequests() {
    var box = $("requests");
    S.requests.slice().sort(function (a, b) { return b.id - a.id; }).forEach(function (r, i) {
      var el = box.querySelector('[data-id="' + r.id + '"]'), sig = sigOf(r);
      if (!el || el.dataset.sig !== sig) {
        var n = requestNode(r); n.dataset.sig = sig;
        if (el) box.replaceChild(n, el); else box.insertBefore(n, box.children[i] || null);
      }
    });
    $("requests-empty").hidden = S.requests.length > 0;
  }
  function renderChat() {
    var c = $("chat"), near = c.scrollHeight - c.scrollTop - c.clientHeight < 40;
    if (c.childElementCount === S.chat.length && S.chat.length) return;
    clear(c);
    S.chat.forEach(function (m) { c.appendChild(h("div", { class: "listitem " + m.role }, h("small", { text: (m.role === "dj" ? "DJ" : "You") + " · " + when(m.at) }), h("p", { text: m.text }))); });
    if (!S.chat.length) c.appendChild(h("p", { class: "muted", text: "No messages yet." }));
    if (near) c.scrollTop = c.scrollHeight;
  }
  function renderDjStation() {
    var st = S.station, d = S.dj, box = clear($("dj-station")), lab = stationLabel(st);
    box.appendChild(h("div", {}, h("div", { class: "eyebrow", text: "Station" }), h("h2", { text: st && st.current ? fmtTitle(st.current) : "Nothing on air" }),
      h("p", { class: "muted", text: "Next · " + (st && st.next ? fmtTitle(st.next) : "nothing queued") })));
    var djp = !d ? pill("Checking the DJ", "warn") : !d.configured ? pill("DJ unavailable", "bad") : d.busy ? pill("DJ working on #" + d.current_request, "warn") : pill("DJ ready", "good");
    box.appendChild(h("div", { class: "row" }, pill(lab[0], lab[1]), djp, h("a", { class: "linkbtn", href: "#onair", text: "View On Air ↗" })));
  }
  function renderDjStatus() {
    var d = S.dj, box = clear($("dj-status"));
    if (d && !d.configured) {
      box.appendChild(h("p", { class: "msg bad", text: "The DJ is not configured. Set agents_platform_base and dj_agent_api_key (a key scoped to the dj agent) in the DJ app settings, then ask again. The station keeps playing and the library works without it." }));
    } else if (d && d.last_error) box.appendChild(h("p", { class: "msg bad", text: "Last error: " + d.last_error }));
    var ok = !!(d && d.configured);
    $("rq-send").disabled = !ok; $("chat-send").disabled = !ok;
    renderDjStation();
  }
  function renderNotes() {
    var box = clear($("notes"));
    if (!S.notes.length) { box.className = "muted"; box.textContent = "No notes yet."; return; }
    box.className = "";
    S.notes.forEach(function (n) { box.appendChild(h("div", { class: "listitem" }, h("small", { text: n.session + " · saved " + n.saved_at }), h("pre", { text: n.text }))); });
  }
  function renderRqPick() {
    var sel = $("rq-songs"), keep = [].slice.call(sel.selectedOptions).map(function (o) { return o.value; });
    var key = S.songs.map(function (s) { return s.id + ":" + s.revisions.map(function (r) { return r.cleared ? 1 : 0; }).join(""); }).join("|");
    if (sel.dataset.key === key) return;
    sel.dataset.key = key; clear(sel);
    S.songs.forEach(function (s) {
      s.revisions.forEach(function (r) {
        if (r.cleared) { var o = h("option", { value: s.id, text: (s.title || s.id) + " (cleared r" + r.revision + ")" }); if (keep.indexOf(s.id) >= 0) o.selected = true; sel.appendChild(o); }
      });
    });
  }
  function sendRequest() {
    var text = $("rq-text").value.trim(), ids = [].slice.call($("rq-songs").selectedOptions).map(function (o) { return o.value; });
    if (!text) { $("rq-msg").textContent = "Write what you want first."; $("rq-text").focus(); return; }
    $("rq-send").disabled = true;
    api("requests", { method: "POST", body: { kind: $("rq-kind").value, text: text, song_ids: ids } }).then(function (r) {
      $("rq-send").disabled = !(S.dj && S.dj.configured);
      if (!r.ok) { $("rq-msg").textContent = "Refused (" + r.status + "): " + ((r.data && r.data.error) || "error"); return; }
      $("rq-msg").textContent = "Sent as #" + r.data.id + "."; $("rq-text").value = ""; toast("Request sent"); pollDj();
    }, function () { $("rq-send").disabled = false; $("rq-msg").textContent = "Connection lost, not sent."; });
  }
  function sendChat() {
    var t = $("chat-text").value.trim(); if (!t) return;
    $("chat-send").disabled = true;
    api("chat", { method: "POST", body: { text: t } }).then(function (r) {
      $("chat-send").disabled = !(S.dj && S.dj.configured);
      if (r.ok) { $("chat-text").value = ""; pollDj(); }
    }, function () { $("chat-send").disabled = false; });
  }
  function mergeById(list, add) {
    add.forEach(function (x) { var i = list.findIndex(function (y) { return y.id === x.id; }); if (i < 0) list.push(x); else list[i] = x; });
    list.sort(function (a, b) { return a.id - b.id; });
  }
  function pollDj() {
    return Promise.all([api("dj/status"), api("requests?after=" + S.rqBase), api("chat?after=" + S.chatAfter)]).then(function (rs) {
      if (rs[0].ok) S.dj = rs[0].data;
      var before = JSON.stringify(S.requests.map(function (r) { return [r.id, r.state]; }));
      if (rs[1].ok) {
        var rows = rs[1].data.requests || []; mergeById(S.requests, rows);
        // old finished requests never change: only re-ask from the oldest request that is still open
        var open = S.requests.filter(function (r) { return r.state === "queued" || r.state === "working"; });
        S.rqBase = open.length ? open[0].id - 1 : (S.requests.length ? S.requests[S.requests.length - 1].id : 0);
        if (rows.length >= 100) S.rqBase = rows[rows.length - 1].id;
      }
      if (rs[2].ok) { var ms = rs[2].data.messages || []; mergeById(S.chat, ms); if (S.chat.length) S.chatAfter = S.chat[S.chat.length - 1].id; }
      renderDjStatus(); renderRequests(); renderChat();
      if (JSON.stringify(S.requests.map(function (r) { return [r.id, r.state]; })) !== before) pollLibrary();   // new songs and tools show without a reload
    }, function () {});
  }

  /* ---------- polling: station 2 s, activity 3 s, library 10 s; nothing while the tab is hidden ---------- */
  function pollStation() {
    return Promise.all([api("station"), api("now-playing")]).then(function (rs) {
      if (rs[0].ok) S.station = rs[0].data;
      if (rs[1].ok) S.np = rs[1].data.entries || [];
      renderStation(); renderNow();
    }, function () {});
  }
  function pollActivity() {
    return api("activity?after=" + S.after).then(function (r) {
      if (!r.ok) return;
      (r.data.events || []).forEach(function (e) { if (e.id > S.after) S.after = e.id; S.events.push(e); });
      S.events = S.events.slice(-200); renderActivity();
    }, function () {});
  }
  function pollLibrary() {
    return Promise.all([api("library/songs"), api("mirror/status"), api("library/tools"), api("library/notes"), api("library/songs?deleted=1"), api("library/taste")]).then(function (rs) {
      if (rs[0].ok) { S.songs = rs[0].data.songs; S.autoClear = rs[0].data.auto_clear || null; }
      // an automatic render (or one started elsewhere) is tracked like a clicked one, so its state updates every 2 s
      S.songs.forEach(function (s) { s.revisions.forEach(function (r) {
        var x = r.render; if (!x || !x.job_id || (x.state !== "queued" && x.state !== "running")) return;
        var k = jobKey(s.id, r.revision), j = S.jobs[k];
        if (!j || j.id !== x.job_id || j.state !== x.state) S.jobs[k] = { id: x.job_id, state: x.state };
      }); });
      S.mirror = rs[1].ok ? rs[1].data : null;
      if (rs[2].ok) S.tools = rs[2].data.tools;
      if (rs[3].ok) S.notes = rs[3].data.notes;
      if (rs[4].ok) S.deleted = rs[4].data.songs;
      S.taste = rs[5] && rs[5].ok ? rs[5].data : null;
      if (S.sel && !S.songs.some(function (x) { return x.id === S.sel.sid; })) { stopPreview(); S.sel = null; S.detail = null; $("detail").dataset.key = ""; renderDetail(); }
      // first load on a wide screen: open the first revision, as the design shows (a read-only GET)
      if (!S.loaded && rs[0].ok) { S.loaded = true; if (!S.sel && innerWidth > 700 && S.songs.length && S.songs[0].revisions.length) { S.sel = { sid: S.songs[0].id, rev: S.songs[0].revisions[S.songs[0].revisions.length - 1].revision }; } }
      renderSongs(); renderBar(); renderPick(); renderMirror(); renderAutoClear(); renderTaste(); renderTools(); renderNotes(); renderRqPick(); renderRequests(); renderDeleted(); renderActivity();
      if (S.sel) loadDetail(); else renderDetail();
    }, function () {});
  }
  function pollRotation() {
    return api("station/rotation").then(function (r) { if (r.ok) { S.rotation = r.data; renderRotation(); } }, function () {});
  }
  function pollLineups() {
    return api("lineups").then(function (r) { if (r.ok) { S.lineups = r.data.lineups || []; renderLineups(); } }, function () {});
  }
  function every(fn, ms) {
    (function loop() {
      var p = document.hidden ? Promise.resolve() : fn();
      Promise.resolve(p).then(function () { setTimeout(loop, ms); });
    })();
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { pollStation(); pollActivity(); pollLibrary(); pollDj(); pollRotation(); pollLineups(); } });

  /* ---------- Song editor (#edit/<song>/<rev>): its own view, because the Library detail pane is rebuilt from a string on every poll
     change and would wipe a textarea. Unsaved text lives in localStorage per song+revision; the server only ever sees a save, and a
     save is always a NEW revision (parent = the one edited). ---------- */
  var E = { open: false, sid: null, rev: null, d: null, timer: null, file: null, key: "", built: false };
  var DRAFT_PREFIX = "agentsfm.edit.";
  function edNorm(t) { return String(t == null ? "" : t).replace(/\r\n?/g, "\n"); }
  function edDraftKey() { return DRAFT_PREFIX + E.sid + "." + E.rev; }
  function edTextFiles(d) { return (d.files || []).filter(function (f) { return f.name !== "song.json" && f.text != null; }); }
  function edKeptFiles(d) { return (d.files || []).filter(function (f) { return f.name !== "song.json" && f.text == null; }); }
  function edIsTool(d) { return d.song && d.song.engine === "tool"; }
  function edOrigParams(d) { var rv = d.revision || {}; return rv.params || d.song.params || {}; }
  function edOrigInputs(d) { return (d.song.inputs || []).map(function (i) { return { song_id: i.song_id, revision: i.revision }; }); }
  function edLoadDraft() { try { return JSON.parse(localStorage.getItem(edDraftKey()) || "null"); } catch (e) { return null; } }
  function edStoreDraft() {
    if (!E.built || !E.d) return;
    if (!edDirty()) { try { localStorage.removeItem(edDraftKey()); } catch (e) {} return; }       // nothing unsaved: keep no draft
    var dr = { files: {}, title: $("ed-f-title").value, params: $("ed-f-params").value, seed: $("ed-f-seed").value, note: $("ed-f-note").value };
    $$("#ed-left textarea.src").forEach(function (t) { dr.files[t.dataset.file] = t.value; });
    if ($("ed-f-tool")) { dr.tool = $("ed-f-tool").value; dr.toolrev = $("ed-f-toolrev").value; dr.inputs = $("ed-f-inputs").value; }
    try { localStorage.setItem(edDraftKey(), JSON.stringify(dr)); } catch (e) {}
  }
  function edDirty() {
    var d = E.d; if (!d || !E.built) return false;
    var r = edCollect(true); return !!(r && r.dirty);
  }
  /* what would be sent: only what changed. quiet=true never throws, it just reports dirty */
  function edCollect(quiet) {
    var d = E.d, rv = d.revision || {}, body = { parent: E.rev, files: {}, note: $("ed-f-note").value }, dirty = false;
    edTextFiles(d).forEach(function (f) {
      var t = document.querySelector('#ed-left textarea.src[data-file="' + f.name.replace(/"/g, '\\"') + '"]');
      if (t && edNorm(t.value) !== edNorm(f.text)) { body.files[f.name] = t.value; dirty = true; }
    });
    var title = $("ed-f-title").value.trim();
    if (title && title !== d.song.title) { body.title = title; dirty = true; }
    var params;
    try { params = JSON.parse($("ed-f-params").value || "{}"); if (!params || typeof params !== "object" || Array.isArray(params)) throw 0; }
    catch (e) { if (quiet) return { dirty: true }; throw new Error("Parameters must be a JSON object, for example {\"seconds\": 90}."); }
    if (JSON.stringify(params) !== JSON.stringify(edOrigParams(d))) { body.params = params; dirty = true; }
    var sv = $("ed-f-seed").value.trim();
    if (sv !== "") {
      var n = Number(sv);
      if (!isFinite(n) || Math.floor(n) !== n) { if (quiet) return { dirty: true }; throw new Error("Seed must be a whole number."); }
      if (n !== rv.seed) { body.seed = n; dirty = true; }
    }
    if (edIsTool(d)) {
      var tid = $("ed-f-tool").value.trim(), trev = parseInt($("ed-f-toolrev").value, 10), ins;
      try { ins = JSON.parse($("ed-f-inputs").value || "[]"); if (!Array.isArray(ins)) throw 0; }
      catch (e) { if (quiet) return { dirty: true }; throw new Error("Inputs must be a JSON list like [{\"song_id\": \"x\", \"revision\": 1}]."); }
      var ot = d.song.tool || {};
      if (tid !== ot.id || trev !== ot.revision) { body.tool = { id: tid, revision: trev }; dirty = true; }
      if (JSON.stringify(ins) !== JSON.stringify(edOrigInputs(d))) { body.inputs = ins; dirty = true; }
    }
    return { body: body, dirty: dirty };
  }
  function edMsg(kind, text) { var m = $("ed-msg"); if (m) { m.className = "msg " + (kind || ""); m.textContent = text || ""; } }
  function edSave() {
    var r;
    try { r = edCollect(false); } catch (e) { edMsg("bad", e.message); return; }
    if (!r.dirty) { edMsg("bad", "Nothing changed: edit the source, parameters or title first."); return; }
    var btn = $("ed-save"); btn.disabled = true; edMsg("", "Saving…");
    var sid = E.sid, rev = E.rev, key = edDraftKey();
    api("library/songs/" + encodeURIComponent(sid) + "/revisions", { method: "POST", body: r.body }).then(function (res) {
      btn.disabled = false;
      if (!res.ok) { edMsg("bad", "Not saved (" + res.status + "): " + errText(res)); return; }
      E.built = false; try { localStorage.removeItem(key); } catch (e) {}
      toast("Saved as r" + res.data.revision + ". It is not cleared: render it, listen, then clear it in Library.");
      pollLibrary();
      location.hash = "edit/" + sid + "/" + res.data.revision;
    }, function () { btn.disabled = false; edMsg("bad", "Connection lost: your text is kept in this browser."); });
  }
  function edBuild() {
    edTryReset();
    var d = E.d, rv = d.revision || {}, left = clear($("ed-left")), draft = edLoadDraft(), tool = edIsTool(d), texts = edTextFiles(d);
    $("ed-title").textContent = "Edit " + (d.song.title || E.sid);
    $("ed-sub").textContent = E.sid + " · r" + E.rev + " · " + d.song.engine + ". Saving never changes r" + E.rev + ": it becomes a new revision, uncleared.";
    var form = h("div", { class: "edform" });
    form.appendChild(h("label", { for: "ed-f-title", text: "Title" }));
    form.appendChild(h("input", { id: "ed-f-title", type: "text", maxlength: "120" }));
    if (tool) {
      form.appendChild(h("label", { for: "ed-f-tool", text: "Tool id" })); form.appendChild(h("input", { id: "ed-f-tool", type: "text" }));
      form.appendChild(h("label", { for: "ed-f-toolrev", text: "Tool revision" })); form.appendChild(h("input", { id: "ed-f-toolrev", type: "number", min: "1" }));
      form.appendChild(h("label", { for: "ed-f-inputs", text: "Inputs (JSON list of cleared revisions)" })); form.appendChild(h("textarea", { id: "ed-f-inputs", class: "small", rows: "3" }));
    } else {
      var tabs = h("div", { class: "filetabs", role: "group", "aria-label": "Source files" });
      texts.forEach(function (f, i) { tabs.appendChild(h("button", { type: "button", "data-ed-file": f.name, "aria-pressed": String(i === 0), text: f.name })); });
      form.appendChild(tabs);
      texts.forEach(function (f, i) {
        var t = h("textarea", { class: "src", "data-file": f.name, spellcheck: "false", "aria-label": "Source of " + f.name, wrap: "off" });
        t.value = edNorm(f.text); if (i) t.hidden = true;
        form.appendChild(t);
      });
      if (!texts.length) form.appendChild(h("p", { class: "muted", text: "This revision has no editable text files." }));
      edKeptFiles(d).forEach(function (f) { form.appendChild(h("p", { class: "muted small", text: f.name + " (" + f.size + " bytes) is binary or large: kept exactly as it is." })); });
    }
    form.appendChild(h("label", { for: "ed-f-params", text: "Parameters (JSON)" }));
    form.appendChild(h("textarea", { id: "ed-f-params", class: "small", rows: "2", spellcheck: "false" }));
    form.appendChild(h("label", { for: "ed-f-seed", text: "Seed" })); form.appendChild(h("input", { id: "ed-f-seed", type: "text", inputmode: "numeric" }));
    form.appendChild(h("label", { for: "ed-f-note", text: "Note for this revision (optional)" })); form.appendChild(h("input", { id: "ed-f-note", type: "text", maxlength: "1000" }));
    var tryBtn = h("button", { id: "ed-try", type: "button", text: "▶ Try it" });
    var row = h("div", { class: "row zone" }, h("button", { id: "ed-save", type: "button", class: "primary", text: "Save as new revision" }), tryBtn,
      h("button", { id: "ed-discard", type: "button", class: "quiet", text: "Discard my changes" }));
    if (tool) {
      tryBtn.disabled = true; tryBtn.setAttribute("aria-describedby", "ed-try-why");
      row.appendChild(h("span", { id: "ed-try-why", class: "muted small", text: ED_TRY_TOOL }));
    }
    form.appendChild(row);
    form.appendChild(h("div", { id: "ed-msg", class: "msg", role: "status" }));
    var tb = h("div", { id: "ed-try-box", class: "trybox", hidden: "" });
    tb.appendChild(h("div", { id: "ed-try-status", class: "msg", role: "status" }));
    var tctl = h("div", { class: "row" }, h("button", { id: "ed-try-play", type: "button", text: "▶ Play" }), h("span", { class: "time", id: "ed-try-time" }));
    tb.appendChild(h("div", { id: "ed-try-ctl", hidden: "" }, tctl, h("div", { class: "player seekrow" }, seekInput("ed-try-seek", "Seek the try"))));
    form.appendChild(tb);
    left.appendChild(form);
    $("ed-f-title").value = (draft && draft.title != null) ? draft.title : (d.song.title || "");
    $("ed-f-params").value = (draft && draft.params != null) ? draft.params : JSON.stringify(edOrigParams(d));
    $("ed-f-seed").value = (draft && draft.seed != null) ? draft.seed : (rv.seed == null ? "" : String(rv.seed));
    $("ed-f-note").value = (draft && draft.note != null) ? draft.note : "";
    if (tool) {
      var ot = d.song.tool || {};
      $("ed-f-tool").value = (draft && draft.tool != null) ? draft.tool : (ot.id || "");
      $("ed-f-toolrev").value = (draft && draft.toolrev != null) ? draft.toolrev : (ot.revision || "");
      $("ed-f-inputs").value = (draft && draft.inputs != null) ? draft.inputs : JSON.stringify(edOrigInputs(d));
    }
    if (draft && draft.files) $$("#ed-left textarea.src").forEach(function (t) { if (draft.files[t.dataset.file] != null) t.value = draft.files[t.dataset.file]; });
    E.built = true;
    E.file = texts.length ? texts[0].name : null;
    if (edDirty()) edMsg("ok", "Restored your unsaved changes from this browser.");
  }
  /* ---- Try it: render the CURRENT text as a throwaway draft and play it. It never saves, never touches the textareas, the browser
     draft, E.built, the hash or the Library poll. ---- */
  var ED_TRY_TOOL = "Try is not available for tool songs yet: Save and Render";
  function edTryStatus(kind, text) { var m = $("ed-try-status"), b = $("ed-try-box"); if (!m) return; if (b) b.hidden = false; m.className = "msg " + (kind || ""); m.textContent = text || ""; }
  function edTryShowPlayer(on) { var c = $("ed-try-ctl"); if (c) c.hidden = !on; }
  function edTryReset() {
    TRY.seq++; clearInterval(TRY.timer); TRY.timer = null; TRY.id = null; TRY.dur = 0;
    TRY.audio.pause(); TRY.audio.removeAttribute("src"); try { TRY.audio.load(); } catch (e) {}
    if (VIS.draft) { VIS.draft = null; visDrawWave(); visPlayhead(); }        // the draft closed or expired: back to the saved revision's waveform
  }
  function edTryUpdate() {
    var b = $("ed-try-play"); if (!b) return;
    b.textContent = TRY.id && !TRY.audio.paused ? "❚❚ Pause" : "▶ Play";
    seekSync($("ed-try-seek"), $("ed-try-time"), TRY.audio, !!TRY.id, TRY.dur);
  }
  ["timeupdate", "play", "pause", "ended", "loadedmetadata", "durationchange", "seeked"].forEach(function (ev) { TRY.audio.addEventListener(ev, edTryUpdate); });
  function edTryPlay() {
    if (!TRY.id) return;
    visResume();
    if (TRY.audio.paused) { PV.audio.pause(); RP.audio.pause(); var p = TRY.audio.play(); if (p && p.catch) p.catch(function () {}); } else TRY.audio.pause();
  }
  function edTry() {
    var r;
    visEnsure();                                   // the click is the gesture: the draft plays seconds later, when the context must already run
    try { r = edCollect(false); } catch (e) { edMsg("bad", e.message); return; }
    var b = r.body, body = { song_id: E.sid, parent: E.rev, files: b.files };
    if (b.params !== undefined) body.params = b.params;
    if (b.seed !== undefined) body.seed = b.seed;
    edMsg("", "");
    edTryReset();                                  // a second click replaces the pending one
    var seq = TRY.seq;
    edTryShowPlayer(false); edTryStatus("", "Sending your text…");
    api("drafts", { method: "POST", body: body }).then(function (res) {
      if (seq !== TRY.seq) return;
      if (!res.ok) { edTryStatus("bad", "Could not try it (" + res.status + "): " + errText(res)); return; }
      var did = res.data.draft_id;
      var tick = function () {
        api("drafts/" + encodeURIComponent(did)).then(function (g) {
          if (seq !== TRY.seq) return;
          if (g.status === 404) { edTryReset(); edTryStatus("bad", "This try expired: click Try it again"); return; }
          if (!g.ok) { return; }
          var d = g.data;
          if (d.state === "waiting") edTryStatus("", d.reason ? "Waiting for a library render" : "Waiting for another try");
          else if (d.state === "rendering") edTryStatus("", "Rendering your try…");
          else if (d.state === "failed") { clearInterval(TRY.timer); TRY.timer = null; edTryStatus("bad", d.reason || "The try failed"); }
          else if (d.state === "ready") {
            clearInterval(TRY.timer); TRY.timer = null;
            var wf = d.would_fail || [];
            edTryStatus(wf.length ? "bad" : "ok", wf.length ? "This plays, but a saved render would fail: " + wf.join("; ") : "Ready: this is your current text, nothing is saved.");
            TRY.id = did; TRY.dur = d.duration_s || 0;
            TRY.audio.src = API + "drafts/" + encodeURIComponent(did) + "/audio";
            edTryShowPlayer(true); edTryUpdate(); edTryPlay();
            api("drafts/" + encodeURIComponent(did) + "/waveform").then(function (w) {
              if (seq !== TRY.seq || !w.ok || !w.data) return;
              VIS.draft = { id: did, wave: w.data }; visDrawWave(); visPlayhead();
            }, function () {});
          }
        }, function () {});
      };
      TRY.timer = setInterval(tick, 1000); tick();
    }, function () { if (seq === TRY.seq) edTryStatus("bad", "Connection lost: your text is still in the editor."); });
  }
  function edShowFile(name) {
    E.file = name;
    $$("#ed-left textarea.src").forEach(function (t) { t.hidden = t.dataset.file !== name; });
    $$("#ed-left [data-ed-file]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.edFile === name)); });
  }
  /* ---- right side: render + play, scorecard, feedback, history. Rebuilt only when what it shows changes. ---- */
  function edPlayKey() { return E.sid + "/" + E.rev; }
  function edUpdatePlay() {
    var btn = $("ed-play"); if (!btn) return;
    var mine = PV.key === edPlayKey();
    btn.textContent = mine && !PV.audio.paused ? "❚❚ Pause" : "▶ Play";
    seekSync($("ed-seek"), $("ed-time"), PV.audio, mine, (E.d && renderOf(E.d.summary).checks || {}).duration_s || 0);
  }
  ["timeupdate", "play", "pause", "ended", "loadedmetadata", "durationchange", "seeked"].forEach(function (ev) { PV.audio.addEventListener(ev, edUpdatePlay); });
  function edTogglePlay() {
    var k = edPlayKey();
    visEnsure();                                    // inside the Play click: the AudioContext is made and resumed here
    pvLoad(E.sid, E.rev, E.d && E.d.render_token);
    if (PV.audio.paused) { TRY.audio.pause(); RP.audio.pause(); var p = PV.audio.play(); if (p && p.catch) p.catch(function () {}); } else PV.audio.pause();
  }
  /* ---- Visualizer and band audition (card 4455bf3b, slices S1+S2): spectrum, waveform and per-band mute/solo on the editor's preview
     audio. Browser only: nothing here is saved or sent. The audio graph is made on the first Play (or Try it) click in the Edit view:
     PV.audio and TRY.audio -> band stage -> analyser -> destination. An element can be wrapped only once, so the graph then lives for
     the page; the band stage is a straight wire whenever no band is muted or soloed (editor closed, other revision). ---- */
  var BANDS = [["sub", 0, 60], ["bass", 60, 250], ["low-mid", 250, 500], ["mid", 500, 2000], ["presence", 2000, 6000], ["air", 6000, null]];   // mirrors dj/bands.py
  var VIS_Q = [0.5098, 0.6013, 0.9, 2.5629];       // the four sections of an 8th-order Butterworth filter: 48 dB/octave per edge
  var VIS_BARS = 8, VIS_FLOOR = -90;
  var VIS_FALL = 60;        // dB per second a bar or level may fall
  /* ---- loop lanes (card 4455bf3b S4): one lane per live_loop (Sonic Pi) or const pattern (Strudel). The server only rewrites text; the result
     goes into the entry textarea (the code is the state) and is previewed with Try it and saved with edSave(), the one save path. ---- */
  var LN = { key: "", info: null, first: "", seq: 0 };
  function lnArea() { return E.d && E.d.song ? document.querySelector('#ed-left textarea.src[data-file="' + String(E.d.song.entry).replace(/"/g, '\\"') + '"]') : null; }
  function lnMuted() { return LN.info && LN.info.supported ? LN.info.lanes.filter(function (l) { return l.muted; }).map(function (l) { return l.name; }) : []; }
  function lnPaint() {
    var box = $("ed-lanes-list"), note = $("ed-lanes-note"), pv = $("ed-lanes-preview"), sv = $("ed-lanes-save"); if (!box) return;
    clear(box);
    var i = LN.info;
    if (!i) { note.textContent = "Checking this song's loops…"; pv.disabled = sv.disabled = true; return; }
    if (!i.supported) { note.textContent = i.reason; pv.disabled = sv.disabled = true; return; }
    var on = i.lanes.filter(function (l) { return !l.muted; });
    i.lanes.forEach(function (l) {
      var soloed = on.length === 1 && i.lanes.length > 1 && !l.muted;
      var also = l.also_silences && l.also_silences.length ? " Also silences: " + l.also_silences.join(", ") + "." : "";
      var mute = h("button", { type: "button", "data-lane": "mute", "data-name": l.name, "aria-pressed": String(l.muted), "aria-label": "Mute " + l.name, text: "Mute" });
      var solo = h("button", { type: "button", "data-lane": "solo", "data-name": l.name, "aria-pressed": String(soloed), "aria-label": "Solo " + l.name, text: "Solo" });
      if (!l.toggle) { mute.disabled = solo.disabled = true; }
      box.appendChild(h("div", { class: "lane row" + (l.muted ? " off" : ""), "data-lane-name": l.name, "data-muted": String(l.muted) },
        h("strong", { text: l.name }), mute, solo, h("span", { class: "muted small", text: (l.reason || "") + also })));
    });
    note.textContent = lnMuted().length ? "Muted in the code now: " + lnMuted().join(", ") + ". Preview it, then save." : "Mute or solo a loop to write it into the code.";
    pv.disabled = false; sv.disabled = lnMuted().join(",") === LN.first;
  }
  function lnInspect(first) {
    var d = E.d, ta = lnArea(), k = LN.key, n = ++LN.seq; if (!d || !ta) return;
    api("visual/lanes/inspect", { method: "POST", body: { engine: d.song.engine, entry: d.song.entry, text: ta.value } }).then(function (r) {
      if (!E.open || LN.key !== k || n !== LN.seq) return;
      LN.info = r.ok && r.data ? r.data : { supported: false, reason: "Could not check this song's loops (" + r.status + ")." };
      if (first) LN.first = lnMuted().join(",");
      lnPaint();
    }, function () { if (LN.key === k) { LN.info = { supported: false, reason: "Connection lost while checking the loops." }; lnPaint(); } });
  }
  function lnApply(muted) {
    var d = E.d, ta = lnArea(); if (!d || !ta) return;
    edMsg("", "Writing the loop mutes into the code…");
    api("visual/lanes/transform", { method: "POST", body: { engine: d.song.engine, entry: d.song.entry, text: ta.value, muted: muted } }).then(function (r) {
      if (!r.ok || !r.data || typeof r.data.text !== "string") { edMsg("bad", "Not changed: " + errText(r)); return; }
      ta.value = r.data.text; edStoreDraft(); LN.seq++; LN.info = { supported: r.data.supported, reason: r.data.reason, lanes: r.data.lanes }; edMsg("", ""); lnPaint();
    }, function () { edMsg("bad", "Connection lost: nothing was changed."); });
  }
  function lnClick(b) {
    if (b.dataset.lane === "preview") return edTry();
    if (b.dataset.lane === "save") return edSave();
    var name = b.dataset.name, i = LN.info; if (!i || !i.supported) return;
    var muted = lnMuted();
    if (b.dataset.lane === "mute") muted = muted.indexOf(name) >= 0 ? muted.filter(function (n) { return n !== name; }) : muted.concat(name);
    else {
      var others = i.lanes.map(function (l) { return l.name; }).filter(function (n) { return n !== name; });
      var soloed = others.length && others.every(function (n) { return muted.indexOf(n) >= 0; }) && muted.indexOf(name) < 0;
      muted = soloed ? [] : others;                                  // solo = every other lane muted; solo again = back to nothing muted
    }
    lnApply(muted);
  }
  function lnSync() {
    var d = E.d, host = $("ed-visual"), k = E.sid + "/" + E.rev; if (!d || !host) return;
    if (!$("ed-lanes") || LN.key !== k) {
      LN.key = k; LN.info = null; LN.seq++;
      var old = $("ed-lanes"); if (old) old.remove();
      host.appendChild(h("div", { id: "ed-lanes" }, h("h2", { text: "Loops" }), h("div", { id: "ed-lanes-list" }),
        h("div", { class: "row zone" }, h("button", { id: "ed-lanes-preview", type: "button", "data-lane": "preview", text: "Preview unsaved code", disabled: "" }),
          h("button", { id: "ed-lanes-save", type: "button", "data-lane": "save", class: "primary", text: "Save loop mutes as new revision", disabled: "" }),
          h("span", { id: "ed-lanes-note", class: "muted small", role: "status" }))));
      lnPaint(); lnInspect(true);
    }
  }
  document.addEventListener("focusout", function (e) { if (E.open && LN.info && e.target.matches && e.target.matches("#ed-left textarea.src")) lnInspect(false); });
  var VIS = { t: null, prev: {}, ctx: null, pre: null, an: null, buf: null, nodes: [], muted: {}, solo: {}, key: "", tok: null, wave: null, draft: null, raf: 0, cols: [], bad: false, coded: [], code: null };
  function visEnsure() {
    if (VIS.bad) return false;
    if (!VIS.ctx) {
      var ctx = null;
      try {
        var AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) throw new Error("no AudioContext");
        ctx = new AC();
        var pre = ctx.createGain(), an = ctx.createAnalyser();
        an.fftSize = 4096; an.smoothingTimeConstant = 0; an.minDecibels = -100; an.maxDecibels = 0;       // smoothing is done per second in visFrame, so it does not depend on the frame rate
        an.connect(ctx.destination);
        var sp = ctx.createMediaElementSource(PV.audio);          // from here PV is heard only through the graph: connect it at once
        sp.connect(pre);
        try { ctx.createMediaElementSource(TRY.audio).connect(pre); } catch (e2) {}
        VIS.ctx = ctx; VIS.pre = pre; VIS.an = an; VIS.buf = new Float32Array(an.frequencyBinCount);
        visWire();
      } catch (e) {
        if (!VIS.ctx) { VIS.bad = true; var m = $("ed-vis-note"); if (m) m.textContent = "This browser cannot analyse audio: playing still works."; }
        return false;
      }
    }
    visResume();
    return true;
  }
  function visResume() { if (VIS.ctx && VIS.ctx.state === "suspended") { try { VIS.ctx.resume().catch(function () {}); } catch (e) {} } }
  /* the ranges that stay audible: a soloed band wins over every mute; adjacent kept bands merge. null = nothing muted (bypass) */
  function visKept() {
    var soloed = BANDS.some(function (b) { return VIS.solo[b[0]]; });
    var keep = BANDS.map(function (b) { return soloed ? !!VIS.solo[b[0]] : !VIS.muted[b[0]]; });
    if (keep.every(Boolean)) return null;
    var out = [], cur = null;
    BANDS.forEach(function (b, i) {
      if (!keep[i]) { cur = null; return; }
      if (cur) cur[1] = b[2]; else { cur = [b[1], b[2]]; out.push(cur); }
    });
    return out;
  }
  function visWire() {
    if (!VIS.ctx) return;
    VIS.pre.disconnect();
    VIS.nodes.forEach(function (n) { try { n.disconnect(); } catch (e) {} });
    VIS.nodes = [];
    var kept = visKept();
    if (!kept) { VIS.pre.connect(VIS.an); return; }
    var mix = VIS.ctx.createGain();
    mix.connect(VIS.an); VIS.nodes.push(mix);
    kept.forEach(function (r) {
      var tail = VIS.pre;
      [["highpass", r[0]], ["lowpass", r[1]]].forEach(function (e) {
        if (!e[1]) return;                                         // 0 Hz low edge / open top edge: no filter on that side
        VIS_Q.forEach(function (q) {
          var f = VIS.ctx.createBiquadFilter();
          f.type = e[0]; f.frequency.value = e[1]; f.Q.value = 20 * Math.log10(q);       // Q of a low/high-pass is in dB
          tail.connect(f); VIS.nodes.push(f); tail = f;
        });
      });
      tail.connect(mix);
    });
  }
  function visReset() {
    VIS.muted = {}; VIS.solo = {};
    if (VIS.ctx) visWire();
  }
  function visDur() {
    var d = VIS.draft ? TRY.audio.duration : PV.audio.duration;
    if (VIS.draft) return isFinite(d) && d > 0 ? d : TRY.dur || VIS.draft.wave.duration_s || 0;
    return PV.key === edPlayKey() && isFinite(d) && d > 0 ? d : (VIS.wave && VIS.wave.duration_s) || (E.d && renderOf(E.d.summary).checks || {}).duration_s || 0;
  }
  function visPlayhead() {
    var ph = $("ed-vis-head"); if (!ph) return;
    var dur = visDur(), pos = VIS.draft ? TRY.audio.currentTime : PV.key === edPlayKey() ? PV.audio.currentTime : 0;
    ph.style.left = (dur ? Math.max(0, Math.min(1, pos / dur)) * 100 : 0) + "%";
  }
  ["timeupdate", "play", "pause", "ended", "loadedmetadata", "durationchange", "seeked"].forEach(function (ev) { PV.audio.addEventListener(ev, visPlayhead); TRY.audio.addEventListener(ev, visPlayhead); });
  function visPlaying() { return !PV.audio.paused || !TRY.audio.paused; }
  /* one animation frame: the loudest bin of each band is its level, the bars show eight slices of it. The loop runs only while audio plays,
     so pausing freezes the bars where they were. */
  function visFrame() {
    VIS.raf = 0;
    if (!VIS.an || !VIS.cols.length || !$("ed-visual") || !E.open) return;
    if (!visPlaying()) { VIS.t = null; return; }                   // paused or ended: keep what was last drawn, do not read the now-silent analyser
    VIS.an.getFloatFrequencyData(VIS.buf);
    var now = performance.now(), dt = VIS.t == null ? 0 : Math.min(2, (now - VIS.t) / 1000); VIS.t = now;
    function sm(key, v) { var p = VIS.prev[key]; var r = p === undefined ? v : Math.max(v, p - VIS_FALL * dt); VIS.prev[key] = r; return r; }
    var hz = VIS.ctx.sampleRate / VIS.an.fftSize, nyq = VIS.ctx.sampleRate / 2, n = VIS.buf.length;
    function peak(lo, hi) {                                       // loudest bin whose centre is in [lo, hi); the nearest bin when none is
      var a = Math.max(1, Math.ceil(lo / hz)), b = Math.min(n - 1, Math.ceil(hi / hz) - 1), m = VIS_FLOOR - 10, i;
      if (b < a) { a = b = Math.min(n - 1, Math.max(1, Math.round((lo + hi) / 2 / hz))); }
      for (i = a; i <= b; i++) if (VIS.buf[i] > m) m = VIS.buf[i];
      return m;
    }
    BANDS.forEach(function (b, i) {
      var c = VIS.cols[i], lo = b[1], hi = b[2] == null ? nyq : Math.min(b[2], nyq), g = c.cv.getContext("2d");
      var dsp = Math.max(lo, 20), top = b[2] == null ? Math.min(nyq, 16000) : hi, lv = sm(b[0], peak(lo, hi));
      c.el.dataset.db = String(Math.round(lv * 10) / 10);
      c.db.textContent = lv <= VIS_FLOOR ? "—" : Math.round(lv) + " dB";
      g.clearRect(0, 0, c.cv.width, c.cv.height);
      g.fillStyle = c.el.classList.contains("off") ? "#5a4a66" : "#eda4e1";
      var bw = c.cv.width / VIS_BARS, k;
      for (k = 0; k < VIS_BARS; k++) {
        var e0 = dsp * Math.pow(top / dsp, k / VIS_BARS), e1 = dsp * Math.pow(top / dsp, (k + 1) / VIS_BARS);
        var v = Math.max(0, Math.min(1, (sm(b[0] + k, peak(e0, e1)) - VIS_FLOOR) / -VIS_FLOOR)), ht = Math.round(v * (c.cv.height - 2));
        g.fillRect(k * bw + 2, c.cv.height - ht, bw - 4, ht);
      }
    });
    visPlayhead();
    if (visPlaying()) VIS.raf = requestAnimationFrame(visFrame); else VIS.t = null;
  }
  function visKick() { if (!VIS.raf && VIS.ctx && VIS.cols.length) VIS.raf = requestAnimationFrame(visFrame); }
  [PV.audio, TRY.audio].forEach(function (a) { ["play", "playing", "seeked"].forEach(function (ev) { a.addEventListener(ev, visKick); }); });
  function visPaintStates() {
    BANDS.forEach(function (b, i) {
      var c = VIS.cols[i]; if (!c) return;
      var soloed = BANDS.some(function (x) { return VIS.solo[x[0]]; }), off = soloed ? !VIS.solo[b[0]] : !!VIS.muted[b[0]];
      c.el.classList.toggle("off", off); c.el.dataset.muted = String(!!VIS.muted[b[0]]); c.el.dataset.solo = String(!!VIS.solo[b[0]]);
      c.mute.setAttribute("aria-pressed", String(!!VIS.muted[b[0]])); c.soloBtn.setAttribute("aria-pressed", String(!!VIS.solo[b[0]]));
    });
    visCodePaint();
    var r = $("ed-vis-reset"); if (r) r.disabled = !Object.keys(VIS.muted).some(function (k) { return VIS.muted[k]; }) && !Object.keys(VIS.solo).some(function (k) { return VIS.solo[k]; });
  }
  /* ---- band mutes written into the song's code (card 4455bf3b S3): the server only transforms text; the result goes into the entry
     textarea and is saved by edSave(), the one save path. VIS.coded is what the code says now, VIS.muted what the buttons say. ---- */
  function visEntryArea() { return E.d && E.d.song ? document.querySelector('#ed-left textarea.src[data-file="' + String(E.d.song.entry).replace(/"/g, '\\"') + '"]') : null; }
  function visMutedList() { return BANDS.map(function (b) { return b[0]; }).filter(function (n) { return VIS.muted[n]; }); }
  function visCodePaint() {
    var btn = $("ed-vis-save"), note = $("ed-vis-code-note"); if (!btn || !note) return;
    var c = VIS.code, now = visMutedList().join(","), was = VIS.coded.join(",");
    btn.disabled = !(c && c.supported) || now === was;
    note.textContent = !c ? "Checking whether this song's code can take a band mute…" : !c.supported ? c.reason
      : VIS.coded.length ? "In the code now: " + VIS.coded.join(", ") + ". Change the muted bands, then save." : "Mute bands above, then write them into the code.";
    BANDS.forEach(function (b, i) { if (VIS.cols[i]) VIS.cols[i].el.dataset.coded = String(VIS.coded.indexOf(b[0]) >= 0); });
  }
  function visInspect() {
    var d = E.d, ta = visEntryArea(), k = VIS.key; if (!d) return;
    VIS.code = null; visCodePaint();
    var body = { engine: d.song.engine, entry: d.song.entry, text: ta ? ta.value : "" };
    api("visual/inspect", { method: "POST", body: body }).then(function (r) {
      if (!E.open || VIS.key !== k) return;
      VIS.code = r.ok && r.data ? r.data : { supported: false, reason: "Could not check this song's code (" + r.status + ")." };
      if (!ta && VIS.code.supported) VIS.code = { supported: false, reason: "This revision has no editable entry file." };
      VIS.coded = VIS.code.supported ? VIS.code.muted || [] : [];
      VIS.muted = {}; VIS.coded.forEach(function (n) { VIS.muted[n] = true; });
      if (VIS.ctx) visWire();
      visPaintStates();
    }, function () { if (VIS.key === k) { VIS.code = { supported: false, reason: "Connection lost while checking the code." }; visCodePaint(); } });
  }
  function visSaveCode(clear) {
    var d = E.d, ta = visEntryArea(); if (!d || !ta || !VIS.code || !VIS.code.supported) return;
    var btn = $("ed-vis-save"); btn.disabled = true; edMsg("", "Writing the band mutes into the code…");
    api("visual/transform", { method: "POST", body: { engine: d.song.engine, entry: d.song.entry, text: ta.value, bands: clear === true ? [] : visMutedList() } }).then(function (r) {
      if (!r.ok || !r.data || typeof r.data.text !== "string") { edMsg("bad", "Band mutes not written: " + errText(r)); visCodePaint(); return; }
      ta.value = r.data.text; edStoreDraft(); edSave();
    }, function () { edMsg("bad", "Connection lost: nothing was changed."); visCodePaint(); });
  }
  function edVisualClick(b) {
    var name = b.dataset.band, what = b.dataset.vis;
    if (what === "save-code") return visSaveCode();
    if (what === "reset-code") return visSaveCode(true);
    if (what === "reset") visReset();
    else if (what === "mute") { if (VIS.muted[name]) delete VIS.muted[name]; else VIS.muted[name] = true; visWire(); }
    else if (what === "solo") { if (VIS.solo[name]) delete VIS.solo[name]; else VIS.solo[name] = true; visWire(); }
    visPaintStates(); visResume();
  }
  function visDrawWave() {
    var cv = $("ed-vis-wave"), w = VIS.draft ? VIS.draft.wave : VIS.wave; if (!cv || !w) return;
    cv.dataset.src = VIS.draft ? "draft" : "saved";
    var g = cv.getContext("2d"), n = w.buckets, mid = cv.height / 2;
    g.clearRect(0, 0, cv.width, cv.height); g.fillStyle = "#b878b6";
    for (var i = 0; i < n; i++) {
      var x = Math.floor(i * cv.width / n), y0 = mid - w.max[i] * mid, y1 = mid - w.min[i] * mid;
      g.fillRect(x, y0, Math.max(1, cv.width / n), Math.max(1, y1 - y0));
    }
  }
  /* built once per revision; edRenderRight's 2 s poll never touches #ed-visual, and this only flips the hint and loads the peaks */
  function edVisualSync() {
    var d = E.d, host = $("ed-visual"), k = E.sid + "/" + E.rev; if (!d || !host) return;
    if (VIS.key !== k) {
      VIS.key = k; VIS.tok = null; VIS.wave = null; VIS.cols = []; visReset();
      clear(host);
      host.appendChild(h("h2", { text: "Spectrum" }));
      host.appendChild(h("p", { id: "ed-vis-hint", class: "muted", text: "Render to see it" }));
      var body = h("div", { id: "ed-vis-body", hidden: "" });
      var wv = h("div", { id: "ed-vis-wavebox", class: "vis-wave", title: "Click to seek", "aria-label": "Waveform of this revision: click to seek" },
        h("canvas", { id: "ed-vis-wave", width: "1000", height: "80", "aria-hidden": "true" }), h("div", { id: "ed-vis-head", class: "vis-head" }));
      wv.addEventListener("click", function (e) {
        var r = wv.getBoundingClientRect(), dur = visDur(); if (!r.width || !dur) return;
        var at = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * dur;
        if (VIS.draft) { seekAudio(TRY.audio, at); edTryUpdate(); visPlayhead(); return; }
        pvLoad(E.sid, E.rev, E.d && E.d.render_token);
        seekAudio(PV.audio, at); edUpdatePlay(); visPlayhead();
      });
      body.appendChild(wv);
      var grid = h("div", { class: "vis-bands" });
      BANDS.forEach(function (b) {
        var rng = b[2] == null ? "above " + b[1] / 1000 + " kHz" : b[1] === 0 ? "below " + b[2] + " Hz" : (b[1] >= 1000 ? b[1] / 1000 + "–" + b[2] / 1000 + " kHz" : b[1] + "–" + (b[2] >= 1000 ? b[2] / 1000 + " kHz" : b[2] + " Hz"));
        var cv = h("canvas", { class: "vis-bars", width: "160", height: "96", "aria-hidden": "true" }), db = h("span", { class: "vis-db time", text: "—" });
        var mute = h("button", { type: "button", "data-vis": "mute", "data-band": b[0], "aria-pressed": "false", "aria-label": "Mute " + b[0], text: "Mute" });
        var solo = h("button", { type: "button", "data-vis": "solo", "data-band": b[0], "aria-pressed": "false", "aria-label": "Solo " + b[0], text: "Solo" });
        var el = h("div", { class: "vis-band", "data-band": b[0], "data-db": "", "data-muted": "false", "data-solo": "false" },
          cv, h("strong", { text: b[0] }), h("small", { class: "muted", text: rng }), db, h("div", { class: "row" }, mute, solo));
        grid.appendChild(el);
        VIS.cols.push({ el: el, cv: cv, db: db, mute: mute, soloBtn: solo });
      });
      body.appendChild(grid);
      body.appendChild(h("div", { class: "row" }, h("button", { id: "ed-vis-reset", type: "button", "data-vis": "reset", class: "quiet", text: "Reset", disabled: "" }),
        h("span", { id: "ed-vis-note", class: "muted small", text: "Listening to a band mute is an approximate browser audition: it changes nothing that is saved." })));
      body.appendChild(h("div", { class: "row zone" }, h("button", { id: "ed-vis-save", type: "button", "data-vis": "save-code", class: "primary", disabled: "", text: "Save band mutes as new revision" }),
        h("span", { id: "ed-vis-code-note", class: "muted small", role: "status" })));
      host.appendChild(body);
      visPaintStates();
      visInspect();
    }
    var has = !!(d.preview_available || d.older_render), tok = has ? (d.render_token || "older") : null;
    $("ed-vis-hint").hidden = has; $("ed-vis-body").hidden = !has;
    if (tok !== VIS.tok) {
      VIS.tok = tok; VIS.wave = null;
      var cv0 = $("ed-vis-wave"); if (cv0) cv0.getContext("2d").clearRect(0, 0, cv0.width, cv0.height);
      if (has) {
        var sid = E.sid, rev = E.rev;
        api("library/songs/" + encodeURIComponent(sid) + "/revisions/" + rev + "/waveform").then(function (r) {
          if (!E.open || VIS.key !== sid + "/" + rev || VIS.tok !== tok || !r.ok || !r.data) return;
          VIS.wave = r.data; visDrawWave(); visPlayhead();
        }, function () {});
      }
    }
    visPlayhead();
  }
  function edActiveLabels(d) {
    var rows = d.feedback || [], gone = {};
    rows.forEach(function (l) { if (l.action === "retract") gone[l.ref] = true; });
    return rows.filter(function (l) { return l.action === "label" && !gone[l.id]; });
  }
  function edLabelText(l) {
    var what = l.scope === "element" ? l.element + (l.t_start_s != null || l.t_end_s != null ? " (" + (l.t_start_s != null ? l.t_start_s : 0) + "–" + (l.t_end_s != null ? l.t_end_s : "end") + " s)" : "") : "whole revision";
    return (l.verdict === "like" ? "👍 Like" : "👎 Dislike") + " · " + what + (l.note ? " · “" + l.note + "”" : "");
  }
  function edRenderRight() {
    var d = E.d; if (!d) return;
    var sm = d.summary, rs = renderOf(sm), row = songRow(E.sid), jb = S.jobs[jobKey(E.sid, E.rev)];
    var key = JSON.stringify([E.sid, E.rev, rs, d.preview_available, d.older_render, d.scorecard, d.feedback, row && row.revisions, row && row.current_revision, jb && jb.state, VIS.code && VIS.code.supported, VIS.coded.join(",")]);
    if (key === E.key) { edUpdatePlay(); return; }
    E.key = key;
    var box = clear($("ed-render")), canPlay = d.preview_available || d.older_render;
    box.appendChild(h("h2", { text: "Render and play" }));
    box.appendChild(h("p", { class: "muted small", id: "ed-render-state", text: RENDER_LABEL[rs.state] ? RENDER_LABEL[rs.state] + (rs.state === "failed" || rs.state === "none" ? ": " + renderLine(rs) : "") : rs.state }));
    var ctl = h("div", { class: "row" });
    if (canPlay) {
      ctl.appendChild(h("button", { id: "ed-play", type: "button", class: "primary", "data-ed": "play", text: "▶ Play" }));
      ctl.appendChild(h("span", { class: "time", id: "ed-time" }));
    }
    ctl.appendChild(renderControl(E.sid, E.rev, rs));
    box.appendChild(ctl);
    if (rs.state === "failed" && d.parent) {         // a revision that cannot render must never be a dead end: back to the parent, or the band mutes out of the code
      var rec = h("div", { class: "row", id: "ed-recover" }, h("span", { class: "muted small", text: "This revision did not render, so it cannot be played or cleared." }),
        h("button", { type: "button", "data-ed": "open", "data-value": String(d.parent), id: "ed-recover-back", text: "Back to r" + d.parent }));
      if (VIS.code && VIS.code.supported && VIS.coded.length) rec.appendChild(h("button", { type: "button", id: "ed-recover-reset", "data-vis": "reset-code", text: "Take the band mutes out (new revision)" }));
      box.appendChild(rec);
    }
    if (canPlay) { box.appendChild(h("div", { class: "player seekrow" }, seekInput("ed-seek", "Seek the revision being played"))); edUpdatePlay(); }
    if (d.older_render && !d.preview_available) box.appendChild(h("p", { class: "muted small", text: "This render is from an earlier toolchain: you can listen, but it needs a fresh render before it can be cleared." }));
    $("ed-score").innerHTML = scorecardHtml(d.scorecard, sm);
    // like / dislike
    var fb = clear($("ed-fb")), labels = edActiveLabels(d);
    fb.appendChild(h("h2", { text: "Like or dislike" }));
    fb.appendChild(h("div", { class: "row" },
      h("button", { type: "button", "data-ed": "fb", "data-verdict": "like", text: "👍 Like this revision" }),
      h("button", { type: "button", "data-ed": "fb", "data-verdict": "dislike", text: "👎 Dislike this revision" })));
    var form = h("div", { class: "edform zone" });
    form.appendChild(h("label", { for: "ed-el-text", text: "Label one element (for example bass, drums, chorus)" }));
    form.appendChild(h("input", { id: "ed-el-text", type: "text", maxlength: "60" }));
    form.appendChild(h("div", { class: "row" },
      h("select", { id: "ed-el-verdict", "aria-label": "Verdict" }, h("option", { value: "like", text: "Like" }), h("option", { value: "dislike", text: "Dislike" })),
      h("input", { id: "ed-el-from", type: "number", min: "0", step: "any", placeholder: "from s", "aria-label": "From second (optional)" }),
      h("input", { id: "ed-el-to", type: "number", min: "0", step: "any", placeholder: "to s", "aria-label": "To second (optional)" })));
    form.appendChild(h("input", { id: "ed-el-note", type: "text", maxlength: "300", placeholder: "Note (optional)", "aria-label": "Note (optional)" }));
    form.appendChild(h("div", { class: "row" }, h("button", { type: "button", "data-ed": "el", text: "Add element label" }), h("span", { id: "ed-fb-msg", class: "muted small" })));
    fb.appendChild(form);
    var list = h("div", { id: "ed-labels" });
    labels.forEach(function (l) {
      list.appendChild(h("div", { class: "listitem small" }, h("div", { class: "row spread" }, h("span", { text: edLabelText(l) }),
        h("button", { type: "button", "data-ed": "retract", "data-ref": l.id, class: "quiet", text: "Retract" }))));
    });
    if (!labels.length) list.appendChild(h("p", { class: "muted small", text: "No labels on this revision yet." }));
    fb.appendChild(list);
    // history
    var hist = clear($("ed-hist"));
    hist.appendChild(h("h2", { text: "Revision history" }));
    ((row && row.revisions) || []).slice().reverse().forEach(function (v) {
      var cur = v.revision === E.rev;
      var st = statusOf(v);
      var r = h("div", { class: "listitem revrow" + (cur ? " cur" : ""), "data-rev": String(v.revision) },
        h("div", { class: "row spread" }, h("strong", { text: "r" + v.revision + (v.revision === row.current_revision ? " · current" : "") + (cur ? " · editing" : "") }),
          h("span", { class: "status " + st[1], text: st[0] })),
        h("p", { class: "muted small", text: (v.parent ? "from r" + v.parent : "first revision") + " · " + (v.created_at || "") + " · " + who(v.author) + (v.via === "editor" ? " · editor" : "") }));
      if (v.borrowed_from && v.borrowed_from.length) r.appendChild(h("p", { class: "muted small", "data-borrowed": "1", text: edBorrowedText(v.borrowed_from) }));
      if (!cur) r.appendChild(h("button", { type: "button", "data-ed": "open", "data-value": String(v.revision), text: "Edit r" + v.revision }));
      hist.appendChild(r);
    });
    edUpdatePlay();
  }
  function edBorrowedText(b) {
    return "borrowed: " + b.map(function (x) { return x.element + " from " + x.song_id + " r" + x.revision; }).join(", ");
  }
  function edPostFeedback(body, done) {
    api("library/songs/" + encodeURIComponent(E.sid) + "/revisions/" + E.rev + "/feedback", { method: "POST", body: body }).then(function (r) {
      var m = $("ed-fb-msg");
      if (!r.ok) { if (m) m.textContent = "Refused (" + r.status + "): " + errText(r); return; }
      if (m) m.textContent = ""; if (done) done(); edRefresh();
    });
  }
  function edRefresh() {
    if (!E.open) return Promise.resolve();
    var sid = E.sid, rev = E.rev;
    return api("library/songs/" + encodeURIComponent(sid) + "/revisions/" + rev).then(function (r) {
      if (!E.open || E.sid !== sid || E.rev !== rev) return;
      if (!r.ok) { if (!E.built) { clear($("ed-left")).appendChild(h("p", { class: "bad", text: "Could not load r" + rev + " of " + sid + " (" + r.status + ")." })); } return; }
      E.d = r.data; pvSync(sid, rev, r.data.render_token);
      if (!E.built) edBuild();
      edRenderRight(); edVisualSync(); lnSync();
      if (E.diffFor !== sid + "/" + rev) { E.diffFor = sid + "/" + rev; edLoadDiff(); }
    }, function () {});
  }
  function openEditor(sid, rev) {
    if (E.open && E.sid === sid && E.rev === rev) return;
    edStoreDraft();
    E.open = true; E.sid = sid; E.rev = rev; E.d = null; E.built = false; E.key = ""; E.file = null; E.diffFor = "";
    PV.audio.pause(); edTryReset();
    ["ed-left", "ed-visual", "ed-render", "ed-score", "ed-fb", "ed-hist"].forEach(function (id) { clear($(id)); });
    VIS.key = ""; VIS.cols = []; visReset();
    $("ed-diff").hidden = true; edBanner(0);
    if (CH.sid !== sid) { CH.sid = sid; CH.key = ""; CH.seen = null; CH.count = 0; edChatBuild(); }          // same song, other revision: the conversation stays
    $("ed-left").appendChild(h("p", { class: "muted", text: "Loading…" }));
    $("ed-title").textContent = "Edit song"; $("ed-sub").textContent = "";
    clearInterval(E.timer); E.timer = setInterval(function () { if (!document.hidden) { edRefresh(); edChatPoll(); } }, 2000);
    edRefresh(); edChatPoll();
  }
  function closeEditor() {
    if (!E.open) return;
    edStoreDraft(); E.open = false; E.built = false; clearInterval(E.timer); PV.audio.pause(); edTryReset();
    VIS.key = ""; VIS.cols = []; VIS.tok = null; VIS.wave = null; visReset();     // band state is per song+revision and gone with the view: back to a straight wire
  }
  $("view-edit").addEventListener("input", function (e) { if (e.target.closest("#ed-left")) edStoreDraft(); });
  $("view-edit").addEventListener("click", function (e) {
    var b = e.target.closest("button"); if (!b || b.disabled) return;
    if (b.dataset.vis) return edVisualClick(b);
    if (b.dataset.lane) return lnClick(b);
    if (b.id === "ed-save") return edSave();
    if (b.id === "ed-try") return edTry();
    if (b.id === "ed-try-play") return edTryPlay();
    if (b.id === "ed-chat-send") return edChatSend();
    if (b.id === "ed-discard") {
      ask("Discard your changes?", "The editor goes back to r" + E.rev + " as it was saved. Nothing on the server changes.", "Discard", function () {
        try { localStorage.removeItem(edDraftKey()); } catch (err) {}
        E.built = false; E.key = ""; edBuild(); edRenderRight(); edMsg("", "");
      });
      return;
    }
    if (b.dataset.edFile) return edShowFile(b.dataset.edFile);
    var a = b.dataset.ed;
    if (a === "play") return edTogglePlay();
    if (a === "open") { location.hash = "edit/" + E.sid + "/" + b.dataset.value; return; }
    if (a === "att-play") return toggleResult(b.dataset.sid, parseInt(b.dataset.rev, 10));
    if (a === "load-new") { location.hash = "edit/" + E.sid + "/" + b.dataset.value; return; }
    if (a === "keep-mine") { edBanner(0); return; }
    if (a === "fb") return edPostFeedback({ verdict: b.dataset.verdict });
    if (a === "retract") return edPostFeedback({ retract: b.dataset.ref });
    if (a === "el") {
      var txt = $("ed-el-text").value.trim(), body = { verdict: $("ed-el-verdict").value, element: txt };
      if (!txt) { $("ed-fb-msg").textContent = "Name the element first (for example bass)."; return; }
      if ($("ed-el-from").value !== "") body.t_start_s = Number($("ed-el-from").value);
      if ($("ed-el-to").value !== "") body.t_end_s = Number($("ed-el-to").value);
      if ($("ed-el-note").value.trim()) body.note = $("ed-el-note").value.trim();
      edPostFeedback(body, function () { $("ed-el-text").value = ""; $("ed-el-from").value = ""; $("ed-el-to").value = ""; $("ed-el-note").value = ""; });
    }
  });

  /* ---- song editor chat (P2): one conversation per song. The server decides which audio a reply may show: an attachment is a
     revision with a state (playable / failed + gate / rendering), read from the render jobs at every poll, never from the agent's text. ---- */
  var CH = { sid: null, key: "", seen: null, count: 0, pending: 0 };
  function edChatBuild() {
    var box = clear($("ed-chat"));
    box.appendChild(h("h2", { text: "Ask the song editor" }));
    box.appendChild(h("p", { class: "muted small", text: "It reads this song and your likes and dislikes, and saves every change as a new revision that is not cleared. A revision plays here only after its render passed the checks." }));
    box.appendChild(h("div", { id: "ed-chat-list", class: "edchat", "aria-live": "polite" }));
    box.appendChild(h("label", { for: "ed-chat-text", text: "Message" }));
    box.appendChild(h("textarea", { id: "ed-chat-text", class: "small", rows: "2", maxlength: "4000", placeholder: "For example: make the bass an octave lower" }));
    box.appendChild(h("div", { class: "row" }, h("button", { id: "ed-chat-send", type: "button", class: "primary", text: "Send" }), h("span", { id: "ed-chat-msg", class: "muted small", role: "status" })));
  }
  function edAttNode(sid, a) {
    var n = h("div", { class: "edatt", "data-att": String(a.revision) });
    n.appendChild(h("strong", { text: "r" + a.revision }));
    if (a.state === "playable" && a.can_play) {
      n.appendChild(document.createTextNode(" · " + fmt(a.duration_s) + " · "));
      n.appendChild(h("button", { type: "button", class: "rp-btn", "data-ed": "att-play", "data-key": sid + "/" + a.revision, "data-sid": sid, "data-rev": String(a.revision), text: "▶ Play result" }));
      n.appendChild(rpSeekNode(sid + "/" + a.revision, a.duration_s, "Seek r" + a.revision));
      n.appendChild(h("p", { class: "muted small", text: "Not cleared: it airs only after you clear it in Library." }));
    } else if (a.state === "rendering") {
      n.appendChild(h("span", { class: "status warn", "data-att-state": "rendering", text: " rendering…" }));
    } else if (a.state === "failed") {
      n.appendChild(h("span", { class: "status bad", "data-att-state": "failed", text: " render failed: " + (a.gate || "the checks did not pass") }));
    } else {
      n.appendChild(h("span", { class: "muted small", text: " no render yet" }));
    }
    if (a.revision !== E.rev) n.appendChild(h("button", { type: "button", class: "quiet", "data-ed": "open", "data-value": String(a.revision), text: "Edit r" + a.revision }));
    return n;
  }
  function edChatRender(msgs) {
    var key = JSON.stringify(msgs); if (key === CH.key) return; CH.key = key;
    var list = $("ed-chat-list"); if (!list) return;
    var atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
    clear(list);
    if (!msgs.length) list.appendChild(h("p", { class: "muted small", text: "No messages yet." }));
    msgs.forEach(function (m) {
      var n = h("div", { class: "edmsg " + m.role, "data-msg": String(m.id) });
      n.appendChild(h("div", { class: "row spread small muted" }, h("span", { text: m.role === "operator" ? "You (on r" + m.base_revision + ")" : "Editor" }),
        m.role === "operator" && m.state !== "done" ? pill(m.state, m.state === "failed" || m.state === "unavailable" ? "bad" : "warn") : null));
      n.appendChild(h("div", { text: m.text }));
      (m.attachments || []).forEach(function (a) { n.appendChild(edAttNode(m.song_id, a)); });
      list.appendChild(n);
    });
    if (atBottom || msgs.length > CH.count) list.scrollTop = list.scrollHeight;
    CH.count = msgs.length;
    syncResultButtons();
  }
  function edBanner(rev) {
    var b = $("ed-banner"); clear(b);
    if (!rev) { b.hidden = true; return; }
    b.hidden = false;
    b.appendChild(h("p", { text: "The editor saved r" + rev + " while you have unsaved changes on r" + E.rev + "." }));
    b.appendChild(h("div", { class: "row" }, h("button", { type: "button", class: "primary", "data-ed": "load-new", "data-value": String(rev), text: "Load r" + rev }),
      h("button", { type: "button", "data-ed": "keep-mine", text: "Keep mine" })));
  }
  function edChatPoll() {
    var sid = E.sid; if (!E.open || !sid) return Promise.resolve();
    return api("editor/songs/" + encodeURIComponent(sid) + "/chat?after=0").then(function (r) {
      if (!E.open || E.sid !== sid || !r.ok || !r.data) return;
      var msgs = r.data.messages || [];
      edChatRender(msgs);
      var top = msgs.reduce(function (a, m) { return Math.max(a, m.id); }, 0);
      if (CH.seen === null) { CH.seen = top; return; }                       // the first read of a song only marks what was already there
      var fresh = msgs.filter(function (m) { return m.id > CH.seen && m.role === "editor"; });
      CH.seen = top;
      var made = 0;
      fresh.forEach(function (m) { (m.attachments || []).forEach(function (a) { if (a.revision > made) made = a.revision; }); });
      if (made && made !== E.rev) {
        if (!edDirty()) { toast("The editor saved r" + made + ": loaded."); location.hash = "edit/" + sid + "/" + made; }
        else { CH.pending = made; edBanner(made); }
      }
    }, function () {});
  }
  function edChatSend() {
    var t = $("ed-chat-text"), text = t.value.trim(), m = $("ed-chat-msg");
    if (!text) { m.textContent = "Write a message first."; return; }
    $("ed-chat-send").disabled = true; m.textContent = "";
    api("editor/songs/" + encodeURIComponent(E.sid) + "/chat", { method: "POST", body: { text: text, base_revision: E.rev } }).then(function (r) {
      $("ed-chat-send").disabled = false;
      if (!r.ok) { m.textContent = "Not sent (" + r.status + "): " + errText(r); return; }
      t.value = ""; edChatPoll();
    }, function () { $("ed-chat-send").disabled = false; m.textContent = "Connection lost: your message is still here."; });
  }
  /* ---- line diff of this revision against its parent (no dependency): common prefix and suffix trimmed, LCS on the middle ---- */
  function edDiffLines(a, b) {
    var i = 0, ea = a.length, eb = b.length;
    while (i < ea && i < eb && a[i] === b[i]) i++;
    while (ea > i && eb > i && a[ea - 1] === b[eb - 1]) { ea--; eb--; }
    var ops = a.slice(0, i).map(function (s) { return [" ", s]; }), ma = a.slice(i, ea), mb = b.slice(i, eb), n = ma.length, m = mb.length;
    if (n * m > 4000000) { ma.forEach(function (s) { ops.push(["-", s]); }); mb.forEach(function (s) { ops.push(["+", s]); }); }
    else {
      var L = [], x, y;
      for (x = 0; x <= n; x++) L.push(new Array(m + 1).fill(0));
      for (x = n - 1; x >= 0; x--) for (y = m - 1; y >= 0; y--) L[x][y] = ma[x] === mb[y] ? L[x + 1][y + 1] + 1 : Math.max(L[x + 1][y], L[x][y + 1]);
      x = 0; y = 0;
      while (x < n && y < m) {
        if (ma[x] === mb[y]) { ops.push([" ", ma[x]]); x++; y++; }
        else if (L[x + 1][y] >= L[x][y + 1]) { ops.push(["-", ma[x]]); x++; }
        else { ops.push(["+", mb[y]]); y++; }
      }
      while (x < n) ops.push(["-", ma[x++]]);
      while (y < m) ops.push(["+", mb[y++]]);
    }
    for (var k = ea; k < a.length; k++) ops.push([" ", a[k]]);
    return ops;
  }
  function edDiffNode(name, oldText, newText) {
    var ops = edDiffLines(edNorm(oldText).split("\n"), edNorm(newText).split("\n")), keep = {}, ctx = 2;
    ops.forEach(function (o, i) { if (o[0] !== " ") for (var k = Math.max(0, i - ctx); k <= Math.min(ops.length - 1, i + ctx); k++) keep[k] = true; });
    var pre = h("pre", { class: "diff", "aria-label": "Changes in " + name }), gap = false, changed = 0;
    ops.forEach(function (o, i) {
      if (!keep[i]) { gap = true; return; }
      if (gap && pre.childNodes.length) { pre.appendChild(h("span", { class: "gap", text: "…\n" })); }
      gap = false;
      if (o[0] !== " ") changed++;
      pre.appendChild(h("span", { class: o[0] === "+" ? "add" : o[0] === "-" ? "del" : "", text: o[0] + " " + o[1] + "\n" }));
    });
    return changed ? h("div", {}, h("h3", { text: name }), pre) : null;
  }
  function edLoadDiff() {
    var box = $("ed-diff"), sid = E.sid, rev = E.rev, d = E.d, parent = d && d.parent;
    if (!parent) { box.hidden = true; return Promise.resolve(); }
    return api("library/songs/" + encodeURIComponent(sid) + "/revisions/" + parent).then(function (r) {
      if (!E.open || E.sid !== sid || E.rev !== rev || !r.ok) return;
      var old = {}, nodes = [];
      (r.data.files || []).forEach(function (f) { if (f.text != null && f.name !== "song.json") old[f.name] = f.text; });
      (E.d.files || []).forEach(function (f) {
        if (f.text == null || f.name === "song.json") return;
        var n = edDiffNode(f.name, old[f.name] == null ? "" : old[f.name], f.text); if (n) nodes.push(n);
        delete old[f.name];
      });
      Object.keys(old).forEach(function (name) { var n = edDiffNode(name, old[name], ""); if (n) nodes.push(n); });
      clear(box); box.hidden = false;
      box.appendChild(h("h2", { text: "Changes from r" + parent }));
      if (!nodes.length) box.appendChild(h("p", { class: "muted small", text: "No source text changed (parameters, seed or title only)." }));
      nodes.forEach(function (n) { box.appendChild(n); });
    }, function () {});
  }

  /* ---------- wiring ---------- */
  function showTab(name) {
    if (name === "onairview") { location.href = API + "onair/" + location.search; return; }   // #onairview alias of the broadcast view
    if (name === "main") return;                                                                 // the skip link, not a tab
    var ed = /^edit\/([a-z0-9-]+)\/(\d+)$/.exec(name);                                          // #edit/<song>/<rev>: the editor, under the Library tab
    S.tab = ed || name === "library" ? "library" : name === "dj" ? name : "onair";
    if (S.tab !== "library") PV.audio.pause();                                                  // the preview controls live in Library
    if (S.tab !== "dj") RP.audio.pause();                                                       // and the result player in DJ
    ["onair", "library", "dj"].forEach(function (t) {
      $("view-" + t).hidden = t !== S.tab || (t === "library" && !!ed);
      if (t === S.tab) $("tab-" + t).setAttribute("aria-current", "page"); else $("tab-" + t).removeAttribute("aria-current");
    });
    $("view-edit").hidden = !ed;
    if (ed) openEditor(ed[1], parseInt(ed[2], 10)); else if (E.open) closeEditor();
  }
  window.addEventListener("hashchange", function () { showTab(location.hash.slice(1)); });
  $("play").addEventListener("click", function () {
    if (Player.wanted) { Player.stop(); $("play").textContent = "▶ Listen"; } else { TRY.audio.pause(); RP.audio.pause(); PV.audio.pause(); Player.start(); $("play").textContent = "■ Stop stream"; }
    renderNow();
  });
  $("lineups").addEventListener("change", renderLineups);
  $("render-all").addEventListener("click", renderAll);
  $("lineup-queue").addEventListener("click", queueLineup);
  $("lineup-save").addEventListener("click", saveLineup);
  $("rq-form").addEventListener("submit", function (e) { e.preventDefault(); sendRequest(); });
  $("chat-form").addEventListener("submit", function (e) { e.preventDefault(); sendChat(); });
  ["f-text", "f-engine", "f-clear", "f-render", "f-sort"].forEach(function (id) { $(id).addEventListener("input", renderSongs); });

  /* song list: click a row, arrows move between rows, reset filters */
  $("songs").addEventListener("click", function (e) {
    if (e.target.closest("#f-reset")) {
      $("f-text").value = ""; ["f-engine", "f-clear", "f-render"].forEach(function (id) { $(id).value = ""; }); $("f-sort").value = "catalog";
      renderSongs(); $("f-text").focus(); return;
    }
    var t = e.target.closest(".track"); if (!t) return;
    select(t.dataset.song, parseInt(t.dataset.rev, 10));
    if (innerWidth <= 700 && $("detail-title")) $("detail-title").focus();
  });
  document.addEventListener("keydown", function (e) {
    if ((e.key !== "ArrowUp" && e.key !== "ArrowDown") || !e.target.matches || !e.target.matches(".track,#f-text")) return;
    var list = $$(".track"), i = list.indexOf(e.target);
    if (list.length) { e.preventDefault(); list[Math.max(0, Math.min(list.length - 1, i + (e.key === "ArrowUp" ? -1 : 1)))].focus(); }
  });

  /* detail pane actions */
  $("detail").addEventListener("click", function (e) {
    var b = e.target.closest("[data-action]"); if (!b || b.disabled) return;
    var a = b.dataset.action;
    if (a === "section") { S.section = b.dataset.value; renderDetail(); var p = document.querySelector('[data-action="section"][aria-pressed="true"]'); if (p) p.focus(); return; }
    if (a === "back") {
      S.mobileDetail = false; $("library-wrap").classList.remove("show-detail"); PV.audio.pause();
      var cur = document.querySelector('.track[aria-current="true"]'); if (cur) cur.focus(); return;
    }
    if (a === "revision") { select(S.sel.sid, parseInt(b.dataset.value, 10), "Revisions"); return; }
    if (a === "edit") { location.hash = "edit/" + S.sel.sid + "/" + S.sel.rev; return; }
    if (a === "preview") { togglePreview(); return; }
    if (a === "clear-rev") { act("clear"); return; }
    if (a === "rate") { rateRev(parseInt(b.dataset.value, 10)); return; }
    if (a === "revoke") {
      ask("Revoke clearance for r" + S.sel.rev + "?", "This revision stops being selected for future airplay. You can clear it again later.",
        "Revoke clearance", function () { act("revoke"); });
      return;
    }
    if (a === "delete") {
      var sid = S.sel.sid;
      ask("Delete " + songTitle(sid) + "?", "Every revision is hidden from Library, the DJ, the queue and rotation. You can restore the song from Deleted songs.",
        "Delete song", function () { delSong(sid); });
      return;
    }
    if (a === "delete-rev") {
      var dsid = S.sel.sid, drev = S.sel.rev;
      ask("Delete revision " + drev + " of " + songTitle(dsid) + "?", "This revision is hidden from Library, the DJ, the queue and rotation. The song and its other revisions stay. It cannot be the last revision.",
        "Delete revision", function () { delRevision(dsid, drev); });
      return;
    }
    if (a === "copy") {
      var f = (S.detail.files || [])[parseInt(b.dataset.index, 10)];
      if (!f) return;
      var done = function () { toast("Copied " + f.name); }, fail = function () { toast("Clipboard unavailable. Select and copy the source text."); };
      try { navigator.clipboard.writeText(f.text).then(done, fail); } catch (err) { fail(); }
    }
  });
  /* every seek bar: dragging or arrow keys move the audio. Seeking a player that has not started loads it first (render_token kept). */
  document.addEventListener("input", function (e) {
    var t = e.target, id = t && t.id;
    if (id === "pv-seek") { if (S.sel) { pvLoad(S.sel.sid, S.sel.rev, S.detail && S.detail.render_token); seekAudio(PV.audio, t.value); updatePreview(); } }
    else if (id === "ed-try-seek") { seekAudio(TRY.audio, t.value); edTryUpdate(); }
    else if (id === "ed-seek") { pvLoad(E.sid, E.rev, E.d && E.d.render_token); seekAudio(PV.audio, t.value); edUpdatePlay(); }
    else if (t && t.classList && t.classList.contains("rp-seek")) {
      var parts = String(t.dataset.key).split("/");
      rpLoad(parts[0], parseInt(parts[1], 10)); seekAudio(RP.audio, t.value); syncResultButtons();
    }
  });

  /* auto-clear: off is one click; on asks first (songs may air unheard) */
  $("ac-btn").addEventListener("click", function () {
    var a = S.autoClear; if (!a) return;
    if (a.enabled) return setAutoClear({ enabled: false });
    ask("Turn on auto-clear?", "Eligible songs the DJ writes can go on air without anyone listening first. Every auto-clear is logged and can be revoked.",
      "Turn on", function () { setAutoClear({ enabled: true }); }, false);
  });
  $("ac-scope").addEventListener("change", function () { setAutoClear({ scope: $("ac-scope").value }); });

  setWave($("hero-wave"), 0);
  showTab(location.hash.slice(1));
  every(pollStation, 2000);
  every(pollActivity, 3000);
  every(pollLibrary, 10000);
  every(pollDj, 3000);
  every(pollJobs, 2000);
  every(pollRotation, 10000);
  every(pollLineups, 15000);
  setInterval(function () { Player.watchdog(); renderNow(); }, 250);
  window.__agentsFm = { state: S, player: Player };   // read by the browser checks; carries nothing secret
})();
