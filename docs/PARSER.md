# Parser

Wie Quelltext in Codena-Entitäten und -Kanten übersetzt wird: der Vertrag für neue Sprachen, der Stand des COBOL-Parsers für Mainframe-Bestände, die Java-Erweiterungen und Assembler. Den Parser-Vertrag selbst legt E-15 in `docs/ENTSCHEIDUNGEN.md` fest.

1. Eine neue Sprache anbinden
2. Mainframe-COBOL: Kompatibilität und Ausbauplan
3. Java: Maven, Frameworks, SOAP und AsciiDoc
4. Assembler: Sprachfamilie mit Dialekten

## 1. Eine neue Sprache anbinden

**Zweck (O-081):** "auf andere Sprachen skalierbar, wenn nötig" ist eine
Behauptung, die überprüfbar sein muss. Diese Anleitung beschreibt die
gemeinsame Anbindung über Registry und ParseResult. COBOL (`parser/cobol/`)
und Java (`parser/java/`) sind die Referenzimplementierungen. Stand
15.09.2026, nach O-077 (Registry statt hartkodierter Weiche), O-078
(sprachneutrale Parse-Typen), O-079 (registry-deklarierter Vorlauf-Hook) und
O-080 (sprachneutrale Frontend-Entity-Decorations).

Die Anleitung bleibt bewusst klein und orientiert sich an bereits
implementierten Verträgen. Sie führt kein `parser/languages/`-Vorratspaket ein
(CLAUDE.md Prinzip 3; siehe O-077), sondern dokumentiert die konkreten Schritte
für einen weiteren Registry-Eintrag.

### 1.1 Kurzfassung

1. Dateiendungen der neuen Sprache klassifizieren.
2. Struktur-Parser schreiben, der ein `ParseResult` liefert.
3. In `STRUCTURE_PARSERS` registrieren.
4. Golden-File-Testkorpus anlegen.
5. Persistenz, Backend-API, Graph, Frontend-Entity-Decorations: **nichts
   ändern** — die sind bereits sprachneutral.
6. Optional: CI-Job `parser-golden` erweitern.

### 1.2 Geltungsbereich: nur Git-Quellen

`STRUCTURE_PARSERS` wird ausschließlich von `GitConnector._embed_document`
(`parser/connectors/git.py`) abgefragt. Die anderen Connectoren (Confluence,
Jira, WebDAV, FolderWatch, lokaler Upload) laufen immer über das generische
`CodeParser.chunk_file()` (`parser/code_parser.py`, siehe
`connectors/base.py`) — unabhängig davon, was in `STRUCTURE_PARSERS` steht.
Eine neue strukturierte Sprache wirkt sich also nur auf Dateien aus, die über
eine Git-Wissensquelle eingelesen werden. Das ist bewusst so (Quellcode kommt
praktisch immer aus Git) und keine Lücke, die diese Anleitung schließen muss
— falls doch einmal ein anderer Connector strukturiert parsen soll, braucht
es zuerst eine eigene Entscheidung, kein Nachziehen dieser Anleitung.

### 1.3 Der Vertrag: `ParseResult`

Jeder Struktur-Parser ist eine Funktion, die eine Datei **komplett
in-memory** (docs/ENTSCHEIDUNGEN.md E-6, kein DB-Zugriff) in ein
`ParseResult` (`parser/core/model.py`) übersetzt:

```python
@dataclass
class ParseResult:
    program_name: str
    path: str
    source_format: SourceFormat        # Literal["fixed", "free"]
    entities: list[Entity] = ...
    edges: list[ParsedEdge] = ...
    chunks: list[Chunk] = ...
    errors: list[str] = ...
```

- **`Entity`** (`type`, `name`, `start_line`, `end_line`, `parent_name`,
  `qualified_name`, `meta`) — `type` muss einer der Werte aus `EntityType`
  sein (`program`, `copybook`, `section`, `paragraph`, `data_item`,
  `file_fd`, `sql_table`, `sql_block`) und muss dabei mit
  `codena_models/database.py::CodeEntity.type` übereinstimmen. Eine echte
  zweite Sprache braucht fast immer neue Werte hier (z. B. `class`/`method`
  für Java) — dafür `EntityType` erweitern **und** denselben String in
  `CodeEntity.type`s Dokumentationskommentar nachtragen (das Modell ist ein
  gemeinsames Paket für Backend und Parser, `packages/codena-models`).
  `qualified_name` wird schon beim Parsen gebaut (z. B.
  `"MAIN.SECTION.PARA"`), nicht erst beim Persistieren.
- **`ParsedEdge`** (`type`, `src_name`, `dst_name`, `resolution`,
  `src_start_line`, `src_end_line`, `scope`, `meta`) — `type` aus `EdgeType`
  (`CALL`, `PERFORM`, `GOTO`, `COPY`, `DEFINES`, `USES`, `READS`, `WRITES`).
  `scope` ist der Programmname für lokal auflösbare Kanten (PERFORM/GOTO/
  USES/DEFINES) und `None` für global aufzulösende (CALL/COPY,
  docs/ENTSCHEIDUNGEN.md E-1) — eine neue Kantenart in dieselbe Kategorie
  einsortieren, keine dritte Auflösungsart erfinden. **Wichtiger Fallstrick:**
  `structure_persist.py::persist_parse_result` erzwingt für jede globale Kante
  `resolution="unresolved"` (außer `"dynamic"`), egal was der Parser meldet
  — DB-seitig gilt "resolved" erst, wenn Pass 2
  (`parser/tasks/edge_resolver.py`) tatsächlich eine Ziel-Entity gefunden
  hat. Der Parser selbst darf/soll trotzdem schon zur Parse-Zeit eine
  Namensauflösung markieren (reine Konvention, keine DB-Aussage).
- **`Chunk`** (`content`, `start_line`, `end_line`, `meta`) — landet 1:1 in
  `DocumentChunk.metadata_json`. Chunk-Grenzen sollten an sinnvollen
  Struktureinheiten liegen (bei COBOL: Paragraphen,
  `cobol/chunking.py::chunk()`), nicht willkürlich — das ist, was Struktur-
  Parsing gegenüber dem generischen zeichenzahl-basierten
  `CodeParser.chunk_file()` überhaupt gewinnt.
- **`errors`**: nicht leer heißt nicht zwangsläufig "nichts geparst" — bei
  COBOL liefert z. B. eine fehlende DATA DIVISION trotzdem Programm-/
  Paragraph-Entities. `GitConnector` liest daraus nur `parse_status`
  (`"ok"` vs. `"fallback_text"`) für `SourceScanFile`/den Users-Tab.

**Zeilennummern sind heilig** (CLAUDE.md Prinzip 5): `start_line`/`end_line`
zeigen immer auf die physische Zeile der Originaldatei. Eine eingebundene
Datei (COBOLs Copybook, ein Java-`import`, ein Python-`from x import y` —
was auch immer die neue Sprache an fremdem Quelltext einbindet) wird **nie**
in den Text expandiert, sonst verschieben sich alle Zeilennummern der
einbindenden Datei und die Navigation (Klick im Graph → Zeile im Editor)
bricht. COBOL löst das, indem Copybooks als eigenständige Entities mit
eigenen Zeilennummern geparst werden (`cobol/parse.py::parse_copybook`) und
nur eine `COPY`-Kante auf sie zeigt — dasselbe Muster gilt für jede Sprache
mit einem äquivalenten Einbindungsmechanismus.

### 1.4 Schritt 1: Dateiendungen klassifizieren

`connectors/git.py::_DEFAULT_EXTENSIONS` (bzw. `CODENA_LANGUAGE_EXTENSIONS`-Env
oder `spaces["language_extensions"]` pro Wissensquelle, siehe
`_resolve_extension_config()`) ordnet Dateiendungen einem Sprachschlüssel
zu:

```python
_DEFAULT_EXTENSIONS: dict[str, set[str]] = {
    "cobol": {".cbl", ".cob", ".cobol"},
    "copybook": {".cpy", ".copy"},
    "jcl": {".jcl", ".proc", ".prc"},
    "java": set(),  # opt-in per Quelle oder Worker-Konfiguration
}
```

`classify_extension()` liefert diesen Schlüssel als `doc["extra_meta"]
["language"]`; `_embed_document()` schlägt ihn danach in `STRUCTURE_PARSERS`
nach. **Der Schlüssel muss exakt übereinstimmen** — eine neue Sprache
braucht hier einen eigenen Eintrag (z. B. `"java": {".java"}`), sonst landet
sie unter `"text"` und bekommt nie den neuen Struktur-Parser zu sehen, egal
was Schritt 3 registriert.

### 1.5 Schritt 2: Struktur-Parser schreiben

Eigenes Paket `parser/<sprache>/` analog `parser/cobol/` — reine
Parse-Logik, komplett DB-frei (E-6), kein Import aus `connectors/`,
`models/` oder `structure_persist.py`. Einstiegsfunktion mit der Signatur, die
`StructureParser` in `core/registry.py` verlangt:

```python
def parse_program(text: str, path: str, *, prepared_source: object = None) -> ParseResult: ...
```

Der generische Parameter `prepared_source` ist das Ergebnis, das
`ParserEntry.prepare_source()` (Schritt 3, O-079) für diese Sprache
geliefert hat; ohne Hook ist es `None`. Der COBOL-Adapter übersetzt diesen
Namen intern auf das historische `copybook_index`-Argument. Eine
neue Sprache ohne quellenweite Vorabanalyse ignoriert den Parameter einfach
(Default `None`); eine Sprache mit einem COBOL-COPY-analogen Bedarf (z. B.
eine quellenweite Symboltabelle für `#include`) bekommt über denselben
Mechanismus ihren eigenen Vorlauf, ohne dass `GitConnector` dafür etwas
wissen muss.

### 1.6 Schritt 3: In der Registry eintragen

`core/registry.py::STRUCTURE_PARSERS` ist die gemeinsame Anschlussstelle:

```python
@dataclass(frozen=True)
class ParserEntry:
    parse: StructureParser
    prepare_source: PrepareSourceHook | None = None   # optional, O-079
    root_entity_types: tuple[str, ...] = ()
    parser_version: str = "1"
    grammar_fingerprint: Callable[[], str] | None = None

STRUCTURE_PARSERS: dict[str, ParserEntry] = {
    "cobol": ParserEntry(parse=parse_program, prepare_source=prepare_copybook_index),
    "java": ParserEntry(
        parse=java_parse.parse_program,
        root_entity_types=("compilation_unit",),
        parser_version="java-structure-1",
        grammar_fingerprint=java_grammar_fingerprint,
    ),
}
```

Neue Einträge setzen einen stabilen `parser_version`-Wert und, falls sie eine
Grammatik nutzen, einen Fingerprint-Hook.

Dazu gehört ein Eintrag im `LanguageProfile` (`codena_models/language_profile.py`): Rollen der Entitäts- und
Kantentypen (E-15) sowie, seit Assembler (E-22), `callables` (Einheiten, die ein Programm jeder Sprache über
`CALL`, CICS `LINK`/`XCTL` oder JCL `EXEC PGM=` erreicht) und `name_targets` (Kantenarten, die diese Sprache über den
Namen dateiübergreifend auflöst, mit ihren Zieltypen, z. B. `COPY` → Member). Die Auflöser in
`tasks/edge_resolver.py` lesen nur diese Felder; eine neue Sprache braucht dort keinen eigenen Zweig. Die Git-Ingestion verwendet beide
Werte für Resume- und Reindex-Entscheidungen.

Wo ein Lauf beginnt, sagt das Profil ebenfalls (seit 17.12.2026): `entry_units` (Container, die für eine ausführbare
Einheit stehen; ohne Angabe die aufrufbaren Container), `entry_routines` (Routinen, an denen der Lauf beginnt und die
ein bloßer Name meist meint; ohne Angabe alle), `ordered` (Routinen laufen in Textfolge, Einstieg ist die erste;
sonst `main_routine`, die einzige oder Auswahl wie bei Java) und `local_data` (Parameter, lokale Variablen). Trace,
Ablauf-View und Symbolauflösung (`services/call_flow.py::resolve_entry`, `language_profile.symbol_rank`) lesen nur
diese Felder; COBOL, Java und Assembler haben dort keinen eigenen Zweig mehr.

