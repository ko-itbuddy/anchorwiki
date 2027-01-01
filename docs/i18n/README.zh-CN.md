<img src="../assets/banner.svg" alt="谁在没有出处的情况下发言？" width="100%">

# Gungye Wiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | **简体中文** | [Español](README.es.md) | [Deutsch](README.de.md) · [文档站点](https://ko-itbuddy.github.io/gungye-wiki/zh-CN/)

> **谁在没有出处的情况下发言？**

核实的事实附上出处，缺乏依据的推测标为 `heuristic`。

AI 智能体每次重置或压缩对话都会忘记昨天的决定，把相似名称猜成错误关联，并在重复踩坑中整夜烧掉令牌。人工维护的 Wiki 改完代码第二天就过时，而云端 AI 代码 Wiki 又难以放心上传私有仓库。

**Gungye Wiki** 是一个 **100% 本地运行的 KAG（知识增强生成）知识库（防幻觉锚定）：通过静态分析打通多仓库代码、政策文档、工单、界面与工作日志，并把每个回答钉死在 `文件:行号` 与提交哈希上**。无需服务器、向量数据库或必需 API 密钥（可选的低成本 Jev 分类器默认仅对公开 Wiki 启用；个人私有 Wiki 需用户显式开启，企业 Wiki 可通过 `deny_kbs` 最高优先级拦截）。未验证的内容统一标记为 `미확인`（未确认）。

<!-- release-overview:start -->
## 四步查证

1. **「谁没给出处就敢说这是事实？」** `gye answer` 为核实的事实附上文件、行号和提交。
2. **「这回答里满是妖魔，尽是幻觉和猜测！」** 缺乏依据的说法标为 `heuristic`（未核实）。
3. **「朕用观心术 gye check 一看，原来的代码已经变了！」** `gye check` 将记录中的提交 SHA 与当前源文件对照，找出变化。
4. **「休把自己的说法封作事实，召独立核验员来！」** 独立核验员先对照原文尝试反驳，再决定是否提升为事实。

## 0.10.0 迁移和 CLI 安装

`anc` 已停用，没有兼容 shim，请使用 `gye`。`gye setup` 只自动删除带有 `LEGACY_SHIM_MARK` 的旧 `~/.local/bin/anc`（Windows 为 `anc.cmd`），保留其他程序的同名命令。如果旧配置目录存在而新目录不存在，会提示只复制实际存在的配置文件到 `~/.config/gungye-wiki/`。新目录权限应为 700，文件权限应为 600。仓库为 `ko-itbuddy/gungye-wiki`，Python 包为 `gungye_wiki/`，环境变量前缀为 `GUNGYE_WIKI_*`，命令为 `gye`。`kb.toml`、`kag.yaml` 和 `sqldump-6` 可继续使用。

