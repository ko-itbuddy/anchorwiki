<img src="../assets/banner.svg" alt="AnchorWiki: 每个回答都附有出处" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | **简体中文** | [Español](README.es.md) | [Deutsch](README.de.md)

“按下这个按钮，会改动哪张表？”“退款期限是在哪里检查的？”

AnchorWiki 把多个仓库的代码和团队文档汇集到一处，回答这类问题。每个回答都带有文件名、行号和提交，可以马上打开核对。未经确认的内容会标为 `미확인`（未确认）。

- **从界面一直连到数据表。** 它展示界面代码发出的请求到达哪台服务器上的哪个函数，以及该函数读写哪些表，每一步都附有依据。
- **在修改或删除前看清影响。** 提问“删除这个函数哪里会坏？”或“改这张表前要看什么？”，它会跨多层追踪受影响的界面、API、定时任务和队列，并给出按表汇总的增删改查（`CRUD`）表，以及 `表.列` 为空（NULL）时的流向。
- **把代码、文档、工单和界面连在一起。** 它保存 Jira 工单、Confluence 页面、Figma 界面与界面代码之间的关联（支持按按钮文字或标题查找界面文件），可用轻量模型从文档中提取规则与决定，并区分局部修订（`amends`）、线上分支与已停用服务。
- **记录工作日志与经验教训。** 使用 `anc log` 私密记录完成的工作、决定、待办与教训，按当前修改的文件检索相关教训并生成周报。
- **不知道就留空。** 不会因为名称相似就把两者连起来。没能连上的地方会连同原因一起列出。
- **原文变了会告诉你。** 内容已经改变的依据会从表中移出，记录时的内容和现在的内容另行并排显示。
- **在你自己的电脑上运行。** 不需要运行服务器，不需要向量数据库，也不需要 API 密钥。知识以 SQL 文本文件的形式存入 Git，供团队共用。
- **哪些内容会发到外部：** AnchorWiki 程序不会把你的代码发到任何地方。但是，如果你通过 AI 智能体提问，或让它填补空缺，智能体读到的内容（问题、依据、打开过的代码）会发送给对应的 AI 公司，并适用该产品的条款。网络用于对源仓库执行 `git fetch`、uv 和 `anc install` 的下载，以及与 Figma、Confluence、Jira 的连接。`answer.py`、`query.py`、`map.py` 和 `check.py` 不使用 AI。

你可以在 Claude Code、Codex CLI、Antigravity 或 Gemini CLI 中用日常语言提问，也可以直接用命令提问。如果团队已经有知识库，而你只想提问，请先看[加入团队现有的知识库](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base)。

## 5 分钟上手

