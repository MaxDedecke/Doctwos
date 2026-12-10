# Codena

> **Proprietär, eingeschränkte Nutzung.** Codena ist private, nicht quelloffene Software. Nutzung, Vervielfältigung,
> Änderung, Betrieb oder Weitergabe dieses Repositorys sind ohne vorherige schriftliche Zustimmung des Eigentümers
> nicht gestattet.

Codena ist ein On-Premise-Wissensassistent für große Altbestände. Fragen in natürlicher Sprache werden mit
klickbaren Belegen bis zur Zeile im Originalcode und in den angebundenen Wissensquellen beantwortet. Programme,
Abschnitte, Aufrufe, Datenzugriffe und Abhängigkeiten lassen sich in Code-Viewer, Ablauf- und Abhängigkeiten-View
sowie im Wissensgraphen verfolgen. Schwerpunkt sind COBOL- und Java-Bestände.

## Dokumentation

| Thema | Dokument |
|---|---|
| Arbeitsleitlinie (dauerhafte Regeln) | [docs/ARBEITSLEITLINIE.md](docs/ARBEITSLEITLINIE.md) |
| Offene Arbeit, priorisiert | [docs/TODO.md](docs/TODO.md) |
| Festgelegte Entscheidungen | [docs/ENTSCHEIDUNGEN.md](docs/ENTSCHEIDUNGEN.md) |
| Übergabe-Checkliste | [docs/UEBERGABE.md](docs/UEBERGABE.md) |
| Installation und Betrieb (inkl. SSO, CI, Ordner, Lizenz) | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |
| Benutzerhandbuch | [docs/benutzerhandbuch-codena.html](docs/benutzerhandbuch-codena.html) |
| Architektur: Datenmodell, Rechte, Import, Panels, Gestaltung | [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md) |
| Parser: neue Sprache, Mainframe-COBOL, Java | [docs/PARSER.md](docs/PARSER.md) |
| Erkenntnisse und Änderungspakete | [docs/ERKENNTNISSE.md](docs/ERKENNTNISSE.md) |
| Lizenzen und Provenienz | [docs/OSS-CLEARING.md](docs/OSS-CLEARING.md) |
| Benchmarks (Messgrundlage für E-17) | [benchmarks/README.md](benchmarks/README.md) |
| Hinweise für KI-Agenten | [CLAUDE.md](CLAUDE.md) |

## Funktionen

**Code verstehen**
- Eigene Parser für COBOL (IBM, GnuCOBOL, Micro Focus; fest und frei, EBCDIC, eingebettetes SQL und CICS),
  JCL, BMS, Java mit Maven, XSLT, Shell, JSP und HTML
- Programme, Copybooks, Sections, Paragraphen, Datenfelder, Klassen und Methoden als Entitäten mit Start- und
  Endzeile; Copybooks werden nie in den Programmtext expandiert
- Aufrufe, Einbindungen, Datenzugriffe lesend und schreibend, Vererbung; Unaufgelöstes bleibt als Lücke sichtbar
- Golden-File-Korpus für den COBOL-Parser

**Wissen anbinden**
- Git (GitHub, GitLab auch selbst gehostet, Bitbucket) inkrementell und wiederaufsetzbar für große Monorepos
- Confluence Server/Data Center, Jira, GitLab Issues mit Kommentaren, WebDAV, überwachte Ordner, Upload
- Office, PDF mit OCR-Rückfall, Word 97 und RTF; Topics als Hierarchie und Klassifizierung
- Geprüfte Erkenntnisse mit Vier-Augen-Freigabe und Versionsbindung; Änderungspakete mit Maven-/CI-Ergebnissen

**Arbeiten**
- Chat mit Belegpaket (`answer_context`), Quellenfiltern, Topics, gespeicherten Abfragen und Paketen
- Arbeitsfläche mit bis zu vier Panels, Monaco-Code-Viewer, Webansicht für Tickets und Wikiseiten
- Ablauf-View, Abhängigkeiten-View, Wissensgraph, Link-Manager, globale Suche, Job Center
- MCP-Server für KI-Agenten und IDE-Erweiterungen; Deutsch und Englisch, helles und dunkles Design

