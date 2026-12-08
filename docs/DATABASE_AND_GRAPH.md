# Datenbank & Graph-Bildung

Zwei Fragen in einem Dokument, weil sie zusammenhängen: was in PostgreSQL
liegt (`packages/codena-models/codena_models/database.py`, ein gemeinsames Paket für Backend und
Parser, siehe CLAUDE.md), und wie aus diesen Zeilen zur Laufzeit **drei
verschiedene** Graphen entstehen, die unterschiedlichen Zwecken dienen.

## Tabellenübersicht

Nicht jede Tabelle ist graph-relevant. Diese hier schon:

```mermaid
erDiagram
    TEAM ||--o{ PROJECT : "besitzt"
    TEAM ||--o{ KNOWLEDGE_SOURCE : "besitzt"
    PROJECT ||--o{ KNOWLEDGE_SOURCE : "enthaelt (optional)"
    KNOWLEDGE_SOURCE ||--o{ SOURCE_SCAN_FILE : "Datei-Journal"
    KNOWLEDGE_SOURCE ||--o{ DOCUMENT_CHUNK : "erzeugt (jeder Connectortyp, Git eingeschlossen)"
    PROJECT ||--o{ DOCUMENT_CHUNK : "project_id zusaetzlich fuer projektweite Abfragen"
    KNOWLEDGE_SOURCE ||--o{ CODE_ENTITY : "COBOL-Struktur (source_id Pflichtfeld)"
    PROJECT ||--o{ CODE_ENTITY : "project_id optional, fuer projektweite Abfragen"
    CODE_ENTITY ||--o{ CODE_ENTITY : "parent_id (Hierarchie)"
    CODE_ENTITY ||--o{ CODE_EDGE : "src_entity_id"
    CODE_ENTITY ||--o{ CODE_EDGE : "dst_entity_id (optional)"
    CODE_ENTITY ||--o{ ENTITY_DOC_LINK : "entity_id"
    DOCUMENT_CHUNK ||--o{ ENTITY_DOC_LINK : "chunk_id (optional, SET NULL)"
    CODE_ENTITY ||--o{ KNOWLEDGE_LINK : "source_a/b_entity_id (optional)"
    DOCUMENT_CHUNK ||--o{ KNOWLEDGE_LINK : "source_a/b_chunk_id (optional)"

    TEAM {
        int id PK
        string name
    }
    PROJECT {
        int id PK
        int team_id FK
        bool expose_code_analysis_globally "Default false"
    }
    KNOWLEDGE_SOURCE {
        int id PK
        int project_id FK "nullable"
        int team_id FK
        string type "Git | Confluence | Jira | WebDAV | FolderWatch | Local"
        string sync_status "pending|syncing|completed|error|cancelled"
        json sync_cursor "Wiederaufsetzpunkt, NF-004"
    }
    SOURCE_SCAN_FILE {
        int id PK
        int source_id FK
        string file_path
        string content_hash "Resume-/Delta-Schluessel"
        string parse_status "ok|fallback_text|error"
    }
    DOCUMENT_CHUNK {
        int id PK
        int project_id FK "nullable"
        int source_id FK "nullable"
        string file_path
        vector embedding "1024-dim bge-m3, HNSW-Index"
        json metadata_json "title, url, source_type, ..."
    }
    CODE_ENTITY {
        int id PK
        int project_id FK "nullable"
        int source_id FK "nullable"
        int parent_id FK "self, nullable"
        string type "program|copybook|section|paragraph|data_item|..."
        string qualified_name "z.B. XAAOA.MAIN-SECTION.INIT-PARA"
    }
    CODE_EDGE {
        int id PK
        int src_entity_id FK
        int dst_entity_id FK "nullable bis aufgeloest"
        string dst_name "immer gesetzt, auch unresolved"
        string type "CALL|PERFORM|GOTO|COPY|USES|DEFINES|READS|WRITES"
        string resolution "resolved|unresolved|dynamic"
        int scope_entity_id FK "nullable, fuer programmlokale Kanten"
    }
    ENTITY_DOC_LINK {
        int id PK
        int entity_id FK
        int chunk_id FK "nullable"
        string status "pending|approved|rejected"
        string link_type "semantic|manual"
    }
    KNOWLEDGE_LINK {
        int id PK
        string source_a_type "entity|document"
        int source_a_entity_id FK "nullable"
        int source_a_chunk_id FK "nullable"
        string source_b_type "entity|document"
        int source_b_entity_id FK "nullable"
        int source_b_chunk_id FK "nullable"
        string status "pending|approved|rejected"
        string link_type "semantic|keyword|chat|manual"
    }
```

