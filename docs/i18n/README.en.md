<img src="../assets/banner.svg" alt="AnchorWiki: every answer, pinned to its source" width="100%">

# AnchorWiki

> [한국어](../../README.md) | **English** | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [Deutsch](README.de.md)

AnchorWiki is a local, **zero-API-key, zero-vector Cross-Git-Repo KAG harness** that collects multiple Git repositories, Figma unit frames/components, Confluence wiki pages, Jira tickets, and policy docs into one hexagonal SQLite FTS5 + knowledge graph store that you search together. Every external Figma/Confluence/Jira unit enforces a clickable `origin_url` provenance link and standardized Markdown template sections. Call edges are created only when the analyzer confirms the target, within one source repository; there are no cross-repository call, HTTP, queue or table links yet.

Static Python tools (`sync.py` & `answer.py`) check **Git repositories and document folders** for changes (`answer.py` does so before answering, sources in a Git repository other than the KB's, with an `origin` remote, are fetched and read from their latest remote state on every command, with no way to skip it (exit 4 if unreachable; uncommitted or unpushed changes are not read); sources in the KB's own repository (read offline from the local checkout, with a warning when the KB is behind its upstream) or without `origin` are re-checked at most every 30 minutes by default; Figma, Confluence and Jira are refreshed with `connect.py <name> sync`), producing standardized provenance tables with **zero AI calls**, so AI agents only explain verified facts using minimal tokens. `answer.py` and `query.py` never write the dumps; changed or removed originals are left out of the result tables (`--include-stale` shows them, labelled).

- **Interactive Archify Diagrams**: [Architecture](../diagrams/kag-architecture.html) · [12-Table ERD](../diagrams/kag-schema-erd.html)
- **Deep Dives**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Architecture](../architecture.md) · [Figma / Confluence / Jira Conventions](../conventions.md) · [Third-Party Licenses](../../THIRD_PARTY_LICENSES.md) · [Contributing](../../CONTRIBUTING.md)

## Cross-Agent / Cross-AI

One knowledge base, used from Claude Code, Codex CLI, Antigravity and Gemini CLI.
Whichever you ask from, the same Python scripts query the knowledge base and attach the sources; the wording of the explanation can differ.
Every agent's configuration is generated from the single `agent-src/`.

| Agent | Install: files read when you open the cloned repo · plugin file |
|---|---|
| Claude Code | clone: `CLAUDE.md` · `.claude/` · plugin `.claude-plugin/marketplace.json` |
| Codex CLI | clone: `AGENTS.md` · `.codex/` · `.agents/skills/` · plugin `.claude-plugin/marketplace.json` |
| Antigravity (`agy`) | clone: `.agents/` · plugin `plugins/anchorwiki/` |
| Gemini CLI | clone: `GEMINI.md` · `.gemini/` · plugin `gemini-extension.json` |

## Why I Built AnchorWiki

RAG would fetch pieces that looked similar and make up something plausible from them. CAG, which puts all the material in at once, cost more as the material grew. I also disliked knowledge I had worked to collect being stored without a set format.

Looking for a way led to KAG (Knowledge-Augmented Generation). Knowledge is stored only if it fits a set format, and every answer says where it came from. What has not been verified is marked "미확인" (unverified).

Static analysis tools do the work first. They use Git hashes and the like to pick out what changed and find what is needed, and the AI reads that result and explains it. I want to keep reducing the tokens the AI uses as far as possible. Code analysis currently covers Python only; other languages have no extractor yet.

### [What Was Taken from KAG](https://arxiv.org/abs/2409.13731)

- **Three layers of knowledge:** facts that passed review, facts still unverified, and pieces of the original text are kept apart.
- **Linking knowledge and source:** you go straight from a fact to its source, and from a source to its facts.
- **Matching words:** register other words with the same meaning and they are searched together.
- **Searching in steps:** once the search order is set, the program runs it as written, and if that falls short the AI replans up to 3 times.

Vector search, a dedicated planning model and PageRank-style ranking were not taken.

## What Is Built In and How to Connect Another Tool

Out of the box it reads Git code (Python), documents, laws and regulations, papers and web page snapshots. Connectors for Figma, Confluence and Jira are included.

The project is hexagonal: the core meets outside tools through fixed interfaces (ports). For another tool, you write an adapter that fits the port and use it. The ports are in `kagkit/ports/protocols.py`. Today the adapter file alone is not enough; the registration files need an edit too.

