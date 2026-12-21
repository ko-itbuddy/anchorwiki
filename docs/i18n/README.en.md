# KAG Wiki Harness

> [한국어](../../README.md) | **English** | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [Deutsch](README.de.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/kag-wiki-harness&type=Date)](https://star-history.com/#ko-itbuddy/kag-wiki-harness&Date)

A local, **zero-API-key, zero-vector Cross-Git-Repo KAG Wiki Harness** that unifies multiple Git repositories, Figma unit frames/components, Confluence wiki pages, Jira tickets, and policy docs in a hexagonal SQLite FTS5 + knowledge graph store. Every external Figma/Confluence/Jira unit enforces a clickable `origin_url` provenance link and standardized Markdown template sections.

Static Python tools (`sync.py` & `answer.py`) verify **Git commit hashes and document revisions** before reading or writing, producing standardized provenance tables with **zero AI calls**, so AI agents only explain verified facts using minimal tokens.

- **Interactive Archify Diagrams**: [Architecture](../diagrams/kag-architecture.html) · [12-Table ERD](../diagrams/kag-schema-erd.html)
- **Deep Dives**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Architecture](../architecture.md) · [Figma / Confluence / Jira Conventions](../conventions.md) · [Third-Party Licenses](../../THIRD_PARTY_LICENSES.md) · [Contributing](../../CONTRIBUTING.md)

## 1-Prompt Install

Paste this into Claude Code, Codex CLI, Antigravity, or Gemini CLI:

```text
Clone https://github.com/ko-itbuddy/kag-wiki-harness into the current folder, run `uv run scripts/install.py --verify --print-modes`, and summarize the setup status.
```

Behind a TLS-inspecting proxy (`UnknownIssuer`), prefix `uv` commands with `UV_SYSTEM_CERTS=1`.

## 5 Operating Modes
1. **Installable Plugins**: `.claude-plugin/marketplace.json` (Claude Code / Codex), `plugins/kag-wiki-harness/plugin.json` (Antigravity), `gemini-extension.json` (Gemini CLI).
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
- [ ] **Rust-based native GUI tool (`kag-wiki-gui`)**: cross-repo graph explorer, image+doc bundle viewer, drift & review inbox, one-click sync dashboard.

## Contributing & License
- PRs welcome! See [CONTRIBUTING.md](../../CONTRIBUTING.md) and run `uv run scripts/security_audit.py --include-git-history`.
- Licensed under **[MIT License with Anthropic Commercial Exception](../../LICENSE)**: free MIT license for everyone except Anthropic, PBC and its affiliates (paid commercial license required).
