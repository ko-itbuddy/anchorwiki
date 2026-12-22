# KAG Wiki Harness

> [한국어](../../README.md) | [English](README.en.md) | **日本語** | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [Deutsch](README.de.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/kag-wiki-harness&type=Date)](https://star-history.com/#ko-itbuddy/kag-wiki-harness&Date)

**Cross-Git-Repo**（複数 Git リポジトリ）・**Figma 単位画面**・**Confluence Wiki**・**Jira チケット**・規定を 1 つの知識グラフに統合する、**API キー不要・ベクトル DB 不要**のローカル KAG Wiki ハーネスです。外部コネクタの全単位にクリック可能な **`origin_url`（元リンク）** と標準テンプレートを強制します。

静的 Python ツール（`sync.py` / `answer.py`）が **Git リポジトリと文書フォルダ**の変更を確認し（AI 呼び出し 0 回。`answer.py` は回答前に実行し、既定では 30 分以内に再実行しません。Figma・Confluence・Jira は `connect.py <name> sync` で更新します）、根拠表（`AnswerPacket`）を返した上で AI が最小トークンで解説します。

- **Archify 図**: [アーキテクチャ](../diagrams/kag-architecture.html) · [12 テーブル ERD](../diagrams/kag-schema-erd.html)
- **詳細文書**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Figma / Confluence / Jira 規約](../conventions.md) · [ライセンス一覧](../../THIRD_PARTY_LICENSES.md) · [コントリビューション](../../CONTRIBUTING.md)

## 標準で読めるものと、他のツールのつなぎ方

最初から読めるのは、Git のコード、文書、法令・規程、論文、Web ページの保存版です。Figma、Confluence、Jira のコネクタも入っています。

このプロジェクトはヘキサゴナル構成で、本体と外部ツールは決まった接続仕様(ポート)でつながります。他のツールは、その仕様に合うアダプタを作って使います。仕様は `kagkit/ports/protocols.py` にあります。現状ではアダプタのファイルだけでは足りず、登録するファイルの修正も必要です。

1. **作る**: `kagkit/adapters/connectors/<name>.py` に `ConnectorPort`(`kind`, `parse_target`, `current_revision`, `list_units`, `sync_unit`) を実装します。
2. **登録する**: `scripts/_wiring.py` の `make_connector` と `scripts/connect.py` の名前一覧に追加します。
3. **確認する**: 次のコマンドを順に実行し、最後の回答に原本リンクが出ることを確かめます。

```bash
uv run scripts/connect.py <name> parse-url <URL>
uv run scripts/init.py --pack packs/ui-design --kb kb-test
mkdir kb-test/units
uv run scripts/add_source.py ext units --kind design --kb kb-test
uv run scripts/connect.py <name> sync <URL> --kb kb-test --source ext
uv run scripts/fetch.py --kb kb-test
uv run scripts/ingest.py --source ext --kb kb-test
uv run scripts/extract.py --source ext --kb kb-test
uv run scripts/build.py --kb kb-test
uv run scripts/answer.py --kb kb-test "質問"
```

新しいツールをつなぐときに触るファイル(ダミーのコネクタで確認済み):

- `kagkit/adapters/connectors/<name>.py` (新規ファイル)
- `scripts/_wiring.py`
- `scripts/connect.py`

文書を新しい根拠の種類として扱うには、`EvidenceAdapter` も実装します。触るファイル:

- `kagkit/adapters/evidence/<name>_adapter.py` (新規ファイル)
- `kagkit/domain/pack_schema.py`
- `scripts/_wiring.py`
- `packs/<pack>/evidence.toml`
- `packs/<pack>/extract.toml`

上のファイルだけで取り込み・ビルド・回答まで動きます。ただし新しい根拠の種類では項目の自動抽出はできません。ツール専用の原本リンク必須化、文書テンプレート、位置の表記、同一原本の照合も必要なら `kagkit/domain/design_unit.py`, `kagkit/domain/yaml_config.py`, `kagkit/domain/answer_schema.py`, `kagkit/application/connect_uc.py` も修正します。

## ワンプロンプト導入
```text
https://github.com/ko-itbuddy/kag-wiki-harness を clone し、`uv run scripts/install.py --verify --print-modes` を実行して結果を日本語で教えてください。
```

## 5 つの運用モード
1. **プラグイン導入**: Claude Code / Codex / Antigravity / Gemini CLI 対応（`.claude-plugin/`・`plugins/kag-wiki-harness/`・`gemini-extension.json`）
2. **オーケストレーター協調**: `herdr-core` / `herdr` CLI / `orca` で別スペース運用（`scripts/collab.py`）
3. **`skillshare` 最小初期コンテキスト**: `.skillignore` プロファイル切替（`scripts/skill_share.py`）
4. **`context-mode` MCP 併用**: 大容量出力をコンテキスト外で分離（外部ツール、ELv2）
5. **ローカル Ollama モード**: `KAG_READER_BACKEND=ollama` で無料要約・キーワード抽出

## ロードマップ
- [ ] **Rust 製ネイティブ GUI ツール（`kag-wiki-gui`）**: マルチリポジトリ知識グラフ探索・画像+文書バンドル表示・ドリフト/レビュー受信箱

## ライセンス / License
**[MIT License with Anthropic Commercial Exception](../../LICENSE)** — 一般利用は MIT 無料。Anthropic, PBC および関連会社は別途有償ライセンス契約が必要です。
