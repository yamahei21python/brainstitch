"""git コマンドの共通ヘルパと秘密文字列のマスク。

token を URL・argv に載せずに GitHub へ認証するため、`git_auth_env` で
環境変数経由の `http.extraHeader`（Authorization: basic）を渡す。
"""
from __future__ import annotations

import base64
import os
import re
import subprocess
from pathlib import Path

# URL 内の認証情報（https://user:pass@host 形式）を伏せる
_CRED_URL = re.compile(r"(https?://)[^/@\s]+@")
# git 子プロセスへ渡さない機密 env（agent.env 自動読込みで os.environ に
# 載った admin token が hooks/子プロセスへ漏れないようにする）。
_SECRET_CHILD_ENV = frozenset({"MUSE_BRAIN_ADMIN_TOKEN", "MUSE_BRAIN_TOKEN"})


def child_git_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """git 子プロセス用 env（機密キーを除く）。"""
    env = dict(os.environ if base_env is None else base_env)
    for key in _SECRET_CHILD_ENV:
        env.pop(key, None)
    return env


def mask_secrets(text: str, secrets: tuple[str, ...] | list[str] = ()) -> str:
    """token を含む URL の認証部と既知の secret 値をマスクする（ログ・例外用）。"""
    masked = _CRED_URL.sub(r"\1***@", text or "")
    for secret in secrets or ():
        if secret:
            masked = masked.replace(secret, "***")
    return masked


def github_https_url(slug: str) -> str:
    """token を含まない GitHub repo の HTTPS URL。"""
    return f"https://github.com/{slug}.git"


def git_auth_env(token: str,
                 base_env: dict[str, str] | None = None) -> dict[str, str]:
    """App token を argv・URL に載せず git へ渡す環境変数を作る。

    GIT_CONFIG_COUNT/KEY/VALUE は `git -c key=value` 相当を環境変数で渡す
    git の仕組み。`http.extraHeader` に Authorization: basic を足すので、
    remote URL は token 無しのまま fetch/push でき、ps の引数にも現れない。
    """
    env = child_git_env(base_env)
    try:
        count = int(env.get("GIT_CONFIG_COUNT", "0") or "0")
    except ValueError:
        count = 0
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env["GIT_CONFIG_COUNT"] = str(count + 1)
    env[f"GIT_CONFIG_KEY_{count}"] = "http.extraHeader"
    env[f"GIT_CONFIG_VALUE_{count}"] = f"AUTHORIZATION: basic {basic}"
    return env


def git_run(repo: Path, *args: str, check: bool = False,
            env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=check,
                          env=child_git_env(env))


def git_stdout(repo: Path, *args: str) -> str | None:
    result = git_run(repo, *args)
    if result.returncode != 0:
        return None
    return result.stdout.strip()