请保留旧程序，直到每个维基的推送检查都完成迁移和验证。请重新关联原有工作日志，并重新安装所需的语言服务器。共享维基等情形的步骤见[升级指南](../guide/en/update.md#from-095-to-0100)。

按系统和包管理器选择一条安装命令。

npm 优先运行 PATH 中已有的 `gye`。如果找不到 `gye`，npm 会使用 `uvx`，因此需要安装 uv。

```sh
uv tool install gungye-wiki
pipx install gungye-wiki
npm i -g gungye-wiki
npx gungye-wiki --version
brew install ko-itbuddy/tap/gungye-wiki
scoop bucket add gungye-wiki https://github.com/ko-itbuddy/scoop-bucket && scoop install gungye-wiki
```

软件包收录到社区目录后即可通过 WinGet 安装。请在 [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575) 查看进度。

```sh
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

```powershell
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
```

## v0.10.0 的变化

- **第一批。** 读取多处代码、Java Lombok、查看已反驳的引文、未克隆仓库的关系边、Lua/Luau（`luau-lsp`）、Roblox 适配器、`.hwp` 与 `.apkg`、macOS 原生 Git。
- **第二批。** 可选 Rust 加速器 `gungye_wiki_rs`、可用 Git 合并的压缩转储 `sqldump-6`、`init --ci` 轻量检查、离线与手动同步、`cache stats` 和 `cache prune`、`words --export`、仅本地提交警告（C8）。完善 Roblox 和 Unity 6 适配器，支持已取代的决定、指南优先搜索、服务端模板路由和可作证据的注释行。
- **第三批。** `LazySourceCache` 按需打开来源，部分来源不可读时仍可回答（#567）。新增 `job`、`topic`、消息代理、中间件、SQL 例程和 ORM DDL 关系，加入 `packs/marketing`、`ops_facts`、只读 Jira/Confluence MCP、Amplitude 和 Braze（#568、#135、#182）。
- **第三批 · 搜索与协作。** 分组搜索词（#51）、技能与经验冲突检测、工作流节点和五个新技能（共 20 个公开技能，#107、#570、#294、#342）、context-pack 交接、规范 JSON 分页、可解析 `former_name` 的 `--after` 游标（#105、#138）、配套工具 SemVer 2.0.0 诊断（#130）、打包和卸载修复（#96、#220）、Rust 原生人工审查窗口（#275）。
<!-- release-overview:end -->

## 60 秒上手 — 自动安装 · 更新 · 干净卸载（Claude Code · Codex · Antigravity）

执行一行安装命令即可同时安装 `gye` CLI，并自动检测本机已初始化的 **Claude Code（`claude`）、Codex CLI（`codex`）、Antigravity（`agy`）**，一次性配置 **20 个技能 · 5 个钩子 · 子代理 · 指令文件**（Codex 首次安装后需在 `/hooks` 中批准一次，然后重启各 AI 工具）。

```sh
# macOS / Linux 自动安装（CLI + Claude Code · Codex · Antigravity 插件·技能·钩子）
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh

# Windows (PowerShell) 自动安装
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex

# 一次性准备解析器依赖
gye install parsers --yes
```

安装后可用以下三条命令统一管理所有 AI 工具的插件、技能与钩子：

```sh
gye self plugins --yes        # 检测并同步 claude·codex·agy 的插件·技能·钩子
gye self update               # 一次性更新 CLI + 全部 AI 工具插件·钩子·Wiki pre-push 钩子
gye self uninstall --dry-run  # 预览将删除的程序·插件·钩子与保留的 Wiki(KB)·日志·GitHub 数据（加 --yes 删除）
```

**直接复制发给 AI**

| 目标 | 发送给 AI 的指令 |
|---|---|
| **自动安装与配置** | `macOS/Linux 执行 "curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh \| sh"，Windows 执行 "irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 \| iex"，自动配置 Gungye Wiki 与 Claude Code、Codex、Antigravity 的插件、技能与钩子，然后执行 "gye install parsers --yes" 与 "gye doctor --no-lsp" 并汇报结果。` |
| **全部更新** | `执行 "gye self update" 和 "gye doctor --no-lsp"，把 Gungye Wiki 与所有已安装 AI 工具（Claude Code、Codex、Antigravity）的插件、技能与钩子更新到最新版本，并汇报退出码。` |
| **干净卸载** | `先执行 "gye self uninstall --dry-run" 列出将被删除的程序·插件·钩子以及保留的 Wiki(KB)·工作日志·GitHub 数据，等我确认后再执行 "gye self uninstall --yes" 干净卸载。` |

<details>
<summary><b>仅手动逐个安装插件</b></summary>

```sh
# Claude Code
claude plugin marketplace add ko-itbuddy/gungye-wiki
claude plugin install gungye-wiki@gungye-wiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/gungye-wiki
codex plugin add gungye-wiki@gungye-wiki-marketplace

# Antigravity (agy) / Gemini CLI（解压后的目录路径）
agy plugin install <folder>
gemini extensions install <folder>
```

</details>

详见 [安装·更新·卸载指南（英文）](../guide/en/install.md#install-as-an-ai-plugin) 与 [钩子·技能与提示词指南（英文）](../guide/en/hooks-and-prompts.md)。

**两种使用方式**

| | 打开方式 | 适用场景 |
|---|---|---|
| 协作会话 | `gye claude` / `gye codex` / `gye agy` | 创建、修改或审阅 Wiki 时 |
| 插件 | 在当前工作文件夹照常启动 AI 工具 | 在自己的代码中工作，同时向 Wiki 提问或做记录时 |

协作会话的说明见[在 Gungye Wiki 文件夹中打开 AI 工具（英文）](../guide/en/open-ai.md)。

<details>
<summary><b>不用 AI，5 分钟体验内置商城示例</b></summary>

```sh
git clone https://github.com/ko-itbuddy/gungye-wiki.git
cd gungye-wiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

`examples/shop` 是虚构的韩语商城（问题意为“退款期限在哪里检查？”）。`answer.py` 不调用 AI，会按 **1. 摘要 / 2. 证据表 / 3. 关系路径 / 4. 原文摘录 / 5. 未确认与提醒** 五部分输出。AI 阅读后须原样保留可信度标记（`[confirmed:model]`、`[heuristic:미확인]`）及文件行号。

</details>

## 核心 1 · 页面到数据库表的静态证据 · 影响追踪 · 跨 Wiki 链接

```sh
gye answer "check_refund_window 지우면 어디가 깨져?"
gye answer "orders 테이블 바꾸면 뭐 봐야 해?"
gye map --follow orders.receiver_name
gye answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
gye answer --every-kb "환불 규정이 뭐야?"
gye link add rule.refund_api team-docs rule.refund_policy --rel refers_to
```

- **页面 → API → 函数 → 表：** 每一跳都附带文件、行号与提交哈希（混合检索 / 静态图遍历）。
- **直接关系与入口（`1a`）**。显示第一跳的全部直接关系，以及通往目标的页面、API 和任务入口。
- **多跳影响（`1b`）、`CRUD` 与 `NULL` 传播（`1c`):** 修改前通过跨库影响图（爆炸半径）定位受影响的页面、接口、定时任务、队列及空值流向。
- **可视化影响报告**。`impact-report` 技能通过 `gye mark_diagram` 和 `gye mark_screen` 将影响图和页面变更渲染为 HTML/SVG。[影响报告格式（韩文）](../impact-report-format.md)
- **v0.9.5 扩展静态分析**。支持 Java Lombok、Lambda 和方法引用（`Class::method`）、自定义 `NamingStrategy`、JPA 的 `cascade` 和 `orphanRemoval`、无接口的 MyBatis XML 和 `SqlSession`、Laravel `Facade`（`getFacadeAccessor`）、Python 基类的 `@property` 和依赖注入，以及多个来源共享的数据库 `group`。路由分析覆盖 `.tsx` 模板字面量、Spring 的 `profiles.group` 和 `include`、Express 的 `export namespace` 以及通过环境变量设置的 `baseURL`。
- **拒绝猜测 & SHA-256 变更隔离（`4b`):** 绝不因名字相似乱连，未连通处保留为 `gap`；原文变更时零 AI 调用进行静态漂移检测并把新旧内容并排展示。
- **跨 Wiki 链接（`gye link`):** 不复制对方原文，只通过稳定 `kb.id` 记录 `refers_to`/`same_as`，由 `C20_links` 监控 `same`/`changed`/`gone`/`unchecked`。兼容 GitHub、GitLab 及私有 Git，同名冲突用 `--as` 区分。
- **外部连接器与隐私边界：** 支持 Figma、Confluence、Jira。程序本体不外发代码；仅在通过 AI 代理提问时，所读内容按该 AI 产品条款发送。
- **可选关键词分类与自动化（Jev / `gye words --auto`，默认关闭）：** 索引、查询、影响追踪、变更检测与检查全部无需 API 密钥本地完成。`use = "jev"`（`gye words --ask`）及只读 AI CLI 自动化（`auto_cli = "codex" | "agy"`，`gye words --auto`）默认仅允许**公开（`public`）Wiki**；个人私有 Wiki 需在受保护的 `keyword-chooser.toml` 中显式设置 `allow_private = true` 或 `allow_kbs`，`deny_kbs` 始终最优先拦截（详见 [Jev 分类器（韩文）][reference-선택형-키워드-분류기-jev]）。 启用 Jev 时，调用模型前须先运行 `gye words --jev`。在企业 TLS 检查环境中，设置 `ca_file` 后用 `gye doctor` 验证连接。
- **分类与排除筛选、实时状态、干净卸载：** `gye query` / `gye answer` 支持 `--category`/`--only`、`--exclude-category`、`--exclude-source`；插件钩子显示 `SessionStart` 横幅及 `gye`/`kb-*` 运行状态与耗时；`gye self uninstall --dry-run` 绝不删除 Wiki、工作日志或 GitHub 数据。

