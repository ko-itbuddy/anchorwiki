<img src="../assets/banner.svg" alt="AnchorWiki: jede Antwort mit Quelle belegt" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | **Deutsch** · [Dokumentation](https://ko-itbuddy.github.io/anchorwiki/de/)

KI-Agenten vergessen nach jedem Reset oder Compaction die Entscheidungen von gestern, verknüpfen ähnliche Namen per Vermutung und verbrennen über Nacht Tokens für längst bekannte Fehler. Gepflegte Wikis veralten am nächsten Tag, und Cloud-Code-Wikis verlangen den Upload privater Repos.

**AnchorWiki** ist eine **lokale KAG-Wissensdatenbank (wissensgestützte Generierung, Anti-Halluzinations-Verankerung), die Code über mehrere Repos hinweg mit Doku, Tickets, Screens und Arbeitsprotokoll per statischer Analyse verbindet und jede Antwort an `Datei:Zeile` und Commit-Hash heftet**. Kein Server, keine Vektordatenbank, kein Pflicht-API-Key (der optionale, günstige Jev-Klassifizierer ist standardmäßig nur für öffentliche Wikis aktiv; persönliche private Wikis erfordern ausdrückliches Opt-in, und `deny_kbs` blockiert Firmen-Wikis immer zuerst). Unbestätigtes bleibt als `미확인` (unbestätigt) markiert.

## In 60 Sekunden starten — Auto-Installation, Update & saubere Deinstallation (Claude Code · Codex · Antigravity)

Ein Befehl installiert `anc` und erkennt automatisch initialisierte **Claude Code (`claude`), Codex CLI (`codex`) und Antigravity (`agy`)** auf deinem Rechner — inklusive aller **15 Skills, 5 Hooks, Subagenten und Anweisungen** (in Codex einmal unter `/hooks` freigeben und jedes KI-Tool neu starten).

```sh
# macOS & Linux (CLI + Plugins, Skills & Hooks für Claude Code, Codex und Antigravity)
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh

# Windows (PowerShell)
irm https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.ps1 | iex

# Parser-Pakete einmalig laden
anc install parsers --yes
```

Verwalte alle Plugins, Skills und Hooks mit drei Befehlen:

```sh
anc self plugins --yes        # Plugins/Skills/Hooks für claude, codex und agy erkennen & abgleichen
anc self update               # CLI + alle KI-Plugins/Hooks + Wiki-pre-push-Hooks gemeinsam aktualisieren
anc self uninstall --dry-run  # Vorschau; KBs, @work-Logs und GitHub-Daten bleiben erhalten (--yes entfernt)
```

**Prompts zum Kopieren für deine KI**

| Ziel | Prompt |
|---|---|
| **Installieren & einrichten** | `Führe "curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh \| sh" unter macOS/Linux (oder "irm https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.ps1 \| iex" unter Windows) aus, um AnchorWiki sowie Plugins, Skills und Hooks für Claude Code, Codex und Antigravity automatisch einzurichten, und melde die Ergebnisse von "anc install parsers --yes" und "anc doctor --no-lsp".` |
| **Alle CLIs aktualisieren** | `Führe "anc self update" und "anc doctor --no-lsp" aus, um AnchorWiki und alle erkannten KI-Tools (Claude Code, Codex, Antigravity) samt Plugins, Skills und Hooks zu aktualisieren, und nenne die Exit-Codes.` |
| **Sauber deinstallieren** | `Führe zuerst "anc self uninstall --dry-run" aus, um zu zeigen, was entfernt wird und dass meine KBs, @work-Logs und GitHub-Repos unberührt bleiben; erst nach meiner Bestätigung "anc self uninstall --yes".` |

<details>
<summary><b>Plugins manuell einzeln installieren</b></summary>

```sh
# Claude Code
claude plugin marketplace add ko-itbuddy/anchorwiki
claude plugin install anchorwiki@anchorwiki-marketplace

# Codex CLI
codex plugin marketplace add ko-itbuddy/anchorwiki
codex plugin add anchorwiki@anchorwiki-marketplace

# Antigravity (agy) & Gemini CLI (entpackter Ordner)
agy plugin install <folder>
gemini extensions install <folder>
```

</details>

Details unter [Installation, Update & Deinstallation (EN)](../guide/en/install.md#install-as-an-ai-plugin) und [Hooks, Skills & Prompt-Guide (EN)](../guide/en/hooks-and-prompts.md).

**Zwei Arten der Nutzung**

| | So öffnest du es | Wann du es nutzt |
|---|---|---|
| Gemeinsame Sitzung | `anc claude` / `anc codex` / `anc agy` | Wenn du ein Wiki anlegst, änderst oder prüfst |
| Plugin | Starte dein KI-Werkzeug wie gewohnt in deinem Arbeitsordner | Wenn du an deinem Code arbeitest und ein Wiki fragen oder etwas festhalten willst |

Die gemeinsame Sitzung beschreibt [Ein KI-Werkzeug im AnchorWiki-Ordner öffnen (EN)](../guide/en/open-ai.md).

<details>
<summary><b>Integriertes Shop-Beispiel ohne KI testen (5 Min.)</b></summary>

```sh
git clone https://github.com/ko-itbuddy/anchorwiki.git
cd anchorwiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

`examples/shop` ist ein fiktiver koreanischer Shop („Wo wird die Erstattungsfrist geprüft?“). `answer.py` läuft ohne KI und liefert 5 Teile: **1. Ergebnis / 2. Belegtabelle / 3. Relationen / 4. Originalauszüge / 5. Unbestätigt & Hinweise**. Die KI übernimmt Vertrauensstufen (`[confirmed:model]`, `[heuristic:미확인]`) und `Datei:Zeile` unverändert.

</details>

## Kern 1 · Von Screen bis Tabelle, Auswirkung & Cross-Wiki-Links

```sh
anc answer "check_refund_window 지우면 어디가 깨져?"
anc answer "orders 테이블 바꾸면 뭐 봐야 해?"
anc map --follow orders.receiver_name
anc answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
anc answer --every-kb "환불 규정이 뭐야?"
anc link add rule.refund_api team-docs rule.refund_policy --rel refers_to
```

- **Screen → API → Funktion → Tabelle:** belegt jeden Schritt mit Datei, Zeile und Commit (hybrider Abruf / statische Graphtraversierung).
- **Direkte Beziehungen und Einstiegspunkte (`1a`)**. Zeigt alle direkten Beziehungen im ersten Schritt und die zum Element führenden Einstiege aus Screens, APIs und Jobs.
- **Multi-Hop-Impact (`1b`), `CRUD` & `NULL` (`1c`):** repoübergreifender Wirkungsgraph (Blast Radius) für betroffene Screens, APIs, Jobs, Queues und den Verlauf leerer Werte vor Änderungen.
- **Visuelle Auswirkungsberichte**. Der Skill `impact-report` rendert Auswirkungskarten und Bildschirmänderungen mit `anc mark_diagram` und `anc mark_screen` als HTML/SVG. [Format der Auswirkungsberichte (KO)](../impact-report-format.md)
- **Erweiterte statische Analyse in v0.9.5**. Erfasst Java Lombok, Lambdas und Methodenreferenzen (`Class::method`), eigene `NamingStrategy`, JPA `cascade` und `orphanRemoval`, MyBatis-XML ohne Interface und `SqlSession`, Laravel `Facade` (`getFacadeAccessor`), `@property` in Python-Basisklassen und Dependency Injection sowie gemeinsam genutzte DB-Gruppen (`group`) über mehrere Quellen. Die Routenanalyse erfasst `.tsx`-Template-Literale, Spring `profiles.group` und `include`, Express `export namespace` und `baseURL` aus Umgebungsvariablen.
- **Kein Raten & SHA-256-Drift (`4b`):** ähnliche Namen werden nie verknüpft; Lücken bleiben als `gap`. Geänderte Originale werden per statischer Drifterkennung ohne KI-Aufruf alt vs. neu nebeneinander gezeigt.
- **Cross-Wiki-Links (`anc link`):** verweist per stabiler `kb.id` (`refers_to`/`same_as`) ohne Kopie privater Texte; `C20_links` prüft `same`/`changed`/`gone`/`unchecked`. Funktioniert über GitHub, GitLab und internes Git (`--as` löst Namenskonflikte).
- **Connectoren & Datenschutz:** bindet Figma, Confluence und Jira an. Das Programm sendet keinen Code nach außen; nur Anfragen über KI-Agenten folgen den Bedingungen des jeweiligen Anbieters.
- **Optionaler Keyword-Klassifizierer & Automatisierung (Jev / `anc words --auto`, standardmäßig aus):** Indizierung, Abfragen, Impact, Drift und Checks laufen vollständig lokal ohne API-Key. `use = "jev"` (`anc words --ask`) und schreibgeschützte KI-CLI-Automatisierung (`auto_cli = "codex" | "agy"`, `anc words --auto`) erlauben standardmäßig nur **öffentliche (`public`) Wikis**; persönliche private Wikis erfordern `allow_private = true` oder `allow_kbs` in der geschützten `keyword-chooser.toml`, während `deny_kbs` immer zuerst blockiert ([Jev-Klassifizierer, KO][reference-선택형-키워드-분류기-jev]). Ist Jev aktiviert, führe `anc words --jev` vor dem Modellaufruf aus. Bei TLS-Inspektion im Firmennetz konfigurierst du `ca_file` und prüfst die Verbindung mit `anc doctor`.
- **Kategorie- & Ausschlussfilter, Live-Status & saubere Deinstallation:** `anc query`/`anc answer` unterstützen `--category`/`--only`, `--exclude-category` und `--exclude-source`; Hooks zeigen ein `SessionStart`-Banner samt Laufzeit für `anc`/`kb-*`; `anc self uninstall --dry-run` löscht niemals Wikis, Protokolle oder GitHub-Daten.

## Kern 2 · Selbstverbesserungs-Schleife gegen teure Nachtschichten (`anc log`)

**Statt über Nacht 100k+ Tokens in die falsche Richtung zu verbrennen, ist ein Blick in die Lehren vor dem Edit deutlich günstiger und schneller.**

| Ohne `anc log` | Mit der `anc log`-Schleife |
|---|---|
| 1. Überspringt frühere Lehren zum „Tokens sparen“ | 1. Ruft zuerst `anc log lessons --files <Pfade>` auf |
| 2. Tappt erneut in dieselbe Falle wie letzte Woche | 2. Lädt **nur die Lehren zu diesen Dateien, vollständig und im Wortlaut** |
| 3. Verwirft am Morgen eine ganze Nacht Arbeit | 3. Startet ab dem ersten Zug in die richtige Richtung |

**Hooks zum automatischen Abruf von Lehren in vier CLIs** blenden passende Lehren in Claude Code, Codex, Antigravity und Gemini CLI wieder ein. `SessionStart` stellt sie nach dem Komprimieren oder Leeren des Kontexts wieder her, neue Prompts werden anhand ihrer Wörter abgeglichen, und `PreToolUse` oder `BeforeTool` ruft vor Änderungen die Lehren zu den betroffenen Dateien ab. Der aktuelle Klon bestimmt den Projektbereich. Pro Abruf werden bis zu **50 Lehren und 24.000 Zeichen** angezeigt.

```sh
anc log learn "Doppelter Webhook buchte doppelt" "Idempotenz-Schlüssel zuerst prüfen" \
  --project pay --when "bei Zahlungs-Webhooks" --files src/pay/webhook.py
anc log lessons --files src/pay/webhook.py
anc log add done "[pay] Retry-Regeln für Timeouts dokumentiert"
anc log ask --when 7d
anc log share <id> --to @team-lessons
```

Erfasst Korrekturen und wiederholte Fehler automatisch, erlaubt keine Selbstfreigabe (unabhängiges Review oder menschliches `confirm`), und warnt bei späteren Dateiänderungen. Lehren, die der Nutzer geschrieben oder bestätigt hat, werden nicht ohne dessen eigene Worte aufgehoben (`--corrects` mit `--said`). Details: [Arbeitsprotokoll & Lehren (EN)](../guide/en/work-log.md).

## Vergleich mit anderen Werkzeugen

| Kriterium | Manuelle Wikis<br>(Notion · Confluence) | Cloud-KI-Wikis<br>(DeepWiki-Art) | Vektor-RAG<br>(Embedding-DB) | Lokales Markdown<br>(`CLAUDE.md` · Obsidian) | **AnchorWiki**<br>(Statisches KAG + Git SQL) |
|---|---|---|---|---|---|
| **Betrieb & Datenschutz** | Cloud | Externer Upload | API + Vektor-DB | Lokal | **100% lokal** (0 Server, 0 API-Keys) |
| **UI→API→DB-Trace** | Handarbeit | KI-Prosa | Ähnliche Chunks | Keiner | **Multi-Hop, `CRUD` & `NULL` statisch** |
| **Belege & Halluzinationen** | Manuelle Links | Vermutungen möglich | „Nahe“ Chunks | Prompt-abhängig | **`Datei:Zeile` + `미확인`/`gap`** |
| **Aktualität** | Sofort veraltet | Bis Re-Index | Alt/Neu gemischt | Manuell | **SHA-256 ohne KI nebeneinander** |
| **Multi-Repo + Tickets/UI** | Getrennt | Meist 1 Repo | Nur Code | Ordnernotizen | **Multi-Git + Figma·Confluence·Jira** |
| **Lehren / Lernkurve** (episodisches & prozedurales Gedächtnis) | Manuell | Keine | Keine | Wächst unbegrenzt | **`anc log lessons`: jeder Treffer vollständig, nicht Gezeigtes wird gezählt + Drift-Warnung** |

**Ehrliche Abgrenzung:** ideal für Entwicklerteams und KI-Agenten, die täglich Code, Regeln und Entscheidungen mit harten Belegen prüfen. Für nicht-technische Portale passen Notion/Confluence, für schnelles Stöbern in Open Source Cloud-KI-Wikis besser. Nicht unterstützte Sprachen und dynamisches SQL bleiben `gap`/`unknown`.

## Anleitungen nach Aufgabe

1. [Team-KB starten](../guide/en/start-a-team-kb.md) · 2. [Repos & Map](../guide/en/connect-repositories.md) · 3. [Lücken füllen](../guide/en/fill-gaps.md) · 4. [Fragen stellen](../guide/en/ask.md) · 5. [Nach Änderungen abgleichen](../guide/en/update.md)
6. [Markierungen lesen](../guide/en/badges.md) · 7. [Andere KB importieren](../guide/en/import-items.md) · 8. [Ein Wiki oder mehrere](../guide/en/one-wiki-or-many.md)
9. [Protokoll & Lehren](../guide/en/work-log.md) · 10. [Firmensicherheit nach Git-Host](../guide/en/company-security.md) · 11. [Große Dateien (git-annex, S3, NCP, Drive)](../guide/en/large-files.md) · 12. [Hooks, Skills & Prompt-Guide (EN)](../guide/en/hooks-and-prompts.md)

<details>
<summary><b>Voraussetzungen, Sprachserver & Prüfumfang</b></summary>

- Basis: Git, uv, Python 3.11+. Sprachserver per `anc install <name> --yes`.
- Unterstützt: `typescript` (Node 20+), `java`/`spring` (Java 21+), `php` (PHP 8.2+, unter Windows nur Parser), `vue`, `angular`, `python`, `csharp` (.NET 10+), `luau` (Roblox / `luau-lsp` 1.71.0).
- Prüfstand: 251 Tabellen-Links (0 falsch), 53/57 Lücken gefüllt (0 falsch, 4 offen), 0/10 falsche Testzeilen bestätigt (kleine Stichprobe). Kotlin, Go und dynamisches SQL noch nicht unterstützt.

</details>

<details>
<summary><b>Hilfe bei Problemen (Exit 4, Firmenzertifikate, Windows UTF-8)</b></summary>

- **Exit-Code `4`:** Remote nicht erreichbar, sicherheitshalber gestoppt ([Ordner zum ersten Mal][reference-처음-여는-폴더와-받은-kb]).
- **`UnknownIssuer`:** `UV_SYSTEM_CERTS=1`, `--system-certificates` bei `anc install parsers`, sowie `SSL_CERT_FILE` / `NODE_EXTRA_CA_CERTS`.
- **Windows PowerShell:** `[Console]::OutputEncoding = [Text.Encoding]::UTF8`.
- **Speicherung:** Git hält geteilte `dumps/*.sql`-Dateien (`sqldump-6`, null JSON-Spalten); `kb.db` (SQLite) wird lokal gebaut. Alle Zugriffe laufen über den hexagonalen `StorePort`, sodass externe RDBMS-Adapter ohne Änderung an Domain- oder Anwendungslogik angebunden werden können. Der komplette Quellcode wird nicht committet.

</details>

## Haftung & Lizenz

Bereitstellung ohne Gewähr ([SECURITY.md](../../SECURITY.md)). Lizenziert unter **[Elastic License 2.0](../../LICENSE)** (kostenlose interne Nutzung und Anpassung; kostenpflichtige Lizenz für gehostete Dienste sowie Anthropic, PBC und verbundene Unternehmen · [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)).

[reference-선택형-키워드-분류기-jev]: https://github.com/ko-itbuddy/anchorwiki/blob/main/docs/reference.md#선택형-키워드-분류기-jev
[reference-처음-여는-폴더와-받은-kb]: https://github.com/ko-itbuddy/anchorwiki/blob/main/docs/reference.md#처음-여는-폴더와-받은-kb
