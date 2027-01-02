"""公開側の混入検査（旧・公開用 export #61）: allowlist 方式 + 個人情報検査。

位置づけ: 正本分担の確定（公開 = コード正本、private instance =
実データ正本）により、export（private -> public）は廃止方向。
本ツールは公開側へ直接 commit する前の混入検査としてのみ使う。
ALLOWLIST はコードパスの定義として tools/import_code.py も参照する。
--out によるツリー生成は移行期の互換として残すが、新規利用はしない。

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
import ipaddress
import struct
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
    ("tools-dist/last30days/**", "旧複製。instance側に残っていても公開へ再混入させないための防御（正本は skills/last30days）"),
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
    # 日本の電話番号らしい形（直前が数字/ハイフンの日付列は除外。
    # redact_rules.yaml の phone と同形に保つ）
    ("phone", re.compile(r"(?<![\d-])0\d{1,4}-\d{1,4}-\d{3,4}\b")),
    # 正規表現エスケープ形メール（sanitize の置換をすり抜ける形）
    ("escaped_email", re.compile(
        r"[A-Za-z0-9._%+-]+(?:\\@|@)[A-Za-z0-9-]+(?:\\\.[A-Za-z0-9-]+)+"
        r"|[A-Za-z0-9_%+-]+(?:\\\.[A-Za-z0-9_%+-]+)+(?:\\@|@)")),
    # sanitize の部分置換で残る残骸（example-user + 数字/英字の接尾辞）
    ("sanitize_residue", re.compile(r"example-user\d")),
    # SSH 許可ユーザー等の実ユーザー名形（プレースホルダは除外）
    ("username_form", re.compile(
        r"AllowUsers\s+(?![<${])[A-Za-z0-9._-]+")),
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
# 第三者同梱物の定数・例示に対する誤検知カテゴリのみ免除する。
# secret 系は免除しない（実 token が混ざれば fail する）。
_THIRD_PARTY_EXEMPT = {"long_numeric_id", "phone", "labeled_id"}
# 個別ファイル＋カテゴリの明示 allowlist（理由必須）。
_FILE_ALLOWLIST: tuple[tuple[str, str, str], ...] = (
    ("skills/muse-xkit/tests/test_guards.py", "tailnet_ip",
     "SSRF ガードのテスト用フィクスチャIP"),
    ("skills/last30days/scripts/lib/vendor/bird-search/lib/twitter-client-base.js",
     "secret[bearer]", "第三者同梱物の公開 Web クライアント用 Bearer 定数"),
    ("skills/muse-xkit/tests/test_read_output.py", "secret[password_assign]",
     "URL 秘匿化テストのダミー値"),
    ("skills/muse-xkit/tests/test_keenable_leg.py", "secret[password_assign]",
     "テスト用ダミー値"),
    ("skills/last30days/scripts/test_device_auth.py", "secret[password_assign]",
     "テスト用ダミー値"),
    ("skills/imozuru/scripts/_core.py", "secret[password_assign]",
     "裸クエリ形式の説明コメント内のダミー例示（実値ではない）"),
    ("skills/imozuru/scripts/access.py", "ipv4_public",
     "SSRF ガードのモック resolver が返す固定IP（実ホストではない）"),
    ("skills/imozuru/scripts/scholar.py", "ipv4_public",
     "SSRF ガードのモック resolver が返す固定IP（実ホストではない）"),
    ("tests/test_adoption.py", "sanitize_residue",
     "混入を禁止するガード用パターン自体"),
)
_BINARY_EXTS = {".png", ".webp", ".jpg", ".jpeg", ".gif", ".ico"}
# sanitize 前に検査し、検出したら置換せず fail させるカテゴリ。
# （メール・実名・ホームパス等の sanitize 対象は従来通り置換可）
_PRE_SCAN_FAIL = {"escaped_email", "sanitize_residue", "username_form",
                  "tailnet_ip", "ipv4_public"}
_IPV4_CANDIDATE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
# 個人情報でない既知アドレス: クラウドメタデータの公開定数とネットワーク基底。
_KNOWN_NON_PERSONAL_IPS = {"100.100.100.200", "100.64.0.0"}


def _ip_findings(rel_path: str, text: str) -> list[Finding]:
    """tailnet 帯 (100.64.0.0/10) と公開 IPv4 を検出する。

    ループバック・私設・文書用 (TEST-NET)・リンクローカル・予約帯と
    User-Agent のバージョン番号 (Chrome/x.y.z.w) は許容する。
    """
    findings: list[Finding] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for m in _IPV4_CANDIDATE.finditer(line):
            raw = m.group(0)
            try:
                ip = ipaddress.ip_address(raw)
            except ValueError:
                continue
            if raw in _KNOWN_NON_PERSONAL_IPS:
                continue
            if line[max(0, m.start() - 7):m.start()] == "Chrome/":
                continue  # バージョン番号
            if ip in _CGNAT:
                findings.append(Finding(rel_path, "tailnet_ip", lineno))
            elif ip.is_global:
                findings.append(Finding(rel_path, "ipv4_public", lineno))
    return findings


def _is_code_expression(line: str, m: re.Match) -> bool:
    """password_assign の値が文字列リテラルでなくコード式なら誤検知。

    例: 環境変数から取得した値や変数参照を渡す形。
    クォート付きリテラルは実値として扱う。
    """
    value = m.group(0).split("=", 1)[-1].split(":", 1)[-1].strip()
    value = value.rstrip("),;]}")
    if "{" in value:  # f-string 補間など、リテラルでない
        return True
    if value[:1] in ("'", '"'):
        return False
    return bool(re.search(r"[(.]", value)) or bool(
        re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value))


def _allowlisted(rel_path: str, category: str) -> bool:
    return any(rel_path == path and category == cat
               for path, cat, _reason in _FILE_ALLOWLIST)

def sanitize(rel_path: str, text: str) -> str:
    """公開ツリー向け変換: メール・実名・実ホームパスをプレースホルダ化。"""
    text = _PATTERNS[1][1].sub("user@example.com", text)
    text = re.sub(_REAL_NAME.pattern + r"[A-Za-z0-9]*", "example-user",
                  text, flags=re.IGNORECASE)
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
        if _allowlisted(rel_path, category):
            continue
        if rel_path.startswith(_THIRD_PARTY_PREFIXES) and (
                category in _THIRD_PARTY_EXEMPT):
            continue
        if pat.search(rel_path):
            findings.append(Finding(rel_path, category, 0))
        for lineno, line in enumerate(text.splitlines(), start=1):
            for m in pat.finditer(line):
                if category == "secret[password_assign]" and \
                        _is_code_expression(line, m):
                    continue
                findings.append(Finding(rel_path, category, lineno))
                break
    findings.extend(f for f in _ip_findings(rel_path, text)
                    if not _allowlisted(rel_path, f.category))
    return findings


def _image_metadata_findings(rel_path: str, data: bytes) -> list[Finding]:
    """画像の EXIF/テキスト系メタデータチャンクを検査する。

    PNG: tEXt/iTXt/zTXt/eXIf、JPEG: APP1 (Exif/XMP)、
    WebP: EXIF/XMP チャンク、GIF: コメント拡張。
    形式を判定できないバイナリは検査不能として fail 扱いにする。
    """
    def hit() -> list[Finding]:
        return [Finding(rel_path, "image_metadata", 0)]

    if data[:8] == b"\x89PNG\r\n\x1a\n":
        i = 8
        while i + 8 <= len(data):
            length = struct.unpack(">I", data[i:i + 4])[0]
            typ = data[i + 4:i + 8]
            if typ in (b"tEXt", b"iTXt", b"zTXt", b"eXIf"):
                return hit()
            i += 12 + length
        return []
    if data[:2] == b"\xff\xd8":  # JPEG
        i = 2
        while i + 4 <= len(data) and data[i] == 0xFF:
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            length = struct.unpack(">H", data[i + 2:i + 4])[0]
            if marker == 0xE1:  # APP1: Exif / XMP
                return hit()
            if marker == 0xDA:  # SOS 以降は画像データ
                break
            i += 2 + length
        return []
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        i = 12
        while i + 8 <= len(data):
            typ = data[i:i + 4]
            length = struct.unpack("<I", data[i + 4:i + 8])[0]
            if typ in (b"EXIF", b"XMP "):
                return hit()
            i += 8 + length + (length % 2)
        return []
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return hit() if b"\x21\xfe" in data else []
    if data[:4] == b"\x00\x00\x01\x00":  # ICO: メタデータ領域なし
        return []
    return [Finding(rel_path, "image_uninspectable", 0)]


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
            try:
                findings.extend(
                    _image_metadata_findings(rel_s, path.read_bytes()))
            except OSError:
                findings.append(Finding(rel_s, "unreadable_or_binary", 0))
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            findings.append(Finding(rel_s, "unreadable_or_binary", 0))
            continue
        # sanitize 前検査: secret と置換漏れ形は「置換して出す」でなく fail。
        pre = [f for f in scan_text(rel_s, text)
               if f.category.startswith("secret[")
               or f.category in _PRE_SCAN_FAIL]
        post = scan_text(rel_s, sanitize(rel_s, text))
        seen = {(f.category, f.line) for f in pre}
        findings.extend(pre)
        findings.extend(f for f in post
                        if (f.category, f.line) not in seen)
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
