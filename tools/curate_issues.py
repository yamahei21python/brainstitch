"""curate_issues.py: curator からの publish と週次 review Issue 起票。"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import default_state_dir, parse_frontmatter  # noqa: E402
from curate_store import _load_facts  # noqa: E402
from github_app import GitHubApp, notify_issue  # noqa: E402

__all__ = ["publish_after_curate", "tentative_review_issue",
           "decisions_review_issue"]


def publish_after_curate(repo: Path, agent: str = "example-agent",
                         publish: bool = False,
                         state_dir: Path | None = None) -> dict:
    """処理結果を daemon 経路で commit/publish する（NOTES 8）。

    既定は dry-run 計画のみ。publish=True の明示時のみ実 publish し、
    その場合も App 鍵が無い環境では daemon 側が dry-run に落ちる。
    curator の変更は即時 publish（--now 相当、デバウンス対象外）。
    """
    from sync_daemon import run_cycle
    return run_cycle(repo, agent, dry_run=not publish, now=True,
                     state_dir=state_dir)


def tentative_review_issue(repo: Path, agent: str = "example-agent",
                           publish: bool = False,
                           state_dir: Path | None = None,
                           now: datetime | None = None) -> dict:
    """tentative 週次棚卸し Issue（DESIGN: 週次 tentative-review）。

    tentative が1件以上ある週に1回だけ起票する。dedupe は notify_issue
    （state＋marker検索）で、key は ISO 週。publish=False（既定）や
    App 鍵が無い環境では dry-run 計画のみで起票しない。
    """
    now = now or datetime.now(timezone.utc)
    facts = _load_facts(repo)
    tentative = [m for m in (e["meta"] for e in facts.values())
                 if m.get("tier", "tentative") == "tentative"]
    iso = now.isocalendar()
    key = f"tentative-review-{iso.year}-W{iso.week:02d}"
    if not tentative:
        return {"key": key, "action": "none", "tentative": 0}
    lines = [f"- {m.get('id')}: {m.get('claim')}" for m in
             sorted(tentative, key=lambda m: str(m.get("id")))]
    body = ("tentative fact の週次棚卸しです。本人確認が取れたものは "
            "memory/approvals/ に approval file を置いてください"
            "（不要なものは deprecate 提案）。\n\n" + "\n".join(lines))
    app = GitHubApp(agent, dry_run=not publish)
    result = notify_issue(
        app, state_dir or default_state_dir(), key,
        f"tentative-review {iso.year}-W{iso.week:02d}: "
        f"{len(tentative)}件", body)
    return {**result, "tentative": len(tentative)}


def decisions_review_issue(repo: Path, agent: str = "example-agent",
                           publish: bool = False,
                           state_dir: Path | None = None,
                           now: datetime | None = None) -> dict:
    """判断ログ週次集約 Issue（tentative 週次と同方式）。

    直近7日の decisions/*.md を situation 別に集約し、ルール化候補として
    週1回だけ起票する。dedupe は notify_issue、key は ISO 週。
    publish=False（既定）や App 鍵が無い環境では dry-run 計画のみ。
    """
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=7)).date().isoformat()
    entries = []
    d = repo / "decisions"
    if d.is_dir():
        for path in sorted(d.glob("*.md")):
            if path.name == "README.md":
                continue
            meta, _ = parse_frontmatter(path.read_text(encoding="utf-8"))
            if meta and str(meta.get("date") or "") >= since:
                entries.append(meta)
    iso = now.isocalendar()
    key = f"decisions-review-{iso.year}-W{iso.week:02d}"
    if not entries:
        return {"key": key, "action": "none", "decisions": 0}
    by_situation: dict[str, list] = {}
    for m in entries:
        by_situation.setdefault(str(m.get("situation")), []).append(m)
    lines = []
    for situation in sorted(by_situation):
        lines.append(f"## {situation}")
        for m in by_situation[situation]:
            lines.append(f"- {m.get('agent')} {m.get('date')}: "
                         f"{m.get('choice')}（理由: {m.get('reason')}）")
    body = ("直近7日の判断ログ集約です。共通ルール化する候補があれば "
            "AGENTS.md / rules/ への昇格を承認してください"
            "（既定は本人の負担が一番少ない方向）。\n\n"
            + "\n".join(lines))
    app = GitHubApp(agent, dry_run=not publish)
    result = notify_issue(
        app, state_dir or default_state_dir(), key,
        f"decisions-review {iso.year}-W{iso.week:02d}: "
        f"{len(entries)}件", body)
    return {**result, "decisions": len(entries)}
