# Claude Instructions — Codena

Kontext für KI-Agenten, die an Codena arbeiten.

**Was Codena ist:** ein On-Premise-Wissensassistent für große COBOL-Bestände.
Nutzer stellen Fragen in natürlicher Sprache, bekommen Antworten mit klickbaren
Quellen im Originalcode, und navigieren Programm→Section→Paragraph sowie den
Aufrufgraphen. Das Produkt wurde aus einem früheren Template herausgelöst;
die heutige Fachlogik und Architektur sind COBOL-zentriert.

**Name:** Das Produkt heißt **Codena** (E-21), technische Bezeichner durchgängig `codena` (`codena_models`,
Container `codena-*`, `CODENA_*`).

**Vor jeder Arbeit lesen:** zuerst `docs/ARBEITSLEITLINIE.md` (dauerhafte Regeln),
dann `docs/TODO.md` (priorisierte Liste offener Änderungen) und `docs/ENTSCHEIDUNGEN.md`
(festgelegte Streitpunkte).

## Architekturprinzipien

1. **On-Premise per Default, Cloud nur als Opt-in.** Der Standard-Stack startet ohne Modellserver. Lokales Ollama ist ein
   explizites Profil; interne Remote-Endpunkte können unabhängig für Chat und Embeddings konfiguriert werden. Cloud-LLM-Profile (OpenAI/Gemini/Anthropic)
   sind ein ausdrückliches Opt-in pro Kunde, gated über `cloud_llm_allowed()` in
   `backend/core/config.py` — nie Default.
2. **Strikt Open Source.** Nur MIT/BSD/Apache-2.0. Jede neue Abhängigkeit muss in
   im für AP-9 vorgesehenen Lizenz-/Provenienzartefakt nachgetragen werden
   (Release-Voraussetzung).
3. **Keine zusätzlichen Datenbank-/Such-Services.** Neben Backend, Frontend, Parser-Worker/Beat, DB, Redis und Ollama gibt es
   `link-worker` (Verknüpfungen) und `deployer` (nur mit Compose-Profil `deployer`: hat über docker.sock
   Root auf dem Host; die Anwendung muss ohne ihn laufen). Kein Neo4j, kein ElasticSearch, keine
   ANTLR-/tree-sitter-Runtime. Jede Komponente kostet OSS-Clearing,
   Offline-Bundle-Aufwand und Betriebsrisiko. **Ausnahme (E-11):** eine
   aktiv genutzte Sprachparser-Grammatik-Runtime (`antlr4-python3-runtime`,
   reines Python, kein JRE im Laufzeit-Image) ist erlaubt, wenn ein Visitor
   die Grammatik-Ausgabe aktiv in `ParseResult` überführt — keine
   Importierung auf Vorrat. Details/Bedingungen: `docs/ENTSCHEIDUNGEN.md`
   E-11.
4. **Skalierung by Default.** Alles muss 100-GB-Monorepos überstehen: streamen
   statt laden, wiederaufsetzbar statt „von vorn", asynchron im Celery-Worker.
5. **Zeilennummern sind heilig.** Jede Entity und jede Kante trägt die physische
   Start-/Endzeile der Originaldatei. Copybooks werden **nie** in den Programmtext
   expandiert — sonst verschieben sich alle Zeilennummern und die Navigation bricht.

## MCP-Ziel: Antworten in O(1) Schritten für Agenten

Der MCP-Server (`backend/mcp_server.py`, Werkzeug `answer_context`; das Belegpaket selbst baut
`backend/services/answer_context.py`, den auch der Chat-Agent nutzt) soll Agenten so bedienen, dass eine typische
Frage in **einem** Werkzeugaufruf beantwortbar ist (nahezu O(1); immer ist unrealistisch). Der Server bereitet die
Antwort aus dem Index vor, der Agent muss sie nicht aus mehreren Werkzeugläufen zusammensuchen. Gemessen am Chat:
Wo das Beweispaket die Antwort fertig enthält (COPY-Liste, Herkunftskette), bestehen auch kleine Modelle (`qwen3:8b`)
die Prüfung zuverlässig; wo der Agent selbst suchen muss, schwankt sie.

