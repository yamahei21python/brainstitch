# UPSTREAM.md — imozuru の出所と導入記録

- 上流: https://github.com/MaryCache/imozuru （作者 MaryCache、MIT License）
- 導入バージョン: v2.3.3（commit d33a9d8b261293b6051ec74f135f6b726d58b1be、2026-11-26）
- 導入日: 2026-12-05、本人のリスク承認の上で導入（取得したリポジトリが実行リスクチェックに引っかかったため、調査ターンでは読み取りのみで止め、本人が「リスクを理解した上で、導入を進めて」と承認した後にコピー・実行した）
- 導入方法: 上流 `skills/imozuru/` をそのままコピー。SKILL.md・references・scripts・assets は無改変
- Muse 側の追加は本ファイルと skill.yaml のみ（skill.yaml: include_in_prompt: false — description が長く常駐トークンを食うため、必要時に skill_search 経由で読み込む）
- 更新方法: ~/workspace/imozuru-investigation/repo で git pull し、新タグを確認してから skills/imozuru/ を再コピーする（上流 plugin.json のバージョンが上がったリリースだけが更新対象という上流の運用に合わせる）
- 環境メモ（VM、2026-12-05 実測）: Python 3.12.3、pdftotext / pdftoppm あり。tesseract（日本語データ含む）と yt-dlp は無し → 日本語スキャンPDFのOCRと YouTube 字幕取得は FAIL になる。それ以外は Python 標準ライブラリのみで動作。chain.py は OpenAlex API（キー不要）
- 成果物の置き場は上流既定のまま ~/research/<話題>/
