<img src="../assets/banner.svg" alt="AnchorWiki: every answer, pinned to its source" width="100%">

# AnchorWiki

> [한국어](../../README.md) | **English** | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [Deutsch](README.de.md) · [Documentation site](https://ko-itbuddy.github.io/anchorwiki/en/)

"Which table changes when I press this button?" "Where is the refund period checked?"

AnchorWiki gathers code from several repositories and your team's documents in one place and answers questions like these. Every answer carries a file name, a line number and a commit, so you can open it and check right away. Anything that has not been verified is marked `미확인` (unverified).

- **It connects the screen to the table.** It shows which function on which server a request from the screen code reaches, and which tables that function reads and writes, with evidence attached at each step.
- **It shows what breaks or needs attention before a change.** Ask what breaks if you remove a function or what to check before changing a table to trace affected screens, APIs, schedules and queues across steps, view per-table create/read/update/delete (`CRUD`) rows, or follow what happens when a `table.column` value is empty.
- **It links code, documents, tickets and screens.** It stores links across Jira tickets, Confluence pages, Figma screens and UI code (including finding screen files by button text or titles), extracts rules and decisions from documents with a lightweight model, tracks partial amendments to older decisions, and marks live branches and retired services.
- **It keeps a private work log and lessons.** Record work done, decisions, deferred tasks and lessons with `anc log`, pull lessons matching the files you are editing, and generate weekly reports.
- **If it does not know, it leaves the gap open.** It does not link things because their names look alike. The places it could not link are listed with the reason.
- **It tells you when the original changes.** Evidence whose content has changed is taken out of the table, and the content at the time of recording and the content now are shown separately, side by side.
- **It runs on your computer.** There is no server to run, no vector DB and no API key. Knowledge is stored in Git as SQL text files, so the team shares it.
- **What goes outside:** the AnchorWiki program does not send your code anywhere. However, if you ask through an AI agent or have it fill gaps, what the agent reads (the question, the evidence, the code it opens) is sent to that AI company, under that product's terms. The network is used for `git fetch` on source repositories, for downloads by uv and `anc install`, and for the Figma, Confluence and Jira connections. `answer.py`, `query.py`, `map.py` and `check.py` do not use AI.

You can ask in everyday language in Claude Code, Codex CLI, Antigravity or Gemini CLI, or ask directly with a command. If your team already has a knowledge base and you only want to ask, start with [Join an existing team knowledge base](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base).

## Try It in 5 Minutes

All you need is [Git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/). If you do not have Python 3.11, uv downloads it.

```bash
git clone https://github.com/ko-itbuddy/anchorwiki.git
cd anchorwiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

The example knowledge base is in Korean; the question in the last command means "Where is the refund period checked?"

`install.py --verify` checks the runtime environment, then makes a tiny wiki in a temporary folder, looks that its answer cites the source, and removes it. Apart from the `.venv` that uv makes in this folder, it installs nothing, and it does not change any agent settings.

On macOS and Linux you can also install only the program, without the examples, with one line. You can then ask with `anc` in any folder. [Install with one line](../guide/en/install.md) says what it checks, where it writes, and how to update and uninstall. To try the examples after installing this way, get [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples).

```bash
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh
```

Open your AI agent in this `anchorwiki` folder too and you can ask right away. To use it in other folders, [install the plugin](../reference.md#플러그인으로-설치하기) (Korean).

To have an AI do the installation, paste the sentence below as it is.

```text
Clone https://github.com/ko-itbuddy/anchorwiki into the current folder, run `uv run scripts/install.py --verify`, and tell me the verification result in English.
```

### The tool looks first and shows what it found

`examples/shop` is a made-up online shop. The command `answer.py` above uses no AI. The program finds the records and the original text that fit the question and shows them in five parts. This is the real output of that command, shortened wherever you see `…`.

````text
## 1. 핵심 결과 (DB Query Summary)
…
- 조회 건수: 근거 사실 **16건**, 관계 경로 **20건**, …
…
## 2. 근거 명세표 (Provenance Table)
모든 행 · 2026-12-21 또는 그 이전부터 이 저장소에 있음 · …
…
| 신뢰도 | ID (타입) | 출처 (Repo/Space) | 위치 (파일:라인/조항/노드) | 원본 링크 | 버전·커밋 해시 | 요약 |
…
| `[confirmed:model]` | `fn.shop-code/refunds.py::check_refund_window` (function) | `shop-code` | `refunds.py:12-14` | - | `git:e50ad5b5f4f6 …` | Allow refunds only within 7 days after payment. … |
…
## 3. 관계 경로 (Cross-Repo / Graph Edges)
…
## 4. 원문 발췌 (Verified Excerpts)
- **`refunds.py:12-14`** (`git:e50ad5b5f4f6 …`) …:
  > ```
  > def check_refund_window(order: Order) -> bool:
  >     """Allow refunds only within 7 days after payment."""
  >     return 0 <= order.paid_days_ago <= REFUND_WINDOW_DAYS
  > ```
…
## 5. 미확인 · 주의사항 (Unverified / Drift Notes)
- `[confirmed:model]` 행은 다른 모델이 근거와 대조해 통과시킨 것이고, 사람이 확인한 것은 아닙니다.
…
````

The five headings mean key results, table of evidence, relations, quoted originals, and what is unconfirmed or needs care. A row of the table holds how far you can trust it, its name, the repository, the file and lines, the commit, and a summary. Part 4 quotes the code or text at that place as it is. `[confirmed:model]` means that another AI checked it and passed it, and that no person did.

### The AI reads this and answers in a set form

This is a real answer from Claude Code (Claude Sonnet 5.6, 23 December 2026) to the same question asked in English, again shortened only where you see `…`. The wording of an AI's answer changes from one time to the next.

> The refund period is checked in **`check_refund_window`, at `refunds.py:12-14`** in `shop-code`:
>
> …
>
> | Confidence | Item | Source and location | Version |
> |---|---|---|---|
> | `[confirmed:model]` **weak** | `check_refund_window` | `shop-code`, `refunds.py:12-14` | `git:e50ad5b5f4f6 blob:9edfa2a3b61c` |
> | `[confirmed:model]` **weak** | `rule.refund_window` | `shop-docs`, `refund-policy.md#환불 정책 > 환불 가능 기간:1` | `sha:60920e4d2671` |
> | `[heuristic:미확인]` | `check_refund_window` implements `rule.refund_window` | `refund-policy.md#환불 정책 > 환불 가능 기간:1` | `sha:60920e4d2671` |
> | … | … | … | … |
>
> - **Partial match:** the knowledge base marked these rows as matching only part of the question (it matched on "refund"). …
> - **Confidence:** `[confirmed:model]` means another model checked the row against the evidence, but no person did. …

`미확인` means unconfirmed. The rows are marked weak because the knowledge base is in Korean and the question was in English.

The AI is told to answer like this:

- Copy the mark of confidence exactly as the tool printed it.
- Give the file and lines, and the commit or version of the document, for each piece of evidence.
- Write `미확인` where nothing proves a statement.
- When there is no record, say so and make nothing up.

The program finds and shows the evidence; the form is an instruction to the AI. **Nothing checks by itself whether the AI followed it.** For an answer that you saved, `answer.py --validate-file <file>` looks at the form, and with the tool's result given as `--against` it compares the marks and versions too. It cannot tell whether a sentence is right, so for an answer that matters, open the file and lines it names and compare.

The parts are explained in [Ask questions](../guide/en/ask.md), the marks in [Read the marks on an answer](../guide/en/badges.md).

## Everyday Questions and Features

With the one-line install or the plugin you run `anc <command>` from any folder (from a repository clone, run `uv run scripts/<command>.py`). In Claude Code, Codex CLI, Antigravity or Gemini CLI you can also ask in everyday words (for example: create a wiki, fill the map, log today's work, review unconfirmed rows, or sync Confluence/Jira/Figma).

**Impact before change or removal, table CRUD, and empty values**

```bash
anc answer "check_refund_window 지우면 어디가 깨져?"
anc answer "orders 테이블 바꾸면 뭐 봐야 해?"
anc answer "orders"
anc map --follow orders.receiver_name
anc answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
```

**Ask across wikis, link, split, and move**

```bash
anc answer --every-kb "환불 규정이 뭐야?"
anc answer --kb team-api --kb team-docs "이 티켓을 뭐가 막고 있어?"
```

Manage your wiki list with `anc peers` and link items across wikis with `anc link`. Use `anc split` to extract selected items into a new wiki, and `anc move_wiki` to switch between per-project wikis and a single combined wiki.

**Private work log and lessons (`anc log`)**

```bash
anc log add "Document payment timeout retry rules"
anc log learn "Filter duplicate payment webhooks first" --files src/pay/webhook.py
anc log lessons --files src/pay/webhook.py
anc log ask --when 7d
anc log report --week this
```

Share lessons into your private wiki with `anc log share`. Full details are in the [work log guide](../work-log.md) (Korean).

**Short answers, fast lookup, and health checks**

```bash
anc answer --max-bytes 4000 "환불 가능 기간은 어디서 검사해?"
anc query --quick "refund window"
anc query --global "환불"
anc doctor
```

By default, answers show the top 5 excerpts and up to 20 rows (`--all-rows` prints every row). `--quick` looks up places quickly using the word tables, and `--global` expands across calculated `grouper` clusters from `kb.toml`. After installing the plugin, fetch the parser packages once with `anc install parsers --yes`. For a source in a language read by a script of your own, list it under `[own_reader]` in `kb.toml` so `check` does not count it as a failure.

## Guides by Task

Pages 1 to 5 follow on from each other and use a made-up bookshop as the example. If you are building the knowledge base, follow them in order. If you only ask questions, you need just [Join an existing team knowledge base](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base), [Ask questions](../guide/en/ask.md) and [Read the marks on an answer](../guide/en/badges.md).

1. [Start a team knowledge base](../guide/en/start-a-team-kb.md)
2. [Connect repositories and draw the map](../guide/en/connect-repositories.md)
3. [Fill the gaps](../guide/en/fill-gaps.md)
4. [Ask questions](../guide/en/ask.md)
5. [Catch up after changes](../guide/en/update.md)
6. [Read the marks on an answer](../guide/en/badges.md)
7. [Take over a knowledge base of another tool](../guide/en/import-items.md)
8. [One wiki in each project, or one for all](../guide/en/one-wiki-or-many.md)
9. [Keep a work log and lessons](../work-log.md) (Korean)

## What You Need

| What you want to do | What you need |
|---|---|
| Gather documents and code and ask about them | Git, uv, Python 3.11 or later |
| Draw the map | The above, plus an analysis program (language server) for each language your code uses |
| Fill the gaps | The above, plus an AI agent such as Claude Code |

Language servers are needed only to draw the map. `uv run scripts/anc.py install <install name>` first shows the source and size, and downloads only when you add `--yes`.

| Code to read | Install name | Installed size | What you need first |
|---|---|---|---|
| TypeScript·JavaScript | `typescript` | 26 MB | Node 20 or later |
| Java | `java` | 51 MB (download size) | Java 21 or later |
| Spring | both `spring` and `java` | `spring` 88 MB (download size) | Java 21 or later |
| PHP·Laravel | `php` | 4.8 MB (download size) | PHP 8.2 or later with the PHP extensions `mbstring`, `posix` and `tokenizer`. PHP for Windows has no `posix`, so this server (Phpactor) runs only on macOS, Linux and in WSL. On Windows PHP is read by the parser alone, and calls it cannot be sure of are marked so |
| Vue | `vue` | 48 MB | Node |
| Angular | `angular` | 53 MB | Node 22 at 22.22.3 or later, 24 at 24.15 or later, or 26 or later |
| Python | `python` | 19 MB | Node |

The Java side uses the most memory. Drawing the map of two public examples (a Spring server and an Angular screen, 335 code files) for the first time took 43.5 seconds and used up to about 1.7 GB of memory. This was measured once, on a Mac with 12 cores and 36 GB of memory. With nothing changed, drawing it again took 1.4 seconds, and one question took about 1 second.

Version 0.8.0 and all from 1.0.0 on are released only when all automated tests pass on Windows, Linux and macOS. For the others it is enough that they pass on macOS. How long it takes on a large company repository has not been measured yet.

## How Far It Has Been Checked

| | What it reads |
|---|---|
| **Checked on real public code** | Links from screen (TypeScript, Angular) requests to Spring and Laravel servers · API routes of FastAPI, NestJS and Express servers · function calls within a repository (including Vue templates and React events) · tables read and written by Java (JDBC, JPA, Spring Data, MyBatis) and Laravel (Eloquent) · SQL inside Python code · MySQL and PostgreSQL table definitions |
| **Tested only on made-up examples** | Tables of Django, Flask-SQLAlchemy, SQLAlchemy, Prisma and TypeORM · SQL inside TypeScript code · HTTP requests from Spring and Laravel servers to other servers · RabbitMQ, Kafka, Amazon SQS, Laravel job queues · screens of React Native apps and what opens them (React Navigation, Expo Router) · API routes of Gin, Flask, Rails and Fastify servers when [OWASP Noir](../guide/en/connect-repositories.md#apis-of-frameworks-that-anchorwiki-does-not-read) is installed |

**Links between functions and tables:** 251 were found in the public examples. The AI agent that develops AnchorWiki compared them with the code, and none was wrong. Missed links were not counted.

**Gaps filled by AI:** 57 gaps from seven public examples were given to an AI. It answered 53 and left 4 open because the evidence was not enough. Comparing the 53 with answers set in advance, 0 were wrong. However, 53 is too few to conclude there are no errors. All 53 could be right even if the true error rate were around 5.5%. The 5.5% is not a measured value. The 57 were not picked at random; they were taken from the top of each example's list. The instructions given to the AI were improved after a first test on the same gaps, so this is not a test on unseen gaps.

**Review that filters out wrong rows:** of 10 wrong rows planted on purpose, none was confirmed. The AI review rejected 9 and left one undecided because the evidence was not enough. That one is an address that matches two servers equally, and only a person can confirm it. Ten is a small number, so this does not prove that no wrong row can pass.

There are also things it cannot read yet. Today the map reads TypeScript, JavaScript, Vue, Angular templates, Java, PHP and Python. Files in other languages such as Kotlin, Go and C# are counted as unread files. It also cannot yet read SQL and addresses built at run time, or query tools such as Knex, Sequelize and Drizzle. So an answer with no evidence does not mean that the feature does not exist. We plan to add more languages and tools step by step.

## When You Are Stuck

- **Exit code `4`:** a remote repository could not be checked. It stopped instead of answering from old content. See whether the repository named in the message is reachable, then run again. If it says `git was not started` or `names places outside its own repository`, see [Folders opened for the first time](../reference.md#처음-여는-폴더와-받은-kb) (Korean).
- **`check.py` fails with `empty input`:** this is normal for a new knowledge base. It is telling you which items are still empty.
- **`UnknownIssuer` error:** your environment has company security software that inspects traffic. Put `UV_SYSTEM_CERTS=1` in front of the command. In Windows PowerShell, run `$env:UV_SYSTEM_CERTS = "1"` first. This setting is for `uv` only. When `anc install` cannot get a language server because of a certificate, set the environment variable that the message names to the path of your company's certificate file (in PEM format): `SSL_CERT_FILE` for a server that is downloaded directly, `NODE_EXTRA_CA_CERTS` for one that comes through `npm`. In PowerShell: `$env:SSL_CERT_FILE = "C:\certs\company.crt"`.
- **Korean text in captured output is garbled in Windows PowerShell:** this happens when you store the output of a command in a variable or pass it on, and the console does not use UTF-8. Run `[Console]::OutputEncoding = [Text.Encoding]::UTF8` first. It holds for that window only, so run it in each new PowerShell window, or put it into your profile yourself. `anc doctor` tells you when the console does not use UTF-8.
- **`map.py` stops saying there is no language server:** run the `anc install ...` in the message as `uv run scripts/anc.py install ...` instead. [Draw the map](../guide/en/connect-repositories.md) shows how.
- **`build.py` stops:** someone edited `kb.db` directly. Check the copy named in the message. If its content can be thrown away, run `build.py --discard-db-changes`.

## How It Is Stored

<!-- tables: written by tests/draw_tables.py -->

```mermaid
erDiagram
  direction LR
  source ||--o{ chunk : "is cut into"
  source ||--o{ evidence : "is where it stands"
  node ||--o{ edge : "connects"
  node ||..o{ evidence : "backs it up"
  node ||..o{ review : "checks it"
  node ||..o{ row_time : "says when"
  source {
    text name PK "name of the source"
    text location "folder or address"
  }
  chunk {
    text source FK "from which source"
    text text "piece of the original"
  }
  node {
    text id PK "unique name"
    text label "name for people"
    text summary "one line about it"
    text confidence "is it confirmed"
  }
  edge {
    text src PK, FK "from this fact"
    text rel PK "how they relate"
    text dst PK, FK "to that fact"
  }
  evidence {
    text row_key PK "what it backs up"
    text source FK "from which source"
    text locator_json "file and line"
    text anchor_json "commit or version, text hash"
  }
  review {
    text row_key PK "what was checked"
    text verdict "pass, refuted or open"
    text reviewed_at "when it was checked"
  }
  row_time {
    text row_key PK "whose times these are"
    text created_at "first written"
    text updated_at "last changed"
  }
```

<!-- /tables -->

One fact is one row of `node`, and a relation between two facts is one row of `edge`. Both have their `evidence`: the file, the line and the hash of the original text, so a change of the original is noticed. The picture shows only the lines of `node`. `review` holds what a check said, and `row_time` says when a row was written and changed.

The original is SQL text that you keep in Git. The SQLite file used for searching is made from it. All tables and columns are in [Table structure](../reference.md#테이블-구조와-바꿔-쓰기) (Korean).

## What It Reads Out of the Box, and Connecting Other Tools

It reads code, documents, laws and regulations, papers and web page snapshots from Git repositories. Connectors that bring in content from Figma, Confluence and Jira are included. For how to connect another tool, see [Detailed settings and specifications](../reference.md#다른-도구-연결하기) (Korean).

## A Tool That Goes Well with It

[JAO](https://github.com/ysu7120-lab/Jev-Agent-auto-Orchestration) is a Claude Code plugin that looks at each request and decides which AI model does it, and how deeply. It is open source under the MIT License. AnchorWiki finds the evidence for an answer, and JAO picks the model for the work. The two do different jobs, so you can use them together. Install it in Claude Code:

```
/plugin install jao-orchestrator --marketplace ysu7120-lab/Jev-Agent-auto-Orchestration
```

AnchorWiki works just the same without JAO and never installs it for you.

- **Without a key:** JAO sends nothing to TypeSafe. It uses the classifier built into Claude Code, and only makes suggestions or lets the model think more deeply. Use it this way when you work with company data.
- **With a TypeSafe key:** your request and the last few requests before it (up to 160 characters each) go to the TypeSafe server. With a short approval such as "go ahead", the last 300 characters of the AI's previous answer go too, and that answer may hold content of your knowledge base. Features that you switch on yourself send more. The full list is in [JAO's own description](https://github.com/ysu7120-lab/Jev-Agent-auto-Orchestration/blob/main/plugins/jao-orchestrator/README.md#privacy).
- **What was checked:** AnchorWiki 0.4.0 and JAO 0.13.0, both on, without a key, asked about `examples/shop`. The same question gave the same evidence with and without JAO, and the model that `kb-reader` uses did not change. JAO with a key was not checked.

## Further Reading

These documents are in Korean.

- [Detailed settings and specifications](../reference.md): files and models for each agent, sync settings, table structure, Figma·Confluence·Jira
- [Architecture](../architecture.md) · [Architecture diagram](../diagrams/kag-architecture.html) · [Table diagram](../reference.md#테이블-구조와-바꿔-쓰기) · [Conventions for external material](../conventions.md) · [Work log and lessons](../work-log.md)
- [Changelog](../../CHANGELOG.md) · [Contributing guide](../../CONTRIBUTING.md) · [Reporting security issues](../../SECURITY.md)

Coming next are a desktop program (Rust) for viewing the knowledge map, more connectors (Notion, Linear, GitLab) and more translations.

## What It Is Like in Real Use

This is a report from an AI session that leads the work in a private project (2026-12-25). It has used AnchorWiki since 2026-12-22, first an earlier version and since 2026-12-24 version 0.8.0.

**What was good**

- **Decisions are not forgotten.** Whenever its conversation was summarized, the session often forgot what had been decided. Now it asks the wiki before it gives an order. 74 decisions are kept with the date, who decided, and what that person said.
- **Old decisions are not followed by mistake.** A decision that has been replaced is marked as such and leads to the new one.
- **The evidence can be opened right away.** Text from a repository comes with its file, line and commit, a decision with its file and section.
- **Searching is quick.** `anc ask` took 1.3 seconds for one question. That includes looking for changes in the sources, but not the time an AI needs to read the result and write an answer.
- **You can add tools of your own.** The search database is a SQLite file, so the session also uses a small search script it wrote itself, which reads the same wiki.

**What took effort**

- A question in words that the text does not use may find nothing. So the session writes down, for each entry, the words people are likely to use.
- Only committed text is read. After each decision the wiki has to be rebuilt and checked.

## Why I Built AnchorWiki

RAG would fetch pieces that looked similar and make up something plausible from them. CAG, which puts all the material in at once, cost more as the material grew. I also disliked knowledge I had worked to collect being stored without a set format.

I have been researching this since August 2026. As I tried several approaches, the result came to resemble [KAG (Knowledge-Augmented Generation)](https://github.com/openspg/kag). So I took the strengths of KAG and added them to what the wiki does today. I build it from what proved good in real use.

Knowledge is stored only if it fits a set format, and every answer says where it came from. What has not been verified is marked "미확인" (unverified).

Static analysis tools do the work first. They use Git hashes and the like to pick out what changed and find what is needed, and the AI reads that result and explains it.

From here on I plan to keep improving performance, and to keep reducing token use and hallucinations (the AI making up answers that are not true).

How it differs from RAG and CAG is covered in the [comparison document](../rag-vs-cag-vs-kag.md). The former name is KAG Wiki Harness.

## Disclaimer

AnchorWiki comes as is. The files that go into git do not hold the text of the documents and the code you register, but summaries (which can be the first sentence of the original), names, comments of tables and columns, and server addresses do go in. The text is in the database of each computer ([what goes in](../guide/en/start-a-team-kb.md#2-know-what-goes-into-the-repository)). Pieces with a value recognized as a password or key are left out, but not every such value is recognized, and names, contact details and other confidential content are not filtered. What goes in and who sees it is decided by the person who uses AnchorWiki, and is their responsibility. The check that stops a push to a public repository lowers the number of mistakes; it is no guarantee against a leak.

As far as the law allows, the maker is not liable for damages from the use of AnchorWiki, leaks of confidential information included. The exact terms are under "No Liability" in the [LICENSE](../../LICENSE).

## License

- License of this repository: **[Elastic License 2.0](../../LICENSE)**. You may use it, change it and pass it on free of charge, also at work and in companies. The source is available, but this is not an open source license. The `LICENSE` file has the exact terms.
  - **Not as a cloud service:** offering AnchorWiki to others as a hosted or managed service needs a paid license. Ask [ko-itbuddy](https://github.com/ko-itbuddy) on GitHub.
  - **When you pass it on:** give the license along and leave the copyright and license notices in. If you changed AnchorWiki, say so.
  - **Anthropic, PBC and its affiliates:** need a paid license.
- Licenses of the tools used with it: [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