Regeln dafür:

1. **Sprachunabhängig bauen.** Beweispaket-Bausteine (Einbindungen, Kontrollfluss, Datenherkunft, ...) lesen nur
   Rollen aus dem `LanguageProfile` (`packages/codena-models/codena_models/language_profile.py`), nie `COPY`, `PERFORM`, `data_item` oder
   `IMPORTS` direkt. COBOL und Java müssen mit demselben Baustein funktionieren; weitere Sprachen kommen durch einen
   Profil-Eintrag dazu, nicht durch neuen Servercode.
2. **Fehlt dem Server eine Angabe, wird der Parser erweitert** (Entscheidung E-15), nicht im Server geraten oder mit
   Zeilennähe-Heuristiken überbrückt. Jeder Sprachparser erfüllt den Parser-Vertrag in `docs/ENTSCHEIDUNGEN.md` E-15
   (Rollen der Entitäts- und Kantentypen; Datenzugriffe mit Anweisungsbezug als Kantenmetadaten `operation`/`operand_role`
   oder als Tabelle `meta.data_flow` an der Routine).
3. **Jede belegbare Angabe trägt `cite`** (`pfad/datei.ext:zeile`) und ist als klickbare Quelle auffindbar
   (`services/chat_sources.py::extract_tool_sources`). Unbelegtes wird als Lücke benannt (`unresolved`, `external`, `unknown`),
   nie ergänzt.
4. **Das Paket bleibt begrenzt** (`max_chars`, `services/evidence_fit.py::fit_evidence`; Evidenz geht vor Indexstatus und Zusatzlisten) und trägt Bausteine nur, wenn die Frage danach klingt
   (Intent), damit andere Fragen nichts kosten.
5. **Messen, nicht annehmen:** Neue Bausteine bekommen Eval-Fälle für COBOL **und** Java (`backend/tests/fixtures/`,
   `scripts/eval_search.py`, `scripts/eval_chat.py`) und einen Unit-Test pro Sprache.

## Tech-Stack

- **Frontend:** Next.js (React), Tailwind, Monaco Editor, Framer Motion — `frontend/`
- **Backend:** FastAPI — `backend/`
- **Parser:** Celery-Worker — `parser/`, COBOL-Parser unter `parser/cobol/`
- **DB:** PostgreSQL + pgvector (HNSW, bge-m3 = 1024 Dimensionen)
- **Queue:** Redis/Valkey
- **LLM:** Ollama (`qwen3:8b` als Standard, nur Untergrenze/Demo), Embeddings `bge-m3`
- **Datenmodell:** ein gemeinsames Paket `packages/codena-models` (Import `codena_models`,
  ORM in `codena_models/database.py`, Spaltentypen in `crypto_types.py`). Backend- und
  Parser-Image installieren es über den zweiten Build-Kontext `models`
  (`additional_contexts` in `docker-compose.yml`); lokal/CI `pip install packages/codena-models`.
  Modelländerung = Alembic-Migration in `backend/alembic/` + Versionsnummer in
  `codena_models/__init__.py` erhöhen + Backend **und** Parser neu bauen.

## Umgebung

- DB: `postgresql://admin:password@db:5432/codena`
- Redis: `redis://redis:6379/0`, Ollama: `http://ollama:11434`
- Frontend: `http://localhost:3000`, Backend: `http://localhost:8000`
- Erststart legt einen Superuser an (`BOOTSTRAP_SUPERUSER`, Passwort aus
  `BOOTSTRAP_SUPERUSER_PASSWORD` oder generiert + einmalig im Startlog).

## Arbeitsweise

- **Expliziter Auftrag 26.10.2026:** Die Parser-Erweiterungen aus
  `docs/PARSER.md` (Abschnitt 3) sind beauftragt; Paket 5 ist ausgenommen.
