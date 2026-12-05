# _automation — 医療ミス調査会 サイト自動更新ツール

WordPressを静的HTML化した本サイトに、**新しいニュース記事を既存と同じ体裁で追加**し、
**病院索引を全網羅で再生成**するための決定論スクリプト群です。生成はすべて Python 標準
ライブラリ（＋病院索引の五十音分類にのみ任意で `pykakasi`）で行い、外部APIは使いません。

## 設計
既存記事 `settlement/index.html` を「唯一の真実」とし、全ページ共通の定型ブロックを
`templates/` に抽出（`extract_partials.py`）。可変部分だけをコードで組み立てることで、
定型部分を**バイト単位で一致**させたまま新規ページを生成します。

## スクリプト
| スクリプト | 役割 |
|---|---|
| `extract_partials.py` | 既存記事から定型パーツ(head/nav/sidebar/footer等)を `templates/` へ抽出（初回のみ） |
| `sitelib.py` | 生成ロジック共通ライブラリ（記事ページ・一覧カード・ページ送り・JSON-LD 等） |
| `build_manifest.py` | 全記事を走査し `manifest.json`（重複判定・索引の情報源）を生成 |
| `generate_article.py` | 構造化JSON → 記事ページ(PC版 index.html)を生成、post_id採番 |
| `build_category.py` | 病院カテゴリページに新記事を反映。病院ページ（`hp-wrap`）と WordPress 由来の一覧は作り直さず、新記事のカードを日付順の位置に差し込む。このスクリプトが作った簡易一覧と新病院のページだけ作り直す。`--posts=<post_id>,...` で新記事を指定できる |
| `rebuild_listings.py` | トップ + page/N の一覧を非破壊シフトで再生成。カードは公開日時の新しい順（同時刻は今の順のまま）。入力と同じ post_id のカードが既にあれば、足さずに置き換える。地図（`class="simplemap"`）入りのカードがあるページにだけ、ページ末尾の Google Maps と simple-map の読み込みを置く（`--check`で回帰テスト） |
| `build_hospital_index.py` | 病院索引 `hospital-info/index.html` を全網羅で再生成。病院名の読みは pykakasi で付け、固有名詞で読み違えるものはスクリプト内の `READING_OVERRIDES`（カテゴリslug → ひらがな）で正す。新しい病院を足したら索引の読みを確かめ、誤っていれば表に足す |
| `build_sitemap.py` | `sitemap.xml` をルートに全網羅で再生成（manifest + 実在ページから）。ページの HTML を読み、noindex のものと canonical が自分以外を指すものは載せない。`<loc>` はページ自身の canonical |
| `check_links.py` | 全HTML/CSSのサイト内参照（画像・CSS・JS・リンク）を実体と突き合わせ、壊れ方の種類ごとに集計 |
| `fix_refs.py` | 上記のうち機械的に直せるものを一括修正（実体の無い `srcset` 候補の削除、`/<親>/<slug>` 形の記事リンクの書き換え）。冪等 |
| `remove_sidebar_widgets.py` | サイドバーから機能していない部品（WordPress が処理していた旧い検索欄・twitter・関連書籍・アンドロイド アプリ）を枠ごと外す。全ページとテンプレートが対象。冪等 |
| `build_search.py` | サイト内検索の索引 `search/search-index.json` と検索結果ページ `search/index.html` を再生成（`--check` で一致だけ確認） |
| `add_sidebar_search.py` | サイドバーの先頭にサイト内検索の入力欄を入れる。全ページとテンプレートが対象。冪等 |
| `fix_shared_markup.py` | 定型ブロックの不具合を既存ページで生成側と同じ形に揃える（`itemscope` の綴り、JSON-LD のパンくず名、一覧カードの画像リンクの alt）。冪等 |
| `build_popular.py` | サイドバーの「人気記事」を `popular.json`（載せる記事の slug、表示順）から作り、全ページとテンプレートへ同じ中身で埋め込む。見出し・日付は記事ページから、サムネイルは WordPress Popular Posts の 75x75 か記事のアイキャッチの 150x150 から。記事ページが無い slug があれば止まる。冪等（`--dry-run` で件数だけ） |
| `remove_dead_feeds.py` | 実体の無いフィードへのリンクを外す。`<head>` のコメントフィード・カテゴリのフィードの `rel="alternate"` と、サイトのフィードを Feedly で購読させる `<li>`（ヘッダーの RSS アイコン、記事下の「Feedly でフォローする」）。全ページとテンプレートが対象。冪等（`--dry-run` で件数だけ） |
| `remove_sns.py` | SNS（Facebook・X・Google+）の部品と共有バーを外す。`fb-root` と Facebook SDK、ヘッダーの SNS アイコン、ツイート・Google+ ボタン、共有バー（「共有:」、メールのボタンを含む。中身がバーだけのカテゴリページの見出しの下の枠も）、記事下の「SNSでもご購読できます。」欄、Facebook 埋め込みの読み込みとスタイル、共有バーのためだけの読み込み（`sharing.min.js` とその設定、共有数の設定、`social-logos.min.css`、共有ボタンのブロックのスタイル）、`twitter:site` などアカウントを指すメタタグ。`og:*` と `twitter:card` は残す。共有画面の写し（`Pshare=facebook.html` など）は記事への転送ページにする。全ページとテンプレートが対象。冪等（`--dry-run` で件数だけ） |
| `remove_post_author.py` | 記事の末尾の著者欄（`<aside class="post-author">`、仮のアイコンと「管理者」）を、手前の空行ごと外す。`<head>` の JSON-LD（`set_jsonld_organization.py` が扱う）と、本文の中の「管理者」は触らない。全ページが対象。冪等（`--dry-run` で件数だけ） |
| `set_jsonld_organization.py` | `<head>` の JSON-LD の「管理者」の Person を、サイトの組織のノード（`sitelib.ORGANIZATION`、名前「医療ミス調査会」、`url` はトップ）1つに置き換え、`author`・`publisher`・`creator`・`about` などの参照をその組織へ向ける。実体の無い著者ページ（`/author/fushigibana/`）を指す著者のノードも外す。JSON の書き方（WordPress の `\/` と日本語をエスケープした書き方、生成側の書き方）はブロックごとに元のままにし、再現できないブロックは触らずに止まる。全ページが対象。冪等（`--dry-run` で件数だけ） |
| `retire_amp.py` | AMP をやめる。全ページの `rel="amphtml"` を外し、AMP 文書（`<slug>/amp/`・`Pamp.html`）と、`rel="amphtml"` が指していた実体の無い `<slug>/amp/` を、正規ページへ `rel="canonical"` と即時の `meta refresh` で送る転送ページにする。冪等（`--dry-run` で件数だけ） |

