# KAG Wiki Harness

> [한국어](../../README.md) | [English](README.en.md) | **日本語** | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [Deutsch](README.de.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/kag-wiki-harness&type=Date)](https://star-history.com/#ko-itbuddy/kag-wiki-harness&Date)

**Cross-Git-Repo**（複数 Git リポジトリ）・**Figma 単位画面**・**Confluence Wiki**・**Jira チケット**・規定を 1 つの知識グラフに統合する、**API キー不要・ベクトル DB 不要**のローカル KAG Wiki ハーネスです。外部コネクタの全単位にクリック可能な **`origin_url`（元リンク）** と標準テンプレートを強制します。

静的 Python ツール（`sync.py` / `answer.py`）が **Git コミットハッシュと文書リビジョン**を読み書き前に確認し（AI 呼び出し 0 回）、根拠表（`AnswerPacket`）を返した上で AI が最小トークンで解説します。

- **Archify 図**: [アーキテクチャ](../diagrams/kag-architecture.html) · [12 テーブル ERD](../diagrams/kag-schema-erd.html)
- **詳細文書**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Figma / Confluence / Jira 規約](../conventions.md) · [ライセンス一覧](../../THIRD_PARTY_LICENSES.md) · [コントリビューション](../../CONTRIBUTING.md)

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
