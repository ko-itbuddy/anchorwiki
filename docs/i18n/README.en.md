<img src="../assets/banner.svg" alt="Who spoke without a source?" width="100%">

# Gungye Wiki

> [한국어](../../README.md) | **English** | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [Deutsch](README.de.md) · [Documentation site](https://ko-itbuddy.github.io/gungye-wiki/en/)

> **Who spoke without a source?**

The wiki keeps verified facts tied to their sources and marks unsupported guesses with the `heuristic` badge.

AI agents forget yesterday's decisions whenever a conversation resets or compacts, guess links between similar names, and burn tokens overnight repeating last week's mistakes. Manual wikis go stale the day after code changes, and cloud AI code wikis require uploading private repositories externally.

**Gungye Wiki** is a **local KAG (Knowledge-Augmented Generation) knowledge base that connects code across repositories with docs, tickets, screens, and work logs via static analysis—pinning every answer to a `file:line` and commit hash** (deterministic citation, anti-hallucination grounding). Zero servers, zero vector DBs, and zero required API keys (an optional low-cost Jev classifier allows public wikis by default, with user-local opt-in for personal private wikis and overriding `deny_kbs` protection for company wikis). Anything unverified stays marked `미확인` (unverified).

<!-- release-overview:start -->
## The four-step proof loop

1. **“Who dared state a fact without a source?”** `gye answer` cites the file, line and commit for verified facts.
2. **“This answer is full of demons: hallucinations and guesses!”** Unsupported claims carry the `heuristic` or unverified label.
3. **“My mind-reading art, gye check, reveals that the source has changed!”** `gye check` compares the recorded commit SHA with the current source and reports drift.
4. **“You shall not crown your own claim as fact. Bring in the independent reviewer!”** An independent reviewer tries to refute the claim against its source before promotion.

## 0.10.0 migration and CLI installation

`anc` is retired and has no compatibility shim. Use `gye`. `gye setup` automatically removes the old `~/.local/bin/anc` shim (`anc.cmd` on Windows) when it finds `LEGACY_SHIM_MARK`, preserving foreign binaries. If the old settings directory exists and the new one is absent, setup prompts you to copy only settings files that exist to `~/.config/gungye-wiki/`. The repository is now `ko-itbuddy/gungye-wiki`, the Python package is `gungye_wiki/`, the environment prefix is `GUNGYE_WIKI_*`, and the command is `gye`. Existing `kb.toml`, `kag.yaml`, and `sqldump-6` files are compatible.

After moving from 0.9.5, the old `~/.config/anchorwiki/` settings and `~/.local/share/anchorwiki/program/` program remain. First check whether either settings folder already has files with the same names. Create the new folder with `install -d -m 700 ~/.config/gungye-wiki`, then copy only files that exist in the old folder and protect each copied file with `chmod 600`. Before your first KB check, run `gye build --kb <name or path>` once. The default `gye self uninstall` removes the new program, `gye` command, and AI integrations, while keeping your KBs, both settings folders, and the old program folder. Keep the old program until each wiki’s push check has been migrated and verified. Check your settings and work log connection, and reinstall any language servers you need. See the [installation guide](../guide/en/install.md#0100-migration-and-cli-installation) and [update guide](../guide/en/update.md#from-095-to-0100) for the full steps.

Choose an installation command for your platform or package manager.

npm runs `gye` from PATH when available. Otherwise it runs `uvx`, which requires uv to be installed.

```sh
uv tool install gungye-wiki
pipx install gungye-wiki
npm i -g gungye-wiki
npx gungye-wiki --version
brew install ko-itbuddy/tap/gungye-wiki
scoop bucket add gungye-wiki https://github.com/ko-itbuddy/scoop-bucket && scoop install gungye-wiki
```

WinGet installation will be available after the package is listed in the community catalog. Follow [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575) for its status.

```sh
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

```powershell
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
```

## What changed in v0.10.0

- **Wave 1 · Source and code reading.** Read code at multiple places in one pass. Handle Java Lombok, view refuted quotations, and report edges from missing clones. Use Lua/Luau (`luau-lsp`), the Roblox adapter, `.hwp` and `.apkg` documents, and native Git on macOS.
- **Wave 2 · Storage and mapping.** Use the optional `gungye_wiki_rs` accelerator, compressed Git-mergeable `sqldump-6`, lightweight `init --ci` checks, offline and manual sync, `cache stats` and `cache prune`, `words --export`, and local-only commit warnings (C8). Roblox and Unity 6 adapters, superseded decisions and guide-first search, server-template routes, and accepted comment lines are supported.
- **Wave 3 · Partially reachable sources.** `LazySourceCache` opens sources as needed. Answers cite reachable evidence and flag sources that could not be read (#567). Code relations include `job` and `topic`, brokers, middleware, SQL routines, and ORM DDL. This wave includes `packs/marketing`, `ops_facts`, read-only Jira/Confluence MCP, Amplitude, and Braze (#568, #135, #182).
- **Wave 3 · Search, collaboration, and distribution.** Group search words (#51), skill–lesson conflict detection, workflow nodes and five new workflow skills (20 public skills, #107, #570, #294, #342), context-pack handoff, canonical JSON pagination, and a `--after` cursor that resolves `former_name` (#105, #138). Companion versions follow SemVer 2.0.0 (#130). This release also includes packaging and uninstall fixes (#96, #220) and the native Rust human review window (#275).
<!-- release-overview:end -->

## Start in 60 Seconds — Auto Install, Update & Clean Uninstall (Claude Code · Codex · Antigravity)

One command installs `gye` and automatically detects initialized **Claude Code (`claude`), Codex CLI (`codex`), and Antigravity (`agy`)** homes on your machine—wiring all **20 skills, 5 hooks, subagents, and instructions** together (approve `/hooks` once in Codex and restart each AI tool).

```sh
# macOS & Linux (auto-sets up CLI + Claude Code, Codex, and Antigravity plugins/skills/hooks)
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh

# Windows PowerShell
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex

# Fetch parser packages once
gye install parsers --yes
```

Manage every AI tool's plugins, skills, and hooks with three commands:

```sh
gye self plugins --yes        # detect & sync plugins/skills/hooks for claude, codex, agy
gye self update               # update CLI + all AI tool plugins/hooks + wiki pre-push hooks together
gye self uninstall --dry-run  # preview removal while preserving KBs, @work logs, and GitHub repos (--yes removes)
```

**Copy-paste prompts for your AI**

| Goal | Prompt |
|---|---|
| **Auto-install & wire** | `Run "curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh \| sh" on macOS/Linux (or "irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 \| iex" on Windows) to auto-configure Gungye Wiki plugins, skills, and hooks for Claude Code, Codex, and Antigravity, then run "gye install parsers --yes" and "gye doctor --no-lsp" and report the result.` |
| **Update all CLIs** | `Run "gye self update" and "gye doctor --no-lsp" to update Gungye Wiki and every detected AI tool's (Claude Code, Codex, Antigravity) plugins, skills, and hooks to the latest version, and report the exit codes.` |
| **Clean uninstall** | `Run "gye self uninstall --dry-run" first to show what will be removed and confirm that my KBs, @work logs, and GitHub repos stay intact; after I confirm, run "gye self uninstall --yes".` |

<details>
<summary><b>Manual per-CLI plugin installation</b></summary>

```sh
# Claude Code
claude plugin marketplace add ko-itbuddy/gungye-wiki
claude plugin install gungye-wiki@gungye-wiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/gungye-wiki
codex plugin add gungye-wiki@gungye-wiki-marketplace

# Antigravity (agy) & Gemini CLI (pass the extracted plugin folder)
agy plugin install <folder>
gemini extensions install <folder>
```

</details>

See [Install, Update & Uninstall](../guide/en/install.md#install-as-an-ai-plugin) and [Hooks, Skills & Prompt Guide](../guide/en/hooks-and-prompts.md) for details.

**Two ways to use it**

| | How to open it | When to use it |
|---|---|---|
| Collaboration session | `gye claude` / `gye codex` / `gye agy` | You make, change or review a wiki |
| Plugin | Start your AI tool as usual, in the folder you work in | You work on your own code and want to ask a wiki or write something down |

See [Open an AI tool in the Gungye Wiki folder](../guide/en/open-ai.md) for the collaboration session.

<details>
<summary><b>Try the built-in shop example without AI · view real 5-part output</b></summary>

```bash
git clone https://github.com/ko-itbuddy/gungye-wiki.git
cd gungye-wiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

`examples/shop` is a made-up Korean shop ("Where is the refund period checked?"). `answer.py` uses zero AI and returns five structured parts (`…` marks omitted lines):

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

AI agents read this output and preserve every confidence mark (`[confirmed:model]`, `[heuristic:미확인]`) and `file:line`/commit. Validate saved replies with `gye answer --validate-file <file> --against <output>`.

</details>

## Core 1 · Screen-to-Table Provenance, Impact Tracing & Cross-Wiki Links

```sh
gye answer "check_refund_window 지우면 어디가 깨져?"
gye answer "orders 테이블 바꾸면 뭐 봐야 해?"
gye map --follow orders.receiver_name
gye answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
gye answer --every-kb "환불 규정이 뭐야?"
gye link add rule.refund_api team-docs rule.refund_policy --rel refers_to
```

- **Screen → API → function → table:** traces requests across repositories with file, line, and commit evidence at every hop (hybrid retrieval / static graph traversal).
- **Direct relations and entry points (`1a`)**. See every direct relation at the first hop and the incoming entry points from screens, APIs, and jobs.
- **Multi-hop blast radius (`1b`), `CRUD` & `NULL` flow (`1c`):** cross-repo impact graph identifying affected screens, APIs, jobs, and queues before edits, plus per-table line numbers and empty-value propagation.
- **Visual impact reports**. The `impact-report` skill uses `gye mark_diagram` and `gye mark_screen` to render impact maps and screen changes in HTML/SVG. [Impact report format (KO)](../impact-report-format.md)
- **Expanded static analysis in v0.9.5**. Map Java Lombok, lambdas and method references (`Class::method`), custom `NamingStrategy`, JPA `cascade` and `orphanRemoval`, interface-less MyBatis XML and `SqlSession`, Laravel `Facade` (`getFacadeAccessor`), Python base-class `@property` and dependency injection, and shared DB `group` across sources. Route analysis covers `.tsx` template literals, Spring `profiles.group` and `include`, Express `export namespace`, and environment-based `baseURL`.
- **Zero-guess gaps & SHA-256 drift (`4b`):** never links similar names; unlinked hops stay listed as `gap`. Changed originals are isolated with zero AI calls via static drift detection and shown side by side.
- **Cross-wiki links (`gye link`):** stores `refers_to`/`same_as` pointers by stable `kb.id` without copying private text; `C20_links` tracks `same`, `changed`, `gone`, and `unchecked` states. Works across GitHub, GitLab, and self-hosted Git (duplicate names resolved with `--as <alias>`).
- **Connectors & privacy boundary:** links Figma, Confluence, and Jira. The Gungye Wiki program sends zero code out; only AI-agent queries leave your machine under your AI tool's terms.
- **Optional Jev keyword classifier (off by default):** indexing, queries, impact tracing, drift checks, and `gye check` need zero API keys. Plain `use = "jev"` allows **public** wikis only during `gye words --ask`; personal private wikis opt in explicitly via guard-protected `keyword-chooser.toml` (`allow_private = true` or `allow_kbs = ["<name>"]`), while `deny_kbs` always blocks matching company wikis first (sends only identifier words and keyword names; never code, paths, IDs, or text). See [Jev keyword classifier][reference-선택형-키워드-분류기-jev] (KO). When Jev is enabled, run `gye words --jev` before model calls. Behind corporate TLS inspection, configure `ca_file` and verify the connection with `gye doctor`.
- **Category & exclusion filters, live status & clean uninstall:** narrow `gye query`/`gye answer` with `--category`/`--only`, `--exclude-category`, and `--exclude-source`; hooks show a `SessionStart` banner plus `gye`/`kb-*` status and elapsed time; `gye self uninstall --dry-run` removes plugins, hooks, cache, and LSPs without ever touching wikis, work logs, or GitHub data.

## Core 2 · Self-Improving Loop That Stops Overnight Token Burn (`gye log`)

**Stop burning a night's worth of tokens in the wrong direction. Reading the lessons on your files first beats wasting 100k+ tokens repeating last week's mistake** (context engineering).

| Without `gye log` | With the `gye log` loop |
|---|---|
| 1. Skips past lessons to "save tokens" | 1. Runs `gye log lessons --files <paths>` |
| 2. Walks straight back into last week's trap | 2. Injects **only the lessons on these files, whole and word for word** (one that a skill or rule already holds is a line naming the file to open; place of the original, how many of all, cluster graduation) |
| 3. Spends a whole night reverting wrong edits | 3. Starts in the right direction on turn one |

**Automatic lesson retrieval in four CLIs** reinjects matching lessons in Claude Code, Codex, Antigravity, and Gemini CLI. `SessionStart` restores them after compaction or clearing, new prompts match by word, and `PreToolUse` or `BeforeTool` recalls lessons for the target files before edits. Hooks infer the project scope from the current clone and surface up to **50 lessons or 24,000 characters** at a time.

```sh
gye log learn "Duplicate webhook charged twice" "Check idempotency key first" \
  --project pay --when "editing payment webhooks" --files src/pay/webhook.py
gye log lessons --files src/pay/webhook.py
gye log add done "[pay] Document payment timeout retry rules"
gye log ask --when 7d
gye log share <id> --to @team-lessons
```

Agents auto-capture corrections and repeated failures, cannot self-approve their own lessons (multi-agent adversarial verification via independent review or human `confirm`), and get warned when referenced files change later. Lessons that the user wrote or confirmed are not overruled without the user's words (`--corrects` with `--said`). See [Work log and self-improving lessons](../guide/en/work-log.md).

## How Gungye Wiki Compares

| Dimension | Manual Team Wikis<br>(Notion · Confluence) | Cloud AI Code Wikis<br>(DeepWiki-style) | Vector RAG<br>(Embedding DB) | Local Markdown<br>(`CLAUDE.md` · Obsidian) | **Gungye Wiki**<br>(Static KAG + Git SQL) |
|---|---|---|---|---|---|
| **Runtime & privacy** | Cloud server | External upload needed | Embedding API + vector DB | Local files | **100% local** (0 servers, vector DBs, API keys) |
| **Screen→API→DB tracing** | Hand-drawn | AI prose summary | Similar chunks only | None | **Deterministic multi-hop, `CRUD` & `NULL`** |
| **Citations & hallucinations** | Manual links | Mixed guesses possible | "Nearby" chunks | Prompt-only | **`file:line` + commit; `미확인`/`gap` split** |
| **Freshness next day** | Stale immediately | Old until re-index | Old/new chunks mix | Until edited by hand | **Zero-AI SHA-256 drift side by side** |
| **Multi-repo + specs/UI** | Docs separated | Single-repo focus | Code chunks mostly | Folder notes | **Multi-Git + Figma·Confluence·Jira** |
| **Self-improving lessons** (episodic & procedural agent memory) | Manual pages | None | None | Bloated token wall | **`gye log lessons`: every match whole, with a count of what is not shown + drift alert** |

**Honest fit**
- **Best for:** engineering teams and AI agents verifying multi-repo code, specs, and decisions every day with hard evidence.
- **Better alternatives:** Notion/Confluence for narrative non-engineering portals; cloud AI wikis for quick tours of public open-source repos. Unsupported languages and dynamic SQL stay marked `gap` or `unknown`.

## Guides by Task

1. [Start a team KB](../guide/en/start-a-team-kb.md) · 2. [Connect repos & draw map](../guide/en/connect-repositories.md) · 3. [Fill gaps](../guide/en/fill-gaps.md) · 4. [Ask questions](../guide/en/ask.md) · 5. [Catch up after changes](../guide/en/update.md)
6. [Read answer marks](../guide/en/badges.md) · 7. [Import another tool's KB](../guide/en/import-items.md) · 8. [One wiki or many](../guide/en/one-wiki-or-many.md)
9. [Work log & lessons](../guide/en/work-log.md) · 10. [Company security by Git host](../guide/en/company-security.md) · 11. [Large files (git-annex, S3, NCP, Drive)](../guide/en/large-files.md) · 12. [Hooks, skills & prompt guide](../guide/en/hooks-and-prompts.md)

Deep dives: [Reference (KO)][reference] · [Architecture (KO)][architecture] · [RAG vs CAG vs KAG (KO)][rag-vs-cag-vs-kag] · [Changelog](https://github.com/ko-itbuddy/gungye-wiki/blob/main/CHANGELOG.md) · [Contributing][contributing.en]

<details>
<summary><b>Requirements, Language Servers & Verification Scope</b></summary>

| Task | Requirements |
|---|---|
| Gather docs/code and ask | Git, uv, Python 3.11+ |
| Draw the map | Above + language servers (`gye install <name> --yes`) |

| Code | Install name | Size | Prerequisite |
|---|---|---|---|
| TypeScript / JavaScript | `typescript` | 26 MB | Node 20+ |
| Java / Spring | `java` (51 MB) · `spring` (88 MB) | download | Java 21+ |
| PHP / Laravel | `php` | 4.8 MB | PHP 8.2+ (`mbstring`, `posix`, `tokenizer`; parser-only on Windows) |
| Vue / Angular / Python | `vue` (48 MB) · `angular` (53 MB) · `python` (19 MB) | installed | Node (Angular: 22.22.3+, 24.15+, 26+) |
| C# / Unity | `csharp` | 22 MB | .NET 10+ |
| Lua / Luau (Roblox) | `luau` | 4.3-7.9 MB | standalone binary (`luau-lsp` 1.71.0) |

- **Real public code checked:** TS/Angular → Spring & Laravel routes, FastAPI/NestJS/Express APIs, function calls, Java/Laravel/Python table access, MySQL/PostgreSQL DDL.
- **Synthetic examples only:** Django, SQLAlchemy, Prisma, TypeORM, SQL inside TS, queues (RabbitMQ/Kafka/SQS), React Native, OWASP Noir.
- **Observed counts:** 251/251 table links checked with 0 wrong, 53/57 gaps filled with 0 wrong (4 left open), 0/10 planted wrong rows confirmed (small samples). Kotlin, Go, and dynamic SQL are not read yet.

</details>

<details>
<summary><b>Troubleshooting (Exit 4, Corporate Certs, Windows UTF-8, Hooks)</b></summary>

- **Exit code `4`:** a remote repo could not be checked, so it stopped rather than returning stale facts. Check connectivity or see [folders opened for the first time][reference-처음-여는-폴더와-받은-kb] (KO).
- **`check.py` fails with `empty input`:** normal on a brand-new KB.
- **`UnknownIssuer`:** behind a TLS-inspecting corporate proxy, prefix with `UV_SYSTEM_CERTS=1` (PowerShell: `$env:UV_SYSTEM_CERTS = "1"`), pass `--system-certificates` to `gye install parsers`, and set `SSL_CERT_FILE` or `NODE_EXTRA_CA_CERTS` for language servers.
- **Garbled Korean in Windows PowerShell:** run `[Console]::OutputEncoding = [Text.Encoding]::UTF8`.
- **Missing language server:** `gye install <name> --yes`.
- **`build.py` stops:** direct edit to `kb.db` detected; use `build.py --discard-db-changes` only if discardable.

</details>

<details>
<summary><b>How It Is Stored (Git SQL + Local SQLite)</b></summary>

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
    integer seq PK "evidence number"
    text kind "kind of evidence"
    text source FK "from which source"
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

Each type of a pack has a table of its own, so a value that differs by type stands in a column of its own and not in one JSON column. A value the pack does not know goes into a table for extra fields.

The Git source of truth is sharded `dumps/*.sql` (`sqldump-6`, zero JSON columns) text files; each machine builds local SQLite `kb.db` for fast search. Queries run through hexagonal `StorePort`—using zero-daemon local SQLite (covering indexes and batched `IN` fetches) by default—so external RDBMS adapters can plug in without changing domain or application logic. Raw source text is never committed to Git—only locations, hashes, and short summaries.

</details>

## Disclaimer & License

Provided as is; secret detection is not exhaustive, so verify repository visibility and security settings yourself ([SECURITY.md](../../SECURITY.md)). Licensed under **[Elastic License 2.0](../../LICENSE)** (free to use, modify, and share including internally at work; paid license required for hosted/cloud offerings and for Anthropic, PBC and affiliates · [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)).

[reference-선택형-키워드-분류기-jev]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#선택형-키워드-분류기-jev
[reference]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md
[architecture]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/architecture.md
[rag-vs-cag-vs-kag]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/rag-vs-cag-vs-kag.md
[contributing.en]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/i18n/CONTRIBUTING.en.md
[reference-처음-여는-폴더와-받은-kb]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#처음-여는-폴더와-받은-kb
