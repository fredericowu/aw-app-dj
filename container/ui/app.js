/* Agents FM operator window (card 06, slice A). No framework, no build step. Page, stream and JSON share one
   origin (the API host), so the workspace session cookie authenticates all of it and no token is handled here.
   The page holds no state the server does not have: it polls. No modal dialogs anywhere (an iframe swallows them):
   destructive actions use an in-page second click. */
(function () {
  "use strict";
  var API = new URL("../", location.href).href;           // .../api/apps/dj/
  var $ = function (id) { return document.getElementById(id); };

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
  var S = { msg: null, station: null, np: [], songs: [], mirror: null, after: 0, events: [], sel: null, detail: null, tab: "onair" };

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
        if (e && e.name === "NotAllowedError") self.setState("Press Play to start audio");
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

  function renderNow() {
    var box = clear($("now")), st = S.station, pd = Player.programDate();
    var entries = S.np || [];
    if (pd != null) {
      var live = entries.filter(function (e) { return e.start <= pd && pd < e.end; });
      if (live.length >= 2) {
        box.appendChild(h("div", { class: "t" }, fmtTitle(live[0]), " → ", fmtTitle(live[live.length - 1])));
        box.appendChild(h("div", { class: "sub", text: "crossfading" }));
      } else if (live.length === 1) {
        box.appendChild(h("div", { class: "t", text: fmtTitle(live[0]) }));
        box.appendChild(h("div", { class: "sub", text: live[0].engine || "" }));
      } else {
        box.appendChild(h("div", { class: "sub", text: "Waiting for the first title to reach your speakers…" }));
      }
      return;
    }
    var c = st && st.current;
    if (c) {
      box.appendChild(h("div", { class: "t", text: fmtTitle(c) }));
      box.appendChild(h("div", { class: "sub", text: "On air at the station now (press Play to hear it, about 15 seconds later)" }));
    } else {
      box.appendChild(h("div", { class: "sub", text: st ? "Station is " + st.state + "." : "Loading…" }));
    }
  }

  function twoClick(btn, label, armedLabel, fn) {
    var timer = null;
    btn.textContent = label;
    btn.addEventListener("click", function () {
      if (!btn.classList.contains("armed")) {
        btn.classList.add("armed"); btn.textContent = armedLabel;
        timer = setTimeout(function () { btn.classList.remove("armed"); btn.textContent = label; }, 4000);
        return;
      }
      clearTimeout(timer); btn.classList.remove("armed"); btn.textContent = label; fn();
    });
    return btn;
  }

  function renderStation() {
    var st = S.station;
    $("standby").hidden = !(st && st.state === "standby");
    var nx = $("next"); clear(nx);
    if (st && st.next) {
      nx.className = "";
      nx.appendChild(h("div", {}, h("strong", { text: fmtTitle(st.next) }),
        pill(st.next.locked ? "locked in" : "queued", st.next.locked ? "ok" : "")));
    } else { nx.className = "muted"; nx.textContent = "Nothing queued."; }
    var q = clear($("queue"));
    ((st && st.queue) || []).forEach(function (it) {
      var kind = it.state === "failed" || it.state === "dropped" ? "bad" : it.locked ? "ok" : "";
      var li = h("li", { class: "row" },
        h("span", { text: fmtTitle(it) + " r" + it.revision }), pill(it.locked ? "locked in" : it.state, kind));
      if (it.reason) li.appendChild(h("span", { class: "muted small", text: it.reason }));
      if (it.state === "queued") {
        var b = h("button", { class: "danger" });
        twoClick(b, "Remove", "Click again to remove", function () { removeItem(it.id); });
        li.appendChild(h("span", { style: "margin-left:auto" }, b));
      }
      q.appendChild(li);
    });
    if (!q.firstChild) q.appendChild(h("li", { class: "muted", text: "The queue is empty. The station rotates through cleared songs." }));
  }

  function removeItem(id) {
    api("queue/" + id, { method: "DELETE" }).then(function (r) {
      if (!r.ok) $("pick-msg").textContent = "Could not remove: " + ((r.data && (r.data.error || r.data.reason)) || r.status);
      pollStation();
    });
  }

  function renderPick() {
    var sel = $("pick"), keep = sel.value; clear(sel);
    var n = 0;
    S.songs.forEach(function (s) {
      s.revisions.forEach(function (r) {
        if (!r.cleared) return;
        n++;
        sel.appendChild(h("option", { value: s.id + "|" + r.revision, text: (s.title || s.id) + " (r" + r.revision + ")" }));
      });
    });
    if (!n) sel.appendChild(h("option", { value: "", text: "No cleared revisions" }));
    sel.value = keep;
    if (sel.selectedIndex < 0) sel.selectedIndex = 0;
    $("pick-next").disabled = $("pick-end").disabled = !n;
  }

  function enqueue(position) {
    var v = $("pick").value.split("|");
    if (v.length !== 2) return;
    api("queue", { method: "POST", body: { song_id: v[0], revision: parseInt(v[1], 10), position: position } }).then(function (r) {
      var m = $("pick-msg");
      m.textContent = r.ok ? "Queued." : "Refused: " + ((r.data && r.data.error) || r.status);
      pollStation(); pollActivity();
    });
  }

  function renderActivity() {
    var ul = clear($("activity"));
    S.events.slice(-40).reverse().forEach(function (e) {
      var d = e.detail && typeof e.detail === "object" ? Object.keys(e.detail).map(function (k) { return k + "=" + e.detail[k]; }).join(" ") : (e.detail || "");
      var when = e.at ? new Date(e.at * 1000).toLocaleTimeString() : "";
      ul.appendChild(h("li", { text: when + "  " + e.kind + (e.song_id ? "  " + e.song_id : "") + (d ? "  " + d : "") }));
    });
    if (!ul.firstChild) ul.appendChild(h("li", { class: "muted", text: "No activity yet." }));
  }

  /* ---------- Library ---------- */
  function revState(r) {
    return { cleared: r.cleared, rendered: r.rendered };
  }
  function matches(s) {
    var t = $("f-text").value.trim().toLowerCase(), en = $("f-engine").value, stt = $("f-status").value;
    if (t && (s.id + " " + (s.title || "")).toLowerCase().indexOf(t) < 0) return false;
    if (en && s.engine !== en) return false;
    if (!stt) return true;
    return s.revisions.some(function (r) {
      return stt === "cleared" ? r.cleared : stt === "uncleared" ? !r.cleared : stt === "rendered" ? r.rendered : !r.rendered;
    });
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
    var ul = clear($("songs")), shown = 0;
    S.songs.filter(matches).forEach(function (s) {
      shown++;
      var li = h("li", {}, h("div", {}, h("strong", { text: s.title || s.id }), pill(s.engine || "?"), s.archived ? pill("archived", "warn") : null),
        h("div", { class: "muted small", text: s.id }));
      s.revisions.forEach(function (r) {
        var sel = S.sel && S.sel.sid === s.id && S.sel.rev === r.revision;
        li.appendChild(h("div", { class: "rev" + (sel ? " sel" : ""), onclick: function () { select(s.id, r.revision); } },
          h("span", { text: "r" + r.revision }),
          pill(r.cleared ? "cleared" : r.revoked ? "revoked" : "not cleared", r.cleared ? "ok" : r.revoked ? "bad" : ""),
          pill(r.rendered ? "rendered" : "no render", r.rendered ? "" : "warn")));
      });
      ul.appendChild(li);
    });
    $("songs-empty").hidden = shown > 0;
  }
  function renderMirror() {
    var m = S.mirror;
    $("mirror").textContent = !m ? "Mirror status unavailable." :
      "Mirror: " + (m.remote_configured ? m.state + (m.unpushed_commits ? ", " + m.unpushed_commits + " unpushed" : "") +
        (m.last_ok_at ? ", last push ok" : "") : "local only (no remote configured)") + (m.detail ? " (" + m.detail + ")" : "");
  }

  function select(sid, rev) {
    S.msg = null; S.sel = { sid: sid, rev: rev }; S.detail = null; renderSongs(); loadDetail();
  }
  function loadDetail() {
    if (!S.sel) return;
    var sel = S.sel;
    api("library/songs/" + encodeURIComponent(sel.sid) + "/revisions/" + sel.rev).then(function (r) {
      if (!S.sel || S.sel.sid !== sel.sid || S.sel.rev !== sel.rev) return;
      S.detail = r.ok ? r.data : null; renderDetail(r.ok ? null : "Could not load this revision (" + r.status + ")");
    }, function () {});
  }
  function kv(dl, k, v) { dl.appendChild(h("dt", { text: k })); dl.appendChild(h("dd", { text: v == null || v === "" ? "-" : String(v) })); }

  function renderDetail(err) {
    var box = $("detail"), d = S.detail;
    if (box.querySelector("audio") && d && box.dataset.key === S.sel.sid + "/" + S.sel.rev) { updateActions(); return; }  // keep the preview playing across polls
    clear(box);
    if (!d) { box.appendChild(h("div", { class: "muted", text: err || "Pick a revision to see its source, provenance and preview." })); return; }
    box.dataset.key = S.sel.sid + "/" + S.sel.rev;
    var sm = d.summary, rv = d.revision || {}, pv = rv.provenance || {};
    box.appendChild(h("h2", { text: (d.song.title || S.sel.sid) + "  r" + sm.revision }));
    var dl = h("dl");
    kv(dl, "Engine", d.song.engine); kv(dl, "Created", rv.created_at);
    kv(dl, "Author", rv.author ? JSON.stringify(rv.author) : "");
    kv(dl, "Provenance", pv.kind + (pv.licence ? " · " + pv.licence : "") + (pv.source_url ? " · " + pv.source_url : ""));
    if (pv.notes) kv(dl, "Notes", pv.notes);
    kv(dl, "Source hash", rv.source_sha256); kv(dl, "Seed", rv.seed); kv(dl, "Params", JSON.stringify(rv.params || {}));
    if (rv.note) kv(dl, "Revision note", rv.note);
    box.appendChild(dl);

    box.appendChild(h("h3", { text: "Preview" }));
    if (d.preview_available) {
      box.appendChild(h("audio", { controls: "", preload: "none", src: API + "library/songs/" + encodeURIComponent(S.sel.sid) + "/revisions/" + S.sel.rev + "/preview" }));
    } else {
      box.appendChild(h("div", { class: "muted", text: "No cached render for this revision yet, so it cannot be previewed or cleared." }));
    }

    box.appendChild(h("h3", { text: "Clearance" }));
    box.appendChild(h("div", { id: "clr-status" }));
    var note = h("input", { id: "clr-note", type: "text", placeholder: "Optional note", maxlength: "200" });
    var cb = h("button", { id: "clr-btn", class: "good" });
    var rb = h("button", { id: "rev-btn", class: "danger" });
    twoClick(rb, "Revoke", "Click again to revoke", function () { act("revoke"); });
    cb.addEventListener("click", function () { act("clear"); });
    box.appendChild(h("div", { class: "row wrap" }, note, cb, rb));
    box.appendChild(h("div", { id: "clr-msg", class: "msg" + (S.msg ? " " + S.msg.kind : ""), text: S.msg ? S.msg.text : "" }));
    box.appendChild(h("div", { class: "muted small", text: "Clearing is recorded with the signed-in session's user id, the time and the source hash." }));
    var ev = d.clearance || [];
    if (ev.length) {
      var ul = h("ul", { class: "list small" });
      ev.slice().reverse().forEach(function (e) { ul.appendChild(h("li", { text: e.at + "  " + e.action + "  by " + e.by + "  hash " + String(e.source_sha256).slice(0, 12) + (e.note ? "  “" + e.note + "”" : "") })); });
      box.appendChild(ul);
    }

    box.appendChild(h("h3", { text: "Source (read only)" }));
    (d.files || []).forEach(function (f) {
      box.appendChild(h("div", { class: "muted small", text: f.name + "  (" + f.size + " bytes)" }));
      box.appendChild(f.text != null ? h("pre", { text: f.text }) : h("div", { class: "muted small", text: "binary or large file, not shown" }));
    });
    updateActions();
  }
  function updateActions() {
    var d = S.detail; if (!d || !$("clr-btn")) return;
    var sm = d.summary, sha12 = String(sm.source_sha256 || "").slice(0, 12);
    var cb = $("clr-btn"), rb = $("rev-btn");
    cb.textContent = "Clear " + S.sel.sid + " r" + sm.revision + " (hash " + sha12 + ") for air";
    cb.disabled = !d.preview_available || sm.cleared;
    rb.disabled = !sm.cleared;
    var st = clear($("clr-status"));
    st.appendChild(sm.cleared ? pill("cleared by " + sm.cleared_by + " at " + sm.cleared_at, "ok") : pill(sm.revoked ? "revoked" : "not cleared", sm.revoked ? "bad" : ""));
  }
  function act(action) {
    var sel = S.sel, msg = $("clr-msg");
    api("library/songs/" + encodeURIComponent(sel.sid) + "/revisions/" + sel.rev + "/" + action,
        { method: "POST", body: { note: $("clr-note").value } }).then(function (r) {
      S.msg = { kind: r.ok ? "ok" : "bad", text: r.ok ? (action === "clear" ? "Cleared." : "Revoked.") :
        "Refused (" + r.status + "): " + ((r.data && (r.data.detail || r.data.error)) || "error") };
      msg.className = "msg " + S.msg.kind; msg.textContent = S.msg.text;
      pollLibrary(); S.detail = null; $("detail").dataset.key = ""; loadDetail();
    });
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
    return Promise.all([api("library/songs"), api("mirror/status")]).then(function (rs) {
      if (rs[0].ok) S.songs = rs[0].data.songs;
      S.mirror = rs[1].ok ? rs[1].data : null;
      renderSongs(); renderPick(); renderMirror();
      if (S.sel) loadDetail();
    }, function () {});
  }
  function every(fn, ms) {
    (function loop() {
      var p = document.hidden ? Promise.resolve() : fn();
      Promise.resolve(p).then(function () { setTimeout(loop, ms); });
    })();
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { pollStation(); pollActivity(); pollLibrary(); } });

  /* ---------- wiring ---------- */
  function showTab(name) {
    S.tab = name === "library" ? "library" : "onair";
    ["onair", "library"].forEach(function (t) {
      $(t).hidden = t !== S.tab; $("tab-" + t).setAttribute("aria-selected", t === S.tab ? "true" : "false");
    });
  }
  document.querySelectorAll("[data-tab]").forEach(function (b) { b.addEventListener("click", function () { location.hash = b.dataset.tab; }); });
  document.querySelectorAll("[data-go]").forEach(function (a) { a.addEventListener("click", function () { showTab(a.dataset.go); }); });
  window.addEventListener("hashchange", function () { showTab(location.hash.slice(1)); });
  $("play").addEventListener("click", function () {
    if (Player.wanted) { Player.stop(); $("play").textContent = "Play"; } else { Player.start(); $("play").textContent = "Stop"; }
    renderNow();
  });
  $("pick-next").addEventListener("click", function () { enqueue("next"); });
  $("pick-end").addEventListener("click", function () { enqueue("end"); });
  ["f-text", "f-engine", "f-status"].forEach(function (id) { $(id).addEventListener("input", renderSongs); });

  showTab(location.hash.slice(1));
  every(pollStation, 2000);
  every(pollActivity, 3000);
  every(pollLibrary, 10000);
  setInterval(function () { Player.watchdog(); renderNow(); }, 250);
  window.__agentsFm = { state: S, player: Player };   // read by the browser checks; carries nothing secret
})();