- **Expliziter Auftrag 28.10.2026:** COBOL-Parser-Ausbau für On-Prem-Reife bei vorhandenem Git: Kodierungs-Rückfall,
  Buildprofil mit Preflight, Copybook-Suchfolge, Grammatik-Masken und BMS. Quellsystem-Flexibilität
  (Endevor, PDS u. ä.) bleibt zurückgestellt.
- **Expliziter Auftrag 29.10.2026:** Wissensgraph – nicht geladene Verbindungen je Knoten anzeigen („+N“)
  und an Ort und Stelle in die Übersicht nachladen; Kanten-Grundgerüst der Übersicht (ab 1.000
  Dateikanten je Datei die 3 gewichtigsten); vorberechnete Dateikanten (`code_file_edges`, am
  Sync-Ende je Projekt neu berechnet); Gruppen-Knoten nach Kopplung (Louvain), Topics gehen vor.
- **Expliziter Auftrag 01.11.2026:** Webansicht für Tickets und Wikiseiten neu aufgebaut: gemeinsames Format, Adapter je
  System, Rückfall auf den Index (`docs/ARCHITEKTUR.md`, Abschnitt 5). Muss für beliebige weitere Systeme adaptierbar bleiben.
- **Expliziter Auftrag 02.11.2026:** Im Text genannten Code im Web Viewer zeigen, leere Starts der Abhängigkeiten- und
  Ablauf-View beheben, Testschalter in der Abhängigkeiten-View.
- **Expliziter Auftrag 06.11.2026:** Link-Manager – Analyse-Arbeitsfläche (bildschirmbreiter Dialog): Menge A gegen
  Menge B aus Filtern (Typ je Sprache, Repository, Wissensquelle) und einzeln gesuchten Objekten, auch leer beginnend;
  erweiterbar für weitere Sprachen und Quelltypen (`codena_models/link_sets.py`, `docs/ARCHITEKTUR.md`, Abschnitt 7).

- **Expliziter Auftrag 06.11.2026 (Dialekte):** COBOL-Parser Dialekt für Dialekt erweitern, zuerst Standard-Konstrukte,
  die auch IBM-Bestände betreffen (verschachtelte Programme, `EXIT PERFORM [CYCLE]/PARAGRAPH/SECTION`), danach
  GnuCOBOL/Micro Focus (Stand: `docs/PARSER.md`, Abschnitt 2). Grammatikänderungen in `parser/cobol/grammar/Cobol85.g4` sind mit `// Codena:` markiert;
  Neuerzeugung mit ANTLR 4.13.2 nur zur Entwicklungszeit (`parser/cobol/grammar/README.md`, E-11).

- **Expliziter Auftrag 06.11.2026 (Benutzerinfo):** Klick auf den Nutzer in der Sidebar öffnet einen kleinen Dialog mit
  Benutzername, E-Mail, Rolle, Anmeldeart, Teams, letzter Anmeldung und Anlagedatum (`/auth/me` liefert die Felder).

- **Expliziter Auftrag 21.11.2026 (Chat langfristig):** Aus dem Chat-Review (Astra) beauftragt: Compacting des Gesprächsverlaufs (`services/chat_compaction.py`), Streaming und Kontextgrenze für die
  Responses API (`services/agent_providers_hosted.py`), Fähigkeitsprüfung je KI-Profil als gemeinsamer Vertrag von
  Profil und Chat (`services/profile_capabilities.py`), getrennter Reasoning-Kanal und seitenweises Laden langer
  Chats. Einrichtung und Grenzen: `docs/DEPLOYMENT.md`, Abschnitt 6.6.

- **Expliziter Auftrag 26.11.2026 (Corporate Branding):** Admins pflegen im Konfigurationsdialog (Tab „Corporate“)
  Kundenbranding an festen Plätzen: Name, Logo hell/dunkel (nur PNG), eine Akzentfarbe mit automatischer
  Kontrastanpassung, Hinweis und Links (Impressum, Datenschutz, Support) auf der Anmeldeseite. Codena-Zeichen,
  Markenverlauf, Schrift und Layout bleiben fest (`services/branding.py`, `frontend/lib/branding*.ts`). Nachtrag 16.12.2026:
  Das Codena-Zeichen im Menü und auf der Anmeldeseite zeigt den Markenverlauf (leicht animiert) und ist per Branding mit
  Anfangs- und Endfarbe änderbar; die Anmeldeseite ist im Dark Mode nachtblau statt petrolgrün.

