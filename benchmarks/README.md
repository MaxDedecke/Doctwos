# Benchmarks: Codena-MCP und lokale Modelle

Zusammenfassung aller Messungen vom 02.10. bis 17.11.2026. Die Einzelberichte, Protokolle und Auswertungsskripte
der Kapitel 1 bis 8 sind hier zusammengefasst und aus dem Repository entfernt. Ihr letzter Stand mit den
HTML-Berichten liegt lokal unter `~/codena-berichte/benchmarks/qwen_mcp_stand_2026-11-17/`, die Rohdaten
nicht versioniert unter `qwen_mcp/results/raw/`.

Im Repository bleibt der Harness von Kapitel 9 (`qwen_mcp/`), mit dem neu gemessen wird.

## Ergebnis in fünf Sätzen

1. **Das Modell entscheidet über die Qualität, nicht die Schnittstelle.** GPT-6-Luna erreicht mit Shell oder MCP
   92 bis 95 % der Rubrikpunkte, Qwen3-8B mit der besten MCP-Fassung 45 %.
2. **MCP hilft vor allem kleinen Modellen.** Bei Qwen3-8B war MCP oft die einzige Variante mit brauchbaren
   Antworten, und das meist nur bei COBOL.
3. **MCP spart keine Zeit, solange der Agent selbst sucht.** Die Kosten entstehen in den Modellzügen (4 bis 6 s je
   Zug), nicht im Index (30 bis 150 ms je Aufruf). Erst ein serverseitig vorbereitetes Beweispaket in einem Zug
   (`answer_context`) senkte Zeit und Tokens belegt.
4. **Gewinne an bekannten Fragen tragen nicht automatisch.** An neuen Fragen fiel Qwen mit MCP v2 von 45 % auf 17 %.
   Verbesserungen, die an einer Frage diagnostiziert wurden, verschlechterten andere.
5. **Kapitel 9 legt die Modellklasse fest (E-17):** `qwen3-coder:30b` mit 32k Kontext ist das kleinste Modell mit
   mehrheitlich brauchbaren Antworten in beiden Sprachen. `qwen3:8b` reicht nur für Demo- und Notbetrieb.

## Methode (alle Kapitel)

- **Bestände:** AWS CardDemo (COBOL) und Apache Syncope (Java), beide in Codena indiziert, Checkout auf demselben Commit.
- **Gruppen:** `none` (nur die Frage), `local` (Dateizugriff: `list_dir`, `grep`, `read_file`; bei Codex die Shell),
  `mcp` (Codena-MCP über Streamable HTTP). Gleicher Systemtext, gleiche Frage, gleiche Seeds.
- **Rubrik:** gewichtete Prüfpunkte je Aufgabe aus Datei, Einheit, Zeilenbeleg und fachlicher Aussage. Die Prüfung
  erfolgt maschinell per Regex und ohne Modell als Richter. Strafpunkte für erfundene Angaben. „Brauchbar“ heißt
  Rubrik ≥ 0,5.
- **Statistik:** gepaarte Differenzen je (Aufgabe, Wiederholung), 95-%-Cluster-Bootstrap über Aufgaben,
  exakter Vorzeichen-Permutationstest. Für die vier Hauptkennzahlen gilt die Schwelle p < 0,0125 (Bonferroni).
- **Festlegung vorab:** Aufgaben, Rubrik und Hypothesen wurden vor jedem gewerteten Lauf per SHA-256 eingefroren
  (`manifest_*.json`).
- **Grenzen:** wenige Aufgaben (6 bis 18), die Regex-Rubrik prüft Begriffe und nicht Bedeutung, und der
  Größenvorteil des Index (zweistellige GB) wurde nie gemessen.

## Kapitel 1 und 2: erste MCP-Fassung (02.10.2026)

6 Aufgaben (C1-SIGNON, C2-BILLPAY, C3-POSTING, J1-AUTHENTICATE, J2-LOCKOUT, J3-CREATE-USER) × 3 Gruppen ×
5 Wiederholungen = 90 Sitzungen je Modell.