**Betrieb und Sicherheit**
- On-Premise per Default, offline installierbar; Chat und Embeddings über lokale oder interne Modellserver,
  Cloud-Modelle nur nach ausdrücklicher Freigabe
- Passwort-Login (Argon2id) und optional SSO (OIDC), Team- und Projektrechte, verschlüsselte Inhalte und Zugangsdaten
- Diagnosepaket ohne Inhalte, begrenzte Protokolle, Healthchecks, Testlizenz mit Ablaufdatum

## Architektur

| Schicht | Technik |
|---|---|
| Frontend | Next.js 16, React 18, Tailwind CSS, Monaco Editor (`frontend/`) |
| Backend | FastAPI, SQLAlchemy, Alembic (`backend/`) |
| Worker | Celery: Parser, Link-Worker, Beat (`parser/`) |
| Datenmodell | gemeinsames Paket `packages/codena-models` |
| Datenbank | PostgreSQL mit pgvector (HNSW, 1024 Dimensionen) |
| Queue | Valkey 8 (Redis-kompatibel) |
| Modelle | Embeddings `bge-m3`; Chat über KI-Profile (lokal, intern oder Cloud-Opt-in) |

Der Standard-Stack enthält `frontend`, `backend-api`, `parser-worker`, `parser-beat`, `link-worker`, `db` und
`redis`. Das mitgelieferte Ollama (`local-ollama`) und der Deployer für lokale Modellcontainer (`deployer`) sind
optionale Compose-Profile.

## Installation

```bash
git clone --branch main https://github.com/MaxDedecke/Doctwos.git codena
cd codena
./install.sh
```

Der Installer legt `.env` mit erzeugten Schlüsseln an, baut die Images, startet den Stack und zeigt das erzeugte
Administratorpasswort einmal an. Frontend unter `http://localhost:3000`, Backend unter `http://localhost:8000`.
Offline-Paket, Image-Auslieferung, Modellserver, SSO, TLS, Sicherung und Fehlerbehebung:
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Entwicklung

Entwickelt wird auf `develop`; `main` ist der Auslieferungszweig.

```bash
# Frontend
cd frontend && npm ci && npx tsc --noEmit && npm test

# Backend und Parser (je eigene Umgebung, beide brauchen das Datenmodell)
python -m pip install ./packages/codena-models
cd backend && python -m pytest tests/
cd parser && python -m pytest tests/

# Lint und Format (wie im CI-Job python-quality)
python -m pip install -r requirements-lint.txt
python -m ruff check backend parser packages
python -m ruff format --check backend parser packages
```

Tests laufen gegen eine eigene Wegwerf-Datenbank, nie gegen `db`/`redis` eines laufenden Stacks. Datenbankgestützte
Parser-Integrationstests: `docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile test run --rm
parser-test python -m pytest tests/test_t51_integration.py -q`. Parser-Änderungen erfordern die Golden-File-Tests
unter `parser/tests/cobol_corpus/`. Eine Modelländerung braucht eine Alembic-Migration in `backend/alembic/`, eine
neue Versionsnummer in `codena_models/__init__.py` und neu gebaute Backend- und Parser-Images.

## Verzeichnisse

```text
frontend/   Next.js-Arbeitsfläche und UI-Komponenten
backend/    FastAPI, Anmeldung, Chat und Belegpaket, MCP-Server, Migrationen
parser/     Celery-Worker, Connectoren, Sprachparser, Persistenz
packages/   gemeinsames Datenmodell codena-models
deployer/   optionaler Dienst für lokale Modellcontainer
ide/        VS-Code-Erweiterung und Language Server
config/     Feature-Konfiguration
scripts/    Installation, Offline-Paket, Diagnose, Prüf- und Eval-Skripte
benchmarks/ Benchmark-Zusammenfassung und Harness (Messgrundlage für E-17)
docs/       Leitlinie, TODO, Entscheidungen, Übergabe, Betrieb, Architektur, Parser, Erkenntnisse, Handbuch
```

## Lizenz

Alle Rechte vorbehalten. Drittkomponenten und Modellgewichte behalten ihre eigenen Lizenzen und Pflichten
(`docs/OSS-CLEARING.md`).
