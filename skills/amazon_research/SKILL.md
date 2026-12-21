# Amazon Research（Amazon商品調査のみ）

Amazon.co.jp の商品検索・価格調査。**購入・ログイン・カート投入はしない**
（AmazonはMuseを遮断しており、co.jp規約にもエージェント条項がある。
2026-12-19実測: Museブラウザではトップ・検索ともエラーページ）。

## 経路: Apify Actor（検証済み 2026-12-19）

- Actor: `junglee/Amazon-crawler`（Amazon Product Scraper）
- 接続: custom.apify（専用アカウント、FREEプラン、月$5無料枠）
- 実測コスト: 検索1回（5件）で約$0.025。無料枠内で月200回程度
- ヘルパー: このフォルダの `apify_amazon.py`（store / run / items）

## 手順

1. 検索URLを作る: `https://www.amazon.co.jp/s?k=<検索語>`
   - **型番など英数字の検索語が確実**。日本語クエリは
     `no_results_found` になることがあった（2026-12-19実測）。
     日本語で探す場合は型番・ブランド名に寄せる。
2. 実行:
   ```
   python3 apify_amazon.py run "junglee~Amazon-crawler" \
     '{"categoryOrProductUrls":[{"url":"https://www.amazon.co.jp/s?k=DC-200NA"}],"maxItemsPerStartUrl":5,"maxSearchPagesPerStartUrl":1,"proxyCountry":"JP","scrapeProductDetails":false}'
   ```
   `proxyCountry":"JP"` が重要（なしだと結果ゼロだった）。
3. run は READY で返ることがある。`/v2/actor-runs/<id>` を
   SUCCEEDED までポーリング（15秒間隔、通常1〜2分）。
4. 結果取得: `python3 apify_amazon.py items <datasetId>`
   - フィールド: asin, title（英語化される）, price.value（円）,
     offersCount, reviewsCount, stars, isSponsored, position

## 古本・中古オファー（2026-12-19実測）

- 本は ISBN-10 = ASIN で検索すると新品価格と出品数が取れる
  （例: 嫌われる勇気 ASIN <id>、新品¥1,760、出品176件）。
  ISBN-13 検索は結果ゼロだった。書名の日本語検索も不安定。
- 中古オファー個別（状態・価格・送料）: `axesso_data/amazon-product-offers-scraper`
  に `{"input":[{"asin":"...","domainCode":"co.jp"}]}` で状態・販売者・
  配送表示は取れるが、**価格が0で返る（JPでは壊れている）**。
- 検索エンジンのスニペットには「中古¥999から」等が出るが数か月古い。
- 結論: Amazon中古の「おすすめ3件（価格込み）」は現経路では未達。
  中古本の比較はブックオフオンライン・メルカリ・駿河屋等を
  ブラウザで直接見る方が確実。Amazonは新品価格＋出品数の目安まで。

## 注意

- 価格は取得時点の表示価格。配送先は東京の郵便番号前提の表示になる
  （locationText）。送料・配送日は別途本人の画面で確認。
- 第三者スクレイピングデータなので規約面はグレー。調査・比較用途に限り、
  大量取得はしない。購入は本人が自分のアカウントで行う。
- 公式API（Creators API）はアソシエイト＋直近30日10件紹介販売が条件で
  個人用途には非現実的（2026-12-19調査）。
- 代替: 検索エンジンのスニペット（無料・古い可能性）、
  Scavio（50クレジット無料）、SerpApi（月250検索無料）。
