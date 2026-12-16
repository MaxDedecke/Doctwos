# Codena – offene Arbeit

Stand: 16.12.2026

Je Punkt steht nur, was noch offen ist. Erledigtes wird gelöscht; der Verlauf liegt in der Git-Historie,
dauerhafte Entscheidungen stehen in [ENTSCHEIDUNGEN.md](ENTSCHEIDUNGEN.md). Neue Punkte bekommen die nächste
freie O-Nummer. Das Pilotmodell ist `qwen3-coder:30b` (E-17); „am Pilotmodell messen“ heißt mit
`scripts/eval_chat.py` bzw. `scripts/eval_search.py` gegen diesen Stand, mit mehreren Läufen.

## Reihenfolge

1. **Lizenz und Sicherheit:** O-391, O-408, O-392.
2. **Messung am Pilotmodell:** O-304, O-346/O-347, O-318/O-320/O-322, O-354, O-358, O-279/O-280, O-387.
3. **Ohne Dritte abschließbar:** O-397 bis O-399, O-369, O-349 bis O-351, O-353, O-356, O-186, O-299/O-272/O-302/O-303.
4. **Braucht Pilotbetrieb oder echte Clients:** O-187/O-259, O-250/O-260 bis O-263, O-251, O-199, O-254, O-258,
   O-312, O-325, Connector-Reste, lokale Deployments, vLLM.
5. **Braucht Betreiber, Kunde oder Entscheidung:** Mainframe, On-Prem, P3.
6. **DRV-Abnahmeschritte** (aus dem Evaluationsabgleich vom 04.12.2026; die Werkzeuge sind in Codena vorhanden):
   - BS2000: anonymisierte Programme aus rvSystem mit Copy-Elementen importieren, Buildprofil und Preflight fahren,
     Abweichungen als Parser-Arbeit erfassen.
   - DiMa (S3): die zehn Dokumenttypen als Topics anlegen, Space-Teilbäume zuordnen, Chat mit Topic-Filter prüfen.
   - `.spch` (S2): echte Datei an eine Testseite hängen und synchronisieren; erwartet wird „Text anzeigen“ in der
     Webansicht. Ist das Format binär, liefert die DRV die Formatbeschreibung.
   - Fachliche Messung (M6, M10): Fragen aus dem Abschlusstest (Warnung 235008 und 235220, Bereich „Rente“,
     Vergleich erkannter Einträge) als Fälle für `scripts/eval_chat.py` anlegen, mit `qwen3-coder:30b` auf dem Pilot
     fahren, Antworten von den DRV-Testern bewerten lassen.
   - Vertrag (A2): Vertragspositionen als Tabelle abbilden, sobald der Vertrag vorliegt.

## P1 – Lizenz und Sicherheit

| ID | Offen | Abnahme |
|---|---|---|
| O-391 | Quellcode-Angebot und GPL-/LGPL-Liste aller ausgelieferten Images erzeugt `scripts/gen-third-party-notices.sh` seit 10.12.; die Kontaktadresse kommt beim Bundle-Build aus `CODENA_NOTICE_CONTACT` (ohne sie bricht der Build ab). Offen: verbindliche Adresse festlegen und die Einordnung bestätigen. | Lizenzverantwortlicher. |
| O-408 | Pilot-Begleitrepo beim nächsten Pilot-Update auf das eigene Datenbank-Image umstellen: `codena-db` mit nach ghcr pushen und im Begleit-`docker-compose.yml` statt `pgvector/pgvector:0.8.6` eintragen (Weg C, `docs/DEPLOYMENT.md` 4.3 und 12). Bis dahin läuft der Pilot unverändert auf 0.8.6. | Nächstes Pilot-Update. |
| O-392 | Optional: CI-Job für `scripts/sbom-scan.sh` mit SBOMs als Artefakt. | Entscheidung, ob Funde den Build blockieren. |

## P1 – Antwortqualität und MCP

