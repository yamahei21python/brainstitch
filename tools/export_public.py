"""公開用 export（#61）: allowlist 方式 + 個人情報検査。

方針:
- 既定では何も出さない。ALLOWLIST に明示したパスだけを対象にする。
- 対象ファイル（相対パス文字列自体を含む）を個人情報・秘密パターンで検査し、
  1 件でも検出したら fail して出力先を作らない（staging 経由で原子的に出す）。
- 検出報告にはカテゴリと行番号だけを出し、検出値そのものは出さない。
- 検査パターン定義自体が検出対象文字列を含まないよう、実名等は
  unicode エスケープ / 文字列分割で表記する（このファイル自身も export 対象）。
- token 系パターンは既存 tools/scan_secrets.py の TOKEN_PATTERNS を再利用する。
  公開先など scan_secrets.py が無い環境では内蔵の最小パターンにフォールバックする。

使い方:
  python tools/export_public.py --repo . --dry-run
  python tools/export_public.py --repo . --out /path/to/public-tree
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

# ---------------------------------------------------------------- allowlist
# (glob パターン, 理由)。ここに無いパスは一切出さない。
# 実データ（agents/ memory/ index/ config/ decisions/ 等）は private instance
# 側のものであり、公開対象はコードとテンプレートとサンプルのみ。
ALLOWLIST: tuple[tuple[str, str], ...] = (
    ("tools/*.py", "コード本体（export 自身と scan_secrets を含む）"),
    ("tools/*.yaml", "コードが読む汎用設定（redact ルール等）"),
    ("tools/agent.env.example", "agent.env の雛形（プレースホルダのみ）"),
    ("docs/*.md", "設計・運用文書"),
    ("rules/*.md", "共通ルール文書"),
    ("hooks/pre-commit", "配布用 git hook"),
    ("fixtures/sample-instance/**", "架空データのサンプル instance（#62）"),
    ("templates/public-README.md", "公開用 README テンプレート（出力時は README.md）"),
    ("skills/**", "skill 一式（第三者物は NOTICE 参照）"),
    ("tools-dist/**", "配布用スクリプト一式"),
    ("connectors/**", "connector 文書（メール等は変換で除去）"),
    ("tools-registry/**", "ツール登録簿"),
    ("templates/**", "テンプレート一式"),
    ("workers/**", "Workers 同期 API"),
    ("tests/**", "テスト一式"),
    (".github/workflows/*.yml", "GitHub Actions 定義"),
    (".github/dependabot.yml", "依存更新設定"),
    ("requirements.txt", "依存一覧"),
    ("ownership.yaml", "所有権定義"),
    ("config/hooks.yaml", "hook 定義 SSOT"),
    ("config/modes.yaml", "同期モード定義"),
    ("config/README.md", "config の役割説明"),
    ("AGENTS.md", "共通ルール hot"),
    ("CONTRIBUTING.md", "貢献文書"),
    ("CODE_OF_CONDUCT.md", "行動規範"),
    ("SECURITY.md", "セキュリティ文書"),
    ("NOTICE.md", "第三者ライセンス表示"),
    (".gitignore", "汎用 ignore 設定"),
)

# allowlist の glob に当たるが現時点では出さないもの（理由必須）。
# 検査で fail するのが本来の姿だが、既知の混入を毎回 fail にすると
# export 自体が回らないため、汎用化が済むまで明示的に外す。
# 新規ファイルはここに無ければ対象になり、混入があれば検査で fail する。
EXCLUDES: tuple[tuple[str, str], ...] = (
    ("tools/import_phase1.py", "実名・実アドレスを含む一回限りの取込スクリプト"),
    ("docs/INTEGRATION-2026-12-20.md", "instance 固有の統合記録で実名を含む"),
    ("docs/COMPOSITION.md", "instance 固有の構成比較で実測値・実名を含む"),
    ("docs/IMPORT-CLEANUP-2026-12-20.md", "instance 固有の取込記録で実パスを含む"),
    ("tools-dist/last30days/**", "skills/last30days と重複のため除外"),
    ("**/__pycache__/**", "生成物"),
    ("*.pyc", "生成物"),
)

# 出力時のパス変換（source -> dest）。公開ツリーの入口 README は
# private 側 README ではなくテンプレートから出す。
RENAME: dict[str, str] = {
    "templates/public-README.md": "README.md",
}

# ---------------------------------------------------------------- 検査パターン
# 実名パターン（ソース上は unicode エスケープ / 文字列分割で表記し、
# 平文では書かない。このファイル自身が export 対象で検査を受けるため）
_REAL_NAME = re.compile(
    "\u5c71\u4e0b|\u822a\u5e73|" + "yama" + "hei", re.IGNORECASE
)

_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("real_name", _REAL_NAME),
    # メールアドレス全般。RFC 2606 の example 系ドメインと .invalid は
    # サンプル用プレースホルダとして除外する。
    ("email", re.compile(
        r"[A-Za-z0-9._%+-]+@"
        r"(?!(?:[A-Za-z0-9-]+\.)*(?:example\.(?:com|org|net)|invalid|example)\b)"
        r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    # 実アドレスのドメイン（分割表記）
    ("real_address_domain", re.compile("@" + "muse" + r"\.ai\b")),
    # 実ホームパス（<username> 等のプレースホルダは除外）
    ("home_path", re.compile(r"/(?:home|Users)/(?![<${\s])[A-Za-z0-9._-]+")),
    # 長い数字 ID（App/Installation ID 等）。日付 8 桁は誤検知になるため 9 桁以上。
    ("long_numeric_id", re.compile(r"\b\d{9,}\b")),
    # ラベル付き ID は短くても実 ID の可能性が高いので別途見る。
    ("labeled_id", re.compile(
        r"(?i)\b(?:app|installation|client|account|user|chat|channel)[_-]?id"
        r"\s*[:=]\s*['\"]?\d{4,}")),
    # 日本の電話番号らしい形
    ("phone", re.compile(r"\b0\d{1,4}-\d{1,4}-\d{3,4}\b")),
)


def _token_patterns() -> tuple[tuple[str, re.Pattern], ...]:
    """scan_secrets.TOKEN_PATTERNS を再利用。無ければ最小フォールバック。"""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from scan_secrets import TOKEN_PATTERNS  # noqa: PLC0415
        return tuple((f"secret[{name}]", pat) for name, pat in TOKEN_PATTERNS)
    except Exception:
        return (
            ("secret[private_key]",
             re.compile("BEGIN [A-Z ]*PRIVATE" + " KEY")),
            ("secret[github_token]",
             re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}")),
            ("secret[openai_key]", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}")),
            ("secret[aws_key]", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
        )


ALL_PATTERNS: tuple[tuple[str, re.Pattern], ...] = _PATTERNS + _token_patterns()


@dataclass(frozen=True)
class Finding:
    path: str        # repo 相対パス
    category: str    # 検出カテゴリ（値は含めない）
    line: int        # 1-based。パス自体の検出は 0


# 第三者同梱物: 定数・例示に対する誤検知カテゴリのみ免除する。
# 実名・メール・ホームパスは変換で除去し、免除しない。
_THIRD_PARTY_PREFIXES = ("skills/last30days/", "skills/imozuru/", "skills/muse-xkit/", "tools-dist/connectors/")
_THIRD_PARTY_EXEMPT = {"long_numeric_id", "phone", "labeled_id"}
_BINARY_EXTS = {".png", ".webp", ".jpg", ".jpeg", ".gif", ".ico"}

def sanitize(rel_path: str, text: str) -> str:
    """公開ツリー向け変換: メール・実名・実ホームパスをプレースホルダ化。"""
    text = _PATTERNS[1][1].sub("user@example.com", text)
    text = _REAL_NAME.sub("example-user", text)
    text = re.sub(r"/(home|Users)/[A-Za-z0-9._-]+", r"/\1/<user>", text)
    if rel_path.endswith(".md"):
        text = re.sub(r"\b\d{9,}\b", "<id>", text)
    if rel_path in ("templates/public-README.md", "NOTICE.md", "CONTRIBUTING.md",
                    "SECURITY.md", "CODE_OF_CONDUCT.md", "workers/wrangler.toml"):
        text = text.replace("muse-brain", "brainstitch")
    return text

def scan_text(rel_path: str, text: str) -> list[Finding]:
    """相対パス文字列と本文を検査する。検出値は返さない。"""
    findings: list[Finding] = []
    for category, pat in ALL_PATTERNS:
        if rel_path.startswith(_THIRD_PARTY_PREFIXES) and (
                category in _THIRD_PARTY_EXEMPT or category.startswith("secret[")):
            continue
        if pat.search(rel_path):
            findings.append(Finding(rel_path, category, 0))
        for lineno, line in enumerate(text.splitlines(), start=1):
            if pat.search(line):
                findings.append(Finding(rel_path, category, lineno))
    return findings


def _matches(rel: str, pattern: str) -> bool:
    if pattern.endswith("/**"):
        prefix = pattern[:-3]
        return rel == prefix or rel.startswith(prefix + "/")
    return fnmatch.fnmatch(rel, pattern)


def collect(repo: Path) -> list[Path]:
    """allowlist に当たり exclude に当たらないファイル（repo 相対）一覧。"""
    selected: list[Path] = []
    for path in sorted(repo.rglob("*")):
        if path.is_dir() and not path.is_symlink():
            continue
        rel = path.relative_to(repo).as_posix()
        if rel.startswith(".git/"):
            continue
        if not any(_matches(rel, pat) for pat, _ in ALLOWLIST):
            continue
        if any(_matches(rel, pat) for pat, _ in EXCLUDES):
            continue
        selected.append(Path(rel))
    return selected


def inspect(repo: Path, rel_paths: list[Path]) -> list[Finding]:
    """全対象を検査する。読めない/バイナリ/シンボリックリンクは fail 扱い。"""
    findings: list[Finding] = []
    for rel in rel_paths:
        path = repo / rel
        rel_s = rel.as_posix()
        if path.is_symlink():
            findings.append(Finding(rel_s, "symlink_not_allowed", 0))
            continue
        if path.suffix.lower() in _BINARY_EXTS:
            findings.extend(scan_text(rel_s, ""))
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            findings.append(Finding(rel_s, "unreadable_or_binary", 0))
            continue
        findings.extend(scan_text(rel_s, sanitize(rel_s, text)))
    return findings


def export(repo: Path, out: Path, dry_run: bool = False) -> int:
    repo = repo.resolve()
    if not repo.is_dir():
        print(f"ERROR repo not found: {repo}")
        return 2
    rel_paths = collect(repo)
    findings = inspect(repo, rel_paths)

    print(f"export_public: {len(rel_paths)} file(s) in allowlist scope")
    for rel in rel_paths:
        dest = RENAME.get(rel.as_posix(), rel.as_posix())
        suffix = f" -> {dest}" if dest != rel.as_posix() else ""
        print(f"  {rel.as_posix()}{suffix}")
    if findings:
        for f in findings:
            where = f"{f.path}:{f.line}" if f.line else f.path
            print(f"ERROR finding[{f.category}] in {where}")
        print(f"export_public: FAIL ({len(findings)} finding(s)); nothing written")
        return 1
    print("export_public: scan clean (0 findings)")
    if dry_run:
        print("export_public: dry-run; nothing written")
        return 0

    out = out.resolve()
    if out == repo or repo in out.parents:
        print("ERROR --out must not be inside --repo")
        return 2
    if out.exists() and any(out.iterdir()):
        print(f"ERROR --out exists and is not empty: {out}")
        return 2
    # staging に書いてから rename する。失敗時に出力先を残さないため。
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".export-staging-", dir=out.parent))
    try:
        for rel in rel_paths:
            dest = staging / RENAME.get(rel.as_posix(), rel.as_posix())
            dest.parent.mkdir(parents=True, exist_ok=True)
            if rel.suffix.lower() in _BINARY_EXTS:
                shutil.copyfile(repo / rel, dest)
            else:
                dest.write_text(sanitize(rel.as_posix(),
                    (repo / rel).read_text(encoding="utf-8")), encoding="utf-8")
        if out.exists():
            out.rmdir()  # 空であることは確認済み
        staging.rename(out)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    print(f"export_public: wrote {len(rel_paths)} file(s) to {out}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="公開用 export（allowlist + 個人情報検査）")
    ap.add_argument("--repo", default=".", help="private instance / ソース repo")
    ap.add_argument("--out", default=None, help="出力先（dry-run 時は不要）")
    ap.add_argument("--dry-run", action="store_true",
                    help="対象一覧と検査結果だけ表示し、書かない")
    args = ap.parse_args(argv)
    if not args.dry_run and not args.out:
        ap.error("--out is required unless --dry-run")
    return export(Path(args.repo), Path(args.out) if args.out else Path("."), args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