只需要 [Git](https://git-scm.com/) 和 [uv](https://docs.astral.sh/uv/)。如果没有 Python 3.11，uv 会自动下载。

```bash
git clone https://github.com/ko-itbuddy/anchorwiki.git
cd anchorwiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

示例知识库是韩语的；最后一条命令中的问题意思是“可退款期限是在哪里检查的？”

`install.py --verify` 检查运行环境，然后在临时文件夹中建一个很小的 Wiki，确认回答给出出处后将其删除。除了 uv 在此文件夹中创建的 `.venv`，它不安装任何东西，也不修改任何智能体设置。

在 macOS 和 Linux 上，也可以用一行命令只安装程序（不含示例），之后在任意文件夹都能用 `anc` 提问。它会检查什么、写到哪里，以及更新和卸载方法见[一行安装指南（英文）](../guide/en/install.md)。如果想试示例，请获取 [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples)。

```bash
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh
```

AI 智能体也请在这个 `anchorwiki` 文件夹中打开。这样就可以直接提问。要在其他文件夹中使用，请[安装插件](../reference.md#플러그인으로-설치하기)（韩语）。

`examples/shop` 是一个虚构的网上商店。最后一条命令会显示下面这样的表格和原文。还会出现其他相关的行；这里只抄录最上面的两行，列也做了删减。

| 신뢰도 | 위치 | 버전·커밋 해시 | 요약 |
|---|---|---|---|
| `[confirmed:model]` | `refund-policy.md#환불 정책 > 환불 가능 기간:1` | `sha:60920e4d2671` | 환불은 결제 후 7일 이내에만 요청할 수 있다. |
| `[confirmed:model]` | `refunds.py:12-14` | `git:e50ad5b5f4f6` | Allow refunds only within 7 days after payment. |

列标题的意思依次是可信度、位置、版本或提交哈希、摘要。第一行指向退款政策中“可退款期限”一节，摘要的内容是：只能在付款后 7 天内申请退款。

写着规则的文档和检查该规则的代码一起出现了。`[confirmed:model]` 表示 AI 另行审核过并予以通过。

如果想让 AI 来完成安装，请原样粘贴下面这句话。

```text
请把 https://github.com/ko-itbuddy/anchorwiki clone 到当前文件夹，运行 `uv run scripts/install.py --verify`，并用中文告诉我验证结果。
```

## 常用提问与功能

通过一行安装或插件使用时，可在任意文件夹运行 `anc <命令>`（若直接克隆仓库，则运行 `uv run scripts/<命令>.py`）。在 Claude Code、Codex CLI、Antigravity 和 Gemini CLI 中也可以用日常语言直接调用。

**变更/删除影响分析、表 CRUD 与空值追踪**

```bash
anc answer "check_refund_window 지우면 어디가 깨져?"
anc answer "orders 테이블 바꾸면 뭐 봐야 해?"
anc answer "orders"
anc map --follow orders.receiver_name
anc answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
```

**跨多个 Wiki 查询、关联、拆分与迁移**

```bash
anc answer --every-kb "환불 규정이 뭐야?"
anc answer --kb team-api --kb team-docs "이 티켓을 뭐가 막고 있어?"
```

用 `anc peers` 管理 Wiki 列表，用 `anc link` 关联其他 Wiki 的条目。`anc split` 可将选定条目拆分到新 Wiki，`anc move_wiki` 可在“每项目一个 Wiki”和“合并为一个 Wiki”之间切换。

**私密工作日志与教训（`anc log`）**

```bash
anc log add done "[pay] 整理支付超时重试条件"
anc log learn "重复通知导致重复扣款" "外部支付 Webhook 先过滤重复通知" --project pay --when "修改支付 Webhook 时" --files src/pay/webhook.py
anc log lessons --files src/pay/webhook.py
anc log ask --when 7d
anc log report --week this
```

教训可通过 `anc log share` 分享到自己的私密 Wiki。详见[工作日志指南（韩语）](../work-log.md)。

**精简回答、快速检索与环境检查**

```bash
anc answer --max-bytes 4000 "환불 가능 기간은 어디서 검사해?"
anc query --quick "refund window"
anc query --global "환불"
anc doctor
```

默认显示最匹配的 5 条摘录及最多 20 行摘要（加上 `--all-rows` 查看全部）。`--quick` 借助词表快速定位，`--global` 会结合 `kb.toml` 中的 `grouper` 聚类扩展搜索。安装插件后，运行一次 `anc install parsers --yes` 准备解析包。如果某数据源由自有脚本解析（不在内置包支持范围内），请在 `kb.toml` 的 `[own_reader]` 中登记，避免 `check` 报失败。

## 按任务查看指南

指南页面为英文。第 1 到第 5 页前后衔接，以一家虚构的书店为例。如果你要搭建知识库，请按顺序操作。如果只提问，看[加入团队现有的知识库](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base)、[提问](../guide/en/ask.md)和[看懂回答上的标记](../guide/en/badges.md)就够了。

1. [创建团队知识库](../guide/en/start-a-team-kb.md)
2. [连接仓库并绘制地图](../guide/en/connect-repositories.md)
3. [填补空缺](../guide/en/fill-gaps.md)
4. [提问](../guide/en/ask.md)
5. [变更之后跟进更新](../guide/en/update.md)
6. [看懂回答上的标记](../guide/en/badges.md)
7. [导入其他工具的知识库](../guide/en/import-items.md)
8. [每个项目一个 Wiki，还是合并为一个](../guide/en/one-wiki-or-many.md)
9. [记录工作日志与教训（韩语）](../work-log.md)

## 需要准备什么

| 想做的事 | 需要的东西 |
|---|---|
| 汇集文档和代码并提问 | Git、uv、Python 3.11 或更高版本 |
| 绘制地图 | 以上各项，外加代码所用每种语言的分析程序（语言服务器） |
| 填补空缺 | 以上各项，外加 Claude Code 之类的 AI 智能体 |

只有绘制地图时才需要语言服务器。`uv run scripts/anc.py install <安装名称>` 会先显示来源和大小，加上 `--yes` 才会下载。

| 要读取的代码 | 安装名称 | 安装后大小 | 需要事先具备 |
|---|---|---|---|
| TypeScript·JavaScript | `typescript` | 26 MB | Node 20 或更高版本 |
| Java | `java` | 51 MB（下载大小） | Java 21 或更高版本 |
| Spring | `spring` 和 `java` 两者 | `spring` 88 MB（下载大小） | Java 21 或更高版本 |
| PHP·Laravel | `php` | 4.8 MB（下载大小） | PHP 8.2 或更高版本，以及 PHP 扩展 `mbstring`、`posix`、`tokenizer`。Windows 版 PHP 没有 `posix`，因此该服务器（Phpactor）只能在 macOS、Linux 和 WSL 中运行。在 Windows 上仅用解析器读取 PHP，无法确认的调用会如实标明 |
| Vue | `vue` | 48 MB | Node |
| Angular | `angular` | 53 MB | Node 22 系列需 22.22.3 或更高，24 系列需 24.15 或更高，或者 26 及更高版本 |
| Python | `python` | 19 MB | Node |

Java 部分占用的内存最多。首次为两个公开示例（一个 Spring 服务器和一个 Angular 界面，共 335 个代码文件）绘制地图，用时 43.5 秒，内存最多用到约 1.7 GB。这是在一台 12 核、36 GB 内存的 Mac 上测得的一次结果。没有任何改动时，重新绘制用时 1.4 秒，一个问题约 1 秒。

0.8.0 以及从 1.0.0 起的所有版本，只有在 Windows、Linux 和 macOS 上都通过全部自动化测试后才会发布。其他版本只要在 macOS 上通过即可发布。在公司的大型仓库上要花多长时间，目前还没有测过。

## 验证到了什么程度

| | 读取的内容 |
|---|---|
| **已用公开的真实代码验证** | 界面（TypeScript、Angular）请求与 Spring、Laravel 服务器之间的连接 · FastAPI、NestJS、Express 服务器的 API 路由 · 仓库内的函数调用（包括 Vue 模板和 React 事件） · Java（JDBC、JPA、Spring Data、MyBatis）和 Laravel（Eloquent）读写的表 · Python 代码中的 SQL · MySQL 和 PostgreSQL 的表定义 |
| **仅用虚构示例测试过** | Django、Flask-SQLAlchemy、SQLAlchemy、Prisma 和 TypeORM 的表 · TypeScript 代码中的 SQL · Spring 和 Laravel 服务器向其他服务器发出的 HTTP 请求 · RabbitMQ、Kafka、Amazon SQS、Laravel 任务队列 · React Native 应用的界面及界面跳转（React Navigation、Expo Router） |

**函数与表之间的连接：** 在公开示例中找到了 251 条。开发 AnchorWiki 的 AI 智能体将它们与代码逐一对照，没有发现错误。遗漏的连接没有统计。

**AI 填补的空缺：** 把来自七个公开示例的 57 处空缺交给 AI。它回答了 53 处，另外 4 处因依据不足而留空。将这 53 处与事先定好的答案比较，错误为 0 处。但是，53 处数量太少，不能断定没有错误。即使实际错误率在 5.5% 左右，这 53 处也可能全部正确。5.5% 并不是测量值。这 57 处不是随机抽取的，而是从每个示例的列表开头依次选取的。用同样的空缺测试过一次之后改进了给 AI 的说明，所以这不是用没见过的问题测得的结果。

**筛除错误行的审核：** 故意放入的 10 条错误行中，没有一条被确定。AI 审核否定了 9 条，另外 1 条因依据不足而搁置。搁置的那一条是某个地址与两台服务器同样匹配的情况，只有经人确认后才会确定。10 条数量很少，不能断定错误行绝不会通过。

也有暂时读不了的内容。地图目前读取 TypeScript、JavaScript、Vue、Angular 模板、Java、PHP 和 Python。Kotlin、Go、C# 等其他语言的文件会计为未读取的文件。运行时拼出的 SQL 和地址，以及 Knex、Sequelize、Drizzle 之类的查询工具，它暂时也读不了。因此，回答中没有依据并不表示该功能不存在。我们计划逐步增加可读取的语言和工具。

## 遇到问题时

- **退出码 `4`：** 无法检查某个远程仓库。它选择停下来，而不是用旧内容作答。请确认消息中指出的仓库能否访问，然后重新运行。
- **`check.py` 以 `empty input` 失败：** 对新知识库来说这是正常的。它在告诉你哪些条目还是空的。
- **`UnknownIssuer` 错误：** 你的环境中有检查网络通信的公司安全软件。请在命令前加上 `UV_SYSTEM_CERTS=1`。在 Windows PowerShell 中，先执行 `$env:UV_SYSTEM_CERTS = "1"`。如果 `anc install parsers` 因证书失败，请运行一次 `anc install parsers --yes --system-certificates`。
- **`map.py` 提示没有语言服务器并停止：** 把消息中的 `anc install ...` 改为 `uv run scripts/anc.py install ...` 来运行。方法见[绘制地图](../guide/en/connect-repositories.md)。
- **`build.py` 停止：** 有人直接修改了 `kb.db`。请检查消息中指出的副本。如果其内容可以丢弃，运行 `build.py --discard-db-changes`。

## 内置支持的内容与接入其他工具

它可读取 Git 仓库中的代码、文档、法律法规、论文和网页快照，并附带从 Figma、Confluence、Jira 引入内容的连接器。如何接入其他工具，见[详细设置与规格](../reference.md#다른-도구-연결하기)（韩语）。

## 延伸阅读

以下文档为韩语。

- [详细设置与规格](../reference.md)：各智能体的文件和模型、同步设置、表结构、Figma·Confluence·Jira
- [架构说明](../architecture.md) · [架构图](../diagrams/kag-architecture.html) · [数据表图](../reference.md#테이블-구조와-바꿔-쓰기) · [外部资料规范](../conventions.md) · [工作日志与教训](../work-log.md)
- [变更记录](../../CHANGELOG.md) · [贡献指南](../../CONTRIBUTING.md) · [报告安全问题](../../SECURITY.md)

接下来的计划是：用于直观查看知识地图的桌面程序（Rust）、更多连接器（Notion、Linear、GitLab）以及更多翻译。

## 实际使用感受

这是一个在非公开项目中负责带领工作的 AI 会话发来的报告(2026-12-25)。它从 2026 年 12 月 22 日起使用较早的版本,从 24 日起使用 0.8.0。

**好的地方**

- **不会忘记已经做出的决定。** 以前每当对话被摘要,就常常忘记之前的决定。现在下达任务之前会先问 wiki。74 项决定连同日期、决定人和本人的原话都保留了下来。
- **不会误用旧的决定。** 被替换的决定会有标记,并指向新的决定。
- **可以立即打开依据。** 仓库中的文字会给出文件、行和提交,决定会给出文件和章节。
- **查找很快。** 用 `anc ask` 测了一个问题,用时 1.3 秒。其中包括检查原文是否有变化的时间,不包括 AI 阅读结果并写出回答的时间。
- **可以接上自己做的工具。** 查找用的数据库是 SQLite 文件,所以这个会话还自己写了一个小的查找脚本,读取同一个 wiki。

**费事的地方**

- 用文中没有的词提问,可能找不到。因此要为每个条目写下人们可能会用的词。
- 只读取已提交的文字。每次写下决定后,都要重新构建 wiki 并检查。

## 为什么做 AnchorWiki

RAG 常常拿来看似相似的片段，然后编得像模像样。把资料整个塞进去的 CAG，资料越多费用也越高。辛苦收集的知识没有固定格式就被保存下来，我也不喜欢。

我从 2026 年 8 月开始研究。在尝试多种做法的过程中，它变得和 [KAG（知识增强生成）](https://github.com/openspg/kag)相似。于是我吸收了 KAG 的优点，加进了现在的 Wiki 功能。它汇集了我在实际使用中觉得好的地方。

知识必须符合固定格式才能保存，回答会附上说法的出处。未经确认的内容标为“미확인”（未确认）。

工作先由静态分析工具完成。它用 Git 哈希等分辨出变化的部分，找好需要的内容，AI 读取这些结果再作说明。

今后我计划提升性能，并持续减少 Token 消耗和幻觉（AI 编造不符合事实的回答）。

它与 RAG、CAG 的区别见[对比文档](../rag-vs-cag-vs-kag.md)。曾用名为 KAG Wiki Harness。

## 免责声明

AnchorWiki 按现状提供。提交到 git 的文件不包含你登记的文档和代码的正文，但会包含摘要（可能是原文的第一句）、名称、表和列的注释、服务器地址等内容。正文保存在每台电脑的数据库里（[会存入什么（英文）](../guide/en/start-a-team-kb.md#2-know-what-goes-into-the-repository)）。含有被识别为密码或密钥的片段不会存入，但并非都能识别出来；姓名、联系方式和其他机密内容不会被过滤。放入什么、给谁看，由使用者决定并负责。阻止推送到公开仓库的检查只能减少失误，不保证不会泄露。

在法律允许的范围内，对于使用 AnchorWiki 造成的损害（包括机密泄露），作者不承担责任。准确条款以 [LICENSE](../../LICENSE) 中的“No Liability”为准。

## 许可证

- 本仓库的许可证：**[Elastic License 2.0](../../LICENSE)**。您可以免费使用、修改和分发，在工作中和公司里也可以。源代码是公开的，但这不是开源许可证。准确条款以 `LICENSE` 文件为准。
  - **不得作为云服务提供：** 要将 AnchorWiki 作为托管服务或代管服务提供给他人，须取得付费许可。请在 GitHub 上联系 [ko-itbuddy](https://github.com/ko-itbuddy)。
  - **分发给他人时：** 须附上许可证，并保留版权声明和许可声明。如果修改过 AnchorWiki，须加以说明。
  - **Anthropic, PBC 及其关联方：** 须取得付费许可。
- 配套工具的许可证：[THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
