"""secret 構造化走査（DESIGN §5.7）。

- token プレフィックス等: 全追跡テキスト（build/ 除く）
- 高エントロピー: 型付き YAML の ID/hash フィールドを除外し free-text のみ
- email/電話/カード/長数字ID: PII フィールドのみ（CONNECTOR.md・skills・docs は例外）

instance 固有の許可値はコードに書かず、instance 側 config で持つ
（config/ は実データ正本であり、コード取り込みで上書きされない）:
- config/allowed-emails.txt: PII 検査で許可するメール（1行1件、# はコメント）
- config/scan-known-false-positives.txt: 目視確認済みの誤検知
  （エラー文字列そのまま、1行1件、# はコメント）
環境変数 BRAINSTITCH_ALLOWED_EMAILS（カンマ区切り）でも許可メールを足せる。
"""
from __future__ import annotations

import math
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brain_common import load_yaml, parse_frontmatter  # noqa: E402

TOKEN_PATTERNS = [
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}")),
    ("github_token", re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key", re.compile(r"BEGIN [A-Z ]*PRIVATE KEY")),
    ("bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}")),
    ("password_assign", re.compile(
        r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*"
        r"['\"]?(?!\s*$|\[REDACTED|<redacted>|null\b|none\b|true\b|false\b|\{\{|\$\{)"
        r"[^\s'\"]{8,}")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
]

# 型付き YAML で構造的に除外する ID/hash フィールド（DESIGN §5.7）
ID_FIELDS = {"id", "source_id", "origin_key", "excerpt_sha256", "supersedes",
             "facts", "subject_refs", "approval_ref", "superseded_by", "entity_id",
             "fact_id", "base_hash", "sha256", "last_sha"}

PII_EXCEPTION_PREFIXES = ("connectors/", "skills/", "docs/")
TEXT_SUFFIXES = {".md", ".yaml", ".yml", ".json", ".jsonl", ".py", ".txt", ".sh", ""}


def _entropy(s: str) -> float:
    if not s:
        return 0.0
    counts = {}
    for ch in s:
        counts[ch] = counts.get(ch, 0) + 1
    return -sum((c / len(s)) * math.log2(c / len(s)) for c in counts.values())


_HIGH_ENTROPY_CANDIDATE = re.compile(r"[A-Za-z0-9+/=_-]{32,}")


def find_high_entropy(text: str) -> list[str]:
    hits = []
    for m in _HIGH_ENTROPY_CANDIDATE.finditer(text):
        s = m.group(0)
        if re.fullmatch(r"[0-9a-f]{32,64}", s):  # hash/legacy id は対象外
            continue
        if _entropy(s) >= 4.5 and any(c.isdigit() for c in s) and \
                any(c.isupper() for c in s) and any(c.islower() for c in s):
            hits.append(s[:12] + "…")
    return hits


