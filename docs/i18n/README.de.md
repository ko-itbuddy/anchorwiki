<img src="../assets/banner.svg" alt="Wer hat ohne Quellenbeleg gesprochen?" width="100%">

# Gungye Wiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | **Deutsch** · [Dokumentation](https://ko-itbuddy.github.io/gungye-wiki/de/)

> **Wer hat ohne Quellenbeleg gesprochen?**

Geprüfte Fakten erhalten einen Quellenbeleg. Unbelegte Vermutungen kennzeichnet das Wiki mit `heuristic`.

KI-Agenten vergessen nach jedem Reset oder Compaction die Entscheidungen von gestern, verknüpfen ähnliche Namen per Vermutung und verbrennen über Nacht Tokens für längst bekannte Fehler. Gepflegte Wikis veralten am nächsten Tag, und Cloud-Code-Wikis verlangen den Upload privater Repos.

**Gungye Wiki** ist eine **lokale KAG-Wissensdatenbank (wissensgestützte Generierung, Anti-Halluzinations-Verankerung), die Code über mehrere Repos hinweg mit Doku, Tickets, Screens und Arbeitsprotokoll per statischer Analyse verbindet und jede Antwort an `Datei:Zeile` und Commit-Hash heftet**. Kein Server, keine Vektordatenbank, kein Pflicht-API-Key (der optionale, günstige Jev-Klassifizierer ist standardmäßig nur für öffentliche Wikis aktiv; persönliche private Wikis erfordern ausdrückliches Opt-in, und `deny_kbs` blockiert Firmen-Wikis immer zuerst). Unbestätigtes bleibt als `미확인` (unbestätigt) markiert.

<!-- release-overview:start -->
## Vier Schritte zur Quellenprüfung

1. **„Wer wagt es, ohne Quelle eine Tatsache zu behaupten?“** `gye answer` belegt geprüfte Fakten mit Datei, Zeile und Commit.
2. **„Diese Antwort steckt voller Dämonen, Halluzinationen und Vermutungen!“** Unbelegte Behauptungen werden als `heuristic` oder ungeprüft markiert.
3. **„Meine Kunst des Gedankenlesens, gye check, zeigt: Der Quellcode hat sich geändert!“** `gye check` vergleicht den gespeicherten Commit-SHA mit der aktuellen Quelle und meldet Abweichungen.
4. **„Erkläre deine eigene Behauptung nicht zur Tatsache! Ruft die unabhängige Prüfinstanz!“** Eine unabhängige Prüfung versucht, die Behauptung anhand der Quelle zu widerlegen, bevor sie als Fakt übernommen wird.

## Umstieg auf 0.10.0 und CLI-Installation

`anc` wurde eingestellt. Es gibt keinen Kompatibilitäts-Shim. Verwende `gye`. `gye setup` entfernt den alten Shim `~/.local/bin/anc` (`anc.cmd` unter Windows) automatisch, wenn er `LEGACY_SHIM_MARK` trägt. Fremde Programme bleiben erhalten. Wenn es nur den alten Konfigurationsordner gibt, weist Setup darauf hin, nur vorhandene Dateien nach `~/.config/gungye-wiki/` zu kopieren; der neue Ordner braucht Modus 700, die Dateien Modus 600. Das Repository heißt `ko-itbuddy/gungye-wiki`, das Python-Paket `gungye_wiki/`, die Umgebungsvariablen beginnen mit `GUNGYE_WIKI_*`, und der Befehl heißt `gye`. `kb.toml`, `kag.yaml` und `sqldump-6` bleiben kompatibel.

