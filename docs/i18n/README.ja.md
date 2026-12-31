<img src="../assets/banner.svg" alt="AnchorWiki: すべての回答に根拠を付ける" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | **日本語** | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [Deutsch](README.de.md) · [ドキュメントサイト](https://ko-itbuddy.github.io/anchorwiki/ja/)

AI エージェントは会話がリセット・要約されるたびに昨日の決定を忘れ、似た名前を推測でつなぎ、同じミスで一晩中トークンを消費します。手書きの Wiki はコード変更の翌日から古くなり、クラウド AI コード Wiki には非公開リポジトリを上げにくいのが現実です。

**AnchorWiki** は、**ローカルの静的解析で複数リポジトリのコード・文書・チケット・画面・作業日誌をつなぎ、すべての回答に `ファイル:行番号・コミットハッシュ` を付けるローカルKAG（知識拡張生成）・ハルシネーション抑制グラウンディング ナレッジベース**です。サーバーもベクトル DB も必須 API キーもありません（オプションの低コスト Jev 分類器は既定で公開 Wiki のみ有効で、個人の非公開 Wiki はユーザーが明示的に許可した場合のみ、社内 Wiki は `deny_kbs` で最優先ブロックできます）。未確認の項目には `미확인`（未確認）と記します。

## 60 秒で開始 — 自動インストール・アップデート・クリーン削除（Claude Code · Codex · Antigravity）

1 行インストールを実行すると `anc` CLI の導入と同時に、この端末で初期化済みの **Claude Code (`claude`)、Codex CLI (`codex`)、Antigravity (`agy`)** を自動検出し、**15 個のスキル・5 個のフック・サブエージェント・指示文**を一括設定します（Codex は初回に `/hooks` で 1 回許可し、各 AI ツールを再起動してください）。

```sh
# macOS / Linux 自動インストール（CLI + Claude Code・Codex・Antigravity プラグイン・スキル・フック自動設定）
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh

# Windows (PowerShell) 自動インストール
irm https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.ps1 | iex

# パーサーパッケージを 1 回準備
anc install parsers --yes
```

導入後は次の 3 コマンドで全 AI ツールのプラグイン・スキル・フックをまとめて管理できます。

```sh
anc self plugins --yes        # 検出した AI ツール(claude・codex・agy)のプラグイン・スキル・フックを同期
anc self update               # CLI + 全 AI ツールのプラグイン・フック・Wiki pre-push フックをまとめて更新
anc self uninstall --dry-run  # 削除対象と保護される Wiki(KB)・作業日誌・GitHub データを事前確認（--yes で削除）
```

**AI にそのまま頼む（コピー＆ペースト）**

| やりたいこと | AI に送るプロンプト |
|---|---|
| **自動インストール・設定** | `macOS/Linux なら "curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh \| sh"、Windows なら "irm https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.ps1 \| iex" を実行して AnchorWiki と AI ツール(Claude Code, Codex, Antigravity)のプラグイン・スキル・フックを自動設定し、"anc install parsers --yes" と "anc doctor --no-lsp" の結果を教えてください。` |
| **アップデート** | `"anc self update" と "anc doctor --no-lsp" を実行して AnchorWiki と全 AI ツール(Claude Code, Codex, Antigravity)のプラグイン・スキル・フックを最新版に揃え、終了コードと結果を教えてください。` |
| **クリーン削除** | `まず "anc self uninstall --dry-run" で削除対象とそのまま保護される Wiki(KB)・作業日誌・GitHub データを表示し、私が確認してから "anc self uninstall --yes" で削除してください。` |

<details>
<summary><b>プラグインのみ手動で個別に導入する場合</b></summary>

```sh
# Claude Code
claude plugin marketplace add ko-itbuddy/anchorwiki
claude plugin install anchorwiki@anchorwiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/anchorwiki
codex plugin add anchorwiki@anchorwiki-marketplace

# Antigravity (agy) / Gemini CLI（展開済みフォルダー）
agy plugin install <folder>
gemini extensions install <folder>
```

</details>

詳しくは [インストール・アップデート・削除ガイド（英語）](../guide/en/install.md#install-as-an-ai-plugin) と [フック・スキル・プロンプトガイド（英語）](../guide/en/hooks-and-prompts.md) を参照してください。

**2 つの使い方**

| | 開き方 | 使う場面 |
|---|---|---|
| 共同作業セッション | `anc claude` / `anc codex` / `anc agy` | Wiki を作る、直す、レビューするとき |
| プラグイン | 作業中のフォルダーで AI ツールをいつもどおり起動 | 自分のコードで作業しながら Wiki に質問したり記録したりするとき |

共同作業セッションについては [AnchorWiki フォルダーで AI ツールを開く（英語）](../guide/en/open-ai.md) を参照してください。

<details>
<summary><b>AI なしでショップサンプルを試す（5 分）</b></summary>

```sh
git clone https://github.com/ko-itbuddy/anchorwiki.git
cd anchorwiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

`examples/shop` は韓国語の架空ショップです（質問の意味:「返金可能期間はどこでチェックしている？」）。`answer.py` は AI を使わず、**1. 要約 / 2. 根拠表 / 3. 関係経路 / 4. 原文抜粋 / 5. 未確認・注意** の 5 部構成で出力します。AI はその信頼度表示（`[confirmed:model]`・`[heuristic:미확인]`）と `ファイル:行・コミット` をそのまま保持して回答します。

</details>

## 強み 1 · 画面からテーブルまでの根拠・影響追跡・Wiki 間リンク

```sh
anc answer "check_refund_window 지우면 어디가 깨져?"
anc answer "orders 테이블 바꾸면 뭐 봐야 해?"
anc map --follow orders.receiver_name
anc answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
anc answer --every-kb "환불 규정이 뭐야?"
anc link add rule.refund_api team-docs rule.refund_policy --rel refers_to
```

- **画面 → API → 関数 → DB テーブル:** 各ホップにファイル・行・コミットを固定して追跡します（ハイブリッド検索／静的グラフ走査）。
- **直接の関係と入口（`1a`）**。最初のホップで直接つながるすべての関係と、対象につながる画面・API・ジョブの入口を表示します。
- **マルチホップ影響（`1b`）・`CRUD`・`NULL` 伝播（`1c`):** 変更前に影響するリポジトリ間影響グラフ（波及範囲: 画面・API・ジョブ・キュー）と空値の経路を特定します。
- **影響の可視化**。`impact-report` スキルと `anc mark_diagram`、`anc mark_screen` で影響マップと画面変更を HTML/SVG に描画します。[影響レポートの形式（韓国語）](../impact-report-format.md)
- **v0.9.5 の静的解析の拡充**。Java の Lombok・ラムダ・メソッド参照（`Class::method`）、独自の `NamingStrategy`、JPA の `cascade`・`orphanRemoval`、インターフェースのない MyBatis XML と `SqlSession`、Laravel の `Facade`（`getFacadeAccessor`）、Python の基底クラスの `@property` と依存性注入、複数のソースで共有する DB の `group` に対応します。ルート解析では `.tsx` のテンプレートリテラル、Spring の `profiles.group`・`include`、Express の `export namespace`、環境変数による `baseURL` にも対応します。
- **推測禁止と SHA-256 変更検知（`4b`):** 似た名前ではつながず、未接続は `gap` として残します。原本が変わると AI 呼び出し 0 回で静的ドリフト検知により旧・新を並べて表示します。
- **Wiki 間リンク（`anc link`):** 原文をコピーせず `kb.id` で `refers_to` / `same_as` を管理し、`C20_links` で `same`・`changed`・`gone`・`unchecked` を監視します。GitHub・GitLab が混在しても同名衝突は `--as` で回避できます。
- **外部連携とプライバシー:** Figma・Confluence・Jira と連携可能。プログラム本体はコードを外部へ送信せず、AI エージェント利用時のみ各サービスの規約に従います。
- **オプションのキーワード分類・自動化（Jev / `anc words --auto`, 既定オフ）:** 索引・質問・影響追跡・変更検知・点検は API キーなしでローカル完結します。`use = "jev"`（`anc words --ask`）と読み取り専用 AI CLI 自動化（`auto_cli = "codex" | "agy"`, `anc words --auto`）は既定で **公開（`public`）Wiki のみ**有効で、個人の非公開 Wiki は保護設定 `keyword-chooser.toml` で `allow_private = true` または `allow_kbs` を明示したときのみ利用でき、`deny_kbs` が最優先でブロックします（詳細: [Jev 分類器（韓国語）][reference-선택형-키워드-분류기-jev]）。 Jev が有効なら、モデルを呼び出す前に `anc words --jev` を実行します。社内の TLS 検査環境では `ca_file` を設定し、`anc doctor` で接続を確認します。
- **分野・除外フィルター、実行ステータス、クリーン削除:** `anc query` / `anc answer` で `--category` / `--only`・`--exclude-category`・`--exclude-source` により範囲を絞り込めます。プラグインフックが `SessionStart` バナーと `anc` / `kb-*` の状態・所要時間を表示し、`anc self uninstall --dry-run` は Wiki・作業日誌・GitHub データを一切削除しません。

## 強み 2 · 間違った方向で一晩溶かさない自己改善ループ（`anc log`）

**間違った方向で一晩かけて 10 万トークンを無駄にするより、作業前に教訓を読んで正しい道を確認するほうが安く確実です。**

| 教訓なしで作業するとき | `anc log` 自己改善ループ併用時 |
|---|---|
| 1. トークン節約のため過去の教訓を読まず着手 | 1. 編集前に `anc log lessons --files <対象>` を実行 |
| 2. 先週と同じ環境・例外の罠を踏む | 2. **対象ファイルに関係する教訓だけを原文のまま全文** 注入 |
| 3. 誤った仮説で一晩回して手戻り | 3. 最初のターンから正しい方向で進行 |

**4 つの CLI の自動取得フック**が、Claude Code、Codex、Antigravity、Gemini CLI に関連する教訓を再投入します。`SessionStart` はコンテキストの圧縮・クリア後に復元し、新しいプロンプトでは単語で照合し、`PreToolUse` または `BeforeTool` は編集前に対象ファイルの教訓を取得します。現在のクローンからプロジェクトの範囲を自動で判断し、1 回につき **最大 50 件・24,000 文字**を表示します。

```sh
anc log learn "重複 Webhook で二重課金された" "最初に冪等キーを検査する" \
  --project pay --when "決済 Webhook 修正時" --files src/pay/webhook.py
anc log lessons --files src/pay/webhook.py
anc log add done "[pay] タイムアウト再試行ルールを整理"
anc log ask --when 7d
anc log share <id> --to @team-lessons
```

修正指示や再発した失敗を自動記録し、書いたセッション自身では確定できない独立レビュー・コード変更後の鮮度警告を備えています。ユーザーが書いた、または確定した教訓は、本人の言葉なしには覆されません（`--corrects` と `--said`）。詳細: [作業日誌と教訓（英語）](../guide/en/work-log.md)

## 他ツールとの比較

| 項目 | 手動チーム Wiki<br>(Notion / Confluence) | クラウド AI Wiki<br>(DeepWiki 系) | ベクトル RAG<br>(埋め込み DB) | ローカル Markdown<br>(`CLAUDE.md` / Obsidian) | **AnchorWiki**<br>(静的 KAG + Git SQL) |
|---|---|---|---|---|---|
| **実行場所・機密性** | クラウド | 外部アップロード要 | 埋め込み API・DB | ローカル | **100% ローカル**（サーバー・API キー 0） |
| **画面→API→DB 追跡** | 手描き | AI 文章要約 | 類似チャンクのみ | なし | **マルチホップ・`CRUD`・`NULL` 静的確定** |
| **根拠・幻覚対策** | 手動リンク | 推測混在あり | 「付近」チャンク | プロンプト依存 | **`ファイル:行・コミット` + `미확인`/`gap`** |
| **翌日の鮮度** | すぐ陳腐化 | 再索引まで旧版 | 新旧混在 | 手動修正まで旧版 | **AI 0 回 SHA-256 比較** |
| **複数 Repo・チケット** | 分断 | 単一 Repo 中心 | コード中心 | フォルダーメモ | **複数 Git + Figma・Confluence・Jira** |
| **教訓・自己改善**（エピソード・手続き記憶） | 手動整理 | なし | なし | 肥大化で高コスト | **`anc log lessons` 該当する教訓を全文表示、未表示の件数も明示＋ドリフト警告** |

**正直な向き・不向き:** 複数リポジトリと仕様・決定を毎日正確に検証するチーム向けです。非エンジニア向けの長文ポータルは Notion/Confluence、公開 OSS の素早い把握はクラウド AI Wiki が快適です。未対応言語や動的 SQL は `gap` / `unknown` のまま残します。

## 目的別ガイド

1. [チーム KB 開始](../guide/en/start-a-team-kb.md) · 2. [リポジトリ接続・マップ](../guide/en/connect-repositories.md) · 3. [ギャップ埋め](../guide/en/fill-gaps.md) · 4. [質問する](../guide/en/ask.md) · 5. [変更後の同期](../guide/en/update.md)
6. [バッジの読み方](../guide/en/badges.md) · 7. [他ツールから移行](../guide/en/import-items.md) · 8. [分割か統合か](../guide/en/one-wiki-or-many.md)
9. [作業日誌と教訓](../guide/en/work-log.md) · 10. [Git サービス別セキュリティ](../guide/en/company-security.md) · 11. [大容量ファイル (git-annex・S3・NCP・Drive)](../guide/en/large-files.md) · 12. [フック・スキル・プロンプトガイド（英語）](../guide/en/hooks-and-prompts.md)

<details>
<summary><b>必要環境・言語サーバー・検証範囲</b></summary>

- 基本: Git, uv, Python 3.11+。マップ作成時は `anc install <name> --yes` で言語サーバーを取得。
- 対応: `typescript` (Node 20+), `java` / `spring` (Java 21+), `php` (PHP 8.2+, Windows はパーサーのみ), `vue`, `angular`, `python`, `csharp` (.NET 10+), `luau` (Roblox / `luau-lsp` 1.71.0)。
- 公開実コード検証: TS/Angular → Spring/Laravel、FastAPI/NestJS/Express、Java/Laravel/Python テーブルアクセス、MySQL/PostgreSQL DDL。テーブル接続 251 件誤り 0、ギャップ 53/57 誤り 0（4 保留）、故意の誤り 10 件中確定 0（小標本）。Kotlin/Go・動的 SQL は未対応。

</details>

<details>
<summary><b>困ったとき（終了コード 4・社内証明書・Windows UTF-8）</b></summary>

- **終了コード `4`:** リモート確認不可で停止しています。接続確認、または初回信頼確認（[参考（韓国語）][reference-처음-여는-폴더와-받은-kb]）。
- **`UnknownIssuer`:** 社内プロキシ環境では `UV_SYSTEM_CERTS=1`、`anc install parsers --yes --system-certificates`、`SSL_CERT_FILE` / `NODE_EXTRA_CA_CERTS` を指定してください。
- **Windows PowerShell 文字化け:** `[Console]::OutputEncoding = [Text.Encoding]::UTF8` を実行します。
- **保存形式:** 正本は Git 共有の分割 `dumps/*.sql`（`sqldump-6`, JSON 列ゼロ）テキストで、検索用 `kb.db`（SQLite）は各端末で再構築します。すべての参照はヘキサゴナル `StorePort` を経由し、ドメイン・アプリケーション層を変更せずに外部 RDBMS アダプターへ差し替えられます。原文全体は Git に含めません。

</details>

## 免責・ライセンス

現状有姿で提供されます（[SECURITY.md](../../SECURITY.md)）。ライセンスは **[Elastic License 2.0](../../LICENSE)** です（社内利用・変更・再配布無料、ホスティング提供と Anthropic, PBC および関連会社は有償ライセンスが必要 · [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)）。

[reference-선택형-키워드-분류기-jev]: https://github.com/ko-itbuddy/anchorwiki/blob/main/docs/reference.md#선택형-키워드-분류기-jev
[reference-처음-여는-폴더와-받은-kb]: https://github.com/ko-itbuddy/anchorwiki/blob/main/docs/reference.md#처음-여는-폴더와-받은-kb