def free_text_values(obj, key: str | None = None):
    """型付き構造から ID/hash フィールドを除いた文字列値を列挙する。"""
    if key in ID_FIELDS:
        return
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from free_text_values(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from free_text_values(v, key)


def load_redact_rules(repo: Path):
    path = repo / "tools" / "redact_rules.yaml"
    if not path.is_file():
        return []
    data = load_yaml(path) or {}
    return [(r["type"], re.compile(r["pattern"])) for r in data.get("rules") or []]


def redact(text: str, rules, allowed: list[str] | None = None) -> str:
    """PII パターンを伏せる。allowed（許可メール・@domain）は保持する。

    scan_repo の PII 検査は許可メールを除外するのに ingest redact が
    伏せると、home と生成物が毎回食い違い core 差分が消えない。
    """
    protected: list[str] = []

    def _protect(m: re.Match) -> str:
        protected.append(m.group(0))
        return f"\x00{len(protected) - 1}\x00"

    for a in allowed or []:
        pat = (r"[A-Za-z0-9._%+-]+" + re.escape(a)) if a.startswith("@") \
            else re.escape(a)
        text = re.sub(pat, _protect, text)
    for typ, pat in rules:
        text = pat.sub(f"[REDACTED:{typ}]", text)
    for i, value in enumerate(protected):
        text = text.replace(f"\x00{i}\x00", value)
    return text


# Phase 1 取込時に目視確認済みの誤検知（env変数名・redactionテストfixture・URLパス）。
# 実値ではないことを確認したものだけを正確なメッセージ単位で除外する。
KNOWN_FALSE_POSITIVES = {
    "high-entropy string in skills/imozuru/scripts/dashboard.py: com/forms/d/…",
    "secret[password_assign] in skills/muse-xkit/scripts/xkit.py",
    "secret[password_assign] in skills/muse-xkit/tests/test_keenable_leg.py",
    "secret[password_assign] in skills/muse-xkit/tests/test_read_output.py",
    # 2026-12-20 tools-dist取込時確認: last30days配布物の変数代入・env名・
    # アルファベット定数・URLパス。実値でないことを目視確認済み。
    # 公開ツリーに tools-dist/last30days は無い（正本は skills/last30days）。
    # instance側に旧複製が残る間の誤検知防止として当面残す。
    "high-entropy string in tools-dist/last30days/references/comparison.md: LAST30DAYS_M…",
    "secret[password_assign] in tools-dist/last30days/scripts/evaluate_search_quality.py",
    "secret[password_assign] in tools-dist/last30days/scripts/last30days.py",
    "secret[password_assign] in tools-dist/last30days/scripts/lib/auth_safety.py",
    "secret[password_assign] in tools-dist/last30days/scripts/lib/company_resolve.py",
    "secret[password_assign] in tools-dist/last30days/scripts/lib/grok_audit.py",
    "secret[password_assign] in tools-dist/last30days/scripts/lib/html_publish.py",
    "secret[password_assign] in tools-dist/last30days/scripts/lib/parallel_mcp.py",
    "secret[password_assign] in tools-dist/last30days/scripts/lib/perplexity.py",
    "high-entropy string in tools-dist/last30days/scripts/lib/prescriptions.py: com/mvanhorn…",
    "secret[password_assign] in tools-dist/last30days/scripts/lib/setup_wizard.py",
    "high-entropy string in tools-dist/last30days/scripts/lib/shortform_oss.py: ABCDEFGHIJKL…",
    "secret[password_assign] in tools-dist/last30days/scripts/test_device_auth.py",
    # 2026-12-20 skills/last30days確認: 上記旧tools-dist版13ファイルと
    # バイト同一（cmp確認）。実値でないことを目視確認済み。
    "high-entropy string in skills/last30days/references/comparison.md: LAST30DAYS_M…",
    "secret[password_assign] in skills/last30days/scripts/evaluate_search_quality.py",
    "secret[password_assign] in skills/last30days/scripts/last30days.py",
    "secret[password_assign] in skills/last30days/scripts/lib/auth_safety.py",
    "secret[password_assign] in skills/last30days/scripts/lib/company_resolve.py",
    "secret[password_assign] in skills/last30days/scripts/lib/grok_audit.py",
    "secret[password_assign] in skills/last30days/scripts/lib/html_publish.py",
    "secret[password_assign] in skills/last30days/scripts/lib/parallel_mcp.py",
    "secret[password_assign] in skills/last30days/scripts/lib/perplexity.py",
    "high-entropy string in skills/last30days/scripts/lib/prescriptions.py: com/mvanhorn…",
    "secret[password_assign] in skills/last30days/scripts/lib/setup_wizard.py",
    "high-entropy string in skills/last30days/scripts/lib/shortform_oss.py: ABCDEFGHIJKL…",
    "secret[password_assign] in skills/last30days/scripts/test_device_auth.py",
    # 2026-12-20 connectors helper取込時確認: dict/応答からの変数抽出で
    # 実値でないことを目視確認済み。
    "secret[password_assign] in tools-dist/connectors/custom.gemini/bin/opencode_gemini.py",
    "secret[password_assign] in tools-dist/connectors/custom.huggingface/bin/hf_api.py",
    "secret[password_assign] in tools-dist/connectors/custom.plamo/bin/opencode_plamo.py",
    "secret[password_assign] in tools-dist/connectors/custom.zro/bin/opencode_zro.py",
    # 2026-12-20 hooks配布時確認: 環境変数名の誤検知。
    "high-entropy string in tools-dist/hooks/muse-brain-curator.sh: MUSE_BRAIN_R…",
    "high-entropy string in tools-dist/hooks/muse-brain-night-sync.sh: MUSE_BRAIN_R…",
    "high-entropy string in tools-dist/hooks/muse-brain-issue-watch.sh: MUSE_BRAIN_R…",
}


def _is_pii_target(rel: str) -> bool:
    if rel.startswith(PII_EXCEPTION_PREFIXES):
        return False
    return (rel.startswith("memory/facts/") or "/inbox/" in rel
            or rel.startswith("memory/entities/") or rel.startswith("memory/topics/")
            or "/memory/archive/" in rel)


def _instance_lines(repo: Path, name: str) -> list[str]:
    """instance 側 config の行リスト（コメント・空行除く）。無ければ空。"""
    path = repo / "config" / name
    if not path.is_file():
        return []
    return [line.strip() for line in
            path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")]


def allowed_emails(repo: Path) -> list[str]:
    """許可メール: instance config + 環境変数。"""
    emails = _instance_lines(repo, "allowed-emails.txt")
    emails += [a.strip() for a in
               os.environ.get("BRAINSTITCH_ALLOWED_EMAILS", "").split(",")
               if a.strip()]
    return emails


def scan_repo(repo: Path) -> list[str]:
    """repo 全体を走査し、違反メッセージ一覧を返す（秘密の値自体は含めない）。"""
    errors: list[str] = []
    rules = load_redact_rules(repo)
    allowed_email_res = [re.escape(a) for a in allowed_emails(repo)]
    # ドメイン単位の許可（@domain 形式の行）はそのドメイン全体を許可する
    domain_res = [r"[A-Za-z0-9._%+-]+" + re.escape(a)
                  for a in allowed_emails(repo) if a.startswith("@")]
    for path in sorted(repo.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(repo).as_posix()
        if rel.startswith(("build/", ".git/")) or path.suffix not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for name, pat in TOKEN_PATTERNS:
            if pat.search(text):
                errors.append(f"secret[{name}] in {rel}")
        # 高エントロピー: 型付き YAML/frontmatter は free-text のみ、それ以外は本文
        meta, body = parse_frontmatter(text)
        if meta is not None:
            targets = list(free_text_values(meta)) + [body]
        elif path.suffix in (".yaml", ".yml", ".json"):
            try:
                import json
                data = json.loads(text) if path.suffix == ".json" else load_yaml(path)
                targets = list(free_text_values(data))
            except Exception:
                targets = [text]
        else:
            targets = [text]
        for t in targets:
            for hit in find_high_entropy(t):
                errors.append(f"high-entropy string in {rel}: {hit}")
        if _is_pii_target(rel):
            # excerpt / summary / 本文相当のみを対象にする近似: frontmatter の
            # excerpt・summary と本文を見る（ID フィールドは見ない）
            pii_texts = [body]
            if meta:
                for k in ("excerpt", "summary", "claim"):
                    if isinstance(meta.get(k), str):
                        pii_texts.append(meta[k])
                for ev in meta.get("evidence") or []:
                    if isinstance(ev, dict) and isinstance(ev.get("excerpt"), str):
                        pii_texts.append(ev["excerpt"])
            for typ, pat in rules:
                texts = pii_texts
                if typ == "email":
                    # 許可メールは instance config / 環境変数で指定する
                    # （実アドレスをコードに書かない）
                    allowed = domain_res + allowed_email_res
                    if allowed:
                        texts = [re.sub("|".join(allowed), "", t) for t in texts]
                if typ == "card":
                    # 連番ID等の誤検知を除く: Luhn 合格のみカードとみなす
                    def _luhn(digits: str) -> bool:
                        total, alt = 0, False
                        for ch in reversed(digits):
                            d = int(ch)
                            if alt:
                                d = d * 2 - 9 if d * 2 > 9 else d * 2
                            total += d
                            alt = not alt
                        return total % 10 == 0
                    hit = any(_luhn(re.sub(r"\D", "", m.group(0)))
                              for t in texts for m in pat.finditer(t))
                else:
                    hit = any(pat.search(t) for t in texts)
                if hit:
                    errors.append(f"pii[{typ}] in {rel} (redact 必須)")
    known = KNOWN_FALSE_POSITIVES | set(
        _instance_lines(repo, "scan-known-false-positives.txt"))
    return [e for e in errors if e not in known]


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="secret 構造化走査")
    ap.add_argument("--repo", default=".")
    args = ap.parse_args(argv)
    errors = scan_repo(Path(args.repo))
    for e in errors:
        print(f"ERROR {e}")
    print(f"scan_secrets: {len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