Der Registry-Schlüssel ist derselbe String wie in Schritt 1
(`_DEFAULT_EXTENSIONS`). `GitConnector` kennt danach automatisch die neue
Sprache — `_embed_document()`/`_run_prepare_hooks()` fragen generisch über
`STRUCTURE_PARSERS.get(lang)` ab, ohne dass `connectors/git.py` je wieder
angefasst werden muss.

`cobol/registry.py` bleibt vorübergehend als Kompatibilitäts-Reexport für
bestehende Importe bestehen. Neue Parser und Konsumenten verwenden
`core/registry.py`.

### 1.7 Schritt 4: Golden-File-Testkorpus

Analog `parser/tests/cobol_corpus/` (`fixtures/*.cbl` roh,
`golden/*.json` die erwartete `ParseResult`-Serialisierung):

- `parser/tests/<sprache>_corpus/fixtures/*.<ext>` — Testquelltexte, die
  bewusst kuriose/kaputte Fälle abdecken (COBOLs Korpus hat u. a. defekte
  Dateien, Umlaute, verschachtelte COPYs — siehe die `NN_*.cbl`-Namen dort
  als Vorbild für Benennung/Abdeckung).
- `parser/tests/<sprache>_corpus/golden/*.json` — **nie von Hand editieren.**
  Ein eigenes Gegenstück zu `scripts/regenerate_cobol_golden.py` erzeugt sie
  aus dem aktuellen Parser (`dataclasses.asdict(parse_fn(text, logical_path))`,
  `logical_path` reporelativ-konstant, damit die Golden Files zwischen
  lokalem Lauf und CI portabel bleiben).
- `parser/tests/test_<sprache>_golden.py` — Gegenstück zu
  `test_cobol_golden.py`: parametrisierter Vergleich jeder Fixture gegen
  ihre Golden-Datei, plus ein Test, der sicherstellt, dass jede Fixture
  tatsächlich eine Golden-Datei hat (verhindert eine neue Fixture, die
  nie geprüft wird).

**CI:** Der Haupt-Job `parser` (`.github/workflows/ci.yml`) läuft ohnehin
als `pytest tests/ -v` und deckt die neuen Tests automatisch ab. Der
zusätzliche, DB-lose `parser-golden`-Job ist mit `-k cobol` bewusst nur auf
COBOL zugeschnitten (schneller Fast-Fail ohne Postgres/Redis-Service, siehe
Kommentar dort) — wenn der neue Parser genauso reines In-Memory-Parsing ohne
DB-Zugriff ist (sollte er laut E-6 ohnehin sein), lohnt sich, den Filter zu
erweitern (z. B. `-k "cobol or java"`), sonst bleibt die neue Sprache auf
den langsameren Haupt-Job angewiesen.

### 1.8 Schritt 5: Was NICHT geändert werden muss

Das ist der eigentliche Beleg für "skalierbar" — nicht die Behauptung,
sondern dass diese Liste tatsächlich leer bleibt:

- **`structure_persist.py::persist_parse_result`** — vollständig
  sprachneutral: nimmt ein `ParseResult` entgegen und
  schreibt es generisch nach `code_entities`/`code_edges` (UPSERT über
  `(source_id, file_path, qualified_name)`). Kein einziges COBOL-spezifisches
  Verhalten im Code selbst.
- **Backend-API/Graph/Callgraph** (`backend/api/*.py`,
  `backend/services/graph_retrieval.py`) — kein einziges Vorkommen des
  Strings `"cobol"` (geprüft per `grep -rl cobol backend/api backend/services`).
  Entities/Kanten jeder Sprache landen in denselben Tabellen und werden
  identisch angezeigt/durchsucht.
- **Frontend-Entity-Decorations** (`SplitPaneWorkspace.tsx`, Glyph-Margin,
  Hover, Klick-zu-Referenzen) — laut O-080 bereits rein datengetrieben
  (`projectEntities.filter(ent => ent.file_path === selectedFile)`, keine
  Sprachprüfung). Jede Sprache mit `CodeEntity`-Zeilen für eine Datei
  bekommt automatisch dieselben Decorations.

- **Frontend-Sprachen:** Dateiendung → Editor-Sprache und eigene Monarch-Grammatiken stehen in
  `frontend/lib/editorLanguages.ts`, die Chat-Hervorhebung in `frontend/lib/codeHighlight.ts`, die Graph-Kategorie
  in `frontend/lib/graphTaxonomy.ts`. Eine neue Sprache ergänzt dort je einen Eintrag (optional; ohne ihn erscheint
  sie als Text bzw. unter „Git / Code-Elemente“).

**Ausnahme, kein Widerspruch:** genuin sprachspezifische UI bleibt genuin
sprachspezifisch und sollte es auch bleiben. Das COBOL-Spaltenlineal
(Sequence/Indicator/Area A/Area B/Programm-ID, `SplitPaneWorkspace.tsx`s
`isCobol`-Zweig im Editor-Lineal) bildet COBOLs physisches ANSI-Fixed-
Format-Spaltenraster ab — ein Konzept ohne Äquivalent in den meisten anderen
Sprachen. Eine neue Sprache mit einem vergleichbaren eigenen Bedarf bekommt
einen eigenen, eigens benannten Fall, keine erzwungene Verallgemeinerung des
COBOL-Falls (O-080s zentraler Befund: eine Datenabfrage statt der
Sprachprüfung wäre hier falsch gewesen, nicht generischer).

## 2. Mainframe-COBOL: Kompatibilität und Ausbauplan

### 2.1 Ziel und Grenzen

Codena soll einen Kundenbestand anhand seiner tatsächlichen Compiler-, Build-,
Bibliotheks- und Betriebsumgebung analysieren können. Eine erfolgreich importierte
Datei ist noch kein Beleg für vollständige Strukturanalyse. Unterstützung wird
pro Compilerfamilie, Version, Buildprofil und geprüftem Sprachmerkmal ausgewiesen.

Die Liste ist ein priorisierter Backlog, keine Zusage, alle Mainframes oder Dialekte
bereits zu unterstützen. Native Zugriffe, proprietäre Werkzeuge und Kundenbestände
setzen verfügbare Schnittstellen, Rechte und einen konkreten Zielumfang voraus.
EBCDIC-Verarbeitung und JCL-Strukturanalyse erweitern den bisherigen v1-Umfang
(F-028/F-026); ihre Aufnahme in den Backlog ändert diese Abgrenzung noch nicht.
Die Festlegungen in E-1/E-2/E-11 gelten weiter: Originalzeilen bleiben maßgeblich,
Copybooks werden nicht in den angezeigten Programmtext expandiert, zusätzliche
Parsertechnik wird nur mit einem tatsächlich genutzten Verbraucher eingeführt.

### 2.2 Gesicherter Ist-Stand

| Befund im Repository | Bedeutung für Kundenbestände |
|---|---|
| `parser/cobol/parse.py::parse_program` hat kein Dialekt-/Buildprofil; die Pipeline kombiniert COBOL85-ANTLR-Grammatik und eigene Scanner. | Kein verifizierter Compiler-Kompatibilitätsmodus. Einzelne Erweiterungen können funktionieren, ohne dass eine Compilerfamilie insgesamt unterstützt wäre. |
| **O-123 erledigt (14.09.2026):** `source_format.py` folgt `>>SOURCE [FORMAT] [IS] FIXED|FREE|VARIABLE|EXTENDED` je Originalzeile, auch bei Einrückung, und kennt profilierte Spaltengrenzen. | Formatwechsel zerstören keine Struktur mehr; bedingte Kompilierung: O-124 (erledigt). |
| **O-124 erledigt (03.12.2026):** `conditional.py` wertet `>>DEFINE` (auch `AS PARAMETER`, `OFF`), `>>IF`/`>>ELIF`/`>>ELSE`/`>>END-IF` und `>>EVALUATE`/`>>WHEN [THRU]`/`>>WHEN OTHER` aus: Zahlen, Literale, `B'0'/B'1'`, Arithmetik, Vergleiche in Zeichen- und Wortform, `IS [NOT] DEFINED`, `DEFINED(name)`, `NOT`/`AND`/`OR`. Im festen Format erkennt `source_format.py` Direktiven ab Spalte 8 und mit `>` in Spalte 7; vorher verschluckten sie dort beide Zweige ohne Fehlermeldung. | Sicher inaktive Zweige entfallen, Zeilennummern bleiben. Was sich nicht entscheiden lässt (Wert fehlt im Buildprofil), bleibt als bedingte Kante mit Ausdruck (`meta.condition`), nie geraten. Abgleich mit Herstellercompilern steht aus. |
| Gegenprobe mit eingerücktem `>>SOURCE FORMAT FREE`: als Free erkannt, Programmstruktur vorhanden. | Explizite Formatvorgaben haben Vorrang; ohne sie bleibt die Heuristik sichtbar gekennzeichnet. |
| **O-120 erledigt (14.09.2026):** `AnalysisStatus` klassifiziert `complete`/`partial`/`text_fallback`/`skipped` anhand von `errors`, strukturierten O-119-Diagnosen und F-029-Fallbacks. `GitConnector` persistiert den Status je Datei und macht auch übersprungene Binär-, Größenlimit- und Nicht-UTF-8-Dateien sichtbar; API, Editor, Graph, Chat-Zitate und Diagnosebericht reichen ihn durch. | Unvollständige Analyse wird nicht mehr als uneingeschränkt vollständig dargestellt. Der Graph weist Status bewusst auf Datei-Ebene aus; belastbare Herkunft und Unsicherheit einzelner Entities/Kanten bleiben O-150. |
| **O-122 erledigt (14.09.2026):** `GitConnector` speichert pro Datei einen Analyse-Fingerprint aus Git-Blob, effektivem Buildprofil, Parser-/Grammatikstand und Copybook-Bibliotheksstand. Derselbe Commit wird damit nur dann erneut analysiert, wenn eine dieser Eingaben abweicht; unveränderte Chunk-Texte behalten ihren Vektor. | Profil- oder Bibliothekswechsel vermischen keine alten und neuen Strukturergebnisse mehr. Der Bibliotheksstand ist zunächst bewusst konservativ je COBOL-Datei enthalten; eine noch feinere Entity-/Kanten-Herkunft bleibt O-150. |
| **O-305 teilweise umgesetzt (22.09.2026):** ANTLR-Recovery maskiert `EXEC SQL`/`EXEC CICS`/`EXEC DLI` in DATA DIVISION und eigenständigen Copybooks jetzt mit einem gültigen Datenplatzhalter statt mit dem PROCEDURE-`CONTINUE`. Mehrzeilige `DATE-WRITTEN`-/`DATE-COMPILED`-Metadaten werden lokal verworfen, ohne DATA/PROCEDURE-Strukturen zu verlieren. Regressionen decken beide Fälle ab; reale Stichproben aus CardDemo, Z Open Editor und Bank of Z liefern wieder strukturierte Chunks statt Volltext-Fallbacks. | Drei Reindex-Läufe wurden mit dem aktuellen Worker gestartet. Z Open Editor ist abgeschlossen; CardDemo/Bank of Z müssen nach Behebung des aktiven RunPod-Embedding-Endpunkts (`/api/embed` liefert 404) erneut vollständig abgenommen werden. Nicht unterstützte JCL-/Nicht-COBOL-Dateien bleiben begründeter Text-Fallback. |
| `GitConnector` klassifiziert primär über Endungen; JCL ist ausdrücklich nur Text. O-074 überspringt Nicht-UTF-8 im regulären Import; der Copybook-Vorlauf verwendet dagegen Textlesen mit `errors="ignore"`. | Member ohne Endung sowie konvertierte oder rekordbasierte Exporte brauchen einen gemeinsamen Importvertrag. Kein stiller Zeichenverlust im Copybook-Vorlauf. |
| `copybook.py` löst Namen anhand quellenweiter Pfade bzw. Verzeichnisnamen auf; unterstützt bereits COPY/REPLACING und transitive Feldvererbung. | Vorhandene Funktion ausbauen: echte Suchreihenfolge, Versions-/Bibliothekskontext und Compileroptionen fehlen als Eingabe. Nicht als vollständig fehlende COPY-Unterstützung beschreiben. |
| `embedded.py` maskiert EXEC-Blöcke; `sql.py` analysiert SQL separat, `procedure.py` sucht CALL/PERFORM/GO TO. | Maskierung von CICS ist keine vollständige CICS-Programm-/Ressourcenanalyse. Weitere Subsysteme einzeln nachweisen. |

