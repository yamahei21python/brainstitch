# skill.yaml 正規化計画（Phase 1）

- SKILL.md 25本、skill.yaml 25本（2026-12-23 実測。欠落0本）。
- managed 判定は `config/brain.yaml` の `managed_skills` 明示リスト（instance 固有）で確定する。
  skill.yaml 側の managed 表明との差分・正本の決め方は
  docs/skills-canonical.md（#53）を参照。
- Claude 固有キー（`include_in_prompt` 等）は他 AI 配布時に無視される。
