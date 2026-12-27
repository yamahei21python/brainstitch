"""変更制御のポリシー判定（path × source_kind × impact）。

- 分類は LLM 判断でよいが、CLI が必須項目を検証し commit trailer へ記録する。
- trailer は「申告」であり、承認判定は申告を信じ切らず path と impact でも制限する。
  - 保護パスは source_kind に関わらず human approval 必須（既存 gate のまま）
  - agent 推測 / 背景学習による人格・恒常ルール変更は auto merge を拒否
- パス単位の旧 lane_for_paths（protected=review）はそのまま尊重する。
"""
from __future__ import annotations

from pathlib import Path

SCOPES = ("all_agents", "agent", "project", "local", "private")
SOURCE_KINDS = ("explicit_user", "agent_inference", "background_learning",
                "mechanical_sync")
IMPACTS = ("reversible_preference", "normal", "permanent_rule", "personality",
           "security")
APPROVALS = ("auto", "human", "proposal")
URGENCIES = ("immediate", "normal", "low")

TRAILER_KEYS = {
    "scope": "Muse-Scope",
    "source_kind": "Muse-Source",
    "impact": "Muse-Impact",
    "urgency": "Muse-Urgency",
    "approval": "Muse-Approval",
}

# 推測・背景学習で auto merge を許さない影響度
INFERRED_FORBIDDEN_AUTO = ("permanent_rule", "personality")


class PolicyError(ValueError):
    pass


def validate_change_request(scope: str, source_kind: str, impact: str,
                            approval: str, urgency: str,
                            paths: list[str] | None = None) -> dict:
    """必須項目の値と組合せを検証し、正規化 dict を返す。"""
    from brain_common import is_protected
    for name, value, allowed in (("scope", scope, SCOPES),
                                 ("source_kind", source_kind, SOURCE_KINDS),
                                 ("impact", impact, IMPACTS),
                                 ("approval", approval, APPROVALS),
                                 ("urgency", urgency, URGENCIES)):
        if value not in allowed:
            raise PolicyError(
                f"{name} must be one of {', '.join(allowed)} (got {value!r})")
    if source_kind != "explicit_user" and impact in INFERRED_FORBIDDEN_AUTO \
            and approval == "auto":
        raise PolicyError(
            f"{source_kind} with impact={impact} cannot auto-merge; "
            "use approval=human (review) or approval=proposal")
    if source_kind in ("agent_inference", "background_learning") \
            and approval == "auto" and scope in ("all_agents", "private"):
        raise PolicyError(
            f"{source_kind} cannot auto-apply to scope={scope}; "
            "route via inbox/curator or review")
    protected = [p for p in (paths or []) if is_protected(p)]
    if protected and approval == "auto":
        raise PolicyError(
            "protected path requires human approval: " + ", ".join(protected[:5]))
    if scope == "private" and any(
            p.startswith(".env") or p.endswith("agent.env") for p in (paths or [])):
        raise PolicyError("secret/env paths must never be published to the repo")
    return {"scope": scope, "source_kind": source_kind, "impact": impact,
            "approval": approval, "urgency": urgency,
            "paths": list(paths or [])}


def trailers_for(meta: dict | None) -> dict[str, str]:
    """change meta から commit trailer の {key: value} を作る。"""
    if not meta:
        return {}
    out = {}
    for field, key in TRAILER_KEYS.items():
        value = meta.get(field)
        if value:
            out[key] = str(value)
    return out


def parse_trailers(text: str) -> dict[str, str]:
    """commit message の Muse-* trailer を読む（squash 後の検証用）。

    git trailer 規約に合わせ、末尾の段落（最後の空行以降）だけを
    trailer ブロックとして読む。本文中の Muse- 行や後勝ちの重複で
    偽装できないよう、trailer ブロック内の重複は "INVALID" を入れる。
    """
    lines = (text or "").splitlines()
    block_start = 0
    for i in range(len(lines) - 1, -1, -1):
        if not lines[i].strip():
            block_start = i + 1
            break
    block = lines[block_start:]
    if not any(line.strip().lower().startswith("muse-") for line in block):
        # 末尾段落に Muse-* が無ければ、全行走査はしない（本文偽装防止）
        return {}
    out: dict[str, str] = {}
    for line in block:
        stripped = line.strip()
        for key in TRAILER_KEYS.values():
            if stripped.startswith(key + ":"):
                value = stripped.split(":", 1)[1].strip()
                if key in out and out[key] != value:
                    out[key] = "INVALID"
                else:
                    out[key] = value
    return out


