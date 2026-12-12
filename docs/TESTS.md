# Codena – Tests

Stand: 12.12.2026. Die Suite ist unabhängig von einer CI: Ein Befehl fährt sie vollständig in Containern, gegen
Wegwerf-Datenbanken in einem eigenen Netz, mit gedeckeltem Speicher. Eine CI ruft dieselben Befehle auf; die
Regeln (Abdeckungsuntergrenzen, Testumgebung) stehen in den Projektdateien, nicht in einer CI-Datei.

```bash
scripts/test-suite.sh            # Lint, Backend, Parser, Frontend (Unit + Integration, mit Abdeckung)
scripts/test-suite.sh backend    # einzeln: lint | backend | parser | frontend | e2e
scripts/test-suite.sh e2e        # isolierter Stack mit Modell-Attrappe, alle Playwright-Specs
scripts/test-suite.sh all        # alles
```

Zusätzliche Argumente nach `--` gehen an pytest bzw. Vitest/Playwright, z. B.
`scripts/test-suite.sh backend -- -k chat` oder `scripts/test-suite.sh e2e e2e/golden-path.spec.ts`.
Voraussetzung ist nur Docker mit Compose ≥ 2.24; ein laufender Codena-Stack auf demselben Host bleibt
unberührt.

`lint` fährt die statischen Prüfungen der CI (Ruff-Prüfung und -Formatierung, Installer-Syntax, Skripttests,
`password_hash` nur an erlaubten Stellen); der Frontend-Teil prüft zusätzlich ESLint und die Design-Tokens. Damit ist
die Suite lokal nur grün, wenn auch diese CI-Jobs grün wären.

## 1. Ebenen

| Ebene | Was | Wo | Laufzeit |
|---|---|---|---|
| Unit | Reine Logik: Parser (COBOL, Java, Assembler, BMS, Shell, Maven) mit Golden Files, Validierungen, Zeitplanung, Retry, Rechte- und Bereichsregeln, Frontend-Bibliotheken | `parser/tests/`, `backend/tests/`, `frontend/lib/**/*.test.ts` | Sekunden |
| Integration | Echtes PostgreSQL mit pgvector, echtes Git, FastAPI-Testclient über die API mit Rollen und Projektgrenzen; Frontend-Komponenten in jsdom | `backend/tests/`, `parser/tests/`, `frontend/components/**/*.test.tsx` | ca. 2 Minuten je Teil |
| E2E | Gebauter Stack (Backend, Parser-Worker, Frontend, DB, Redis) im Browser: Anmeldung, Barrierefreiheit, Graph- und Link-Manager-Layout, goldener Pfad von der Git-Quelle über Parser und Suche bis zur belegten Chat-Antwort an der richtigen Zeile | `frontend/e2e/`, `scripts/testing/` | ca. 10 Minuten mit Image-Bau |
| Antwortqualität | Such- und Chat-Auswertung an echten Beständen (CardDemo, Syncope) mit dem Pilotmodell | `scripts/eval_search.py`, `scripts/eval_chat.py` | Minuten bis Stunden, braucht GPU |

Ersetzt werden nur Dienste außerhalb von Codena: Jira, Confluence, GitHub, GitLab und Bitbucket auf
HTTP-Ebene (`httpx.MockTransport`, `respx`), der Modellserver durch `scripts/testing/model_stub.py`.

## 2. Abdeckung

Untergrenzen knapp unter dem Stand vom 09.12.2026; sie melden Rückschritte und sollen keine Zahlen jagen.

| Teil | Stand | Untergrenze | Regel in |
|---|---|---|---|
| Backend | 87 % Zeilen | 85 % | `backend/.coveragerc` |
| Parser (ohne generierte ANTLR-Parser) | 91 % Zeilen | 89 % | `parser/.coveragerc` |
| Frontend | 82 % Zeilen, 68 % Zweige | 80 % Zeilen, 66 % Zweige | `frontend/vitest.config.ts` |

## 3. E2E mit Modell-Attrappe

`scripts/testing/e2e.sh` baut den Arbeitsstand als Images mit Tag `e2e` und startet ihn als Compose-Projekt
`codena-e2e` (`scripts/testing/compose.e2e.yml`): eigene Container, Ports 18000/13000 nur auf 127.0.0.1,
Datenbank im tmpfs, Repos und Logs in einem Arbeitsordner, der danach gelöscht wird. Playwright läuft im
offiziellen Image passend zur Version im Lockfile.

Die Attrappe spricht die Ollama-Schnittstelle und antwortet deterministisch: Einbettungen als gehashter
Wortbeutel (ähnliche Texte, ähnliche Vektoren), im Chat zuerst ein `answer_context`-Aufruf für die genannten
Code-Namen, danach eine Antwort mit der ersten belegten Stelle. Damit prüft der goldene Pfad Codenas Teil
(Abruf, Werkzeugschleife, Belege, klickbare Quelle) bei jedem Lauf gleich; die Qualität eines echten Modells
misst `scripts/eval_chat.py`.

Stand 09.12.2026: 26 Specs grün, darunter beide goldenen Pfade (Suche öffnet die Code-Ansicht an der richtigen
Zeile; die Chat-Antwort im Evidenzmodus nennt die Quelle und öffnet sie dort). Der Normalmodus recherchiert
bewusst nicht und liefert deshalb keine Quellen.

Fehlersuche: `E2E_KEEP=1` lässt Stack und Arbeitsordner stehen (Playwright-Ergebnisse unter `results/`),
`E2E_SKIP_BUILD=1` nutzt vorhandene `e2e`-Images. Die Attrappe protokolliert jeden Modellzug knapp im
Containerlog und legt die letzte Anfrage unter `/tmp/last-chat.json` ab.

## 4. Regeln

- Neue Fachlogik bekommt Unit-Tests; was Datenbank, Rechte oder Projektgrenzen berührt, einen Integrationstest
  gegen die echte DB. Tests räumen ihre Daten selbst auf (Endpunkte committen).
- Parser-Änderungen: Golden-File-Regressionen unter `parser/tests/cobol_corpus/` sind blockierend (F-033).
- Neue Beweispaket-Bausteine: Eval-Fälle für COBOL und Java (`backend/tests/fixtures/`) und ein Unit-Test je
  Sprache (CLAUDE.md, MCP-Regel 5).
- Nie gegen Datenbank oder Redis eines laufenden Stacks testen.
