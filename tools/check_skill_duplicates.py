"""skills 正本チェック（#53）。既定は読み取り専用。

実測に基づく正本宣言（docs/skills-canonical.md）:
- skills/ が skill 文書の正本（last30days を含む全 skill）。
  tools-dist/ に skill 形（SKILL.md）の実体は置かない。
- バイト同一の複製は下記 DECLARED_PAIRS のみ許容する。正本→生成物の
  向きを固定し、乖離は error。`--write-generated` で正本から再生成できる。
- managed の認可正本は config/brain.yaml の managed_skills（明示リスト）。
  skill.yaml の managed 表明は由来記録であり、不一致は報告のみ
  （--strict-managed で error）。勝手に認可を広げない。
  status: retired の skill は認可対象外（managed_skills に残っていれば
  only_in_brain として不一致になる）。validate は config/brain.yaml が
  ある instance でだけこの strict 判定を error にする（公開repoは対象外）。
- skills/*/LICENSE 同士のバイト同一は同一ライセンス文の複製として許容する。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from collections import defaultdict
from pathlib import Path

import yaml

# (正本, 生成物) — 生成物は手編集せず正本から再生成する
DECLARED_PAIRS = (
    ("tools-dist/local-search/local_search.py",
     "tools-dist/connectors/custom.local-search/bin/local_search.py"),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts
                  and p.suffix != ".pyc" and p.stat().st_size > 0)


def skill_inventory(repo: Path) -> dict:
    skills = {}
    skills_root = repo / "skills"
    if skills_root.is_dir():
        for d in sorted(skills_root.iterdir()):
            if d.is_dir():
                skills[d.name] = {
                    "skill_md": (d / "SKILL.md").is_file(),
                    "skill_yaml": (d / "skill.yaml").is_file(),
                }
    dist_skills = []
    dist_root = repo / "tools-dist"
    if dist_root.is_dir():
        for d in sorted(dist_root.iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file():
                dist_skills.append(d.name)
    return {"skills": skills, "tools_dist_skills": dist_skills}


def duplicate_groups(repo: Path) -> list[list[str]]:
    by_hash: dict[str, list[str]] = defaultdict(list)
    for base in ("skills", "tools-dist"):
        for p in _files(repo / base):
            by_hash[_sha256(p)].append(p.relative_to(repo).as_posix())
    return sorted(sorted(v) for v in by_hash.values() if len(v) > 1)


def managed_report(repo: Path) -> dict:
    brain_path = repo / "config" / "brain.yaml"
    brain = []
    if brain_path.is_file():
        brain = (yaml.safe_load(brain_path.read_text(encoding="utf-8"))
                 or {}).get("managed_skills") or []
    yaml_true = []
    yaml_false = []
    retired_true = []
    skills_root = repo / "skills"
    if skills_root.is_dir():
        for p in sorted(skills_root.glob("*/skill.yaml")):
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            values = []
            if "managed" in data:
                values.append(data["managed"])
            si = data.get("skill_improvement")
            if isinstance(si, dict) and "managed" in si:
                values.append(si["managed"])
            status = si.get("status") if isinstance(si, dict) else None
            if any(v is True for v in values):
                if status == "retired":
                    retired_true.append(p.parent.name)
                else:
                    yaml_true.append(p.parent.name)
            elif values:
                yaml_false.append(p.parent.name)
    return {
        "brain_managed": sorted(brain),
        "skill_yaml_managed_true": sorted(yaml_true),
        "skill_yaml_managed_false": sorted(yaml_false),
        "skill_yaml_retired_managed_true": sorted(retired_true),
        "only_in_skill_yaml": sorted(set(yaml_true) - set(brain)),
        "only_in_brain": sorted(set(brain) - set(yaml_true)),
    }


def check(repo: Path) -> dict:
    repo = Path(repo)
    declared = {frozenset(pair) for pair in DECLARED_PAIRS}
    groups = duplicate_groups(repo)

    def _allowed(group):
        if frozenset(group) in declared:
            return True
        # skills/*/LICENSE 同士の同一文はライセンス複製として許容
        return all(len(Path(x).parts) == 3 and Path(x).parts[0] == "skills"
                   and Path(x).name == "LICENSE" for x in group)

    undeclared = [g for g in groups if not _allowed(g)]
    pair_status = []
    for canonical, generated in DECLARED_PAIRS:
        c, g = repo / canonical, repo / generated
        if not c.is_file() or not g.is_file():
            status = "missing"
        elif _sha256(c) == _sha256(g):
            status = "identical"
        else:
            status = "drift"
        pair_status.append({"canonical": canonical,
                            "generated": generated, "status": status})
    inv = skill_inventory(repo)
    return {
        "skills_count": len(inv["skills"]),
        "skills_missing_skill_md": sorted(
            k for k, v in inv["skills"].items() if not v["skill_md"]),
        "skills_missing_skill_yaml": sorted(
            k for k, v in inv["skills"].items() if not v["skill_yaml"]),
        "tools_dist_skills": inv["tools_dist_skills"],
        "duplicate_groups": groups,
        "undeclared_duplicate_groups": undeclared,
        "declared_pairs": pair_status,
        "managed": managed_report(repo),
    }


def write_generated(repo: Path) -> list[str]:
    written = []
    for canonical, generated in DECLARED_PAIRS:
        src, dst = repo / canonical, repo / generated
        if not src.is_file():
            raise FileNotFoundError(f"canonical missing: {canonical}")
        if dst.is_file() and _sha256(src) == _sha256(dst):
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        written.append(generated)
    return written


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="skills 正本チェック")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict-managed", action="store_true",
                    help="managed 不一致も error にする")
    ap.add_argument("--write-generated", action="store_true",
                    help="宣言済み生成物を正本から再生成する")
    args = ap.parse_args(argv)
    repo = Path(args.repo)
    if args.write_generated:
        for rel in write_generated(repo):
            print(f"regenerated: {rel}")
    result = check(repo)
    errors = []
    if result["undeclared_duplicate_groups"]:
        errors.append("undeclared duplicate groups: "
                      + "; ".join(", ".join(g) for g in
                                  result["undeclared_duplicate_groups"]))
    for pair in result["declared_pairs"]:
        if pair["status"] != "identical":
            errors.append(f"declared pair {pair['status']}: "
                          f"{pair['canonical']} -> {pair['generated']}")
    managed = result["managed"]
    if args.strict_managed and (managed["only_in_skill_yaml"]
                                or managed["only_in_brain"]):
        errors.append("managed mismatch (strict)")
    if args.json:
        print(json.dumps({**result, "errors": errors},
                         ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(f"skills: {result['skills_count']} in skills/, "
              f"tools-dist skill-like: {result['tools_dist_skills']}")
        print(f"duplicate groups (nonempty): "
              f"{len(result['duplicate_groups'])} "
              f"(undeclared: {len(result['undeclared_duplicate_groups'])})")
        for pair in result["declared_pairs"]:
            print(f"declared pair [{pair['status']}]: "
                  f"{pair['canonical']} -> {pair['generated']}")
        print(f"managed: brain={len(managed['brain_managed'])} "
              f"skill_yaml_true={len(managed['skill_yaml_managed_true'])} "
              f"only_in_skill_yaml={managed['only_in_skill_yaml']} "
              f"only_in_brain={managed['only_in_brain']}")
        for e in errors:
            print(f"ERROR {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
