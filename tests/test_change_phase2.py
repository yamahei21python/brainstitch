"""変更制御層 Phase 2 の拡張土台（feature flag / 未配線ユーティリティ）のテスト。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import change_features  # noqa: E402
import change_policy  # noqa: E402
from phase2 import create, runtime, sections, ttl  # noqa: E402


class FeatureFlagTest(unittest.TestCase):
    def test_default_all_off(self):
        self.assertEqual(change_features.enabled_features({}), frozenset())
        for name in change_features.FEATURES:
            self.assertFalse(change_features.enabled(name, {}))
        self.assertFalse(any(change_features.disabled_report({}).values()))

    def test_env_opt_in_and_unknown_ignored(self):
        env = {"MUSE_BRAIN_CHANGE_FEATURES": "ttl_rollback, nope, runtime_adapter"}
        self.assertTrue(change_features.enabled("ttl_rollback", env))
        self.assertTrue(change_features.enabled("runtime_adapter", env))
        self.assertFalse(change_features.enabled("section_digest", env))
        self.assertFalse(change_features.enabled("nope", env))


class CreateEntryTest(unittest.TestCase):
    PAYLOAD = {"scope": "all_agents", "source_kind": "explicit_user",
               "impact": "reversible_preference", "approval": "auto",
               "urgency": "normal"}

    def test_valid_request(self):
        meta = create.validate_create_request(self.PAYLOAD, ["USER.md"])
        self.assertEqual(meta["scope"], "all_agents")
        self.assertEqual(meta["paths"], ["USER.md"])

    def test_unknown_and_missing_rejected(self):
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request({**self.PAYLOAD, "extra": 1})
        payload = dict(self.PAYLOAD)
        payload.pop("urgency")
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(payload)

    def test_policy_still_enforced(self):
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(
                {**self.PAYLOAD, "source_kind": "agent_inference",
                 "impact": "permanent_rule"}, ["USER.md"])


class SectionDigestTest(unittest.TestCase):
    BASE = "intro\n\n## A\na1\n\n## B\nb1\n"

    def test_digest_ignores_fenced_headings(self):
        text = "# T\n\n```sh\n# not heading\n```\n\n## S\nx\n"
        keys = sections.section_digests(text)
        self.assertIn("T > S", keys)
        self.assertFalse(any("not heading" in k for k in keys))

    def test_three_way_no_conflict_when_only_one_side_changes(self):
        ours = self.BASE.replace("a1", "a2")
        self.assertEqual(sections.three_way_conflicts(self.BASE, ours, self.BASE), [])
        self.assertEqual(sections.changed_sections(self.BASE, ours), ["A"])

    def test_three_way_conflict_on_same_section(self):
        ours = self.BASE.replace("a1", "a2")
        theirs = self.BASE.replace("a1", "a3")
        self.assertEqual(
            sections.three_way_conflicts(self.BASE, ours, theirs), ["A"])

    def test_three_way_different_sections_mergeable(self):
        ours = self.BASE.replace("a1", "a2")
        theirs = self.BASE.replace("b1", "b2")
        self.assertEqual(
            sections.three_way_conflicts(self.BASE, ours, theirs), [])

    def test_delete_vs_modify_conflicts(self):
        ours = "intro\n\n## B\nb1\n"       # A を削除
        theirs = self.BASE.replace("a1", "a2")  # A を変更
        self.assertEqual(
            sections.three_way_conflicts(self.BASE, ours, theirs), ["A"])


class TtlTest(unittest.TestCase):
    CREATED = "2026-12-01T00:00:00Z"

    def test_duration_and_expiry(self):
        self.assertTrue(ttl.is_expired({"ttl": "12h"}, self.CREATED,
                                       "2026-12-01T12:00:00Z"))
        self.assertFalse(ttl.is_expired({"ttl": "12h"}, self.CREATED,
                                        "2026-12-01T11:59:59Z"))
        self.assertFalse(ttl.is_expired({}, self.CREATED, "2030-01-01T00:00:00Z"))

    def test_absolute_earlier_wins(self):
        meta = {"ttl": "7d", "expires_at": "2026-12-02T00:00:00Z"}
        self.assertTrue(ttl.is_expired(meta, self.CREATED,
                                       "2026-12-02T00:00:00Z"))

    def test_invalid_ttl_fails_closed(self):
        for bad in ("soon", "0h", "5w", 12):
            with self.assertRaises(ttl.TtlError):
                ttl.parse_duration(bad)
        with self.assertRaises(ttl.TtlError):
            ttl.resolve_expiry({"expires_at": "not-a-date"}, self.CREATED)


class RuntimeAdapterTest(unittest.TestCase):
    def test_compare_reports_drift_without_side_effects(self):
        expected = [{"name": "heal", "poll": "300"},
                    {"name": "sync", "poll": "60"}]
        actual = [{"name": "heal", "poll": "120"},
                  {"name": "orphan", "poll": "60"}]
        res = runtime.compare_entries(expected, actual)
        self.assertFalse(res["ok"])
        self.assertEqual(res["missing"], ["sync"])
        self.assertEqual(res["extra"], ["orphan"])
        self.assertEqual(res["changed"][0]["name"], "heal")
        self.assertEqual(res["changed"][0]["fields"]["poll"],
                         {"expected": "300", "actual": "120"})

    def test_equal_entries_ok(self):
        entries = [{"name": "heal", "poll": "300"}]
        self.assertTrue(runtime.compare_entries(entries, entries)["ok"])


if __name__ == "__main__":
    unittest.main()