| ID | Offen | Voraussetzung / Abnahme |
|---|---|---|
| O-304 | Chat-Antwortqualität je Szenario aus `eval_product_scenarios.json` und `eval_chat_cases.json` am Pilotmodell messen, Streuung über mehrere Läufe ausweisen; Wiederholung nach Revisionswechsel der Referenzbestände. Produktschnitt über REST besteht 10/10. | Pilotmodell. |
| O-346 | Negativbehauptungen gegen den Index („hat keine `COPY`“) und echte, aber falsch zugeordnete Zeilen sind mechanisch nicht erkennbar; Kontrollflussfrage Q3 scheitert an der Werkzeugwahl. Ansatz: strukturelle Belegpflicht (ARBEITSLEITLINIE). | Am Pilotmodell 0 erfundene Kanten in 3 Läufen. |
| O-347 | Regressionstest für den Dateifokus bei expliziter COBOL-Programm-ID vor dem ersten Werkzeugaufruf. | — |
| O-318, O-320, O-322 | Quellenvalidierung, quellenweite Dateisuche (Fall C6) und Ground-Truth-Suite sind umgesetzt; Messung am Pilotmodell und Zielbestand steht aus. | Pilotmodell. |
| O-354 | Fairer A/B-Vergleich MCP gegen reinen Dateizugriff: fachliche Richtigkeit, Quellenqualität und Zitierform getrennt bewerten, Rubriken mit Hash einfrieren, Bewertung verblindet. Java-Vorsprung bisher 11 statt 15 Prozentpunkte (E-17). | Hold-out-Satz außerhalb des Repos. |
| O-358 | Modellzeit, lokale Leseaufrufe, Antworttokens sowie leere und doppelte Werkzeugaufrufe getrennt messen und reduzieren (Mehrzeit mit MCP zuletzt bei CREATE-Fragen). Toolaudits erfassen Dauer und Payloadgröße bereits. | Kein Cache ohne Rechte-, Varianten- und Revisionsbindung. |
| O-279, O-280 | Entitätstypen ohne Dokumentationswert (z. B. `maven_*`) vom Link-Lauf ausnehmen; Linkprüfung mit größerem Budget am Pilotmodell messen. | — |
| O-387 | Eval-Fälle COBOL und Java für das MCP-Werkzeug `drop`; entscheiden, ob `drop` als Chat-Werkzeug kommt. | — |
| O-349 | End-to-End-Abnahme von `get_call_flow` mit `execution`/`dependencies`/`all` am Syncope-Bestand. | — |
| O-350, O-351, O-356 | Fortsetzung von Flow und Quellen in echter Agentennutzung abnehmen: Auswahl nach Fragefokus statt nur nach Kantenart, Belegdeckung, ACL und Gesamtbudget; `trace_data_access` kürzt nach 1.200 Zeichen. | Agentenlauf mit tatsächlicher Nutzung der Folgeaktionen. |
| O-353 | Datenfluss: pfadsensitive Werte- und Kontrollflussanalyse, Paragraphenübergänge, weitere EXEC-Parameterrollen; Abnahme an CardDemo (Betragsherkunft, Ablaufdatumsregel, Batch-Nachwirkung). Fehlende Schreibzugriffe nie als Beweis werten. | — |
| O-369 | Java-Ausnahmefluss: dynamisch geworfene Typen, Ressourcen-Close-Wege, verschachtelte Semantik und Impact-Abnahme. | — |
| O-186 | Benchmark für Import, Delta-Sync, Linking, Suche und Speicher als versioniertes Skript. Basiszahlen Linking liegen vor. | — |
| O-299, O-272, O-302, O-303 | Fachliche E2E-Abnahme: je eine reale Java- und COBOL-Frage bis zur Originalstelle; Erkenntnisstatus inklusive Widerspruch und Zurückweisung mit Quellenwechsel und zwei Rollen. | Pilotteam. |

## P1 – Abnahme im Pilotbetrieb

