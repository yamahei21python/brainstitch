#!/usr/bin/env python3
"""Register delegated agent runs (cline / opencode / antigravity / generic)
with the agent-run-watch hook, so stalls, deaths and VM-replacement
interruptions are detected by the hook instead of by Muse polling.

Registry: ~/hooks/state/agent-run-watch/runs.json (home = survives VM
replacement). Written atomically under an flock.

Usage:
  agent-watch.py register --engine antigravity --label "ene investigation" \
      [--pid 1234] [--progress PATH ...] [--stall 600] [--deadline 2400] \
      [--session-ref "..."] [--context "ene chat"] [--workdir PATH]
  agent-watch.py done <run_id>
  agent-watch.py list
"""
import argparse, fcntl, json, os, sys, time, uuid
from pathlib import Path

STATE_DIR = Path.home() / "hooks" / "state" / "agent-run-watch"
REG = STATE_DIR / "runs.json"
LOCK = STATE_DIR / "runs.lock"


def _load(f):
    if REG.exists():
        try:
            return json.loads(REG.read_text())
        except Exception:
            return {"runs": []}
    return {"runs": []}


def _save(f, data):
    tmp = REG.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, REG)


def with_registry(fn):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "a+") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        data = _load(lf)
        out = fn(data)
        _save(lf, data)
        return out


def cmd_register(a):
    now = int(time.time())
    run = {
        "id": uuid.uuid4().hex[:12],
        "engine": a.engine,
        "label": a.label,
        "workdir": a.workdir or "",
        "pid": a.pid or 0,
        "progress_paths": a.progress or [],
        "stall_secs": a.stall,
        "deadline": now + a.deadline if a.deadline else 0,
        "started_at": now,
        "last_progress": now,
        "session_ref": a.session_ref or "",
        "context": a.context or "",
        "status": "active",
        "notified": {},
    }

    def add(data):
        data["runs"].append(run)
        return run["id"]

    rid = with_registry(add)
    print(rid)
    return 0


STATUSES = {"active", "queued", "wait_verify", "wait_user", "wait_reply",
            "blocked", "failed", "done"}


def cmd_status(a):
    if a.status not in STATUSES:
        print(f"invalid status: {a.status}")
        return 1

    def mark(data):
        for r in data["runs"]:
            if r["id"] == a.run_id:
                r["status"] = a.status
                r["status_since"] = int(time.time())
                if a.status in ("failed", "done"):
                    r["finished_at"] = int(time.time())
                return "ok"
        return "not found"

    print(with_registry(mark))
    return 0


def cmd_update(a):
    def upd(data):
        for r in data["runs"]:
            if r["id"] == a.run_id:
                if a.deadline:
                    r["deadline"] = int(time.time()) + a.deadline
                if a.label:
                    r["label"] = a.label
                return "ok"
        return "not found"

    print(with_registry(upd))
    return 0


def cmd_done(a):
    def mark(data):
        for r in data["runs"]:
            if r["id"] == a.run_id:
                r["status"] = "done"
                r["finished_at"] = int(time.time())
                return "ok"
        return "not found"

    print(with_registry(mark))
    return 0


def cmd_list(a):
    data = _load(None)
    for r in data["runs"]:
        print(json.dumps(r, ensure_ascii=False))
    return 0


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("register")
    pr.add_argument("--engine", required=True)
    pr.add_argument("--label", required=True)
    pr.add_argument("--pid", type=int, default=0)
    pr.add_argument("--progress", nargs="*", default=[])
    pr.add_argument("--stall", type=int, default=600)
    pr.add_argument("--deadline", type=int, default=0)
    pr.add_argument("--session-ref", default="")
    pr.add_argument("--context", default="")
    pr.add_argument("--workdir", default="")
    pr.set_defaults(fn=cmd_register)
    pd = sub.add_parser("done")
    pd.add_argument("run_id")
    pd.set_defaults(fn=cmd_done)
    ps = sub.add_parser("status")
    ps.add_argument("run_id")
    ps.add_argument("status")
    ps.set_defaults(fn=cmd_status)
    pf = sub.add_parser("fail")
    pf.add_argument("run_id")
    pf.set_defaults(fn=lambda a: cmd_status(argparse.Namespace(
        run_id=a.run_id, status="failed")))
    pu = sub.add_parser("update")
    pu.add_argument("run_id")
    pu.add_argument("--deadline", type=int, default=0,
                    help="seconds from now")
    pu.add_argument("--label", default="")
    pu.set_defaults(fn=cmd_update)
    pl = sub.add_parser("list")
    pl.set_defaults(fn=cmd_list)
    a = p.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
