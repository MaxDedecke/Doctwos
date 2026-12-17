# Codena — Entscheidungslog

Fachliche/technische Festlegungen, die der Implementierungsplan offen gelassen hat.
Eine Zeile pro Entscheidung, mit Begründung und Fundstelle im Code. Wer eine
Entscheidung revidiert, ändert hier den Eintrag — nicht nur den Code.

| ID | Thema | Entscheidung | Status |
|----|-------|--------------|--------|
| E-1 | Kanten-Nachauflösung | `code_edges.scope_entity_id` eingeführt | umgesetzt |
| E-2 | XREF über Copybook-Grenzen | quellenweiter Feldindex, REPLACING wird mitgeführt | umgesetzt |
| E-3 | Partial Clone vs. Offline | `--filter=blob:none` nur bei erreichbarem Remote | umgesetzt, Repack-Nachlauf unter „Noch zu evaluieren“ dokumentiert |
| E-4 | `sql_block` als Entity-Typ | ja, achter Typ (D-1 aus dem Plan) | umgesetzt |
| E-5 | Login-Sperre bei Redis-Ausfall | zwei Zähler: Redis (Name+IP) und DB (Nutzer), der höhere gilt | umgesetzt |
| E-6 | AP-2/AP-4-Grenze (chunking.py, parse.py-Umfang) | §6.6/§13 verbindlich: chunking.py = AP-4, parse.py = nur `parse_program()` In-Memory, Pass 0-2 = AP-4 | umgesetzt |
| E-7 | GPL-Transitivabhängigkeit `Unidecode` (über `mcp-atlassian`) | MIT-Shim-Paket ersetzt die GPL-Abhängigkeit vollständig (`backend/vendor/unidecode_shim/`) | umgesetzt (08.08.2026) |
| E-8 | Embedding-Batchgröße vs. CPU-only-Timeout (`ollama_client.py`) | Option 3: Sub-Batches + konfigurierbarer Timeout | umgesetzt |
| E-9 | AP-9-Abschluss ohne Kundenzugang | drei Punkte aus dem AP-9-Scope genommen, an Auftraggeber übergeben (siehe unten) | entschieden |
| E-10 | Confluence/Jira-MCP-Anbindung: Cloud-vs-Server/DC-Erkennung | eigene Domain-Suffix-Heuristik statt Import aus `mcp_atlassian.utils` | umgesetzt (08.08.2026) |
| E-11 | Bilderschließung nach O-074 | späterer lokaler Vision-Import; Open-Source-kompatible Lizenz und On-Premise-Betrieb sind Pflicht, Apache-2.0-Mistral-Modelle (z. B. Pixtral) sind Kandidaten | entschieden (06.09.2026), Umsetzung ausstehend |
| E-16 | Lokale LLM-Deployments (Ollama, vLLM, llama.cpp) statt fest verdrahtetem Ollama-Container | Standard-Stack ohne LLM-Container; ein eigener Deployer-Dienst startet Engines auf Anforderung des Admins | umgesetzt (06.10.2026), Offline-Bundle offen; Deployer seit 28.10.2026 nur per Compose-Profil `deployer` |
| E-17 | Mindestmodellklasse | Code-Modell der 30B-Klasse mit Tool-Aufrufen und ≥ 32k Kontext, Referenz `qwen3-coder:30b`; `qwen3:8b` nur Demo | entschieden (18.11.2026), UI-Hinweis und README offen |

---

## E-1 — Programmlokale Kanten dürfen nicht global aufgelöst werden

**Problem.** Der Plan (§5.4/§6.4) löst offene Kanten im Nachlauf-Pass über
`UPDATE code_edges SET dst_entity_id = … WHERE dst_name = code_entities.name` auf.
Das ist für `CALL` richtig (PROGRAM-IDs sind im Bestand eindeutig), aber falsch für
`PERFORM`, `GO TO` und `USES`: Paragraphennamen wie `INIT-PARA` oder Feldnamen wie
`WS-STATUS` existieren in hunderten Programmen. Ein globaler Join verdrahtet den
Call-Graph quer über Programmgrenzen — und zwar still, ohne Fehler.

**Entscheidung.** `code_edges` bekommt `scope_entity_id`: die Entity, innerhalb derer
ein Name aufgelöst werden darf (in der Regel das Programm). Der Nachlauf-Pass ist
zweigeteilt:

- **global** (`scope_entity_id IS NULL`): `CALL`, `COPY` → Auflösung über
  `source_id` + `dst_name`
- **lokal** (`scope_entity_id` gesetzt): `PERFORM`, `GO TO`, `USES`, `DEFINES` →
  Auflösung nur gegen Entities mit demselben `parent`-Baum

Programmlokale Kanten sind damit schon beim Parsen auflösbar und brauchen den
Nachlauf-Pass gar nicht — der bleibt für die echten Cross-Program-Kanten.

**Fundstelle.** `codena_models/database.py::CodeEdge.scope_entity_id`,
Index `ix_code_edges_scope_name`.

---

## E-2 — XREF endet nicht an der Copybook-Grenze