| ID | Offen | Voraussetzung |
|---|---|---|
| O-187, O-259 | Werkzeugaufrufe und belastbare Zitation am Pilotmodell abnehmen; Profilprüfung ist lokal bestätigt. | Pilotmodell. |
| O-250, O-260 bis O-263 | Mischsprachen-, Shell-, HTML-, Ablauf- und Intent-Fixes am Pilotmodell abnehmen (lokal ausgerollt und reindiziert). | Pilotmodell. |
| O-251 | Embedding-Vertrag am Pilot-Endpunkt abnehmen, einmal mit funktionierendem, einmal mit abgeschaltetem Profil (lexikalischer Rückfall); keine fremden Projektinhalte. | Pilot. |
| O-199 | Streaming am Pilotmodell abnehmen; Rechte und Panelregeln sind abgenommen. | Pilotmodell. |
| O-254 | Betreibergrenzwerte und parallele Lastprobe (Import und Chat) am Mischbestand. | Betreiber. |
| O-258 | Import und Chat parallel gegen das Pilotmodell, First-Token-SLO abnehmen. | Betreiber. |
| O-312 | Modellresidenz und Embedding-Durchsatz während langer Imports am Pilot-GPU-Host messen. | Pilot. |
| O-289 | Shell-Funktionen (`DECLARES`) an einem Bestand mit Shell-Funktionen abnehmen. | Kundenbestand. |
| O-325 | VS-Code-Extension im Editor, JetBrains und Eclipse mit realen Clients abnehmen (`ide/README.md`). | Echte Clients. |

**Wissensquellen-Connectoren:** (a) `scripts/check_confluence.py` und den Sync gegen ein echtes Confluence
Server/Data Center und eine echte Ordnerfreigabe laufen lassen; (b) `docker-compose.watch-live.yml` (`rslave`) auf
einem systemd-Host verifizieren; (c) neue Confluence-Kommentare erscheinen erst mit der nächsten Seitenänderung;
(d) `.doc`/`.rtf` mit einem Korpus aus Word gespeicherter Dateien testen; (e) `DOC_CONCURRENCY` an einer großen
Instanz messen.

**Lokale LLM-Deployments (E-16):** (a) vLLM und Ollama als Deployment auf einem GPU-Host live abnehmen;
(b) Deployer, Engine-Images und Modelle ins Offline-Bundle; (c) Engine-Images per Digest festschreiben;
(d) Modellverwaltung (Liste, Löschen, Download-Fortschritt für vLLM/llama.cpp); (e) mehrere Embedding-Deployments
auf einer GPU (Speicherbudget); (f) Hinweis im Chat, wenn kein Profil aktiv ist.

**vLLM neben Ollama** (optional für Mehrbenutzerlast auf großen GPUs):

| ID | Offen |
|---|---|
| O-338 | Live-Abnahme vLLM mit einem Coder-Modell inklusive Tool-Calling auf einem GPU-Host (Profil, Prüfungen und Fehlermeldungen sind umgesetzt). |
| O-339 | Prompt-Präfix stabil halten (System-Prompt, Werkzeuge, statischer Kontext vorn), damit Prefix Caching greift. |
| O-340 | `inference_admission.py`: höhere Nebenläufigkeit für vLLM-Endpunkte, getrennte Kontingente für Chat und Embeddings. |
| O-341 | Versioniertes Compose-Profil für vLLM (Tensor Parallelism, Quantisierung) und Doku in [DEPLOYMENT.md](DEPLOYMENT.md), Abschnitt 6.6. |

## P2 – Mainframe und COBOL

Abnahmeregeln: [PARSER.md](PARSER.md), Abschnitt 2.8.