### 2.3 Stand 28.10.2026: Ausbau für Kundenumgebungen mit Git

Auftrag vom 28.10.2026 für den COBOL-Parser (siehe `CLAUDE.md`). Quellsystem-Flexibilität
(Endevor, PDS u. ä.) bleibt zurückgestellt.

| Bereich | Stand |
|---|---|
| Kodierung | COBOL, Copybook und JCL fallen ohne Profil-`encoding` von UTF-8 auf cp1252 zurück (Diagnose `SOURCE_ENCODING_FALLBACK`, gespeicherte Kodierung). Ergibt der Rückfall überwiegend Nicht-ASCII (EBCDIC), wird die Datei weiter übersprungen. Ein gesetztes Profil-`encoding` bleibt strikt. |
| Klassifikation | Endungslose Dateien werden am Inhalt als `cobol`/`copybook` erkannt (`core/language_detection.py::sniff_cobol_family`). `spaces.language_paths` ordnet Verzeichnispräfixe zu, deren Endung nichts aussagt. Eine Vorab-Klassifikation je Sync speist Profil, Copybook-Index, Fingerprint und Parser. |
| Profil und Preflight | `GET/PUT /knowledge-sources/{id}/build-profile` (Schreiben nur Admin) prüft `build_profile` und `language_paths`. `GET /knowledge-sources/{id}/preflight` zeigt Dateien nach Sprache und Status, Kodierungen, die häufigsten Grammatikfehler mit Beispielstelle, offene COPY-Namen (mehrdeutig/fehlend) und Hinweise. Bedienoberfläche: Einstellungen → Quellen, Knopf „Buildprofil und Preflight“ an jeder Git-Quelle (07.11.2026). |
| COPY-Suchfolge | `copy_search_order` entscheidet gleichnamige Copybooks (erstes Verzeichnis mit genau einem Treffer; kein Raten innerhalb eines Verzeichnisses). Das gewählte Ziel steht als `meta.target_path` an der Kante, damit der globale Resolver die richtige Entity findet. |
| Fingerprint | Ein nicht auflösbarer COPY-Name (Systemmember wie `DFHAID`) macht den Fingerprint nicht mehr bestandsweit: fehlende und mehrdeutige Namen stehen als `?NAME` in `copybook_dependencies`. Am CardDemo hatten vorher 24 von 106 Dateien einen bestandsweiten Fingerprint, jetzt keine. |
| Grammatik | SLL scheiterte an jedem Subskript und jeder Referenzmodifikation; das ganze Programm wurde dann in LL(*) wiederholt (`COACTUPC.cbl`, 4.236 Zeilen: 130 s). Die Grammatik-Sicht blendet Klammern direkt hinter Datennamen aus (`antlr_bridge._blank_subscripts`), Länge und Zeilen bleiben gleich: 9 s, bei 76 verglichenen CardDemo-Dateien identische Entities und Kanten (einzige Abweichung: ein kaputtes Makro-Copybook mit weniger Müll-Sections). `JSON`/`XML GENERATE|PARSE` werden maskiert. |

Die Liste vom 28.10. ist abgearbeitet (07.11.2026). Bedienoberfläche: `SourceProfileDialog` an jeder Git-Quelle
(Einstellungen → Quellen) zeigt den Preflight-Bericht und bearbeitet das quellweite Profil als Formular
(Compilerfamilie, Quellformat, Codepage, Literal-Begrenzer, Debug-Zeilen, Defines, COPY-Suchreihenfolge,
Sprache nach Verzeichnis); Abweichungen je Verzeichnis bleiben JSON. Nur Administratoren speichern.
`CCSID-1141`/`IBM-1141` wird jetzt auch bei der Profilprüfung angenommen (vorher als Beispiel genannt, aber
abgelehnt).

Erledigt 07.11.2026: Prozeduren, die `XML PARSE … PROCESSING PROCEDURE`, `SORT … INPUT/OUTPUT PROCEDURE` und
`MERGE … OUTPUT PROCEDURE` ausführen, sind `PERFORM`-Kanten mit `meta.invocation` (samt `THRU`). Das Größenlimit je Git-Datei ist über `GIT_MAX_FILE_MB` einstellbar (Standard 2); nach einer
Erhöhung prüft der nächste Sync die vorher übersprungenen Dateien erneut.

Vorlagen- und Prozedur-Copybooks (07.11.2026): Platzhalter, die erst `COPY … REPLACING` füllt (`:TAG:` überall,
`(TAG)` als Wortteil wie `FLG-(TAG)-OK`), werden nur für die Grammatik zu gleich langen Wörtern; Feldnamen behalten
die Schreibweise der Datei (`:PFX:-ID`), das Programm erbt sie über die vorhandene REPLACING-Anwendung als
`CUST-ID`. Vorher lieferte eine solche Vorlage gar keine Felder. Ein Prozedur-Copybook darf ohne Schlusspunkt enden
(es wird mitten in einen Satz kopiert). Grammatik: `STOP RUN RETURNING|GIVING x`, `STOP RUN WITH ERROR STATUS [x]`,
`GOBACK RETURNING|GIVING x`. CardDemo: `CSSETATY.cpy` jetzt `complete`, die 44 Programme unverändert;
CobolCraft: 6 Dateien `partial` → `complete`, nichts verloren.

EBCDIC (O-330, 07.11.2026): COBOL, Copybook und JCL ohne Profil-`encoding`, die kein UTF-8 sind, werden auf EBCDIC
geprüft, bevor der cp1252-Rückfall greift (viele Leerzeichen 0x40, kaum 0x20, dekodiert ≥ 95 % Buchstaben, Ziffern und
COBOL-Satzzeichen). Die Codepage wählt der Inhalt: Umlaute entscheiden für cp273, sonst gilt `EBCDIC_DEFAULT_CODEPAGE`
(Standard cp037). Exporte ohne Zeilenende werden in 80-Byte-Sätze geteilt, auch bei konfigurierter Codepage;
`CCSID-1141` liest wie 273. Die Webansicht dekodiert mit der beim Import gespeicherten Kodierung
(`codena_models/source_text.py`, gemeinsam für Parser und Backend), damit Zeilen und Umlaute übereinstimmen; das
behebt auch fehlende Umlaute beim cp1252-Rückfall. Datendateien (gepackte Felder) bleiben übersprungen. Nicht
abgedeckt: variable Satzlängen (RDW, O-128) und endungslose EBCDIC-Dateien (die Inhaltserkennung liest ASCII).

Parserversion: Der Git-Sync übernahm bisher `cobol-structure-19` aus `core/registry.py`; `COBOL_PARSER_VERSION`
erreichte den Fingerprint nicht, Scanner-Änderungen lösten keinen Reparse aus. Die Registry leitet die Version jetzt
aus der Konstante ab (jetzt 20).

BMS (07.11.2026): `parser/bms/parse.py` liest `DFHMSD`/`DFHMDI`/`DFHMDF` mit Assembler-Fortsetzung (Spalte 72,
weiter in Spalte 16, auch mitten in Literalen) als `bms_mapset` → `bms_map` → `bms_field`. Felder tragen Position,
Länge, Attribute, Farbe, PICIN/PICOUT und als `label` den festen Text direkt links daneben; die festen Texte einer
Maske stehen in `meta.texts`. `EXEC CICS SEND/RECEIVE MAP(m) [MAPSET(s)]` erzeugt `USES_MAP`, aufgelöst in
`tasks/cics_resolver.py` nur bei genau einer Maske mit diesem Namen und Mapset; ein Name aus einer Variablen bleibt
`dynamic` mit belegten Kandidaten. CardDemo: alle 17 Mapsets mit 451 Feldern, 47 `USES_MAP`-Kanten. Offen: die
Verbindung von Maskenfeldern zu den Feldern der symbolischen Map im Copybook (`USERIDI`/`USERIDO`).

### 2.4 Stand 06.11.2026: Dialekte, Welle 1 (Standard-COBOL, auch IBM)

Auftrag: Dialekt für Dialekt erweitern (`CLAUDE.md`). Prüfbestände: CardDemo (IBM, 44 Programme) und CobolCraft
(GnuCOBOL, github.com/meyfa/CobolCraft, 206 Dateien). Gemessen mit `parse_program` je Datei, alter gegen neuen Stand.

| Bereich | Stand |
|---|---|
| EXIT-Varianten | Grammatik kennt `EXIT PERFORM [CYCLE]`, `EXIT PARAGRAPH`, `EXIT SECTION` (`// Codena:` in `Cobol85.g4`; `CYCLE`/`PARAGRAPH` bleiben als Namen erlaubt). Der Ablauf-Scanner las `EXIT PERFORM` als neue Schleife (falscher Kontrollpfad bis zum Absatzende) und `EXIT PERFORM CYCLE` als Aufruf eines Paragraphen „CYCLE“. |
| Mehrere Programme je Datei | Jedes Programm der obersten Ebene wird für sich geparst (`cobol/units.py`); verschachtelte bleiben bei ihrem äußeren. Vorher verschluckte ein Syntaxfehler alle folgenden Programme der Datei (CobolCraft `blocks_loot_table.cob`: 5 statt 24 Programme). |
| Scheinsections | Die Fehlerkorrektur ergänzte nach unbekannten Anweisungen ein fehlendes `SECTION` und machte Wörter wie `TRIM` oder Feldnamen zu Sections; diese werden verworfen, ihre Paragraphen hängen an der letzten echten Section. |
| Abdeckung | Section-Kopfzeilen zwischen Paragraphen und der Bereich verschachtelter Programme zählen nicht mehr als „nicht erfasster Code“ (sie machten erkannte Dateien zu `partial`). |
| COPY in offenen Blöcken | Ein `COPY` in der PROCEDURE DIVISION wurde für die Grammatik zu `CONTINUE.` mit Punkt. Der Punkt gehört aber zur COPY-Anweisung; folgt `END-…`, `WHEN` oder `ELSE`, schloss er den umgebenden IF/EVALUATE/PERFORM vorzeitig (betrifft auch IBM). Dort entfällt der Punkt jetzt. |
| Ergebnis | CardDemo unverändert: 44/44 vollständig, keine Entität oder Kante anders. CobolCraft: vollständig 41 → 67 Dateien, 55 Programme, 45 Paragraphen und 391 Kanten mehr, nichts verloren, Scheinsections 3.197 → 1.032 Sections insgesamt. |

### 2.5 Stand 06.11.2026: Dialekte, Welle 2 (GnuCOBOL/Micro Focus)

Grammatik (`// Codena` in `Cobol85.g4`), gemessen an CobolCraft:

| Bereich | Erweiterung |
|---|---|
| Daten | USAGE ohne PICTURE: `BINARY-CHAR/SHORT/LONG/DOUBLE/LONG-LONG/C-LONG [SIGNED\|UNSIGNED]`, `FLOAT-SHORT/LONG/EXTENDED`, `PROGRAM-POINTER`, `COMP-X`/`COMP-N`; `PIC X ANY LENGTH`; `BASED`; `OCCURS UNBOUNDED`, `OCCURS n TO UNBOUNDED`, `OCCURS konstante TIMES`; `VALUE LENGTH OF feld` |
| Anweisungen | `ALLOCATE … [CHARACTERS] [INITIALIZED] [RETURNING …]`, `FREE`; `PERFORM UNTIL EXIT`, `PERFORM FOREVER`; `STRING` ohne `DELIMITED BY`; `ROUNDED MODE IS …`; `SORT tabelle` ohne Schlüssel |
| Bedingungen, Ausdrücke | `IS [NOT] OMITTED`; Teilbedingungen in EVALUATE (`WHEN < 90`, `WHEN = a OR = b`); `B-AND/B-OR/B-XOR/B-NOT/B-SHIFT-L/R/LC/RC`; `H'FF'`, `X"0a"` mit Kleinbuchstaben; `FUNCTION TRIM(x, LEADING)` |
| COPY | Der Punkt eines `COPY` in der PROCEDURE DIVISION wird nur noch vor Paragraph, Section oder Programmende als Satzende behandelt (Welle 1 deckte nur `END-…`/`WHEN`/`ELSE` danach ab, nicht `IF` o. ä.). |

Die neuen Schlüsselwörter sind in GnuCOBOL reserviert und bewusst nicht als Namen (`cobolWord`) zugelassen: Die
VALUE-Klausel darf ohne das Wort `VALUE` stehen, ein als Name erlaubtes Wort nach einem Feldnamen würde sonst als
dessen Wert gelesen (`01 X BASED.`).

