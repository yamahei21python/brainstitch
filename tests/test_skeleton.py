"""check_skeleton.py（#52）のテスト。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import check_skeleton  # noqa: E402


def _make_agent(root: Path, name: str = "TestAgent") -> Path:
    agent = root / "agents" / name
    for rel in check_skeleton.REQUIRED_FILES:
        p = agent / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n", encoding="utf-8")
    for rel in check_skeleton.REQUIRED_DIRS:
        (agent / rel).mkdir(parents=True, exist_ok=True)
    return agent


class TestSkeleton(unittest.TestCase):
    def test_complete_agent_has_no_missing(self):
        with tempfile.TemporaryDirectory() as td:
            agent = _make_agent(Path(td))
            self.assertEqual(check_skeleton.check_agent(agent), [])

    def test_missing_listed_exactly(self):
        with tempfile.TemporaryDirectory() as td:
            agent = _make_agent(Path(td))
            (agent / "AGENTS.overlay.md").unlink()
            (agent / "config" / "skills.yaml").unlink()
            import shutil
            shutil.rmtree(agent / "memory" / "archive")
            self.assertEqual(
                check_skeleton.check_agent(agent),
                ["AGENTS.overlay.md", "config/skills.yaml",
                 "memory/archive/"])

    def test_check_is_read_only(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _make_agent(root)
            before = sorted(str(p.relative_to(root))
                            for p in root.rglob("*"))
            check_skeleton.check_repo(root)
            after = sorted(str(p.relative_to(root))
                           for p in root.rglob("*"))
            self.assertEqual(before, after)

    def test_real_template_satisfies_skeleton(self):
        self.assertEqual(check_skeleton.check_template(REPO_ROOT), [])

    def test_real_repo_has_no_instance_agents(self):
        # public リポジトリはコード・テンプレートのみ。instance の agents/ は
        # 各自の private 側に置く。サンプル instance は骨格を満たす。
        self.assertEqual(check_skeleton.check_repo(REPO_ROOT), {})
        sample_agent = (REPO_ROOT / "fixtures" / "sample-instance"
                        / "agents" / "example-agent")
        self.assertEqual(check_skeleton.check_agent(sample_agent), [])


if __name__ == "__main__":
    unittest.main()
