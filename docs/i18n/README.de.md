# KAG Wiki Harness

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | **Deutsch**

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/kag-wiki-harness&type=Date)](https://star-history.com/#ko-itbuddy/kag-wiki-harness&Date)

Ein lokales **Cross-Git-Repo KAG Wiki Harness** ohne API-Schlüssel und ohne Vektordatenbank. Verbindet mehrere Git-Repositories, Figma-Einheiten, Confluence-Seiten, **Jira-Tickets** (`packs/jira-tickets`) und Richtlinien in einem hexagonalen SQLite-FTS5-Wissensgraphen — inklusive verpflichtender `origin_url`-Links und standardisierter Markdown-Vorlagen.

Statische Python-Skripte (`sync.py` / `answer.py`) prüfen **Git-Commit-Hashes und Dokumentrevisionen** vor dem Lesen/Schreiben mit **0 KI-Aufrufen** und liefern standardisierte `AnswerPacket`-Tabellen.

- **Archify-Diagramme**: [Architektur](../diagrams/kag-architecture.html) · [12-Tabellen-ERD](../diagrams/kag-schema-erd.html)
- **Doku**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Konventionen](../conventions.md) · [Lizenzen](../../THIRD_PARTY_LICENSES.md) · [Mitwirken](../../CONTRIBUTING.md)

## 1-Prompt-Installation
```text
Klone https://github.com/ko-itbuddy/kag-wiki-harness, führe `uv run scripts/install.py --verify --print-modes` aus und fasse das Ergebnis auf Deutsch zusammen.
```

## 5 Betriebsmodi
Plugins (`claude`/`codex`/`agy`/`gemini`) · Orchestratoren (`herdr-core`/`herdr`/`orca`) · `skillshare` Minimal-Kontext · externes `context-mode` MCP (ELv2) · lokales kostenloses `Ollama`.

## Agenda
- [ ] **Native Rust-GUI (`kag-wiki-gui`)**: Cross-Repo-Graph-Explorer, Bild+Dokument-Bundle-Viewer und Drift-/Review-Posteingang.

## Lizenz
**[MIT License with Anthropic Commercial Exception](../../LICENSE)** — kostenlose MIT-Lizenz für alle außer Anthropic, PBC und verbundenen Unternehmen (kostenpflichtige kommerzielle Lizenz erforderlich).