Ergebnis: Alle Programme unter `src/` von CobolCraft parsen ohne Syntaxfehler (vorher rund 100 betroffene Programme); vollständig erkannte Dateien 67 → 164, Syntaxfehler 1.234 → 70 (Rest in den Codegen-Vorlagen, keine vollständigen Programme). CardDemo unverändert, nichts verloren.

BS2000-COBOL (Fujitsu COBOL2000) ist zurückgestellt (06.11.2026): Es gibt keinen öffentlichen Produktionsbestand
als Messlatte. Wieder aufnehmen, sobald ein Pilotkunde anonymisierte Programme mit Copy-Elementen bereitstellt.

Probe am 16.12.2026: Das openUTM-Handbuch „Anwendungen programmieren mit KDCS“ (V7.0, Kapitel 11.2.4, S. 603–614)
druckt eine vollständige BS2000-Beispielanwendung ab. Ihre vier Programme parsen ohne Syntaxfehler. Die einzige
Diagnose betrifft `PROGRAM-ID. DISPLAY.`, weil DISPLAY ein reserviertes Wort ist. Für die Dialektbreite von COBOL2000
sagt das Beispiel wenig, denn es ist fast reines COBOL 85. Was fehlte, war openUTM-Semantik. Sie ist seit dem
16.12.2026 da: Abschnitt 7 und E-28.

Reproduzierbare Minimalprobe für O-124 (als Test-Fixture zu übernehmen):

```cobol
identification division.
program-id. DIALECTTEST.
data division.
working-storage section.
01 FLAG PIC X.
procedure division.
MAIN-PARA.
>>IF 1 = 1
    call "ACTIVE".
>>ELSE
    call "INACTIVE".
>>END-IF
    goback.
```

Aufruf: `parse_program(text, "dialect-probe.cbl")`. Ergebnis seit 03.12.2026 in freiem und festem Format: nur
`ACTIVE`. Bei unbekannten Defines bleiben alle möglichen Zweige bestehen und tragen ihren Ausdruck
(`parser/tests/test_cobol_conditional.py`, Fixture 17).

### 2.6 Kundenprofil aufnehmen

O-117 erfasst mindestens:

- Betriebssystem und Version: z/OS, BS2000 oder konkret benanntes anderes System;
  Entwicklungs-/Rehosting-Umgebung separat erfassen.
- Compilerfamilie, Version und Optionen: beispielsweise IBM Enterprise COBOL,
  Fujitsu COBOL2000, Micro Focus/OpenText; weitere Familien nur bei Bedarf.
  GnuCOBOL kann eine zusätzliche Testumgebung sein, ersetzt keine Herstellerabnahme.
- Quellformate, Codeseiten/CCSID, Transfer-Konvertierung und Satzformat;
  Optionen können je Member, Bibliothek und Buildziel abweichen.
- Quellenverwaltung und Transport: Git/Bridge, Endevor/ChangeMan, PDS/PDSE/USS,
  BS2000-Dateien/Bibliothekselemente oder versionierte Offline-Exporte.
- COPY-/Include-Bibliotheken samt Reihenfolge, Varianten, Präprozessoren,
  bedingten Defines, Compiler-/Binder-Listings und Modulnamen.
- Batch-/Online-Verarbeitung: JCL/PROCs bzw. BS2000-Prozeduren, Scheduler,
  CICS/IMS/openUTM, Datenbanken, Dateien, Messaging und aufgerufene Fremdsprachen.
- Erlaubte Importwege, Netzwerk-/Authentifizierungsbedingungen, Datenvolumen,
  Änderungsrate sowie eine kleine repräsentative und freigegebene Teststichprobe.

Diese Beispiele sind Auswahlfelder für die Bestandsaufnahme, keine Behauptung,
dass der Kunde sie alle einsetzt oder dass Codena sie schon unterstützt.

### 2.7 Reihenfolge

P0 = bekannte Korrektheitslücke oder notwendige Grundlage für belastbare Aussagen.
P1 = allgemeine Flexibilität für einen bestätigten Zielbestand.
P2 = bedarfsabhängige Erweiterung; Priorität erst nach Kundenprofil festlegen.

1. O-117/O-118/O-119: Zielumgebung, Testmatrix und Diagnosevertrag festlegen.
   Die beiden reproduzierten Lücken sofort als Regressionen festhalten.
2. O-120/O-121/O-150: Qualität, Profile und Evidenz durchgehend transportieren;
   O-123/O-124 korrigieren Format-/Variantenbehandlung auf dieser Grundlage.
3. O-122/O-125–O-129/O-134–O-137: Import und Copybooks reproduzierbar machen.
4. O-130–O-133 und O-138–O-149: nur die benötigten Quellwege und
   Sprach-/Subsystem-Erweiterungen implementieren. Kein pauschales Plattformframework.
5. O-151–O-156 begleiten Einführung und Erweiterungen: Einrichtung, Betrieb,
   Skalierung, Abnahme, Erweiterungsleitfaden und Provenienz.

### 2.8 Gemeinsame Abnahmeregeln

- Jeder unterstützte Fall prüft Entities, Kanten, Originalzeilen und Diagnosen,
  einschließlich absichtlich nicht unterstützter bzw. mehrdeutiger Gegenfälle.
- Originalquelle, Codepage-/Rekorddekodierung, aktive Buildvariante und verwendete
  Bibliotheksversion sind nachvollziehbar. Konvertierung verändert nicht still
  Bezeichner, Literale oder Zeilenreferenzen.
- Strukturfehler dürfen Textsuche ermöglichen, aber nicht vollständige Analyse
  vortäuschen. Chat und Graph unterscheiden Quellbeleg, Konfigurationsbeleg,
  Compilerlisting-Beleg, Bedingung und bloße Kandidatenauflösung.
- Unbekannte dynamische Ziele bleiben unbekannt; Compileroptionen und Datenlayout
  werden nicht ohne Beleg interpretiert. Native Binärdaten werden nicht allein
  wegen einer konfigurierten EBCDIC-Codepage als Quelltext angenommen.
- Gleiche Quelle plus gleiches Profil ergibt reproduzierbare Analyse. Profil-,
  Parser- oder Bibliotheksänderungen invalidieren betroffene Ergebnisse. Alte und
  neue Varianten dürfen nicht unbemerkt im selben Graphen vermischt werden.
- Tests mit Herstellercompilern sind optional bereitgestellte Integrationsprüfungen;
  im Produkt wird dadurch kein Compiler, Java-Service oder proprietäres SDK nötig.
  Fixtures und Grammatiken erhalten überprüfte Nutzungsrechte/Lizenznachweise.

### 2.9 Abgrenzung zum bestehenden Backlog

| Bestehender Punkt | Verhältnis zu den neuen Aufgaben |
|---|---|
| O-001 | Lasttest-/Kundenabnahme bleibt bestehen; O-154 ergänzt die Dialekt-/Variantenmatrix. |
| O-042 | Führender Punkt für Auswahl einer Mainframe-Anbindung. O-130–O-133 konkretisieren Vertrag und mögliche Zielwege; keinen zweiten identischen Konnektorauftrag eröffnen. |
| O-074 | Binärfilter bleibt Schutzmechanismus. O-127/O-128 erweitern kontrolliert auf explizit deklarierte Quelltextformate. |
| O-077–O-081 | Mehrsprachen-Refactoring ist kein Muss für Dialektprofile. O-149/O-155 greifen es erst bei einem echten weiteren Strukturparser auf. |
| O-063/O-078 | Bestehende Typverträge berücksichtigen, wenn O-119/O-120/O-150 Diagnose-/Graphmetadaten erweitern. |
| O-064/O-065 | Ruff und aktive Grammatikquellen sind vorhanden. O-156 baut auf deren Provenienz und Regenerierungsanleitung auf. |

### 2.10 Herstellerquellen zur Einordnung

Die folgenden Quellen belegen Umgebungsunterschiede; sie sind kein Nachweis für
Codena-Unterstützung. Weitere, versionsgenaue Nachweise gehören in O-118.