**Problem.** Regel 1 des Plans (§6.1) ist richtig: Copybooks werden nie in den
Programmtext expandiert, sonst verschieben sich alle Zeilennummern. Nur baut
`xref.py` seinen Namensindex aus den `DataItem`s **des Programms** — Felder, die
aus einem Copybook stammen (in COBOL-Beständen die Mehrheit), stehen nicht darin.
F-025 („Verwendungsstellen von Datenfeldern") wäre damit nur halb erfüllt.

**Entscheidung.** Der Namensindex wird quellenweit aufgebaut, nicht programmlokal:

1. Copybooks werden als eigene Entities mit eigenen `data_item`-Kindern geparst
   (Zeilennummern beziehen sich auf die **Copybook**-Datei — dort gehören sie hin).
2. Ein Programm mit `COPY X` erbt für die XREF-Auflösung den Feldindex von `X`,
   ohne dass Text expandiert wird. Die entstehende `USES`-Kante zeigt vom
   Paragraphen (im Programm, mit Programm-Zeilennummer) auf das `data_item`
   (im Copybook, mit Copybook-Zeilennummer). Genau dafür trägt jede Kante
   ihre eigene `src_start_line`.
3. `COPY … REPLACING` wird in `code_edges.meta_json.replacing` mitgeführt; die
   Auflösung wendet die Ersetzung auf die geerbten Feldnamen an, bevor sie matcht.
   Ist die Ersetzung nicht eindeutig anwendbar, bleibt die Kante `unresolved` —
   kein Raten.

**Abschluss.** Der quellenweite Feldindex wird vor dem Parsen der Programme
aufgebaut. Copybooks werden als eigene Entities verarbeitet, verschachtelte
COPYs werden transitiv vererbt, `REPLACING` wird vollständig auf die geerbten
Namen angewendet und `USES`-Ziele werden über Copybook-Pfad und Qualified Name
nachaufgelöst. COPYs in der PROCEDURE DIVISION werden nicht als Datenfelder
vererbt. Das Mengengerüst bleibt für die formale Bestandsabnahme beobachtbar,
ändert aber nicht mehr die fachliche Auflösungslogik.

---

## E-3 — Partial Clone nur, solange der Remote erreichbar ist

**Problem.** §7.2 klont mit `--filter=blob:none`. Ein Partial Clone lädt Blobs erst
beim Zugriff nach — das braucht dauerhaft eine Verbindung zum Git-Server. In einer
abgeschotteten Umgebung (NF-002) oder wenn der Server wegfällt, brechen
Worktree-Operationen ohne offensichtlichen Zusammenhang zur Ursache.

**Entscheidung.** Der Filter wird konfigurierbar statt fest verdrahtet:

- `CODENA_GIT_PARTIAL_CLONE=1` (Default): `--filter=blob:none`, spart bei der
  Erstindexierung eines Monorepos den Großteil des Transfers.
- `CODENA_GIT_PARTIAL_CLONE=0`: vollständiger Blob-Transfer beim Klonen, danach
  ist der Bare-Store autark. Das ist die Einstellung für Deployments, in denen der
  Git-Server nach der Erstindexierung nicht mehr erreichbar ist.

Zusätzlich bleibt nach Abschluss der Erstindexierung optional `git repack -a -d` +
`git fetch --refetch` zum „Auffüllen" als Performance-Evaluation erhalten. Die
Messung ist unter O-006 in `TODO.md` dokumentiert, aber
aktuell kein offener Implementierungsauftrag.

**Stand 02.09.2026.** Der Schalter ist umgesetzt: `CODENA_GIT_PARTIAL_CLONE`
(Default `1`) steuert `--filter=blob:none` in `parser/git_utils.py`
(`ensure_bare_mirror`/`fetch_branch`). Falls der Server den Filter nicht
unterstützt, fällt der Import automatisch auf einen vollständigen Clone/Fetch
zurück. Der optionale Repack-Nachlauf bleibt als Evaluation unter O-006
erhalten und ist aktuell kein Release-Blocker.

**Fundstelle.** `parser/git_utils.py::PARTIAL_CLONE`, `ensure_bare_mirror()`, `fetch_branch()`.

---

## E-4 — `sql_block` ist ein Entity-Typ

Der Plan stellt die Frage in §5.3 (D-1) selbst: F-032 verlangt Kanten
`SQL-Block → Datenfeld (USES)`, eine Kante braucht auf beiden Seiten einen Knoten.

**Entscheidung.** `sql_block` wird als achter Entity-Typ geführt. Er ist nicht
fokussierbar im Sinne von F-067 (kein eigenes Fokus-Objekt im Editor), existiert
aber als Kantenendpunkt und als Kontext-Träger für F-027.

**Fundstelle.** Typ-Kommentar an `CodeEntity.type`.

---

## E-5 — Die Login-Sperre darf nicht an Redis hängen

**Problem.** §11 des Plans schreibt für das Rate-Limit einen „Redis-Zähler pro
(username, IP)" vor. Redis ist in dieser Architektur aber ein Cache-artiger Dienst:
er wird neu gestartet, geflusht, läuft in kleinen Deployments auch mal gar nicht.
Hängt die Sperre allein daran, ist sie mit einem Neustart des Containers aufgehoben —
und wer Passwörter durchprobiert, muss nur warten, bis jemand deployt.

**Entscheidung.** Zwei Zähler, deren höherer Wert gilt:

- **Redis, pro (Benutzername, IP)**, Zeitfenster 15 Minuten. Greift auch für
  *unbekannte* Benutzernamen — sonst bliebe das Durchprobieren von Namen ungebremst,
  und am unterschiedlichen Sperrverhalten wäre ablesbar, welche Konten existieren.
- **DB, pro Nutzer** (`users.failed_login_count` / `users.locked_until`). Dauerhaft,
  überlebt jeden Redis-Neustart, ist die Sperre, die ein Administrator im Users-Tab
  sieht.

Das Entsperren räumt **beide** Seiten ab (`login_throttle.clear_user()`, SCAN über alle
IP-Buckets dieses Namens). Nur die DB-Spalten zu leeren genügt nicht: die Redis-Sperre
liefe unabhängig weiter, der Nutzer bekäme bis zum Ablauf der TTL weiter 423 — und die
Verwaltung meldete „entsperrt". Genau so gefunden bei der Erststart-Abnahme.

Backoff: 5 Fehlversuche frei, ab dem 6. Sperre von 60 s mit Verdopplung je weiterem
Fehlversuch, **gedeckelt bei 1 h**. Der Deckel ist kein Komfort, sondern eine
Sicherheitsentscheidung: ohne ihn wäre ein Konto nach ~20 Versuchen praktisch
dauerhaft gesperrt — ein Denial-of-Service gegen jeden, dessen Benutzernamen man kennt.

Fällt Redis aus, bleibt die DB-Sperre allein wirksam: die Anmeldung wird dadurch nie
unmöglich, aber auch nie ungebremst.

**Fundstelle.** `backend/core/login_throttle.py`, Verwendung in `backend/api/auth.py::login`.

---

## E-6 — Wo AP-2 endet und AP-4 beginnt

**Problem.** Der Plan widerspricht sich an zwei Stellen darüber, was noch zu
AP-2 gehört und was schon AP-4 ist:

1. **`chunking.py` (F-041).** §6.2 (Package-Layout von `parser/cobol/`)
   zeichnet `chunking.py` als eines von elf Modulen direkt neben `sql.py`/
   `xref.py` — liest sich wie Teil des Parsers. §6.6 (Aufwandsschätzung AP-2,
   7,5 PW) listet die AP-2-Teilstücke einzeln auf (`source_format+lexer+
   embedded`, `divisions+procedure`, `data_division+xref`, `copybook`, `sql`,
   `Testkorpus+Golden Files+CI`) — `chunking` fehlt darin. §13 (Arbeitspakete-
   Tabelle) ordnet F-041 explizit **AP-4** zu („Entity-/Kanten-Persistenz +
   Nachauflösung + Retrieval", F-030…032/F-041/F-043), während AP-2 („COBOL-
   Parser + Testkorpus") nur F-020…034 exklusive F-041 trägt.
2. **`parse.py` / Pass 0-2.** §6.4 beschreibt Pass 1 als „pro Datei: parse →
   Entities/Kanten/Chunks **persistieren**" und Pass 2 als DB-`UPDATE` zur
   Kanten-Nachauflösung — beides deckungsgleich mit dem AP-4-Titel „Entity-/
   Kanten-Persistenz + Nachauflösung". §6.3 zeigt dagegen die Parser-Pipeline
   als reine In-Memory-Kette bis `ParseResult { entities[], edges[], chunks[],
   errors[] }` — kein DB-Zugriff im Diagramm. Auch die Signatur
   `parse_program(text, path, copybook_index) -> ParseResult` (§6.2-Kommentar)
   nimmt den Copybook-Index als fertigen Parameter entgegen, baut ihn also
   nicht selbst — Pass 0 (der Repo-weite `*.cpy`-Scan, der diesen Index
   erzeugt) ist damit schon durch die Signatur von `parse_program()`
   entkoppelt.

Punkt 1 fiel erst auf, nachdem `chunking.py` schon gebaut, getestet und
committet war (`fcaaba2`) — der Code selbst ist davon nicht betroffen, aber
„ist AP-2 abgeschlossen?" ließ sich ohne diese Klärung nicht sauber
beantworten.

**Entscheidung.** §6.6/§13 sind die verbindliche Quelle für AP-Grenzen (sie
sind die Aufwands-/Abhängigkeitsplanung; §6.2/§6.4 sind Architektur-Skizzen,
keine Scope-Definition). Damit gilt:

- `chunking.py` zählt zu **AP-4**, wurde aber vorgezogen gebaut, weil es
  ausschließlich von `CobolProgram`/`Paragraph`/`Section` aus `model.py`
  abhängt (keine DB-Anbindung nötig) — reine Reihenfolge-Optimierung, keine
  Scope-Änderung.
- `parse.py` gehört für AP-2 nur mit seiner **In-Memory-Funktion**
  `parse_program(text, path, copybook_index) -> ParseResult` dazu (eine
  Datei, kein DB-Zugriff) — testbar 1:1 gegen die Golden Files aus §6.6.
  Pass 0 (Repo-Scan für den Copybook-Index), Pass 1 (Persistieren) und
  Pass 2 (Nachauflösungs-`UPDATE`) sind **AP-4**-Orchestrierung, die
  `parse_program()` als Baustein aufruft, nicht umgekehrt.

AP-2 ist damit abgeschlossen, sobald `parse_program()` existiert **und** das
Testkorpus-Teilstück aus §6.6 steht (`99_garbage.cbl`, `golden/*.json`,
CI-Job `parser-golden`) — nicht erst mit Pass 0-2/DB-Anbindung.

**Fundstelle.** Der technische Implementierungsplan und die Git-Historie der
früheren Backlog-Datei; die frühere Umsetzungschronik wurde konsolidiert.
Chunking (chunking)" und „Nächste Schritte" tragen einen Verweis hierher.

---

## E-7 — `Unidecode` ist GPL, verstößt gegen die „nur MIT/BSD/Apache-2.0"-Regel

**Problem.** Der AP-9-Lizenzbericht (`docs/OSS-CLEARING.md`) hat gezeigt: das
Paket `mcp-atlassian` (Confluence-/Jira-Konnektor, AP-3/AP-8) zieht
`Unidecode>=1.3.0` als Pflichtabhängigkeit nach — nicht Codena-eigener Code,
aber jedes `pip install -r backend/requirements.txt` installiert es
automatisch mit. Das PyPI-Paket `Unidecode` steht unter GPL-2.0-or-later
(bestätigt über `Unidecode-1.4.0.dist-info/METADATA`, `License: GPL`). Das
ist Copyleft und verstößt gegen CLAUDE.md Architekturprinzip 2 („strikt Open
Source. Nur MIT/BSD/Apache-2.0"). `mcp-atlassian` selbst ist MIT-lizenziert
und unproblematisch — nur diese eine Transitivabhängigkeit ist es nicht.

**Was `Unidecode` innerhalb von `mcp-atlassian` tut:** Transliteration von
Nicht-ASCII-Zeichen (z.B. für Dateinamen/Slugs beim Export von
Confluence-/Jira-Inhalten) — keine Kernfunktion, aber ohne Fork/Patch von
`mcp-atlassian` nicht entfernbar, weil pip die Abhängigkeit erzwingt.

**Optionen (Stand vor der Lösung):**

1. **Bei `mcp-atlassian` bleiben, GPL-Ausnahme akzeptieren.** Rechtlich wäre
   das für ein On-Premise-Produkt, das nicht selbst als abgeleitetes Werk von
   `Unidecode` weitergegeben wird, vermutlich vertretbar (reine
   Laufzeit-Abhängigkeit, kein verlinkter/kompilierter Code) — aber das ist
   eine Rechtsfrage, keine technische, und widerspricht der expliziten
   Auftraggeber-Vorgabe „nur MIT/BSD/Apache-2.0" wörtlich. Braucht Fujitsu/DRV-Freigabe.
2. **`mcp-atlassian` durch eine eigene, schlankere Confluence-/Jira-Anbindung
   ersetzen** (nur die tatsächlich genutzten REST-Endpunkte, `httpx` statt
   der fertigen Bibliothek) — vermeidet die Transitivabhängigkeit komplett,
   kostet aber Implementierungs- und Testaufwand (AP-3/AP-8 müssten die
   Confluence-/Jira-Konnektor-Tests neu gegen die eigene Anbindung fahren).
3. **Confluence-/Jira-Konnektor vorerst deaktivieren/als experimentell
   markieren**, bis Option 1 oder 2 entschieden ist — vermeidet den
   Lizenzverstoß im Auslieferungsumfang, nimmt aber F-011/F-012 aus dem
   Release.
4. **Ein eigenes MIT-Shim-Paket namens `unidecode` unterschieben, statt das
   echte PyPI-Paket zu installieren** — siehe „Entscheidung" unten. Kleiner
   Aufwand als Option 2 (kein Fork von `mcp-atlassian`, keine Neuimplementierung
   des Connectors), löst den Verstoß aber tatsächlich auf statt ihn wie
   Option 1 nur zu akzeptieren.

**Entscheidung (08.08.2026): Option 4 umgesetzt.** Recherche ergab: `Unidecode`
wird innerhalb von `mcp-atlassian` (geprüft gegen den gepinnten Stand
`0.22.1` **und** die aktuellste PyPI-Version `0.23.0` — die Abhängigkeit
besteht dort unverändert fort) an genau einer Stelle benutzt —
`mcp_atlassian/jira/users.py::normalize_text()`, ASCII-Transliteration für
den fuzzy Jira-Assignee-Namensabgleich, sonst nirgends im Paket, auch nicht
in den Confluence-Modulen. Diese eine Funktion wurde als eigenständiges,
MIT-lizenziertes Modul unter `backend/vendor/unidecode_shim/` nachgebaut (nur
Python-Stdlib, `unicodedata`-NFKD-Zerlegung + kleine Tabelle für die
Buchstaben ohne Kompatibilitätszerlegung wie „ł"/„ø"/„đ" — kein Code aus dem
GPL-Original eingesehen oder übernommen). Das Shim-Paket heißt bewusst exakt
`unidecode`, damit `pip` `mcp-atlassian`s `unidecode>=1.3.0`-Anforderung
dagegen auflöst, statt das echte Paket von PyPI zu laden — verifiziert per
isoliertem venv-Test: `pip install` von `mcp-atlassian==0.22.1` neben dem
Shim installiert das echte `Unidecode` nachweislich nicht, `pip-licenses`
meldet danach `unidecode`/MIT statt `Unidecode`/GPL-2.0-or-later, und
`mcp_atlassian.jira.users.normalize_text("Łódź")` liefert weiterhin korrekt
`"lodz"`. **Ergebnis: kein GPL-Code mehr in Abhängigkeitsbaum oder Image,
`mcp-atlassian` selbst bleibt unverändert/upgradebar, kein Fork nötig.**
Details, Fidelity-Trade-off (nur lateinische Diakritika abgedeckt, kein
Kyrillisch/CJK — irrelevant für den DRV-Piloten) und Vorgehen bei künftigen
`mcp-atlassian`-Versionsbumps: `backend/vendor/unidecode_shim/README.md`.
Der `Unidecode`-Eintrag in `scripts/license_exceptions_python.json` wurde
entfernt (nicht mehr nötig — das Shim-Paket erfüllt die normale Allowlist
direkt über `MIT`), CI-Job `licenses` ist damit **grün**, kein Release-Blocker
mehr. Diese Lösung brauchte keine Auftraggeber-Rückmeldung, weil sie den
GPL-Code komplett entfernt statt eine Ausnahme für ihn zu erbitten.

**Fundstelle.** `docs/OSS-CLEARING.md` Abschnitt 1, `scripts/license_exceptions_python.json`,
`backend/vendor/unidecode_shim/`.

---

## E-8 — Embedding-Batchgröße vs. CPU-only-Timeout

**Problem.** Der AP-9-Lasttest mit einem synthetischen Ersatzkorpus (1200
Programme + 250 Copybooks, `scripts/generate_synthetic_cobol_corpus.py`) hat
gezeigt: `ollama_client.get_embeddings_batch()` schickt alle Chunks eines
Dokuments in einem Request, mit einem fest verdrahteten 120-s-Timeout und
3 Retries. Ein Batch von 300 Chunks lief bei CPU-only-`bge-m3` (keine GPU in
dieser Testumgebung, aber auch bei kleineren On-Premise-Kunden ohne GPU
realistisch) in allen drei Versuchen in den Timeout. Ein Batch von 20 Chunks
lief durch, brauchte aber 18,34 s (≈1,1 Chunks/s) — bei einem großen
Copybook/Programm mit entsprechend vielen Chunks reicht auch das nicht immer.
CLAUDE.md verlangt „On-Premise per Default" und „Skalierung by Default" für
100-GB-Bestände — ein Sync, der bei großen Dateien in Timeout-Retry-Schleifen
hängen bleibt statt nur langsamer zu sein, verletzt beides stiller als ein
offensichtlicher Fehler.

**Optionen:**

1. **Batchgröße dynamisch klein halten** (z. B. an Chunk-Anzahl oder
   Zeichensumme gekoppelt, in mehrere Requests aufteilen) — löst das
   Timeout-Problem strukturell, kostet mehr Roundtrips bei kleinen
   Dokumenten.
2. **Timeout großzügiger/konfigurierbar machen** (z. B. über eine
   Umgebungsvariable) — einfacher
   Eingriff, verschiebt das Problem nur (irgendein Dokument ist immer groß
   genug, den neuen Wert wieder zu reißen), macht aber den worst case
   konfigurierbar statt hart zu blockieren.
3. **Beides kombinieren** — sinnvolle Obergrenze für die Batchgröße plus ein
   Timeout, der zur tatsächlich gemessenen CPU-Embedding-Rate passt
   (≈1,1 Chunks/s in dieser Umgebung; variiert mit Kundenhardware).

**Entscheidung.** Option 3 umgesetzt (AP-9-Abschluss): `get_embeddings_batch()`
teilt Texte jetzt selbst in Sub-Batches von maximal `EMBED_BATCH_MAX_CHUNKS`
(Default 20, orientiert an der gemessenen sicheren Größe) auf und ruft für
jeden Sub-Batch einzeln `/api/embed` auf; der bisher fest verdrahtete
120-s-Timeout ist über `EMBED_BATCH_TIMEOUT` konfigurierbar. Beide Werte sind
env-steuerbar (über Docker Compose), damit
sie sich ohne Codeänderung an gemessene Kundenhardware anpassen lassen. Das
ist eine technische Entscheidung innerhalb bestehender Architekturprinzipien
(keine neue Abhängigkeit, keine Kundendaten nötig) — anders als die formale
Lasttest-Abnahme selbst, die einen echten Bestand braucht (siehe O-001 in
`docs/TODO.md`).

**Fundstelle.** `parser/ollama_client.py::get_embeddings_batch`,
`parser/tests/test_ollama_client.py` und die Git-Historie der früheren
Backlog-Datei, Abschnitt „AP-9 — Härtung".

---

## E-9 — AP-9-Abschluss ohne Kundenzugang: was bleibt offen, was wird jetzt gefixt

**Problem.** AP-9 (Härtung) hatte vier offene
Punkte: formale Lasttest-Abnahme am echten DRV-Bestand, BITV-Abnahme,
Farbkontrast-Nachbesserung, Abschlussdokumentation. Drei davon lassen sich in
dieser Session nicht abschließend erledigen — nicht aus technischen Gründen,
sondern weil die dafür nötige Autorität/Datenlage außerhalb des
Implementierungsauftrags liegt:

1. **Formale Lasttest-Abnahme am echten Bestand.** Braucht Zugriff auf
   echte(n) DRV-COBOL-Bestand(e) — liegt nicht vor und kann nicht ad hoc
   beschafft werden (Plan §1.3 Punkt 4, seit AP-2 offen). Der synthetische
   Ersatzkorpus-Lauf (`scripts/generate_synthetic_cobol_corpus.py`, siehe
   synthetische Korpuslauf bleibt der bestmögliche
   Ersatz, ersetzt aber keine Abnahme.
2. **BITV-Abnahme.** Der automatisierte axe-core-Basis-Check (WCAG2A/AA,
   `frontend/e2e/accessibility.spec.ts`) ist fertig und deckt automatisiert
   prüfbare Regeln ab — eine *formale* BITV-Abnahme braucht aber einen vom
   Auftraggeber festgelegten, verbindlichen Prüfumfang (Plan-Risiko R6, NF-012)
   und typischerweise eine akkreditierte Prüfstelle für den manuellen Teil.
   Beides liegt außerhalb dessen, was in dieser Session festgelegt werden kann.
3. **Farbkontrast-Nachbesserung.** Als Design-Entscheidung
   eingestuft: welcher Fujitsu-Markenton wie weit verschoben wird, ohne den
   CI-Look zu brechen, braucht eine Freigabe der Markenverantwortlichen, ist
   nicht aus dem Code oder von einem Implementierungsagenten allein
   ableitbar.

**Was stattdessen jetzt umgesetzt wurde (kein Kundenzugang nötig, rein
technische Entscheidungen innerhalb bestehender Prinzipien):**
- npm-CVE-Fixes im Frontend (`next` 16.2.10→16.2.12, `sharp`-Override auf
  `^0.35.3`, `brace-expansion` über `npm audit fix`) — `npm audit` meldet
  danach 0 Vulnerabilities; TypeScript, Vitest (4/4) und Produktions-Build
  grün.
- E-8 (Embedding-Batchgröße/Timeout) umgesetzt, siehe oben.
- Offene Punkte und Übergabestatus in `docs/TODO.md`
  konsolidiert.

**Entscheidung.** AP-9 gilt damit als für den Implementierungsauftrag
abgeschlossen. Die drei liegen gebliebenen Punkte sind keine Bugs und keine
vergessene Arbeit, sondern strukturell außerhalb dessen, was ohne
Auftraggeber-Zugriff (Kundendaten, formaler Prüfumfang, Markenfreigabe)
erledigt werden kann — sie werden als Übergabepunkte an Fujitsu/DRV
dokumentiert statt den Plan offen zu halten, bis sie irgendwann verfügbar
werden. E-7 (GPL-`Unidecode`) war unabhängig davon ein eigener,
dokumentierter Release-Blocker — inzwischen (08.08.2026) durch das
MIT-Shim-Paket gelöst, siehe oben, keine Auftraggeber-Rückmeldung mehr nötig.

**Fundstelle.** Dieses Entscheidungslog; offene Abnahmen stehen in
`docs/TODO.md`.

## E-10 — Confluence/Jira-MCP-Anbindung: on-prem (Server/Data Center) nachgezogen

**Anlass.** Pilot-Vorbereitung (Confluence on-prem + Bitbucket-COBOL-Repo)
deckte auf: `backend/mcp_client.py`s `init_mcp_clients_for_sources` baute für
Confluence/Jira ausschließlich Cloud-Env-Vars (`*_USERNAME`+`*_API_TOKEN`) und
hängte an jede Confluence-URL bedingungslos `/wiki` an — der Code-Kommentar
sagte das explizit ("Cloud auth only"). `parser/connectors/confluence.py`
(REST-Indexierung) war davon nicht betroffen, war schon on-prem-tauglich.

**Problem.** `mcp-atlassian` unterstützt Server/Data Center längst (eigene
`from_env()`-Logik pro Produkt: `CONFLUENCE_PERSONAL_TOKEN`/
`JIRA_PERSONAL_TOKEN` ohne Username, oder Username+API-Token als Fallback;
kein `/wiki`-Zwang außerhalb von Cloud) — unser eigener Aufrufcode hat das nur
nie genutzt.

**Frage, die eine Entscheidung brauchte:** wie erkennen wir Cloud vs.
Server/DC aus der gespeicherten `KnowledgeSource.url`? Zwei Optionen:

1. `mcp_atlassian.utils.urls.is_atlassian_cloud_url` direkt importieren und
   wiederverwenden — garantiert exakte Übereinstimmung mit dem, was
   `mcp-atlassian` intern selbst entscheidet, aber koppelt uns an ein
   nicht-öffentliches Utility-Modul, das bei einem künftigen Versionsbump
   ohne Vorwarnung umgebaut/entfernt werden könnte.
2. Eigene, kleine Domain-Suffix-Heuristik nachbauen (`*.atlassian.net`,
   `*.jira.com`, `*.jira-dev.com`, `*.atlassian.com`, `api.atlassian.com` =
   Cloud, alles andere = Server/DC) — minimal abweichendes Risiko (verpasst
   z.B. `mcp-atlassian`s IP-/Localhost-Sonderfälle, die für unsere
   Kunden-URLs ohnehin irrelevant sind), aber unabhängig von
   `mcp-atlassian`s Interna.

**Entscheidung.** Option 2. Dieselbe Vorsicht wie beim `unidecode_shim`
(E-7): keine Abhängigkeit von undokumentierten Interna eines Fremdpakets,
wenn eine kleine eigene Implementierung genügt. Verifiziert, dass die
Heuristik in der Praxis mit `mcp-atlassian`s eigener Entscheidung
übereinstimmt: `JiraConfig.from_env()`/`ConfluenceConfig.from_env()` liefern
für dieselben Test-URLs dasselbe `is_cloud`.

**Auth-Präzedenz.** "Kein `username` gesetzt → Token ist ein PAT" — dieselbe
Konvention, die `backend/api/connectors.py::_bitbucket_server_auth` für
Bitbucket Server schon verwendet. Keine Datenmodelländerung nötig
(`KnowledgeSource.username` war schon `nullable=True`).

**Bewusst nicht mitgemacht.** SSL-Verify-Override für selbstsignierte
on-prem-Zertifikate (`CONFLUENCE_SSL_VERIFY`/`JIRA_SSL_VERIFY`, von
`mcp-atlassian` unterstützt) — unbekannt, ob DRVs Confluence-Instanz das
braucht, kein Datenmodellfeld dafür vorhanden. Bei Bedarf als globale
Backend-Env-Var (analog `ALLOW_CLOUD_LLM`) nachziehen, nicht pro
Wissensquelle (Backend soll zustandslos bleiben, CLAUDE.md).

**Fundstelle.** `backend/mcp_client.py` (`_is_atlassian_cloud_url`,
`_atlassian_auth_env`), `backend/tests/test_mcp_client.py`,
`docs/ENTSCHEIDUNGEN.md` E-10.

---

## E-11 — ANTLR4-Grammatik-Runtime für den COBOL-Parser: Ausnahme von Prinzip 3

**Anlass.** Eine zweite Programmiersprache ist beim Kunden konkret absehbar
(nicht mehr rein hypothetisch). Der heutige COBOL-Parser (`parser/cobol/`,
~2.230 Zeilen handgeschrieben) ist strikt COBOL-spezifisch — ein zweiter
handgeschriebener Parser wäre derselbe Aufwand ein zweites Mal. Zusätzlicher
Auslöser für den Zeitpunkt: Das Produkt ist laut Auftraggeber **noch nicht**
produktiv (die "AP-0…AP-9 abgeschlossen"-Dokumente spiegeln nicht den echten
Stand) — das ist der letzte Zeitpunkt, an dem ein Kernumbau des Parsers ohne
Blast-Radius auf echte Kundendaten/Deep-Links möglich ist.

**Problem.** CLAUDE.md Architekturprinzip 3 schließt ANTLR-/tree-sitter-
Runtimes explizit aus ("OSS-Clearing-Aufwand, Offline-Bundle-Aufwand,
Betriebsrisiko — bei null Anforderungsnutzen") und die frühere
Abschlussdokumentation bestätigte das als erfüllt. Die Prämisse "null
Anforderungsnutzen" gilt nicht mehr.

**Abgrenzung zum tree-sitter-Präzedenzfall.** `tree-sitter` lag bereits einmal
ungenutzt in `parser/requirements.txt` und wurde als Tech-Debt wieder entfernt
— Runtime importiert, aber nie von einem
Visitor/Consumer genutzt. Dieser Fehler wird hier nicht wiederholt: der
zugehörige Spike (Phase 1, siehe unten) muss vor einem Go belegen, dass ein
Visitor die Grammatik-Ausgabe aktiv in `ParseResult` überführt, nicht nur eine
Bibliothek auf Vorrat importiert.

**Entscheidung.** Prinzip 3 gilt für den Sprachparser-Fall als punktuell außer
Kraft gesetzt, unter drei Bedingungen:

1. Nur `antlr4-python3-runtime` (reines Python, kein JRE) kommt ins
   Laufzeit-Image — der ANTLR-Codegenerator (Java) läuft ausschließlich zur
   Entwicklungszeit, generierte `.py`-Dateien werden wie normaler Code
   committet.
2. Ein Visitor überführt die Grammatik-Ausgabe aktiv in `ParseResult`, keine
   Importierung auf Vorrat.
3. Die Lizenz der bezogenen Grammatik selbst (nicht nur der Pip-Runtime) wird
   separat geprüft und in `docs/OSS-CLEARING.md` dokumentiert.

Umgesetzt zunächst als isolierter Spike (`parser/spikes/antlr_cobol/`, siehe
Plan „Spike: ANTLR4-Migration des COBOL-Parsers"), der nichts Produktives
anfasst. Vollmigration und Zweitsprache brauchen ein separates, explizites Go
auf Basis der Spike-Ergebnisse (Go/No-Go-Kriterien dort dokumentiert). Bei
No-Go: Ergebnis als Ergänzung zu diesem Eintrag festhalten, CLAUDE.md
Prinzip 3 bleibt/wird wieder uneingeschränkt formuliert.

**Fundstelle.** CLAUDE.md Architekturprinzip 3; historischer Spike-Bericht:
`git show 2d0a96706158f69a030c5b83c619c70cd108466b:parser/spikes/antlr_cobol/README.md`.

**Nachtrag Phase 3 (11.08.2026): umgesetzt, ohne Engine-Flag.** Der
ursprünglich skizzierte Parallelbetrieb mit Feature-Flag
(`CODENA_COBOL_PARSER_ENGINE=legacy|antlr`) wurde bewusst **nicht** gebaut:
das Produkt läuft noch nicht produktiv (siehe „Anlass" oben), es gibt keinen
Blast-Radius auf echte Kundendaten, den ein schrittweiser Rollout schützen
müsste. Ein dauerhafter Flag, der mangels Produktivbetrieb nie umgelegt
würde, wäre exakt das Muster, das dieser Eintrag selbst als Fehler benennt
(tree-sitter-Präzedenzfall — importiert, aber nie aktiv genutzt). Stattdessen
direkter Ersatz: `parser/cobol/divisions.py` und `parser/cobol/
data_division.py` laufen jetzt vollständig über einen ANTLR-Parse-Tree
(`parser/cobol/antlr_bridge.py`, generierte Grammatik unter `parser/cobol/
_antlr/`) statt über den handgeschriebenen Token-Scan. `lexer.py`,
`procedure.py`, `copybook.py`, `xref.py`, `sql.py`, `chunking.py`,
`embedded.py`, `source_format.py`, `model.py` blieben unverändert — sie
arbeiten weiterhin auf dem (unveränderten) flachen Token-Strom bzw. reiner
Geschäftslogik, unabhängig von der Grammatik. Alle 115 vorbestehenden
COBOL-Tests inkl. aller 12 Golden Files sind unverändert grün (Verhaltens-
parität, keine Golden-Neugenerierung nötig). `antlr4-python3-runtime` ist
jetzt regulärer Bestandteil von `parser/requirements.txt`
(docs/OSS-CLEARING.md Abschnitt 6). Die im Spike identifizierten Auflagen
sind umgesetzt: `PredictionMode.SLL` (`antlr_bridge.build_tree()`) und ein
Worker-Warmup beim Start jedes Celery-Prozesses (`worker.py::
_warmup_antlr_cobol_parser`, `cobol/antlr_bridge.py::warmup()`), damit der
einmalige ANTLR-Full-Context-Fallback nicht die erste echte Anfrage
verzögert. COPY- und EXEC-Block-Maskierung für die Grammatik (`antlr_bridge.
mask_for_grammar()`) sind der im Spike vorhergesagte kleine Zusatzschritt.
Phase 4 (Zweitsprache) bleibt unbeauftragt.

**Nachtrag O-065 (06.09.2026):** Der historische Spike wurde aus dem
aktuellen Arbeitsbaum entfernt. Analyse, Vergleichsskript und generierte
Duplikate bleiben über die Git-Historie am oben genannten Commit abrufbar.
Die weiterhin benötigten Grammatikquellen und der MIT-Lizenztext wurden
byte-identisch nach `parser/cobol/grammar/` verschoben; dort steht auch die
Anleitung zur Neugenerierung mit ANTLR 4.13.2. Der produktive Parser unter
`parser/cobol/_antlr/` bleibt unverändert.

---

## E-12 — OIDC/SSO als zweiter Anmeldeweg (O-041)

**Problem.** Der lokale Passwort-Login (F-001) ist für Konzernkunden im
Fujitsu/DRV-Format kein tragfähiger Endzustand: sie erwarten Anmeldung über
ihren eigenen Identity Provider (Keycloak, Entra ID, Okta, ...), nicht ein
zweites, separat zu pflegendes Nutzerverzeichnis. `docs/deployment-
customer.md` beschrieb einen solchen OIDC-Login bereits, bevor der Code dafür
existierte — dieser Nachtrag löst diesen Widerspruch auf, statt ihn zu
korrigieren.

**Entscheidung.** OpenID-Connect-Authorization-Code-Flow als **zweiter**
Provisioning-Pfad neben dem lokalen (core/users.py-Docstring sah diesen Zweig
von Anfang an vor), aktiv nur wenn `OIDC_ISSUER`/`OIDC_CLIENT_ID`/
`OIDC_CLIENT_SECRET` alle drei gesetzt sind (`core/config.py::oidc_enabled()`).
Vier Teilentscheidungen dabei:

1. **State/Nonce über eine eigene signierte Cookie, kein Server-Session-
   Speicher.** Bleibt konsistent mit "Backend bleibt zustandslos" (CLAUDE.md
   Regel 3) und braucht keine neue Infrastruktur (Redis wird hierfür bewusst
   nicht verwendet — dieselbe Begründung wie E-5: was an einem Cache-artigen
   Dienst hängt, darf kein Sicherheitsmechanismus mit harten Garantien sein;
   hier reicht die 10-Minuten-Cookie aber ohnehin aus, ein Restart mitten in
   einem einzelnen Login-Vorgang ist tolerierbar).
2. **Matching ausschließlich über den `sub`-Claim, kein automatisches
   Verknüpfen über die E-Mail-Adresse** mit einem bestehenden lokalen Konto.
   `sub` ist laut OIDC-Spezifikation stabil und pro IdP eindeutig; die
   E-Mail-Adresse kann sich ändern oder (bei manchen IdP-Konfigurationen)
   wiederverwendet werden — ein zu riskanter Schlüssel für eine
   Kontoverknüpfung, die im Erfolgsfall vollen Zugriff auf ein bestehendes
   Konto gibt. Ein Nutzer mit bereits bestehendem lokalen Konto bekommt beim
   ersten SSO-Login ein zweites, separates Konto; explizites Zusammenführen
   ist nicht umgesetzt (kein aktueller Bedarf; O-041 ist abgeschlossen und in
   der Git-Historie der früheren Backlog-Datei dokumentiert).
3. **`password_hash` wird nullable statt eines zufälligen, nie ausgegebenen
   Hash-Werts.** Deutlicher im Datenmodell sichtbar ("dieses Konto hat kein
   lokales Passwort") als ein Hash, der nie verifizieren soll, und spart eine
   unnötige Argon2-Berechnung pro SSO-Login. `POST /auth/login` und
   `/auth/change-password` prüfen explizit auf `None`, bevor sie überhaupt
   `verify_password()` aufrufen (sonst Crash statt sauberem 401/400).
4. **Rollen kommen weiterhin aus Codena selbst, nicht aus IdP-Gruppen-Claims.**
   Gruppen-/Rollenbenennung unterscheidet sich stark zwischen Keycloak/Entra
   ID/Okta — ein generisches Mapping wäre Rätselraten ohne einen konkreten
   Kunden-IdP vor Augen. Ein per SSO neu angelegter Nutzer bekommt die
   Default-Rolle `user`; ein Administrator stuft bei Bedarf über die
   bestehende Nutzerverwaltung hoch, genau wie bei einem lokal angelegten
   Konto.

Zusätzlich (Sicherheitsentscheidung, kein Streitpunkt): `POST
/users/{id}/reset-password` lehnt SSO-Konten ab (400) — ein dort gesetztes
lokales Passwort wäre ein Weg an der Kunden-IdP-Anmeldung vorbei und würde
genau die Zusicherung unterlaufen, die SSO dem Kunden gibt.

**Testbarkeit ohne echten Kunden-IdP.** Unit-/Komponententests mocken
Discovery-, Token- und JWKS-Endpunkte (httpx) und signieren eigene Test-
ID-Tokens; sie decken die Protokoll- und Provisioning-Logik vollständig ab,
ohne einen echten IdP zu brauchen (`backend/tests/test_oidc.py`).

**Fundstelle.** `backend/core/oidc.py`, `backend/core/config.py::oidc_enabled()`,
`backend/core/users.py::create_oidc_user`/`get_by_oidc_subject`,
`backend/api/auth.py::oidc_login`/`oidc_callback`, Migration
`0007_user_oidc_subject`.

---

## E-13 — Vier Arbeitsansichten für belegtes Codeverständnis (O-290)

**Anlass.** Die bisherigen Bezeichnungen „Graph“, „Graph View“ und „Call
Graph“ vermischen technische Abhängigkeiten, einen fachlich nachvollziehbaren
Ablauf, Dokumentationsbeziehungen und Auswirkungsanalyse. Das verleitet dazu,
aus einer statischen Kante eine Laufzeitreihenfolge abzuleiten oder eine
technische Detailansicht als Wissensübersicht zu verwenden.

**Entscheidung.** Codena hat für den ersten Produktschnitt vier getrennte
Arbeitsansichten. Jede Aktion gehört genau einer dieser Ansichten und beantwortet
deren Nutzerfrage:

| Ansicht | Verbindliche Nutzerfrage | Inhalt und Grenze |
|---|---|---|
| **Structure View** | „Wie ist dieses System aufgebaut und wer ist wofür zuständig?“ | Hierarchie, Dateien, Module, Typen und technische Strukturbeziehungen. Sie behauptet keinen Ablauf und keine Änderungswirkung. |
| **Process View** | „Wie kann dieser Ablauf ab diesem Einstiegspunkt nachvollzogen werden?“ | Gerichtete, begrenzte Schritte und Übergänge mit Quelle, Locator und Sicherheit. Eine statische Abhängigkeit wird nur dann als Schritt gezeigt, wenn die Process-Projektion dies begründet; Unsicherheit und fehlende Auflösung bleiben sichtbar. |
| **Impact View** | „Welche belegten Bereiche sollte ich für dieses Änderungsvorhaben untersuchen?“ | Begrenztes Impact-Paket aus Code, Datenzugriffen, Prozessen, Regeln, Tests, Dokumenten und offenen Analysegrenzen. Technische Nähe ist kein Beweis einer tatsächlichen Auswirkung. |
| **Knowledge Graph** | „Was hängt fachlich zusammen, wo ist es dokumentiert und welchen Prüfstatus hat das Wissen?“ | Code-, Dokument- und Wissensbeziehungen mit Fundstelle und Prüfstatus. Technische Codekanten erscheinen dabei nur zusammengefasst als `code_dependency`; die Detailtraversierung gehört nicht hierher. |

Code und Dokumentansicht sind keine fünfte Graphansicht: Sie prüfen die Belege
der vier Arbeitsansichten. Der Chat erklärt, schlägt Navigation vor und erzeugt
nur eine ausdrücklich bestätigte Ansichtsaktion; er besitzt keinen eigenen
Graphzustand.

**Interaktionsvertrag.** Eine Node-Auswahl in der Process View markiert den
Schritt und darf die zugehörige Fundstelle öffnen. Sie ersetzt weder die
Process-Wurzel noch ordnet sie das bereits geladene Layout neu. Ausschließlich
die ausdrücklich beschriftete Aktion **„Ab hier untersuchen“** lädt eine neue
Process-Projektion. Die technische Panel-ID `callgraph` und die vorhandenen
`/callgraph/*`-Endpunkte bleiben bis zur kompatiblen Migration in O-292/O-296
intern bestehen; sie sind keine Produktbezeichnung.

**UI-Textinventar und Umbenennungen.** Die folgende Liste ordnet alle heute
sichtbaren Graph-, Chat- und Navigationsaktionen zu. Sie dokumentiert den
jeweiligen Ist-Text und die für O-296 verbindliche Zielbezeichnung; technische
Schlüssel bleiben für gespeicherte Workspace-Layouts und Chat-Ereignisse
kompatibel.

| Fundstelle / bisheriger Schlüssel | Aktion | Ansicht | Ist-Text → Ziel bei O-296 |
|---|---|---|---|
| `page.viewTypes.graph` | Ansicht hinzufügen | Knowledge Graph | „Wissensnetz (Graph)“ → „Knowledge Graph“ |
| `page.viewTypes.callgraph` | Ansicht hinzufügen | Process View | „Call-Graph“ → „Process View“ |
| `sidebar.knowledgeGraphTitle`, `splitPane.viewInGraphTitle`, `splitPane.knowledgeGraphHeading` | Wissensgraph öffnen bzw. fokussieren | Knowledge Graph | „Wissensgraph“ bleibt; „Im Wissensgraph anzeigen“ bleibt |
| `CallGraphView`, `callGraphView.*` | begrenzten Code-/Ablauffokus laden, Filter, Zoom und Export | Process View | „Call-Graph“ / „Agenten-Ablauf“ → einheitlich „Process View“ / „Ablauf“ |
| `chatView.callGraphPrompt`, `callGraphOpenButton`, `callGraphReopen`, `callGraphOpened` | Chat schlägt einen Ablauf vor; Nutzer öffnet oder verwirft ihn | Process View | „Call Graph View“ / „Call-Graph“ → „Process View“ |
| `chatView.changeImpact*` | Chat zeigt ein Change-Impact-Ergebnis oder öffnet es | Impact View | „Auswirkungsanalyse“ und „Betroffenengraph“ → „Impact View“; die Grenzen statischer Analyse bleiben im Text |
| `useWorkspaceLayout.ts`, `CallGraphView.onNodeClick` | Schritt auswählen und Quellstelle öffnen | Process View | keine neue Produktbezeichnung; Auswahl ändert die Wurzel nicht |
| `app/page.tsx::openCallGraph`, `ChatView`-`view_action` | explizit einen Ablauffokus als Panel öffnen | Process View | Aktion wird bei O-296 als „Ablauf untersuchen“ sichtbar; internes Ereignis `callgraph` bleibt migrationskompatibel |
| `GlobalSearch`, `SplitPaneWorkspace` und `PanelContentRenderer` | Auswahl, Code-/Dokumentfundstelle oder Wissensgraph öffnen | Structure View bzw. Knowledge Graph | Struktur-/Fundstellen-Navigation bleibt Structure/Code-Dokument-Prüfung; nur die Wissensbeziehung öffnet den Knowledge Graph |

Der alte Ausdruck **„Graph View“** wird nicht mehr als fachliche Bezeichnung
verwendet: Er wird je nach Kontext zu **Knowledge Graph** oder **Process View**
aufgelöst. „Call Graph“ ist bis O-296 ausschließlich ein technischer
Kompatibilitätsname. Eine spätere API- oder Komponenten-Umbenennung darf die
gespeicherten IDs und Chat-Events erst nach einer kompatiblen Migration ändern.

**Abnahme O-290 (21.09.2026).** Nutzerfragen, Grenzen, Klickvertrag und die
vollständige Inventarisierung der bestehenden Graph-, Chat- und
Navigationsaktionen sind hier verbindlich festgelegt. O-291 und O-292 dürfen
nun den Process-Vertrag und die begrenzte Backend-Projektion implementieren;
O-296 setzt die angegebenen sichtbaren Umbenennungen um.

## E-14 — Erkenntnisstatus nur im Evidenzmodus; kein PR-/MR-Connector ohne Pilotbedarf (O-276, O-274)

**Entscheidung vom 05.10.2026 (Vorschlag der Entwicklung, vom Auftraggeber zur Bearbeitung übergeben; jederzeit revidierbar).**

1. **O-276 – Provenienz und „Als Erkenntnis speichern“ bleiben auf den Evidenzmodus beschränkt.** Nur dort sind Quellen gelesen, Zeilen und Kanten validiert (O-318) und Zitate geprüft. Eine Antwort des normalen Chats hat keinen Beleg-Snapshot; ein Status oder ein Speichern-Knopf an ihr würde eine Prüfung suggerieren, die nicht stattgefunden hat. Erkenntnisstatus (`draft`, `verified`, `outdated`), Widerspruch und Prüfliste sind in den Ansichten und der Prüfansicht (O-272, O-302, O-303) abgenommen. Wer eine Chatantwort als Erkenntnis sichern will, wechselt in den Evidenzmodus.
2. **O-274 – kein GitHub-/GitLab-Connector für PR-/MR-Diskussionen auf Vorrat.** ADRs, die als Markdown im Repository liegen, werden bereits mit Quelle, Revision und Zeilen indexiert. PR-/MR-Diskussionen brauchen API-Zugang, Rechtemodell, Löschung und Prüfstatus je Beitrag und sind damit ein eigener Connector. Das ist an den Zielkundenbedarf gebunden (siehe O-045 bis O-049) und wird erst gebaut, wenn ein Pilot ihn bestätigt.

**Wann neu entscheiden:** Ein Pilot nennt PR-/MR-Diskussionen als Wissensquelle, oder Nutzer verlangen den Status an normalen Chatantworten.

## E-15 — Parser-Vertrag für das sprachneutrale Beweispaket (MCP-Ziel O(1))

**Entscheidung vom 05.10.2026.** Das Beweispaket des MCP-Servers (`answer_context`) soll typische Agentenfragen in einem
Aufruf beantworten. Seine Bausteine (`services/evidence.py`: Einbindungen, Kontrollfluss, Datenherkunft) sind
sprachneutral; sie lesen nur Rollen aus `codena_models/language_profile.py` und die Angaben, die der Parser liefert. **Fehlt dem
Server eine Angabe, wird der Parser erweitert** – nicht im Server geraten und nicht mit Zeilennähe überbrückt.

**Was ein Sprachparser liefern muss**

1. **Entitätstypen mit Rolle.** Jeder Typ ist Container (Programm, Klasse, Job), Routine (Absatz, Methode, Step) oder
   Datenelement (Feld, Variable, Parameter, Dataset). Die Zuordnung steht im `LanguageProfile`.
2. **Kantentypen mit Rolle.** Kontrollfluss (`PERFORM`, `CALL`, `GOTO`, `CALLS`, `EXECUTES`) und Einbindung (`COPY`,
   `INCLUDES`, `IMPORTS`, `EXTENDS`, `IMPLEMENTS`), jeweils mit `resolution` (`resolved`, `unresolved`) und, wo der Index
   ein Systemziel belegt, `meta.external = {category, kind}` (O-375/O-377). Jede Kante trägt Quelldatei und Zeile.
3. **Datenzugriffe mit Anweisungsbezug.** `READS`/`WRITES` zwischen Routinen und Datenelementen. Die Struktur einer
   Anweisung (Ziel, Quellen, Operation) kommt in einer von zwei Formen:
   a. **Kantenmetadaten** `operation`, `operand_role` (`target`, `source`, `result`) an `READS`/`WRITES` (COBOL:
      `MOVE`, `COMPUTE`, `UNSTRING`, …); der Server findet die Operanden einer Anweisung neben der Schreibkante. Trägt
      die Kante zusätzlich `statement_line` (Assembler: `MVC`, `ZAP`, `AP` …), gehören genau die Lesekanten mit derselben
      Zeile zur Anweisung.
   b. **Tabelle `meta.data_flow` an der Routine** (Java): je Anweisung `{line, end_line, operation, target, sources, text}`;
      `target` und `sources[]` tragen `kind` (`field`, `local_variable`, `parameter`, `call`, `new`, `literal`, …), `name`
      und, wo auflösbar, `qualified_name` (Namen werden über die lexikalische Sichtbarkeit aufgelöst, `java/variables.py`).
      Aufrufkanten tragen zusätzlich `argument_expressions` und `argument_refs` (die exakte Datenentität bei einfachen
      Argumenten); damit führt die Herkunft eines Parameters zu den Aufrufern.
   Eine Routine mit Tabelle wird über (b) gelesen, jede andere über (a); der Server nennt keine Sprache.
4. **Begrenzung.** Tabellen und Listen sind klein (Java: höchstens 80 Anweisungen je Routine, 8 Quellen je Anweisung,
   160 Zeichen Text), damit der Index nicht aufquillt.
5. **Kontrollpfad an Daten und eingebetteten Anweisungen.** `meta.control_path` steht auch an Datenzugriffen; die Operanden
   einer Bedingung stehen vor ihr, nicht in ihr. Eingebettete Anweisungen (COBOL: `EXEC CICS`, `EXEC SQL`) hängen über eine
   `CONTAINS`-Kante mit diesem Pfad an ihrer Routine, damit der Ablauf sie ohne Zeilennähe findet.
   Wie ein Lauf endet oder weitergeht, steht an der Routine: `meta.exits` (`statement`, `line`, `control_path`) und
   `meta.falls_through` (`paragraph`, `certain`). Beides hat bewusst keine Kante: Es gibt kein Ziel im Index bzw. es gilt nur,
   wenn man nicht per Aufruf in die Routine kam.
6. **Parserversion anheben**, wenn sich Entitäten oder Kanten ändern, damit der nächste Sync neu parst
   (`parser/core/registry.py`). Golden-Dateien (`parser/tests/java_corpus/golden`) werden mit
   `parser/tests/update_java_goldens.py` neu erzeugt und im Diff geprüft.

**Eine neue Sprache anschließen**: Eintrag im `LanguageProfile`, Parser nach diesem Vertrag, je ein Unit-Test pro
Baustein, Eval-Fälle (`backend/tests/fixtures/eval_search_cases.json`, `eval_chat_cases.json`). Servercode ändert sich nicht.

**Grenzen (bewusst):** Die Datenherkunft ist ein Indexbeleg je Anweisung und kein pfadsensitiver Laufzeitfluss; Aufrufe
(`call`) und Erzeugungen (`new`) beenden die Kette, Rückgabewerte fremder Methoden werden nicht verfolgt. Konstruktor-
Parameter folgen den Aufrufern noch nicht (`INSTANTIATES` trägt `argument_refs`, wird aber nicht zu Konstruktoren aufgelöst).

---

## E-16 — Lokale LLM-Deployments über einen Deployer-Dienst (Ollama, vLLM, llama.cpp)

**Problem.** Der Standard-Stack brachte einen fest verdrahteten Ollama-Container mit; andere Engines
(vLLM, llama.cpp) ließen sich nur als Remote-Profil auf fremden Hosts hinterlegen. Wer lokal vLLM oder
llama.cpp betreiben wollte, musste Compose-Dateien selbst ändern.

**Entscheidung.**

1. **Kein LLM-Container im Standard-Stack.** `ollama` hängt jetzt am Compose-Profil `local-ollama`
   (Legacy, mit `LEGACY_OLLAMA_SERVICE=true`). Ohne Umgebungs-Endpunkt legt der erste Start weder ein
   LLM- noch ein Embedding-Profil an; `ensure_profiles` liefert dann eine leere Liste. Chat und
   Indizierung melden in dem Zustand „Kein LLM-/Embedding-Profil eingerichtet“ statt eine Verbindung zu
   einem nicht vorhandenen Dienst zu versuchen. Das erste angelegte Profil wird sofort aktiv.
2. **Eigener Deployer-Dienst (`deployer/`).** Einzige Komponente mit Docker-Socket; das Backend hat
   keinen Docker-Zugriff. Erreichbar nur im Compose-Netzwerk (kein veröffentlichter Port) und nur mit
   `DEPLOYER_TOKEN`. Er startet ausschließlich Container aus festen Engine-Definitionen
   (`deployer/engines.py`): feste Images (per Umgebungsvariable je Kunde festschreibbar), strukturierte
   Parameter statt freier Kommandozeilen (Modellkennung per Regex geprüft, Tool-Parser aus einer
   Liste), nur das Modellvolume `codena_llm_models` als Mount, kein Privileged-Modus, kein Host-Netzwerk,
   GPU nur über `device_requests`, Log-Rotation. Verwaltet wird nur, was das Label `codena.deployment`
   trägt.
3. **Profil und Container gehören zusammen.** `POST /llm-deployments` startet den Container und legt das
   Profil an (`kind=local`, Spalte `deployment_name`); schlägt das Profil fehl, wird der Container wieder
   entfernt, und das Löschen eines Profils entfernt den Container. Lokale Profile dürfen nur auf
   Deployer-Container (`http://codena-llm-…`) oder den Legacy-Dienst zeigen, nie auf beliebige URLs.
4. **Embeddings genauso.** Embedding-Profile bekommen dieselbe Funktion (llama.cpp mit `--embedding`,
   vLLM mit `--task embed`, Ollama). Die Datenbank erwartet weiter 1024 Dimensionen.
5. **Remote bleibt gleichwertig.** Ollama, OpenAI-kompatibel, vLLM und llama.cpp lassen sich auch auf
   anderen Maschinen als Remote-Profil eintragen (Oberfläche ergänzt um llama.cpp).

**Abgrenzung / bekannte Lücken.** Das Offline-Bundle (`docker-compose.offline.yml`,
`scripts/build-offline-bundle.sh`) liefert weiter den Legacy-Ollama mit; Engine-Images und Modelle für den
Deployer im luftdichten Betrieb sind ein Folgeschritt. Der Docker-Socket im Deployer ist root-äquivalent
auf dem Host; die Begrenzung liegt in der schmalen API und dem Token, nicht in einer Sandbox. Images
sind standardmäßig nicht per Digest festgeschrieben (`VLLM_IMAGE`, `LLAMACPP_IMAGE`,
`LLAMACPP_CUDA_IMAGE`, `OLLAMA_IMAGE`).

**Fundstellen.** `deployer/`, `backend/api/system.py` (`/llm-deployments`),
`backend/services/deployer_client.py`, `backend/services/ai_settings.py`,
`frontend/components/settings/tabs/AiSettingsTab.tsx`, `LocalDeploymentForm.tsx`.

## Erkenntnisse in Retrieval und Wissensgraph (28.10.2026)

Beleg-Snapshots sind in der Erkenntnisansicht und an Erkenntnisknoten aufklappbar.
Die Graphübersicht nimmt bis zu 1.000 Erkenntnisse pro Abfrage auf, zeigt alle Prüfstatus
und verbindet auflösbare Code-/Dateibelege
mit ihren Ressourcen im selben Projekt. Nicht auflösbare Belege bleiben im Snapshot sichtbar.
Erkenntnisse ohne auflösbare Verbindung bleiben auch ohne den Filter für isolierte Knoten sichtbar.

Das Chat-Retrieval ergänzt für das ausdrücklich gewählte und berechtigte Projekt
maximal fünf freigegebene, nicht als veraltet markierte Erkenntnisse mit Belegen.
Die Auswahl erfolgt per Texttreffer auf Fragebegriffe (maximal zwölf Begriffe),
mit einem Budget von 8.000 Zeichen; es gibt dafür keinen zusätzlichen Vektorindex.
Entwürfe und veraltete Erkenntnisse werden ausgeschlossen. Der Kontext kennzeichnet
Erkenntnisse als geprüfte Aussagen mit Provenienz, nicht als unabhängigen Codebeweis.
Ohne gewähltes Projekt erfolgt keine Erkenntnisbeimischung. MCP-Werkzeuge verwenden
weiter ihre bisherigen Beweispakete.

Die Übersicht reserviert vor Kantenabdeckung und Fokusauswahl mindestens einen
Vertreter jeder vorhandenen Knotenart, soweit das harte Knotenlimit das zulässt.
Erkenntnisse bleiben auch im Frontend ohne auflösbare Kante sichtbar; der
Erkenntnisfilter kann sie weiterhin ausdrücklich ausblenden.

Validierung am 28.10.2026: 737 Backend-, 733 Parser- und 955 Frontend-Tests bestanden
(jeweils getrennte Testumgebung; 2 Backend- und 5 Parser-Tests übersprungen).
Die laufende Graph-API liefert die vorhandene freigegebene Erkenntnis mit Belegkanten
zur Java-Datei und zum Jira-Ticket. TypeScript, Python-Lint/-Format, Modellabgleich
und Design-Token-Prüfung bestehen. Der bestehende Referenzen-Menü-Test erhält einen
`matchMedia`-Mock. Die Jira-Originalansicht übernimmt aufgelöste Design-Tokens in ihr
isoliertes Dokument und aktualisiert sie nach einem Theme-Wechsel; ihre HTML-Helfer
liegen in `frontend/lib/webDocumentHtml.ts`.

Projekt-Admins und globale Admins dürfen Erkenntnisse in jedem Prüfstatus endgültig
löschen, auch freigegebene oder veraltete Aussagen. Die Erkenntnisansicht verlangt
vorher eine Bestätigung. `DELETE /projects/{project_id}/insights/{insight_id}` prüft
Projektsichtbarkeit und Admin-Rolle und bindet die Erkenntnis an das angegebene
Projekt. Originalquellen bleiben erhalten; folgende Graph- und Retrieval-Abfragen
enthalten die gelöschte Erkenntnis nicht mehr. Die automatische Markierung als
veraltet bei Quellenänderungen bleibt bestehen.

Im Chat tragen abgerufene Erkenntnisse einen Zitiermarker `[Insight:<ID>]`.
Nur im aktuellen Kontext enthaltene und in der Antwort ausdrücklich zitierte
Erkenntnisse erscheinen unter „Referenzierte Quellen“ (Standard-RAG und Agent).
Titel, Aussage und Beleg-Snapshot werden zusammen mit der Antwort gespeichert;
die Quellenkarte zeigt diesen damaligen Stand und öffnet die Originalbelege.
Erkenntnisse gelten dabei als fachlich freigegebene Aussagen, nicht als zusätzlich
geprüfter Codebeweis. Bestehende Antworten erhalten keine nachträglich geratenen
Erkenntnisreferenzen. Entwürfe, veraltete und gelöschte Erkenntnisse bleiben für
neue Retrieval-Abfragen ausgeschlossen.

**Nachtrag 28.10.2026 — Deployer nur zuschaltbar.** Der Deployer startet nicht mehr mit dem
Standard-Stack, sondern nur mit dem Compose-Profil `deployer` (`COMPOSE_PROFILES=deployer`). Grund:
Zugriff auf `docker.sock` ist Root auf dem Host, und der Token im Backend begrenzt nur, wer den
Deployer aufruft, nicht was ein kompromittiertes Backend oder ein kompromittierter Deployer damit
tun kann. Ohne Profil läuft die Anwendung unverändert; nur lokale Deployments aus Einstellungen > KI
fehlen, und der Dialog meldet „Lokale Deployments sind nicht aktiviert“. Ein Socket-Proxy, der nur
die festen Engine-Images zulässt, folgt nach OSS-Prüfung.

## E-17 — Mindestmodellklasse (18.11.2026)

**Entscheidung.** Produktvoraussetzung für Chat und MCP-Antworten ist ein Code-Modell der 30B-Klasse mit
serverseitigen Tool-Aufrufen und mindestens 32k Kontext. Referenz und Modell des Fujitsu-Java-Pilots ist
`qwen3-coder:30b` (MoE, rund 3B aktive Parameter, Q4 rund 19 GB). `qwen3:8b` gilt nur für Demo- und Notbetrieb.
Das dichte `qwen3:32b` ist kein Ersatz: Bei Java war keine seiner Antworten mit MCP brauchbar. Mehr Hardware als
für die 30B-Klasse steht im Pilot nicht zur Verfügung; ein größeres Modell ist daher nicht vorgesehen.

**Messgrundlage** (Kapitel 9 vom 17.11.2026, `benchmarks/README.md`; Rubrik 0–1 / Anteil Antworten mit Rubrik ≥ 0,5):

| Modell | Java mit MCP | Java mit Dateizugriff | COBOL mit MCP |
|---|---|---|---|
| qwen3:8b | 0,27 / 11 % | 0,09 / 0 % | 0,41 / 39 % |
| qwen3:32b | 0,18 / 0 % | 0,16 / 11 % | 0,44 / 61 % |
| qwen3-coder:30b | 0,53 / 67 % | 0,50 / 56 % | 0,70 / 78 % |

**Hardware.** Q4 plus 32k KV-Cache passen auf eine 24-GB-Karte (z. B. Quadro RTX 6000); bge-m3 läuft auf einer
zweiten Karte oder der CPU. Das ist gerechnet, nicht gemessen. Median der Antwortzeit im Benchmark mit MCP: rund 72 s.

**Betrieb.** Der Modellserver ist ein Remote-Profil im OpenAI-Format mit API-Key (`docs/DEPLOYMENT.md`, Abschnitt 6.1).
`OLLAMA_NUM_CTX` muss die Kontextlänge des Servers tragen, weil sie das Beweispaket bemisst. Tool-Aufrufe muss
der Server selbst zerlegen (vLLM: `--tool-call-parser qwen3_coder`).

**Offen.** Der MCP-Vorsprung gegenüber reinem Dateizugriff liegt bei Java bei 11 statt der geforderten
15 Prozentpunkte. Der interne Web-Chat mit diesem Modell ist an Java noch nicht gemessen (`scripts/eval_chat.py`).
Der Hinweis in der Oberfläche beim 8B-Modell sowie die Nennung im README stehen aus (Handbuch seit 25.11.2026).

## E-19 — Transaktionsgrenzen des Imports und sichtbarer Indexstand statt atomarer Umschaltung

**Frage.** Was bleibt, wenn ein Import nach dem Schreiben der Entities, aber vor dem
Aktualisieren der Kanten abstürzt, und auf welchem Stand lesen Chat, Graph und MCP?

**Transaktionsgrenzen.**
- *Eine Datei = eine Transaktion.* Chunks, Entities, Kanten der Datei, Einträge der
  Link-Warteschlange und der Journal-Eintrag (`SourceScanFile`) werden gemeinsam
  committet (`GitConnector._save_document_chunks`). Fehler → Rollback, die vorige
  Revision der Datei bleibt stehen. Parallele Log-Zeilen committen innerhalb dieser
  Klammer nicht (`BaseConnector._file_write`).
- *Wiederholbar.* Entities per UPSERT auf (Quelle, Variante, Datei, qualified_name),
  Kanten der Datei werden im selben Commit ersetzt; Wiederaufsetzen über den
  Fingerprint im Journal.
- *Pass 2* (dateiübergreifende Beziehungsauflösung) ist eine eigene Transaktion über die
  ganze Quelle und wird bei jedem Lauf vollständig neu berechnet; ein Abbruch darin
  wird beim nächsten Lauf repariert.
- *Indexstand.* `KnowledgeSource.indexed_at` (bei Git zusammen mit
  `sync_cursor["last_commit"]`) wird nur im Abschluss-Commit eines vollständigen Laufs
  ohne Dateifehler gesetzt. `last_synced_at` wird auch nach Fehlern gesetzt und
  bezeichnet keinen konsistenten Stand.

**Nachweis.** `parser/tests/test_import_crash_consistency.py` bricht einen Sync an fünf
Stellen hart ab (nach Entities vor dem Commit, zwischen Dateien, beim Löschen, mitten
in und nach Pass 2). Direkt danach: keine doppelten Entities/Kanten, keine Kante mit
totem Ziel, jede Datei auf genau einer Revision, Cursor und `indexed_at` unverändert.
Nach dem Wiederaufsetzen ist der Bestand identisch mit einem ununterbrochenen Import.

**Entscheidung.** Keine atomare Umschaltung (Generationsspalte, Schattentabellen):
Sie würde bei 100-GB-Beständen doppelten Speicher kosten und jede Abfrage filtern
müssen, während die Tests zeigen, dass jede Datei für sich konsistent bleibt.
Stattdessen wird ein gemischter Stand **benannt**: `services/index_state.py`
unterscheidet `current`, `updating`, `interrupted` (Status `syncing` ohne Sync-Sperre),
`incomplete` und `not_indexed`. Ist eine Quelle im Bereich nicht `current`, trägt
das Beweispaket `answer_context` ein verdichtetes `index_status` (Anzahl je Zustand, höchstens drei
Quellen namentlich; es verdrängt die Evidenz nicht), Chat-Antworten im Evidenzmodus
erhalten einen festen Hinweis mit dem letzten vollständigen Stand, und das Job-Center
zeigt einen abgestürzten Lauf als abgebrochen (neu startbar) statt als laufend.

**Grenzen.** Während eines Laufs sind Beziehungen zu geänderten Dateien bis zum Ende
von Pass 2 unvollständig; das wird angezeigt, nicht verhindert. Eine atomare
Umschaltung wird erst mit Pilotbedarf erneut bewertet.

## Interner Pilot 02.11.2026 — Lieferparität und GitLab Issues

Expliziter Auftrag: Offline-/Remote-Start reparieren, selbst gehostetes GitLab unterstützen, Issues einschließlich Kommentaren importieren. Offline enthält dieselben notwendigen Dienste wie der normale Stack, insbesondere Beat und Link-Worker; lokale Inferenz bleibt optional. Der Installer nutzt keine Paketdownloads und wartet auf gesunde Dienste. GitLabIssues scannt nur explizite Projekte und liest Kommentare jedes Mal vollständig; keine unsichere Delta-Annahme über Issue-Zeitstempel. Vertrauliche Issues, interne/vertrauliche Kommentare und Systemnotizen werden nicht indexiert. Die bestehende Webansicht nutzt den Index-Fallback. Details: `docs/DEPLOYMENT.md`.

## Entwicklungsablauf mit versionierten Erkenntnissen (07.11.2026)

Beauftragt wurden die vier Punkte aus der lokalen Java-/Maven-Bewertung.
Erkenntnisse werden über ihre konkreten Belegstellen in Änderungspakete aufgenommen.
Überarbeitung und erneute Prüfung erhalten eine Historie am selben Eintrag,
Revisionsprüfung und Datenbanksperre. Verwerfen schließt die Aussage aus dem
Retrieval aus. Bestehende Belege ohne Dateifingerprint werden weiterhin bei
Quellenänderungen zur Prüfung vorgelegt.

Build-Belege werden optional vom Aufrufer mit Quell-ID und exaktem indiziertem
Commit geliefert. Der vorhandene Änderungspaket-Endpunkt erhält dafür eine
POST-Variante und die bestehende Oberfläche einen JSON-Dateieingang.
Maven-Ausführung im Import sowie zusätzliche Services werden nicht eingeführt.
Die Belege ergänzen das Paket. Eine Übernahme in den Java-Klassenpfad benötigt
einen eigenen Parser-Vertrag. Der BOM-Auflöser prüft jetzt die angeforderte
Version einschließlich geerbter Koordinaten.

Regressionen liegen in `test_development_workflow.py`, den Erkenntnis- und
Provenienztests, `test_java25_maven_workspace.py` und der Prüfansicht.

Die lokale Performancekorrektur verwendet einen partiellen B-Tree-Index auf
Projekt, normalisiertem Zielnamen und ID für ungelöste/dynamische Kanten ohne
Zielobjekt. Der Ausführungsplan nutzt ihn für dieselbe Abfrage, die zuvor den
ID-Index vollständig durchlief. Migration 0045 baut nebenläufig und repariert
einen nach Abbruch verbliebenen ungültigen Index bei Wiederholung. Das gemeinsame
Modellpaket 1.7.1 enthält dieselbe Indexdefinition. Vorher-/Nachher-Messwerte
und Grenzen stehen in `docs/ERKENNTNISSE.md`.

## Auftrag 07.11.2026 — Versionsbindung und Commit-Prüfansicht

Die neue Versionsbindung gehört zum freigegebenen Erkenntnisstand und wird in
dessen Historie erhalten. Eine Migration darf alte Aussagen keinem heutigen
Commit zuordnen. Erkenntnisse ohne belegbaren Git-Stand erscheinen im
Codeprojekt als ungebunden. Der Chat verwendet nur zum gewählten Quellenkontext
und zum vollständig indizierten Stand passende Freigaben.

Die Commit-Prüfung bleibt ein begrenzter, lesender Vergleich lokaler Git-Objekte.
Sie meldet Dateiveränderungen, erfasste Abhängigkeiten und Prüflücken und liefert
Diff-Vorschauen. Die fachliche Freigabe bleibt ein ausdrücklicher Vorgang für
den vollständig indizierten Zielstand. Aussagen können über Referenzen auf andere
Erkenntnisse aufgebaut werden; deren Revisionen sind Teil des Analysekontexts.
Das bestehende Quellen-, Berechtigungs- und Vier-Augen-Modell wird weiterverwendet.
Details und Grenzen stehen in `docs/ERKENNTNISSE.md`.

## Automatische CI-Ergebnisse im Änderungspaket (07.11.2026)

Die CI veröffentlicht abgeschlossene Jobs über eigene, quellengebundene Tokens.
Token sind gehasht, befristet und widerrufbar. Browserzugänge und lesende
MCP-Tokens erhalten dadurch keine zusätzlichen Schreibrechte. Aktuelle
Projektberechtigung und aktives Konto des Token-Erstellers bleiben erforderlich.

Berichte können vor dem Git-Sync eintreffen. Gespeichert werden normierte,
unveränderliche Ergebnisse mit Commit, Branch, Repository, Pipeline, Job,
Versuch und Variante. Eine kompakte Identitäts-Hashspalte sichert gleichzeitige
Wiederholungen ab. Unterschiedliche Inhalte derselben Identität liefern
einen Konflikt. Das Änderungspaket liest passende Ergebnisse zum aktuellen
vollständig indizierten Commit; frühere Versuche ersetzen keine neueren.

Der Runner erfasst mehrere Maven-Module sowie Surefire und Failsafe. Er entfernt
vor einem neuen Lauf bekannte alte Reportdateien und erhält den Maven-Fehlercode
nach Veröffentlichung. POM-Properties, Plugin-Konfiguration und Testlogs werden
vor dem Upload verworfen. Fehlende Berichte erzeugen keine bestandenen Tests.
Das gemeinsame ORM-Register liegt in `model_base.py`; die beiden neuen
Featuretabellen liegen separat in `ci_models.py` und werden aus dem bisherigen
`database`-Modul re-exportiert. Migration 0047 und Modellversion 1.9.0 sind nötig.

## Gemeinsame Projektbelege für Web, Chat und MCP (08.11.2026)

Erkenntnisse und CI-Läufe werden nicht in einen zweiten Suchindex kopiert.
`services/insight_context.py` wählt aktuelle Freigaben aus;
`services/project_evidence.py` verbindet sie mit dem bestehenden CI-Selektor.
`services/reviewed_evidence.py` bildet begrenzte, zitierbare Datensätze.
Die HTTP-Webansicht behält ihre vollständige, begrenzte Änderungspaket-Ausgabe;
Chat und MCP verwenden kompakte Projektionen derselben Datensätze.

Allgemeine Antworten verwenden ausschließlich freigegebene Erkenntnisse mit
passender Versionsbindung. Das Änderungspaket enthält auch Entwürfe, verworfene
und veraltete Aussagen als Prüfbedarf und kennzeichnet deren Verwendbarkeit.
CI-Läufe bleiben an Quelle, Repository, Branch und vollständig indizierten Commit
gebunden. Neuere Versuche desselben Jobs verdrängen ältere wie bisher.
Buildstatus, Testergebnis und Sammlungsfehler bleiben getrennt.

`answer_context`, beide Wissenssuchpfade und das neue lesende MCP-Werkzeug
`inspect_change_package` nutzen die gemeinsamen Dienste. Das MCP-Änderungspaket
verwendet die Eingabe- und Berechtigungsprüfung des bestehenden HTTP-Endpunkts.
JSON wird strukturiert gekürzt, damit Quellenmarker und Status nicht durch
abgeschnittenes JSON verloren gehen. Kürzungen und fehlende CI-Belege sind sichtbar.

Zitate `[Insight:id]` und `[CI:id]` referenzieren ausschließlich tatsächlich
gelieferte Datensätze. Im Chat werden verwendete Belege als Snapshot per SSE
und in der Nachrichtenhistorie gespeichert. CI-Snapshots verwenden dieselbe
Build-/Testergebnis-Komponente wie die Webansicht. Erkenntnisse aus späteren
Werkzeugaufrufen werden ebenfalls als Zitatkandidaten aufgenommen. Fremdinhalte
sind passive Daten; sie erteilen keine Handlungsanweisungen.

## Pflege vieler Erkenntnisse im Team (08.11.2026)

Erkenntnisse erhalten Verantwortlichen, optionalen Prüfer, Priorität und Termin.
Zuständigkeitsänderungen verwenden eine separate `work_revision` und Historie,
damit eine reine Umverteilung keine fachlichen Erkenntnisreferenzen invalidiert.
Die fachliche Revision bleibt an Aussage, Belege und ausdrückliche Freigabe gebunden.
Bestehende Einträge bleiben zunächst unzugewiesen; neue Entwürfe gehören ihrem Autor.

Hinweise werden transaktional, pro Empfänger und Änderungszyklus dedupliziert
gespeichert. Der bestehende Quellen-Sync meldet veraltete Erkenntnisse an
Verantwortliche und ausgewählten beziehungsweise bisherigen Prüfer. Während
eine Erkenntnis bereits auf Prüfung wartet, werden nicht für jeden weiteren
Commit neue Hinweise erzeugt. Änderungen referenzierter Erkenntnisse erzeugen
ebenfalls Prüfaufgaben. Lesen setzt weiterhin aktuelle Projektmitgliedschaft voraus.
Es gibt keine E-Mail-/Slack-Zustellung.

Die Web-Prüfliste verwendet eine begrenzte, serverseitige Aufgabenabfrage;
ausführliche Aussagen, Belege und Historie werden erst beim Öffnen geladen.
Die alte Listen-API bleibt als begrenzte Kompatibilitätsschnittstelle erhalten.
Belege werden als Projekt-Fundstellen ausgewählt und beim Speichern validiert.
Historische Freigaben behalten ihre ursprünglichen Aussagen und Belege.

Relevanz entsteht aus indizierter PostgreSQL-Textsuche, konkreten
Belegbeziehungen und, soweit vorhanden, profilgebundenen Vektoren.
Der vorhandene Parser-Worker aktualisiert Embeddings in kleinen Batches.
Text-Hash und Profilidentität verhindern die Nutzung veralteter oder fremder
Vektorräume. Freigabe-/Versionsprüfung folgt auch nach semantischer Auswahl.
Migration 0048 und gemeinsames Modellpaket 1.10.0 sind erforderlich.

## E-20 — Ausfall einer Wissensquelle und Wechsel des Embedding-Modells (17.11.2026)

**Ausfall einer Quelle.** Ein gescheiterter Sync löscht nie den vorhandenen Index; er bleibt durchsuchbar, Antworten
weisen auf den Stand hin (`incomplete`, `overdue`). Jede Quelle führt Fehlerart (`error_kind`: auth, network,
not_found, config, source_content, embedding, internal), Fehlschläge in Folge und den letzten Versuch. Der
automatische Sync wartet nach Fehlschlägen Intervall · 2^(n−1), höchstens 24 h; bei auth, config und not_found
pausiert er nach drei Fehlschlägen, bis ein manueller Sync ihn wieder freigibt (Wiederholen sperrt sonst Dienstkonten).
Liefert eine Quelle ohne Fehler auf einmal weniger als die Hälfte ihrer Dokumente (ab 20), wird nichts gelöscht und die
Quelle als Fehler `source_content` markiert; das gilt für alle Konnektoren mit Abgleich, auch GitLab Issues.
`/health` meldet fehlerhafte, pausierte und überfällige Quellen als Zahlen. **Aufbewahrung:** Eine dauerhaft
unerreichbare Quelle behält ihren Index, markiert als `incomplete` bzw. `overdue`; entfernt wird er nur durch Löschen
der Quelle. Eine automatische Löschfrist gibt es bewusst nicht (Wissen verschwindet sonst still).

**Embedding-Modell.** Das aktive Embedding-Profil gilt für neue Projekte. Ein Projekt behält den Vektorraum, in dem
es eingebettet ist; Chat, MCP und neue Quellen des Projekts nutzen dessen Profil, und jedes Modell wird an seinem eigenen
Endpunkt eingebettet. Modell und Dimension eines Profils mit eingebetteten Inhalten sind nicht änderbar. Der Wechsel
eines Projekts läuft als Blue-Green über einen Schattenvektor (`document_chunks.embedding_next`, Tabelle
`embedding_migrations`): einbetten (fortsetzbar), prüfen, in einer Transaktion umschalten (Syncs gesperrt,
Neues nachgezogen), bei Bedarf zurücknehmen, danach aufräumen. Neue Dimensionen bekommen beim Umschalten ihren
HNSW-Teilindex (`codena_models/vector_index.py`). Altbestände ohne Modelleintrag erhielten mit Migration 0049 das Modell
ihrer Quelle. Migration 0049 und Modellpaket 1.11.0 sind erforderlich.

## E-21 — Produktname Codena (25.11.2026)

Das Produkt heißt **Codena** (Kunstwort aus „Code“ und lateinisch *catena*, die Kette: Aufrufketten,
Herkunftsketten von Daten und die Kette von der Antwort bis zur Originalzeile). Das Logo ist eine Blüte
(`frontend/components/Logo.tsx`): sechs Ringe für die angebundenen Systeme, je Nachbarpaar verhakt, und ein kräftiger
Kernring in Akzentfarbe, der mit jedem von ihnen eine Schnittmenge bildet – Codena in der Mitte. Schriftzug „Codena“ in Manrope ExtraBold. Farben, Schriften und
Markenverlauf der Oberfläche bleiben; die Marke nimmt Vordergrund- und Akzentfarbe aus den Theme-Tokens. Seit 16.12.2026
zeichnet sie sich im Menü und auf der Anmeldeseite im Markenverlauf (`--ds-mark-1…4`), den Kundenbranding mit zwei
Farben ersetzen kann.

Der Name gilt durchgängig: sichtbare Texte, Doku, Modellpaket `codena_models`, Compose-Projekt, Container und Images
`codena-*`, Umgebungsvariablen `CODENA_*`, Cookies, Browser-Speicher, Token-Präfixe (`codena_mcp_`, `codena_ci_`),
Deployer-Labels und IDE-Erweiterung. Rückfälle auf frühere Bezeichner gibt es im Code nicht, mit einer Ausnahme:
MCP- und CI-Tokens mit dem früheren Präfix (`dct_mcp_`, `dct_ci_`) bleiben bis zu ihrem Ablauf gültig, weil die
laufende Evaluationsinstallation damit eingerichtete IDEs und Pipelines hat. Bestehende Installationen wechseln
einmalig per Migrationsskript im Begleitrepository des Pilots (Compose-Projekt, `.env`, Altcontainer); Datenbank,
Schlüssel und alle Einstellungen bleiben dabei erhalten.

## E-22 — Assembler als Sprachfamilie mit Dialekten (09.12.2026)

**Anlass:** Kundenanfrage, ob Codena Assembler verarbeiten kann. Assembler-Aufrufe aus COBOL blieben bisher
`unresolved` (O-337), der Aufrufgraph brach an der Sprachgrenze ab.

**Entscheidung:**

1. Assembler ist **eine** Sprache (`assembler`) neben COBOL und Java. Unterfamilien (IBM HLASM, BS2000-Assembler,
   z/VSE, später ggf. freies Format) sind **Dialekte als Daten** (`parser/assembler/dialects.py`), keine eigenen
   Parser. Der Dialekt steht in `meta.dialect`; die Engine nennt keinen Befehlsnamen.
2. **Handgeschriebener Zeilenleser**, keine Grammatik: Das Spaltenformat ist einfach, eine ANTLR-Grammatik brächte
   nichts (E-11). Die bekannte offene HLASM-Implementierung (Eclipse Che4z) steht unter EPL-2.0 und ist damit nach
   Prinzip 2 weder Abhängigkeit noch Vorlage.
3. **Makros werden nie expandiert** (Prinzip 5, wie Copybooks). Eine Definition ist eine Einheit, ein Aufruf eine
   Kante; Systemmakros sind `external`.
4. **Kantennamen tragen ihre Rolle über Sprachen hinweg:** `CALL` verlässt das Programm, `PERFORM` ist ein interner
   Aufruf mit Rückkehr (`BAL`/`BAS`), `GOTO` ein Sprung. Damit funktionieren Ablaufansicht, Beweispaket und
   Graph ohne neuen Servercode.
5. **Sprachübergreifende Aufrufziele stehen im Sprachprofil** (`callables`, `name_targets`), nicht in den Auflösern;
   ebenso, wo der Lauf einer Einheit beginnt (`entry_units`, `entry_routines`, `ordered`, `main_routine`), nicht in
   Trace und Ablauf-View.
   COBOL-`CALL`, CICS `LINK`/`XCTL` und JCL `EXEC PGM=` treffen Programme jeder Sprache; eine weitere Sprache
   (z. B. PL/I) braucht nur ihren Profileintrag.
6. **Routinen sind Marken** wie COBOL-Absätze; Unterprogramme werden über `BAL`/`BAS`-Ziele gekennzeichnet, nicht
   anders geschnitten. Registerinhalte werden nur innerhalb einer Routine und nur für Adresskonstanten verfolgt.

**Stufen:** 1 Bestand und Verknüpfung, 2 Kontrollfluss (umgesetzt für HLASM und BS2000); 3 Datenzugriffe über
`USING`/DSECT, Grundfall seit 17.12.2026 (Befehlstabelle je Operand, `USING`/`DROP` in Textfolge, Felder aus
`COPY`-Membern und Satzaufbauten in Makrodefinitionen, ohne Expansion; offen bleiben `&`-Felder und explizite
Adressen, O-395). Weitergaben über eine Modultabelle (`XCTLTABL`/`IECRES LOAD`, IBM-Systemcode) sind Dialektdaten
(`module_tables`, `module_transfers`) und werden zu `CALL`-Kanten; die Marke, die `LA` lädt, gilt nur innerhalb der
Routine als Ziel. Weitere Dialekte mit Kundenbestand. Stand und Grenzen: `docs/PARSER.md`, Abschnitt 4.

## E-23 — Datenbankschema und Scheduler: Namen werden beim Lesen zugeordnet (11.12.2026)

**Anlass:** Auftrag 11.12.2026 (DB2-Schema, O-043; Job-Scheduler-Exporte). Schema-DDL und Scheduler-Exporte liegen
beim Kunden meist in eigenen Repositories, getrennt von Programmen und JCL. Die Kantenauflösung arbeitet je
Wissensquelle; Ziel-IDs über Quellen hinweg würden beim Löschen einer Quelle kaskadieren.

**Entscheidung:**

1. **Kein neuer Dienst, kein Datenbank-Connector.** Schema kommt aus DDL, `db2look` und DCLGEN im Git, Zeitpläne aus
   Exportdateien; beides sind Parser (E-15), offline nutzbar.
2. **Namenskanten, Zuordnung beim Lesen.** Spaltenzugriffe (`READS_COLUMN`/`WRITES_COLUMN`, `MAPS_TO_*`) und
   Scheduler-Abhängigkeiten (`SCHEDULED_AFTER`, `WAITS_FOR`/`SETS_CONDITION`, `SUBMITS`) bleiben `unresolved` mit
   großgeschriebenem `dst_name`; `backend/services/db_schema.py` und `job_schedule.py` ordnen über den Teilindex
   `ix_code_edges_unresolved_project_name` zu. Innerhalb einer Datei Belegtes wird schon im Parser aufgelöst.
3. **Kein Raten.** Eine Spalte ohne Tabellenbezug zählt nur, wenn das Schema die anderen Kandidaten ausschließt,
   sonst `possible`; ein Vorgänger ohne Treffer steht als `unresolved_after`, eine fehlende JCL als `unknown`.
4. **DDL vor DCLGEN**, Jobs im Ablauf vor Jobdefinitionen; Zeitplan-Bausteine nur bei Zeitplan-Fragen, am
   Scheduler-Job immer.

**Folgen:** Neue Schema- oder Scheduler-Formate brauchen nur einen Leser; Backend und Beweispaket bleiben unverändert.
Stand und Grenzen: `docs/PARSER.md`, Abschnitte 5 und 6.

## E-24 — Codena in Chat-Werkzeugen: Teams-Bot mit Opt-in, nur persönlich, Code nur mit Freigabe (12.12.2026)

**Anlass:** Auftrag 12.12.2026 (O-049, Horizont 1 des kapa.ai-Vergleichs). Was der Bot in Teams schreibt, liegt danach
in der Cloud von Microsoft. Das reibt sich mit Prinzip 1 (Quellcode verlässt das Haus nicht). Außerdem lesen in Kanälen
Menschen mit, deren Rechte Codena nicht kennt.

**Entscheidung:**

1. **Opt-in je Installation.** Der Bot ist aus, solange `CODENA_TEAMS_BOT_ENABLED` nicht gesetzt ist; der Endpunkt
   antwortet dann mit 404. Der Betreiber entscheidet, ob Antworttexte bei Microsoft liegen dürfen.
2. **Codeblöcke nur mit eigener Freigabe** (`CODENA_TEAMS_ALLOW_CODE`). Ohne sie ersetzt der Bot eingezäunte Codeblöcke
   durch einen Hinweis; Bezeichner, Quellenangaben (`datei:zeile`) und der Antworttext bleiben. Der Code ist über
   „In Codena öffnen“ in der Webansicht erreichbar.
3. **Nur im persönlichen Chat, mit den Rechten des Fragenden.** In Kanälen und Gruppenchats antwortet der Bot ohne
   Inhalt mit einem Hinweis. Kanäle mit fester Projektbindung folgen erst mit O-406.
4. **Zuordnung über die E-Mail-Adresse, kein Raten.** Der Bot fragt die Adresse des Absenders beim Bot Connector ab
   und nimmt nur einen eindeutigen aktiven Codena-Nutzer; sonst keine Antwort. Nur Aktivitäten des konfigurierten
   Tenants zählen.
5. **Kein neuer Dienst.** Der Eingang ist eine Route im Backend (`/bot/teams/messages`), geprüft über das signierte
   Token des Bot Connectors (`joserfc`, schon Abhängigkeit). Die Frage läuft als gewöhnliche Chat-Runde (Evidenzmodus,
   aktives KI-Profil) und landet als Chatsitzung in Codena; Feedback geht in dieselbe Auswertung wie im Web.
6. **Plattformneutraler Kern, Adapter je Werkzeug** (`services/chat_bot/`), wie bei der Webansicht.

**Folgen:** Installationen ohne Internetzugang können den Teams-Bot nicht nutzen; der Endpunkt muss von Microsoft aus
erreichbar sein. Die Bestätigung „Codena sucht …“ und das Ersetzen durch die Antwort laufen im Backend-Prozess; ein
Neustart währenddessen verliert die Antwort (die Frage steht in der Chatsitzung). Weitere Werkzeuge brauchen nur einen
Adapter (O-407).

## E-25 — Asana als Wissensquelle: lesend, ausdrücklich gewählte Projekte, Neueinbettung nur bei Änderung (14.12.2026)

**Anlass:** Auftrag 14.12.2026. Arbeitsprozesse, die Teams in Asana führen, sollen wie Jira-Tickets ins Wissen von
Codena. Asana gibt es nur als Cloud-Dienst; seine API ändert `modified_at` nicht, wenn ein Kommentar dazukommt.

**Entscheidung:**

1. **Nur lesend, Daten fließen ins Haus.** Codena holt Tasks aus Asana und schreibt nichts zurück. Prinzip 1 ist nicht
   berührt (es geht kein Quellcode hinaus); der Quelltyp ist trotzdem je Installation ausdrücklich einzuschalten
   (`connectors.asana` in `features.json`, im Code standardmäßig aus).
2. **Ausdrücklich gewählte Projekte, kein ganzer Workspace**, wie bei GitLab Issues. Sichtbar wird, was das Token
   sieht; die Asana-Rechte werden nicht je Nutzer gespiegelt, sondern über das Codena-Projekt geregelt.
3. **Vollständig lesen, nur Geändertes einbetten.** Jeder Lauf liest alle Tasks, Unteraufgaben und Kommentare (keine
   unsichere Delta-Annahme über Zeitstempel) und vergleicht einen Inhalts-Hash je Task (`content_sha`) mit dem Index.
   Erst ein vollständiger Lauf entfernt gelöschte Tasks, mit demselben Schutz gegen Massenlöschung wie die anderen
   Quellen. Die Events-API von Asana würde Abrufe sparen, braucht aber gespeicherte Sync-Token je Projekt (O-410).
4. **Kommentare ja, Systemeinträge nein.** Aus dem Verlauf zählen nur Kommentare; Zuweisungs- und Datumsänderungen
   bleiben draußen, wie Systemnotizen bei GitLab.
5. **Keine Bibliothek.** Zugriff über `httpx` (Coding-Regel 4); gemeinsame Adress- und Schlüsselregeln liegen in
   `codena_models/asana.py`.

**Folgen:** Große Asana-Bestände kosten einen Abruf je Task und Lauf; im kleinen Tarif (150 Abrufe je Minute) dauert
ein Lauf mit 3.000 Tasks rund 20 Minuten. Instanzen mit derselben API (eigene Adresse) lassen sich anbinden.

## E-26 — Git-Quelle aus einer Repository-Kopie im überwachten Ordner (14.12.2026)

**Anlass:** Auftrag 14.12.2026. Beim Pilotkunden erreicht der Server den Git-Server womöglich nicht, ein
Arbeitsplatzrechner aber schon. Bisher blieb dann nur, den Code als Ordner zu indizieren, ohne Codeanalyse.

**Entscheidung:**

1. **Eine Kopie ist eine Git-Quelle mit `file://`-Adresse**, kein eigener Quelltyp. Spiegel, Worktree,
   inkrementeller Sync und Codeanalyse bleiben dieselben; nur Klon und Abruf unterscheiden sich (kein Partial Clone,
   Bundles über den nackten Pfad, Branches eines gewöhnlichen Klons aus `origin/*`).
2. **Nur unterhalb des überwachten Ordners.** Der Pfad wird beim Anlegen und beim Sync nach Auflösen der Symlinks
   geprüft. Sonst könnte eine Quelle mit `file:///repos/bare/…` den Spiegel eines anderen Teams einlesen. Andere
   Git-Adressen müssen jetzt `http(s)://`, `ssh://`, `git://` oder `nutzer@host:pfad` sein; `ext::` und Ähnliches
   lehnt das Backend ab.
3. **Vorhandenes Mount, kein neues.** `/watched` ist in allen Compose-Dateien schon lesend eingebunden; der Pilot
   braucht keine Compose-Änderung. Git akzeptiert fremde Eigentümer dort über `safe.directory` im Image.

**Folgen:** Aktualität hängt am Kopieren; Codena merkt nicht, wenn die Kopie veraltet. Der Standard-Branch eines
Bundles wird über den Commit von HEAD erraten, wenn das Bundle HEAD nicht als Verweis trägt.

## E-27 — OpenProject als Wissensquelle: über die REST-API, allgemein, ohne Wiki (16.12.2026)

**Anlass:** Auftrag 16.12.2026. Eine angepasste OpenProject-Instanz soll wie Jira oder Asana ins Wissen von Codena.
Gebaut wird zuerst der Standardfall; was an einer Instanz darüber hinaus angepasst ist, wird an ihr geprüft.

**Entscheidung:**

1. **REST-API v3, nicht der MCP-Server von OpenProject.** Codena braucht die Inhalte im eigenen Index, um sie zu
   verknüpfen und über den eigenen MCP-Server auszuliefern. Die MCP-Suche von OpenProject liefert begrenzte Trefferseiten
   und ist für Live-Abfragen gedacht.
2. **Nur lesend, ausdrücklich gewählte Projekte**, je Installation einzuschalten (`connectors.openproject`). Sichtbar
   wird, was das Token sieht. Interne Kommentare bleiben immer draußen.
3. **Eigene Felder über das Schema.** Die API nennt sie nur `customFieldN`; Name und Typ kommen aus dem Schema je
   Projekt und Typ. So braucht eine konfigurierte Instanz keinen Sondercode.
4. **Vollständig lesen, nur Geändertes einbetten** (`content_sha`, wie bei Asana, E-25).
5. **Nicht gelesen:** Wiki (die API liefert keinen Seitentext), Dokumente-Modul, Besprechungen und Anhang-Inhalte
   (Anhänge erscheinen in der Webansicht).

**Folgen:** Ein Lauf kostet einen Abruf je Arbeitspaket für die Kommentare. Kundenspezifische Module sind nur lesbar,
wenn sie ihre Daten über die API ausgeben; Erweiterungen dafür gehören nicht in den gemeinsamen Teil.

## E-28 — BS2000 vorab: openUTM, KDCDEF und Prozeduren auf vorhandenen Bausteinen (16.12.2026)

**Anlass:** Auftrag 16.12.2026. Ein BS2000-Betrieb will mit Codena Wissen über seinen Bestand zurückgewinnen. Bevor ein
Bestand vorliegt, soll gebaut sein, was ohne ihn geht. Das ist die eigene Entscheidung, die
`ARBEITSLEITLINIE.md` für BS2000/openUTM verlangt. Der Pilotbezug sind dieser Betrieb und die DRV (rvSystem).

**Entscheidung:**

1. **Keine neue Sprache für Bekanntes.** openUTM-Aufrufe werden zu `exec_block` mit Dialekt `UTM`, wie `EXEC CICS`.
   BS2000-Prozeduren werden zu JCL-Bausteinen mit `meta.dialect = "bs2000"`. Ablauf-View, Beweispaket und die
   Dateizuordnung über Link- und DD-Namen greifen so ohne Servercode (CLAUDE.md, MCP-Regel 1).
2. **Eine neue Sprache nur für die Generierung (`kdcdef`).** Die Zuordnung TAC → Programm steht nirgends sonst. Sie
   bekommt ein Sprachprofil: `utm_tac` und `utm_exit` sind Routinen, ihre `CALL`-Kante löst sich wie jeder
   Programmaufruf auf. Ein Folge-TAC aus `PEND` ist die Namenskante `STARTS_TAC` → `utm_tac` (Profil COBOL).
3. **Nur Belegtes.** Die KDCS-Operation kommt aus `MOVE … TO KCOP` im selben Paragraphen. Fehlt sie dort, heißt sie
   `OTHER` und das Ergebnis nennt Kandidaten. Prozedur-Variablen bleiben `dynamic`, Ablaufsteuerung wird nicht
   ausgewertet.
4. **Keine Handbuchtexte im Repo.** Fujitsu-Beispiele dienen nur als Probe außerhalb des Repos. Fixtures sind selbst
   verfasst.
5. **Kennwörter aus der Generierung (`USER …,PASS=`) landen nicht in Metadaten.** Im Quelltext und in den Chunks
   bleiben sie, wie jeder andere Dateiinhalt.
6. **BS2000-Assembler ist ein Dialekt nach E-22** (Nachtrag 16.12.2026): eine zweite Tabelle mit den BS2000-, openUTM-
   und ASSEMBH-Strukturmakros, gewählt am Inhalt, solange das Buildprofil keinen Dialekt kennt. Die Bedeutung der
   KDCS-Felder steht einmal (`parser/utm/kdcs_ops.py`) und gilt für COBOL und Assembler.

**Folgen:** Alles ist aus Herstellerdoku gebaut und an keinem echten Bestand geprüft (O-414). SESAM/SQL, UDS und
FHS-/IFG-Formate sind nicht enthalten. Details: `docs/PARSER.md`, Abschnitt 7.

## E-29 — Symbole der Wissensquellen: eigene Glyphen, Favicon der Instanz, keine Herstellerlogos (16.12.2026)

**Anlass:** Konfigurationsdialog und Ansichten sollen Quellen auf einen Blick unterscheidbar machen. Jira und GitLab
Issues teilten sich ein Symbol, Asana und OpenProject ebenso. Herstellerlogos wären am deutlichsten, aber Atlassian,
GitLab und Asana erlauben ihre Logos nur unverändert, ohne Anschein einer Partnerschaft und teils nur mit
ausdrücklicher Genehmigung. Simple Icons steht unter CC0 und gibt keine Markenrechte.

**Entscheidung:**

1. **Eigene Glyphen, eine Tabelle.** Jede Quellart hat ein eigenes Lucide-Symbol und eine feste Farbe aus den
   Design-Tokens (`frontend/components/SourceIcon.tsx`). Alle Ansichten lesen nur diese Tabelle. Unbekannte
   Web-Systeme teilen sich `web`.
2. **Favicon der Kundeninstanz.** Der Sync lädt das Favicon des Systems, mit dem der Connector ohnehin spricht, und
   speichert es an der Quelle (`KnowledgeSource.instance_icon`, `parser/connectors/instance_icon.py`). Es zeigt das
   Branding, das der Kunde selbst betreibt; Codena liefert es nicht aus. Angefragt wird nur die vom Admin eingetragene
   Adresse der Quelle, nie eine fest eingebaute Domain (Asana bleibt ohne Favicon). Anfrage ohne Zugangsdaten, nur derselbe Host,
   Inhalt am Bildformat geprüft, SVG ohne Skript; das Frontend zeigt nur `data:image/…` als `<img>`.
3. **Mitgelieferte Logos nur mit freier Lizenz.** Einzig das Git-Logo (Jason Long, CC BY 3.0) liegt unter
   `frontend/public/source-icons/` und ist in `docs/OSS-CLEARING.md` genannt. Weitere Herstellerlogos erst nach
   schriftlicher Freigabe des Herstellers oder rechtlicher Prüfung.

**Folgen:** Ohne Netz zur Quelle oder bei Favicons hinter einer Anmeldung bleibt das eigene Symbol. Die
Graph-Zeichenfläche zeichnet weiter nur Glyphen.


## E-30 — Auswertung der Antworten: zusammengefasst, ohne Personenbezug, erst nach Opt-in (16.12.2026)

**Anlass:** Auftrag 16.12.2026 (Konzept „Codena gegen kapa.ai“, Etappe 1). kapa.ai belegt seinen Nutzen über Dashboards,
Themen und Coverage Gaps, zeigt dabei aber auch Ranglisten einzelner Nutzer. In Deutschland ist das Leistungs- und
Verhaltenskontrolle (§87 BetrVG) und scheiterte beim Kunden an der DSGVO. Löst O-033 für die Auswertung.

**Entscheidung:**

1. **Erst nach Opt-in.** Ohne Einschalten durch einen Admin wird nichts erfasst (`answer_analytics_settings.enabled`).
2. **Ein Signal je Antwort, ohne Nutzer** (`codena_models/answer_analytics.py`): Kanal, Projekt, Topic, Absicht
   (Stichwortregeln, kein Modellaufruf), Belegzahl, verworfene Zitate, Lückenarten aus dem Belegpaket, Bewertung mit
   Grund (nie der Freitext), Wiederholungen. Fragende werden nur über `actor_key` gezählt, einen HMAC der Nutzer-ID
   mit einem aus `MASTER_ENCRYPTION_KEY` abgeleiteten Schlüssel. Löscht ein Nutzer das Gespräch, geht das Signal mit.
3. **Frist:** Nach `retention_days` (Standard 90) leert der Worker Fragetext (verschlüsselt gespeichert), Embedding und
   `actor_key`. Die Zahlen bleiben anonym für Zeitreihen.
4. **Mindestgruppe:** Jede Gruppe (Gesamt, Woche, Kanal, Absicht, Projekt, Topic, Lücke) erscheint nur ab
   `min_group_size` verschiedenen Fragenden, nie unter 5. Gruppen aus nur anonymisierten Signalen erscheinen ohne
   diese Zählung. Es gibt keine Auswertung je Person und keine Rangliste.
5. **Messen statt schätzen:** „Selbst gelöst“ heißt: mit Abruf beantwortet, mindestens ein Beleg, keine benannte Lücke,
   keine verworfenen Zitate, kein 👎, nicht wiederholt. Die Zeitersparnis ist eine sichtbare Schätzung mit vom Kunden
   gesetzten Minuten je Antwort.
6. **Rechte:** Admins sehen alles; das Recht „Auswertung“ (`analytics_viewers`) gibt Nicht-Admins Zugriff, begrenzt
   auf Projekte, die sie selbst sehen. Fragen ohne Projekt sehen nur Admins.
7. **Lücken auf dem vorhandenen Worker:** Nicht gelöste Fragen werden eingebettet und je Projekt gruppiert
   (Kosinusabstand ≤ 0,25, `parser/tasks/answer_gaps.py`). Trifft eine neue Frage eine erledigte Lücke, öffnet sie
   wieder. Kein neuer Dienst.
8. **Erledigt nur nach Nachprüfung (O-417):** Eine Lücke lässt sich nicht per Zuruf schließen. „Nachprüfen“ friert bis
   zu drei Beispielfragen ein; wer prüft, stellt sie über „Im Chat fragen“ in einem neuen Evidenz-Chat im Projekt der
   Lücke, also mit dem echten Agenten statt einer Ersatzprüfung. Diese Prüfantworten tragen `check_gap_id`, zählen nicht
   in Kennzahlen und Lückengruppen und entscheiden den Status (`services/answer_gap_checks.py`): alle belegt → erledigt,
   eine unbelegt oder später mit 👎 → wieder „In Arbeit“. Die eingefrorenen Fragen verfallen mit derselben Frist.
   Eine Erkenntnis lässt sich an die Lücke knüpfen, aber nur aus demselben Projekt.
9. **Themen der Fragen (O-415):** Jede Frage kommt in das nächste Thema ihres Projekts (Kosinusabstand ≤ 0,35, weiter
   als Lücken), gelöst oder nicht (`parser/tasks/answer_themes.py`). Benannt wird ein Thema erst ab der Mindestgruppe,
   stündlich über die Batch-Slots des konfigurierten Chatmodells; es bekommt dafür nur bis zu zwölf Beispielfragen und
   die Topic-Namen des Projekts, also nichts, was der Chat nicht ohnehin schon gesehen hat. Das Modell ordnet ein
   vorhandenes Topic zu oder schlägt ein neues vor; angelegt wird es nur auf Klick. Name und Vorschlag liegen
   verschlüsselt; wächst ein Thema um die Hälfte, wird es neu benannt.

**Folgen:** Der Kunde braucht für den Betrieb eine Betriebsvereinbarung bzw. Zustimmung des Datenschutzes; Textbaustein
in `docs/DEPLOYMENT.md`, Abschnitt 22. MCP-Aufrufe zählen noch nicht mit (O-420).

## E-31 — Dokumentstellen im Beweispaket, Mindestähnlichkeit 0,55 (17.12.2026)

**Anlass:** Chat-Probe am Messbestand MVS 3.8j DADSM mit IBM-Logikhandbuch als Ordnerquelle. Die Antworten zum Code waren
richtig, das Handbuch las der Agent aber nie: `answer_context` lieferte Dokumentstellen nur ohne benanntes Symbol und
höchstens eine je Datei, `search_knowledge` sucht nur Titel. Der Agent schrieb „laut Handbuch“ ohne Beleg, die
Zitatprüfung entfernte seine Handbuchzitate als „im Repository nicht gefunden“.

**Entscheidung:**

1. **Dokument-Baustein `documents`** im Beweispaket (`services/concept_search.py::document_passages`), nur wenn das Projekt
   Dokumentquellen hat (jede Wissensquelle außer Git: Ordner, Upload, Jira, Confluence, GitLab Issues …). Ohne solche
   Quellen wird die Frage gar nicht eingebettet. Bis zu drei Stellen, höchstens zwei je Dokument; klingt die Frage nach
   Dokumentation („Handbuch“, „laut“, „Ticket“, „manual“ …), bis zu sechs, höchstens drei je Dokument. Jede Stelle trägt
   `cite` und die Quelle; sie wird als Quelle der Wissensquelle verlinkt, nicht des Repositorys.
2. **Eine Mindestähnlichkeit für die Zusammenstellung des Pakets:** Kosinusähnlichkeit 0,55 für Dokumentstellen und
   Textstellen-Treffer (`concept_hits`), einstellbar über `CODENA_EVIDENCE_MIN_SIMILARITY`. Gemessen mit bge-m3: passende
   Stellen 0,58–0,69, Fragen ohne Bezug zum Bestand bis 0,51. Liegt nichts darüber, bleibt der Baustein leer, statt
   schwache Treffer zu zeigen. Erkenntnisse behalten ihre eigene Schwelle (0,45, `insight_relevance.py`). Code zu
   genannten Namen hängt weiter am eindeutigen Namen, nicht an einer Ähnlichkeit.
3. **Gesucht wird nur in den Dokumentquellen, exakt über einen Index auf `document_chunks.source_id`** (Migration 0068).
   Der gefilterte Vektorindex tastete sonst alle Code-Abschnitte ab (Syncope mit Jira: 1,4–3 s statt unter 0,7 s).
4. **Zitate auf Dokumente**, die ein Werkzeug geliefert hat, entfernt die Zitatprüfung nicht mehr; `read_document` findet
   Ordnerdokumente auch über den absoluten Pfad oder nur den Dateinamen.

**Wann neu entscheiden:** Ein anderes Einbettungsmodell (eigener Wert messen), oder Dokumentquellen mit sehr vielen
Abschnitten machen die exakte Suche langsam (dann gefilterter Vektorindex je Quelle).