| ID | Offen | Voraussetzung |
|---|---|---|
| O-117 | Zielumgebung erfassen: Compiler, Format, CCSID, Bibliotheken, SCM, Subsysteme. | Kundenangaben; Vorlage sofort möglich. |
| O-129, O-134 | Versioniertes Mainframe-Manifest und belastbare Dateiklassifikation. | Vor nativen Importadaptern. |
| O-130 | Gemeinsamer Vertrag für lesende Mainframe-Exporte. | O-042, O-117. |
| O-135, O-137 | Compilergetreue Copybook-Suchfolge und variantenabhängige transitive Invalidierung abschließen. | Buildprofil und Manifest. |
| O-139, O-140 | COBOL-Sprachmerkmale, Programm-/Entry-/Aliasauflösung und dynamische Calls an Kundenfixtures absichern. | Kundenbestand. |
| O-141 bis O-143 | SQL-, CICS- und IMS/DL-I-Varianten samt Metadaten prüfen. | Kundenbestand. |
| O-145 bis O-147 | JCL/PROC, Build-/Binder-Manifest und Program-Dataset-Zuordnung strukturieren. | Bestätigter Umfang. |
| O-149 | Externe Sprachgrenzen und Symbol-/Build-Mappings im Graph; nur belegte Ziele auflösen. | — |
| O-151, O-152 | Preflight, Profilimport/-export, Offline-Weg, Auth, CA und Teilberechtigungen absichern. | Zielumgebung. |
| O-153, O-154 | Ressourcenverbrauch und Analysequalität am Kundenbestand messen. | Repräsentative Stichprobe. |
| O-155, O-156 | Dialekterweiterung, Generatorstände, Provenienz und CI reproduzierbar dokumentieren. | Erstes zusätzliches Kundenprofil. |
| O-313 | EBCDIC-Datendateien optional erschließen (CCSID, Satzformat, Zweck je Dataset), nie als Quellcode parsen. | Fachlicher Bedarf. |
| O-329 | JCL: symbolische Parameter in DSNs (`&LBNM..CNTL`) über `SET`/Prozedurparameter auflösen. | Kundenbestand. |
| O-337 | PL/I-Module als Aufrufziele (Profileintrag mit `callables`, E-22). | Kundenbestand. |
| O-395 | Assembler Stufe 3: Datenzugriffe (`READS`/`WRITES`) über symbolische Operanden, `USING` und DSECT-Felder aus `COPY`-Membern; Blocksteuerung der HLASM-Toolkit-Makros im Ablauf. | — |
| O-402 | Scheduler-Leser am ersten echten Kundenexport prüfen: Control-M JSON, IWS Composer und z/OS-Batch-Loader, Automic (aus Herstellerdoku gebaut; Control-M XML und CA-7 sind an CardDemo geprüft). Kalenderinhalte optional auflösen. | Kundenexport. |
| O-403 | DCLGEN: Hoststruktur-Felder (`DCL-…`) den Spalten zuordnen, damit Datenherkunft von der Spalte ins Programmfeld weiterläuft. | — |
| O-404 | Spalten- und Scheduler-Namenskanten im Wissensgraphen als Verbindung zeigen (heute nur Beweispaket und Ablauf-View). | — |
| O-405 | Eval-Fälle E-C7 bis E-C10 und E-J7 am Pilotmodell fahren (CardDemo mit DB2- und Scheduler-Dateien neu indizieren). | Pilotmodell. |
| O-396 | Weitere Assembler-Dialekte (z/VSE) als Tabelle in `parser/assembler/dialects.py`; Dialektwahl im Buildprofil (heute am Inhalt). BS2000 (ASSEMBH) ist vorab umgesetzt, Prüfung in O-414. | Kundenbestand. |

## P2 – On-Prem und Zielbestand

Installation und Betrieb: [DEPLOYMENT.md](DEPLOYMENT.md).