| Modell | Rubrik none / local / mcp | brauchbar mcp | Zeit local → mcp | Eingabe-Tokens local → mcp |
|---|---|---|---|---|
| Qwen3-8B Q4, Ollama, 8k Kontext | 0,18 / 0,09 / 0,20 | 7 von 30 | 11,9 → 14,3 s | 5.000 → 11.700 (+134 %) |
| GPT-6-Luna, Codex CLI, Reasoning medium | 0,06 / 0,95 / 0,92 | 30 von 30 | 33,4 → 35,2 s | 81.000 → 127.800 (+57 %) |

- MCP gegenüber Dateizugriff: Qwen +11 Prozentpunkte (p = 0,06), Luna −3 Prozentpunkte (p = 0,067). Beide
  Unterschiede sind nicht abgesichert.
- Alle sieben brauchbaren Qwen-Antworten mit MCP kamen aus COBOL-Aufgaben (C2, C3). Bei Java scheiterte Qwen an der
  Suche: `Klasse.methode` wurde nicht gefunden, nur `Klasse#methode`.
- Der einzige belegte Effekt sprach gegen MCP: mehr Eingabe-Tokens bei beiden Modellen.
- Ohne Werkzeuge erfand Qwen Dateinamen, Luna antwortete „unbelegt“.

### Warum der Index im Benchmark nicht schneller macht

Analyse vom 02.10.2026 über 180 Sitzungen und 368 auditierte MCP-Aufrufe:

| Messgröße | Wert |
|---|---|
| Serverzeit je Aufruf | `get_code_entity` 29 ms, `search_code` 145 ms, `get_call_flow` 52 ms |
| Anteil Serverzeit an einer Luna-Sitzung | 1,4 s von 35 s (4 %) |
| Zeit je Modellzug | 4,0 bis 6,6 s |
| Aufrufe je Sitzung (Luna) | MCP 7,9, Shell 4,1 |
| Index bei 7,5-facher Größe | `search_code` 100 → 168 ms (sublinear) |
| `grep` über 48 MB / 800 MB | 0,06 s / 1,2 s (linear, etwa 1,5 ms/MB) |

Die Kosten entstehen in der Zahl der Modellzüge. Der Agent las mit MCP Entität für Entität und blätterte seitenweise,
wo die Shell einen Block am Stück las. `search_code` lieferte im Mittel 10.800 Zeichen und war in 57 % der Fälle
gekürzt. Daraus entstanden die Maßnahmen der folgenden Kapitel: ein Aufruf mit vollständigem Kontext, tolerante
Namensauflösung, dichte Treffer und beim Indexieren berechnete Fakten.

## Kapitel 3: MCP v2 mit `explain_symbol` (02.10.2026)

Neu waren ein Werkzeug mit Quelltext, Aufrufern, Aufgerufenen und Datenzugriffen, eine tolerante Namenssuche und
kompakte Treffer. Gemessen wurde an denselben 6 Aufgaben mit 5 Wiederholungen.

- **Qwen:** Rubrik 0,20 → 0,45 (+25,7 Prozentpunkte, p = 0,0003). Das war die einzige vorab festgelegte Hypothese,
  die sich bestätigt hat. Leere Suchen fielen von 0,93 auf 0,30 je Sitzung. Aufrufe, Zeit und Tokens blieben
  unverändert.
- **Luna:** Rubrik unverändert bei 0,92. Bei Fragen zu einer einzelnen Methode halbierte sich der Aufwand (J1: 3,0
  statt 7,2 Aufrufe, −49 % Tokens). Bei ganzen COBOL-Programmen stieg er dagegen, weil Luna Paragraph für Paragraph
  abfragte (C3: 15,0 statt 10,2 Aufrufe).
- `explain_symbol` antwortete im Mittel in 101 ms. Der Server war nicht der Engpass.

## Kapitel 4 bis 6: neue Fragen und `answer_context` (02.10.2026)