- **Expliziter Auftrag 03.12.2026 (DRV-Abgleich):** Alle Lücken aus dem Evaluationsabgleich gegen den DRV-BB-WDS-PoC
  schließen und offene Punkte adressieren (offene Abnahmeschritte in `docs/TODO.md`). Topics sind hierarchisch und zugleich
  Klassifizierung (Dokumenttyp statt Titelpräfix), Chat-Filter und Paket für Anfragen und gespeicherte Abfragen
  (`services/topic_scope.py`); die Webansicht springt zur zitierten Stelle (`services/web_documents/locate.py`).

- **Expliziter Auftrag 05.12.2026 (Testlizenz):** Zeitlich begrenzte Testinstallationen beim Kunden, die sich nach
  Ablauf selbst sperren (Stufe 1+2): Ed25519-signierte Lizenzdatei mit Enddatum und Nachfrist, Sperre in Backend,
  MCP und Parser-Worker, Schutz gegen zurückgestellte Systemuhr, Upload im Konfigurationsdialog und auf der
  Sperrseite. Pflicht nur in Images mit `CODENA_LICENSE_REQUIRED=1`. Kompilierte Images (Stufe 3) sind nicht
  Teil des Auftrags (`docs/DEPLOYMENT.md`, Abschnitt 19).

- **Expliziter Auftrag 09.12.2026 (Assembler):** Assembler als eigene Sprachfamilie neben COBOL und Java, Dialekte als
  Daten (E-22, `docs/PARSER.md`, Abschnitt 4). Zuerst die Sprachschnittstelle schärfen (aufrufbare Einheiten und
  Namensziele im `LanguageProfile`), dann IBM HLASM Stufe 1+2 (Bestand, Verknüpfung, Kontrollfluss). Weitere Dialekte
  und Datenzugriffe (Stufe 3) folgen. Nachtrag 17.12.: Grundfall Stufe 3 beauftragt und gebaut (Datenzugriffe über
  `USING`/DSECT an CardDemo, `parser/assembler/access.py`), gemessen an MVS 3.8j DADSM mit IBM-Logikhandbuch als
  Wissensquelle (lokal, `docs/PARSER.md` 4.5).

- **Expliziter Auftrag 11.12.2026 (Datenbank und Scheduler):** DB2-Schema aus DDL, `db2look` und DCLGEN mit
  Spaltenzugriffen aus eingebettetem SQL und JPA-Abbildung (O-043); Job-Scheduler-Exporte (Control-M, IBM Workload
  Scheduler, Automic, dazu CA-7) mit Zeitplan, Abhängigkeiten und JCL-Bezug, im Beweispaket und in der Ablauf-View.
  Namen werden beim Lesen zugeordnet, kein neuer Dienst (E-23, `docs/PARSER.md`, Abschnitte 5 und 6).

- **Expliziter Auftrag 12.12.2026 (Teams-Bot):** Aus dem kapa.ai-Vergleich (Horizont 1) der Teams-Bot (O-049), Stufe 1:
  nur persönlicher Chat mit den Rechten des per E-Mail zugeordneten Nutzers, Opt-in je Installation, Codeblöcke nur mit
  eigener Freigabe (E-24). Plattformneutraler Kern mit Adapter je Werkzeug (`services/chat_bot/`), Route im Backend,
  kein neuer Dienst. Einrichtung: `docs/DEPLOYMENT.md`, Abschnitt 21.