| ID | Offen | Voraussetzung |
|---|---|---|
| O-200 bis O-215 | Zielparameter der Pilotinstallation festhalten: Host, Adressen, Reverse Proxy/TLS, CA, Modell- und Embedding-Endpunkte mit Kontext- und Parallelitätsgrenzen, Testquellen, Backup-Ziel, Verwahrung von `.env` und Schlüsseln, Verantwortliche. Keine Geheimnisse eintragen. | Betreiber. |
| O-240, O-241 | Bestandssteckbrief (LOC, Module, Encodings, Java-Versionen, Buildsysteme, Frameworks, XSLT/Shell/JSP, Analysefragen) und verbindlicher Importweg (internes Git oder Snapshot; Submodule, LFS). | Pilotbestand. |
| O-243, O-245 | Java-Syntax und Aufrufauflösung am O-240-Bestand messen; nur nachgewiesene Lücken schließen, offene Ziele mit Grund sichtbar halten. | O-240. |
| O-244 | Gradle-/Ant-Metadaten nach dem Maven-Vertrag erfassen. | Nur wenn der Bestand sie nutzt. |
| O-252 | Inkrementelle Syncs im Mischbestand prüfen (Umbenennen, Löschen, Modul- und Ressourcenänderungen), Ergebnis gleich Vollimport. | O-241. |
| O-226 | Am Zielhost prüfen, welche Docker-Ports tatsächlich erreichbar sind (Docker umgeht UFW), Proxy-Ausnahmen, DNS aus den Containern. | Betreiber. |
| O-234, O-235 | Betriebsproben: Host-Neustart, Ausfall des Modellservers, Backup/Restore, Update-Rollback mit Wegwerfdaten. | Betreiber; Verfahren in DEPLOYMENT.md. |
| O-394 | GitLab und GitLabIssues vor Ort prüfen: interne Endpunkte, Zugriffsrechte, Zertifikate und fachliche Pilotfragen. | Interner Pilot. |
| O-409 | Asana-Connector live abnehmen: mit einem echten Konto (kostenloser Tarif genügt) ein Projekt mit Unteraufgaben, Kommentaren, benutzerdefinierten Feldern und Mehrfach-Zuordnung importieren, Webansicht, Chat-Filter und Löschabgleich prüfen. Gebaut und gegen die dokumentierte API getestet, nicht gegen Asana selbst. | Asana-Konto. |
| O-410 | Asana: Events-API je Projekt (Sync-Token) statt vollständigem Lesen, sobald ein Bestand das Rate-Limit spürbar ausreizt (E-25). | Großer Asana-Bestand. |
| O-411 | Git aus Repository-Kopie im Pilot abnehmen: Kopie des Kundenrepos unter `WATCHED_FOLDER` ablegen, Quelle anlegen, nach erneutem Kopieren inkrementellen Sync prüfen (DEPLOYMENT.md 18.4, E-26). Lokal am 16.12. vollständig durchgespielt (Dialog, Klon/Mirror/Bundle, Branch mit Schrägstrich, Aktualisieren, fehlende Kopie); offen ist nur ein echter Kundenbestand. | Nächstes Pilot-Update. |
| O-412 | OpenProject beim Kunden abnehmen: Adresse, Zertifikat, Token-Rechte, eigene Felder, Laufzeit am echten Bestand. Feststellen, was per Plugin oder Fork angepasst ist und ob die API diese Daten liefert (E-27). | Zugang zur Kundeninstanz oder anonymisierte API-Antworten. |
| O-413 | OpenProject: projektbezogene Kennungen (`PROJ-42`) erscheinen im Änderungspaket als „Jira-Vorgang“, reine Nummern (`#123`) fehlen in der Ticket-Historie (`change_package.py`). | Belegter Pilotbedarf. |
| O-414 | BS2000 am ersten echten Bestand prüfen: COBOL2000-Eigenheiten, KDCDEF-Schreibweise, SDF-P mit Ablaufsteuerung, FHS-/IFG-Formate als Gegenstück zu BMS, EDF03IRV/EDF041, `ASSIGN TO "literal"` als Link- oder Dateiname, Assembler-Module mit Kundenmakros (E-28, `docs/PARSER.md` Abschnitt 7.6). | Anonymisierter Bestandsausschnitt mit Copy-Elementen, KDCDEF und Prozeduren. |
| O-246 | Framework-Einstiegspunkte und Konfiguration verbinden. | Belegter Pilotbedarf. |
| O-157 | Vollständigen Offline-Installationslauf mit aktuellem Stand wiederholen. | Freigegebene Testinstanz. |
| O-225 | Lieferpaket optional als ZIP64 mit äußerer SHA-256. | Nur wenn der Transportweg ein Einzelarchiv verlangt. |
| O-333 | Helm-Charts für Kubernetes/OpenShift (Non-Root, NetworkPolicies, StorageClasses, Air-Gap). | Kundenbedarf. |
| O-334 | Delta-Offline-Bundles (nur geänderte Layer, Migrationen, Assets). | Kundenbedarf. |
| O-335 | Quoten je Nutzer/Team für Platz, Repository-Anzahl und Inferenz-Slots ([DEPLOYMENT.md](DEPLOYMENT.md), Abschnitt 20). | Mehrteam-Betrieb. |

## P2 – Tests

Suite und Ebenen: [TESTS.md](TESTS.md). Stand 09.12.2026: Zeilenabdeckung Backend 87 %, Parser 91 %
(ohne generierte ANTLR-Parser), Frontend 82 %; der E2E-Teil läuft isoliert mit Modell-Attrappe.

