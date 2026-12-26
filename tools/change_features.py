"""Phase 2 機能フラグ（既定すべて off）。

変更制御層の Phase 1（ロールアウト中）の挙動を変えずに、Phase 2 の
追加機能を小さく足せるようにするためのゲート。有効化は環境変数
MUSE_BRAIN_CHANGE_FEATURES のカンマ区切りでのみ行う（設定ファイルや
trailer からは有効化しない）。未知の名前は無視する（typo で別機能を
有効化しない）。
"""
from __future__ import annotations

import os

FEATURES = (
    "create_entry",      # brainctl change create の入口強制
    "section_digest",    # section digest 競合検出
    "ttl_rollback",      # TTL / 自動 rollback
    "runtime_adapter",   # cron/hook の read-only 比較
)

_ENV_KEY = "MUSE_BRAIN_CHANGE_FEATURES"


def parse_features(raw) -> frozenset[str]:
    """カンマ区切りの機能名を正規化。未知の値・非文字列は無視する。

    名前は小文字・完全一致のみ（大文字や空白違いは無効）。
    """
    if not isinstance(raw, str) or not raw:
        return frozenset()
    wanted = {part.strip() for part in raw.split(",") if part.strip()}
    return frozenset(name for name in wanted if name in FEATURES)


def enabled_features(env: dict | None = None) -> frozenset[str]:
    env = os.environ if env is None else env
    return parse_features(env.get(_ENV_KEY))


def enabled(name: str, env: dict | None = None) -> bool:
    """機能が有効か。未知の機能名は常に False（fail-closed）。"""
    if name not in FEATURES:
        return False
    return name in enabled_features(env)


def feature_report(env: dict | None = None) -> dict[str, bool]:
    """全機能の有効/無効（True=有効）を返す（状態表示・テスト用）。"""
    active = enabled_features(env)
    return {name: name in active for name in FEATURES}
