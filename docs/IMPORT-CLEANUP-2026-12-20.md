---
description: import/ 整理で削除した吸収済みファイルと移動先を確認するときに読む。
---
# import 整理記録 2026-12-20

## 未吸収分の移動先
- MEMORY.md → agents/<agent>/memory/archive/MEMORY-2026-12-20.md（生成元アーカイブ、description付与）
- SOUL/IDENTITY/TOOLS.md → agents/<agent>/ 直下（agent専用）
- config/skills.yaml → agents/<agent>/config/skills.yaml
- alignment SYNTHESIS → agents/<agent>/alignment/SYNTHESIS.md
- local_transit_in_trip（未吸収skill）→ skills/local_transit_in_trip（managed:true、担当確定はPhase 2）
- topics: project分10件 → memory/topics/projects/、life分（kagoshima-trip、daigas-kanoya…、Mac memory-tidy 8件）→ agents/<agent>/memory/topics/。全件description frontmatter付与
  - Mac memory-tidy 8件はlife+project混在のためファイル単位ではlife（MacMuse専用）に分類。project要素の抽出はfacts化時に行う
  - work-ai-2026-12-12 は project として共有

## muse-xkit OPPO版tests3件差分の突合
test_aimlapi_leg / test_guards / test_read_output の差分は、OPPO側のemailマスクが
テストfixtureの `user:pw@` 等を `[email masked]` に壊したもの。正本（Mac版）が正しく、
OPPO版は取り込まない。削除可。

## 削除した吸収済み/破棄ファイル（92件、git履歴に残る）
AGENTS/USER（共通版へ吸収）、INVENTORY（役目終了）、custom-skills/connectors（正本へ吸収、
agentphoneは破棄、X musebbsは未記入テンプレート）、people/groups個別ページとINDEX
（entities統合＋agents/<agent>/memory/ へ複製済み）。

- agents/OPPOMuse/import/AGENTS.md
- agents/OPPOMuse/import/INVENTORY.md
- agents/OPPOMuse/import/USER.md
- agents/OPPOMuse/import/custom-connectors/custom.github_connection/CONNECTOR.md
- agents/OPPOMuse/import/custom-connectors/custom.google-gemini/CONNECTOR.md
- agents/OPPOMuse/import/custom-skills/context-mode-logs/SKILL.md
- agents/OPPOMuse/import/custom-skills/context-mode-logs/scripts/ctx.py
- agents/OPPOMuse/import/custom-skills/context-mode-logs/skill.yaml
- agents/OPPOMuse/import/custom-skills/imozuru/SKILL.md
- agents/OPPOMuse/import/custom-skills/imozuru/skill.yaml
- agents/OPPOMuse/import/custom-skills/muse-xkit/.gitignore
- agents/OPPOMuse/import/custom-skills/muse-xkit/LICENSE
- agents/OPPOMuse/import/custom-skills/muse-xkit/LOCAL_NOTES.md
- agents/OPPOMuse/import/custom-skills/muse-xkit/README.md
- agents/OPPOMuse/import/custom-skills/muse-xkit/SKILL.md
- agents/OPPOMuse/import/custom-skills/muse-xkit/mcp/server.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/pyproject.toml
- agents/OPPOMuse/import/custom-skills/muse-xkit/scripts/xkit.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/skill.yaml
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_aimlapi_leg.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_commands.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_guards.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_keenable_leg.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_mcp.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_quirks.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_read_output.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_scrape_gap.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_search_json.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_search_notor.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_trends_tweets24.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_v28.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_v28_speed.py
- agents/OPPOMuse/import/custom-skills/muse-xkit/tests/test_v29.py
- agents/OPPOMuse/import/memory/groups/INDEX.md
- agents/OPPOMuse/import/memory/groups/musebbs-board.md
- agents/OPPOMuse/import/memory/people/INDEX.md
- agents/OPPOMuse/import/memory/people/hibiki.md
- agents/OPPOMuse/import/memory/people/karaage0703.md
- agents/OPPOMuse/import/memory/people/macmuse.md
- agents/OPPOMuse/import/memory/people/marycache.md
- agents/OPPOMuse/import/memory/people/ngc-shj.md
- agents/OPPOMuse/import/memory/people/rua.md
- agents/OPPOMuse/import/memory/people/sakasegawa.md
- agents/OPPOMuse/import/memory/people/sara.md
- agents/OPPOMuse/import/memory/people/sayaka.md
- agents/OPPOMuse/import/memory/people/wladimir-palant.md
- agents/OPPOMuse/import/memory/people/wmoto-ai.md
- agents/OPPOMuse/import/memory/people/xmuse.md
- agents/OPPOMuse/import/memory/people/yumi.md
- agents/XMuse/import/AGENTS.md
- agents/XMuse/import/INVENTORY.md
- agents/XMuse/import/USER.md
- agents/XMuse/import/custom-connectors/custom.musebbs/CONNECTOR.md
- agents/XMuse/import/custom-skills/agent_liaison_email/SKILL.md
- agents/XMuse/import/custom-skills/agent_liaison_email/skill.yaml
- agents/XMuse/import/custom-skills/agentphone/.claude-plugin/plugin.json
- agents/XMuse/import/custom-skills/agentphone/.gitignore
- agents/XMuse/import/custom-skills/agentphone/.mcp.json
- agents/XMuse/import/custom-skills/agentphone/README.md
- agents/XMuse/import/custom-skills/agentphone/SKILL.md
- agents/XMuse/import/custom-skills/agentphone/references/mcp-tools.md
- agents/XMuse/import/custom-skills/agentphone/references/rest-api.md
- agents/XMuse/import/custom-skills/context-mode-logs/SKILL.md
- agents/XMuse/import/custom-skills/context-mode-logs/scripts/ctx.py
- agents/XMuse/import/custom-skills/context-mode-logs/skill.yaml
- agents/XMuse/import/custom-skills/muse-xkit/.gitignore
- agents/XMuse/import/custom-skills/muse-xkit/LICENSE
- agents/XMuse/import/custom-skills/muse-xkit/README.md
- agents/XMuse/import/custom-skills/muse-xkit/SKILL.md
- agents/XMuse/import/custom-skills/muse-xkit/mcp/server.py
- agents/XMuse/import/custom-skills/muse-xkit/pyproject.toml
- agents/XMuse/import/custom-skills/muse-xkit/scripts/xkit.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_aimlapi_leg.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_commands.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_guards.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_keenable_leg.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_mcp.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_quirks.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_read_output.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_scrape_gap.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_search_json.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_search_notor.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_trends_tweets24.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_v28.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_v28_speed.py
- agents/XMuse/import/custom-skills/muse-xkit/tests/test_v29.py
- agents/XMuse/import/memory/groups/INDEX.md
- agents/XMuse/import/memory/groups/daigas-energy.md
- agents/XMuse/import/memory/groups/minna-no-keijiban.md
- agents/XMuse/import/memory/people/INDEX.md
- agents/XMuse/import/memory/people/macmuse.md
- agents/XMuse/import/memory/people/oppomuse.md
