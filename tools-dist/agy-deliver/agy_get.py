#!/usr/bin/env python3
"""agy_get.py - Muse-side retriever/verifier for Antigravity deliverables.

Conforms to SPEC.md v1.0 §4, §5 and verified AGY adapter specifications.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import reemit

BASE = "https://generativelanguage.googleapis.com/v1beta"
HOST = "generativelanguage.googleapis.com"

TERMINAL_OK = {"completed"}
TERMINAL_BAD = {"failed", "error", "cancelled", "canceled", "expired"}

DEFAULT_WRAPPER_PATH = "~/workspace/custom-connectors/custom.gemini/bin/antigravity.py"

PROTOCOL_REMINDER_SENTENCE = (
    "返信にはプロトコル仕様に従い、REEMIT チャンクブロックのみを含め、"
    "説明文などの散文は含めないでください。2MiB超の場合は REEMIT-REFUSED <path> too-large を返してください。"
)


class SecurityError(Exception):
    """Raised when an archive member violates security boundaries."""
    pass


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Urllib redirect handler that does not follow redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_wrapper_path() -> str:
    """Returns the absolute path to antigravity.py wrapper.

    Defaults to ~/workspace/custom-connectors/custom.gemini/bin/antigravity.py,
    overridable via AGY_WRAPPER_PATH environment variable.
    """
    env_path = os.environ.get("AGY_WRAPPER_PATH")
    if env_path:
        return os.path.expanduser(env_path)
    return os.path.expanduser(DEFAULT_WRAPPER_PATH)


def apply_surrogate_auth(req: urllib.request.Request) -> None:
    """Applies surrogate authentication to req.

    Inserts /opt/muse/skills/custom-connector-setup/bin to sys.path and invokes
    add_surrogate_to_request(req, 'custom.gemini', allowed_hosts=[HOST]).
    Fails hard with RuntimeError if dynamic_credentials cannot be imported.
    """
    connector_bin = "/opt/muse/skills/custom-connector-setup/bin"
    if connector_bin not in sys.path:
        sys.path.insert(0, connector_bin)

    try:
        from dynamic_credentials import add_surrogate_to_request  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            f"Failed to import dynamic_credentials from {connector_bin}: {e}. "
            "Cannot authenticate to AGY service without surrogate credentials."
        ) from e

    add_surrogate_to_request(req, "custom.gemini", allowed_hosts=[HOST])


# Module-level surrogate hook for testing/pluggability
surrogate_auth_fn: Callable[[urllib.request.Request], None] = apply_surrogate_auth
sleep_fn: Callable[[float], None] = time.sleep


# Adapter boundary (§5): All AGY-service access is behind these two functions
def poll_terminal(
    state: dict,
    interval: float = 15.0,
    timeout: float = 1800.0,
    opener: Optional[urllib.request.OpenerDirector] = None,
    sleep_fn_override: Optional[Callable[[float], None]] = None,
) -> dict:
    """Polls the interaction until it reaches a terminal status.

    Polls GET {BASE}/interactions/{interaction_id} every `interval` seconds
    up to `timeout` seconds.
    Terminal OK: {"completed"} -> returns response dict
    Terminal BAD: {"failed", "error", "cancelled", "canceled", "expired"} -> raises RuntimeError
    """
    if "terminal_result" in state:
        return state["terminal_result"]

    interaction_id = state.get("interaction_id")
    if not interaction_id:
        raise ValueError("state missing interaction_id")

    url = f"{BASE}/interactions/{interaction_id}"
    _sleep = sleep_fn_override or sleep_fn

    start_time = time.time()
    while True:
        req = urllib.request.Request(url, method="GET")
        surrogate_auth_fn(req)

        if opener:
            resp_cm = opener.open(req)
        else:
            resp_cm = urllib.request.urlopen(req)

        with resp_cm as resp:
            data = json.loads(resp.read().decode("utf-8"))

        status = str(data.get("status", "")).lower()
        if status in TERMINAL_OK:
            return data
        if status in TERMINAL_BAD:
            error_msg = data.get("error") or f"status: {status}"
            raise RuntimeError(f"Interaction terminal failure: {error_msg}")

        elapsed = time.time() - start_time
        if elapsed >= timeout:
            raise TimeoutError(
                f"Polling interaction {interaction_id} timed out after {elapsed:.1f}s (last status: {status})"
            )

        _sleep(interval)


def download_snapshot(
    state: dict,
    dest_path: str,
    opener: Optional[urllib.request.OpenerDirector] = None,
) -> None:
    """Downloads the environment snapshot tar to dest_path (Hop 1 + Hop 2).

    Sends an authenticated GET to {BASE}/files/environment-{environment_id}:download?alt=media
    with redirects disabled. The real service answers either:
      - HTTP 200 with the tar body directly (streamed to dest_path), or
      - a 3xx redirect to a signed URL (downloaded with curl, WITHOUT auth).
    Raises on any failure. Mirrors antigravity.py do_fetch, plus curl for the
    redirect branch. (Fixed at Muse acceptance 2026-11-04: the first version
    assumed a signed URL is always returned and failed on direct-200 tars.)
    Test hooks: state["snapshot_path"] copies a local file; state["snapshot_url"]
    is curled directly.
    """
    if "snapshot_path" in state:
        shutil.copy2(state["snapshot_path"], dest_path)
        return
    if "snapshot_url" in state:
        _curl_download(state["snapshot_url"], dest_path)
        return

    env_id = state.get("environment_id")
    if not env_id:
        raise ValueError("state missing environment_id")

    url = f"{BASE}/files/environment-{env_id}:download?alt=media"
    req = urllib.request.Request(url, method="GET")
    surrogate_auth_fn(req)

    effective_opener = opener or urllib.request.build_opener(NoRedirectHandler)
    try:
        with effective_opener.open(req) as resp:
            with open(dest_path, "wb") as f:
                shutil.copyfileobj(resp, f)
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            location = e.headers.get("Location")
            if location:
                _curl_download(location, dest_path)
                return
        raise


def _curl_download(url: str, dest_path: str) -> None:
    """Downloads url to dest_path with curl (no auth headers are ever added)."""
    res = subprocess.run(
        ["curl", "-fL", "--retry", "0", "--max-time", "300", "-o", dest_path, url],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"curl failed with code {res.returncode}: "
            f"{res.stderr.decode('utf-8', errors='replace')}"
        )


def default_shell_continue(state_file: str, prompt: str) -> str:
    """Shells out to antigravity.py continue --prompt using canonical wrapper path."""
    wrapper = get_wrapper_path()
    cmd = [
        "python3",
        wrapper,
        "--state",
        state_file,
        "continue",
        "--prompt",
        prompt,
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"antigravity wrapper ({wrapper}) continue failed: {res.stderr}"
        )
    # The wrapper prints a JSON result object; the agent's reply text lives in
    # its "final" field. Parsing raw stdout would feed JSON-escaped text (\\n
    # literals instead of newlines) to the REEMIT parser and fail. Extract the
    # final field; fall back to raw stdout when it is not JSON.
    # (Fixed at Muse acceptance 2026-11-04, live reemit test.)
    out = res.stdout
    try:
        start = out.rfind("\n{")
        obj = json.loads(out[start + 1:] if start >= 0 else out)
        if isinstance(obj, dict) and isinstance(obj.get("final"), str):
            return obj["final"]
    except Exception:
        pass
    return out


# Pluggable continue function for testing
continue_fn: Callable[[str, str], str] = default_shell_continue


def parse_manifest_content(content: str) -> List[Dict[str, Any]]:
    """Parses manifest from either MANIFEST.json format or DELIVERY block format."""
    m = re.search(
        r"DELIVERY-MANIFEST-BEGIN\s*([\s\S]*?)\s*DELIVERY-MANIFEST-END", content
    )
    if m:
        raw_json = m.group(1).strip()
        data = json.loads(raw_json)
        return [
            {"path": item["p"], "bytes": item["b"], "sha256": item["s"].lower()}
            for item in data
        ]

    data = json.loads(content)
    if isinstance(data, dict) and "files" in data:
        files = data["files"]
        return [
            {
                "path": item["path"],
                "bytes": item["bytes"],
                "sha256": item["sha256"].lower(),
            }
            for item in files
        ]
    elif isinstance(data, list):
        normalized = []
        for item in data:
            if "p" in item:
                normalized.append(
                    {
                        "path": item["p"],
                        "bytes": item["b"],
                        "sha256": item["s"].lower(),
                    }
                )
            else:
                normalized.append(
                    {
                        "path": item["path"],
                        "bytes": item["bytes"],
                        "sha256": item["sha256"].lower(),
                    }
                )
        return normalized

    raise ValueError("Unrecognized manifest content format")


def load_manifest_file(filepath: str) -> List[Dict[str, Any]]:
    """Loads manifest from a file."""
    with open(filepath, "r", encoding="utf-8") as f:
        content = f.read()
    return parse_manifest_content(content)


def compute_file_sha256(filepath: str) -> str:
    """Computes lowercase sha256 hex digest for a file."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def inspect_tar_security(tar_path: str) -> None:
    """Inspects tar members for absolute paths or path traversal (..) before extraction."""
    with tarfile.open(tar_path, "r:*") as tf:
        for name in tf.getnames():
            norm_name = name.replace("\\", "/")
            parts = Path(norm_name).parts
            if norm_name.startswith("/") or ".." in parts:
                raise SecurityError(
                    f"Tar member path violates security boundary (absolute or ..): {name}"
                )


