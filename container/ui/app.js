/* Agents FM operator window (card 06, slices A and B). No framework, no build step. Page, stream and JSON share one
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
  var S = { jobs: {}, tools: [], notes: [], requests: [], chat: [], rqBase: 0, chatAfter: 0, dj: null, sent: {}, msg: null, station: null, np: [], songs: [], deleted: [], mirror: null, after: 0, events: [], sel: null, detail: null, tab: "onair" };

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
  /* render state of a revision: queued, running, rendered (checks passed), failed (reason) or none */
  function renderOf(r) { return r.render || { state: r.rendered ? "rendered" : "none" }; }
  var RENDER_PILL = { queued: ["render queued", "warn"], running: ["rendering…", "warn"], rendered: ["rendered", "ok"],
                      failed: ["render failed", "bad"], none: ["not rendered", ""] };
  function renderPill(r) {
    var x = renderOf(r), p = RENDER_PILL[x.state] || [x.state, ""];
    var el = pill(p[0], p[1]);
    el.className += " render-" + x.state;
    if (x.state === "failed" && x.reason) el.title = x.reason;
    return el;
  }
  function renderLine(x) {
    if (x.state === "rendered") {
      var c = x.checks || {};
      return "Rendered, checks passed" + (c.duration_s != null ? " · " + Number(c.duration_s).toFixed(1) + " s" : "") +
        (c.loudness_lufs != null ? " · " + Number(c.loudness_lufs).toFixed(1) + " LUFS" : "");
    }
    if (x.state === "queued") return "Render queued" + (x.requested_by && x.requested_by.indexOf("auto") === 0 ? " (automatic)" : "") + "…";
    if (x.state === "running") return "Rendering…";
    if (x.state === "failed") return "Render failed: " + (x.reason || "unknown") + (x.limit_hit ? " (" + x.limit_hit + ")" : "");
    return "Not rendered yet.";
  }
  function matches(s) {
    var t = $("f-text").value.trim().toLowerCase(), en = $("f-engine").value, stt = $("f-status").value;
    if (t && (s.id + " " + (s.title || "")).toLowerCase().indexOf(t) < 0) return false;
    if (en && s.engine !== en) return false;
    if (!stt) return true;
    return s.revisions.some(function (r) {
      var rs = renderOf(r).state;
      return stt === "cleared" ? r.cleared : stt === "uncleared" ? !r.cleared : stt === "rendered" ? r.rendered :
        stt === "rendering" ? (rs === "queued" || rs === "running") : stt === "failed" ? rs === "failed" : !r.rendered;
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
          r.auto_cleared ? pill("auto-cleared", "warn") : null,
          r.pending_manual && S.autoClear && S.autoClear.enabled ? pill("needs manual clear", "") : null,
          renderPill(r)));
      });
      ul.appendChild(li);
    });
    $("songs-empty").hidden = shown > 0;
  }
  /* auto-clear: an operator switch, off by default; turning it on takes two clicks */
  function renderAutoClear() {
    var a = S.autoClear, btn = $("ac-btn");
    $("autoclear").hidden = !a;          // the server sends it only to a signed-in person
    if (!a) return;
    var st = $("ac-state");
    st.textContent = a.enabled ? "ON" : "off"; st.className = "pill " + (a.enabled ? "warn" : "");
    if (!btn.classList.contains("armed")) btn.textContent = a.enabled ? "Turn auto-clear off" : "Turn auto-clear on";
    btn.classList.toggle("danger", !a.enabled);
    if (document.activeElement !== $("ac-scope")) $("ac-scope").value = a.scope;
    $("ac-pending").textContent = a.pending_manual + " pending manual clear";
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
    $("mirror").textContent = !m ? "Mirror status unavailable." :
      "Mirror: " + (m.remote_configured ? m.state + (m.unpushed_commits ? ", " + m.unpushed_commits + " unpushed" : "") +
        (m.last_ok_at ? ", last push ok" : "") : "local only (no remote configured)") + (m.remote_configured && m.detail ? " (" + m.detail + ")" : "");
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
    var rs = renderOf(sm);
    box.appendChild(h("div", { id: "render-state", class: "row" }, renderPill(sm), h("span", { class: "small", text: renderLine(rs) })));
    if (d.preview_available) {
      box.appendChild(h("audio", { controls: "", preload: "none", src: API + "library/songs/" + encodeURIComponent(S.sel.sid) + "/revisions/" + S.sel.rev + "/preview" }));
    } else {
      box.appendChild(h("div", { class: "muted", text: "No cached render for this revision yet, so it cannot be previewed or cleared." }));
      box.appendChild(renderControl(S.sel.sid, S.sel.rev, rs));
    }

    box.appendChild(h("h3", { text: "Clearance" }));
    if (rv.author && rv.author.kind === "agent" && !sm.cleared)
      box.appendChild(h("div", { class: "muted small", text: "Written by the agent " + (rv.author.slug || "?") + ". It cannot air until you clear it." }));
    box.appendChild(h("div", { id: "clr-status" }));
    if (sm.auto_cleared)
      box.appendChild(h("div", { class: "small" }, pill("auto-cleared", "warn"), h("span", { text: " by the auto-clear rule: " + (sm.auto_clear_rule || "") })));
    else if (sm.auto_clear && !sm.auto_clear.eligible && sm.auto_clear.reason !== "auto-clear is off")
      box.appendChild(h("div", { class: "muted small", text: "Waits for a manual clear: " + sm.auto_clear.reason }));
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

    box.appendChild(h("h3", { text: "Delete" }));
    var db = h("button", { id: "del-btn", class: "danger" });
    twoClick(db, "Delete song " + S.sel.sid, "Click again to delete " + S.sel.sid, function () { delSong(S.sel.sid); });
    box.appendChild(h("div", { class: "row wrap" }, db));
    box.appendChild(h("div", { id: "del-msg", class: "msg" }));
    box.appendChild(h("div", { class: "muted small", text: "Hides the whole song (every revision) from Library, the DJ, the queue and rotation. " +
      "Nothing is removed: it can be restored from Deleted songs below. Refused while the song is queued or on air." }));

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

  function delSong(sid) {
    var msg = $("del-msg");
    api("library/songs/" + encodeURIComponent(sid) + "/delete", { method: "POST", body: {} }).then(function (r) {
      if (!r.ok) {
        msg.className = "msg bad";
        msg.textContent = "Refused (" + r.status + "): " + ((r.data && (r.data.detail || r.data.error)) || "error");
        return;
      }
      S.sel = null; S.detail = null; S.msg = null; $("detail").dataset.key = "";
      renderDetail("Deleted " + sid + ". Restore it from Deleted songs below.");
      pollLibrary();
    });
  }
  function restoreSong(sid, btn, st) {
    btn.disabled = true;
    api("library/songs/" + encodeURIComponent(sid) + "/restore", { method: "POST", body: {} }).then(function (r) {
      if (!r.ok) { btn.disabled = false; st.textContent = "Refused (" + r.status + "): " + ((r.data && (r.data.detail || r.data.error)) || "error"); return; }
      pollLibrary();
    }, function () { btn.disabled = false; st.textContent = "Connection lost"; });
  }
  function renderDeleted() {
    var ul = clear($("deleted")), n = S.deleted.length;
    $("deleted-count").textContent = n ? "(" + n + ")" : "(none)";
    S.deleted.forEach(function (s) {
      var b = h("button", { text: "Restore" }), st = h("span", { class: "muted small" });
      b.addEventListener("click", function () { restoreSong(s.id, b, st); });
      ul.appendChild(h("li", {}, h("div", {}, h("strong", { text: s.title || s.id }), pill(s.engine || "?"), pill("deleted", "bad")),
        h("div", { class: "muted small", text: s.id + "  deleted " + s.deleted_at + " by " + s.deleted_by }),
        h("div", { class: "row" }, b, st)));
    });
    if (!n) ul.appendChild(h("li", { class: "muted", text: "No deleted songs." }));
  }

  /* ---------- render control (a revision without a cached render) ---------- */
  function jobKey(sid, rev) { return sid + "/" + rev; }
  function renderControl(sid, rev, rs) {
    var wrap = h("div", { class: "row", "data-job": jobKey(sid, rev) });
    var j = S.jobs[jobKey(sid, rev)] || (rs && rs.job_id ? { id: rs.job_id, state: rs.state === "rendered" ? "done" : rs.state, reason: rs.reason, limit_hit: rs.limit_hit } : null);
    var failed = j && j.state === "failed";
    var btn = h("button", { text: failed ? "Retry render" : j && j.state === "done" ? "Re-render" : "Render preview" });
    var st = h("span", { class: "muted small" });
    // with rs the state line above already says it; the status here is only for places without one
    if (j && (j.state === "queued" || j.state === "running")) { btn.disabled = true; if (!rs) st.textContent = "Render " + j.state + "…"; }
    else if (failed && !rs) st.textContent = "Render failed: " + (j.reason || "unknown") + (j.limit_hit ? " (" + j.limit_hit + ")" : "");
    btn.addEventListener("click", function () {
      btn.disabled = true; st.textContent = "Queued…";
      api("library/songs/" + encodeURIComponent(sid) + "/revisions/" + rev + "/render", { method: "POST", body: {} }).then(function (r) {
        if (!r.ok) { btn.disabled = false; st.textContent = "Could not start a render (" + r.status + ")"; return; }
        S.jobs[jobKey(sid, rev)] = r.data; pollJobs();
      }, function () { btn.disabled = false; st.textContent = "Connection lost"; });
    });
    wrap.appendChild(btn); wrap.appendChild(st);
    return wrap;
  }
  function pollJobs() {
    var open = Object.keys(S.jobs).filter(function (k) { var j = S.jobs[k]; return j.state === "queued" || j.state === "running"; });
    return Promise.all(open.map(function (k) {
      return api("renders/" + S.jobs[k].id).then(function (r) {
        if (!r.ok) return;
        var was = S.jobs[k].state; S.jobs[k] = r.data;
        // refresh the list on completion; rebuild the detail pane (and its audio) only for the selected revision
        if (r.data.state !== was && (r.data.state === "done" || r.data.state === "failed")) { pollLibrary(); if (S.sel && jobKey(S.sel.sid, S.sel.rev) === k) { $("detail").dataset.key = ""; loadDetail(); } }
        else if (S.sel && jobKey(S.sel.sid, S.sel.rev) === k) { $("detail").dataset.key = ""; loadDetail(); }
      }, function () {});
    }));
  }

  /* ---------- Library: music tools ---------- */
  function renderTools() {
    var ul = clear($("tools"));
    S.tools.forEach(function (t) {
      var d = h("details", {}, h("summary", {}, h("strong", { text: t.title || t.id }), pill(t.id), pill(t.revisions.length + (t.revisions.length === 1 ? " revision" : " revisions"))));
      var body = h("div", { class: "muted small", text: "Loading…" });
      d.appendChild(body);
      d.addEventListener("toggle", function () {
        if (!d.open || d.dataset.loaded) return;
        d.dataset.loaded = "1";
        var rev = t.current_revision || t.revisions[t.revisions.length - 1].revision;
        api("library/tools/" + encodeURIComponent(t.id) + "/revisions/" + rev).then(function (r) {
          clear(body); body.className = "";
          if (!r.ok) { body.className = "muted small"; body.textContent = "Could not load (" + r.status + ")"; return; }
          var rv = r.data.revision || {}, dl = h("dl");
          kv(dl, "Revision", rev); kv(dl, "Created", rv.created_at); kv(dl, "Author", rv.author ? JSON.stringify(rv.author) : "");
          kv(dl, "Description", (r.data.tool || {}).description); kv(dl, "Note", rv.note);
          body.appendChild(dl);
          (r.data.files || []).forEach(function (f) { body.appendChild(h("div", { class: "muted small", text: f.name })); if (f.text != null) body.appendChild(h("pre", { text: f.text })); });
        }, function () {});
      });
      ul.appendChild(h("li", {}, d));
    });
    $("tools-empty").hidden = S.tools.length > 0;
  }

  /* ---------- DJ tab ---------- */
  function when(ts) { return ts ? new Date(ts * 1000).toLocaleTimeString() : ""; }
  function songTitle(sid) { var s = S.songs.filter(function (x) { return x.id === sid; })[0]; return s ? (s.title || sid) : sid; }
  function revOf(sid, rev) {
    var s = S.songs.filter(function (x) { return x.id === sid; })[0];
    return s ? s.revisions.filter(function (r) { return r.revision === rev; })[0] : null;
  }
  function openInLibrary(sid, rev) { location.hash = "library"; showTab("library"); select(sid, rev); }
  function resultNode(res) {
    var box = h("div", { class: "result" });
    ((res && res.songs) || []).forEach(function (it) {
      var rv = revOf(it.song_id, it.revision), row = h("div", { class: "row wrap" },
        h("strong", { text: songTitle(it.song_id) + " r" + it.revision }),
        rv ? pill(rv.cleared ? "cleared" : "not cleared: needs your click in Library", rv.cleared ? "ok" : "warn") : null,
        h("button", { text: "Open in Library", onclick: function () { openInLibrary(it.song_id, it.revision); } }));
      box.appendChild(row);
      if (rv && rv.rendered) box.appendChild(h("audio", { controls: "", preload: "none", src: API + "library/songs/" + encodeURIComponent(it.song_id) + "/revisions/" + it.revision + "/preview" }));
      else if (rv) box.appendChild(renderControl(it.song_id, it.revision));
    });
    if (res && res.lineup) box.appendChild(h("div", { text: "Lineup: " + (typeof res.lineup === "string" ? res.lineup : JSON.stringify(res.lineup)) }));
    if (res && res.note) box.appendChild(h("div", { class: "muted", text: "Note: " + res.note }));
    return box;
  }
  function requestNode(r) {
    var kind = r.state === "done" ? "ok" : r.state === "failed" || r.state === "unavailable" ? "bad" : r.state === "working" ? "warn" : "";
    var el = h("div", { class: "rq", "data-id": r.id },
      h("div", {}, h("strong", { text: "#" + r.id + " " + r.kind }), pill(r.state, kind), h("span", { class: "muted small", text: "  " + when(r.created_at) })),
      h("div", { text: r.text }));
    if (r.song_ids && r.song_ids.length) el.appendChild(h("div", { class: "muted small", text: "Songs: " + r.song_ids.map(songTitle).join(", ") }));
    (r.messages || []).forEach(function (m) { el.appendChild(h("div", { class: "muted small", text: when(m.at) + "  " + m.text })); });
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
    var box = $("requests"), have = {};
    S.requests.slice().sort(function (a, b) { return b.id - a.id; }).forEach(function (r, i) {
      var el = box.querySelector('[data-id="' + r.id + '"]'), sig = sigOf(r);
      have[r.id] = 1;
      if (!el || el.dataset.sig !== sig) {
        var n = requestNode(r); n.dataset.sig = sig;
        if (el) box.replaceChild(n, el); else box.insertBefore(n, box.children[i] || null);
      }
    });
    $("requests-empty").hidden = S.requests.length > 0;
  }
  function renderChat() {
    var c = $("chat"), near = c.scrollHeight - c.scrollTop - c.clientHeight < 40;
    if (c.childElementCount === S.chat.length) return;
    clear(c);
    S.chat.forEach(function (m) { c.appendChild(h("div", { class: "msgline " + m.role }, h("span", { class: "who", text: (m.role === "dj" ? "DJ" : "You") + "  " + when(m.at) }), h("div", { text: m.text }))); });
    if (!S.chat.length) c.appendChild(h("div", { class: "muted", text: "No messages yet." }));
    if (near) c.scrollTop = c.scrollHeight;
  }
  function renderDjStatus() {
    var d = S.dj, box = clear($("dj-status"));
    if (!d) { box.appendChild(h("div", { class: "muted", text: "Checking the DJ…" })); return; }
    if (!d.configured) {
      box.appendChild(h("div", {}, h("strong", { text: "The DJ is not configured" }), pill("unavailable", "bad")));
      box.appendChild(h("div", { class: "muted", text: "Set agents_platform_base and dj_agent_api_key (a key scoped to the dj agent) in the DJ app settings, then ask again. The station keeps playing and the library works without it." }));
    } else {
      box.appendChild(h("div", {}, h("strong", { text: "The DJ is ready" }), pill(d.busy ? "working on #" + d.current_request : "idle", d.busy ? "warn" : "ok")));
      if (d.last_error) box.appendChild(h("div", { class: "msg bad", text: "Last error: " + d.last_error }));
    }
    var ok = !!(d && d.configured);
    $("rq-send").disabled = !ok; $("chat-send").disabled = !ok;
  }
  function renderNotes() {
    var box = clear($("notes"));
    if (!S.notes.length) { box.className = "muted"; box.textContent = "No notes yet."; return; }
    box.className = "";
    S.notes.forEach(function (n) { box.appendChild(h("div", {}, h("div", { class: "muted small", text: n.session + "  saved " + n.saved_at }), h("pre", { text: n.text }))); });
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
    if (!text) { $("rq-msg").textContent = "Write what you want first."; return; }
    $("rq-send").disabled = true;
    api("requests", { method: "POST", body: { kind: $("rq-kind").value, text: text, song_ids: ids } }).then(function (r) {
      $("rq-send").disabled = !(S.dj && S.dj.configured);
      if (!r.ok) { $("rq-msg").textContent = "Refused (" + r.status + "): " + ((r.data && r.data.error) || "error"); return; }
      $("rq-msg").textContent = "Sent as #" + r.data.id + "."; $("rq-text").value = ""; pollDj();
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
    return Promise.all([api("library/songs"), api("mirror/status"), api("library/tools"), api("library/notes"), api("library/songs?deleted=1")]).then(function (rs) {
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
      if (S.sel && !S.songs.some(function (x) { return x.id === S.sel.sid; })) { S.sel = null; S.detail = null; $("detail").dataset.key = ""; renderDetail(); }
      renderSongs(); renderPick(); renderMirror(); renderAutoClear(); renderTools(); renderNotes(); renderRqPick(); renderRequests(); renderDeleted();
      if (S.sel) loadDetail();
    }, function () {});
  }
  function every(fn, ms) {
    (function loop() {
      var p = document.hidden ? Promise.resolve() : fn();
      Promise.resolve(p).then(function () { setTimeout(loop, ms); });
    })();
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) { pollStation(); pollActivity(); pollLibrary(); pollDj(); } });

  /* ---------- wiring ---------- */
  function showTab(name) {
    if (name === "onairview") { location.href = API + "onair/" + location.search; return; }   // #onairview alias of the broadcast view
    S.tab = name === "library" || name === "dj" ? name : "onair";
    ["onair", "library", "dj"].forEach(function (t) {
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
  $("rq-send").addEventListener("click", sendRequest);
  $("chat-send").addEventListener("click", sendChat);
  $("chat-text").addEventListener("keydown", function (e) { if (e.key === "Enter") sendChat(); });
  $("pick-next").addEventListener("click", function () { enqueue("next"); });
  $("pick-end").addEventListener("click", function () { enqueue("end"); });
  ["f-text", "f-engine", "f-status"].forEach(function (id) { $(id).addEventListener("input", renderSongs); });
  (function () {
    var btn = $("ac-btn"), timer = null;
    btn.addEventListener("click", function () {          // off: one click; on: click, then click again within 4 s
      var a = S.autoClear; if (!a) return;
      if (a.enabled) return setAutoClear({ enabled: false });
      if (!btn.classList.contains("armed")) {
        btn.classList.add("armed"); btn.textContent = "Click again: songs may air unheard";
        timer = setTimeout(function () { btn.classList.remove("armed"); renderAutoClear(); }, 4000);
        return;
      }
      clearTimeout(timer); btn.classList.remove("armed"); setAutoClear({ enabled: true });
    });
    $("ac-scope").addEventListener("change", function () { setAutoClear({ scope: $("ac-scope").value }); });
  })();

  showTab(location.hash.slice(1));
  every(pollStation, 2000);
  every(pollActivity, 3000);
  every(pollLibrary, 10000);
  every(pollDj, 3000);
  every(pollJobs, 2000);
  setInterval(function () { Player.watchdog(); renderNow(); }, 250);
  window.__agentsFm = { state: S, player: Player };   // read by the browser checks; carries nothing secret
})();