- [IBM: bedingte Kompilierung](https://www.ibm.com/docs/en/cobol-zos/6.5.0?topic=directives-conditional-compilation)
  erklärt DEFINE/IF/EVALUATE und die Verarbeitung gegenüber COPY/REPLACE.
- [Micro Focus: Quellformate](https://www.microfocus.com/documentation/reuze/60d/lhintr.htm)
  unterscheidet Fixed, Free und Variable; Hersteller-/Versionsregeln deshalb explizit erfassen.
- [GnuCOBOL-Handbuch](https://gnucobol.sourceforge.io/doc/gnucobol.html)
  dokumentiert Dialekt-/Konfigurationsoptionen; deren Existenz ist keine Garantie
  vollständiger Kompatibilität zu einem Herstellercompiler.
- [Fujitsu: COBOL2000-Referenzhandbuch](https://bs2manuals.ts.fujitsu.com/download/manual/21133)
  und [BS2IDE Compiler Notes](https://bs2000.ts.fujitsu.com/bs2ide/help/topic/com.fujitsu.ts.bs2000ide.rse.doc.user/html/remoteCompilation/compilerNotes.html)
  liefern den Ausgangspunkt für eine BS2000-spezifische Bestandsaufnahme.
- [IBM: z/OSMF Data Set/File REST](https://www.ibm.com/docs/en/zos/3.1.0?topic=services-zos-data-set-file-rest-interface)
  dokumentiert unter anderem das Auflisten von Dataset-Membern.
- [IBM: CICS XCTL](https://www.ibm.com/docs/en/cics-ts/5.5.0?topic=summary-xctl)
  zeigt einen Programmtransfer außerhalb eines normalen COBOL-CALL.
- [IBM: IMS DL/I aus COBOL](https://www.ibm.com/docs/en/ims/15.6.0?topic=db-establishing-dli-interface-from-cobol-pli)
  beschreibt die DL/I-Schnittstelle, die nicht bloß als gewöhnliches Anwendungsziel behandelt werden sollte.
- [IBM: JCL-Prozeduren](https://www.ibm.com/docs/en/zos-basic-skills?topic=do-jcl-exec-statements-what-are-jcl-procedures)
  und [JCL-Symbole](https://www.ibm.com/docs/en/zos/2.5.0?topic=symbols-defining-nullifying-jcl)
  begründen separate Aufgaben für Prozedurkontext und symbolische Auflösung.
- [Fujitsu: openUTM-Dokumentation](https://bs2manuals.ts.fujitsu.com/psOPENUTMV70de/openutm-v7-0-de-3013844.html)
  führt COBOL/KDCS als eigenen, bei Kundenbedarf zu prüfenden Integrationsbereich.

## 3. Java: Maven, Frameworks, SOAP und AsciiDoc

Auftrag vom 26.10.2026: Java 25, Maven-Multimodulauflösung, DI/Endpunkte,
SOAP/JAX-WS/JAXB mit WSDL/XSD und AsciiDoc-Zusammensetzung erweitern.
Das ursprünglich vorgeschlagene Paket 5 (Vereinheitlichung von Tabellen,
Bildern, Quellcodeverweisen, Markdown und Javadoc) ist ausdrücklich ausgeschlossen.

### 3.1 Java 25 und Maven

- Modulimporte und kompakte Quelldateien werden durch die eingecheckte ANTLR-Grammatik
  verarbeitet; implizite Klassen besitzen quellzeilengenaue Methoden und Aufrufe.
- Exporte eingecheckter JPMS-Modulbeschreibungen unterstützen Modulimporte.
  Nicht vorhandene externe Modulbeschreibungen werden nicht geraten.
- Der globale Java-Auflöser verwendet ein statisches Maven-Reaktormodell:
  eingecheckte Parents und BOMs, Properties, Dependency-Management, direkte und
  transitive interne Dependencies, Scopes und Exclusions.
- `CODENA_MAVEN_PROFILES=soap,integration` aktiviert benannte Profile.
  Ohne explizite Auswahl werden `activeByDefault`-Profile verwendet.
- POM-Änderungen werden auch gegen unveränderte Java-Entities neu ausgewertet;
  Produktionsquellen dürfen keine Testklassen verwenden, Abhängigkeiten dürfen
  nicht auf Testquellen eines anderen Moduls zeigen.
- Maven und seine Plugins werden nicht ausgeführt. Externe Parents/BOMs,
  umgebungsabhängige Profilaktivierung und unbekannte Koordinaten bleiben
  als `maven_issues` am Java-Dateiwurzelobjekt sichtbar. Das statische Modell
  ist kein Ersatz für die vollständige Modellberechnung eines Maven-Builds.
- Java-Preview-Features sind ohne eigenen Abnahmefall nicht als unterstützt zugesagt.

Regressionen: `parser/tests/test_java25_maven_workspace.py`, vorhandener
Java-Golden-Korpus und Maven-Persistenztests. Parserstände werden für die
inkrementelle Neuverarbeitung erhöht.

### 3.2 Frameworks, Endpunkte und Konfiguration

- Annotationen an Parametern bleiben der konkreten Parameterdeklaration zugeordnet.
- Spring-MVC- und JAX-RS-Endpunkte besitzen Pfad/HTTP-Methode; Spring-WS-Payloads
  und JAX-WS-Webmethoden besitzen SOAP-Operationsmetadaten. `EXPOSES` verbindet
  diese Objekte mit der Java-Methode, inklusive Originalzeilen.
- CDI/EJB/Spring-Injection wird über `INJECTS` modelliert. Namen, Qualifier,
  Primary, Factory-/Producer-Methoden und einzelne Spring-Konstruktoren werden
  berücksichtigt. Eindeutig zugewiesene Konstruktor-/Setterparameter können
  über den vorhandenen Datenfluss ein Feld binden.
- `DISPATCHES_TO` beschreibt einen statisch belegten Kandidaten einer ausgewählten
  Bean. Die ursprüngliche `CALLS`-Kante auf die deklarierte Methode bleibt erhalten.
  Fehlende/mehrdeutige Beans werden nicht durch eine beliebige Implementierung ersetzt.
- Ohne ausgewählte Bean (z. B. `@Bean`-Fabrikmethoden wie bei Syncope) verbindet `DISPATCHES_TO`
  einen Interface- oder abstrakten Aufruf mit der **einzigen** Implementierung, die ein konkreter
  Untertyp des statischen Empfängertyps im Quelltext hat (gleicher Name und Parameterzahl, auch von
  einer abstrakten Oberklasse geerbt; nur derselbe Quellbereich Haupt-/Testcode;
  `dispatch_scope: single_source_implementation`, `parser/java/implementation_dispatch.py`).
  Bei mehreren Implementierungen entsteht keine Kante. Aufrufkette, Verwendungen und Datenherkunft
  folgen `DISPATCHES_TO` (09.11.2026; vorher endete jede Kette an der Interface-Deklaration, Katalogtest
  J3). Syncope: 1.263 solcher Kanten, darunter `UserServiceImpl.create → UserLogic.create` und
  `AbstractUserLogic.doCreate → DefaultUserProvisioningManager.create`.
- `CODENA_SPRING_PROFILES=prod,soap` bestimmt die expliziten Spring-Profile.
  Unausgewählte CDI-Alternatives und unbekannte Boot-Conditions werden nicht als
  aktive Beans behauptet. Laufzeit-Beanregistrierung und komplexe Profil-/SpEL-Ausdrücke
  erfordern zusätzliche Belege und sind nicht als vollständig aufgelöst zugesagt.
- Bean-Auswahl verwendet den Maven-Laufzeitkontext; reine Runtime-Abhängigkeiten
  werden dadurch für DI sichtbar, ohne die Java-Compile-Sichtbarkeit zu erweitern.
- Spring-XML-Beans und direkte Referenzen werden als `spring_bean`, `CONFIGURES`
  und `INJECTS` erfasst und bei eindeutiger Zuordnung mit Java verbunden.
- YAML/JSON/INI-Konfiguration liefert Schlüssel-Entities und physische Zeilen;
  YAML-Dokumente können explizite Profilangaben tragen. Property-Verweise werden
  im Modulkontext aufgelöst. Geheimniswerte erscheinen nicht in den zusätzlichen
  Vorschau-Metadaten; der vorhandene verschlüsselte Quelltext bleibt erhalten.
- Ableitungen werden bei jedem globalen Auflösungslauf neu berechnet, nach
  Quelle und Variante getrennt. Endpunkte, DI und Dispatch sind in Graph-Retrieval
  und Callgraph verfügbar; diese Erweiterung fügt keine UI-Ansicht hinzu.

Abnahme: `test_java_frameworks.py`, `test_enterprise_configuration.py` und
`test_framework_persistence.py` einschließlich wiederholter Auflösung.

### 3.3 SOAP-Schnittstellen und generierte Quellen

- WSDL 1.1 wird in Services, Ports, Bindings, Port-Types, Operationen, Nachrichten
  und Parts zerlegt; SOAP-Actions und Endpoint-Adressen bleiben erhalten.
- XSDs liefern globale/lokale Elemente, Attribute und benannte/anonyme Typen.
  Typverwendung, Ableitung, Referenzen und lokale Schema-/WSDL-Imports werden
  über Namespace-QNames verbunden. Eingebaute XSD-Typen sind ausdrücklich extern.
- JAX-WS-Endpunkte werden mit WSDL-Operationen, Spring-WS-Endpunkte mit ihren
  Request-Elementen verbunden. JAXB-Annotationen verbinden Java-Typen und Felder
  mit XSDs; `package-info.java` liefert modulbezogene Namespace-Defaults.
- `CODENA_INCLUDE_GENERATED_JAVA=true` erlaubt vorhandene Java-Dateien unter
  `target/generated-sources`. Andere Build-Artefakte bleiben ausgeschlossen.
  Die Einstellung geht in den Analyse-Fingerprint ein. Codena startet weder
  Maven-Plugins noch `wsimport`/`xjc`; fehlende generierte Quellen sind eine Lücke.
- Umbenannte/entfernte Zieltypen löschen die ursprüngliche Quellbeziehung nicht;
  sie wird neu aufgelöst oder bleibt mit Begründung unaufgelöst.
- Externe Schemas/URLs werden nicht heruntergeladen. Die Strukturanalyse ersetzt
  keine vollständige XSD-Validierung und keine JAX-WS-/JAXB-Laufzeit; komplexe
  Adapter und herstellerspezifische Bindings brauchen eigene Abnahmefälle.

Abnahme: `test_soap_schemas.py` prüft die Kette Java-Endpunkt → WSDL-Operation →
Nachricht → XSD einschließlich JAXB, Namespaces, Wiederholung und Zieländerung.

### 3.4 AsciiDoc-Zusammensetzung

- Der Git-Parser verarbeitet Dokumentattribute, Attribute aus eingebundenen
  Dateien, `ifdef`/`ifndef`/`ifeval`, verschachtelte lokale Includes sowie
  `leveloffset`, `lines` und Tag-Auswahl. Includes in Quellcodeblöcken werden
  ebenfalls erkannt; deren Inhalt wird nicht als Kapitel interpretiert.
- `CODENA_ASCIIDOC_ATTRIBUTES='{"lang-de":"","product":"Codena"}'` setzt
  explizite Buildattribute. Diese haben Vorrang vor Dokumentdefinitionen;
  Änderungen invalidieren den Analyse-Fingerprint.
- Das Dateiwurzelobjekt enthält unter `composition_outline` die logische
  Kapitelreihenfolge mit Quelldatei und physischer Zeile. Die Dateien werden
  weiterhin einzeln indexiert; eingebundene Dateien werden nicht unter falschen
  Zeilennummern in den Haupttext kopiert. Kapitel und Text der Hauptdatei erhalten
  die wirksamen Attribute und Bedingungen, inklusive Herkunftsangaben.
- Include-Beziehungen tragen Optionen und ausgewählte Originalzeilen. Das
  Retrieval verfolgt verschachtelte Includes begrenzt und liefert Ausschnitte
  aus ihren Originaldateien, ohne persistierte Chunks zu verändern.
- Zyklen, fehlende Dateien und nicht auswertbare Bedingungen erzeugen Diagnosen.
  Externe URLs werden nur als externe Referenzen geführt. Repository-Grenzen,
  maximal 32 Include-Ebenen, 4 MiB pro Include und 50000 verarbeitete Zeilen
  begrenzen die Verarbeitung.
- Dies ist eine Quellenanalyse mit logischer Buchgliederung, kein Asciidoctor-
  HTML-Renderer. Ein Fragment kann in mehreren Büchern unterschiedliche
  Attributkontexte haben; die jeweilige Gliederung steht am Buchwurzelobjekt.
  Die ausgeschlossenen Erweiterungen aus Paket 5 bleiben ausgeschlossen.

Abnahme: `test_asciidoc_composition.py` und der bestehende AsciiDoc-Korpus.

### 3.5 Gemeinsame Abnahme

`parser/tests/fixtures/java25_enterprise` enthält einen versionierten Korpus mit
fünf Maven-Modulen, Java 25, zwei Implementierungen, Runtime-DI, Spring-Endpunkt,
JAX-WS/JAXB, WSDL/XSD, Properties/YAML und einem zusammengesetzten Handbuch.
`test_java_enterprise_acceptance.py` führt Git-Import, Parser, Datenbank und
Backend-Graph-Retrieval gemeinsam aus. Lediglich Embeddings werden ersetzt.

Geprüft werden ausgewählte statt beliebiger Implementierungen, eine durchgängige
SOAP-/XSD-Verbindung, Originalzeilen eingebundener Ausschnitte, Modulgrenzen,
UTF-8, unveränderter Folgeimport, geänderte Dokumentattribute und eine entfernte
Runtime-Abhängigkeit. Abhängigkeiten, die erst beim Import entdeckt werden,
fließen am Laufende in den stabilisierten Fingerprint ein; dadurch verursacht
der unveränderte zweite Import keine unnötige Neuverarbeitung.

Ausführen (getrennte Parser-/Backend-Umgebungen mit Test-DB und Test-Redis):

```bash
cd parser
python -m pytest tests/test_java_enterprise_acceptance.py -q
python -m pytest tests/ -q
cd ../backend
python -m pytest tests/ -q
```

Die Abnahme misst Parser- und Retrieval-Verhalten. Fachliche Antwortqualität
und kundenspezifische Framework-/Generatorvarianten müssen am echten Zielprojekt
mit eigenen erwarteten Ergebnissen gemessen werden.

### 3.6 Ergänzungen aus der Lückenprüfung vom 28.10.2026

Java-Strukturversion 12 erhält die Verzweigungspfade moderner `switch`-Ausdrücke
und `switch`-Anweisungen mit Pfeilzweigen, ternärer Ausdrücke sowie der bedingten
Auswertung von `&&` und `||`. Selektoren und Bedingungen selbst werden nicht dem
ausgewählten Ergebniszweig zugerechnet. Verschachtelte Pfade behalten Originalzeilen
und das bestehende, sprachneutrale `control_path`-Format der Prozessansicht.
Abnahme: `parser/tests/test_java_control_paths.py` und vorhandene Java-Golden-Tests.

Strukturversion 13 ergänzt Pattern-Bindungen mit expliziten Sichtbarkeitsbereichen
für `if`, `switch`/`when`, boolesche Kurzschlussauswertung und negierte Rückkehr-Guards.
Eine Weitergabe des Testergebnisses an eine beliebige Funktion erweitert den
Bindungsbereich nicht. Die lokale Grammatikkorrektur verhindert, dass `Service s`
als ein Typ statt als Pattern gelesen wird. Für `var` aus Factory-Aufrufen wird
der Rückgabetyp des an der Initialisierungsstelle tatsächlich aufgelösten Aufrufs
im Importkontext der Factory verwendet. Mehrdeutige Initialisierer bleiben offen.
Abnahme: `parser/tests/test_java_pattern_inference.py`; Java-Golden-Dateien aktualisiert.

Strukturversion 14 modelliert implizite Record-Accessor als ausdrücklich synthetische
Methoden an der Zeile ihrer Komponente; explizite Accessor haben Vorrang. Receiver
aus vollständig indizierten Arrays erhalten ihren Elementtyp. Direkte generische
Receiver wie `Box<Service>` spezialisieren den Rückgabetyp `T` von `get()`; generische
Methodenparameter werden nicht mit Klassenparametern verwechselt. Nicht belegbare
Dimensionen und Wildcards bleiben offen. Abnahme: `test_java_receiver_types.py`.

Strukturversion 15 verbindet Aufrufe eindeutig initialisierter lokaler Lambdas über
`DISPATCHES_TO` mit ihrem Körper; die ursprüngliche Interface-Aufrufkante bleibt
erhalten. Wiederzuweisungen, unvollständige Datenflusstabellen und unvollständig
aufgelöste geerbte SAM-Verträge erzeugen keine behauptete Bindung. Die Ableitung
wird beim globalen Auflösen neu berechnet, sodass Wiederholung und Reparse keine
doppelten oder veralteten Verbindungen hinterlassen.

Strukturversion 18 (18.11.2026) erlaubt `var` und das Auffangmuster `_` in
Record-Patterns (`case Line(var start, _) ->`, `instanceof Rect(var w, var h)`,
verschachtelt und in der Doppelpunktform). Vorher brach die Grammatik dort ab;
im `switch` gingen dabei alle folgenden Member der Klasse verloren. Eine
`var`-Bindung trägt `record_pattern_type` und `record_component_index`. Aufrufe
auf ihr werden über den Komponententyp im Importkontext der Record-Datei aufgelöst
(`resolution_reason = record_component_type`). Komponenten, deren Typ ein
Typparameter des Records ist, bleiben offen statt geraten. Abnahme:
`parser/tests/test_java_pattern_inference.py`, neuer Golden
`java25_record_patterns`; bestehende Goldens unverändert.

Das Datenflusslimit bleibt bei 80 Anweisungen. Überschreitungen tragen jetzt
`data_flow_truncated`, `data_flow_omitted` und eine explizite Warnungsdiagnose.
MCP-Methodenmetadaten und Herkunftsbeweise geben die Einschränkung weiter, auch
wenn die gesuchte Zuweisung hinter dem Limit liegt. Abnahme: Java-Lambda-Tests,
`test_lambda_dispatch_persistence.py` und `backend/tests/test_data_flow_limit.py`.

Die bestehende Codeansicht bietet einen aufklappbaren Bereich „Objektdetails“ mit
Objektwahl innerhalb der Datei. Erst beim Öffnen werden die Metadaten des Objekts
und der Dateiwurzel mit dem aktuellen Projektkontext geladen. Verspätete Antworten
eines vorherigen Fokus werden verworfen. Rückgabetypen/-ausdrücke, Annotationen,
deklarierte Ausnahmen, Exception-Bereiche und Zuweisungsherkunft sind an ihren
Originalzeilen navigierbar. Die Ansicht zeigt die Datenflusskürzung ausdrücklich.

Die Dateiwurzel ergänzt aktive Maven-Profile, Compile-/Laufzeitsichtbarkeit und
konkrete Auflösungshindernisse. Endpunkte zeigen HTTP-/SOAP- und Parameterdetails;
Beans zeigen Namen, bereitgestellte Typen, Profile und ihren statisch ermittelten
Aktivierungszustand. Unbekannte Aktivierung wird nicht als aktiv dargestellt.
Belegte `INJECTS`-/`DISPATCHES_TO`-/`EXPOSES`-Verbindungen öffnen die Zielquelle;
weitere Seiten bleiben über das vorhandene Referenzen-Menü erreichbar.
Abnahme: `frontend/components/EntityAnalysisDetails.test.tsx`.

Gesamtprüfung dieses Stands: 751 Parser-, 749 Backend- und 966 Frontend-Tests
bestanden (5 Parser- und 2 Backend-Tests umgebungsbedingt übersprungen), außerdem
TypeScript, Lint/Format, Modellabgleich und Design-Token-Prüfung. Neue Struktur-
und Ableitungsdaten werden über den regulären Quellen-Sync im Worker erneuert;
die angehobene Java-Parserversion invalidiert dabei die bisherigen Analyse-Fingerprints.

## 4. Assembler: Sprachfamilie mit Dialekten

Auftrag vom 09.12.2026; Entscheidung E-22. Assembler ist **eine** Sprache (`assembler`) mit Dialekten als Daten.
Stand: IBM HLASM, Stufe 1 (Bestand und Verknüpfung) und Stufe 2 (Kontrollfluss); BS2000-Assembler (ASSEMBH) als
zweiter Dialekt, vorab aus Herstellerdoku (Abschnitt 7.5). Stufe 3 (Datenzugriffe) als Grundfall seit 17.12.2026
(Abschnitt 4.5).

### 4.1 Aufbau (`parser/assembler/`)

| Datei | Inhalt |
|---|---|
| `statements.py` | Zeilenleser für das feste Spaltenformat (Name ab Spalte 1, Fortsetzung über Spalte 72 in Spalte 16, Folgenummern 73–80, `*`/`.*`-Kommentare, Längenattribut `L'FELD` ist kein Literal). Auch der BMS-Parser liest damit. |
| `dialects.py` | Dialekttabelle: Befehle nach Kategorie (Sprung, Unterprogrammaufruf, Rücksprung, Laden), Direktiven, Systemmakros mit Kategorie, Datenmakros, Aufrufmakros. Neuer Dialekt = neuer Eintrag in `DIALECTS`. |
| `structure.py` | Abschnitte (`CSECT`/`RSECT`/`START`), Dummy-Abschnitte (`DSECT`), Makrodefinitionen, Routinen, Felder. |
| `flow.py` | Kanten nach E-15 und `meta.exits`/`meta.falls_through` an den Routinen. |
| `parse.py` | Einstieg `parse_assembler_file`, Registry-Schlüssel `assembler`, Endungen `.asm`, `.hlasm`, `.mlc`, `.mac`; endungslose Member erkennt `sniff_assembler` am Inhalt oder `language_paths` im Buildprofil. |

### 4.2 Entitäten

| Typ | Rolle | Bedeutung |
|---|---|---|
| `asm_source` | Container | Die Datei, benannt nach dem Member (Dateiname ohne Endung); Ziel von `COPY`. |
| `asm_section` | Container, aufrufbar | Ausführbarer Abschnitt; `meta.amode`/`rmode`, `externals`, `entries`. |
| `asm_dsect` | Container | Datenstruktur; ihre Felder tragen `offset` und `length`, solange der Lagezähler bestimmbar ist (kein `ORG`). |
| `asm_macro` | Container | Makrodefinition (`MACRO`…`MEND`) mit Prototyp; wird nie expandiert. |
| `asm_routine` | Routine | Marke im Code bis zur nächsten Marke, wie ein COBOL-Absatz. Der Code vor der ersten Marke ist die Eingangsroutine (Name des Abschnitts, `meta.section_entry`). `meta.subroutine`, wenn sie per `BAL`/`BAS` aufgerufen wird. |
| `asm_entry` | Routine, aufrufbar | Mit `ENTRY` erklärter Einsprungpunkt. |
| `asm_field` | Daten | `DS`/`DC`/`EQU` und Datenmakros (`DCB` mit `ddname`); Typ, Länge, Wert, `vcon`. Registergleichsetzungen (`R15 EQU 15`) sind keine Felder. |

### 4.3 Kanten

| Kante | Quelle | Auflösung |
|---|---|---|
| `GOTO` | Sprünge `B`, `BC`, `BE`/`BNE` …, `J…`, `BCT`, `BXH`/`BXLE`, `CIJ…`/`CRJ…` | lokal; Sprungtabellen `B TAB(R15)` mit `indexed`; Register-Sprünge `dynamic` |
| `PERFORM` | `BAL`/`BAS`/`BRAS`/`JAS` auf eine Marke | lokal |
| `CALL` | `BALR`/`BASR` nach `L R15,=V(PROG)` oder `L R15,ADRFELD` mit `DC V(PROG)`; Makros `CALL`, `LINK`/`XCTL`/`LOAD`/`ATTACH` `EP=`; `EXEC CICS LINK/XCTL PROGRAM('…')`; Weitergabe über eine Modultabelle (`XCTLTABL`/`IECRES LOAD`, unten) | global über `callables` aller Sprachen; ohne belegtes Ziel `dynamic` |
| `COPY` | `COPY MEMBER` | global auf `asm_source` |
| `USES_MACRO` | Makroaufruf (je Quelle und Makro eine Kante mit `count`/`lines`) | lokal auf eine Definition derselben Datei, sonst global auf `asm_macro`; Systemmakros `external` (`zos`, `vsam`, `cics` …) |
| `READS`/`WRITES`/`USES` | Speicheroperand eines Befehls (Stufe 3, Abschnitt 4.5) | lokal über `USING`; Felder aus `COPY`-Membern nach dem Sync; sonst offen |

Rücksprünge (`BR R14`, `BCR 15,R14`, `RETURN`, `ABEND`, `XCTL`) stehen in `meta.exits`; läuft eine Routine ohne
unbedingten Sprung in die nächste Marke weiter, steht das in `meta.falls_through`. Strukturierte Makros des HLASM
Toolkit (`IF`/`DO`/`SELECT`) erzeugen keine Kanten.

**Weitergabe über eine Modultabelle** (IBM-Systemcode: Open/Close/EOV/DADSM, Dialektdaten `module_tables` und
`module_transfers`). Ein Modul nennt seine Folgemodule in `XCTLTABL ID=(LOAD3,IGG0299A,ALLOCA3,5E),SVC=032`: volle
Namen oder Kurz-IDs, die mit Präfix aus dem CSECT-Namen und SVC-Nummer den Namen ergeben (`IGG`+`032`+`5E` =
`IGG0325E`; `IGC` wird je nach SVC zu `IFG` oder `IGG`, wie im Makro). `IECRES LOAD,MODNM=LOAD3` gibt direkt an das
Modul der Marke weiter; mit `MODID=(R2)` gilt die Marke, die `LA R2,LOAD3` geladen hat, und die Kante steht an dieser
Stelle (`invocation_kind` `xctl`, `meta.module_table`, `meta.table_line`); `BRANCH=NO` lädt und kehrt zurück (`link`).
Ohne bestimmbares Präfix wird kein Name geraten. An MVS 3.8j DADSM: 101 Weitergaben in 46 von 52 Modulen, 91 davon auf
Module im Bestand aufgelöst; die Scratch-Kette IGG0290E → IGG0290A → IGG0299A → IGG0290B → IGG0290C → IGG0290D
stimmt mit dem Logikhandbuch überein.

Im Ablauf (`trace_call_flow`, Chat-Diagramm) gelten die Übergänge aus den Routinen einer aufrufbaren Einheit in eine
andere Datei als Übergänge der Einheit (`services/call_flow.py::_unit_exits`): Die Einstiegsroutine eines Moduls läuft
ohne Kante weiter, die Weitergabe steht tief im Modul. Eine Quelldatei oder Einstiegsroutine steht dabei für ihre
Einheit; für COBOL ändert das nichts, dort hängen die Aufrufe an erreichbaren Paragraphen.

Umgekehrt finden COBOL-`CALL`, CICS `LINK`/`XCTL` und JCL `EXEC PGM=` die Abschnitte und Einsprungpunkte, weil die
Auflöser die aufrufbaren Typen aller Sprachen nehmen. Gleichnamige Ziele in zwei Sprachen bleiben `unresolved`
(E-1, kein Raten).

### 4.4 Grenzen und nächste Stufen

- **Nicht modelliert:** Registerinhalte über Marken hinweg, Blocksteuerung der strukturierten Makros, Makroexpansion
  (bewusst nie, sonst verschieben sich die Zeilennummern). Datenzugriffe: Grenzen in Abschnitt 4.5.
- **Befehlstabelle:** allgemeine z/Architecture-Befehle aus Anwendungsprogrammen. Ein fehlender Befehl wird als
  Makroaufruf gelesen und bleibt eine unaufgelöste `USES_MACRO`-Kante; er wird nicht erfunden.
- **Weitere Dialekte:** z/VSE kommt als weitere Tabelle, sobald ein Kundenbestand vorliegt; freies Format (x86/ARM)
  bräuchte einen zweiten Zeilenleser. BS2000: Abschnitt 7.5.
- **Optional:** Assembler-Listings oder SYSADATA aus dem Kunden-Build als Beleg, analog zu den Maven/CI-Belegen.

Abnahme: `parser/tests/test_assembler_parse.py` (Golden-Dateien unter `parser/tests/assembler_corpus/`, neu erzeugt
mit `parser/tests/update_assembler_goldens.py`), `parser/tests/test_assembler_resolution.py` (COBOL/JCL → Assembler,
`COPY`, Makros, Systemmakros, Felder aus `COPY`-Membern), `parser/tests/test_assembler_access.py` (Datenzugriffe),
`parser/tests/test_assembler_module_table.py` (Modultabelle), `backend/tests/test_call_flow.py` (Ablauf über Module) und
`backend/tests/test_mcp_server.py` (Rollen, Zieltypen, Kontrollfluss-Baustein, Datenherkunft); Eval-Fall E-A4.

### 4.5 Datenzugriffe (Stufe 3, `parser/assembler/access.py`)

Auftrag vom 17.12.2026, Grundfall; Rest in O-395. Welcher Befehl welchen Operanden liest oder schreibt, steht als
Tabelle im Dialekt (`storage_access`, nach den Principles of Operation, für HLASM und BS2000 gleich):

| Art | Befehle (Auswahl) | Kanten |
|---|---|---|
| Ziel schreiben, Quelle lesen | `MVC`, `ZAP`, `PACK`, `UNPK`, `ED`, `MVN`/`MVZ`/`MVO`; `ST`, `STH`, `STC`, `STM`, `CVD` | `WRITES` (`target`), `READS` (`source`) |
| Ziel lesen und schreiben | `AP`/`SP`/`MP`/`DP`, `NC`/`OC`/`XC`, `TR`; `NI`/`OI`/`XI`, `CS` | `READS` + `WRITES` (`target`) |
| Vergleichen, testen | `CLC`, `CP`, `CLI`, `TM`, `C`, `CH`, `CL`, `CLM`, `TRT` | `READS` (`condition`) |
| Laden, rechnen | `L`, `LH`, `LM`, `IC`, `ICM`, `A`, `S`, `M`, `D`, `N`, `O`, `X`, `CVB` … | `READS` (`source`) |
| Adresse nehmen | `LA`, `LAY` | `USES` (`address`) |

Jede Kante trägt `operation` (den Befehl), `operand_role` und `statement_line`; die Datenherkunft im Beweispaket nimmt
genau die Lesekanten derselben Anweisung (E-15, 3a). Aufgelöst wird wie der Assembler: `USING`/`DROP` in Textfolge
der Datei (ein neues `USING` auf dasselbe Register ersetzt das alte, `LABEL USING` qualifiziert `LABEL.FELD`, abhängige
`USING` über ein Feld). Ein Feld der Datei wird sofort verknüpft; steht der Name in mehreren Dummy-Abschnitten,
entscheidet das aktive `USING`, sonst bleibt die Kante offen (`ambiguous`). Ein Feld aus einem `COPY`-Member trägt
`copy_members` und `using_targets`; der Auflöser nach dem Sync verknüpft es, wenn genau ein Feld dieses Namens in
diesen Membern steht (`parser/tasks/edge_resolver.py::_assembler_field`). An CardDemo (`COBDATFT` mit `USING COREC,R2`
auf `COCDATFT`) sind alle 24 Zugriffe aufgelöst.

**Satzaufbauten in Makros.** Systemcode holt seine Datenstrukturen meist über Makros (`IECSDSL1 (1)` für den
Format-1-DSCB, `DCBD`, `IEFUCBOB`), nicht über `COPY`. Eine Makrodefinition wird dafür nicht expandiert: Felder mit festem
Namen in ihr werden Felder des Makros bzw. seines `DSECT` (`asm_dsect` mit `meta.macro`) und behalten ihre Zeilen in der
Makrodatei; Namen mit `&` entstehen erst beim Aufruf und bleiben draußen, bedingte Assemblierung macht die Lage
unbestimmbar. Der Zugriff trägt die Makros der Datei (`macro_members`); der Auflöser folgt auch Makros, die ein Makro
aufruft (`IECDSECS` → `IECSDSL1`). Gleichsetzungen auf Speicherstellen (`DS1EXPDT EQU DSCB+53`, PL/S-Stil) zählen als
Felder, selbstdefinierende Werte (`EQU X'80'`) nicht.

**Messbestand MVS 3.8j DADSM** (17.12.2026, lokal, nicht im Repository): 52 Module DADSM aus der MVS/380-Rekonstruktion
(sourceforge.net/p/mvs380/mvssrc), 151 Makros aus SYS1.MACLIB/AMODGEN (github.com/mvslovers/maclib370), dazu das
IBM-Logikhandbuch *OS/VS2 MVS DADSM Logic* (SY26-3828-2, bitsavers) als Ordnerquelle; gemeinfrei. Von 6.297
Datenzugriffen sind 5.858 (93 %) belegt aufgelöst: nur `COPY`/lokal 8 %, mit Makro-Satzaufbauten 58 %, mit
geschachtelten Makros 78 %, mit Gleichsetzungen 93 %. Beispiel: „Woher kommt DS1EXPDT?“ → `IGG0325I.asm:1601`,
`MVC DS1EXPDT(3,@06),JFCBXPDT(JFCBPTR)` (Verfallsdatum aus dem JFCB).

**Grenzen (O-395):** Explizite Adressen (`0(R1)`, `12(R13)`) nennen kein Feld; sie stehen nur gezählt an der Routine
(`meta.explicit_addresses`). Felder mit `&`-Namen und Makros, die selbst Felder schreiben, bleiben offen; Felder aus
Makros, die die Datei nicht (auch nicht mittelbar) aufruft, werden nicht verknüpft. Geschachtelte `COPY` und
Registerinhalte über Marken hinweg werden nicht verfolgt. Gleichnamige Felder in mehreren Modulen machen die Suche nach
dem Namen allein mehrdeutig (Symbol dann voll qualifiziert angeben).

## 5. Datenbankschema und Spaltenzugriffe (O-043)

Auftrag vom 11.12.2026; Entscheidung E-23. Ziel: „Wer schreibt in Spalte X?“ und „Was ist betroffen, wenn sich
Spalte Y ändert?“ in einem MCP-Aufruf.

| Quelle | Parser | Ergebnis |
|---|---|---|
| DDL, `db2look`-Ausgabe (`.sql`, `.ddl`) | `parser/dbschema/ddl.py` über `resources/sqlscript.py` | `db_table` (Tabelle, Sicht, Alias) mit `db_column`; Schlüssel, Kommentare, Labels; `--#SET TERMINATOR`, `SET CURRENT SCHEMA/SQLID`, `ALTER TABLE ADD`, `COMMENT/LABEL ON`. Index und übrige Objekte bleiben `sql_object`. |
| DCLGEN (`EXEC SQL DECLARE … TABLE` in Copybook oder Programm, `.dcl`) | `cobol/sql.py` + `dbschema/ddl.declared_table` | `db_table`/`db_column` mit `origin: dclgen` |
| Eingebettetes SQL (COBOL), DML in SQL-Skripten | `parser/dbschema/dml.py`, `access.py` | `READS_COLUMN`/`WRITES_COLUMN` mit `operation`, `operand_role` (`select`, `where`, `set`, `insert`, `fetch`), `host_variables`; `FETCH` über die Spalten des Cursors |
| JPA (`@Entity`, `@Table`, `@Column`, `@JoinColumn`) | `parser/java/jpa.py` | `MAPS_TO_TABLE`/`MAPS_TO_COLUMN`; Standardnamen mit `naming: default` und `alternatives` (snake_case); Namen aus String-Konstanten derselben Datei |

Namen bleiben wie geschrieben und werden ohne Groß-/Kleinschreibung verglichen. Spaltenkanten sind Namenskanten
(`TABELLE.SPALTE`, ohne Tabellenbezug nur `SPALTE` mit `meta.candidates`); das Backend ordnet sie beim Lesen dem
Schema zu (`backend/services/db_schema.py`), DDL vor DCLGEN. Ein Block ohne `END-EXEC` erzeugt keine Spaltenkanten.

Grenzen: Feldzuordnung DCLGEN-Hoststruktur ↔ Spalte (O-403), dynamisches SQL (`PREPARE`/`EXECUTE IMMEDIATE`),
Spalten in Unterabfragen ohne Tabellenbezug bleiben `possible`. Abnahme: `parser/tests/test_dbschema.py`,
`backend/tests/test_db_schema.py`, Eval-Fälle E-C7, E-C8 (CardDemo DB2) und E-J7 (Syncope JPA).

## 6. Job-Scheduler-Exporte

Auftrag vom 11.12.2026; Entscheidung E-23. Ziel: „Wann läuft Programm X?“, „Was hängt davon ab?“ und „Was bleibt
stehen, wenn es abbricht?“ in einem Aufruf, verknüpft mit der indizierten JCL.

Sprache `scheduler` (`parser/scheduler/`), erkannt am **Inhalt** (`scheduler/detect.py`), weil Exporte `.xml`, `.json`,
`.txt`, `.controlm`, `.ca7` oder keine Endung tragen; alternativ `language_paths` im Buildprofil.

| Format | Leser | Geprüft gegen |
|---|---|---|
| Control-M XML (`DEFTABLE`, `FOLDER`/`SMART_FOLDER`, `JOB`, `INCOND`/`OUTCOND`, `ON`/`DO…`) | `controlm.py` | CardDemo `app/scheduler/CardDemo.controlm` |
| Control-M Automation API JSON (`Folder`, `Job:…`, `WaitForEvents`/`AddEvents`, `Flow`) | `controlm.py` | Herstellerdoku |
| IBM Workload Scheduler Composer (`SCHEDULE … : … END`, `FOLLOWS`, Jobdefinitionen mit `SCRIPTNAME`/`DOCOMMAND`) | `iws.py` | Herstellerdoku |
| IWS für z/OS Batch-Loader (`ADSTART`, `ADRUN`, `ADOP`, `ADDEP`) | `iws.py` | Herstellerdoku |
| Automic `uc-export` (`JOBP` mit `task`/`pre`, `JOBS_*`, `JSCH`) | `automic.py` | Herstellerdoku |
| Broadcom CA-7 `LJOB,…,LIST=ALL` (JCL-Member, `TRIGGERED JOBS`, `REQUIREMENTS`) | `ca7.py` | CardDemo `app/scheduler/CardDemo.ca7` |

| Entität | Rolle | Inhalt |
|---|---|---|
| `sched_export` | Container | Datei |
| `sched_flow` | Container | Folder, Jobstream, Application, Workflow, Zeitplan (`kind: schedule`); `meta.schedule` |
| `sched_job` | Routine | `meta.schedule` (Zeitfenster, Tage, Kalender, Laufzyklen), `member`/`library` oder `script`/`command`, `waits_for`, `sets`, `on_failure`, `refs` (Namen, unter denen andere Jobs ihn nennen); Jobdefinitionen ohne Ablauf mit `definition: true` |

| Kante | Bedeutung | Auflösung |
|---|---|---|
| `SCHEDULED_AFTER` | Job/Ablauf → Vorgänger (`via`: `follows`, `condition`, `trigger`, `requirement`, `flow`) | in der Datei, sonst Name mit `predecessor_job`/`predecessor_flow`/`predecessor_operation` |
| `WAITS_FOR` / `SETS_CONDITION` | Control-M-Bedingungen, Automation-API-Events | Name; das Backend verbindet Setzer und Wartende über Exporte hinweg |
| `SUBMITS` | Job → JCL-Member oder Skriptdatei | Name; das Backend sucht `jcl_file`/`jcl_job` bzw. `shell_script` |
| `STARTS` | Automic-Zeitplan → Workflow/Job | in der Datei, sonst Name |

Der Weg zum Code ist sprachneutral (`backend/services/job_schedule.py`): Programm ← `EXECUTES` ← JCL-Schritt ← Member
← `SUBMITS`; Java-Klasse ← `STARTS_JAVA` ← Skript ← `SUBMITS`. Das Beweispaket trägt den Baustein `schedule`
(`when`, `runs`, `after`, `before`, `if_it_fails` mit allen Nachfolgern bis Tiefe 8, `unresolved_after`); die
Ablauf-View zeigt ihn unter „Zeitplan“.

Grenzen: Formate ohne echten Kundenexport sind aus der Herstellerdoku gebaut und müssen am ersten Export geprüft
werden (O-402). Kalenderinhalte (welche Tage ein Kalender meint) werden nicht aufgelöst, nur benannt. Laufzeitdaten
(Historie, tatsächliche Startzeiten) sind nicht Teil der Exporte. Abnahme: `parser/tests/test_scheduler.py`,
`backend/tests/test_job_schedule.py`, Eval-Fälle E-C9 (CA-7) und E-C10 (Control-M).

## 7. BS2000: openUTM, KDCDEF und Prozeduren (E-28)

Was sich ohne Kundenbestand bauen ließ, gebaut aus den Herstellerhandbüchern und an selbst verfassten Fixtures
geprüft (`parser/tests/fixtures/bs2000/`, `parser/tests/test_bs2000.py`). COBOL2000-Programme laufen durch den
vorhandenen COBOL-Parser.

### 7.1 openUTM-Aufrufe im COBOL-Programm (`parser/cobol/kdcs.py`)

`CALL "KDCS" USING KCPAC [bereich]` wird zu denselben Bausteinen wie `EXEC CICS`: `exec_block` mit Dialekt `UTM`,
`exec_operation`, `exec_resource`. Die Operation steht nicht im Aufruf, sondern in den `MOVE`-Anweisungen davor
im selben Paragraphen (`MOVE MGET TO KCOP`, `MOVE "PR" TO KCOM`, `KCRN`, `KCMF`).

| Operation | Ressource aus | Art |
|---|---|---|
| MGET, MPUT, FGET, FPUT, DPUT | `KCMF` | `FORMAT` |
| PEND PR/PA/PS/SP/FC/KP/RE | `KCRN` | `TAC` (Folge-TAC), zusätzlich Kante `STARTS_TAC` |
| FPUT, DPUT, MCOM | `KCRN` | `DESTINATION` (LTERM, asynchroner TAC, Queue) |
| APRO | `KCRN` | `LTAC` |
| GTDA, PTDA | `KCRN` | `TLS` |
| SGET, SPUT, SREL mit GB/US/LB | `KCRN` | `GSSB`, `ULS`, `LSSB` |
| DGET, QCRE, QREL | `KCRN` | `QUEUE` |

Der zweite `USING`-Operand ist der Nachrichten- oder Datenbereich: `READS` bei MPUT, FPUT, DPUT, PTDA, SPUT, LPUT,
`WRITES` bei MGET, FGET, DGET, GTDA, SGET, INFO. Die `CALL`-Kante auf `KDCS` trägt `invocation_kind: utm_kdcs`
und die Operation. `KDCS` und die mitgelieferten Copy-Elemente (`KCOPC`, `KCKBC`, `KCPAC` …) gelten als Systemziel
(`external.category = openutm`) und nicht als Lücke.

Grenze: Wird die Operation in einem anderen Paragraphen gesetzt als der Aufruf (gemeinsamer `KDCS-AUFRUF`-Paragraph
per `PERFORM`), bleibt sie `OTHER`. Dann nennt `operation_candidates` die Operationen, die das Programm überhaupt
setzt. Eine Datenflussanalyse ist das nicht.

### 7.2 KDCDEF-Generierung (`parser/utm/kdcdef.py`, Sprache `kdcdef`)

| Entität | Rolle | Kante |
|---|---|---|
| `kdcdef_file` | Container | `meta.appliname` |
| `utm_tac` | Routine | `CALL` → Programm aus `PROGRAM=`; `meta` mit `type`, `lock`, `admin`, `tacclass`, `compiler` |
| `utm_exit` | Routine | `CALL` → Programm aus `EXIT PROGRAM=…,USAGE=START/SHUT/…` |
| `utm_ltac` | Routine | `meta.lpap`, `meta.rtac` (TAC in der Partneranwendung) |

`DEFAULT <anweisung>` gilt bis zum nächsten `DEFAULT`, `(STD)` setzt zurück. Fortsetzung: Komma am Zeilenende,
`\` oder ein Zeichen in Spalte 72. Kennwörter und Schlüssel werden nicht übernommen. Der Folge-TAC aus 7.1
(`STARTS_TAC`) löst sich über den globalen Resolver auf den `utm_tac` auf. Damit trägt der Index die Kette
Programm → Folge-TAC → Programm. Das openUTM-Administrationsprogramm (`KDCADM`) gilt als Systemziel. Ablauf-View und
Abhängigkeiten folgen `STARTS_TAC` wie einem Aufruf (`backend/api/process.py`, `backend/services/call_flow.py`).

### 7.3 BS2000-Prozeduren und ENTER-Jobs (`parser/jcl/bs2000.py`)

SDF-, SDF-P- und ISP-Kommandos landen in den JCL-Bausteinen (`jcl_job`, `jcl_proc`, `jcl_step`, `jcl_dataset`,
`meta.dialect = "bs2000"`). Ablauf-View, Beweispaket und die Dateizuordnung brauchen dafür keinen eigenen Code. Eine
Datei mit `/LOGON` ist ein Job, sonst eine Prozedur. Ihr Name ist der Dateiname, also z. B. `P.NACHTLAUF`.

| Kommando | Ergebnis |
|---|---|
| `/START-EXECUTABLE-PROGRAM`, `/START-PROGRAM`, `/LOAD-…`, ISP `/EXEC` | Schritt, `EXECUTES` → Element aus `*LIB-ELEM(LIB=…,ELEM=…)`, `*MOD(…)` oder Dateiname; `meta.library` |
| `/START-LMS`, `/START-SORT`, `/START-COBOL2000-COMPILER` … | Schritt mit `execution_kind: utility`; bekannte Werkzeuge als `bs2000_utility` |
| `/CALL-PROCEDURE`, `/INCLUDE-PROCEDURE`, `/ENTER-PROCEDURE`, ISP `/DO` | Schritt, `EXECUTES` → `jcl_proc` |
| `/ENTER-JOB` | Schritt, `EXECUTES` → `jcl_job` |
| `/ADD-FILE-LINK`, `/SET-FILE-LINK`, ISP `/FILE …,LINK=` | Link gilt für die Task; jeder folgende Programmstart bekommt eine Datei-Kante mit `ddname` = Linkname |
| `/REMOVE-FILE-LINK` | Link entfällt ab hier |
| `/ASSIGN-SYSDTA`, `/ASSIGN-SYSLST`, `/ASSIGN-SYSOUT` auf eine Datei | wie ein Link `SYSDTA`, `SYSLST`, `SYSOUT` |
| `/COPY-FILE`, `/CREATE-FILE`, `/DELETE-FILE` … | Datei-Kante am Job oder an der Prozedur |

Über den Linknamen ordnet `core/dataset_assignment.py` die Datei dem `SELECT … ASSIGN TO "linkname"` des
gestarteten Programms zu, wie bei einem DD-Namen. Kommandos und Operanden dürfen wie in SDF abgekürzt sein. Labels
(`/.NAME`), Kommentare in `"…"` und Fortsetzungen mit `-` werden verstanden. `//`-Zeilen sind Anweisungen an das
gestartete Programm und keine JCL. `/IF`, `/SKIP-COMMANDS` und Variablen werden nicht ausgewertet; ein Ziel aus
`&(NAME)` bleibt `dynamic`.

### 7.4 Erkennung der Dateien

LMS-Exporte haben selten sprechende Endungen. KDCDEF (`.kdcdef`, `.kdc`) und Prozeduren (`.sdf`, `.sdfp`, `.enter`
und die JCL-Endungen) werden deshalb auch am Inhalt erkannt, ohne Endung oder mit unbekannter Endung
(`P.NACHTLAUF`, `.txt`). Der Git-Sync liest dafür den Anfang jeder Datei mit unbekannter Endung, außer bei
Formaten, die nie Quelltext sind (`_NO_SNIFF_SUFFIXES` in `parser/connectors/git.py`). Sonst hilft die Zuordnung
`language_paths` je Verzeichnis.

### 7.5 BS2000-Assembler (Dialekt `bs2000`, `parser/assembler/dialects.py`)

ASSEMBH liest dasselbe Spaltenformat und dieselben Befehle wie HLASM; anders sind die Makros. Der Dialekt ist eine
zweite Tabelle, die Engine bleibt gleich. Ohne Vorgabe wählt `detect_dialect` ihn an den Makroaufrufen der Datei
(`ZSTRT`, `@ENTR`, `TERM`, `WROUT`, `FCB`, `BIND` … gegen `DCB`, `GETMAIN`, `LINK` … für HLASM); bei Gleichstand
bleibt es HLASM. Die Wahl steht in `meta.dialect`.

| Konstrukt | Ergebnis |
|---|---|
| `NAME ZSTRT …` (openUTM-Teilprogramm) | `asm_section NAME`: das Teilprogramm aus `PROGRAM`/`TAC` der KDCDEF |
| `NAME @ENTR TYP=M/E/B` (Strukturierte Programmierung) | Abschnitt, wenn noch keiner offen ist, sonst `asm_entry`; `TYP=I/L` bleibt Routine (`meta.procedure_type`) |
| `@PASS NAME=P` / `EXTNAME=P` / `ADDR=F` | `PERFORM` auf die Prozedur der Datei / `CALL P` / `CALL` auf das Programm, dessen Adresse `BIND …,SYMBLAD=F` dort ablegt (`via: load_address`) |
| `BIND SYMBOL=P` | `CALL P`, Art `bind` (dynamisches Laden; trifft COBOL, Assembler und jede Sprache mit `callables`) |
| `ZCALL KDCS,KCPAA[,NB]` | `CALL KDCS` (`external`, openUTM) mit `utm_operation`, `utm_modifier`, `utm_resources`, `message_area`, `area_direction`; Werte aus `MVC KCOP/KCOM/KCRN/KCMF,…` davor in derselben Routine (Literal, KCOPA-Name oder `DC`-Konstante der Datei) |
| `PEND PR/PA/SP/FC/KP/RE` mit KCRN | zusätzlich `STARTS_TAC` → `utm_tac` (Sprachprofil Assembler), `PEND` beendet die Routine |
| `ZCALL UPROG,…` | `CALL UPROG` |
| `TERM`, `ZEND`, `@EXIT`, `RETRN`, `LGOFF`, `EXIT` | Rücksprung (`meta.exits`) |
| `NAME FCB …,LINK=L` | Feld mit `ddname: L` (Gegenstück zu `ADD-FILE-LINK` der Prozedur) |
| `R0`…`R15` ohne `EQU` | Register 0–15, wie sie Makros (`ZSTRT`, Registermakros) definieren |

Systemziele (`external`): Executive Macros `bs2000`, DMS-Makros `bs2000_dms`, `ZSTRT`/`ZCALL`/`ZEND`/`KC…A`
`openutm`, `IT0…` `crte`, `IEDT…` `edt`. Die Makros der Strukturierten Programmierung (`@IF`, `@THEN`, `@BEND` …)
bekommen wie das HLASM-Toolkit keine Kante; `CALL` lädt im BS2000 Overlay-Segmente und ist kein Programmaufruf.
Die Bedeutung der KDCS-Felder teilt sich der Dialekt mit COBOL (`parser/utm/kdcs_ops.py`). Die Ablauf-View beginnt
bei einem Assembler-Abschnitt (wie bei einem COBOL-Programm) mit dessen erster Routine
(`services/call_flow.py::callable_entry_routine`, Sprachprofil) und benennt `ZCALL KDCS` wie den COBOL-Block
(`UTM PEND PR KTOANZ`).

Geprobt mit den öffentlichen Herstellerbeispielen (CRTE-Handbuch: `CALLINTF` → `ILCSINTF` → `BIND` C/COBOL; EDT
Beispiel 5; KDCS für Assembler: `INIT`-Aufruf), außerhalb des Repos. Datenzugriffe (O-395) und die Dateizuordnung
über `FCB LINK=` fehlen wie bei HLASM.

### 7.6 Offen (O-414)

Am ersten echten Bestand zu prüfen: COBOL2000-Eigenheiten über COBOL 85 hinaus, die Schreibweise der KDCDEF beim
Kunden, SDF-P-Prozeduren mit Ablaufsteuerung, Format-Adressierungshilfen (FHS/IFG) als Gegenstück zu BMS,
EBCDIC-Codetabellen EDF03IRV/EDF041 bei ungewandelten Exporten. Ob `ASSIGN TO "literal"` im Kundenbestand ein
Linkname oder ein Dateiname ist, entscheidet, ob die Dateizuordnung greift. Beim Assembler: Makrobibliotheken des
Kunden (eigene Makros statt `ZSTRT`/`@ENTR`), die Dialekterkennung an echten Modulen und ob Programme `BIND` oder
V-Konstanten nutzen. Datenbankzugriffe auf SESAM/SQL und UDS gehören zu O-144.