def locate_outbox(work_dir: str) -> Optional[str]:
    """Finds the directory named 'outbox' that contains MANIFEST.json (shallowest match wins)."""
    candidates_with_manifest: List[Tuple[int, str]] = []
    candidates_named_outbox: List[Tuple[int, str]] = []

    work_path = Path(work_dir).resolve()
    for root, dirs, files in os.walk(work_path):
        dir_name = os.path.basename(root)
        if dir_name == "outbox":
            try:
                rel = Path(root).relative_to(work_path)
                depth = len(rel.parts)
            except ValueError:
                depth = 9999

            candidates_named_outbox.append((depth, root))
            if "MANIFEST.json" in files:
                candidates_with_manifest.append((depth, root))

    if candidates_with_manifest:
        candidates_with_manifest.sort(key=lambda x: x[0])
        return candidates_with_manifest[0][1]

    if candidates_named_outbox:
        candidates_named_outbox.sort(key=lambda x: x[0])
        return candidates_named_outbox[0][1]

    return None


def run_agy_get(
    state_file: str,
    out_dir: str,
    manifest_arg: Optional[str] = None,
    reemit_mode: str = "on",
    max_rounds: int = 2,
    attempts: int = 5,
    no_download: bool = False,
) -> int:
    """Main execution logic for agy_get.

    Returns exit code:
      0 = complete
      2 = partial (receipt written, some entries missing/corrupt)
      1 = hard error
    """
    # 1. Load state
    if not os.path.isfile(state_file):
        print(f"Error: State file not found: {state_file}", file=sys.stderr)
        return 1

    try:
        with open(state_file, "r", encoding="utf-8") as f:
            state = json.load(f)
    except Exception as e:
        print(f"Error reading state file: {e}", file=sys.stderr)
        return 1

    try:
        _ = poll_terminal(state)
    except Exception as e:
        print(f"Error polling terminal state: {e}", file=sys.stderr)
        return 1

    # Check manifest argument if --no-download is specified
    if no_download and not manifest_arg:
        print("Error: --no-download requires --manifest", file=sys.stderr)
        return 1

    download_attempts = 0
    download_success = False
    temp_dir = tempfile.mkdtemp(prefix="agy_work_")
    tar_path = os.path.join(temp_dir, "snapshot.tar")
    extracted_work_dir = os.path.join(temp_dir, "extracted")

    try:
        # 2. Download environment snapshot
        if not no_download:
            backoffs = [5, 15, 30, 60]
            for attempt in range(1, attempts + 1):
                download_attempts = attempt
                try:
                    download_snapshot(state, tar_path)

                    # Verify downloaded file opens as a tar
                    if not tarfile.is_tarfile(tar_path):
                        raise RuntimeError("Downloaded file is not a valid tar")
                    with tarfile.open(tar_path, "r:*") as tf:
                        _ = tf.getmembers()

                    download_success = True
                    break
                except Exception as e:
                    if attempt < attempts:
                        sleep_time = backoffs[min(attempt - 1, len(backoffs) - 1)]
                        sleep_fn(sleep_time)

            if not download_success:
                if reemit_mode != "on" or not manifest_arg:
                    print(
                        "Error: Snapshot download failed and reemit fallback impossible",
                        file=sys.stderr,
                    )
                    return 1

        # 3. Extract defensive & locate outbox
        located_outbox: Optional[str] = None
        if download_success:
            try:
                inspect_tar_security(tar_path)
            except SecurityError as e:
                print(f"Security error: {e}", file=sys.stderr)
                return 1

            os.makedirs(extracted_work_dir, exist_ok=True)
            try:
                subprocess.run(
                    ["tar", "-xf", tar_path, "-C", extracted_work_dir],
                    check=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except Exception as e:
                print(f"Error extracting tar snapshot: {e}", file=sys.stderr)
                return 1

            located_outbox = locate_outbox(extracted_work_dir)

        # 4. Determine expected manifest
        manifest_entries: List[Dict[str, Any]] = []
        if manifest_arg:
            if not os.path.isfile(manifest_arg):
                print(
                    f"Error: Specified manifest file not found: {manifest_arg}",
                    file=sys.stderr,
                )
                return 1
            try:
                manifest_entries = load_manifest_file(manifest_arg)
            except Exception as e:
                print(
                    f"Error loading manifest file {manifest_arg}: {e}", file=sys.stderr
                )
                return 1
        elif located_outbox:
            snapshot_manifest = os.path.join(located_outbox, "MANIFEST.json")
            if os.path.isfile(snapshot_manifest):
                try:
                    manifest_entries = load_manifest_file(snapshot_manifest)
                except Exception as e:
                    print(f"Error loading snapshot manifest: {e}", file=sys.stderr)
                    return 1
            else:
                print(
                    "Error: No MANIFEST.json in snapshot outbox and no --manifest provided",
                    file=sys.stderr,
                )
                return 1
        else:
            print("Error: Could not locate outbox or manifest", file=sys.stderr)
            return 1

        os.makedirs(out_dir, exist_ok=True)

        # 5. Verify every entry in manifest
        files_report: List[Dict[str, Any]] = []
        for entry in manifest_entries:
            p = entry["path"]
            exp_bytes = entry["bytes"]
            exp_sha = entry["sha256"].lower()

            status = "missing"
            source: Optional[str] = None

            if located_outbox:
                target_f = os.path.join(located_outbox, p)
                if os.path.isfile(target_f):
                    act_bytes = os.path.getsize(target_f)
                    act_sha = compute_file_sha256(target_f)
                    if act_bytes == exp_bytes and act_sha == exp_sha:
                        status = "verified"
                        source = "snapshot"
                        dest_f = os.path.join(out_dir, p)
                        os.makedirs(os.path.dirname(dest_f), exist_ok=True)
                        shutil.copy2(target_f, dest_f)
                    else:
                        status = "corrupt"
                        source = "snapshot"
                else:
                    status = "missing"
                    source = "snapshot"

            files_report.append(
                {
                    "path": p,
                    "bytes": exp_bytes,
                    "sha256": exp_sha,
                    "status": status,
                    "source": source,
                }
            )

        # Find extra files in outbox
        extra_files: List[str] = []
        if located_outbox and os.path.isdir(located_outbox):
            manifest_path_set = {entry["path"] for entry in manifest_entries}
            outbox_path = Path(located_outbox)
            for root, dirs, files in os.walk(outbox_path):
                dirs.sort()
                files.sort()
                for fn in files:
                    fp = Path(root) / fn
                    rel_p = fp.relative_to(outbox_path).as_posix()
                    if rel_p == "MANIFEST.json":
                        continue
                    if rel_p not in manifest_path_set:
                        extra_files.append(rel_p)
            extra_files.sort()

        # 6. Reemit duty for missing/corrupt entries
        if reemit_mode == "on":
            for item in files_report:
                if item["status"] in ("missing", "corrupt"):
                    p = item["path"]
                    exp_bytes = item["bytes"]
                    exp_sha = item["sha256"]

                    prompt = f"REEMIT {p}\n{PROTOCOL_REMINDER_SENTENCE}"
                    for _ in range(max_rounds):
                        try:
                            reply_text = continue_fn(state_file, prompt)
                            parsed = reemit.parse_reemit(reply_text, target_path=p)
                            if parsed.status == "refused":
                                break
                            if parsed.status == "ok" and parsed.data is not None:
                                if (
                                    len(parsed.data) == exp_bytes
                                    and parsed.sha256.lower() == exp_sha
                                ):
                                    dest_f = os.path.join(out_dir, p)
                                    os.makedirs(os.path.dirname(dest_f), exist_ok=True)
                                    with open(dest_f, "wb") as f_out:
                                        f_out.write(parsed.data)
                                    item["status"] = "reemitted"
                                    item["source"] = "reemit"
                                    break
                        except Exception:
                            pass

        # 7. Write <out>/RECEIPT.json
        all_complete = all(
            item["status"] in ("verified", "reemitted") for item in files_report
        )
        receipt_data = {
            "complete": all_complete,
            "files": files_report,
            "extra": extra_files,
            "attempts": {"download": download_attempts},
        }

        receipt_path = os.path.join(out_dir, "RECEIPT.json")
        with open(receipt_path, "w", encoding="utf-8") as f:
            json.dump(receipt_data, f, indent=2, ensure_ascii=False)
            f.write("\n")

        # 8. Exit code: 0 = complete, 2 = partial
        return 0 if all_complete else 2

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Retrieve and verify Antigravity deliverables."
    )
    parser.add_argument("--state", required=True, help="Path to state.json")
    parser.add_argument("--out", required=True, help="Output directory")
    parser.add_argument(
        "--manifest",
        help="External manifest path (overrides snapshot manifest)",
    )
    parser.add_argument(
        "--reemit",
        choices=["on", "off"],
        default="on",
        help="Enable/disable REEMIT recovery (default: on)",
    )
    parser.add_argument(
        "--max-rounds",
        type=int,
        default=2,
        help="Max REEMIT rounds per file (default: 2)",
    )
    parser.add_argument(
        "--attempts",
        type=int,
        default=5,
        help="Max snapshot download attempts (default: 5)",
    )
    parser.add_argument(
        "--no-download",
        action="store_true",
        help="Skip snapshot download; go straight to reemit (requires --manifest)",
    )

    args = parser.parse_args(argv)
    return run_agy_get(
        state_file=args.state,
        out_dir=args.out,
        manifest_arg=args.manifest,
        reemit_mode=args.reemit,
        max_rounds=args.max_rounds,
        attempts=args.attempts,
        no_download=args.no_download,
    )


if __name__ == "__main__":
    sys.exit(main())