## 手動での使い方（例）
```bash
pip install pykakasi                                    # 病院索引の五十音分類（任意）
python3 _automation/build_manifest.py
python3 _automation/generate_article.py article.json    # → _generated.json も出力
python3 _automation/build_manifest.py
python3 _automation/build_category.py
python3 _automation/rebuild_listings.py
python3 _automation/build_hospital_index.py
python3 _automation/build_sitemap.py
python3 _automation/build_search.py
```

## 回帰テスト
```bash
python3 _automation/rebuild_listings.py --check   # 新規0件で全ページがバイト一致すればOK
python3 _automation/build_search.py --check       # 検索の索引と結果ページが記事・テンプレートと揃っていればOK
python3 _automation/retire_amp.py --dry-run       # AMP の名残（rel=amphtml・AMP 文書）が 0 件ならOK
python3 _automation/build_popular.py --dry-run    # 全ページの人気記事が popular.json と揃っていれば 0 件
python3 _automation/remove_dead_feeds.py --dry-run  # 実体の無いフィードへのリンクが 0 件ならOK
python3 _automation/remove_sns.py --dry-run       # SNS のボタン・リンク・埋め込みが 0 件ならOK
python3 _automation/remove_post_author.py --dry-run  # 記事の末尾の著者欄（「管理者」）が 0 件ならOK
python3 _automation/set_jsonld_organization.py --dry-run  # JSON-LD の著者・発行者の「管理者」が 0 件ならOK
python3 _automation/check_links.py                # 参照切れの集計（--strict で1件でもあれば終了コード1）
```

## 週次自動更新
クラウド定期実行の手順は `PLAYBOOK.md` を参照。

## 既知の事項
- サイト内URLは `www.malpractice-committee.tech.server-on.net`（MyDNS無料ドメイン）で焼き込み。
  新規ページもこれに合わせる。独自ドメイン移行時は別途URL正規化が必要。
- ページ送りは元から page/11・page/12 が欠番（到達不能記事あり）。番号体系はURL温存のため触らない。
- AdSense は無料ドメインでは所有権認証不可のため無効。生成ページにはコメント雛形のみ仕込み済み
  （`sitelib.ADSENSE_HEAD`）。独自ドメイン整備後に有効化可能。
- サイドバーの部品は「サイト内検索」「医療ミス調査会」「人気記事」の3つ。Amazonアフィリエイト(mitsuwo-22)の
  「関連書籍」枠は配信元が応答しなくなったため、他の機能していない部品と合わせて外した。
- 「人気記事」は閲覧数を数えていない。静的配信では実行時に数えられず、GA4 のページ別の数字は
  公開リポジトリに置かない（`.gitignore` の `.site-ops/`）ので、載せる記事は `popular.json` に手で書く。
  リストは WordPress Popular Posts の最後の集計の上位 10 本を当時の順位のまま載せたもの（記事ページの
  無い1本だけ次点で埋めた）。
  GA4 を見て入れ替えるときは `popular.json` を書き換えて `build_popular.py` を実行する。
- サイト内検索はブラウザ側だけで動く。索引は記事の本文をそのまま持つ JSON で、`search/search.js` が
  部分一致で探す。日本語は分かち書きされないので、語に区切る方式を採っていない
  （比較は `docs/IMPROVEMENTS.md`）。外部のライブラリやビルドは要らない。
