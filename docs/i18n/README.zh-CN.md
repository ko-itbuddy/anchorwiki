# KAG Wiki Harness

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | **简体中文** | [Español](README.es.md) | [Deutsch](README.de.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/kag-wiki-harness&type=Date)](https://star-history.com/#ko-itbuddy/kag-wiki-harness&Date)

一个**零 API 密钥、零向量数据库**的本地 **Cross-Git-Repo KAG Wiki Harness**，将多个 Git 仓库、Figma 单元画面/组件、Confluence Wiki、Jira 工单（`packs/jira-tickets`）与规范文档统一到六边形 SQLite FTS5 + 知识图谱中。所有外部单元均强制附带可点击的 **`origin_url` 原文链接** 与标准 Markdown 模板。

静态 Python 工具（`sync.py` / `answer.py`）检查 **Git 仓库与文档文件夹**的变化（零 AI 调用；`answer.py` 在回答前自动执行，默认 30 分钟内不重复；Figma、Confluence、Jira 用 `connect.py <name> sync` 更新），先输出标准化证据表（`AnswerPacket`），再由 AI 用最少 Token 进行解释。

- **交互式 Archify 图表**: [架构图](../diagrams/kag-architecture.html) · [12 表 ERD](../diagrams/kag-schema-erd.html)
- **文档**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Figma/Confluence/Jira 规范](../conventions.md) · [第三方许可证](../../THIRD_PARTY_LICENSES.md) · [贡献指南](../../CONTRIBUTING.md)

## 内置支持的内容与接入其他工具

开箱即可读取 Git 代码、文档、法规、论文和网页快照,并附带 Figma、Confluence、Jira 连接器。

本项目采用六边形架构:核心与外部工具通过固定接口(端口)对接。接入其他工具时,编写符合端口的适配器即可使用。端口定义在 `kagkit/ports/protocols.py`。目前仅有适配器文件还不够,注册用的文件也要修改。

1. **实现**:在 `kagkit/adapters/connectors/<name>.py` 中实现 `ConnectorPort`(`kind`, `parse_target`, `current_revision`, `list_units`, `sync_unit`)。
2. **注册**:添加到 `scripts/_wiring.py` 的 `make_connector` 和 `scripts/connect.py` 的名称列表。
3. **验证**:依次运行下面的命令,确认最后的回答带有原文链接。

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
uv run scripts/answer.py --kb kb-test "问题"
```

接入新工具需要改动的文件(已用虚拟连接器验证):

- `kagkit/adapters/connectors/<name>.py` (新文件)
- `scripts/_wiring.py`
- `scripts/connect.py`

若要把文档作为一种新的证据类型,还需实现 `EvidenceAdapter`。需要改动的文件:

- `kagkit/adapters/evidence/<name>_adapter.py` (新文件)
- `kagkit/domain/pack_schema.py`
- `scripts/_wiring.py`
- `packs/<pack>/evidence.toml`
- `packs/<pack>/extract.toml`

改动以上文件即可完成采集、构建和回答。但新的证据类型无法自动抽取条目。如需该工具专属的原文链接强制、文档模板、位置标记或同一原文核对,再修改 `kagkit/domain/design_unit.py`, `kagkit/domain/yaml_config.py`, `kagkit/domain/answer_schema.py`, `kagkit/application/connect_uc.py`。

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
