"""per-agent GitHub App 認証（DESIGN §5.9）。

鍵は ~/.config/muse-brain/app-<agent>.pem（dir700/file600）。
既存instanceの鍵ファイル名が異なる場合は環境変数
MUSE_BRAIN_KEY_FILE で明示指定する（絶対パス、または
~/.config/muse-brain/ からの相対名）。
鍵が無い・cryptography が無い場合は dry-run に落ちる（実tokenを作らない）。
token はメモリ内キャッシュのみ。鍵・token をログに出さない。
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.request
from pathlib import Path

# 個別 agent の App 名・鍵ファイル名は instance 側の設定（この dict を
# 上書き or 環境で調整する）。既定は agent 名から機械的に導出する。
APP_NAMES: dict[str, str] = {}
KEY_FILES: dict[str, str] = {}


def app_name_for(agent: str) -> str:
    return APP_NAMES.get(agent, f"muse-brain-bot-{agent.lower()}")


def key_path(agent: str) -> Path:
    # 明示指定が最優先。sanitize 等で既定名が変わっても既存の鍵を
    # 指せるようにする（鍵が見つからないと dry-run に落ちるため）。
    explicit = os.environ.get("MUSE_BRAIN_KEY_FILE")
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_absolute():
            return path
        return Path.home() / ".config" / "muse-brain" / path
    name = KEY_FILES.get(agent, f"app-{agent.lower()}.pem")
    return Path.home() / ".config" / "muse-brain" / name


def slug_from_brain_yaml() -> str | None:
    """config/brain.yaml の repo_slug を読む。

    探索順: MUSE_BRAIN_REPO（cloneパス）配下 → このファイルの repo root。
    MUSE_BRAIN_REPO はパス専用で slug には使わない（取り違え防止）。
    """
    roots = []
    repo_path = os.environ.get("MUSE_BRAIN_REPO")
    if repo_path:
        roots.append(Path(repo_path).expanduser())
    roots.append(Path(__file__).resolve().parent.parent)
    for root in roots:
        cfg = root / "config" / "brain.yaml"
        try:
            for line in cfg.read_text(encoding="utf-8").splitlines():
                if line.startswith("repo_slug:"):
                    slug = line.split(":", 1)[1].strip().strip("'\"")
                    if slug:
                        return slug
        except OSError:
            continue
    return None


def resolve_repo_slug(explicit: str | None = None) -> str | None:
    return explicit or os.environ.get("MUSE_BRAIN_REPO_SLUG") \
        or slug_from_brain_yaml()


class GitHubAuthError(RuntimeError):
    """strict 指定時に認証情報が不足したときの例外。"""


class GitHubApp:
    def __init__(self, agent: str = "example-agent", repo_slug: str | None = None,
                 app_id: str | None = None, installation_id: str | None = None,
                 dry_run: bool = False, strict: bool = False):
        self.agent = agent
        self.repo_slug = resolve_repo_slug(repo_slug)
        self.app_id = app_id or os.environ.get("MUSE_BRAIN_APP_ID")
        self.installation_id = installation_id or os.environ.get(
            "MUSE_BRAIN_INSTALLATION_ID")
        self.key_file = key_path(agent)
        self.auth_missing = self._auth_missing()
        if strict and not dry_run and self.auth_missing:
            raise GitHubAuthError(
                "GitHub App auth incomplete: " + ", ".join(self.auth_missing))
        self.dry_run = dry_run or bool(self.auth_missing)
        self._token: str | None = None
        self._token_exp = 0.0
        self.actions: list[dict] = []  # dry-run 記録（token は含めない）

    def _auth_missing(self) -> list[str]:
        missing = []
        if not self.key_file.is_file():
            missing.append(f"key:{self.key_file}")
        if not self.app_id:
            missing.append("MUSE_BRAIN_APP_ID")
        if not self.installation_id:
            missing.append("MUSE_BRAIN_INSTALLATION_ID")
        if not self.repo_slug:
            missing.append("MUSE_BRAIN_REPO_SLUG")
        return missing

    def _jwt(self) -> str:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        now = int(time.time())
        header = {"alg": "RS256", "typ": "JWT"}
        payload = {"iat": now - 60, "exp": now + 540, "iss": self.app_id}

        def b64(obj) -> str:
            raw = json.dumps(obj, separators=(",", ":")).encode()
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

        signing_input = f"{b64(header)}.{b64(payload)}".encode()
        key = serialization.load_pem_private_key(
            self.key_file.read_bytes(), password=None)
        sig = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
        return signing_input.decode() + "." + \
            base64.urlsafe_b64encode(sig).rstrip(b"=").decode()

    def token(self) -> str | None:
        if self.dry_run:
            return None
        if self._token and time.time() < self._token_exp - 60:
            return self._token
        req = urllib.request.Request(
            f"https://api.github.com/app/installations/{self.installation_id}"
            "/access_tokens",
            method="POST",
            headers={"Authorization": f"Bearer {self._jwt()}",
                     "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
        self._token = data["token"]
        self._token_exp = time.time() + 3600
        return self._token

    def api(self, method: str, path: str, body: dict | None = None):
        """GitHub API 呼び出し。dry-run では記録のみで None を返す。"""
        self.actions.append({"method": method, "path": path,
                             "body_keys": sorted((body or {}).keys())})
        if self.dry_run:
            return None
        req = urllib.request.Request(
            f"https://api.github.com{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {self.token()}",
                     "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return json.loads(raw) if raw else {}

    def create_pr(self, branch: str, title: str, body: str = "",
                  labels: list[str] | None = None):
        pr = self.api("POST", f"/repos/{self.repo_slug}/pulls",
                      {"title": title, "head": branch, "base": "main", "body": body})
        if pr and labels:
            self.api("POST",
                     f"/repos/{self.repo_slug}/issues/{pr['number']}/labels",
                     {"labels": labels})
        return pr

    def create_check_run(self, head_sha: str, conclusion: str = "success"):
        return self.api("POST", f"/repos/{self.repo_slug}/check-runs",
                        {"name": "validate", "head_sha": head_sha,
                         "status": "completed", "conclusion": conclusion})

    def merge_pr(self, number: int, commit_message: str):
        return self.api("PUT", f"/repos/{self.repo_slug}/pulls/{number}/merge",
                        {"merge_method": "squash", "commit_message": commit_message})


# --- 通知 Issue の状態付き dedupe（DESIGN §5.5 通知、NOTES 12） ---
NOTIFY_STATE = "notify-state.json"


def _load_notify_state(state_dir: Path) -> dict:
    try:
        data = json.loads((state_dir / NOTIFY_STATE).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _save_notify_state(state_dir: Path, state: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = state_dir / (NOTIFY_STATE + f".tmp{os.getpid()}")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, state_dir / NOTIFY_STATE)


def notify_marker(key: str) -> str:
    return f"<!-- muse-brain-notify:{key} -->"


def notify_issue(app: "GitHubApp", state_dir: Path, key: str, title: str,
                 body: str, labels: list[str] | None = None,
                 now_epoch: float | None = None) -> dict:
    """同じ異常 key で open Issue を量産しない。

    判定順: (1) state file の既存番号が open か API で確認
    (2) 無ければ open Issue 一覧から marker を検索（state 消失時の回復）
    (3) どちらも無ければ新規起票。dry-run では起票も state 書込もしない。
    """
    epoch = time.time() if now_epoch is None else now_epoch
    if app.dry_run:
        return {"key": key, "action": "dry-run", "issue": None}
    state = _load_notify_state(state_dir)
    entry = state.get(key) or {}
    number = entry.get("issue")
    if number:
        issue = app.api("GET", f"/repos/{app.repo_slug}/issues/{number}")
        if issue and issue.get("state") == "open":
            entry.update({"last_seen": epoch,
                          "count": int(entry.get("count", 1)) + 1})
            state[key] = entry
            _save_notify_state(state_dir, state)
            return {"key": key, "action": "deduped-state", "issue": number,
                    "count": entry["count"]}
    marker = notify_marker(key)
    issues = app.api(
        "GET", f"/repos/{app.repo_slug}/issues?state=open&per_page=100") or []
    for issue in issues:
        if marker in (issue.get("body") or ""):
            state[key] = {"issue": issue["number"], "first_seen": epoch,
                          "last_seen": epoch, "count": 1}
            _save_notify_state(state_dir, state)
            return {"key": key, "action": "deduped-search",
                    "issue": issue["number"], "count": 1}
    payload = {"title": title, "body": body + "\n\n" + marker}
    if labels:
        payload["labels"] = labels
    created = app.api("POST", f"/repos/{app.repo_slug}/issues", payload) or {}
    state[key] = {"issue": created.get("number"), "first_seen": epoch,
                  "last_seen": epoch, "count": 1}
    _save_notify_state(state_dir, state)
    return {"key": key, "action": "created", "issue": created.get("number"),
            "count": 1}


def resolve_notify(state_dir: Path, key: str) -> bool:
    """異常が解消したら state を消す（次回は新規起票される）。Issue 自体は閉じない。"""
    state = _load_notify_state(state_dir)
    if key not in state:
        return False
    del state[key]
    _save_notify_state(state_dir, state)
    return True
