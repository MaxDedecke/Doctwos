# DRV-Abgleich: Neubewertung der offenen Punkte

Stand: 03.12.2026 · Auftrag vom 03.12.2026 (CLAUDE.md, „DRV-Abgleich“)

Grundlage ist der Evaluationsabgleich gegen den DRV-BB-WDS-PoC (Bewertungskriterien, Dokument 1, und Abschlusstest-Befunde
vom 10.06.2026, Dokument 2), erstellt gegen `pilot-20261202` (Commit `bbeb4af`). Hier stehen alle Punkte, die dort nicht
als erfüllt galten (rot, gelb oder grau), mit ihrer neuen Bewertung. Die Bewertung richtet sich nach dem Stand auf
`develop` vom 03.12.2026 und nicht nach dem Pilot-Image. Wirksam beim Kunden wird der Stand erst mit dem nächsten
Pilot-Image.

Bewertung:

- **Erfüllt:** Die Funktion ist umgesetzt und durch Tests abgesichert.
- **Erfüllt, Abnahme offen:** Die Funktion ist da, ihr Nutzen zeigt sich aber erst am DRV-Bestand.
- **Adressiert:** Codena kann den Punkt nicht allein schließen. Der Weg dahin ist festgelegt, ebenso wer was liefert.

## Ergebnis auf einen Blick

| Punkte | Vorher | Neu |
|---|---|---|
| M2, M4, S3, S4, A3 | Anderes Konzept / Offene Lücke | **Erfüllt** |
| M16 Expertenmodus „alle Daten“, S6 Relationsvergleich | Anderes Konzept | **Anderes Konzept (bewusst)**, mit Begründung |
| M6 Semantischer Auswahltest für LLMs | im Bericht „voll“, gemeint war aber die Suche | **Adressiert** (Messung per Skript, kein Werkzeug in der Oberfläche) |
| S2 und Dok. 2 S. 10/39 (`.spch`) | Teilweise / Offen | **Erfüllt, Abnahme offen** (echte `.spch`-Datei) |
| M10 Fachliche Korrektheit | Nicht prüfbar | **Adressiert** (Messung am DRV-Bestand per Skript) |
| A2 Vertrag | Nicht prüfbar | **Adressiert** (Vertrag fehlt; Abbildungsweg steht) |
| Dok. 2 S. 3, S. 8, S. 15 (D-5), S. 17–18, S. 44 | Teilweise / Hinweis | **Erfüllt** |
| Bedingte Kompilierung `>>IF` (O-124) | Offen | **Erfüllt** |
| BS2000 / COBOL2000 | Nicht abgenommen | **Adressiert** (braucht anonymisierte DRV-Programme) |

Offen bleibt außer M6, M16 und S6 (Auswahltest, „alle Daten“ und Importvergleich bewusst nicht gewollt) keine Lücke, die Codena allein schließen
könnte. Was übrig bleibt, braucht Material oder eine Messung der DRV: den Vertrag, eine `.spch`-Datei, Programme aus
rvSystem und eine fachliche Bewertung durch die Tester.

## Dokument 1: Bewertungskriterien

