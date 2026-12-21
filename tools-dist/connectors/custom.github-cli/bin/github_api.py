#!/usr/bin/env python3
"""GitHub REST API helper for the custom.github-cli connector (fine-grained PAT).

The credential is never read directly: requests carry a surrogate that the
runtime swaps for the stored PAT on egress to api.github.com.

Usage:
  github_api.py user
  github_api.py runs OWNER REPO [--limit N]
  github_api.py run OWNER REPO RUN_ID
  github_api.py dispatch OWNER REPO WORKFLOW_ID [--ref REF] [--input k=v ...]
  github_api.py cancel OWNER REPO RUN_ID
  github_api.py rerun OWNER REPO RUN_ID
  github_api.py logs OWNER REPO RUN_ID [--out DIR]
  github_api.py job-logs OWNER REPO JOB_ID [--out DIR]
  github_api.py api METHOD /path [--body JSON]
"""
import io
import json
import os
import sys
import urllib.error
import urllib.request
import zipfile

sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
from dynamic_credentials import add_surrogate_to_request, read_json_response

CONNECTOR = "custom.github-cli"
HOSTS = ["api.github.com"]
BASE = "https://api.github.com"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    add_surrogate_to_request(req, CONNECTOR, allowed_hosts=HOSTS)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=30) as resp:
            raw = resp.read()
            if not raw:
                return {"status": resp.status}
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        print(f"HTTP {e.code}: {raw}", file=sys.stderr)
        sys.exit(1)


class _NoFollow(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download_log_zip(path, out_dir):
    """Download an Actions log zip.

    The API answers with a redirect to a signed URL on another host. The
    authenticated request never follows it: capture the Location, then fetch
    it without any credential (the signed URL needs none).
    """
    req = urllib.request.Request(BASE + path, method="GET")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    add_surrogate_to_request(req, CONNECTOR, allowed_hosts=HOSTS)
    location = None
    try:
        with urllib.request.build_opener(_NoFollow()).open(req, timeout=30) as resp:
            payload = resp.read()
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            location = e.headers.get("Location")
            payload = None
        else:
            print(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')}", file=sys.stderr)
            sys.exit(1)
    if location:
        req2 = urllib.request.Request(location, method="GET")
        with urllib.request.build_opener().open(req2, timeout=180) as resp:
            payload = resp.read()
    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, "logs.zip")
    with open(zip_path, "wb") as f:
        f.write(payload)
    files = []
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        zf.extractall(out_dir)
        for info in zf.infolist():
            if not info.is_dir():
                files.append({"path": info.filename, "size": info.file_size})
    return {"out_dir": out_dir, "zip": zip_path, "files": files}


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    cmd, args = argv[0], argv[1:]

    if cmd == "user":
        out = call("GET", "/user")
    elif cmd == "runs":
        owner, repo = args[0], args[1]
        limit = 10
        if "--limit" in args:
            limit = int(args[args.index("--limit") + 1])
        data = call("GET", f"/repos/{owner}/{repo}/actions/runs?per_page={limit}")
        out = [
            {
                "id": r["id"],
                "name": r["name"],
                "run_number": r["run_number"],
                "status": r["status"],
                "conclusion": r["conclusion"],
                "event": r["event"],
                "head_sha": r["head_sha"][:7],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "url": r["html_url"],
            }
            for r in data.get("workflow_runs", [])
        ]
    elif cmd == "run":
        owner, repo, run_id = args[0], args[1], args[2]
        run = call("GET", f"/repos/{owner}/{repo}/actions/runs/{run_id}")
        jobs = call("GET", f"/repos/{owner}/{repo}/actions/runs/{run_id}/jobs")
        out = {
            "id": run["id"],
            "name": run["name"],
            "run_number": run["run_number"],
            "status": run["status"],
            "conclusion": run["conclusion"],
            "event": run["event"],
            "head_sha": run["head_sha"][:7],
            "created_at": run["created_at"],
            "run_started_at": run.get("run_started_at"),
            "updated_at": run["updated_at"],
            "url": run["html_url"],
            "jobs": [
                {
                    "name": j["name"],
                    "status": j["status"],
                    "conclusion": j["conclusion"],
                    "started_at": j["started_at"],
                    "steps": [
                        {
                            "name": s["name"],
                            "status": s["status"],
                            "conclusion": s["conclusion"],
                            "number": s["number"],
                        }
                        for s in j.get("steps", [])
                    ],
                }
                for j in jobs.get("jobs", [])
            ],
        }
    elif cmd == "dispatch":
        owner, repo, workflow = args[0], args[1], args[2]
        ref = "main"
        inputs = {}
        i = 3
        while i < len(args):
            if args[i] == "--ref":
                ref = args[i + 1]
                i += 2
            elif args[i] == "--input":
                k, _, v = args[i + 1].partition("=")
                inputs[k] = v
                i += 2
            else:
                i += 1
        body = {"ref": ref}
        if inputs:
            body["inputs"] = inputs
        out = call(
            "POST",
            f"/repos/{owner}/{repo}/actions/workflows/{workflow}/dispatches",
            body,
        )
    elif cmd == "cancel":
        owner, repo, run_id = args[0], args[1], args[2]
        out = call("POST", f"/repos/{owner}/{repo}/actions/runs/{run_id}/cancel")
    elif cmd == "rerun":
        owner, repo, run_id = args[0], args[1], args[2]
        out = call("POST", f"/repos/{owner}/{repo}/actions/runs/{run_id}/rerun")
    elif cmd in ("logs", "job-logs"):
        owner, repo, target = args[0], args[1], args[2]
        out_dir = os.path.expanduser(f"~/workspace/scratch/gh-logs/{cmd}-{target}")
        if "--out" in args:
            out_dir = args[args.index("--out") + 1]
        if cmd == "logs":
            path = f"/repos/{owner}/{repo}/actions/runs/{target}/logs"
        else:
            path = f"/repos/{owner}/{repo}/actions/jobs/{target}/logs"
        out = download_log_zip(path, out_dir)
    elif cmd == "api":
        method, path = args[0], args[1]
        body = None
        if "--body" in args:
            body = json.loads(args[args.index("--body") + 1])
        elif "--body-file" in args:
            with open(args[args.index("--body-file") + 1]) as f:
                body = json.load(f)
        out = call(method, path, body)
    else:
        print(__doc__)
        return 1

    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
