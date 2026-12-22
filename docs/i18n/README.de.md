<img src="../assets/banner.svg" alt="AnchorWiki: jede Antwort mit ihrer Quelle" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | **Deutsch**

AnchorWiki ist ein lokales **Cross-Git-Repo KAG-Harness** ohne API-Schlüssel und ohne Vektordatenbank. Es sammelt mehrere Git-Repositories, Figma-Einheiten, Confluence-Seiten, **Jira-Tickets** (`packs/jira-tickets`) und Richtlinien in einem gemeinsam durchsuchbaren, hexagonalen SQLite-FTS5-Wissensgraphen — inklusive verpflichtender `origin_url`-Links und standardisierter Markdown-Vorlagen. Aufrufkanten entstehen nur, wenn der Analyzer das Ziel bestätigt, und nur innerhalb eines Quell-Repositorys; repositoryübergreifende Aufrufe sowie HTTP-, Queue- oder Tabellenverbindungen gibt es noch nicht.

Statische Python-Skripte (`sync.py` / `answer.py`) prüfen **Git-Repositories und Dokumentordner** auf Änderungen mit **0 KI-Aufrufen** (`answer.py` tut das vor dem Antworten, Quellen in einem anderen Git-Repository als dem der KB mit `origin`-Remote werden bei jedem Befehl per fetch auf dem neuesten Remote-Stand gelesen, ohne Möglichkeit zum Überspringen (Exit-Code 4, wenn nicht erreichbar; nicht committete oder nicht gepushte Änderungen werden nicht gelesen); Quellen im KB-eigenen Repository (offline aus dem lokalen Checkout, mit Warnung, wenn die KB zurückliegt) und Quellen ohne `origin` werden standardmäßig höchstens alle 30 Minuten geprüft; Figma, Confluence und Jira werden mit `connect.py <name> sync` aktualisiert) und liefern standardisierte `AnswerPacket`-Tabellen. `answer.py` und `query.py` schreiben die Dumps nie; geänderte oder entfernte Originale fehlen in den Ergebnistabellen (`--include-stale` zeigt sie gekennzeichnet).

- **Archify-Diagramme**: [Architektur](../diagrams/kag-architecture.html) · [12-Tabellen-ERD](../diagrams/kag-schema-erd.html)
- **Doku**: [RAG vs CAG vs KAG](../rag-vs-cag-vs-kag.md) · [Konventionen](../conventions.md) · [Lizenzen](../../THIRD_PARTY_LICENSES.md) · [Mitwirken](../../CONTRIBUTING.md)

## Cross-Agent / Cross-AI

Eine Wissensbasis für Claude Code, Codex CLI, Antigravity und Gemini CLI.
Egal, womit Sie fragen: dieselben Python-Skripte durchsuchen die Wissensbasis und hängen die Quellen an; die Erklärung kann anders formuliert sein.
Die Konfiguration aller Agenten wird aus dem einen `agent-src/` erzeugt.

| Agent | Installation: Dateien im geklonten Repo · Plugin-Datei |
|---|---|
| Claude Code | clone: `CLAUDE.md` · `.claude/` · Plugin `.claude-plugin/marketplace.json` |
| Codex CLI | clone: `AGENTS.md` · `.codex/` · `.agents/skills/` · Plugin `.claude-plugin/marketplace.json` |
| Antigravity (`agy`) | clone: `.agents/` · Plugin `plugins/anchorwiki/` |
| Gemini CLI | clone: `GEMINI.md` · `.gemini/` · Plugin `gemini-extension.json` |

## Warum ich AnchorWiki gebaut habe

RAG holte oft Stücke, die ähnlich aussahen, und erfand daraus etwas Plausibles. CAG, das das gesamte Material auf einmal hineingibt, wurde mit wachsendem Material auch teurer. Es gefiel mir auch nicht, dass mühsam gesammeltes Wissen ohne festes Format gespeichert wird.

Die Suche nach einem Weg führte zu KAG (Knowledge-Augmented Generation). Wissen wird nur gespeichert, wenn es einem festen Format entspricht, und jede Antwort nennt, woher die Aussage stammt. Was nicht bestätigt ist, wird als „미확인“ (unbestätigt) vermerkt.