Behalte das alte Programm, bis die Push-Prüfung in jedem Wiki umgestellt und geprüft ist. Binde das bisherige Arbeitsprotokoll ein und installiere benötigte Sprachserver neu. Die [Upgrade-Anleitung](../guide/en/update.md#from-095-to-0100) beschreibt die Schritte, auch für gemeinsam genutzte Wikis.

Wähle einen Installationsbefehl für dein System oder deine Paketverwaltung.

npm führt `gye` aus dem PATH aus, wenn es verfügbar ist. Andernfalls nutzt npm `uvx`; dafür muss uv installiert sein.

```sh
uv tool install gungye-wiki
pipx install gungye-wiki
npm i -g gungye-wiki
npx gungye-wiki --version
brew install ko-itbuddy/tap/gungye-wiki
scoop bucket add gungye-wiki https://github.com/ko-itbuddy/scoop-bucket && scoop install gungye-wiki
```

Die Installation mit WinGet ist verfügbar, sobald das Paket im Community-Katalog gelistet ist. Den aktuellen Stand findest du unter [#575](https://github.com/ko-itbuddy/gungye-wiki/issues/575).

```sh
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh
```

```powershell
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex
```

## Änderungen in v0.10.0

- **Welle 1.** Code an mehreren Stellen lesen, Java Lombok, Ansicht widerlegter Zitate, Beziehungen zu fehlenden Klonen, Lua/Luau (`luau-lsp`), Roblox-Adapter, `.hwp` und `.apkg` sowie natives Git unter macOS.
- **Welle 2.** Optionaler Rust-Beschleuniger `gungye_wiki_rs`, komprimierte und mit Git zusammenführbare `sqldump-6`-Dumps, schlanke Prüfung mit `init --ci`, manueller und Offline-Abgleich, `cache stats` und `cache prune`, `words --export`, Warnung vor rein lokalen Commits (C8), Adapter für Roblox und Unity 6, abgelöste Entscheidungen und Vorrang für Anleitungen bei der Suche, Routen von Server-Templates und zulässige Kommentarzeilen als Belege.
- **Welle 3.** `LazySourceCache` lädt Quellen bei Bedarf und ermöglicht Antworten, wenn einzelne Quellen fehlen (#567). Hinzu kommen `job`, `topic`, Beziehungen für Broker, Middleware, SQL-Routinen und ORM-DDL, `packs/marketing`, `ops_facts`, lesender MCP-Zugriff auf Jira/Confluence, Amplitude und Braze (#568, #135, #182).
- **Welle 3 · Suche und Zusammenarbeit.** Suchwörter für Gruppen (#51), Konflikterkennung zwischen Skills und Lektionen, Workflow-Knoten und fünf neue Skills (20 öffentliche Skills, #107, #570, #294, #342), Übergabe mit context-pack, kanonische JSON-Paginierung und `--after`-Cursor mit Auflösung von `former_name` (#105, #138), SemVer-2.0.0-Diagnose für Begleitprogramme (#130), Korrekturen an Paketen und Deinstallation (#96, #220) sowie ein natives Rust-Fenster für die menschliche Prüfung (#275).
<!-- release-overview:end -->

## In 60 Sekunden starten — Auto-Installation, Update & saubere Deinstallation (Claude Code · Codex · Antigravity)

Ein Befehl installiert `gye` und erkennt automatisch initialisierte **Claude Code (`claude`), Codex CLI (`codex`) und Antigravity (`agy`)** auf deinem Rechner — inklusive aller **21 Skills, 5 Hooks, Subagenten und Anweisungen** (in Codex einmal unter `/hooks` freigeben und jedes KI-Tool neu starten).

```sh
# macOS & Linux (CLI + Plugins, Skills & Hooks für Claude Code, Codex und Antigravity)
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh | sh

# Windows (PowerShell)
irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 | iex

# Parser-Pakete einmalig laden
gye install parsers --yes
```

Verwalte alle Plugins, Skills und Hooks mit drei Befehlen:

```sh
gye self plugins --yes        # Plugins/Skills/Hooks für claude, codex und agy erkennen & abgleichen
gye self update               # CLI + alle KI-Plugins/Hooks + Wiki-pre-push-Hooks gemeinsam aktualisieren
gye self uninstall --dry-run  # Vorschau; KBs, @work-Logs und GitHub-Daten bleiben erhalten (--yes entfernt)
```

**Prompts zum Kopieren für deine KI**

| Ziel | Prompt |
|---|---|
| **Installieren & einrichten** | `Führe "curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.sh \| sh" unter macOS/Linux (oder "irm https://raw.githubusercontent.com/ko-itbuddy/gungye-wiki/main/install.ps1 \| iex" unter Windows) aus, um Gungye Wiki sowie Plugins, Skills und Hooks für Claude Code, Codex und Antigravity automatisch einzurichten, und melde die Ergebnisse von "gye install parsers --yes" und "gye doctor --no-lsp".` |
| **Alle CLIs aktualisieren** | `Führe "gye self update" und "gye doctor --no-lsp" aus, um Gungye Wiki und alle erkannten KI-Tools (Claude Code, Codex, Antigravity) samt Plugins, Skills und Hooks zu aktualisieren, und nenne die Exit-Codes.` |
| **Sauber deinstallieren** | `Führe zuerst "gye self uninstall --dry-run" aus, um zu zeigen, was entfernt wird und dass meine KBs, @work-Logs und GitHub-Repos unberührt bleiben; erst nach meiner Bestätigung "gye self uninstall --yes".` |

<details>
<summary><b>Plugins manuell einzeln installieren</b></summary>

```sh
# Claude Code
claude plugin marketplace add ko-itbuddy/gungye-wiki
claude plugin install gungye-wiki@gungye-wiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/gungye-wiki
codex plugin add gungye-wiki@gungye-wiki-marketplace

# Antigravity (agy) & Gemini CLI (entpackter Ordner)
agy plugin install <folder>
gemini extensions install <folder>
```

</details>

Details unter [Installation, Update & Deinstallation (EN)](../guide/en/install.md#install-as-an-ai-plugin) und [Hooks, Skills & Prompt-Guide (EN)](../guide/en/hooks-and-prompts.md).

**Zwei Arten der Nutzung**

| | So öffnest du es | Wann du es nutzt |
|---|---|---|
| Gemeinsame Sitzung | `gye claude` / `gye codex` / `gye agy` | Wenn du ein Wiki anlegst, änderst oder prüfst |
| Plugin | Starte dein KI-Werkzeug wie gewohnt in deinem Arbeitsordner | Wenn du an deinem Code arbeitest und ein Wiki fragen oder etwas festhalten willst |

Die gemeinsame Sitzung beschreibt [Ein KI-Werkzeug im Gungye Wiki-Ordner öffnen (EN)](../guide/en/open-ai.md).

<details>
<summary><b>Integriertes Shop-Beispiel ohne KI testen (5 Min.)</b></summary>

```sh
git clone https://github.com/ko-itbuddy/gungye-wiki.git
cd gungye-wiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

`examples/shop` ist ein fiktiver koreanischer Shop („Wo wird die Erstattungsfrist geprüft?“). `answer.py` läuft ohne KI und liefert 5 Teile: **1. Ergebnis / 2. Belegtabelle / 3. Relationen / 4. Originalauszüge / 5. Unbestätigt & Hinweise**. Die KI übernimmt Vertrauensstufen (`[confirmed:model]`, `[heuristic:미확인]`) und `Datei:Zeile` unverändert.

</details>

## Kern 1 · Von Screen bis Tabelle, Auswirkung & Cross-Wiki-Links

```sh
gye answer "check_refund_window 지우면 어디가 깨져?"
gye answer "orders 테이블 바꾸면 뭐 봐야 해?"
gye map --follow orders.receiver_name
gye answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
gye answer --every-kb "환불 규정이 뭐야?"
gye link add rule.refund_api team-docs rule.refund_policy --rel refers_to
```

- **Screen → API → Funktion → Tabelle:** belegt jeden Schritt mit Datei, Zeile und Commit (hybrider Abruf / statische Graphtraversierung).
- **Direkte Beziehungen und Einstiegspunkte (`1a`)**. Zeigt alle direkten Beziehungen im ersten Schritt und die zum Element führenden Einstiege aus Screens, APIs und Jobs.
- **Multi-Hop-Impact (`1b`), `CRUD` & `NULL` (`1c`):** repoübergreifender Wirkungsgraph (Blast Radius) für betroffene Screens, APIs, Jobs, Queues und den Verlauf leerer Werte vor Änderungen.
- **Visuelle Auswirkungsberichte**. Der Skill `impact-report` rendert Auswirkungskarten und Bildschirmänderungen mit `gye mark_diagram` und `gye mark_screen` als HTML/SVG. [Format der Auswirkungsberichte (KO)](../impact-report-format.md)
- **Erweiterte statische Analyse in v0.9.5**. Erfasst Java Lombok, Lambdas und Methodenreferenzen (`Class::method`), eigene `NamingStrategy`, JPA `cascade` und `orphanRemoval`, MyBatis-XML ohne Interface und `SqlSession`, Laravel `Facade` (`getFacadeAccessor`), `@property` in Python-Basisklassen und Dependency Injection sowie gemeinsam genutzte DB-Gruppen (`group`) über mehrere Quellen. Die Routenanalyse erfasst `.tsx`-Template-Literale, Spring `profiles.group` und `include`, Express `export namespace` und `baseURL` aus Umgebungsvariablen.
- **Kein Raten & SHA-256-Drift (`4b`):** ähnliche Namen werden nie verknüpft; Lücken bleiben als `gap`. Geänderte Originale werden per statischer Drifterkennung ohne KI-Aufruf alt vs. neu nebeneinander gezeigt.
- **Cross-Wiki-Links (`gye link`):** verweist per stabiler `kb.id` (`refers_to`/`same_as`) ohne Kopie privater Texte; `C20_links` prüft `same`/`changed`/`gone`/`unchecked`. Funktioniert über GitHub, GitLab und internes Git (`--as` löst Namenskonflikte).
- **Connectoren & Datenschutz:** bindet Figma, Confluence und Jira an. Das Programm sendet keinen Code nach außen; nur Anfragen über KI-Agenten folgen den Bedingungen des jeweiligen Anbieters.
- **Optionaler Keyword-Klassifizierer & Automatisierung (Jev / `gye words --auto`, standardmäßig aus):** Indizierung, Abfragen, Impact, Drift und Checks laufen vollständig lokal ohne API-Key. `use = "jev"` (`gye words --ask`) und schreibgeschützte KI-CLI-Automatisierung (`auto_cli = "codex" | "agy"`, `gye words --auto`) erlauben standardmäßig nur **öffentliche (`public`) Wikis**; persönliche private Wikis erfordern `allow_private = true` oder `allow_kbs` in der geschützten `keyword-chooser.toml`, während `deny_kbs` immer zuerst blockiert ([Jev-Klassifizierer, KO][reference-선택형-키워드-분류기-jev]). Ist Jev aktiviert, führe `gye words --jev` vor dem Modellaufruf aus. Bei TLS-Inspektion im Firmennetz konfigurierst du `ca_file` und prüfst die Verbindung mit `gye doctor`.
- **Kategorie- & Ausschlussfilter, Live-Status & saubere Deinstallation:** `gye query`/`gye answer` unterstützen `--category`/`--only`, `--exclude-category` und `--exclude-source`; Hooks zeigen ein `SessionStart`-Banner samt Laufzeit für `gye`/`kb-*`; `gye self uninstall --dry-run` löscht niemals Wikis, Protokolle oder GitHub-Daten.

## Kern 2 · Selbstverbesserungs-Schleife gegen teure Nachtschichten (`gye log`)

**Statt über Nacht 100k+ Tokens in die falsche Richtung zu verbrennen, ist ein Blick in die Lehren vor dem Edit deutlich günstiger und schneller.**

| Ohne `gye log` | Mit der `gye log`-Schleife |
|---|---|
| 1. Überspringt frühere Lehren zum „Tokens sparen“ | 1. Ruft zuerst `gye log lessons --files <Pfade>` auf |
| 2. Tappt erneut in dieselbe Falle wie letzte Woche | 2. Lädt **nur die Lehren zu diesen Dateien, vollständig und im Wortlaut** (was schon in einem Skill oder einer Regel steht, erscheint als eine Zeile mit der zu öffnenden Datei) |
| 3. Verwirft am Morgen eine ganze Nacht Arbeit | 3. Startet ab dem ersten Zug in die richtige Richtung |

**Hooks zum automatischen Abruf von Lehren in vier CLIs** blenden passende Lehren in Claude Code, Codex, Antigravity und Gemini CLI wieder ein. `SessionStart` stellt sie nach dem Komprimieren oder Leeren des Kontexts wieder her, neue Prompts werden anhand ihrer Wörter abgeglichen, und `PreToolUse` oder `BeforeTool` ruft vor Änderungen die Lehren zu den betroffenen Dateien ab. Der aktuelle Klon bestimmt den Projektbereich. Pro Abruf werden bis zu **50 Lehren und 24.000 Zeichen** angezeigt.

```sh
gye log learn "Doppelter Webhook buchte doppelt" "Idempotenz-Schlüssel zuerst prüfen" \
  --project pay --when "bei Zahlungs-Webhooks" --files src/pay/webhook.py
gye log lessons --files src/pay/webhook.py
gye log add done "[pay] Retry-Regeln für Timeouts dokumentiert"
gye log ask --when 7d
gye log share <id> --to @team-lessons
```

Erfasst Korrekturen und wiederholte Fehler automatisch, erlaubt keine Selbstfreigabe (unabhängiges Review oder menschliches `confirm`), und warnt bei späteren Dateiänderungen. Lehren, die der Nutzer geschrieben oder bestätigt hat, werden nicht ohne dessen eigene Worte aufgehoben (`--corrects` mit `--said`). Details: [Arbeitsprotokoll & Lehren (EN)](../guide/en/work-log.md).

## Vergleich mit anderen Werkzeugen

| Kriterium | Manuelle Wikis<br>(Notion · Confluence) | Cloud-KI-Wikis<br>(DeepWiki-Art) | Vektor-RAG<br>(Embedding-DB) | Lokales Markdown<br>(`CLAUDE.md` · Obsidian) | **Gungye Wiki**<br>(Statisches KAG + Git SQL) |
|---|---|---|---|---|---|
| **Betrieb & Datenschutz** | Cloud | Externer Upload | API + Vektor-DB | Lokal | **100% lokal** (0 Server, 0 API-Keys) |
| **UI→API→DB-Trace** | Handarbeit | KI-Prosa | Ähnliche Chunks | Keiner | **Multi-Hop, `CRUD` & `NULL` statisch** |
| **Belege & Halluzinationen** | Manuelle Links | Vermutungen möglich | „Nahe“ Chunks | Prompt-abhängig | **`Datei:Zeile` + `미확인`/`gap`** |
| **Aktualität** | Sofort veraltet | Bis Re-Index | Alt/Neu gemischt | Manuell | **SHA-256 ohne KI nebeneinander** |
| **Multi-Repo + Tickets/UI** | Getrennt | Meist 1 Repo | Nur Code | Ordnernotizen | **Multi-Git + Figma·Confluence·Jira** |
| **Lehren / Lernkurve** (episodisches & prozedurales Gedächtnis) | Manuell | Keine | Keine | Wächst unbegrenzt | **`gye log lessons`: jeder Treffer vollständig, nicht Gezeigtes wird gezählt + Drift-Warnung** |

**Ehrliche Abgrenzung:** ideal für Entwicklerteams und KI-Agenten, die täglich Code, Regeln und Entscheidungen mit harten Belegen prüfen. Für nicht-technische Portale passen Notion/Confluence, für schnelles Stöbern in Open Source Cloud-KI-Wikis besser. Nicht unterstützte Sprachen und dynamisches SQL bleiben `gap`/`unknown`.

## Anleitungen nach Aufgabe

1. [Team-KB starten](../guide/en/start-a-team-kb.md) · 2. [Repos & Map](../guide/en/connect-repositories.md) · 3. [Lücken füllen](../guide/en/fill-gaps.md) · 4. [Fragen stellen](../guide/en/ask.md) · 5. [Nach Änderungen abgleichen](../guide/en/update.md)
6. [Markierungen lesen](../guide/en/badges.md) · 7. [Andere KB importieren](../guide/en/import-items.md) · 8. [Ein Wiki oder mehrere](../guide/en/one-wiki-or-many.md)
9. [Protokoll & Lehren](../guide/en/work-log.md) · 10. [Firmensicherheit nach Git-Host](../guide/en/company-security.md) · 11. [Große Dateien (git-annex, S3, NCP, Drive)](../guide/en/large-files.md) · 12. [Hooks, Skills & Prompt-Guide (EN)](../guide/en/hooks-and-prompts.md)

<details>
<summary><b>Voraussetzungen, Sprachserver & Prüfumfang</b></summary>

- Basis: Git, uv, Python 3.11+. Sprachserver per `gye install <name> --yes`.
- Unterstützt: `typescript` (Node 20+), `java`/`spring` (Java 21+), `php` (PHP 8.2+, unter Windows nur Parser), `vue`, `angular`, `python`, `csharp` (.NET 10+), `luau` (Roblox / `luau-lsp` 1.71.0).
- Prüfstand: 251 Tabellen-Links (0 falsch), 53/57 Lücken gefüllt (0 falsch, 4 offen), 0/10 falsche Testzeilen bestätigt (kleine Stichprobe). Kotlin, Go und dynamisches SQL noch nicht unterstützt.

</details>

<details>
<summary><b>Hilfe bei Problemen (Exit 4, Firmenzertifikate, Windows UTF-8)</b></summary>

- **Exit-Code `4`:** Remote nicht erreichbar, sicherheitshalber gestoppt ([Ordner zum ersten Mal][reference-처음-여는-폴더와-받은-kb]).
- **`UnknownIssuer`:** `UV_SYSTEM_CERTS=1`, `--system-certificates` bei `gye install parsers`, sowie `SSL_CERT_FILE` / `NODE_EXTRA_CA_CERTS`.
- **Windows PowerShell:** `[Console]::OutputEncoding = [Text.Encoding]::UTF8`.
- **Speicherung:** Git hält geteilte `dumps/*.sql`-Dateien (`sqldump-6`, null JSON-Spalten); `kb.db` (SQLite) wird lokal gebaut. Alle Zugriffe laufen über den hexagonalen `StorePort`, sodass externe RDBMS-Adapter ohne Änderung an Domain- oder Anwendungslogik angebunden werden können. Der komplette Quellcode wird nicht committet.

</details>

## Haftung & Lizenz

Bereitstellung ohne Gewähr ([SECURITY.md](../../SECURITY.md)). Lizenziert unter **[Elastic License 2.0](../../LICENSE)** (kostenlose interne Nutzung und Anpassung; kostenpflichtige Lizenz für gehostete Dienste sowie Anthropic, PBC und verbundene Unternehmen · [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)).

[reference-선택형-키워드-분류기-jev]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#선택형-키워드-분류기-jev
[reference-처음-여는-폴더와-받은-kb]: https://github.com/ko-itbuddy/gungye-wiki/blob/main/docs/reference.md#처음-여는-폴더와-받은-kb