def _trailer_tokens(key: str, value: str, allowed: tuple[str, ...]) -> list[str]:
    """trailer 値は単一値、または集約（カンマ区切り）を許容する。"""
    return [part.strip() for part in value.split(",") if part.strip()]


def validate_trailers(text: str) -> list[str]:
    """commit message の trailer 値が許容集合か検証し、エラー文字列を返す。"""
    found = parse_trailers(text)
    errors = []
    checks = {"Muse-Scope": SCOPES, "Muse-Source": SOURCE_KINDS,
              "Muse-Impact": IMPACTS, "Muse-Approval": APPROVALS,
              "Muse-Urgency": URGENCIES}
    tokens: dict[str, list[str]] = {}
    for key, allowed in checks.items():
        value = found.get(key)
        if value is None:
            continue
        parts = _trailer_tokens(key, value, allowed)
        tokens[key] = parts
        for part in parts:
            if part not in allowed:
                errors.append(f"invalid trailer {key}={part!r}")
    sources = tokens.get("Muse-Source") or []
    impacts = tokens.get("Muse-Impact") or []
    approvals = tokens.get("Muse-Approval") or []
    if "auto" in approvals and any(
            s != "explicit_user" for s in sources) and any(
            i in INFERRED_FORBIDDEN_AUTO for i in impacts):
        errors.append("inferred permanent/personality change cannot be auto-approved")
    return errors


def lane_for_change(paths: list[str], meta: dict | None) -> str:
    """変更のレーン。保護パスは常に review。推測の恒常ルールも review。

    source_kind が不明（欠落）の meta は推測とみなして review へ倒す。
    """
    from brain_common import lane_for_paths
    if lane_for_paths(paths) == "review":
        return "review"
    meta = meta or {}
    source = meta.get("source_kind")
    impact = meta.get("impact")
    approval = meta.get("approval")
    if approval in ("human", "proposal"):
        return "review"
    if source is None:
        return "review"  # 申告なしは自動 merge しない
    if source != "explicit_user" and impact in INFERRED_FORBIDDEN_AUTO:
        return "review"
    if source in ("agent_inference", "background_learning") \
            and meta.get("scope") in ("all_agents", "private"):
        return "review"
    return "sync"


def likely_affected_core_keys(paths: list[str], agent_names: list[str]) -> list[str]:
    """変更パスから影響しうる home 固定パス（core key）を推定する。"""
    from ingest_keys import INGEST_HOME_KEY
    memory_key = INGEST_HOME_KEY["memory_index"]
    alignment_key = INGEST_HOME_KEY["alignment_summary"]
    skills_key = INGEST_HOME_KEY["skills_yaml"]
    keys: set[str] = set()
    for path in paths:
        if path == "USER.md":
            keys.add("USER.md")
        elif path in ("AGENTS.md", "rules") or path.startswith("rules/") \
                or path.endswith("/AGENTS.overlay.md"):
            keys.add("AGENTS.md")
        elif path == "SOUL.md" or path.endswith("/SOUL.md"):
            keys.add("SOUL.md")
        elif path.endswith("/IDENTITY.md"):
            keys.add("IDENTITY.md")
        elif path.endswith("/TOOLS.md"):
            keys.add("TOOLS.md")
        elif path.endswith("/USER.md"):
            keys.add("USER.md")
        elif "/memory/sources/" in path or "/memory/topics/" in path:
            keys.add(memory_key)
        elif "/alignment/" in path:
            keys.add(alignment_key)
        elif path == skills_key or path.endswith("/" + skills_key):
            keys.add(skills_key)
        elif path.startswith("memory/people/"):
            keys.add("memory/people/INDEX.md")
        elif path.startswith("memory/groups/"):
            keys.add("memory/groups/INDEX.md")
    return sorted(keys)
