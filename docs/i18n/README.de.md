<img src="../assets/banner.svg" alt="AnchorWiki: jede Antwort mit ihrer Quelle" width="100%">

# AnchorWiki

> [한국어](../../README.md) | [English](README.en.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | **Deutsch**

„Welche Tabelle ändert sich, wenn ich diesen Button drücke?“ „Wo wird die Erstattungsfrist geprüft?“

AnchorWiki führt den Code mehrerer Repositories und die Dokumente Ihres Teams an einem Ort zusammen und beantwortet solche Fragen. Jede Antwort trägt einen Dateinamen, eine Zeilennummer und einen Commit, sodass Sie die Stelle öffnen und sofort nachprüfen können. Was nicht bestätigt ist, wird als `미확인` (unbestätigt) markiert.

- **Es verbindet die Oberfläche mit der Tabelle.** Es zeigt, welche Funktion auf welchem Server eine Anfrage aus dem Oberflächencode erreicht und welche Tabellen diese Funktion liest und schreibt, mit Belegen bei jedem Schritt.
- **Es zeigt Auswirkungen vor Änderungen oder Löschungen.** Fragen Sie, was beim Entfernen einer Funktion bricht oder was vor einer Tabellenänderung zu prüfen ist, um betroffene Bildschirme, APIs, Zeitpläne und Queues über mehrere Schritte zu verfolgen, `CRUD`-Übersichten je Tabelle zu sehen oder den Fluss einer leeren Spalte (`Tabelle.Spalte`, NULL) nachzugehen.
- **Es verknüpft Code, Dokumente, Tickets und Bildschirme.** Es speichert Verknüpfungen zwischen Jira-Tickets, Confluence-Seiten, Figma-Bildschirmen und UI-Code (einschließlich Suche nach Bildschirmdateien über Button-Texte oder Titel), extrahiert Regeln und Entscheidungen mit einem leichten Modell aus Dokumenten und unterscheidet Teiländerungen (`amends`), produktive Branches und stillgelegte Dienste.
- **Es führt ein privates Arbeitsprotokoll samt Lehren.** Halten Sie erledigte Arbeit, Entscheidungen, verschobene Aufgaben und Lehren mit `anc log` privat fest, rufen Sie passende Lehren zu bearbeiteten Dateien ab und erstellen Sie Wochenberichte.
- **Was es nicht weiß, lässt es offen.** Es verknüpft nichts, nur weil die Namen ähnlich aussehen. Die Stellen, die es nicht verknüpfen konnte, werden mit Begründung aufgelistet.
- **Es meldet, wenn sich das Original ändert.** Belege, deren Inhalt sich geändert hat, werden aus der Tabelle genommen; der Inhalt zum Zeitpunkt der Erfassung und der heutige Inhalt werden getrennt nebeneinander angezeigt.
- **Es läuft auf Ihrem Rechner.** Es gibt keinen Server zu betreiben, keine Vektordatenbank und keinen API-Schlüssel. Das Wissen wird als SQL-Textdateien in Git gespeichert, sodass das Team es gemeinsam nutzt.
- **Was nach außen geht:** Das Programm AnchorWiki sendet Ihren Code nirgendwohin. Wenn Sie jedoch über einen KI-Agenten fragen oder ihn Lücken füllen lassen, wird das, was der Agent liest (die Frage, die Belege, der Code, den er öffnet), an das jeweilige KI-Unternehmen gesendet, zu den Bedingungen dieses Produkts. Das Netzwerk wird für `git fetch` auf den Quell-Repositories, für Downloads durch uv und `anc install` sowie für die Verbindungen zu Figma, Confluence und Jira genutzt. `answer.py`, `query.py`, `map.py` und `check.py` verwenden keine KI.

Sie können in Claude Code, Codex CLI, Antigravity oder Gemini CLI in Alltagssprache fragen oder direkt mit einem Befehl. Wenn Ihr Team bereits eine Wissensbasis hat und Sie nur Fragen stellen möchten, beginnen Sie mit [Einer bestehenden Team-Wissensbasis beitreten](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base).

## In 5 Minuten ausprobieren

Sie brauchen nur [Git](https://git-scm.com/) und [uv](https://docs.astral.sh/uv/). Falls Python 3.11 fehlt, lädt uv es herunter.

```bash
git clone https://github.com/ko-itbuddy/anchorwiki.git
cd anchorwiki
uv run scripts/install.py --verify
uv run scripts/answer.py --kb examples/shop/kb "환불 가능 기간은 어디서 검사해?"
```

Die Beispiel-Wissensbasis ist auf Koreanisch; die Frage im letzten Befehl bedeutet „Wo wird die Erstattungsfrist geprüft?“

`install.py --verify` prüft die Laufzeitumgebung, legt in einem temporären Ordner ein winziges Wiki an, sieht nach, ob die Antwort ihre Quelle nennt, und entfernt es wieder. Abgesehen vom Ordner `.venv`, den uv in diesem Ordner anlegt, installiert es nichts, und es ändert keine Agenteneinstellungen.

Unter macOS und Linux lässt sich das Programm ohne Beispiele auch in einer Zeile installieren und dann in jedem Ordner über `anc` aufrufen. Was geprüft wird, wohin es schreibt und wie man aktualisiert oder entfernt, steht in [Installation in einer Zeile (Englisch)](../guide/en/install.md). Für die Beispiele laden Sie danach [anchorwiki-examples](https://github.com/ko-itbuddy/anchorwiki-examples) herunter.

```bash
curl -fsSL https://raw.githubusercontent.com/ko-itbuddy/anchorwiki/main/install.sh | sh
```

Öffne auch deinen KI-Agenten in diesem Ordner `anchorwiki`. Dann kannst du sofort fragen. Für andere Ordner [installiere das Plugin](../reference.md#플러그인으로-설치하기) (Koreanisch).

`examples/shop` ist ein erfundener Onlineshop. Der letzte Befehl zeigt eine Tabelle und Originaltext wie im Folgenden. Es erscheinen auch weitere zugehörige Zeilen; hier sind nur die obersten zwei wiedergegeben, mit weniger Spalten.

| 신뢰도 | 위치 | 버전·커밋 해시 | 요약 |
|---|---|---|---|
| `[confirmed:model]` | `refund-policy.md#환불 정책 > 환불 가능 기간:1` | `sha:60920e4d2671` | 환불은 결제 후 7일 이내에만 요청할 수 있다. |
| `[confirmed:model]` | `refunds.py:12-14` | `git:e50ad5b5f4f6` | Allow refunds only within 7 days after payment. |

Die Spaltenüberschriften bedeuten Vertrauensstufe, Fundstelle, Version oder Commit-Hash und Zusammenfassung. Die erste Zeile verweist auf den Abschnitt „Erstattungsfrist“ der Erstattungsrichtlinie, und ihre Zusammenfassung besagt, dass eine Erstattung nur innerhalb von 7 Tagen nach der Zahlung beantragt werden kann.

Das Dokument, das die Regel festlegt, und der Code, der sie prüft, kamen zusammen zum Vorschein. `[confirmed:model]` bedeutet, dass eine KI den Eintrag separat geprüft und angenommen hat.

Um die Installation von einer KI erledigen zu lassen, fügen Sie den folgenden Satz unverändert ein.

```text
Klone https://github.com/ko-itbuddy/anchorwiki in den aktuellen Ordner, führe `uv run scripts/install.py --verify` aus und nenne mir das Ergebnis der Prüfung auf Deutsch.
```

## Häufige Fragen und Funktionen

Mit der Einzeilen-Installation oder dem Plugin rufen Sie `anc <Befehl>` aus jedem Ordner auf (im geklonten Repository: `uv run scripts/<Befehl>.py`). In Claude Code, Codex CLI, Antigravity und Gemini CLI können Sie dasselbe auch in Alltagssprache anstoßen.

**Auswirkungen vor Änderungen/Löschungen, Tabellen-CRUD und leere Werte**

```bash
anc answer "check_refund_window 지우면 어디가 깨져?"
anc answer "orders 테이블 바꾸면 뭐 봐야 해?"
anc answer "orders"
anc map --follow orders.receiver_name
anc answer "orders.receiver_name 이 비면 어디서 문제가 돼?"
```

**Mehrere Wikis auf einmal fragen, verknüpfen, teilen und verschieben**

```bash
anc answer --every-kb "환불 규정이 뭐야?"
anc answer --kb team-api --kb team-docs "이 티켓을 뭐가 막고 있어?"
```

Verwalten Sie Ihre Wiki-Liste mit `anc peers` und verknüpfen Sie Einträge zwischen Wikis mit `anc link`. Mit `anc split` lagern Sie ausgewählte Einträge in ein neues Wiki aus, und `anc move_wiki` wechselt zwischen projektbezogenen Wikis und einem gemeinsamen Wiki.

**Privates Arbeitsprotokoll und Lehren (`anc log`)**

```bash
anc log add done "[pay] Wiederholungsregeln für Zahlungs-Timeouts festhalten"
anc log learn "Doppelter Webhook hat zweimal abgebucht" "Doppelte Zahlungs-Webhooks zuerst ausfiltern" --project pay --when "beim Ändern von Zahlungs-Webhooks" --files src/pay/webhook.py
anc log lessons --files src/pay/webhook.py
anc log ask --when 7d
anc log report --week this
```

Lehren lassen sich mit `anc log share` in Ihr privates Wiki übernehmen. Einzelheiten stehen im [Arbeitsprotokoll-Leitfaden (Koreanisch)](../work-log.md).

**Kurze Antworten, schnelle Suche und Umgebungsprüfung**

```bash
anc answer --max-bytes 4000 "환불 가능 기간은 어디서 검사해?"
anc query --quick "refund window"
anc query --global "환불"
anc doctor
```

Standardmäßig werden die 5 passendsten Auszüge und bis zu 20 Zeilen angezeigt (`--all-rows` zeigt alle). `--quick` findet Stellen schnell über die Worttabellen, und `--global` bezieht berechnete `grouper`-Gruppen aus `kb.toml` ein. Nach der Plugin-Installation laden Sie die Parser-Pakete einmalig mit `anc install parsers --yes`. Quellen, die ein eigenes Skript statt eines mitgelieferten Packs liest, tragen Sie unter `[own_reader]` in `kb.toml` ein, damit `check` sie nicht als Fehler meldet.

## Anleitungen nach Aufgabe

Die Anleitungsseiten sind auf Englisch. Die Seiten 1 bis 5 bauen aufeinander auf und verwenden eine erfundene Buchhandlung als Beispiel. Wenn Sie die Wissensbasis aufbauen, folgen Sie ihnen der Reihe nach. Wenn Sie nur Fragen stellen, genügen Ihnen [Einer bestehenden Team-Wissensbasis beitreten](../guide/en/start-a-team-kb.md#join-an-existing-team-knowledge-base), [Fragen stellen](../guide/en/ask.md) und [Die Markierungen einer Antwort lesen](../guide/en/badges.md).

1. [Eine Team-Wissensbasis anlegen](../guide/en/start-a-team-kb.md)
2. [Repositories verbinden und die Karte zeichnen](../guide/en/connect-repositories.md)
3. [Die Lücken füllen](../guide/en/fill-gaps.md)
4. [Fragen stellen](../guide/en/ask.md)
5. [Nach Änderungen auf den neuesten Stand bringen](../guide/en/update.md)
6. [Die Markierungen einer Antwort lesen](../guide/en/badges.md)
7. [Wissensbasis eines anderen Werkzeugs übernehmen](../guide/en/import-items.md)
8. [Ein Wiki je Projekt oder eines für alle](../guide/en/one-wiki-or-many.md)
9. [Arbeitsprotokoll und Lehren führen (Koreanisch)](../work-log.md)

## Was Sie brauchen

| Was Sie tun möchten | Was Sie brauchen |
|---|---|
| Dokumente und Code sammeln und dazu fragen | Git, uv, Python 3.11 oder neuer |
| Die Karte zeichnen | Das Obige, dazu ein Analyseprogramm (Language Server) für jede Sprache, die Ihr Code verwendet |
| Die Lücken füllen | Das Obige, dazu einen KI-Agenten wie Claude Code |

Language Server werden nur zum Zeichnen der Karte benötigt. `uv run scripts/anc.py install <Installationsname>` zeigt zuerst Herkunft und Größe an und lädt erst herunter, wenn Sie `--yes` anhängen.

| Zu lesender Code | Installationsname | Installierte Größe | Was vorher vorhanden sein muss |
|---|---|---|---|
| TypeScript·JavaScript | `typescript` | 26 MB | Node 20 oder neuer |
| Java | `java` | 51 MB (Downloadgröße) | Java 21 oder neuer |
| Spring | sowohl `spring` als auch `java` | `spring` 88 MB (Downloadgröße) | Java 21 oder neuer |
| PHP·Laravel | `php` | 4.8 MB (Downloadgröße) | PHP 8.2 oder neuer mit den PHP-Erweiterungen `mbstring`, `posix` und `tokenizer`. PHP für Windows hat kein `posix`, deshalb läuft dieser Server (Phpactor) nur unter macOS, Linux und in WSL. Unter Windows liest nur der Parser den PHP-Code, und unsichere Aufrufe werden so gekennzeichnet |
| Vue | `vue` | 48 MB | Node |
| Angular | `angular` | 53 MB | Node 22 ab 22.22.3, 24 ab 24.15 oder 26 oder neuer |
| Python | `python` | 19 MB | Node |

Die Java-Seite braucht den meisten Arbeitsspeicher. Die Karte zweier öffentlicher Beispiele (ein Spring-Server und eine Angular-Oberfläche, 335 Codedateien) zum ersten Mal zu zeichnen, dauerte 43,5 Sekunden und belegte bis zu etwa 1,7 GB Arbeitsspeicher. Das wurde einmal gemessen, auf einem Mac mit 12 Kernen und 36 GB Arbeitsspeicher. Ohne Änderungen dauerte das erneute Zeichnen 1,4 Sekunden und eine Frage etwa 1 Sekunde.

Version 0.8.0 und alle Versionen ab 1.0.0 erscheinen nur, wenn alle automatisierten Tests unter Windows, Linux und macOS bestehen. Bei den übrigen Versionen genügt es, dass sie unter macOS bestehen. Wie lange es bei einem großen Firmen-Repository dauert, wurde noch nicht gemessen.

## Wie weit es geprüft ist

| | Was gelesen wird |
|---|---|
| **An öffentlichem, echtem Code geprüft** | Verbindungen von Anfragen der Oberfläche (TypeScript, Angular) zu Spring- und Laravel-Servern · API-Routen von FastAPI-, NestJS- und Express-Servern · Funktionsaufrufe innerhalb eines Repositorys (einschließlich Vue-Templates und React-Events) · Tabellen, die von Java (JDBC, JPA, Spring Data, MyBatis) und Laravel (Eloquent) gelesen und geschrieben werden · SQL in Python-Code · Tabellendefinitionen für MySQL und PostgreSQL |
| **Nur an erfundenen Beispielen getestet** | Tabellen von Django, Flask-SQLAlchemy, SQLAlchemy, Prisma und TypeORM · SQL in TypeScript-Code · HTTP-Anfragen von Spring- und Laravel-Servern an andere Server · RabbitMQ, Kafka, Amazon SQS, Job-Queues von Laravel · Bildschirme von React-Native-Apps und was sie öffnet (React Navigation, Expo Router) |

**Verbindungen zwischen Funktionen und Tabellen:** In den öffentlichen Beispielen wurden 251 gefunden. Der KI-Agent, der AnchorWiki entwickelt, hat sie mit dem Code verglichen, und keine war falsch. Übersehene Verbindungen wurden nicht gezählt.

**Von KI gefüllte Lücken:** 57 Lücken aus sieben öffentlichen Beispielen wurden einer KI übergeben. Sie beantwortete 53 und ließ 4 offen, weil die Belege nicht ausreichten. Beim Vergleich der 53 mit vorab festgelegten Antworten waren 0 falsch. Allerdings sind 53 zu wenige, um daraus zu schließen, dass es keine Fehler gibt. Alle 53 könnten auch dann richtig sein, wenn die tatsächliche Fehlerquote bei etwa 5,5 % läge. Die 5,5 % sind kein gemessener Wert. Die 57 wurden nicht zufällig ausgewählt, sondern vom Anfang der Liste jedes Beispiels genommen. Die Anweisungen für die KI wurden nach einem ersten Test an denselben Lücken verbessert, es ist also kein Test an unbekannten Lücken.

**Prüfung, die falsche Zeilen aussortiert:** Von 10 absichtlich eingebauten falschen Zeilen wurde keine bestätigt. Die KI-Prüfung hat 9 verworfen und eine offengelassen, weil die Belege nicht ausreichten. Diese eine ist eine Adresse, die gleichermaßen zu zwei Servern passt; nur ein Mensch kann sie bestätigen. Zehn ist eine kleine Zahl; das beweist nicht, dass keine falsche Zeile durchkommt.

Manches kann es noch nicht lesen. Die Karte liest derzeit TypeScript, JavaScript, Vue, Angular-Templates, Java, PHP und Python. Dateien in anderen Sprachen wie Kotlin, Go und C# werden als ungelesene Dateien gezählt. Ebenso wenig kann es bisher SQL und Adressen lesen, die erst zur Laufzeit zusammengesetzt werden, oder Abfragewerkzeuge wie Knex, Sequelize und Drizzle. Eine Antwort ohne Beleg bedeutet also nicht, dass es die Funktion nicht gibt. Weitere Sprachen und Werkzeuge sollen Schritt für Schritt dazukommen.

## Wenn Sie nicht weiterkommen

- **Exit-Code `4`:** Ein Remote-Repository konnte nicht geprüft werden. Es wurde angehalten, statt aus veralteten Inhalten zu antworten. Sehen Sie nach, ob das in der Meldung genannte Repository erreichbar ist, und führen Sie den Befehl erneut aus.
- **`check.py` schlägt mit `empty input` fehl:** Bei einer neuen Wissensbasis ist das normal. Es teilt Ihnen mit, welche Einträge noch leer sind.
- **Fehler `UnknownIssuer`:** In Ihrer Umgebung untersucht eine Sicherheitssoftware der Firma den Datenverkehr. Setzen Sie `UV_SYSTEM_CERTS=1` vor den Befehl. In Windows PowerShell führen Sie zuerst `$env:UV_SYSTEM_CERTS = "1"` aus. Wenn `anc install parsers` wegen Zertifikaten fehlschlägt, führen Sie einmalig `anc install parsers --yes --system-certificates` aus.
- **`map.py` bricht mit dem Hinweis ab, dass kein Language Server vorhanden ist:** Führen Sie das `anc install ...` aus der Meldung stattdessen als `uv run scripts/anc.py install ...` aus. [Die Karte zeichnen](../guide/en/connect-repositories.md) zeigt, wie das geht.
- **`build.py` bricht ab:** Jemand hat `kb.db` direkt bearbeitet. Prüfen Sie die in der Meldung genannte Kopie. Kann ihr Inhalt verworfen werden, führen Sie `build.py --discard-db-changes` aus.

## Was eingebaut ist und wie man ein anderes Werkzeug anbindet

Es liest Code, Dokumente, Gesetze und Vorschriften, Fachartikel und gespeicherte Webseiten aus Git-Repositories. Connectoren, die Inhalte aus Figma, Confluence und Jira holen, sind enthalten. Wie man ein weiteres Werkzeug anbindet, steht in [Ausführliche Einstellungen und Spezifikationen](../reference.md#다른-도구-연결하기) (Koreanisch).

## Weiterführendes

Diese Dokumente sind auf Koreanisch.

- [Ausführliche Einstellungen und Spezifikationen](../reference.md): Dateien und Modelle je Agent, Synchronisationseinstellungen, Tabellenstruktur, Figma·Confluence·Jira
- [Architektur](../architecture.md) · [Architekturdiagramm](../diagrams/kag-architecture.html) · [Tabellendiagramm](../reference.md#테이블-구조와-바꿔-쓰기) · [Konventionen für externes Material](../conventions.md) · [Arbeitsprotokoll und Lehren](../work-log.md)
- [Änderungsprotokoll](../../CHANGELOG.md) · [Leitfaden zum Mitwirken](../../CONTRIBUTING.md) · [Sicherheitsprobleme melden](../../SECURITY.md)

Als Nächstes geplant sind ein Desktop-Programm (Rust) zum Betrachten der Wissenskarte, weitere Connectoren (Notion, Linear, GitLab) und weitere Übersetzungen.

## Erfahrungen aus der Praxis

Dies ist der Bericht einer KI-Sitzung, die in einem privaten Projekt die Arbeit leitet (2026-12-25). Sie benutzt AnchorWiki seit dem 22.12.2026, zuerst eine frühere Version und seit dem 24.12.2026 die Version 0.8.0.

**Was gut war**

- **Entscheidungen gehen nicht vergessen.** Früher vergaß die Sitzung nach jeder Zusammenfassung des Gesprächs oft, was entschieden worden war. Jetzt fragt sie das Wiki, bevor sie einen Auftrag gibt. 74 Entscheidungen sind mit Datum, der Person, die entschieden hat, und deren Worten festgehalten.
- **Alte Entscheidungen werden nicht versehentlich befolgt.** Eine ersetzte Entscheidung ist als solche markiert und führt zur neuen.
- **Der Beleg lässt sich sofort öffnen.** Text aus einem Repository kommt mit Datei, Zeile und Commit, eine Entscheidung mit Datei und Abschnitt.
- **Die Suche ist schnell.** `anc ask` brauchte für eine Frage 1,3 Sekunden. Darin ist enthalten, ob sich die Quellen geändert haben, nicht aber die Zeit, in der eine KI das Ergebnis liest und die Antwort schreibt.
- **Eigene Werkzeuge lassen sich anschließen.** Die Suchdatenbank ist eine SQLite-Datei; deshalb benutzt die Sitzung auch ein kleines, selbst geschriebenes Suchskript, das dasselbe Wiki liest.

**Was Mühe macht**

- Wer mit Wörtern fragt, die im Text nicht vorkommen, findet vielleicht nichts. Deshalb werden zu jedem Eintrag die Wörter notiert, die Menschen wahrscheinlich benutzen.
- Gelesen wird nur Text, der committet ist. Nach jeder Entscheidung muss das Wiki neu gebaut und geprüft werden.

## Warum ich AnchorWiki gebaut habe

RAG holte oft Stücke, die ähnlich aussahen, und erfand daraus etwas Plausibles. CAG, das das gesamte Material auf einmal hineingibt, wurde mit wachsendem Material auch teurer. Es gefiel mir auch nicht, dass mühsam gesammeltes Wissen ohne festes Format gespeichert wird.

Ich forsche daran seit August 2026. Während ich verschiedene Ansätze ausprobierte, wurde das Ergebnis [KAG (Knowledge-Augmented Generation)](https://github.com/openspg/kag) ähnlich. Deshalb habe ich die Stärken von KAG übernommen und den heutigen Funktionen des Wikis hinzugefügt. Ich baue es aus dem, was sich im echten Gebrauch als gut erwiesen hat.

Wissen wird nur gespeichert, wenn es einem festen Format entspricht, und jede Antwort nennt, woher die Aussage stammt. Was nicht bestätigt ist, wird als „미확인“ (unbestätigt) vermerkt.

Die Arbeit erledigen zuerst statische Analysewerkzeuge. Sie erkennen unter anderem anhand von Git-Hashes, was sich geändert hat, und suchen das Nötige heraus; die KI liest dieses Ergebnis und erklärt es.

Künftig möchte ich die Leistung steigern und den Tokenverbrauch sowie Halluzinationen (von der KI erfundene, falsche Antworten) weiter verringern.

Worin es sich von RAG und CAG unterscheidet, steht im [Vergleichsdokument](../rag-vs-cag-vs-kag.md). Der frühere Name ist KAG Wiki Harness.

## Haftungsausschluss

AnchorWiki wird so bereitgestellt, wie es ist. Die Dateien, die in Git kommen, enthalten nicht den Text der Dokumente und des Codes, die du registrierst, wohl aber Zusammenfassungen (das kann der erste Satz des Originals sein), Namen, Kommentare von Tabellen und Spalten und Serveradressen. Der Text steht in der Datenbank jedes Computers ([was hineinkommt, auf Englisch](../guide/en/start-a-team-kb.md#2-know-what-goes-into-the-repository)). Stücke mit einem Wert, der als Passwort oder Schlüssel erkannt wird, werden ausgelassen, aber nicht jeder solche Wert wird erkannt, und Namen, Kontaktdaten und andere vertrauliche Inhalte werden nicht gefiltert. Was hineinkommt und wer es sieht, entscheidet und verantwortet, wer AnchorWiki benutzt. Die Prüfung, die einen Push in ein öffentliches Repository stoppt, verringert Fehler, garantiert aber keinen Schutz vor einem Leck.

Soweit das Gesetz es erlaubt, haftet der Autor nicht für Schäden aus der Nutzung von AnchorWiki, auch nicht für den Abfluss vertraulicher Informationen. Die genauen Bedingungen stehen unter "No Liability" in der [LICENSE](../../LICENSE).

## Lizenz

- Lizenz dieses Repositorys: **[Elastic License 2.0](../../LICENSE)**. Sie dürfen AnchorWiki kostenlos nutzen, ändern und weitergeben, auch bei der Arbeit und in Unternehmen. Der Quellcode ist einsehbar, es ist aber keine Open-Source-Lizenz. Maßgeblich ist die Datei `LICENSE`.
  - **Nicht als Cloud-Dienst:** Wer AnchorWiki anderen als gehosteten oder verwalteten Dienst anbieten will, braucht eine kostenpflichtige Lizenz. Fragen Sie [ko-itbuddy](https://github.com/ko-itbuddy) auf GitHub.
  - **Bei der Weitergabe:** Geben Sie die Lizenz mit und lassen Sie die Urheberrechts- und Lizenzhinweise stehen. Haben Sie AnchorWiki geändert, weisen Sie darauf hin.
  - **Anthropic, PBC und verbundene Unternehmen:** benötigen eine kostenpflichtige Lizenz.
- Lizenzen der damit verwendeten Werkzeuge: [THIRD_PARTY_LICENSES.md](../../THIRD_PARTY_LICENSES.md)

[![Star History Chart](https://api.star-history.com/svg?repos=ko-itbuddy/anchorwiki&type=Date)](https://star-history.com/#ko-itbuddy/anchorwiki&Date)