## 核心 2 · 防止整夜走错路的自我进化闭环（`gye log`）

**与其为了省令牌跳过复盘、结果走错方向整夜烧掉十几万令牌，不如开工前先读教训，看清正确的路。**

| 没有教训记录 | 配合 `gye log` 自我进化闭环 |
|---|---|
| 1. 为省令牌跳过历史教训直接动手 | 1. 改代码前先调用 `gye log lessons --files <文件>` |
| 2. 再次踩中上周踩过的环境或边界坑 | 2. **只注入与这些文件相关的教训，原文完整呈现**（技能或规则中已收录的，只用一行指出要打开的文件） |
| 3. 错误方向跑一整夜，最后全部回滚 | 3. 从第一轮就沿着正确方向推进 |

**四种 CLI 的自动教训检索钩子**会把匹配的教训重新注入 Claude Code、Codex、Antigravity 和 Gemini CLI。`SessionStart` 在压缩或清除上下文后恢复教训，新提示按词匹配，`PreToolUse` 或 `BeforeTool` 在编辑前按目标文件查找教训。钩子根据当前克隆自动确定项目范围，每次最多显示 **50 条、24,000 字符**。

```sh
gye log learn "重复 Webhook 导致重复扣款" "先检查幂等键" \
  --project pay --when "修改支付 Webhook 时" --files src/pay/webhook.py
gye log lessons --files src/pay/webhook.py
gye log add done "[pay] 整理支付超时重试规则"
gye log ask --when 7d
gye log share <id> --to @team-lessons
```

