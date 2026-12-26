"""Phase 2: runtime adapter の read-only 比較（未配線）。

正本側の期待エントリ（例: hooks.yaml 由来）と、実行環境の観測エントリ
を key で突き合わせ、差だけを返す。書き換え・再起動は一切しない
（比較して報告するのみ。適用は別機能で人間承認後に行う）。

- key 欠落・非文字列のエントリは黙って捨てず `invalid` に件数を出す。
- 重複 key は後勝ちで隠さず `duplicates` に出す（fail-closed）。
- 値比較は型も含めた厳密比較（True と 1 を同一視しない）。
"""
from __future__ import annotations


def _index(entries, key: str):
    out: dict[str, dict] = {}
    duplicates: set[str] = set()
    invalid = 0
    for item in entries or []:
        if not isinstance(item, dict):
            invalid += 1
            continue
        ident = item.get(key)
        if not isinstance(ident, str) or not ident:
            invalid += 1
            continue
        if ident in out:
            duplicates.add(ident)
        out[ident] = item
    return out, sorted(duplicates), invalid


def _same(a, b) -> bool:
    """型も含めた再帰的な厳密比較（dict/list 内の True vs 1 も差分）。"""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        if set(a) != set(b):
            return False
        return all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def compare_entries(expected: list[dict], actual: list[dict],
                    key: str = "name") -> dict:
    """期待と実測の差分（missing / changed / extra）。読み取り専用。"""
    exp, exp_dup, exp_invalid = _index(expected, key)
    act, act_dup, act_invalid = _index(actual, key)
    missing = sorted(exp.keys() - act.keys())
    extra = sorted(act.keys() - exp.keys())
    changed = []
    for name in sorted(exp.keys() & act.keys()):
        exp_item, act_item = exp[name], act[name]
        fields = {
            field: {"expected": exp_item.get(field), "actual": act_item.get(field)}
            for field in sorted(set(exp_item) | set(act_item))
            if field != key
            and not _same(exp_item.get(field), act_item.get(field))
        }
        if fields:
            changed.append({"key": name, "fields": fields})
    duplicates = sorted(set(exp_dup) | set(act_dup))
    invalid = {"expected": exp_invalid, "actual": act_invalid}
    ok = not (missing or extra or changed or duplicates
              or exp_invalid or act_invalid)
    return {"ok": ok, "missing": missing, "changed": changed,
            "extra": extra, "duplicates": duplicates, "invalid": invalid}
