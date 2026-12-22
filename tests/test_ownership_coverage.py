"""ownership.yaml カバー範囲（#55）のテスト。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

from brain_common import (  # noqa: E402
    effective_ownership, ownership_errors, writer_for_path)

AGENTS = ("example-agent", "example-agent-c", "example-agent-b")


class TestOwnershipCoverage(unittest.TestCase):
    def test_no_overlap_for_each_agent(self):
        for agent in AGENTS:
            self.assertEqual(ownership_errors(REPO_ROOT, agent), [],
                             agent)

    def test_previously_undefined_paths_now_covered(self):
        writers = effective_ownership(REPO_ROOT, "example-agent")
        cases = {
            "skills/example/SKILL.md": "skills-maintainer",
            "connectors/custom.example/CONNECTOR.md":
                "connectors-maintainer",
            "connectors/manifest.yaml": "connectors-maintainer",
            "tools-dist/connectors/custom.example/bin/x.py":
                "connectors-maintainer",
            "tools/example.py": "code-maintainer",
            "tests/test_example.py": "code-maintainer",
            "tools-dist/last30days/SKILL.md": "dist-maintainer",
            "tools-dist/local-search/local_search.py": "dist-maintainer",
            "tools-registry/example.md": "registry-maintainer",
            "rules/example.md": "docs-maintainer",
            "docs/example.md": "docs-maintainer",
            "templates/agent-skeleton/README.md": "docs-maintainer",
            "agents/example-agent/AGENTS.overlay.md": "agent",
            "config/brain.yaml": "config-maintainer",
            "ownership.yaml": "config-maintainer",
            "SOUL.md": "docs-maintainer",
            # instance 側 data 系（公開repoには無いが writer は定義済み）
            "memory/facts/example.md": "curator",
            "index/example.md": "curator",
            "decisions/example.md": "agent",
        }
        for path, expected in cases.items():
            self.assertEqual(writer_for_path(writers, path), expected,
                             path)

    def test_agent_overlay_is_own_agent_only(self):
        writers = effective_ownership(REPO_ROOT, "example-agent")
        self.assertIsNone(
            writer_for_path(writers, "agents/example-agent-b/AGENTS.overlay.md"))

    def test_human_only_paths_stay_undefined(self):
        writers = effective_ownership(REPO_ROOT, "example-agent")
        for path in ("memory/approvals/example.yaml",
                     "memory/entities/preferences/other/x.md"):
            self.assertIsNone(writer_for_path(writers, path), path)

    def test_every_top_level_dir_has_a_writer(self):
        # 新しいトップレベルが増えたら ownership 追加を強制する。
        # memory/ は curator 等の部分定義のため代表パスで確認する。
        writers = effective_ownership(REPO_ROOT, "example-agent")
        representatives = {
            # instance 側にだけある data 系トップレベル
            "agents": "agents/example-agent/AGENTS.overlay.md",
            "decisions": "decisions/example.md",
            "index": "index/example.md",
            "memory": "memory/facts/example.md",
            "config": "config/brain.yaml",
            "connectors": "connectors/manifest.yaml",
            "docs": "docs/example.md",
            "fixtures": "fixtures/example.txt",
            "hooks": "hooks/example.sh",
            "rules": "rules/example.md",
            "skills": "skills/example/SKILL.md",
            "templates": "templates/example.md",
            "tests": "tests/test_example.py",
            "tools": "tools/example.py",
            "tools-dist": "tools-dist/hooks/example.sh",
            "tools-registry": "tools-registry/example.md",
            "workers": "workers/example.py",
        }
        # build/ はrender生成物（gitignore対象）でwriter定義の対象外
        top_dirs = {d.name for d in REPO_ROOT.iterdir()
                    if d.is_dir() and not d.name.startswith(".")
                    and d.name != "build"}
        # 未知のトップレベルが増えたら ownership 追加を強制する。
        # data 系は instance にだけあるため、公開側では代表表に
        # 余りが出ることを許容する（writer 定義自体は両方で検証）。
        instance_only = {"agents", "decisions", "index", "memory"}
        self.assertEqual(top_dirs - set(representatives), set())
        self.assertLessEqual(set(representatives) - top_dirs,
                             instance_only)
        for name, path in representatives.items():
            self.assertIsNotNone(writer_for_path(writers, path),
                                 f"{name}: {path}")


if __name__ == "__main__":
    unittest.main()