遇到纠错或重复失败自动记录，写入会话不能自我确认（需独立审查或人工 `confirm`），相关文件改动后自动提醒可能过期；用户写下或确认过的教训，没有用户本人的话不会被推翻（`--corrects` 与 `--said`）。详见 [工作日志与教训（英文）](../guide/en/work-log.md)。

## 与其他工具对比

| 维度 | 手动团队 Wiki<br>(Notion / Confluence) | 云端 AI Wiki<br>(DeepWiki 类) | 向量 RAG<br>(嵌入数据库) | 本地 Markdown<br>(`CLAUDE.md` / Obsidian) | **Gungye Wiki**<br>(静态 KAG + Git SQL) |
|---|---|---|---|---|---|
| **运行位置与隐私** | 云端服务器 | 需上传外部 | 嵌入 API + 向量库 | 本地文件 | **100% 本地**（零服务器、零密钥） |
| **页面→API→DB 追踪** | 人工绘制 | AI 摘要文字 | 仅相似片段 | 无追踪 | **多跳影响、`CRUD`、`NULL` 静态确定** |
| **证据与幻觉控制** | 人工链接 | 可能夹杂猜测 | “附近”片段 | 依赖提示词 | **`文件:行·提交` + `미확인`/`gap` 分离** |
| **次日新鲜度** | 立刻过时 | 重建前旧版 | 新旧片段混杂 | 手改前旧版 | **零 AI SHA-256 对比** |
| **多仓库与设计/工单** | 文档孤岛 | 单仓为主 | 代码为主 | 目录笔记 | **多 Git + Figma·Confluence·Jira** |
| **教训与自我进化**（情景与程序记忆） | 人工整理 | 无 | 无 | 越长越费令牌 | **`gye log lessons` 完整显示每条匹配教训，并注明未显示的数量 + 漂移告警** |

