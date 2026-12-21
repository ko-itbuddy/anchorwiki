# KAG Wiki Harness

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | **Español** | [Deutsch](README.de.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/kag-wiki-harness&type=Date)](https://star-history.com/#ko-itbuddy/kag-wiki-harness&Date)

Un **KAG Wiki Harness local Cross-Git-Repo** sin claves API ni bases vectoriales. Unifica múltiples repositorios Git, unidades Figma, páginas de Confluence, tickets de **Jira** (`packs/jira-tickets`) y normas en SQLite FTS5 + grafo de conocimiento hexagonal, exigiendo enlaces `origin_url` y plantillas Markdown estándar en cada evidencia externa.

Las herramientas estáticas de Python (`sync.py` y `answer.py`) verifican **hashes de commit Git y revisiones de documentos** con **0 llamadas a IA**, generando un `AnswerPacket` estandarizado para que la IA lo explique con el mínimo consumo de tokens.

- **Diagramas Archify**: [Arquitectura](../diagrams/kag-architecture.html) · [ERD de 12 tablas](../diagrams/kag-schema-erd.html)
- **Guías**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Convenciones](../conventions.md) · [Licencias](../../THIRD_PARTY_LICENSES.md) · [Contribuir](../../CONTRIBUTING.md)

## Instalación en 1 prompt
```text
Clona https://github.com/ko-itbuddy/kag-wiki-harness, ejecuta `uv run scripts/install.py --verify --print-modes` y resume el estado en español.
```

## 5 Modos de uso
Plugins (`claude`/`codex`/`agy`/`gemini`) · Orquestadores (`herdr-core`/`herdr`/`orca`) · `skillshare` mínimo contexto · MCP `context-mode` (ELv2 externo) · `Ollama` local gratuito.

## Agenda
- [ ] **GUI nativa en Rust (`kag-wiki-gui`)**: explorador de grafo multi-repo, visor de paquetes imagen+documento y bandeja de revisión.

## Licencia
**[MIT License with Anthropic Commercial Exception](../../LICENSE)** — MIT gratuito para uso general; Anthropic, PBC y afiliados requieren licencia comercial de pago.
