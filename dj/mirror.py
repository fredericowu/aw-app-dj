"""Push-only, fast-forward-only git mirror of <data>/library.

Port of aw-app-knowledgeable's git_backend (same _run, same credential mechanism, same push
classifier). Local commits never depend on the remote or the token. A push is a plain
`git push origin <branch>:<branch>`: a rejection is classified and reported, never merged,
rebased or retried with force. The token lives only in this process's memory and reaches git
only as an http.<url>.extraheader in the environment of that one invocation: never argv, the
remote URL, .git/config or a file.

A push and a render never run at the same time (both take locks/exclusive.lock): for the length
of a push the token sits in the git child's environment.
"""
from __future__ import annotations

import base64
import os
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from dj import rendercache, stationdb

GIT_TIMEOUT_S = 60
QUIET_S = 10.0

STATE_OK = "ok"
STATE_DISABLED = "disabled"
STATE_NO_SECRET = "no_secret"
STATE_AUTH_FAILED = "auth_failed"
STATE_DIVERGED = "diverged"
STATE_PUSH_FAILED = "push_failed"

IDENT = {"GIT_AUTHOR_NAME": "Agents FM", "GIT_AUTHOR_EMAIL": "agents-fm@station.invalid",
         "GIT_COMMITTER_NAME": "Agents FM", "GIT_COMMITTER_EMAIL": "agents-fm@station.invalid"}


class MirrorError(Exception):
    def __init__(self, state: str, detail: str) -> None:
        super().__init__(detail)
        self.state, self.detail = state, detail


def validate_remote_url(remote_url: str) -> None:
    parsed = urlsplit(remote_url)
    if parsed.username or parsed.password:
        raise MirrorError(STATE_AUTH_FAILED, "remote url carries userinfo (https://user:token@...): a credential "
                                             "in a URL is rejected; arm the token through /mirror/credential")


