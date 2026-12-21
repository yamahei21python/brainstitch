#!/usr/bin/env python3
"""Antigravity managed-agent wrapper (custom.gemini lane).

One command runs a task on Google's hosted Antigravity agent
(antigravity-preview-09-2026, Gemini 3.8 Flash by default) in a fresh
remote Linux sandbox, and prints the agent's final answer plus a compact
run summary. Continuation reuses the saved interaction/environment ids,
so the sandbox files and the conversation carry over between calls.

The API key never appears here; gemini_api.call attaches the connector
surrogate exactly like the other custom.gemini helpers.

Usage:
  python3 antigravity.py run --prompt "task..." [--system "..."] [--timeout 600]
  python3 antigravity.py continue --prompt "next task..."
  python3 antigravity.py state            # show saved ids

State (ids + last full response) lives in
~/workspace/antigravity-probe/last_state.json unless --state says otherwise.
Full responses are archived under ~/workspace/antigravity-probe/runs/.
Quota: counts against the project's Antigravity lane (100/day), not the
Gemini 3.8 Flash direct lane.
"""
import argparse
import subprocess
import json
import os
import sys
import tarfile
import time
import urllib.error
import urllib.request
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gemini_api import call
from dynamic_credentials import add_surrogate_to_request

BASE = "https://generativelanguage.googleapis.com/v1beta"
HOST = "generativelanguage.googleapis.com"

AGENT = "antigravity-preview-09-2026"
DEFAULT_STATE = os.path.expanduser("~/workspace/antigravity-probe/last_state.json")
RUNS_DIR = os.path.expanduser("~/workspace/antigravity-probe/runs")


def final_text(resp):
    text = resp.get("output_text") or ""
    if text:
        return text
    out = []
    for step in resp.get("steps") or []:
        if step.get("type") == "model_output":
            for part in step.get("content") or []:
                if part.get("text"):
                    out.append(part["text"])
    return "\n".join(out)


TERMINAL_OK = {"completed"}
TERMINAL_BAD = {"failed", "error", "cancelled", "canceled", "expired"}


def summarize(result, state_path):
    resp = result.get("response") or {}
    steps = resp.get("steps") or []
    usage = resp.get("usage") or {}
    summary = {
        "http": result.get("http"),
        "elapsed_s": result.get("elapsed_s"),
        "status": resp.get("status"),
        "interaction_id": resp.get("id"),
        "environment_id": resp.get("environment_id"),
        "steps": len(steps),
        "step_types": dict(Counter(str(s.get("type")) for s in steps)),
        "total_tokens": usage.get("total_tokens"),
        "final": final_text(resp),
        "error": result.get("error") or (resp.get("error") if result.get("http") != 200 else None),
    }
    # Watch lifecycle for library-path callers (custom runner scripts that
    # import this module and never touch the CLI): if this process holds
    # an active registry entry, settle it by the interaction's REAL
    # status. A non-terminal status deliberately leaves the entry ACTIVE
    # (deadline extended) so the watchdog notices when this process exits
    # and wakes Muse to poll the server-side interaction — the 2026-11-02
    # aiz-fix1 miss was a runner exiting on an in_progress snapshot with
    # no registry entry at all. Never let bookkeeping break a run.
    try:
        rid = result.get("watch_id") or _active_watch_id_for_pid()
        if rid:
            watch_decide(rid, summary["status"], summary["http"],
                         summary["error"])
    except Exception:
        pass
    return summary