- **Expliziter Auftrag 14.12.2026 (Asana):** Asana als Wissensquelle analog zu Jira: Tasks ausgewählter Projekte mit
  Unteraufgaben, Kommentaren und Feldern, Chat-Filter und Webansicht; nur lesend, je Installation einzuschalten
  (E-25, `parser/connectors/asana.py`, `docs/DEPLOYMENT.md`, Abschnitt 10).

- **Expliziter Auftrag 14.12.2026 (Git aus Kopie):** Git-Quelle aus einem auf den Server kopierten Repository
  (Mirror, Klon oder Bundle unter `/watched`), für Server ohne Zugang zum Git-Server (E-26,
  `codena_models/local_git.py`, `docs/DEPLOYMENT.md`, Abschnitt 18.4).

- **Expliziter Auftrag 16.12.2026 (OpenProject):** OpenProject als Wissensquelle über die REST-API v3, allgemein für
  jede Instanz: Arbeitspakete ausgewählter Projekte mit Kommentaren, Hierarchie, Relationen und eigenen Feldern,
  Chat-Filter und Webansicht; nur lesend, je Installation einzuschalten (E-27, `parser/connectors/openproject.py`,
  `docs/DEPLOYMENT.md`, Abschnitt 10). Kundenspezifische Plugins oder Forks sind nicht Teil davon.

- **Expliziter Auftrag 16.12.2026 (BS2000 vorab):** Für einen BS2000-Betrieb, der Wissen über seinen Bestand
  zurückgewinnen will, vorab bauen, was ohne Kundenbestand geht: openUTM-KDCS-Aufrufe im COBOL-Parser, KDCDEF-Generierung
  (TAC → Programm), SDF-/ISP-Prozeduren als Job-Steuerung (E-28, `docs/PARSER.md`, Abschnitt 7). Prüfung am echten
  Bestand bleibt offen (O-414). Nachtrag 16.12.: BS2000-Assembler (ASSEMBH) als Dialekt `bs2000` mit openUTM
  (`ZCALL KDCS`), `BIND` und Strukturierter Programmierung (`docs/PARSER.md`, Abschnitt 7.5).

- **Expliziter Auftrag 16.12.2026 (Auswertung):** Aus der Analyse von kapa.ai Etappe 1 des Konzepts „Codena gegen kapa.ai“:
  Signale je Antwort, Dashboard für Betreiber und Lücken-Arbeitsliste, zusammengefasst und ohne Personenbezug, erst nach
  Opt-in, Recht „Auswertung“ für Nicht-Admins (E-30, `codena_models/answer_analytics.py`). Etappen 2–4 in `docs/TODO.md`
  (O-416 bis O-420); Nachtrag 16.12.: Lücke schließen per Nachprüfung (O-417 Teil 1) und Themen der Fragen (O-415) gebaut.

- **Branch:** `develop`. `main` bleibt stabilen Releases vorbehalten.
- **Lange Läufe** (Klonen, Parsen, Einbetten) gehören in Celery-Tasks im
  `parser`-Service, nie in einen Request-Handler.
- **Vor dem Stagen:** `scripts/test-suite.sh` (Typprüfung, Backend, Parser, Frontend gegen Wegwerf-DBs;
  Teile einzeln wählbar, E2E mit `e2e`, siehe `docs/TESTS.md`).
- **Parser-Änderungen:** Golden-File-Tests unter `parser/tests/cobol_corpus/`
  laufen lassen — Regressionen dort sind blockierend (F-033).

## Coding-Regeln

1. `app/page.tsx` bleibt schlank — Unterkomponenten nach `frontend/components/`.
2. UI-lokaler State bleibt in der Komponente, nicht auf Seitenebene.
3. Backend bleibt zustandslos: API-Keys kommen im Request-Payload, nicht in
   globalem Serverstate.
4. Keine schweren SDKs — `httpx` (Python) / `axios` (TS) direkt.
5. Kommentare nur für nicht-offensichtliche Invarianten und Workarounds, nicht
   für das, was der Code ohnehin sagt.
6. `User.password_hash` darf in keinem Serializer, Log oder Diagnose-Bundle
   auftauchen (F-005).

