"""変更制御層 Phase 2 の拡張ユーティリティ（未配線・既定 off）。

Phase 1 の実行経路（publish_guard / sync_daemon / brainctl）からは
まだ呼ばれない。各モジュールは独立した純関数中心で、後から
feature flag（tools/change_features.py）経由で少しずつ配線する。
"""