def call_stream(body, timeout, label=None, state_path=None, watch_id=None):
    """POST /interactions with stream=true and consume the SSE feed.

    Long non-streaming calls get cut by intermediaries (~4.5 min observed),
    so run/continue always stream. Events are archived by the caller; the
    interaction id is captured from the first event that carries it, and
    the canonical final object is fetched afterwards when possible.

    Registration lives HERE, not in the CLI, so that runner scripts
    importing this module as a library cannot bypass the watchdog
    (2026-11-02 aiz-fix1 miss). The returned dict carries "watch_id";
    callers settle it via watch_decide()/summarize() by real status.
    """
    if watch_id:
        _watch(["update", watch_id, "--deadline", "3600"])
    else:
        watch_id = watch_register(label or _prompt_label(body),
                                  state_path or DEFAULT_STATE)
    # Live visibility: events are appended to a JSONL file and a small
    # status sidecar is refreshed as the stream arrives, so a run can
    # be observed WHILE it runs (previously the events existed only
    # in this process's memory until it exited, and even the
    # interaction id was unknowable from outside — the user's
    # "is it even running?" complaint, 2026-11-03).
    live = _LiveRun(label or _prompt_label(body), watch_id)
    payload = dict(body)
    payload["stream"] = True
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(BASE + "/interactions", data=data, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "text/event-stream")
    add_surrogate_to_request(request, "custom.gemini", allowed_hosts=[HOST])

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    started = time.time()
    events = []
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as resp:
            buf = ""
            for raw in resp:
                line = raw.decode("utf-8", "replace").rstrip("\n")
                if line.startswith("data:"):
                    chunk = line[5:].strip()
                    if chunk and chunk != "[DONE]":
                        try:
                            ev = json.loads(chunk)
                        except json.JSONDecodeError:
                            continue
                        events.append(ev)
                        live.feed(ev)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        live.finish("http_error", e.code)
        return {"http": e.code, "elapsed_s": round(time.time() - started, 2),
                "events": events, "error": raw[:500], "watch_id": watch_id,
                "live_path": live.path, "live_sidecar": live.sidecar}
    except Exception as e:
        live.finish("error", None)
        return {"http": None, "elapsed_s": round(time.time() - started, 2),
                "events": events, "error": str(e), "watch_id": watch_id,
                "live_path": live.path, "live_sidecar": live.sidecar}
    live.finish("stream_ended", 200)
    return {"http": 200, "elapsed_s": round(time.time() - started, 2),
            "events": events, "watch_id": watch_id,
            "live_path": live.path, "live_sidecar": live.sidecar}


class _LiveRun:
    """Incremental on-disk view of one streaming run.

    Writes runs/<stamp>-live.jsonl (one JSON event per line) and
    runs/live-<pid>.json (compact status, refreshed at most every
    2s or 25 events). Best-effort: IO failures never break the run.
    """

    def __init__(self, label, watch_id):
        self.path = None
        self.sidecar = None
        self.started = time.time()
        self.events = 0
        self.steps = 0
        self.interaction_id = None
        self.environment_id = None
        self.last_event_type = None
        self._last_write = 0.0
        self.label = label
        self.watch_id = watch_id
        try:
            os.makedirs(RUNS_DIR, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            self.path = os.path.join(RUNS_DIR, f"{stamp}-live.jsonl")
            self.sidecar = os.path.join(RUNS_DIR, f"live-{os.getpid()}.json")
            open(self.path, "w").close()
            self._write_sidecar("streaming", None, force=True)
        except Exception:
            self.path = None
            self.sidecar = None

    def feed(self, ev):
        if not self.path:
            return
        try:
            with open(self.path, "a") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        except Exception:
            return
        self.events += 1
        if self.interaction_id is None:
            self.interaction_id = dig(ev, "interaction_id") or dig(ev, "id")
        if self.environment_id is None:
            self.environment_id = dig(ev, "environment_id")
        step = ev.get("step") or (ev.get("data") if isinstance(ev.get("data"), dict) else None)
        if isinstance(step, dict) and step.get("type"):
            self.steps += 1
        self.last_event_type = ev.get("event_type") or ev.get("type")
        if time.time() - self._last_write >= 2 or self.events % 25 == 0:
            self._write_sidecar("streaming", None)

    def finish(self, stream_status, http):
        self._write_sidecar(stream_status, http, force=True)

    def _write_sidecar(self, stream_status, http, force=False):
        if not self.sidecar:
            return
        now = time.time()
        if not force and now - self._last_write < 2:
            return
        self._last_write = now
        data = {
            "pid": os.getpid(),
            "watch_id": self.watch_id,
            "label": self.label,
            "interaction_id": self.interaction_id,
            "environment_id": self.environment_id,
            "started_at": int(self.started),
            "last_event_at": int(now),
            "elapsed_s": round(now - self.started, 1),
            "events": self.events,
            "steps": self.steps,
            "last_event_type": self.last_event_type,
            "stream_status": stream_status,
            "http": http,
            "live_path": self.path,
        }
        try:
            tmp = self.sidecar + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.sidecar)
        except Exception:
            pass


