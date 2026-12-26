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
        report = change_features.feature_report({})
        self.assertEqual(set(report), set(change_features.FEATURES))
        self.assertFalse(any(report.values()))

    def test_feature_report_true_when_enabled(self):
        report = change_features.feature_report(
            {"MUSE_BRAIN_CHANGE_FEATURES": "ttl_rollback"})
        self.assertTrue(report["ttl_rollback"])
        self.assertFalse(report["create_entry"])

    def test_env_opt_in_and_unknown_ignored(self):
        env = {"MUSE_BRAIN_CHANGE_FEATURES": "ttl_rollback, nope, runtime_adapter"}
        self.assertTrue(change_features.enabled("ttl_rollback", env))
        self.assertTrue(change_features.enabled("runtime_adapter", env))
        self.assertFalse(change_features.enabled("section_digest", env))
        self.assertFalse(change_features.enabled("nope", env))

    def test_non_str_and_case_sensitivity(self):
        self.assertEqual(change_features.parse_features(None), frozenset())
        self.assertEqual(change_features.parse_features(123), frozenset())
        self.assertEqual(change_features.parse_features("TTL_ROLLBACK"),
                         frozenset())

    def test_os_environ_path(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(change_features.enabled_features(), frozenset())
        with mock.patch.dict(os.environ,
                             {"MUSE_BRAIN_CHANGE_FEATURES": "create_entry"},
                             clear=True):
            self.assertTrue(change_features.enabled("create_entry"))

    def test_flag_not_in_agent_env_auto_keys(self):
        # feature flag は agent.env 自動読込の対象にしない（環境変数のみ）
        import publish_guard
        self.assertNotIn("MUSE_BRAIN_CHANGE_FEATURES",
                         publish_guard.AUTO_ENV_KEYS)


class UnwiredContractTest(unittest.TestCase):
    """Phase 1 実行経路が Phase 2 モジュールを import しない契約。"""

    PHASE1_MODULES = ("publish_guard", "sync_daemon", "repo_sync", "brainctl",
                      "change_policy", "change_status")

    def test_phase1_modules_do_not_import_phase2(self):
        import ast
        for name in self.PHASE1_MODULES:
            source = (REPO_ROOT / "tools" / f"{name}.py").read_text(
                encoding="utf-8")
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn("phase2", alias.name,
                                         f"{name} imports phase2")
                        self.assertNotEqual(alias.name, "change_features",
                                            f"{name} imports change_features")
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    self.assertNotEqual(mod, "phase2", f"{name} imports phase2")
                    self.assertNotIn("phase2.", mod, f"{name} imports phase2")
                    self.assertNotEqual(mod, "change_features")


class CreateEntryTest(unittest.TestCase):
    PAYLOAD = {"scope": "all_agents", "source_kind": "explicit_user",
               "impact": "reversible_preference", "approval": "auto",
               "urgency": "normal"}

    def test_valid_request(self):
        meta = create.validate_create_request(self.PAYLOAD, ["USER.md"])
        self.assertEqual(meta["scope"], "all_agents")
        self.assertEqual(meta["paths"], ["USER.md"])

    def test_payload_paths_used_when_argument_absent(self):
        meta = create.validate_create_request(
            {**self.PAYLOAD, "paths": ["USER.md"]})
        self.assertEqual(meta["paths"], ["USER.md"])

    def test_unknown_and_missing_rejected(self):
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request({**self.PAYLOAD, "extra": 1})
        payload = dict(self.PAYLOAD)
        payload.pop("urgency")
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(payload)

    def test_non_dict_rejected(self):
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(["not", "a", "dict"])

    def test_paths_must_be_list_of_strings(self):
        # 文字列を渡しても1文字配列化せず拒否
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(
                {**self.PAYLOAD, "paths": "secret.env"})
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(self.PAYLOAD, "secret.env")
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(
                {**self.PAYLOAD, "paths": [""]})
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(
                {**self.PAYLOAD, "paths": [1]})

    def test_paths_disagreement_rejected(self):
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(
                {**self.PAYLOAD, "paths": ["USER.md"]}, ["OTHER.md"])

    def test_policy_still_enforced(self):
        with self.assertRaises(change_policy.PolicyError):
            create.validate_create_request(
                {**self.PAYLOAD, "source_kind": "agent_inference",
                 "impact": "permanent_rule"}, ["USER.md"])

    def test_note_and_ttl_passthrough(self):
        meta = create.validate_create_request(
            {**self.PAYLOAD, "note": "memo", "ttl": "12h",
             "expires_at": "2026-12-02T00:00:00Z"})
        self.assertEqual(meta["note"], "memo")
        self.assertEqual(meta["ttl"], "12h")
        self.assertEqual(meta["expires_at"], "2026-12-02T00:00:00Z")

    def test_invalid_note_ttl_expires_rejected(self):
        for extra in ({"ttl": ""}, {"ttl": "soon"}, {"ttl": 12},
                      {"ttl": "0h"}, {"ttl": "999999999999d"},
                      {"ttl": None}, {"expires_at": ""},
                      {"expires_at": "bad-date"}, {"expires_at": None},
                      {"note": 5}, {"note": "x" * 1001}):
            # 例外型は PolicyError 単体（publish 側の捕捉契約）
            with self.assertRaises(change_policy.PolicyError):
                create.validate_create_request({**self.PAYLOAD, **extra})


class SectionDigestTest(unittest.TestCase):
    BASE_H1 = "# Doc\n\nintro\n\n## A\na1\n\n## B\nb1\n"
    BASE_NO_H1 = "intro\n\n## A\na1\n\n## B\nb1\n"

    def test_keys_without_h1(self):
        keys = sections.section_digests(self.BASE_NO_H1)
        self.assertIn("A", keys)
        self.assertIn("B", keys)
        self.assertFalse(any("> B" in k for k in keys))

    def test_keys_with_h1(self):
        keys = sections.section_digests(self.BASE_H1)
        self.assertIn("Doc > A", keys)
        self.assertIn("Doc > B", keys)

    def test_digest_ignores_fenced_headings(self):
        text = "# T\n\n```sh\n# not heading\n```\n\n## S\nx\n"
        keys = sections.section_digests(text)
        self.assertIn("T > S", keys)
        self.assertFalse(any("not heading" in k for k in keys))

    def test_fence_mixing(self):
        # ~~~ 内の ``` で fence を閉じない
        text = "# T\n\n## A\n~~~\n## B\n```\n## C\n~~~\n\n## D\nd\n"
        keys = sections.section_digests(text)
        self.assertNotIn("T > B", keys)
        self.assertNotIn("T > C", keys)
        self.assertIn("T > D", keys)

    def test_closing_hash_needs_space(self):
        keys = sections.section_digests("# C#\nbody\n")
        self.assertIn("C#", keys)

    def test_indented_heading(self):
        keys = sections.section_digests("# T\n\n   ## A\nx\n")
        self.assertIn("T > A", keys)

    def test_duplicate_parent_children_distinct(self):
        text = "# T\n\n## A\n\n### Y\ny1\n\n## A\n\n### Y\ny2\n"
        keys = sections.section_digests(text)
        self.assertIn("T > A > Y", keys)
        self.assertIn("T > A [#2] > Y", keys)

    def test_duplicate_heading_keys_unique(self):
        text = "# T\n\n## A\nx1\n\n## A\nx2\n"
        keys = sections.section_digests(text)
        self.assertIn("T > A", keys)
        self.assertIn("T > A [#2]", keys)
        # 別の同名セクション同士は非競合、同じセクションは競合
        ours = text.replace("x2", "x3")
        theirs = text.replace("x1", "x9")
        self.assertEqual(
            sections.three_way_conflicts(text, ours, theirs), [])
        theirs_same = text.replace("x2", "x4")
        self.assertEqual(
            sections.three_way_conflicts(text, ours, theirs_same),
            ["T > A [#2]"])

    def test_three_way_no_conflict_when_only_one_side_changes(self):
        ours = self.BASE_NO_H1.replace("a1", "a2")
        self.assertEqual(sections.three_way_conflicts(
            self.BASE_NO_H1, ours, self.BASE_NO_H1), [])
        self.assertEqual(sections.changed_sections(self.BASE_NO_H1, ours),
                         ["A"])

    def test_three_way_conflict_on_same_section(self):
        ours = self.BASE_NO_H1.replace("a1", "a2")
        theirs = self.BASE_NO_H1.replace("a1", "a3")
        self.assertEqual(
            sections.three_way_conflicts(self.BASE_NO_H1, ours, theirs),
            ["A"])

    def test_three_way_different_sections_mergeable(self):
        ours = self.BASE_NO_H1.replace("a1", "a2")
        theirs = self.BASE_NO_H1.replace("b1", "b2")
        self.assertEqual(
            sections.three_way_conflicts(self.BASE_NO_H1, ours, theirs), [])

    def test_delete_vs_modify_conflicts(self):
        ours = "intro\n\n## B\nb1\n"       # A を削除
        theirs = self.BASE_NO_H1.replace("a1", "a2")  # A を変更
        self.assertEqual(
            sections.three_way_conflicts(self.BASE_NO_H1, ours, theirs),
            ["A"])


class TtlTest(unittest.TestCase):
    CREATED = "2026-12-01T00:00:00Z"

    def test_duration_and_expiry(self):
        self.assertTrue(ttl.is_expired({"ttl": "12h"}, self.CREATED,
                                       "2026-12-01T12:00:00Z"))
        self.assertFalse(ttl.is_expired({"ttl": "12h"}, self.CREATED,
                                        "2026-12-01T11:59:59Z"))
        self.assertFalse(ttl.is_expired({}, self.CREATED,
                                        "2030-01-01T00:00:00Z"))

    def test_absolute_earlier_wins(self):
        meta = {"ttl": "7d", "expires_at": "2026-12-02T00:00:00Z"}
        self.assertTrue(ttl.is_expired(meta, self.CREATED,
                                       "2026-12-02T00:00:00Z"))

    def test_expires_only_without_created_at(self):
        meta = {"expires_at": "2026-12-02T00:00:00Z"}
        self.assertTrue(ttl.is_expired(meta, "", "2026-12-03T00:00:00Z"))
        self.assertFalse(ttl.is_expired(meta, "", "2026-12-01T00:00:00Z"))

    def test_invalid_ttl_fails_closed(self):
        for bad in ("soon", "0h", "5w", 12, "", "999999999999d"):
            with self.assertRaises(ttl.TtlError):
                ttl.parse_duration(bad)
        with self.assertRaises(ttl.TtlError):
            ttl.resolve_expiry({"expires_at": "not-a-date"}, self.CREATED)

    def test_ttl_requires_created_at(self):
        for created in ("", None, 123):
            with self.assertRaises(ttl.TtlError):
                ttl.resolve_expiry({"ttl": "12h"}, created)

    def test_present_but_empty_meta_fails_closed(self):
        for meta in ({"ttl": ""}, {"ttl": 0}, {"ttl": True},
                     {"ttl": None}, {"expires_at": ""}, {"expires_at": 123},
                     {"expires_at": None}):
            with self.assertRaises(ttl.TtlError):
                ttl.resolve_expiry(meta, self.CREATED)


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
        self.assertEqual(res["changed"][0]["key"], "heal")
        self.assertEqual(res["changed"][0]["fields"]["poll"],
                         {"expected": "300", "actual": "120"})

    def test_equal_entries_ok(self):
        entries = [{"name": "heal", "poll": "300"}]
        self.assertTrue(runtime.compare_entries(entries, entries)["ok"])

    def test_duplicates_and_invalid_reported(self):
        expected = [{"name": "a", "v": 1}, {"name": "a", "v": 2},
                    {"v": 3}, "bad"]
        res = runtime.compare_entries(expected, [])
        self.assertFalse(res["ok"])
        self.assertEqual(res["duplicates"], ["a"])
        self.assertEqual(res["invalid"], {"expected": 2, "actual": 0})

    def test_custom_key_and_strict_types(self):
        expected = [{"id": "x", "flag": True, "n": 1}]
        actual = [{"id": "x", "flag": 1, "n": "1"}]
        res = runtime.compare_entries(expected, actual, key="id")
        self.assertFalse(res["ok"])
        self.assertEqual(res["changed"][0]["key"], "x")
        self.assertEqual(set(res["changed"][0]["fields"]), {"flag", "n"})

    def test_nested_strict_types(self):
        expected = [{"name": "a", "env": {"X": True}, "l": [1]}]
        actual = [{"name": "a", "env": {"X": 1}, "l": [True]}]
        res = runtime.compare_entries(expected, actual)
        self.assertFalse(res["ok"])
        self.assertEqual(res["changed"][0]["key"], "a")
        self.assertEqual(set(res["changed"][0]["fields"]), {"env", "l"})


if __name__ == "__main__":
    unittest.main()