| Nr. | Kriterium | Vorher | Neu | Was sich geändert hat |
|---|---|---|---|---|
| M2 | Filtern und Gruppieren von Anfragen | Anderes Konzept | **Erfüllt** | Jede Anfrage (Chat-Sitzung) bekommt ein Paket (Topic, beliebig tief geschachtelt). Der Verlauf in der Sidebar lässt sich danach filtern; ein Paket schließt seine Unterpakete ein. `services/chat_session_topics.py`, `components/sidebar/SessionFilterBar.tsx`. Einen Status offen/erledigt an Chats gibt es bewusst nicht (am 03.12.2026 kurz eingebaut und wieder entfernt): Chats sind persönlich, offene Klärungen im Team laufen über die Erkenntnisse mit Status, Priorität, Zuständigem und Prüfer. |
| M4 | Abfragen erstellen, bearbeiten, löschen | Anderes Konzept | **Erfüllt** | An die Stelle manueller Cypher-Queries treten gespeicherte Abfragen: Frage plus Topic-Filter, privat oder für das Projekt geteilt. Sie lassen sich anlegen, bearbeiten, löschen und mit einem Klick erneut ausführen. Bearbeiten darf nur der Ersteller oder ein Admin. `api/saved_queries.py`, `components/SavedQueriesDialog.tsx`. |
| M6 | Semantischer Auswahltest für LLMs | im Bericht „voll“, gemeint war aber die Suche | **Adressiert** | Ein Auswahltest in der Oberfläche war gebaut und wurde am 03.12.2026 bewusst wieder entfernt. Modelle werden mit `scripts/eval_chat.py` verglichen: Fachfragen mit Prüfregeln (erwartete Begriffe, Fundstellen) aus `backend/tests/fixtures/eval_chat_cases.json`, je KI-Profil ein Lauf (`--profile`). Die syntaktische Prüfung je Profil (M5) bleibt in der Oberfläche. |
| M10 | Fachliche Korrektheit der Antworten | Nicht prüfbar | **Adressiert** | Gemessen wird wie in M6 mit `scripts/eval_chat.py`; die fachliche Bewertung der Antworten machen die DRV-Tester anhand der Ergebnisdatei (`--out`). **Offen:** die Messung selbst, siehe „Abnahmeschritte“. |
| M16 | Expertenmodus „alle Daten anzeigen“ | Anderes Konzept | **Anderes Konzept (bewusst)** | Bei großen Beständen lässt sich nie alles in einem Bild zeigen: Die Übersicht ist auf `KNOWLEDGE_GRAPH_OVERVIEW_MAX_NODES` Knoten begrenzt (Standard 2.000). Ein Schalter „alle Daten“ würde also einen beliebigen Ausschnitt zeigen, der wie Vollständigkeit aussieht. Ein solcher Schalter war am 03.12.2026 kurz eingebaut und ist wieder entfernt; die Entscheidung steht in `docs/GRAPH_VIEWS_ARCHITECTURE.md` (kein Inventarmodus in der interaktiven Ansicht). Vollständig erreichbar sind die Daten über begrenzte Ansichten mit Filtern, „+N“ zum Nachladen nicht geladener Verbindungen je Knoten, Fokus auf die Nachbarschaft, Suche und Dateibaum sowie den Export über die API (`include_isolated=true`). Braucht die DRV ein Inventar, ist die richtige Form eine paginierte Liste, kein Graph. |
| S2 | Dokumentation (DiMa) korrekt anzeigen, auch `.spch` | Teilweise | **Erfüllt, Abnahme offen** | Anhänge unbekannten Typs (etwa `application/octet-stream`) werden bis 2 MB geladen und als Text indiziert, wenn ihr Inhalt erkennbar Text ist. In der Webansicht öffnet „Text anzeigen“ den indizierten Text, und der Chat kann daraus zitieren. `parser/connectors/attachment_text.py`. **Offen:** Probe mit einer echten `.spch`-Datei. Ist das Format binär, bleibt es beim Download; dann braucht es einen eigenen Leser und dafür die Formatbeschreibung. |
| S3 | Dokumenttyp laut Klassifizierung berücksichtigen | Offene Lücke | **Erfüllt** | Topics sind zugleich die Klassifizierung, wie im Auftrag vorgeschlagen: Eine Confluence-Seite wird in Codena einem Topic zugeordnet, auf Wunsch samt Unterseiten, statt dass der Titel ein Themenpräfix tragen muss. Die Zuordnung erfolgt direkt in der Webansicht. Der Chat kann auf Topics samt Unterthemen eingrenzen. Jeder gefundene Abschnitt bringt seinen Dokumenttyp als Zeile „Thema: …“ mit ins Modell. `services/topic_scope.py`, `components/WebDocumentTopics.tsx`. **Einrichtung:** Die DiMa-Typen (Arbeitshilfe, BtV, Entwicklung, GRA, Norm, Oberfläche, Schlüssel, TAA, Test, Urteil) werden einmal als Topics angelegt und die Teilbäume zugeordnet. |
| S4 | Sprung an die richtige Stelle einer langen Confluence-Seite | Offene Lücke | **Erfüllt** | Zitate und Verknüpfungen tragen die Zeile im Index. Daraus ermittelt `/resolve` die Abschnittsüberschrift und den Zeilentext. Die Webansicht sucht in der Live-Seite nacheinander nach Anker-ID, Zeilentext im Abschnitt, Überschrift und Zeilentext, springt hin und hebt die Stelle hervor. Ein Neuindizieren ist nicht nötig. `services/web_documents/locate.py`, `lib/webDocumentLocate.ts`. |
| S6 | Re-Import: alte und neue Relationen vergleichen | Anderes Konzept | **Anderes Konzept (bewusst)** | Ein automatischer Vergleich der Dateibeziehungen je Import war am 03.12.2026 kurz eingebaut und ist wieder entfernt: Auf Dateiebene beantwortet er keine Fachfrage und trennt nicht zwischen Code- und Analyseänderung. Codena beantwortet „was hat sich durch die Änderung verschoben“ stattdessen am Commit: Das Änderungspaket ordnet Git-Diff-Zeilen Routinen zu und zeigt deren Aufrufer und Abhängigkeiten (`GET /projects/{id}/change-package?base_ref=…&head_ref=…`), die Commit-Prüfung markiert betroffene Erkenntnisse als veraltet, und der inkrementelle Sync erhält bestätigte Verknüpfungen über Inhalts-Fingerprints. |
| A2 | Funktionalitäten aus dem Vertrag abgebildet | Nicht prüfbar | **Adressiert** | Der Vertrag beziehungsweise Anforderungskatalog liegt Codena nicht vor. **Weg:** Sobald er vorliegt, bekommt jede Vertragsposition eine Zeile in diesem Dokument: Anforderung, Funktion in Codena, Nachweis (Test oder Prüffrage im Auswahltest). Funktionale Positionen werden zusätzlich als Prüffragen hinterlegt, damit die Abnahme wiederholbar ist. **Von der DRV:** Vertrag oder Leistungsbeschreibung. |
| A3 | Abfragen in Paketen bündeln, Redundanzen vermeiden | Anderes Konzept | **Erfüllt** | Gespeicherte Abfragen und Anfragen liegen in Paketen (Topics, hierarchisch). Ein Paket bündelt wiederkehrende Fragen samt Filter. Freigegebene Erkenntnisse speisen weiterhin künftige Antworten. |