**坦诚边界：** 适合每天在多仓库、规格文档与决策之间做精准校验的工程团队。非技术长文门户更适合 Notion/Confluence，快速浏览开源项目更适合云端 AI Wiki。未支持语言与动态 SQL 保持为 `gap`/`unknown`。

## 按任务阅读指南

1. [启动团队知识库](../guide/en/start-a-team-kb.md) · 2. [连接仓库并绘地图](../guide/en/connect-repositories.md) · 3. [填补缺口](../guide/en/fill-gaps.md) · 4. [提问与影响追踪](../guide/en/ask.md) · 5. [变更后同步](../guide/en/update.md)
6. [解读可信度标记](../guide/en/badges.md) · 7. [迁移其他工具知识库](../guide/en/import-items.md) · 8. [分库还是合库](../guide/en/one-wiki-or-many.md)
9. [工作日志与教训](../guide/en/work-log.md) · 10. [企业 Git 平台安全设置](../guide/en/company-security.md) · 11. [大文件与云存储 (git-annex · S3 · NCP · Drive)](../guide/en/large-files.md) · 12. [钩子・技能与提示词指南（英文）](../guide/en/hooks-and-prompts.md)

<details>
<summary><b>环境要求 · 语言服务器 · 验证范围</b></summary>

- 基础：Git、uv、Python 3.11+。绘地图时通过 `gye install <name> --yes` 安装语言服务器。
- 支持：`typescript` (Node 20+)、`java`/`spring` (Java 21+)、`php` (PHP 8.2+，Windows 仅解析器)、`vue`、`angular`、`python`、`csharp` (.NET 10+)、`luau` (Roblox / `luau-lsp` 1.71.0)。
- 实测范围：251 条表关联 0 误连，53/57 个缺口填补 0 误答（4 个留空），故意放入的 10 条错误行 0 条被确认（样本较小）。Kotlin/Go 与动态 SQL 暂未支持。

</details>

<details>
<summary><b>常见问题（退出码 4 · 企业证书 · Windows UTF-8）</b></summary>

- **退出码 `4`：** 无法确认远程仓库最新状态，已安全中止（见 [首次打开文件夹][reference-처음-여는-폴더와-받은-kb]）。
- **`UnknownIssuer`：** 企业代理环境请加 `UV_SYSTEM_CERTS=1`，解析器加 `--system-certificates`，语言服务器设 `SSL_CERT_FILE` / `NODE_EXTRA_CA_CERTS`。
- **Windows PowerShell 乱码：** 先运行 `[Console]::OutputEncoding = [Text.Encoding]::UTF8`。
- **存储方式：** Git 保存分片 `dumps/*.sql`（`sqldump-6`，零 JSON 列）文本，每台机器本地重建 SQLite `kb.db`。所有读写均经六边形 `StorePort`，无需修改领域与应用层即可接入外部 RDBMS 适配器；源码全文不入 Git。

</details>

## 免责声明与许可证

按原样提供（[SECURITY.md](../../SECURITY.md)）。采用 **[Elastic License 2.0](../../LICENSE)**（支持免费用于工作与公司内部、修改及再分发；对外托管云服务及 Anthropic, PBC 及其关联公司须购买商业许可 · [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)）。

[reference-선택형-키워드-분류기-jev]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#선택형-키워드-분류기-jev
[reference-처음-여는-폴더와-받은-kb]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#처음-여는-폴더와-받은-kb