## Auftrag 02.11.2026 — interne Pilot-Auslieferung

Explizit beauftragt: Offline-/Remote-Deployment reparieren, selbst gehostetes GitLab konfigurierbar machen und GitLab Issues einschließlich Kommentaren importieren. GitLabIssues ist eine eigene Wissensquelle; vertrauliche Issues und interne/vertrauliche Kommentare werden ausgeschlossen. Keine Maven-Plugins ausführen. Standard-Stack ohne lokalen LLM; Profile werden bei expliziten Endpunkten oder Legacy-Ollama angelegt.

## Auftrag 07.11.2026 — Java-/Maven-Entwicklungsablauf

Explizit beauftragt sind Erkenntnisse in Änderungspaketen, versionierte
Überarbeitung und erneute Freigabe, Zuordnung von Git-Diff-Zeilen zu Routinen und
Maven-/CI-Belege im Änderungspaket. Dieser Auftrag erlaubt die Erweiterung der
vorhandenen Ansichten und API. Build-Belege kommen aus dem Kunden-Build und werden
an dessen indizierten Commit gebunden. Maven-Plugins werden beim Import weiterhin
nicht ausgeführt. Fachlicher Umfang und Grenzen stehen in `docs/ERKENNTNISSE.md`.

## Auftrag 07.11.2026 — Versionsgebundene Erkenntnisse

Explizit beauftragt sind die Bindung von Erkenntnissen an Quellenversionen und
eine Ansicht zum Prüfen eines neuen Commits gegen diese Erkenntnisse.
Die bestehende Erkenntnisansicht und ihre APIs dürfen dafür erweitert werden.
Historische Freigaben bleiben ohne belegbare Versionsbindung ungebunden.
Eine Commit-Prüfung erzeugt einen Vergleich; die fachliche Freigabe erfolgt
ausdrücklich am vollständig indizierten Zielstand. Stand und Grenzen stehen in
`docs/ERKENNTNISSE.md`.

## Auftrag 07.11.2026 — automatische Maven-/CI-Anbindung

Explizit beauftragt sind die automatische Übernahme von Maven- und Testergebnissen
aus der CI, ihre dauerhafte Commit-Zuordnung und die automatische Anzeige im
Änderungspaket. Die Pipeline führt Maven aus und veröffentlicht über einen
quellengebundenen CI-Zugang. Der Import startet weiterhin keine Maven-Plugins.
CI-Runner und Helfer gehören zum Offline-Bundle. Einrichtung und Datenvertrag
stehen in `docs/DEPLOYMENT.md`, Abschnitt 17.

## Auftrag 08.11.2026 — Erkenntnisse und CI in Web, Chat und MCP

Explizit beauftragt ist die durchgängige Verfügbarkeit vorhandener Erkenntnisse
und CI-Ergebnisse. Gemeinsame Auswahl-/Projektionsdienste versorgen Chat,
MCP-Beweispaket, Wissenssuche und Änderungspaket. Der lesende MCP-Zugang zum
Änderungspaket ist Teil dieses Auftrags. Freigabe-, Versions- und Quellenrechte
bleiben wirksam; die Änderung erlaubt weder automatische fachliche Freigaben
noch Maven-Ausführung im Import. Details: `docs/ERKENNTNISSE.md`.

## Auftrag 08.11.2026 — Erkenntnisse im Team pflegen

Explizit beauftragt sind Zuständigkeiten und Prüfer, gezielte Hinweise innerhalb
von Codena, priorisierte Aufgaben, Belegbearbeitung, serverseitige Suche und
Paginierung sowie bessere Relevanzauswahl. Eine ausdrückliche Sammelfreigabe
darf die bestehenden Versions-, Revisions- und Vier-Augen-Prüfungen nicht umgehen.
Embeddings werden auf dem vorhandenen Parser-Worker gepflegt; zusätzliche
Dienste und externe Benachrichtigungskanäle gehören nicht zu diesem Auftrag.
Details: `docs/ERKENNTNISSE.md`, Abschnitt 6.