def dig(obj, key):
    """Find the first value for key anywhere in nested dicts/lists."""
    if isinstance(obj, dict):
        if key in obj and isinstance(obj[key], (str, int)):
            return obj[key]
        for v in obj.values():
            found = dig(v, key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = dig(v, key)
            if found is not None:
                return found
    return None


def stream_to_response(events):
    """Reconstruct an interaction-like object from SSE events."""
    resp = {"id": None, "environment_id": None, "status": None, "steps": [], "usage": None}
    for ev in events:
        if resp["id"] is None:
            resp["id"] = dig(ev, "interaction_id") or dig(ev, "id")
        if resp["environment_id"] is None:
            resp["environment_id"] = dig(ev, "environment_id")
        status = dig(ev, "status")
        if status:
            resp["status"] = status
        etype = ev.get("event_type") or ev.get("type") or ""
        if etype == "step.stop" and ev.get("usage"):
            resp["usage"] = ev["usage"]
        step = ev.get("step") or (ev.get("data") if isinstance(ev.get("data"), dict) else None)
        if isinstance(step, dict) and step.get("type"):
            resp["steps"].append(step)
        if etype in ("interaction.completed", "interaction.done"):
            resp["status"] = resp["status"] or "completed"
    return resp


AGENT_WATCH = os.path.expanduser("~/workspace/bin/agent-watch.py")


def _watch(args_cli):
    try:
        out = subprocess.run([sys.executable, AGENT_WATCH] + args_cli,
                             capture_output=True, text=True, timeout=15)
        return out.stdout.strip()
    except Exception:
        return ""


def watch_register(label, state_path):
    """Auto-register this run in the agent-run-watch registry (task board
    + watchdog). Opt out with ANTIGRAVITY_NO_REGISTER=1; when the launcher
    already registered (AGENT_WATCH_ID), adopt it and leave closing to the
    launcher. Registration must never break a run."""
    if os.environ.get("ANTIGRAVITY_NO_REGISTER") or os.environ.get("AGENT_WATCH_ID"):
        return None
    rid = _watch(["register", "--engine", "antigravity",
                  "--label", label,
                  "--pid", str(os.getpid()),
                  "--progress", RUNS_DIR,
                  "--stall", "1200", "--deadline", "3600",
                  "--session-ref", f"antigravity state {state_path}",
                  "--context", "Antigravity managed agent run (auto-registered by wrapper)",
                  "--workdir", os.path.dirname(os.path.abspath(state_path))])
    return rid or None


def watch_extend_or_register(rid, label, state_path):
    if rid and _watch(["update", rid, "--deadline", "3600"]) == "ok":
        return rid
    return watch_register(label, state_path)


def watch_close(rid, ok):
    if rid:
        _watch(["done" if ok else "fail", rid])


def _prompt_label(body):
    for item in body.get("input") or []:
        if isinstance(item, dict) and item.get("text"):
            return item["text"].replace("\n", " ")[:60]
    return "antigravity run"


def watch_decide(rid, status, http=None, error=None):
    """Settle a registry entry by the interaction's REAL status.

    done only when the interaction actually completed; fail on a
    terminal failure status, a transport error or an HTTP error;
    anything else (in_progress, requires_action, unknown) is NOT
    closed — the deadline is extended and the entry stays active so
    the watchdog fires when the local process exits, instead of the
    run silently vanishing the way aiz-fix1 did on 2026-11-02.
    """
    if not rid:
        return
    if status in TERMINAL_OK and not error and http in (200, None):
        _watch(["done", rid])
    elif status in TERMINAL_BAD or error or (http is not None and http != 200):
        _watch(["fail", rid])
    else:
        _watch(["update", rid, "--deadline", "3600"])


def _watch_is_active(rid):
    """True only if the registry holds this id in a non-terminal
    status. agent-watch's update returns ok for ANY existing id,
    including done/failed ones, so existence is not enough."""
    reg = os.path.expanduser("~/hooks/state/agent-run-watch/runs.json")
    try:
        data = json.load(open(reg))
    except Exception:
        return False
    for r in data.get("runs", []):
        if r.get("id") == rid:
            return r.get("status") not in ("done", "failed")
    return False


def _active_watch_id_for_pid():
    """Most recent active antigravity registry entry owned by this pid.

    Library-path runners run in-process, so the pid registered by
    call_stream is the runner's own pid; summarize() uses this to
    settle the entry for callers that never pass a watch_id around.
    """
    reg = os.path.expanduser("~/hooks/state/agent-run-watch/runs.json")
    try:
        data = json.load(open(reg))
    except Exception:
        return None
    mine = [r for r in data.get("runs", [])
            if r.get("engine") == "antigravity"
            and r.get("pid") == os.getpid()
            and r.get("status") == "active"]
    if not mine:
        return None
    mine.sort(key=lambda r: r.get("started_at", 0))
    return mine[-1].get("id")


ENV_GC_KEEP = 40
ENV_GC_SIZE_BUDGET = 850_000_000  # bytes; project cap is ~1 GB (owner)
ENV_GC_MAX_DELETE_PER_SWEEP = 20


def _recent_state_env_ids(max_age_s=3 * 3600):
    """Environment ids referenced by state files touched recently.

    These belong to tasks that may still be continued, so the GC
    never deletes them even when they fall outside the keep window.
    """
    import glob as _glob
    protected = set()
    pats = [os.path.expanduser("~/workspace/antigravity-probe/*state*.json"),
            os.path.expanduser("~/workspace/muse-shelf/agy-*-state.json"),
            os.path.expanduser("~/workspace/xtg-agy-fix/state.json")]
    now = time.time()
    for pat in pats:
        for path in _glob.glob(pat):
            try:
                if now - os.path.getmtime(path) > max_age_s:
                    continue
                st = json.load(open(path))
                if isinstance(st, dict) and st.get("environment_id"):
                    protected.add(st["environment_id"])
            except Exception:
                pass
    return protected


def env_gc(keep=ENV_GC_KEEP, size_budget=ENV_GC_SIZE_BUDGET,
           apply=False, protect_ids=None):
    """Environment garbage collection (2026-11-03).

    New environments accumulate as server-side snapshots and can hit
    the project's environment storage quota (~1 GB, owner 2026-11-03),
    which blocks ALL new delegations with HTTP 429. Policy set by the
    user: delete oldest-first — ordered by the API's `last_accessed`
    (last delegation/continuation time), NOT by creation time, so
    reused environments are protected by their recent use — whenever
    EITHER the live count exceeds `keep` OR the total stored size
    exceeds `size_budget` (850 MB, leaving headroom for one new
    environment under the ~1 GB cap).

    Only environments returned by GET /environments are candidates
    (server-confirmed stored snapshots). Environments named by a
    state file touched within 3h, and any id in protect_ids, are
    never deleted. Returns a report dict; with apply=False nothing
    is deleted (dry run).
    """
    listed = call("GET", "/environments?pageSize=100", timeout=60)
    if listed.get("http") != 200:
        return {"ok": False, "error": f"list http {listed.get('http')}",
                "count": None, "candidates": [], "deleted": []}
    envs = (listed.get("response") or {}).get("environments") or []
    protected = _recent_state_env_ids() | set(protect_ids or [])
    ranked = sorted(envs, key=lambda e: e.get("last_accessed") or "",
                    reverse=True)
    sizes = {e["id"]: int(e.get("size_bytes") or 0) for e in envs}
    total = sum(sizes.values())
    cand = set()
    # count budget: everything past the newest `keep`
    cand |= {e["id"] for e in ranked[keep:]}
    # size budget: oldest-first until the projected total fits
    if total > size_budget:
        projected = total
        for e in reversed(ranked):
            if projected <= size_budget:
                break
            if e["id"] in protected:
                continue
            cand.add(e["id"])
            projected -= sizes[e["id"]]
    by_id = {e["id"]: e for e in envs}
    candidates = [eid for eid in sorted(
        cand, key=lambda i: by_id[i].get("last_accessed") or "")
        if eid not in protected]
    deleted = []
    if apply:
        for eid in candidates[:ENV_GC_MAX_DELETE_PER_SWEEP]:
            r = call("DELETE", f"/environments/{eid}:delete", timeout=60)
            if r.get("http") in (200, 204, 404):
                deleted.append(eid)
    return {"ok": True, "count": len(envs), "keep": keep,
            "total_bytes": total, "size_budget": size_budget,
            "protected": sorted(protected & {e["id"] for e in envs}),
            "candidates": candidates, "deleted": deleted}


def poll_final(interaction_id, timeout_s=1800, interval=15):
    """GET the interaction until a terminal status or timeout.

    Returns (response_dict_or_None, last_http). A single GET is not
    enough: the stream can end while the server-side interaction is
    still in_progress and finishes minutes later (2026-11-02 aiz-fix1:
    local snapshot in_progress at 21:47, server completed 21:52).
    """
    deadline = time.time() + timeout_s
    last = None
    last_http = None
    while True:
        got = call("GET", f"/interactions/{interaction_id}", timeout=60)
        if got.get("http") == 200 and isinstance(got.get("response"), dict):
            last = got["response"]
            last_http = 200
            if last.get("status") in TERMINAL_OK | TERMINAL_BAD:
                break
        else:
            last_http = got.get("http")
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        time.sleep(min(interval, remaining))
    return last, last_http


def do_run(args, continuation):
    body = {"agent": AGENT, "input": [{"type": "text", "text": args.prompt}]}
    if continuation:
        if not os.path.exists(args.state):
            print(json.dumps({"error": f"no state file at {args.state}; run first"}))
            return 1
        state = json.load(open(args.state))
        body["previous_interaction_id"] = state["interaction_id"]
        body["environment"] = state["environment_id"]
    else:
        body["environment"] = {"type": "remote"}
        if args.system:
            body["system_instruction"] = args.system
    label = getattr(args, "label", None) or args.prompt.replace("\n", " ")[:60]
    # Registration happens inside call_stream (unbypassable); for a
    # continuation, hand it the saved watch_id so it extends that entry
    # instead of double-registering.
    prev_watch = state.get("watch_id") if continuation else None
    if prev_watch and not _watch_is_active(prev_watch):
        # Stale id: pruned, or already done/failed (a finished entry
        # would silently absorb this run's lifecycle — seen in the
        # 2026-11-03 smoke, where a continue reused a done entry and
        # no new entry ever appeared). Register fresh instead.
        prev_watch = None
    if prev_watch:
        _watch(["update", prev_watch, "--deadline", "3600"])
    stream = call_stream(body, args.timeout, label=label,
                         state_path=args.state, watch_id=prev_watch)
    watch_id = stream.get("watch_id") or prev_watch
    os.makedirs(RUNS_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    with open(os.path.join(RUNS_DIR, f"{stamp}-events.json"), "w") as f:
        json.dump(stream, f, ensure_ascii=False, indent=2)
    resp = stream_to_response(stream.get("events") or [])
    result = {"http": stream.get("http"), "elapsed_s": stream.get("elapsed_s"),
              "response": resp, "error": stream.get("error"),
              "watch_id": watch_id}
    # Poll the canonical object to a TERMINAL status; the stream can
    # end while the interaction is still in_progress server-side.
    if resp.get("id"):
        final_resp, final_http = poll_final(
            resp["id"], timeout_s=getattr(args, "poll_timeout", 1800))
        if final_resp is not None:
            result = {"http": 200, "elapsed_s": stream.get("elapsed_s"),
                      "response": final_resp, "error": None,
                      "watch_id": watch_id}
            resp = final_resp
        elif stream.get("http") == 200:
            result["http"] = final_http or result["http"]
    summary = summarize(result, args.state)
    with open(os.path.join(RUNS_DIR, f"{stamp}.json"), "w") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    if summary["interaction_id"] and summary["environment_id"]:
        with open(args.state, "w") as f:
            json.dump({"interaction_id": summary["interaction_id"],
                       "environment_id": summary["environment_id"],
                       "watch_id": watch_id,
                       "updated": stamp}, f, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    # summarize() already settled the entry by real status for this
    # process; decide again explicitly (idempotent) so the CLI path
    # does not depend on the pid lookup.
    watch_decide(watch_id, summary.get("status"), summary.get("http"),
                 summary.get("error"))
    # Best-effort environment GC: keep the project's stored snapshots
    # from piling back up to the storage quota (see env_gc).
    try:
        env_gc(apply=True,
               protect_ids={summary.get("environment_id")} - {None})
    except Exception:
        pass
    return 0 if (summary.get("status") in TERMINAL_OK
                 and result.get("http") == 200
                 and not summary.get("error")) else 1


def do_status(args):
    """One-screen answer to 'is Antigravity running, and how far
    along is it?': registry actives + live sidecars, with a server
    poll for runs that have an interaction id on disk."""
    import glob as _glob
    now = int(time.time())
    reg = os.path.expanduser("~/hooks/state/agent-run-watch/runs.json")
    actives = []
    try:
        data = json.load(open(reg))
        actives = [r for r in data.get("runs", [])
                   if r.get("engine") == "antigravity"
                   and r.get("status") not in ("done", "failed")]
    except Exception:
        pass
    sidecars = []
    for path in _glob.glob(os.path.join(RUNS_DIR, "live-*.json")):
        try:
            sidecars.append(json.load(open(path)))
        except Exception:
            pass
    sidecars.sort(key=lambda s: s.get("started_at", 0), reverse=True)

    def pid_alive(pid):
        if not pid:
            return None
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    print(f"antigravity status  {time.strftime('%H:%M:%S')}")
    seen_pids = set()
    polls = 0
    for s in sidecars[:6]:
        seen_pids.add(s.get("pid"))
        alive = pid_alive(s.get("pid"))
        age = now - s.get("last_event_at", now)
        line = (f"- [{s.get('label') or '?'}] pid {s.get('pid')} "
                f"{'alive' if alive else 'EXITED'} | "
                f"elapsed {s.get('elapsed_s')}s | steps {s.get('steps')} "
                f"(events {s.get('events')}) | last event {age}s ago "
                f"({s.get('last_event_type')}) | stream: "
                f"{s.get('stream_status')}")
        iid = s.get("interaction_id")
        if iid and polls < 4 and (alive or s.get("stream_status") != "stream_ended"):
            got = call("GET", f"/interactions/{iid}", timeout=30)
            polls += 1
            if got.get("http") == 200:
                resp = got.get("response") or {}
                line += (f" | server: {resp.get('status')} / "
                         f"{len(resp.get('steps') or [])} steps")
            else:
                line += f" | server: http {got.get('http')}"
        print(line)
    for r in actives:
        if r.get("pid") in seen_pids:
            continue
        alive = pid_alive(r.get("pid"))
        print(f"- [{r.get('label')}] pid {r.get('pid')} "
              f"{'alive' if alive else 'EXITED'} | "
              f"elapsed {now - r.get('started_at', now)}s | "
              f"no live feed (driver started before live view, or "
              f"interaction id not on disk yet)")
    if not sidecars and not actives:
        print("- no active antigravity runs")
    return 0


def do_fetch(args):
    if not os.path.exists(args.state):
        print(json.dumps({"error": f"no state file at {args.state}; run first"}))
        return 1
    state = json.load(open(args.state))
    env_id = state["environment_id"]
    url = f"{BASE}/files/environment-{env_id}:download?alt=media"
    request = urllib.request.Request(url, method="GET")
    add_surrogate_to_request(request, "custom.gemini", allowed_hosts=[HOST])

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args_):
            return None

    started = time.time()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=300) as resp:
            data = resp.read()
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
            # Google redirects to a signed URL; the API key must NOT follow.
            plain = urllib.request.Request(e.headers["Location"], method="GET")
            with urllib.request.urlopen(plain, timeout=300) as resp:
                data = resp.read()
        else:
            print(json.dumps({"http": e.code, "error": e.read().decode("utf-8", "replace")[:500]}))
            return 1
    elapsed = round(time.time() - started, 2)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    snap_dir = args.out or os.path.expanduser(f"~/workspace/antigravity-probe/snapshots/{stamp}")
    os.makedirs(snap_dir, exist_ok=True)
    tar_path = os.path.join(snap_dir, "snapshot.tar")
    with open(tar_path, "wb") as f:
        f.write(data)
    extract_dir = os.path.join(snap_dir, "extracted")
    names = []
    try:
        with tarfile.open(tar_path) as tar:
            names = tar.getnames()
    except tarfile.TarError as e:
        print(json.dumps({"elapsed_s": elapsed, "bytes": len(data),
                          "error": f"downloaded content is not a tar: {e}",
                          "tar": tar_path}))
        return 1
    # Sandbox snapshots can contain device/fifo members that Python's data
    # filter rejects; GNU tar skips them gracefully, so extract with it.
    import subprocess
    os.makedirs(extract_dir, exist_ok=True)
    proc = subprocess.run(["tar", "-xf", tar_path, "-C", extract_dir],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        print(json.dumps({"elapsed_s": elapsed, "bytes": len(data),
                          "error": f"tar extract failed: {proc.stderr[:300]}",
                          "tar": tar_path}))
        return 1
    files = [n for n in names if not n.endswith("/")]
    print(json.dumps({
        "elapsed_s": elapsed,
        "environment_id": env_id,
        "bytes": len(data),
        "tar": tar_path,
        "extracted_to": extract_dir,
        "entries": len(names),
        "files": len(files),
        "file_list": files[:50],
    }, ensure_ascii=False, indent=2))
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", default=DEFAULT_STATE)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--poll-timeout", type=int, default=1800,
                        help="seconds to poll the interaction to a "
                             "terminal status after the stream ends")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run")
    p_run.add_argument("--prompt", required=True)
    p_run.add_argument("--system")
    p_run.add_argument("--label")
    p_cont = sub.add_parser("continue")
    p_cont.add_argument("--prompt", required=True)
    p_cont.add_argument("--label")
    p_fetch = sub.add_parser("fetch")
    p_fetch.add_argument("--out")
    p_gc = sub.add_parser("gc")
    p_gc.add_argument("--apply", action="store_true",
                      help="actually delete (default: dry run report)")
    p_gc.add_argument("--keep", type=int, default=ENV_GC_KEEP)
    sub.add_parser("state")
    sub.add_parser("status")
    args = parser.parse_args()

    if args.cmd == "status":
        return do_status(args)
    if args.cmd == "gc":
        print(json.dumps(env_gc(keep=args.keep, apply=args.apply),
                         ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "fetch":
        return do_fetch(args)
    if args.cmd == "state":
        if os.path.exists(args.state):
            print(open(args.state).read())
        else:
            print(json.dumps({"state": None}))
        return 0
    return do_run(args, continuation=(args.cmd == "continue"))


if __name__ == "__main__":
    sys.exit(main())