Die Arbeit erledigen zuerst statische Analysewerkzeuge. Sie erkennen unter anderem anhand von Git-Hashes, was sich geändert hat, und suchen das Nötige heraus; die KI liest dieses Ergebnis und erklärt es. Ich möchte die Token, die die KI verbraucht, so weit wie möglich weiter senken. Die Codeanalyse unterstützt derzeit nur Python; für andere Sprachen gibt es noch keinen Extraktor.

### [Was von KAG übernommen wurde](https://arxiv.org/abs/2409.13731)

- **Wissen in drei Schichten:** geprüfte Fakten, noch unbestätigte Fakten und Stücke des Originaltexts werden getrennt abgelegt.
- **Wissen und Original verbinden:** vom Fakt geht es direkt zum Original und vom Original zum Fakt.
- **Wörter abgleichen:** eingetragene Wörter mit gleicher Bedeutung werden mitgesucht.
- **In Schritten suchen:** ist die Suchreihenfolge festgelegt, führt das Programm sie genau so aus; reicht das nicht, plant die KI bis zu 3 Mal neu.

Vektorsuche, ein eigenes Planungsmodell und ein Ranking nach PageRank-Art wurden nicht übernommen.

## Was eingebaut ist und wie man ein anderes Werkzeug anbindet

Von Haus aus liest es Git-Code (Python), Dokumente, Gesetze und Vorschriften, Fachartikel und gespeicherte Webseiten. Connectoren für Figma, Confluence und Jira sind enthalten.

Das Projekt ist hexagonal aufgebaut: Der Kern spricht mit externen Werkzeugen über feste Schnittstellen (Ports). Für ein weiteres Werkzeug schreibt man einen passenden Adapter und nutzt ihn. Die Ports stehen in `kagkit/ports/protocols.py`. Derzeit reicht die Adapterdatei allein nicht; auch die Registrierungsdateien müssen geändert werden.

1. **Umsetzen**: `ConnectorPort`(`kind`, `parse_target`, `current_revision`, `list_units`, `sync_unit`) in `kagkit/adapters/connectors/<name>.py` implementieren.
2. **Registrieren**: in `make_connector` in `scripts/_wiring.py` und in der Namensliste in `scripts/connect.py` ergänzen.
3. **Prüfen**: die folgenden Befehle ausführen und kontrollieren, dass die letzte Antwort den Quelllink zeigt.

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
uv run scripts/answer.py --kb kb-test "Frage"
```

Zu ändernde Dateien für ein neues Werkzeug (mit einem Dummy-Connector geprüft):

- `kagkit/adapters/connectors/<name>.py` (neue Datei)
- `scripts/_wiring.py`
- `scripts/connect.py`

Sollen Dokumente als neue Belegart gelten, wird zusätzlich `EvidenceAdapter` implementiert. Zu ändernde Dateien:

- `kagkit/adapters/evidence/<name>_adapter.py` (neue Datei)
- `kagkit/domain/pack_schema.py`
- `scripts/_wiring.py`
- `packs/<pack>/evidence.toml`
- `packs/<pack>/extract.toml`

Mit den obigen Dateien funktionieren Einlesen, Build und Antwort. Die automatische Extraktion von Einträgen greift für eine neue Belegart jedoch nicht. Für einen verpflichtenden Quelllink, eine eigene Vorlage, Ortsangabe oder Identitätsprüfung des Originals zusätzlich `kagkit/domain/design_unit.py`, `kagkit/domain/yaml_config.py`, `kagkit/domain/answer_schema.py`, `kagkit/application/connect_uc.py` ändern.

## 1-Prompt-Installation
```text
Klone https://github.com/ko-itbuddy/anchorwiki, führe `uv run scripts/install.py --verify --print-modes` aus und fasse das Ergebnis auf Deutsch zusammen.
```

## 5 Betriebsmodi
Plugins · Orchestratoren (`herdr-core`/`herdr`/`orca`) · `skillshare` Minimal-Kontext · externes `context-mode` MCP (ELv2) · lokales kostenloses `Ollama`.

## Agenda
- [ ] **Native Rust-GUI (`anchorwiki-gui`)**: Cross-Repo-Graph-Explorer, Bild+Dokument-Bundle-Viewer und Drift-/Review-Posteingang.

## Lizenz
**[MIT License with Anthropic Commercial Exception](../../LICENSE)** — kostenlose MIT-Lizenz für alle außer Anthropic, PBC und verbundenen Unternehmen (kostenpflichtige kommerzielle Lizenz erforderlich).

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
