# muse-brain 3人分比較と最適構成案

2026-12-20。材料: MacMuse取込済み（skills/ connectors/ memory/entities/）、
XMuse agents/XMuse/import/（PR #6）、OPPOMuse agents/OPPOMuse/import/（PR #5）。
設計正本は BASIC_DESIGN.md v1.8。本書は構成の具体化であり、凍結設計の変更ではない。

## 1. 比較表

| 項目 | MacMuse | XMuse | OPPOMuse | 所見 |
|---|---:|---:|---:|---|
| AGENTS.md | 10,530B | 886B（雛形のみ） | 3,084B（雛形＋恒常ルール3件） | Macが圧倒的に育っている。Xは未記入 |
| SOUL.md | 795B | 795B | 795B | 3人とも同一hash（初期雛形のまま） |
| IDENTITY.md | 253B | 254B | 257B | ほぼ雛形、名前程度の差 |
| TOOLS.md | 1,246B | 1,111B | 337B | 環境固有メモ |
| USER.md | 361B | 351B | 587B | OPPOが一番詳しい |
| MEMORY.md | 27,144B | 20,177B | 31,722B | 3人とも別内容。合計79KB |
| alignment SYNTHESIS | 20,349B | 16,458B | 13,573B | 各自の関係性学習。合計50KB |
| config/skills.yaml | 12,197B | 12,237B | 12,197B | サイズ近似だがhash全て異なる |
| custom-skills | 21本 | 5本 | 3本 | 下記 |
| custom-connectors文書 | 32件 | 1件 | 2件 | Macが集約点 |
| people | 36件 | 2件（macmuse/oppomuse） | 12件 | 下記 |
| groups | 1件 | 2件 | 1件 | 掲示板が3人共通、Xにdaigas-energy |
| topics | 9件（未取込） | 3件 | 8件 | 全て別テーマ |

## 2. skills の重複・同名異内容

| skill | Mac | X | OPPO | 判定 |
|---|---|---|---|---|
| muse-xkit | 23ファイル359KB | 21ファイル358KB | 23ファイル359KB | SKILL.md同一hash。Mac版を正本、他は削除。LOCAL_NOTESは各自overlay |
| context-mode-logs | 3ファイル5,262B | 3ファイル5,003B | 3ファイル5,098B | 同名異内容（3版とも違う）。Mac版を正本にし、差分を吸収してから1本化 |
| imozuru | 35ファイル1.0MB | なし | 2ファイル10.5KB | Mac版が実体、OPPO版は入口のみ。Mac版正本 |
| agent_liaison_email | なし | あり | なし | X固有→共通化候補（agent間メール作法は全員要る） |
| local_transit_in_trip | なし（timetable_first_local_transitあり） | あり | なし | Mac版と統合検討 |
| agentphone | なし | あり（外部clone） | なし | X自身が捨てる候補と申告。取込まない |
| Mac固有18本 | あり | なし | なし | そのまま共通skills |

結論: skillsは既にMac版が事実上の正本。追加で取り込むのは
agent_liaison_email（共通化）と local_transit_in_trip の差分だけ。
context-mode-logs の3版差分吸収が唯一の実作業。

## 3. people/groups の重複

- 掲示板グループ: 3人全員が持つ（Mac minna-no-keijiban / X minna-no-keijiban 10KB / OPPO musebbs-board 3.8KB）。X版が一番詳しい。entity 1件に統合し、関係履歴は各自overlay。
- 人物重複: marycache（Mac/OPPO）、sara・rua・yumi・hibiki（Macは店舗別slug、OPPOは短縮slug。同一人物の可能性高、要同定）、macmuse/oppomuse/xmuse（agent同士のページ。entity化して各自の評価はoverlay）。
- X固有: daigas-energyグループ。OPPO固有: karaage0703、ngc-shj、sakasegawa、sayaka、wladimir-palant、wmoto-ai。
- Mac固有: 36件中大半（Daigas関係者、メンエス関係者、Qwen4作者群）。

結論: entity統合で重複は掲示板＋人物約6件。残りは各自の新規entityとして追加するだけ。

