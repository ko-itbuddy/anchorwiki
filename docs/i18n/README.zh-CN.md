<img src="../assets/banner.svg" alt="AnchorWiki: 每个回答都附有出处" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | **简体中文** | [Español](README.es.md) | [Deutsch](README.de.md)

AnchorWiki 是一个**零 API 密钥、零向量数据库**的本地 **Cross-Git-Repo KAG 工具**，将多个 Git 仓库、Figma 单元画面/组件、Confluence Wiki、Jira 工单（`packs/jira-tickets`）与规范文档汇集到同一个六边形 SQLite FTS5 + 知识图谱中，可一起检索。所有外部单元均强制附带可点击的 **`origin_url` 原文链接** 与标准 Markdown 模板。只有当分析器确认了目标时才创建调用关系，且仅限同一个源仓库内；目前还没有跨仓库调用，也没有 HTTP、队列或数据表的连接。

静态 Python 工具（`sync.py` / `answer.py`）检查 **Git 仓库与文档文件夹**的变化（零 AI 调用；`answer.py` 在回答前自动执行，位于与 KB 不同、带 `origin` 远程的 Git 仓库中的来源，每个命令都会先 fetch 并读取远程最新状态，无法跳过（无法访问时退出码 4；未提交或未推送的改动不会被读取）；与 KB 同一仓库的来源（离线读取本地 checkout，KB 落后于上游时给出警告）和没有 `origin` 的来源默认 30 分钟内不重复检查；Figma、Confluence、Jira 用 `connect.py <name> sync` 更新），先输出标准化证据表（`AnswerPacket`），再由 AI 用最少 Token 进行解释。 `answer.py` 和 `query.py` 从不写入转储文件；已更改或删除的原文不会出现在结果表中（`--include-stale` 可带标记显示）。

- **交互式 Archify 图表**: [架构图](../diagrams/kag-architecture.html) · [12 表 ERD](../diagrams/kag-schema-erd.html)
- **文档**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Figma/Confluence/Jira 规范](../conventions.md) · [第三方许可证](../../THIRD_PARTY_LICENSES.md) · [贡献指南](../../CONTRIBUTING.md)

## 跨智能体 (Cross-AI)

一个知识库，可在 Claude Code、Codex CLI、Antigravity 和 Gemini CLI 中使用。
无论从哪个工具提问，都由同一套 Python 脚本查询知识库并附上出处；解释的措辞可能不同。
各智能体的配置都从唯一的 `agent-src/` 生成。

| 智能体 | 安装: 打开 clone 的仓库时读取的文件 · 插件文件 |
|---|---|
| Claude Code | clone: `CLAUDE.md` · `.claude/` · 插件 `.claude-plugin/marketplace.json` |
| Codex CLI | clone: `AGENTS.md` · `.codex/` · `.agents/skills/` · 插件 `.claude-plugin/marketplace.json` |
| Antigravity (`agy`) | clone: `.agents/` · 插件 `plugins/anchorwiki/` |
| Gemini CLI | clone: `GEMINI.md` · `.gemini/` · 插件 `gemini-extension.json` |

## 为什么做 AnchorWiki

RAG 常常拿来看似相似的片段,然后编得像模像样。把资料整个塞进去的 CAG,资料越多费用也越高。辛苦收集的知识没有固定格式就被保存下来,我也不喜欢。

寻找办法的结果就是 KAG(知识增强生成)。知识必须符合固定格式才能保存,回答会附上说法的出处。未经确认的内容标为“미확인”(未确认)。

工作先由静态分析工具完成。它用 Git 哈希等分辨出变化的部分,找好需要的内容,AI 读取这些结果再作说明。我想尽可能不断减少 AI 使用的 Token。目前代码分析只支持 Python(其他语言还没有提取器)。

### [从 KAG 借鉴的内容](https://arxiv.org/abs/2409.13731)

- **三层知识:** 通过审核的事实、尚未确认的事实、原文片段分开存放。
- **连接知识与原文:** 从事实直达原文,从原文直达事实。
- **对齐用语:** 把意思相同的其他说法登记好,就会一起查找。
- **分步查找:** 定好检索顺序后,程序照此执行;如果不够,AI 最多重新规划 3 次。

向量检索、专用规划模型、PageRank 式排序没有引入。

## 内置支持的内容与接入其他工具

开箱即可读取 Git 代码(Python)、文档、法规、论文和网页快照,并附带 Figma、Confluence、Jira 连接器。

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
请 clone https://github.com/ko-itbuddy/anchorwiki 并运行 `uv run scripts/install.py --verify --print-modes`，用中文汇报结果。
```

## 5 种运行方式
1. **插件安装**
2. **多空间编排协作**: 自动探测 `herdr-core` / `herdr` CLI / `orca`（`scripts/collab.py`）
3. **`skillshare` 最小初始上下文**: 通过 `.skillignore` 切换技能配置（`scripts/skill_share.py`）
4. **`context-mode` MCP 协作**: 隔离大体积输出（外部可选工具，ELv2 许可）
5. **本地免费 Ollama**: `KAG_READER_BACKEND=ollama`

## 路线图 (Agenda)
- [ ] **基于 Rust 的原生 GUI 工具（`anchorwiki-gui`）**: 多仓库知识图谱浏览器、图文包查看器、漂移与独立审核收件箱

## 许可证
**[MIT License with Anthropic Commercial Exception](../../LICENSE)**（普通用户免费 MIT；Anthropic, PBC 及其关联方须另行签署付费商业许可）。

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
