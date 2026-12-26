"""Phase 2: runtime adapter の read-only 比較（未配線）。

正本側の期待エントリ（例: hooks.yaml 由来）と、実行環境の観測エントリ
を key で突き合わせ、差だけを返す。書き換え・再起動は一切しない
（比較して報告するのみ。適用は別機能で人間承認後に行う）。
"""
from __future__ import annotations


def _index(entries: list[dict], key: str) -> dict[str, dict]:
    out = {}
    for item in entries or []:
        if not isinstance(item, dict):
            continue
        ident = item.get(key)
        if isinstance(ident, str) and ident:
            out[ident] = item
    return out


def compare_entries(expected: list[dict], actual: list[dict],
                    key: str = "name") -> dict:
    """期待と実測の差分（missing / changed / extra）。読み取り専用。"""
    exp = _index(expected, key)
    act = _index(actual, key)
    missing = sorted(exp.keys() - act.keys())
    extra = sorted(act.keys() - exp.keys())
    changed = []
    for name in sorted(exp.keys() & act.keys()):
        exp_item, act_item = exp[name], act[name]
        fields = {
            field: {"expected": exp_item.get(field), "actual": act_item.get(field)}
            for field in sorted(set(exp_item) | set(act_item))
            if field != key and exp_item.get(field) != act_item.get(field)
        }
        if fields:
            changed.append({"name": name, "fields": fields})
    return {"ok": not (missing or extra or changed),
            "missing": missing, "changed": changed, "extra": extra}