- **Kapitel 4, Prüfung an 10 neuen Fragen** (H-C1 bis H-J5, 3 Wiederholungen): Qwen mit MCP v2 erreichte nur noch
  0,17, mit Dateizugriff 0,07. Der Gewinn aus Kapitel 3 war zum Teil auf die bekannten Fragen zugeschnitten. Luna
  erreichte mit der Shell 0,81 und mit MCP v2 0,74 (nicht abgesichert). Schwachstellen waren C5 (Copybook mit
  Verwendern: 0,02) und J4 (nur 6 von 13 Aufruferklassen aufgelöst).
- **Kapitel 5, Entwicklung von `answer_context`** (Beweispaket in einem Aufruf): Mit allen Werkzeugen wählte Qwen das
  neue Werkzeug kaum. Erst mit einer schlanken Werkzeugliste und Denkmodus nutzte es `answer_context` in 26 von 30
  Sitzungen. Bei gleicher Qualität (0,43 gegenüber 0,45) sanken die Aufrufe von 3,0 auf 1,0 und die Tokens um 66 %.
  Die Zeit stieg dafür von 18 auf 32 s.
- **Kapitel 6, Test an den neuen Fragen (v3):** Qwen 0,17 → 0,36 (+19 Prozentpunkte, p = 0,002), 14 von 30 Antworten
  brauchbar statt 5. Die Eingabe-Tokens sanken um 56 %. Einschränkung: Die Fragen waren beim Entwurf bekannt.

## Kapitel 7 und 8: der Server führt das Beweispaket selbst aus (02.10.2026)

Der Server führt `answer_context` als ersten Schritt aus (Prefetch, wie im Chat). Das Paket enthält Fakten je
Paragraph oder Methode: Meldungstexte, gesetzte Codes und berechnete Felder. Die Absatzauswahl erfolgt zusätzlich per
Embedding, und die Aufrufkette wird bis Tiefe 2 verfolgt.

| Fassung | Rubrik neue Fragen | Zeit | Tokens gesamt |
|---|---|---|---|
| v3 (Kapitel 6) | 0,36 | 32,4 s | 4.600 |
| v4 (Kapitel 7) | 0,37 | 24,5 s | 3.400 |
| v4.1 (Kapitel 8) | 0,40 | 23,3 s | 3.470 |

- Zeit und Tokens sanken belegt. Die Qualität stieg gegenüber v3 nicht belegt, gegenüber v2 schon (+22,7
  Prozentpunkte, p = 0,0006).
- In Kapitel 7 schnitt die Harness-Grenze von 6.000 Zeichen das Paket in 21 von 30 Läufen ab. v4.1 hielt die Größe in
  27 von 30 Läufen ein.
- Kapitel 8 war ein Entwicklungsdurchlauf und kein unabhängiger Test. C1 stieg von 0,02 auf 0,62, dafür fiel C4
  von 0,21 auf 0. Bei einem Paket von rund 5.500 Zeichen (8k Kontext) verdrängt jede neue Auswahl andere Belege.

## Retrieval-Messung (17.11.2026)

Prüft ohne Modell, ob die erwarteten Belegstellen in der Werkzeugantwort stehen (`harness/retrieval_eval.py`,
`retrieval_expect.json`). Gemessen wurde an den Aufgaben von Kapitel 9 vor und nach vier Verbesserungsrunden am
Beweispaket.

| Stand | `answer_context` mit der Frage | `search_code` |
|---|---|---|
| Ausgangsstand | 7 von 12 | 1 von 37 |
| nach Runde 4, Entwicklungsaufgaben | 4 von 6 | 5 von 28 |
| nach Runde 4, Kontrollaufgaben | 6 von 6 | 8 von 9 |
| Prüfaufgaben (Hold-out) | 4 von 6 | – |

## Kapitel 9: Team-Aufgaben und Modellklassen (17.11.2026)

