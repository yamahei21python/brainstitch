"""agent骨格チェック（#52）。読み取り専用。修正はしない。

既存agentの骨格実測から決めた共通形（templates/agent-skeleton/）に対して
各 agent の不足を一覧化する。不足があれば exit 1。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# SOUL.md は repo 直下が正本（agent 個別には置かない）ため必須外。
REQUIRED_FILES = (
    "AGENTS.overlay.md",
    "IDENTITY.md",
    "TOOLS.md",
    "USER.md",
    "alignment/SUMMARY.source.md",
    "alignment/SYNTHESIS.md",
    "config/skills.yaml",
    "memory/people/INDEX.full.md",
    "memory/people/INDEX.hot.md",
    "memory/groups/INDEX.full.md",
    "memory/groups/INDEX.hot.md",
    "memory/sources/index.md",
    "memory/sources/recent.md",
)
REQUIRED_DIRS = (
    "memory/archive",
    "memory/topics",
    "inbox",
)


def check_agent(agent_dir: Path) -> list[str]:
    """不足項目（相対パス）のリスト。ディレクトリ不足は末尾 / 付き。"""
    missing = [rel for rel in REQUIRED_FILES
               if not (agent_dir / rel).is_file()]
    missing += [rel + "/" for rel in REQUIRED_DIRS
                if not (agent_dir / rel).is_dir()]
    return sorted(missing)


def check_repo(repo: Path) -> dict[str, list[str]]:
    agents = repo / "agents"
    if not agents.is_dir():
        return {}
    return {d.name: check_agent(d)
            for d in sorted(agents.iterdir()) if d.is_dir()}


def check_template(repo: Path) -> list[str]:
    """テンプレート自体が共通形を満たすか（README は必須外）。"""
    tpl = repo / "templates" / "agent-skeleton"
    if not tpl.is_dir():
        return ["templates/agent-skeleton/"]
    return check_agent(tpl)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="agent骨格チェック（読み取り専用）")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    repo = Path(args.repo)
    result = check_repo(repo)
    template_missing = check_template(repo)
    total = sum(len(v) for v in result.values())
    if args.json:
        print(json.dumps({
            "agents": result,
            "template_missing": template_missing,
            "total_missing": total,
            "required_files": list(REQUIRED_FILES),
            "required_dirs": list(REQUIRED_DIRS),
        }, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        for name, missing in result.items():
            if missing:
                print(f"{name}: missing {len(missing)}")
                for rel in missing:
                    print(f"  - agents/{name}/{rel}")
            else:
                print(f"{name}: ok")
        if template_missing:
            print(f"template: missing {len(template_missing)}: "
                  + ", ".join(template_missing))
        print(f"skeleton: {len(result)} agent(s), {total} missing, "
              f"template_missing={len(template_missing)}")
    return 1 if (total or template_missing) else 0


if __name__ == "__main__":
    raise SystemExit(main())