| ID | Offen | Voraussetzung |
|---|---|---|
| O-397 | E2E-Specs erweitern: Wissensquelle Jira/Confluence gegen eine Attrappe, Link-Manager-Arbeitsfläche, Änderungspaket aus einem Git-Diff, Erkenntnis anlegen und freigeben (Vier-Augen), MCP `answer_context` mit Token. | – |
| O-398 | `scripts/eval_search.py` als Teil der Suite gegen die Fixtures (deterministisch, Attrappen-Embeddings oder bge-m3 auf CPU); `scripts/eval_chat.py` als wiederholbarer Lauf am Pilotmodell mit Ablage der Ergebnisse. | Chat-Teil: Pilot-GPU. |
| O-399 | Restlücken der Abdeckung: `app/page.tsx` und `SplitPaneWorkspace` (je ca. 55–60 %), `ConfigSettingsTab` (45 %), `api/graph.py` (67 %), `api/system.py`, `api/knowledge_sources.py`. | – |

## P3 – Entscheidung oder bestätigter Bedarf

| ID | Punkt | Voraussetzung |
|---|---|---|
| O-001 | Formale Lasttest-Abnahme mit repräsentativem DRV-COBOL-Bestand. | Bestand und Kriterien von Fujitsu/DRV. |
| O-002 | Formale BITV-Abnahme. | Auftraggeber/Prüfstelle. |
| O-003 | Fujitsu-Farbkontraste prüfen, Design-Tokens ggf. ändern. | Markenfreigabe. |
| O-007 | CSV-Unterstützung bestätigen oder schließen. | Fachliche Entscheidung. |
| O-008 | Ollama-Strategie für CI. | Teamentscheidung, CI-Ressourcen. |
| O-035 | Prozessglobale Modellwahl auf Profil-/Request-Scope umstellen. | Mehrmandantenbetrieb. |
| O-042 | Endevor-/Git-Bridge-Importweg. | Kundenumgebung. |
| O-045 bis O-048 | SharePoint, S3, ServiceNow, GitHub-Issues einzeln nach Bedarf. | Zielkundenbedarf. |
| O-049 | Teams-Bot Stufe 1 ist umgesetzt (E-24, [DEPLOYMENT.md](DEPLOYMENT.md), Abschnitt 21); zurückgestellt: Live-Abnahme gegen einen Microsoft-365-Tenant (Registrierung, Tokenprüfung, Kartenupdate, Zuordnung per E-Mail). | M365-Testtenant (Backlog). |
| O-415 | Auswertung Etappe 2 (E-30): Themen der Fragen gruppieren und benennen (Batch-Slots), Zuordnung zu Topics bzw. Vorschlag für neue Topics. | – |
| O-416 | Auswertung: Berichte wöchentlich/monatlich im Posteingang; Mail oder Teams nur nach Entscheidung über externe Benachrichtigungskanäle. | Entscheidung Kanäle. |
| O-417 | Lücke schließen: Erkenntnis direkt aus der Lücke anlegen oder verknüpfen (API-Feld `insight_id` vorhanden, Oberfläche fehlt), Beispielfrage per Klick im Chat stellen, Lücke erst nach erneutem, belegtem Beantworten der Beispielfragen als erledigt führen (Batch-Slots). | – |
| O-418 | Quelle in Minuten: Vorschau vor dem ersten Einlesen (übernommen/ausgelassen mit Grund), Testfrage im Assistenten, Schutz bei Massenänderung; mit Crawler aus O-045. | – |
| O-419 | Fragemodus für Nicht-Entwickler (ein Feld, Beispielfragen aus Themen) und Übergabe an einen Menschen bei Lücke oder 👎. | Etappe 3. |
| O-420 | MCP-Aufrufe als Signale der Auswertung (Kanal `mcp`), Antwortsteuerung je Kanal und Vorrangantworten aus Erkenntnissen. | Etappe 3. |
| O-406 | Bot in Teams-Kanälen: Kanal fest an ein Projekt binden (Admin), Antwort nur mit den Rechten des Kanals statt des Fragenden. | Pilotbedarf. |
| O-407 | Weitere Bot-Adapter (Slack, selbst betriebenes Mattermost) auf dem Kern in `services/chat_bot/`. | Kundenbedarf. |
| O-050 | Ausschreibungsnachweise, Pentest, Whitepaper. | Vertrieb. |
| O-051 | Installer/Wizard, Upgrade-Pfad und Lizenzmodell für breiteren Vertrieb. | Mehr als einzelne Pilotkunden. |
| O-074 | Vision-Modell für Bilder oder dauerhafter Bild-Skip. | Fachliche Entscheidung. |
| O-161 | RP-initiated OIDC-Logout. | IdP-Anforderung. |
| O-163 | SSO-Sitzungsdauer und erneute IdP-Prüfung. | Sicherheitszusage des Betreibers. |
| O-172 | Interviewbasierte Wissensquelle mit menschlicher Freigabe. | Fachliche Priorisierung. |
| O-173 | Keyword-/Volltext-Rückfall unter Verschlüsselung. | Belegter Recall-Fehler. |
| O-174 | Strukturtreue PDF-Extraktion. | Belegter Qualitätsfall. |
| O-185 | Kontingente für Import, Linking und globale Batch-Läufe trennen. | SLOs mit Betreiber. |
| O-274 | PR-/MR-Diskussionen als Wissensquelle (E-14). | Pilotbedarf. |
| O-275 | Fachbereichsübersichten aus Zweck, Systemen, Regeln und Verantwortung. | Bestätigte Quellen. |
| O-278 | Pilotaufgaben und Ausgangswerte für Fehleranalyse, Einarbeitung, Änderungsvorbereitung. | Pilotteam. |
| O-328 | Pre-Commit-/CI-CLI: Git-Diff gegen den Aufrufgraphen, Auswirkungsradius vor dem Commit. | Bedarf. |
| O-332 | Wiederkehrende Erklärungen als Graph-Knoten zwischenspeichern. | Bedarf. |
| O-385 | Kopfzeilen-Suche: Trefferweg kennzeichnen, je Datei gruppieren, Parameter/lokale Variablen zurückstufen. | Nutzerrückmeldung. |
| O-193 | Agent öffnet Suchergebnisse als gefilterte Suchansicht. | Nutzerbedarf. |
| O-197 | Agent öffnet eine Verknüpfung samt Belegen im Link-Manager. | Nutzerbedarf. |
| O-198 | Agent öffnet Import- und Jobstatus im Job Center. | Nutzerbedarf. |