**Warum `CodeEdge.dst_entity_id` nullable ist:** beim inkrementellen Sync wird
Programm A vor Programm B geparst — ein `CALL 'B'` aus A entsteht zunächst
mit gesetztem `dst_name = "B"`, aber `dst_entity_id = NULL` (Ziel existiert
noch nicht). `dst_name` bleibt deshalb *immer* gesetzt, auch nach Auflösung —
das macht die Monorepo-Ingestion wiederaufsetzbar, ohne bereits geparste
Dateien erneut anzufassen (NF-004).

**`DocumentChunk.project_id`/`.source_id` sind laut Schema beide nullable**
(historisch für einen Fall gedacht, in dem Git-Chunks nur `project_id` ohne
zugehörige `KnowledgeSource` trugen — dieser Pfad existiert nicht mehr, siehe
`chunk_reindex.py`s inzwischen veralteten Kommentar zu einem entfernten
`tasks/repository.py`). **In der aktuellen Codebasis setzen alle drei
Erzeuger** (`connectors/base.py`, `connectors/git.py`, `tasks/document.py`)
**beide Felder immer** — gegen die laufende DB verifiziert (jeder
`document_chunks`-Datensatz einer Git-Quelle trägt ihren `source_id`).

**Warum `EntityDocLink.chunk_id` `ON DELETE SET NULL` statt `CASCADE` ist:**
ein re-indexierter Dokument-Chunk (Confluence-Seite geändert, Git-Datei neu
geparst) bekommt eine neue `DocumentChunk`-Zeile. `chunk_reindex.py` versucht
per Content-Fingerprint, einen bereits **approved** Link auf die neue
Chunk-Zeile umzuhängen, statt ihn zu verwaisen — nur wenn die Passage
inhaltlich unverändert blieb (`parser/chunk_reindex.py`, siehe auch
`docs/CONFLUENCE_SYNC_PIPELINE.md`).

### Restliche Tabellen (nicht graph-bildend)