## Dokument 2: Befunde aus dem Abschlusstest

| Seite | Befund | Vorher | Neu | Was sich geändert hat |
|---|---|---|---|---|
| S. 3 | Dokument-zu-Dokument-Beziehungen für Nicht-IT-Nutzende | Teilweise | **Erfüllt** | Für Fachanwender gibt es drei Wege ohne Code. Erstens bündeln Topics Seiten fachlich (Gesetz, Gremium, Verfahren), und Chat und Abfragen grenzen darauf ein. Zweitens zeigt die Webansicht unter „Verknüpfungen“ die im Link-Manager bestätigten Dokument-zu-Dokument-Verknüpfungen der Seite und öffnet sie direkt (`services/web_documents/linked_documents.py`). Drittens vergleicht der Link-Manager Menge A mit Menge B auch rein zwischen Wissensquellen. |
| S. 8 | Dashboard und mehrstufige Paketierung von Fragen | Teilweise | **Erfüllt** | Topics sind hierarchisch. Anfragen haben ein Paket, gespeicherte Abfragen sind nach Paket gruppiert (siehe M2, M4, A3). Den Status offener Fragen führen die Erkenntnisse mit ihrer Arbeitsliste. |
| S. 10, 39 | Eingebettete `.spch`-Testfälle fehlen | Offen | **Erfüllt, Abnahme offen** | Siehe S2: Ist der Inhalt Text, wird er indiziert, ist im Chat zitierbar und in der Webansicht lesbar. |
| S. 15 | Link-Manager nicht in der Panel-Synchronisation (D-5) | Hinweis | **Erfüllt** | Der Link-Manager folgt der Auswahl in anderen Panels und filtert auf deren Verknüpfungen. Er lässt sich abkoppeln und wieder koppeln. Regel PS-30 in `docs/PANEL_SYNCHRONISATION.md`, `lib/linkManagerFocus.ts`. |
| S. 17–18 | Verknüpfungen zu wenig konkret (Seite statt Stelle) | Teilweise | **Erfüllt** | Wie S4: Die Webansicht springt zur verknüpften beziehungsweise zitierten Stelle, etwa „WG 235008“, und hebt sie hervor. |
| S. 44 | Bereichsbezogene Suche statt globalem Strg+F | Teilweise | **Erfüllt** | Die Webansicht hat eine eigene Suchleiste im Panel (Lupe oder Strg+F) mit Trefferzahl und Weiterspringen. Der Code-Viewer hatte das schon über Monaco. `components/WebDocumentFindBar.tsx`. |
| Vorbehalt | Bedingte Kompilierung `>>IF` | Offen | **Erfüllt** | `>>DEFINE`, `>>IF`/`>>ELIF`/`>>ELSE` und `>>EVALUATE`/`>>WHEN` werden ausgewertet, mit Vergleichen, `IS [NOT] DEFINED` und `AND`/`OR`/`NOT`. Sicher inaktive Zweige entfallen. Was sich nicht entscheiden lässt, bleibt als bedingte Kante mit ihrem Ausdruck erhalten. Behoben ist dabei auch ein Fehler im festen Format: Direktiven ab Spalte 8 verschluckten dort beide Zweige, ohne dass eine Meldung kam. `parser/cobol/conditional.py`, O-124 in `docs/MAINFRAME_KOMPATIBILITAET.md`. |
| Vorbehalt | BS2000 / Fujitsu COBOL2000 nicht abgenommen | Offen | **Adressiert** | Es gibt keinen öffentlichen Bestand, an dem sich messen ließe. Allgemeine Konstrukte sind abgedeckt: prozedurale Copybooks, Kodierungen (EBCDIC, cp273/CCSID 1141), Copybook-Suchfolge, Buildprofil mit Preflight sowie bedingte Kompilierung. **Weg:** Die DRV liefert eine anonymisierte Stichprobe aus rvSystem, darunter `GVSQ0`, `CRVS0.cpy` und `CGVS2.cpy` sowie Programme mit openUTM-/KDCS-Aufrufen. Diese läuft durch Buildprofil und Preflight; jede Abweichung wird als Grammatikmaske oder Parser-Erweiterung umgesetzt (E-15) und als Golden File festgehalten. |