def run_git(args: list[str], cwd: Path, token: str | None = None, remote_url: str | None = None,
            env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Every git invocation goes through here: no prompts, a fixed environment, the credential
    (when there is one) only as per-invocation GIT_CONFIG_* env. Never GIT_TRACE / GIT_CURL_VERBOSE."""
    env = {"GIT_TERMINAL_PROMPT": "0", "HOME": os.environ.get("HOME") or "/tmp",
           "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C"}
    if env["HOME"] == "/":
        env["HOME"] = "/tmp"
    if token and remote_url:
        parsed = urlsplit(remote_url)
        if parsed.scheme in ("http", "https"):
            basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            env["GIT_CONFIG_COUNT"] = "1"
            env["GIT_CONFIG_KEY_0"] = f"http.{parsed.scheme}://{parsed.netloc}/.extraheader"
            env["GIT_CONFIG_VALUE_0"] = f"Authorization: Basic {basic}"
    if env_extra:
        env.update(env_extra)
    try:
        return subprocess.run(["git", *args], cwd=str(cwd), env=env, capture_output=True, text=True,
                              timeout=GIT_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired as exc:
        raise MirrorError(STATE_PUSH_FAILED, f"git {args[0]} timed out after {GIT_TIMEOUT_S}s") from exc


def classify_push_failure(stderr: str) -> str:
    low = stderr.lower()
    if ("authentication failed" in low or "invalid username or token" in low or "403" in low
            or " 401" in low or "permission denied" in low or "could not read username" in low):
        return STATE_AUTH_FAILED
    if "rejected" in low and ("fetch first" in low or "non-fast-forward" in low or "not have locally" in low):
        return STATE_DIVERGED
    return STATE_PUSH_FAILED


def scrub(text: str, token: str | None) -> str:
    return text.replace(token, "***") if token else text


class Mirror:
    def __init__(self, lib, conn, remote_url: str = "", branch: str = "main"):
        self.lib, self.conn = lib, conn
        self.remote_url, self.branch = remote_url.strip(), (branch or "main").strip()
        self._token: str | None = None          # in memory only
        self._lock = threading.Lock()
        self.repo = lib.root

    def __repr__(self) -> str:
        return f"Mirror(remote={self.remote_url!r}, branch={self.branch!r}, armed={self.armed})"

    @property
    def armed(self) -> bool:
        return bool(self._token)

    def arm(self, token: str | None) -> None:
        self._token = (token or "").strip() or None

    def _git(self, args, **kw):
        return run_git(args, self.repo, **kw)

    # -- local git ---------------------------------------------------------
    def ensure_repo(self) -> None:
        self.repo.mkdir(parents=True, exist_ok=True)
        if not (self.repo / ".git").exists():
            r = self._git(["init", "-q"])
            if r.returncode != 0:
                raise MirrorError(STATE_PUSH_FAILED, f"git init failed: {r.stderr.strip()}")
        cur = self._git(["symbolic-ref", "--short", "HEAD"]).stdout.strip()
        if cur != self.branch:
            self._git(["symbolic-ref", "HEAD", f"refs/heads/{self.branch}"])
        if self.remote_url:
            validate_remote_url(self.remote_url)
            have = self._git(["remote", "get-url", "origin"])
            if have.returncode != 0:
                r = self._git(["remote", "add", "origin", self.remote_url])
            elif have.stdout.strip() != self.remote_url:
                r = self._git(["remote", "set-url", "origin", self.remote_url])
            else:
                return
            if r.returncode != 0:
                raise MirrorError(STATE_PUSH_FAILED, f"git remote setup failed: {r.stderr.strip()}")

    def commit_if_dirty(self) -> bool:
        """Stage and commit the library tree when it changed. Takes the library lock for a consistent snapshot."""
        with self.lib.lock():
            if self._git(["add", "-A"]).returncode != 0:
                raise MirrorError(STATE_PUSH_FAILED, "git add failed")
            d = self._git(["diff", "--cached", "--name-status"])
            lines = [x for x in d.stdout.splitlines() if x.strip()]
            if not lines:
                return False
            c = sum(1 for x in lines if x.startswith("A"))
            dl = sum(1 for x in lines if x.startswith("D"))
            u = len(lines) - c - dl
            paths = [x.split("\t")[-1] for x in lines]
            body = "\n".join(paths[:50]) + (f"\n... and {len(paths) - 50} more" if len(paths) > 50 else "")
            station = (self.lib.marker() or {}).get("station_id", "?")[:8]
            msg = f"library: +{c} ~{u} -{dl} [{station} {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}]\n\n{body}"
            r = self._git(["commit", "-q", "-m", msg], env_extra=IDENT)
            if r.returncode != 0:
                raise MirrorError(STATE_PUSH_FAILED, f"git commit failed: {r.stderr.strip()[:500]}")
            return True

    def local_head(self) -> str | None:
        r = self._git(["rev-parse", "HEAD"])
        return r.stdout.strip() if r.returncode == 0 else None

    def unpushed_commits(self) -> int:
        rng = f"origin/{self.branch}..HEAD" if self._git(["rev-parse", "--verify", "-q", f"refs/remotes/origin/{self.branch}"]).returncode == 0 else "HEAD"
        r = self._git(["rev-list", "--count", rng])
        return int(r.stdout.strip() or 0) if r.returncode == 0 else 0

    def dirty(self) -> bool:
        return bool(self._git(["status", "--porcelain"]).stdout.strip())

    # -- one tick ------------------------------------------------------------
    def tick(self, force: bool = False) -> dict:
        """Commit (when dirty and quiet, or forced) and push (when ahead and armed). Never raises."""
        with self._lock:
            st = stationdb.kv_get(self.conn, "mirror", {}) or {}
            st["last_attempt_at"] = time.time()
            try:
                self.ensure_repo()
                if self.dirty() and (force or time.time() - self.lib.last_write >= QUIET_S):
                    self.commit_if_dirty()
                if not self.remote_url:
                    st.update(state=STATE_DISABLED, detail="no remote configured: commits stay local")
                elif not self._token:
                    st.update(state=STATE_NO_SECRET, detail="token not armed: commits kept local, not pushed")
                elif self.unpushed_commits() == 0 and st.get("state") == STATE_OK:
                    pass
                else:
                    self._push(st)
            except MirrorError as e:
                st.update(state=e.state, detail=scrub(e.detail, self._token)[:1000])
            except Exception as e:      # the loop must survive anything
                st.update(state=STATE_PUSH_FAILED, detail=scrub(f"{type(e).__name__}: {e}", self._token)[:1000])
            st["local_head"] = self.local_head() if (self.repo / ".git").exists() else None
            st["unpushed_commits"] = self.unpushed_commits() if st["local_head"] else 0
            stationdb.kv_set(self.conn, "mirror", st)
            return self.status()

    def _push(self, st: dict) -> None:
        if self.local_head() is None:
            st.update(state=STATE_OK, detail="nothing to push yet")
            return
        # one writer per repo: the plain refspec below can only fast-forward the remote branch
        with rendercache.exclusive(self.lib.locks):
            r = self._git(["push", "origin", f"{self.branch}:{self.branch}"], token=self._token, remote_url=self.remote_url)
        if r.returncode == 0:
            st.update(state=STATE_OK, detail="pushed", last_ok_at=time.time())
        else:
            st.update(state=classify_push_failure(r.stderr), detail=scrub(r.stderr.strip(), self._token)[:1000])

    def status(self) -> dict:
        st = stationdb.kv_get(self.conn, "mirror", {}) or {}
        state = st.get("state") or (STATE_DISABLED if not self.remote_url else STATE_NO_SECRET)
        ok = state in (STATE_OK, STATE_DISABLED)
        return {"ok": ok, "state": state, "detail": st.get("detail", ""), "remote_configured": bool(self.remote_url),
                "branch": self.branch, "armed": self.armed, "unpushed_commits": st.get("unpushed_commits", 0),
                "last_ok_at": st.get("last_ok_at"), "last_attempt_at": st.get("last_attempt_at"),
                "local_head": st.get("local_head")}


def loop(mirror: Mirror, interval_s: float = 30.0, stop: threading.Event | None = None) -> None:
    stop = stop or threading.Event()
    while not stop.wait(interval_s):
        mirror.tick()