1. **Implement**: write `ConnectorPort`(`kind`, `parse_target`, `current_revision`, `list_units`, `sync_unit`) in `kagkit/adapters/connectors/<name>.py`.
2. **Register**: add it to `make_connector` in `scripts/_wiring.py` and to the name list in `scripts/connect.py`.
3. **Verify**: run the commands below and check that the final answer shows the source link.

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
uv run scripts/answer.py --kb kb-test "question"
```

Files to touch for a new tool (checked with a dummy connector):

- `kagkit/adapters/connectors/<name>.py` (new file)
- `scripts/_wiring.py`
- `scripts/connect.py`

To treat documents as a new evidence kind, also implement `EvidenceAdapter`. Files to touch:

- `kagkit/adapters/evidence/<name>_adapter.py` (new file)
- `kagkit/domain/pack_schema.py`
- `scripts/_wiring.py`
- `packs/<pack>/evidence.toml`
- `packs/<pack>/extract.toml`

The files above are enough for ingest, build and answering. Automatic item extraction does not work for a new evidence kind. For a mandatory source link, document template, location label or same-original check specific to your tool, also edit `kagkit/domain/design_unit.py`, `kagkit/domain/yaml_config.py`, `kagkit/domain/answer_schema.py`, `kagkit/application/connect_uc.py`.

## 1-Prompt Install

Paste this into your AI agent:

```text
Clone https://github.com/ko-itbuddy/anchorwiki into the current folder, run `uv run scripts/install.py --verify --print-modes`, and summarize the setup status.
```

Behind a TLS-inspecting proxy (`UnknownIssuer`), prefix `uv` commands with `UV_SYSTEM_CERTS=1`.

## 5 Operating Modes
1. **Installable Plugins**: `.claude-plugin/marketplace.json`, `plugins/anchorwiki/plugin.json`, `gemini-extension.json`.
2. **Orchestrator Multi-Space Collaboration**: Auto-detects `herdr-core` (`hc` + `herdr-app`) → `herdr` CLI → `orca` (`uv run scripts/collab.py detect`).
3. **Minimal Context with `skillshare`**: `.skillignore` profiles (`uv run scripts/skill_share.py budget` / `profile minimal|core|connectors|all`).
4. **Companion `context-mode` MCP**: Isolate large outputs outside context (optional external tool, ELv2 license — not bundled).
5. **Local Free Ollama Reader**: `KAG_READER_BACKEND=ollama uv run scripts/reader.py summarize --file <doc> --model qwen2.5:3b`.

## DB-First Answer Flow & Sync Modes
```bash
uv run scripts/answer.py --kb examples/shop/kb "Where is the refund window checked?"
uv run scripts/answer.py --kb examples/shop/kb --format json "refund"
uv run scripts/sync.py schedule --kb kb --every-minutes 5
```
All defaults (sync modes, Figma/Confluence conventions, model seats, answer format) live in [`kag.yaml`](../../kag.yaml).

## Default Models (`agent-src/models.toml`)
- **Claude Code**: lead `sonnet`, `kb-reader` `haiku` (`omitClaudeMd: true`), `kb-reviewer` `sonnet`
- **Codex CLI**: lead `gpt-5.4`, `kb-reader` `gpt-5.1-codex-mini` (`include_instructions = false`), `kb-reviewer` `gpt-5.4`
- **Antigravity**: lead `Orchestrator (Neon)` / `flash`, `kb-reader` `flash_lite`, `kb-reviewer` `pro`
- **Gemini CLI**: lead `gemini-2.5-pro`, `kb-reader` `gemini-2.5-flash-lite`, `kb-reviewer` `gemini-2.5-pro`
- **Local**: `ollama` (`qwen2.5:3b` text / `llava:7b` vision)

## Agenda & Roadmap
- [x] Cross-Git-Repo static sync + standardized `AnswerPacket`
- [x] Figma, Confluence & Jira connectors (`packs/jira-tickets`) + mandatory `origin_url` + external `0700` image+doc bundles + keyword schema
- [x] Claude / Codex / Antigravity / Gemini plugins + `herdr-core` / `herdr` / `orca` collaboration
- [ ] **Rust-based native GUI tool (`anchorwiki-gui`)**: cross-repo graph explorer, image+doc bundle viewer, drift & review inbox, one-click sync dashboard.

## Contributing & License
- PRs welcome! See [CONTRIBUTING.md](../../CONTRIBUTING.md) and run `uv run scripts/security_audit.py --include-git-history`.
- Licensed under **[MIT License with Anthropic Commercial Exception](../../LICENSE)**: free MIT license for everyone except Anthropic, PBC and its affiliates (paid commercial license required).

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