| Tabelle | Zweck |
|---|---|
| `users`, `team_memberships`, `project_memberships`, `project_access_requests` | Zugriffsmodell: Team- und Projekt-Mitgliedschaft steuern, was ein Nutzer überhaupt sieht (siehe Abschnitt „Sichtbarkeit" unten) |
| `chat_sessions`, `chat_messages` | Chat-Verlauf inkl. Workspace-Snapshot (`snapshot_json`) für „Sitzung wiederherstellen" |
| `mcp_tool_audit_logs` | Datenminimales Audit-Log für Tool-Aufrufe (Confluence/Jira-MCP), bewusst ohne Tool-Ergebnisse |
| `link_builder_runs`, `diagnostics_runs` | Sichtbare Job-Historie für Celery-Hintergrundläufe (Link-Berechnung, Diagnose-Bundle) — verhindert, dass ein Absturz nur im Log verschwindet |
| `job_center_dismissals` | Admin hat eine abgeschlossene Job-Zeile im Job Center weggeklickt, ohne den fachlichen Datensatz zu löschen |
| `topics`, `topic_nodes` | Freies Kuratieren: Nutzer bündeln beliebige Knoten (Entity/Dokument/Projekt/Repo) unter einem Thema — unabhängig von den automatisch berechneten Links |

## Sichtbarkeit — wer sieht was

Bevor irgendetwas zu einem Graph wird, filtert `backend/core/projects.py`
grob in zwei Stufen:

1. **Team-/Projektmitgliedschaft** entscheidet grundsätzlich, welche Projekte
   und Wissensquellen ein Nutzer überhaupt sehen darf.
2. **`Project.expose_code_analysis_globally`** (Default `false`) entscheidet
   zusätzlich, ob `CodeEntity`/`CodeEdge` eines Projekts auch **außerhalb**
   seines eigenen Projekt-Kontexts sichtbar sind (Allgemein-Suche,
   Allgemein-Graph-View, ein anderes Projekt). Innerhalb des eigenen
   Projekt-Kontexts (Code-Editor, projektgebundene Panels) ist das ohne
   Belang. Reine Dokument-Quellen (Confluence/Jira/Upload) sind davon
   bewusst nicht betroffen — die bleiben absichtlich projektübergreifend
   durchsuchbar; nur Code-Analyse-Objekte sind Default-Deny.

## Wie Kanten überhaupt entstehen

Drei komplett unabhängige Hintergrundmechanismen füllen die drei
Kanten-Tabellen — keiner davon läuft synchron zu einer Nutzeranfrage:

```mermaid
flowchart TD
    Parse["COBOL-Parser (parser/cobol/)<br/>waehrend GitConnector.sync()"]
    Parse -->|"PERFORM/GOTO/USES<br/>(scope_entity_id gesetzt)"| LocalEdge["CodeEdge<br/>sofort resolution=resolved<br/>NIE global ueber dst_name aufloesbar<br/>(Paragraph-/Feldnamen wiederholen sich<br/>ueber hunderte Programme)"]
    Parse -->|"CALL/COPY<br/>(global, scope_entity_id NULL)"| GlobalRaw["CodeEdge<br/>resolution=unresolved<br/>dst_entity_id NULL, dst_name gesetzt"]
    GlobalRaw --> Pass2["resolve_global_edges()<br/>Pass 2, am Ende JEDES Syncs<br/>Name-Match gegen alle Entities der Quelle"]
    Pass2 -->|genau 1 Treffer| GlobalResolved["CodeEdge<br/>resolution=resolved"]
    Pass2 -->|0 oder mehrdeutig| GlobalRaw

    LinkBuilder["compute_entity_links (Celery)<br/>Pass 1 Embedding-Cosine + Pass 2 Keyword<br/>-> gemergt -> Pass 3 LLM-Review"]
    LinkBuilder --> EDL["EntityDocLink<br/>status=pending"]
    EDL -->|manuelle Pruefung im Link Manager| EDLApproved["status=approved"]

    CrossLink["compute_knowledge_links (Celery)<br/>HNSW-Nearest-Neighbor im Projekt<br/>und den ausgewaehlten Quellen<br/>quellenuebergreifend + LLM-Review"]
    CrossLink --> KLAuto["KnowledgeLink (auto)<br/>status=pending"]
    KLAuto -->|manuelle Pruefung| KLApproved["status=approved"]
    ManualUI["Link Manager UI<br/>manuell verknuepftes Paar"] --> KLManual["KnowledgeLink (manual)<br/>status=approved sofort"]
```

- **`CodeEdge`** entsteht ausschließlich beim Parsen (`procedure.py`/
  `copybook.py`/`xref.py`) und wird **nie** durch einen Retrieval- oder
  Anzeige-Pfad neu geschrieben. Lokale Kantenarten sind beim Parsen bereits
  vollständig aufgelöst; globale (`CALL`/`COPY`) hängen am Namens-Match aus
  Pass 2 — bei Mehrdeutigkeit (zwei gleich benannte Programme) bleibt die
  Kante bewusst `unresolved`, statt falsch verdrahtet zu werden (E-1/E-2).
- **`EntityDocLink`** verbindet eine `CodeEntity` mit einem `DocumentChunk`
  (Code ↔ Doku). Kein Auto-Approve — nur `status=approved` wird vom Chat-
  Agenten, den Monaco-Tooltips und dem Wissensgraphen genutzt.
- **`KnowledgeLink`** ist die generische Variante (`entity|document` auf
  beiden Seiten) — automatisch für Dokument↔Dokument über Quellgrenzen
  hinweg berechnet, oder manuell für ein beliebiges Knotenpaar aus der
  Graph-UI angelegt (dort sofort `approved`, ohne Review-Schritt).

`KnowledgeLink.direction` verwendet `directed` (`source_a → source_b`),
`undirected` (keine Flussrichtung) oder `bidirectional` (Fluss in beide
Richtungen). Neue manuelle Links beginnen standardmäßig ungerichtet; die
Graph- und Link-Manager-Dialoge können die Richtung beim Erstellen setzen.

## Projektbezug im Link-Manager

Listen, Statuszähler, Analysehistorie und Themen gehören zum ausgewählten Projekt.
Ohne Projektauswahl lädt der Link-Manager keine Verknüpfungen. Beim Projektwechsel
werden Listen, Picker, Auswahl und Laufmeldungen neu initialisiert; verspätete
Antworten des vorherigen Projekts werden verworfen.

Neue `KnowledgeLink`- und `Topic`-Einträge speichern `project_id`. Manuelle Links
übernehmen das Projekt des Managers und die Chunk-IDs der ausgewählten Dokumente;
der Cross-Source-Worker speichert das Projekt des beauftragten Laufs. Listen,
Zähler und Link-Aktionen verwenden denselben serverseitigen Projektfilter.
Themen lassen nur Knoten ihres eigenen Projekts zu.

Migration `0037_link_manager_projects` ordnet Altverknüpfungen nur zu, wenn beide
Seiten dasselbe Projekt belegen. Alte Themen werden nur bei eindeutigem Projekt
aller angehängten Knoten zugeordnet. Unbekannte oder projektübergreifende Altbestände
bleiben erhalten, erscheinen aber nicht im Link-Manager eines beliebigen Projekts.
Globale API-Abfragen ohne Projektparameter bleiben für bestehende Verbraucher
verfügbar und unterliegen weiterhin deren Zugriffsprüfung.

## Wie daraus ein Graph wird — drei unabhängige Verbraucher

Dieselben Tabellen speisen drei völlig verschiedene Ansichten/Zwecke, die
unterschiedliche Node-/Edge-Mengen ziehen und unterschiedlich kappen:

| | Wissensgraph (`GET /graph`, `/graph/neighborhood`) | Process-/Call-Graph (`GET /callgraph/focus`) | RAG-Graph-Erweiterung (`graph_retrieval.expand_chunks_with_graph`) |
|---|---|---|---|
| **Zweck** | Visualisierung: systemübergreifende Beziehungen zwischen Code-Dateien und quellenspezifischen Wissensressourcen | Visualisierung: Code-Struktur, Aufrufe und Prozesspfade mit technischen Kantentypen | Kein sichtbarer Graph — reichert den Chat-Kontext eines Vektor-Treffers an |
| **Knoten** | Code-Dateien plus bestätigte `EntityDocLink`-/`KnowledgeLink`-Endpunkte. Dokumentressourcen werden pro Quelle als Seite, Issue oder Datei identifiziert; Chunks bleiben Belege auf Kanten. | `CodeEntity` (BFS über 0–5 `hops` ab einer Wurzel-Entity) | `CodeEntity`, ermittelt über Datei+Zeilen-Überlappung mit dem Vektor-Treffer |
| **Kanten** | `CodeEdge`s werden pro Quelldateipaar gerichtet zusammengefasst; `EntityDocLink`s laufen von der dokumentierenden Ressource zur Code-Datei und tragen Code- sowie Dokumentfundstelle; `KnowledgeLink`s behalten ihre gespeicherte Richtung. Standardmäßig nur `status=approved`. | `CodeEdge` mit exaktem Typ und Richtung + **synthetische** `CONTAINS`-Kante aus `CodeEntity.parent_id` (nur Vorfahren nachgezogen, nie Kinder — sonst würde ein Paragraph-Fokus den Knotendeckel mit Datenfeldern sprengen) | Aufgelöste `CodeEdge`s mit `type ∈ {COPY, CALL, CALLS, INSTANTIATES, EXTENDS, IMPLEMENTS, USES_TYPE, READS, WRITES}` ab den getroffenen Entities |
| **Deckel** | Die Übersicht liefert höchstens `KNOWLEDGE_GRAPH_OVERVIEW_MAX_NODES` Knoten (Default 10.000) und liest ab 1.000 Dateikanten nur das vorberechnete Grundgerüst aus `code_file_edges` (siehe unten). `/graph/focus` liefert höchstens 500 direkte Codekanten plus Wissenslinks. Der explizite Inventarmodus `include_isolated=true` darf isolierte Knoten ergänzen. | 500 Knoten hart (`MAX_NODES`), BFS bricht ab, sobald erreicht | Zeichenbudget (`token_budget * 4`, Default 1800 Token) statt Knotenzahl — Nachbar-Chunks werden aufgenommen, bis das Budget aufgebraucht ist |
| **Sichtbarkeit** | Team/Projekt + `expose_code_analysis_globally`-Gate pro Knoten/Kante | `_assert_entity_visible` auf die Wurzel-Entity (Nachbarn werden nicht einzeln nachgeprüft — bewusst, da BFS sonst pro Hop einen weiteren DB-Join bräuchte) | Kein eigener Sichtbarkeits-Check — läuft serverseitig innerhalb einer bereits autorisierten Chat-Anfrage |
| **Export** | CSV, GraphML, Cypher (Neo4j) — `/graph/export`, `/graph/export/neo4j` | JSON, CSV, GraphML — `/callgraph/export` | Kein Export (interner Zwischenschritt) |

Die RAG-Graph-Erweiterung ist der am wenigsten offensichtliche der drei: sie
zeigt dem Nutzer nichts direkt an, sondern sorgt dafür, dass eine Chat-Antwort
über einen Vektor-Treffer hinaus auch die **Definition** strukturell relevanter
Nachbarn mit in den LLM-Kontext bekommt. Dazu gehören bei COBOL `COPY`-Ziele und
`CALL`-Aufrufer/-Aufgerufene sowie bei Java u. a. `CALLS`, `INSTANTIATES`,
`EXTENDS`, `IMPLEMENTS` und `USES_TYPE` — reine Vektorähnlichkeit würde solche
Beziehungen sonst verpassen, wenn der Nachbartext nicht zufällig semantisch
nah am Suchtext liegt.

Quelle: `packages/codena-models/codena_models/database.py`, `backend/api/graph.py`,
`backend/api/callgraph.py`, `backend/services/graph_retrieval.py`,
`backend/core/projects.py`, `parser/tasks/edge_resolver.py`,
`parser/tasks/link_builder.py`, `parser/tasks/cross_link_builder.py`,
`parser/chunk_reindex.py`.

## Ansichten, Richtungen und Grenzen

**Wer zeigt was.** Die Ablauf-View beantwortet „was läuft in welcher Reihenfolge, unter welcher Bedingung“, die
Abhängigkeiten-View „was hängt am Startpunkt, Ebene für Ebene“ (auch für Betroffenengraphen aus dem Chat); beide
zeigen Code-Entities. Der Wissensgraph zeigt **keine** Code-Entities, sondern Code-Dateien und Wissensressourcen
(Seite, Issue, Dokument; Chunks sind Belege an Kanten). Kanten innerhalb einer Datei und unaufgelöste Ziele bleiben
in Ablauf- und Abhängigkeiten-View, wo der Codepfad sichtbar ist.

**Richtung.** Jede Kante ist `directed` (Pfeil am Ziel), `undirected` oder `bidirectional`. Dateiabhängigkeiten
sind gerichtet, ein `EntityDocLink` läuft von der Dokumentationsressource zur Code-Datei, `KnowledgeLink`s speichern
ihre Richtung (manuelle starten ungerichtet). Upstream/Downstream beim Laden einer Fokusnachbarschaft begrenzt die
Traversierung; der Richtungsfilter der Toolbar blendet nur bereits geladene Kanten aus.

**Kein Inventarmodus in der Oberfläche.** Isolierte Entities und Dokumente lädt nur der API-Parameter
`include_isolated=true` (Exporte, Auswertungen); die interaktive Ansicht bietet ihn bewusst nicht an. Eine
Vollübersicht mit tausenden Einzelknoten ist kein brauchbarer Einstieg, auch wenn sie schnell übertragen wird; der
Einstieg sind Gruppen, Suche, Fokus und schrittweises Nachladen.

**Übersicht im Wissensgraphen** (Performance-Auftrag 27.–29.10.2026):

- Grenzen `KNOWLEDGE_GRAPH_OVERVIEW_MAX_NODES=10000` und `KNOWLEDGE_GRAPH_OVERVIEW_MAX_CODE_EDGES=100000`;
  Request-Parameter dürfen die Knotengrenze nur verkleinern.
- **Grundgerüst:** Ab 1.000 Dateikanten je Datei die 3 gewichtigsten Kanten (je Beziehungsart mindestens 3).
  Innerhalb derselben Rolle gehen Kontrollfluss-Kanten vor Einbindungen, dann Kanten zu schwach verbundenen
  Nachbarn, zuletzt die Zahl – sonst verdrängen Copybook-Hubs die Aufrufe. Der Parser berechnet es am Sync-Ende je
  Projekt vor (`codena_models/code_file_edges.py`, Tabelle `code_file_edges`); nicht geladene Kanten sind über
  `degree` als „+N“ nachladbar. Offen: Neuberechnung nur der betroffenen Dateien statt des ganzen Projekts.
- **Gruppen:** Louvain auf dem vollständigen Dateigraphen, Topics gehen vor, Gruppen über 150 Dateien werden
  unterteilt, über 1 Mio. Dateikanten Gruppierung nach Verzeichnissen.
- **Darstellung:** Canvas (kein WebGL), Kräfte im Web Worker, keine DOM-Abfragen beim Zeichnen, Knoten außerhalb
  des Ausschnitts werden nicht gezeichnet. Messung mit `frontend/scripts/benchmark-knowledge-graph.cjs`.

| Messung | Ergebnis |
|---|---|
| Synthetisch 20.000 Knoten / 40.000 Kanten, Auswahl bzw. Zoom | 4,6 → 60 FPS bzw. 4,4 → 59 FPS |
| Apache Syncope frei angeordnet (2.493 Knoten), Zoom | ca. 26 FPS |
| Übersicht Syncope (325.594 Beziehungen) | 2,9 s → 1,8 s; mit eingeklappten Gruppen 0,05 s |
| Synthetisch 10 Mio. Beziehungen: Vorberechnung / Lesen | 142 s je Sync / 2 s |
| Louvain bei 1 Mio. Dateikanten | 25,7 s, 1,06 GB |
