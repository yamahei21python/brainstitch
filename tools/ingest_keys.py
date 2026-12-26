"""ingest 対象キーの単一正本（home が正本・夜間 ingest で repo へ取り込む）。

night_sync の home→repo ingest（memory / alignment / skills）と、
link_sync / client_repair の shrink guard、client_measure の home_ahead
判定、change_status の ACK 判定はすべてここを参照する（二重定義しない）。

対応:
  kind        sync key（modes.yaml の sync.<agent>）  home 相対固定パス
  memory      memory_index                            MEMORY.md
  alignment   alignment_summary                       dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md
  skills      skills_yaml                             config/skills.yaml

これらは日中 home が進むのが正常（ingest 対象）。hash 不一致は
「home_ahead」として扱い conformance を落とさない（ただし home が
生成物より著しく小さい・空/欠落なら drift に倒す歯止めがある）。
"""
from __future__ import annotations

INGEST_KIND_TO_SYNC_KEY = {
    "memory": "memory_index",
    "alignment": "alignment_summary",
    "skills": "skills_yaml",
}
INGEST_SYNC_KEYS = tuple(INGEST_KIND_TO_SYNC_KEY.values())
INGEST_HOME_KEY = {
    "memory_index": "MEMORY.md",
    "alignment_summary": "dreams/alignment/derived/ALIGNMENT_SYNTHESIS.md",
    "skills_yaml": "config/skills.yaml",
}
INGEST_HOME_KEYS = frozenset(INGEST_HOME_KEY.values())

# link_sync.content_sync / client_repair / postprocess と同じ shrink guard。
SHRINK_GUARD_RATIO = 0.5
SHRINK_GUARD_MIN_BYTES = 1024


def is_ingest_sync_key(key: str | None) -> bool:
    return key in INGEST_SYNC_KEYS


def is_ingest_home_key(key: str | None) -> bool:
    return key in INGEST_HOME_KEYS
