# KAG Wiki Harness

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | **简体中文** | [Español](README.es.md) | [Deutsch](README.de.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/kag-wiki-harness&type=Date)](https://star-history.com/#ko-itbuddy/kag-wiki-harness&Date)

一个**零 API 密钥、零向量数据库**的本地 **Cross-Git-Repo KAG Wiki Harness**，将多个 Git 仓库、Figma 单元画面/组件、Confluence Wiki、Jira 工单（`packs/jira-tickets`）与规范文档统一到六边形 SQLite FTS5 + 知识图谱中。所有外部单元均强制附带可点击的 **`origin_url` 原文链接** 与标准 Markdown 模板。

静态 Python 工具（`sync.py` / `answer.py`）在读写前自动校验 **Git Commit Hash 与文档版本**（零 AI 调用），先输出标准化证据表（`AnswerPacket`），再由 AI 用最少 Token 进行解释。

- **交互式 Archify 图表**: [架构图](../diagrams/kag-architecture.html) · [12 表 ERD](../diagrams/kag-schema-erd.html)
- **文档**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Figma/Confluence/Jira 规范](../conventions.md) · [第三方许可证](../../THIRD_PARTY_LICENSES.md) · [贡献指南](../../CONTRIBUTING.md)

## 一句提示词安装
```text
请 clone https://github.com/ko-itbuddy/kag-wiki-harness 并运行 `uv run scripts/install.py --verify --print-modes`，用中文汇报结果。
```

## 5 种运行方式
1. **插件安装**: 支持 Claude Code / Codex CLI / Antigravity / Gemini CLI
2. **多空间编排协作**: 自动探测 `herdr-core` / `herdr` CLI / `orca`（`scripts/collab.py`）
3. **`skillshare` 最小初始上下文**: 通过 `.skillignore` 切换技能配置（`scripts/skill_share.py`）
4. **`context-mode` MCP 协作**: 隔离大体积输出（外部可选工具，ELv2 许可）
5. **本地免费 Ollama**: `KAG_READER_BACKEND=ollama`

## 路线图 (Agenda)
- [ ] **基于 Rust 的原生 GUI 工具（`kag-wiki-gui`）**: 多仓库知识图谱浏览器、图文包查看器、漂移与独立审核收件箱

## 许可证
**[MIT License with Anthropic Commercial Exception](../../LICENSE)**（普通用户免费 MIT；Anthropic, PBC 及其关联方须另行签署付费商业许可）。