## Bewusst zurückgestellt

| ID | Punkt | Wiederaufnahme |
|---|---|---|
| O-006 | Git-Performance mit `repack`/`fetch --refetch` messen. | An einem großen Bestand. |
| O-089 | Lokales Fine-Tuning aus Chatfeedback. | Ausreichendes Volumen und Kundenzustimmung. |
| O-128 | Native Mainframe-Satzformate (variable Satzlängen). | Nativer Mainframe-Connector. |
| O-131 bis O-133 | Native z/OS-/BS2000-/SCM-Adapter. | Nach O-042/O-130 und belegter Lücke. |
| O-144 | UDS, SESAM, Adabas, IDMS, MQ (openUTM: E-28). | Je bestätigtem Zielsystem. |
| O-148 | Utility-Steuerkarten (LMS-, SORT-, IDCAMS-Anweisungen); SDF-Prozeduren: E-28. | Nach O-117 mit konkretem Exportformat. |
| O-166 | Serverseitige Link-Manager-Pagination. | Fünfstellige Linkmenge. |
| O-181 | Blind-Index auf Tokens für den Keyword-Pass. | Bestand über der Speichergrenze (heute 400 Mio. Zeichen). |
| O-182 | Persistenter Cache für Entity-Embeddings. | Entfernter Embedding-Endpunkt mit hoher Latenz. |
| O-316 | Chat-Startpfad unter Importlast verschlanken. | Wenn Chat-Reserve und Fair-Batching nicht reichen. |
| O-326, O-327 | Patch-Vorschläge, Testgenerierung. | Produkt bleibt lesend. |
| O-331 | CPU-Coder-Modell für reine CPU-Hosts. | Nicht verfolgt; GPU ist gesetzt. |
| O-336 | Generierte Dokumentation ins Kunden-Repository schreiben. | Nicht verfolgt. |