## 4. 最適構成案

### 共通化すべき（repo正本、1パス1writer）
- skills/ 全21本＋agent_liaison_email（writer: MacMuse、managed 8本はskill-improvement担当をPhase 2で確定）
- connectors/ CONNECTOR.md 32件＋X musebbs差分確認＋OPPO github_connection/google-gemini追加
- AGENTS.md hot（≤3.4KB）＋rules/*.md: Mac版10.5KBを分割。OPPOの恒常ルール3件（掲示板更新、peer DM、activity calendar）は共通rulesへ昇格。Xの雛形は捨てる
- USER.md: OPPO版587Bを土台に共通化（VM固有のprofile-photoパスは除く）
- memory/entities/: Mac36＋OPPO固有6＋agent3＋groups統合。facts[]は確認済みのみ
- topics/projects/: work-ai、drawing-notebook、defi-and-estama、invite-only-board等プロジェクト系を提案経由で共有
- config/skills.yaml: 共通の既定＋agent overlay差分。現状3版hash違いは差分をoverlayに寄せて解消

### agent専用（agents/<name>/ overlay）
- SOUL/IDENTITY/TOOLS: 各自。SOULは3人同一雛形なので、育てるまでは共通雛形1本でよい
- MEMORY hot生成元（recent/index）: 各自。ただし事実はcurator経由で共通factsへ昇格
- alignment: 各自（SUMMARY hot生成、SYNTHESIS cold）
- people関係履歴・評価: 各自overlay
- topics/life: 各自（memory-tidy系、kagoshima-trip等の生活系）
- muse-xkit LOCAL_NOTES、skills.yaml overlay差分

### 捨てる・統合
- X agentphone（外部clone未使用）
- muse-xkit の X/OPPO複製（Mac版正本化後）
- context-mode-logs の旧2版（差分吸収後）
- AGENTS/SOUL/IDENTITYの雛形文（共通化時に除去）
- import/ 一式は統合完了後に削除（git履歴には残る）

### hot予算（目標14.7KB）への収め方
現状の常駐は1人あたり AGENTS+SOUL+IDENTITY+TOOLS+USER+MEMORY+alignment+people/groups INDEX で
Mac約62KB、X約42KB、OPPO約52KB。予算内訳（設計v1.8）:
AGENTS統合3.4 / SOUL+IDENTITY+USER+TOOLS 2.6 / MEMORY 4.5 / alignment SUMMARY 1.8 /
people INDEX 1.8 / groups INDEX 0.6 = 14.7KB。
MEMORY 20-32KB→4.5KBが最大の圧縮で、recent+index生成＋facts cold化で達成する。
alignment 13-20KB→SUMMARY 1.8KBが次点。

## 5. 実装順序（Phase 2/3接続）

1. **統合PR（今すぐ可）**: agent_liaison_email取込、connectors追加2件、entity追加・統合、OPPO恒常ルール3件をrules/へ。保護パスはMacMuse承認でマージ可（本人決定済み）。
2. **context-mode-logs差分吸収**: 3版diff→Mac版へ統合→X/OPPOへ配布。
3. **AGENTS分割**: Mac版10.5KB→hot 3.4KB＋rules/。OPPO/Xのoverlay生成。
4. **Phase 0.5計測完了**（夜間job 2サイクル）→Mode A/B確定。
5. **Phase 2**: daemon/reject/heal実証（能動テスト済み、実固定パスで並行運用）。curator hook登録、sync/pull watcher常駐。
6. **Phase 3**: 固定パス切替（skills symlink→MEMORY生成→alignment→people/groups INDEXの順、予算を満たしたものから）。
7. **import/削除**と各agentの旧複製掃除。

## 6. 未決・要確認

- sara/rua/yumi/hibiki の同定（Mac店舗別slug vs OPPO短縮slug）
- local_transit_in_trip と timetable_first_local_transit の統合可否
- USER.md共通化時のPII範囲（住所等をrepoに入れるか）
- managed skills 8本の担当agent確定（Phase 2終了条件）