## Abnahmeschritte mit der DRV

Diese Schritte schließen die Punkte „Abnahme offen“ und „Adressiert“. Für jeden Schritt ist das Werkzeug in Codena
vorhanden.

1. **Stichprobe aus rvSystem (BS2000).** Die DRV liefert anonymisierte Programme mit Copy-Elementen. Codena fährt
   Import, Buildprofil und Preflight; Abweichungen werden als Parser-Arbeit erfasst.
2. **DiMa-Klassifizierung einrichten (S3).** Die zehn Dokumenttypen als Topics anlegen und die Teilbäume der Spaces
   mit Unterseiten zuordnen. Danach den Chat mit Topic-Filter auf Stichfragen prüfen.
3. **`.spch`-Probe (S2).** Eine echte `.spch`-Datei an eine Testseite hängen und synchronisieren. Erwartet wird
   „Text anzeigen“ in der Webansicht. Ist das Format binär, muss die DRV die Formatbeschreibung liefern.
4. **Fachliche Messung (M6, M10).** Die Fragen aus dem Abschlusstest als Fälle für `scripts/eval_chat.py` anlegen:
   Warnung 235008, Warnung 235220, Prüfung Bereich „Rente“, Vergleich erkannter Einträge, jeweils mit Prüfregeln für
   erwartete Begriffe und Quellen. Den Lauf auf dem Pilot mit `qwen3-coder:30b` fahren, danach bewerten die DRV-Tester
   die Antworten aus der Ergebnisdatei. Das Ergebnis wird hier eingetragen.
5. **Vertrag (A2).** Sobald er vorliegt, die Vertragspositionen hier als Tabelle abbilden, wie unter A2 beschrieben.
