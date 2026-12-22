<img src="../assets/banner.svg" alt="AnchorWiki: cada respuesta unida a su fuente" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | **Español** | [Deutsch](README.de.md)

AnchorWiki es un **harness KAG local Cross-Git-Repo** sin claves API ni bases vectoriales. Reúne múltiples repositorios Git, unidades Figma, páginas de Confluence, tickets de **Jira** (`packs/jira-tickets`) y normas en un SQLite FTS5 + grafo de conocimiento hexagonal donde se buscan juntos, exigiendo enlaces `origin_url` y plantillas Markdown estándar en cada evidencia externa. Las aristas de llamada solo se crean cuando el analizador confirma el destino, dentro de un mismo repositorio fuente; todavía no hay enlaces entre repositorios ni por HTTP, colas o tablas.

Las herramientas estáticas de Python (`sync.py` y `answer.py`) comprueban cambios en **repositorios Git y carpetas de documentos** con **0 llamadas a IA** (`answer.py` lo hace antes de responder, las fuentes de un repositorio Git distinto del de la KB, con remoto `origin`, se descargan y se leen en su estado remoto más reciente en cada comando, sin forma de omitirlo (código de salida 4 si no se puede acceder; los cambios sin commit o sin push no se leen); las fuentes del propio repositorio de la KB (leídas sin red, con aviso si la KB está atrasada) o sin `origin` se revisan como máximo cada 30 minutos por defecto; Figma, Confluence y Jira se actualizan con `connect.py <name> sync`), generando un `AnswerPacket` estandarizado para que la IA lo explique con el mínimo consumo de tokens. `answer.py` y `query.py` nunca escriben los volcados; los originales cambiados o eliminados quedan fuera de las tablas de resultados (`--include-stale` los muestra etiquetados).

- **Diagramas Archify**: [Arquitectura](../diagrams/kag-architecture.html) · [ERD de 12 tablas](../diagrams/kag-schema-erd.html)
- **Guías**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Convenciones](../conventions.md) · [Licencias](../../THIRD_PARTY_LICENSES.md) · [Contribuir](../../CONTRIBUTING.md)

## Cross-Agent / Cross-AI

Una sola base de conocimiento para Claude Code, Codex CLI, Antigravity y Gemini CLI.
Pregunte desde cualquiera: los mismos scripts de Python consultan la base y adjuntan las fuentes; la redacción de la explicación puede variar.
La configuración de todos los agentes se genera desde un único `agent-src/`.

| Agente | Instalación: archivos del repo clonado · archivo de plugin |
|---|---|
| Claude Code | clone: `CLAUDE.md` · `.claude/` · plugin `.claude-plugin/marketplace.json` |
| Codex CLI | clone: `AGENTS.md` · `.codex/` · `.agents/skills/` · plugin `.claude-plugin/marketplace.json` |
| Antigravity (`agy`) | clone: `.agents/` · plugin `plugins/anchorwiki/` |
| Gemini CLI | clone: `GEMINI.md` · `.gemini/` · plugin `gemini-extension.json` |

## Por qué creé AnchorWiki

RAG solía traer fragmentos que parecían similares e inventar con ellos algo verosímil. CAG, que mete todo el material de una vez, costaba más cuanto más material había. Tampoco me gustaba que el conocimiento reunido con esfuerzo se guardara sin un formato definido.

Buscando una solución llegué a KAG (generación aumentada con conocimiento). El conocimiento solo se guarda si cumple un formato definido, y cada respuesta indica de dónde viene. Lo que no está comprobado se marca como "미확인" (sin verificar).

El trabajo lo hacen primero las herramientas de análisis estático. Con los hashes de Git, entre otros medios, distinguen lo que cambió y buscan lo necesario; la IA lee ese resultado y lo explica. Quiero seguir reduciendo al máximo los tokens que usa la IA. Por ahora el análisis de código solo cubre Python; los demás lenguajes aún no tienen extractor.

### [Lo que se tomó de KAG](https://arxiv.org/abs/2409.13731)

- **Conocimiento en tres capas:** los hechos que pasaron la revisión, los hechos aún sin verificar y los fragmentos del texto original se guardan por separado.
- **Unir conocimiento y original:** se va directamente del hecho al original y del original al hecho.
- **Alinear palabras:** si se registran otras palabras con el mismo significado, se buscan juntas.
- **Buscar por pasos:** una vez fijado el orden de búsqueda, el programa lo ejecuta tal cual, y si no basta, la IA replanifica hasta 3 veces.

No se tomaron la búsqueda vectorial, el modelo dedicado a planificar ni la clasificación al estilo PageRank.

## Qué viene incluido y cómo conectar otra herramienta

De serie lee código Git (Python), documentos, leyes y normas, artículos científicos y capturas de páginas web. Incluye conectores para Figma, Confluence y Jira.

El proyecto es hexagonal: el núcleo se comunica con las herramientas externas mediante interfaces fijas (puertos). Para otra herramienta se escribe un adaptador que cumpla el puerto y se usa. Los puertos están en `kagkit/ports/protocols.py`. Hoy no basta con el archivo del adaptador; también hay que editar los archivos de registro.

1. **Implementar**: escriba `ConnectorPort`(`kind`, `parse_target`, `current_revision`, `list_units`, `sync_unit`) en `kagkit/adapters/connectors/<name>.py`.
2. **Registrar**: añádalo a `make_connector` en `scripts/_wiring.py` y a la lista de nombres de `scripts/connect.py`.
3. **Verificar**: ejecute los comandos siguientes y compruebe que la respuesta final muestra el enlace al original.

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
uv run scripts/answer.py --kb kb-test "pregunta"
```

Archivos que hay que tocar para una herramienta nueva (comprobado con un conector ficticio):

- `kagkit/adapters/connectors/<name>.py` (archivo nuevo)
- `scripts/_wiring.py`
- `scripts/connect.py`

Para tratar documentos como un nuevo tipo de evidencia, implemente también `EvidenceAdapter`. Archivos:

- `kagkit/adapters/evidence/<name>_adapter.py` (archivo nuevo)
- `kagkit/domain/pack_schema.py`
- `scripts/_wiring.py`
- `packs/<pack>/evidence.toml`
- `packs/<pack>/extract.toml`

Con los archivos anteriores funcionan la ingesta, la compilación y las respuestas. La extracción automática de elementos no funciona para un nuevo tipo de evidencia. Para exigir el enlace original, o tener plantilla, etiqueta de ubicación o comprobación de identidad del original propias de su herramienta, edite además `kagkit/domain/design_unit.py`, `kagkit/domain/yaml_config.py`, `kagkit/domain/answer_schema.py`, `kagkit/application/connect_uc.py`.

## Instalación en 1 prompt
```text
Clona https://github.com/ko-itbuddy/anchorwiki, ejecuta `uv run scripts/install.py --verify --print-modes` y resume el estado en español.
```

## 5 Modos de uso
Plugins · Orquestadores (`herdr-core`/`herdr`/`orca`) · `skillshare` mínimo contexto · MCP `context-mode` (ELv2 externo) · `Ollama` local gratuito.

## Agenda
- [ ] **GUI nativa en Rust (`anchorwiki-gui`)**: explorador de grafo multi-repo, visor de paquetes imagen+documento y bandeja de revisión.

## Licencia
**[MIT License with Anthropic Commercial Exception](../../LICENSE)** — MIT gratuito para uso general; Anthropic, PBC y afiliados requieren licencia comercial de pago.

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