18 Entwickleraufgaben: 12 Team-Aufgaben (Einarbeitung, Änderungsstelle, Auswirkung, Fehlersuche, Batch-Job,
Review, Tests) und 6 Prüfaufgaben, die erst nach dem Umbau des MCP-Servers festgelegt wurden. Die Konfiguration
entsprach einem IDE-Agenten: alle MCP-Werkzeuge, kein Prefetch, Ollama mit Q4, höchstens 10 Werkzeugaufrufe und
2 bis 3 Wiederholungen. Gemessen wurde auf einer RTX A6000 (48 GB), `qwen3:8b` zusätzlich auf dem Laptop mit 8k Kontext.

Rubrik / Anteil brauchbarer Antworten:

| Modell (32k Kontext) | COBOL Dateizugriff | COBOL MCP | Java Dateizugriff | Java MCP | Median Zeit MCP |
|---|---|---|---|---|---|
| `qwen3:8b` (Laptop, 8k) | 0,13 / 11 % | 0,42 / 44 % | 0,07 / 0 % | 0,20 / 0 % | 17–22 s |
| `qwen3:8b` | 0,17 / 11 % | 0,41 / 39 % | 0,09 / 0 % | 0,27 / 11 % | 40–44 s |
| `qwen3:14b` (Teillauf, nur COBOL) | 0,23 / 20 % | 0,41 / 50 % | – | – | 41 s |
| `qwen3:32b` | 0,35 / 33 % | 0,44 / 61 % | 0,16 / 11 % | 0,18 / 0 % | 74–94 s |
| **`qwen3-coder:30b`** | 0,69 / 89 % | **0,70 / 78 %** | 0,50 / 56 % | **0,53 / 67 %** | 68–75 s |

Ohne Werkzeuge erreichte kein Modell mehr als 0,18. Ein Versuch, bei dem `search_code` das Beweispaket mitliefert,
verschlechterte die Team-Aufgaben (COBOL 0,66, Java 0,47) und wurde zurückgenommen. Die Zeiten stammen von einem Pod,
dessen CPU die GPU ausbremste. Die Reihenfolge der Modelle gilt, die absoluten Sekunden nicht.

**Folge:** Entscheidung E-17 (`docs/ENTSCHEIDUNGEN.md`). Offen bleibt der MCP-Vorsprung gegenüber reinem
Dateizugriff bei Java: 11 statt der geforderten 15 Prozentpunkte beim Anteil brauchbarer Antworten.

## Neu messen

Der Harness liegt in `qwen_mcp/`:

| Datei | Zweck |
|---|---|
| `harness/run.py` | Sitzungen gegen Ollama ausführen (Gruppen `none`, `local`, `mcp`) |
| `harness/score.py` | Rubrik je Sitzung |
| `harness/analyze_ch9.py`, `harness/compare_mcp_v2.py` | Auswertung je Modell (Bootstrap-Intervalle) und Vergleich zweier Server-Stände |
| `harness/retrieval_eval.py`, `retrieval_expect.json` | Retrieval-Messung ohne Modell |
| `tasks_team.json`, `tasks_team_holdout.json` | die 18 Aufgaben mit Musterlösung und Prüfpunkten |
| `manifest_ch9.json`, `manifest_ch9_holdout.json` | eingefrorene Prüfsummen der Aufgaben |
| `run_ch9_matrix.sh` | voller Lauf eines Modells: Team- und Prüfaufgaben, je 3 Gruppen |

```bash
cd benchmarks/qwen_mcp
./run_ch9_matrix.sh <kennung> http://localhost:11434 qwen3-coder:30b 32768
python3 harness/analyze_ch9.py results/raw/ch9n_<kennung>_team.jsonl
```

Voraussetzungen: laufender Codena-Stack mit indiziertem CardDemo und Syncope, Image `codena-backend-api:latest`
und `.env.local` mit `MCP_TOKEN` und den Pfaden der Checkouts (nicht versioniert). Für die Bewertung im Chat statt
über MCP gibt es `scripts/eval_chat.py`.
