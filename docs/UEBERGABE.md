# Codena – Übergabe

Stand: 10.12.2026. Checkliste für die Übergabe an eine weitere Person oder ein Team. Abgehakt wird hier, die
offene Produktarbeit bleibt in [TODO.md](TODO.md). Geheimnisse, Adressen und Zugangsdaten stehen nicht in
diesem Dokument; es nennt nur, **was** übergeben werden muss und **wo** es heute liegt.

## 1. Vor der Übergabe im Repo erledigen

| Erledigt | Punkt | Abnahme |
|---|---|---|
| ☐ | Lizenzpunkte P1 schließen: O-390 und O-393 erledigt (10.12.2026). Offen: O-391 (verbindliche Kontaktadresse für das Quellcode-Angebot, beim Bundle-Build als `CODENA_NOTICE_CONTACT`, und Bestätigung durch den Lizenzverantwortlichen), O-401 (Python 3.12/3.13; O-400, alle Schwachstellen mit verfügbarem Fix, ist seit 10.12.2026 erledigt). | `scripts/sbom-scan.sh` ohne diese Funde, Lizenz-Job grün. |
| ☐ | Vollständiger Lauf `scripts/test-suite.sh all` auf dem Übergabestand. | Alle Teile grün, Abdeckung über den Untergrenzen in [TESTS.md](TESTS.md). |
| ☐ | CI auf `develop` grün (`.github/workflows/ci.yml`). | Letzter Lauf grün. |
| ☐ | Übergabestand von `develop` nach `main` bringen und taggen. `main` stand am 10.12.2026 auf dem Stand vom 05.12. (41 Commits zurück). | Tag auf `main`, Release-Hinweise in [DEPLOYMENT.md](DEPLOYMENT.md), Abschnitt 15. |
| ☐ | Zweite Person mit Reviewrechten einrichten ([ARBEITSLEITLINIE.md](ARBEITSLEITLINIE.md)); Branch-Schutz für `develop` und `main`. | Merge nur mit Review. |

## 2. Was außerhalb des Repos liegt

Diese Dinge sind nicht versioniert und gehen verloren, wenn sie nicht ausdrücklich übergeben werden.

| Erledigt | Gegenstand | Heute | Übergabe |
|---|---|---|---|
| ☐ | **Lizenz-Signierschlüssel** (Ed25519, key_id `codena-2026-12`). Öffentlicher Teil in `TRUSTED_KEYS` (`packages/codena-models/codena_models/licensing.py`), Ausstellen mit `scripts/codena_license.py issue` ([DEPLOYMENT.md](DEPLOYMENT.md), Abschnitt 19). | Nur auf dem Entwicklungsrechner des Eigentümers unter `~/.config/codena/`. | Verschlüsselt übergeben, zusätzlich offline sichern. Verlust heißt neuer Schlüssel und neue Images. |
| ☐ | **Ausgestellte Lizenzen**, u. a. Fujitsu-Evaluation bis 31.01.2027. | `~/codena-berichte/lizenzen/` | Mit dem Schlüssel übergeben. |
| ☐ | **Berichte und Messungen**: Eval-Läufe, Benchmarks, Grenzfall-Satz (`grenzfaelle-v1`), Katalogtest, DRV-Abgleich (`drv/`), SBOM-Scans, Schwachstellenanalyse, Handbuch-PDF, Pitch, Deployment-Notiz für die GPU-Maschine. | `~/codena-berichte/` (enthält auch Fremdmaterial, das nicht zu Codena gehört). | Nur die Codena-Teile übergeben. Hold-out-Satz ausdrücklich benennen und einfrieren (Regel 2 der Arbeitsleitlinie). |
| ☐ | **Begleitrepo der Pilotinstallation** (Compose, Skripte, Update-Anleitungen). | Privates GitHub-Repo `doctus-deploy-1`, lokal unter `dist/`. | Zugriff erteilen. |
| ☐ | **Container-Images** `codena-*` (Tags `pilot-JJJJMMTT`). | GitHub Container Registry des Eigentümers. | Lese- und Schreibrechte oder eigene Registry; Bauweg in [DEPLOYMENT.md](DEPLOYMENT.md), Abschnitt 4.3. |
| ☐ | **Lokale Daten** `data/` (ca. 6 GB) und `repos/` (ca. 1 GB) der Entwicklungsumgebung. | Entwicklungsrechner, nicht versioniert. | Nicht übergeben; mit `./install.sh` und eigenen Quellen neu aufbauen. |
| ☐ | **`.env`** der Entwicklungs- und Pilotumgebungen. | Je Umgebung auf dem Host. | Nicht kopieren; der Installer erzeugt neue Schlüssel. Pilot-`.env` bleibt beim Betreiber. |

## 3. Zugänge und Umgebungen

| Erledigt | Umgebung | Hinweis |
|---|---|---|
| ☐ | GitHub-Repo `Doctwos` | Rechte für die neue Person; Repo-Name ist historisch, das Produkt heißt Codena (E-21). |
| ☐ | Testserver (Root-Server mit Plesk) | Pilot-Stack auf Ports 3000/8000 und Test-Keycloak auf 8080 (seit 02.12.2026). Keycloak ist öffentlich über HTTP erreichbar: nach Testende stoppen. SSH-Zugang neu ausstellen, nicht den Schlüssel des Eigentümers weitergeben. |
| ☐ | Pilotmaschine beim Kunden (GPU) | Betrieb als Nutzer in der Gruppe `docker`, ohne sudo. Zugang läuft über den Kunden. |
| ☐ | Ansprechpartner beim Pilotkunden und Lizenzverantwortlicher | Namen und Kanäle persönlich übergeben. |

## 4. Pilotstand (17.12.2026)

- Ausgerollt: Images `codena-*:pilot-20261217` (Commit `c338c96`) mit Lizenzpflicht (`CODENA_LICENSE_REQUIRED=1`),
  Migrationen bis 0067. Seitdem vier Images: die Datenbank läuft im eigenen `codena-db` (pgvector 0.8.7) statt
  `pgvector/pgvector:0.8.6`. Ollama 0.40.21 mit `OLLAMA_NO_CLOUD=1`. Asana, OpenProject, Teams-Bot und Auswertung sind
  dort aus.
- Modelle: Standardprofil `qwen3-coder:30b` (E-17), Embeddings `bge-m3`. Zusätzlich ein Testprofil „Qwen4 35B (Test)“;
  ein Vergleich gegen das Standardprofil steht aus.
- **Lizenz läuft am 31.01.2027 ab**, die Nachfrist dauert 14 Tage, ab 15.02.2027 sperrt sich die Installation. Rechtzeitig
  eine neue Lizenz ausstellen (Abschnitt 2).
- Auf der Pilotmaschine heißen einige Dinge noch nach dem alten Namen (`doctus-*`, Datenbankname `doctus`). Die Proxy-Datei
  `docker-compose.proxy.yml` liegt nur dort. `setup-env.sh` nie erneut ausführen.
- Rückweg: nur mit DB-Sicherung von vor dem Update und dem vorherigen Image-Tag ([DEPLOYMENT.md](DEPLOYMENT.md), Abschnitt 12);
  für `pilot-20261205` zusätzlich dessen Compose-Stand aus dem Begleitrepo (README dort).

## 5. Einstieg für die neue Person

**Lesereihenfolge:** [README.md](../README.md) → [ARBEITSLEITLINIE.md](ARBEITSLEITLINIE.md) → [TODO.md](TODO.md) →
[ENTSCHEIDUNGEN.md](ENTSCHEIDUNGEN.md) → [ARCHITEKTUR.md](ARCHITEKTUR.md) → je nach Aufgabe [PARSER.md](PARSER.md),
[ERKENNTNISSE.md](ERKENNTNISSE.md) und [DEPLOYMENT.md](DEPLOYMENT.md). [CLAUDE.md](../CLAUDE.md) richtet sich an
KI-Agenten und protokolliert die beauftragten Ausbaustufen.

**Erste Schritte:**

1. `./install.sh` auf einem Rechner mit Docker; Frontend unter `http://localhost:3000`.
2. `scripts/test-suite.sh` einmal vollständig laufen lassen.
3. Eine Git-Quelle (z. B. CardDemo) anlegen und eine Frage im Chat bis zur Originalstelle verfolgen.

**Stolpersteine:**

- Tests nie gegen `db`/`redis` eines laufenden Stacks. `scripts/test-suite.sh` nutzt eigene Wegwerf-Datenbanken.
- Auf Rechnern mit wenig Speicher Testläufe mit Deckel (`--memory`, `--cpus`, Vitest `--maxWorkers=2`).
- Keine Testlizenz mit Enddatum dauerhaft in die Entwicklungs-DB einspielen, sonst sperrt sich der Stack.
- Modelländerung = Alembic-Migration + Version in `codena_models/__init__.py` + Backend **und** Parser neu bauen.
- Parser-Änderungen: Golden Files unter `parser/tests/cobol_corpus/` sind blockierend.

## 6. Schwierige Stellen im Code

Diese Dateien sind groß und laut Arbeitsleitlinie (Regel 4) dort zu zerlegen, wo man ändert:

| Datei | Zeilen |
|---|---|
| `parser/connectors/git.py` | 1.727 |
| `frontend/components/KnowledgeGraphView.tsx` | 1.641 |
| `parser/java/resolution.py` | 1.608 |
| `frontend/components/SplitPaneWorkspace.tsx` | 1.405 |
| `parser/cobol/parse.py` | 1.310 |
| `backend/mcp_server.py` | 1.276 |
| `parser/java/relationships.py` | 1.246 |
| `parser/tasks/link_builder.py` | 1.218 |

Insgesamt haben 22 Quelldateien ohne generierten Code und ohne Tests mehr als 800 Zeilen. Am 10.12.2026 wurden die
größten Brocken ohne Verhaltensänderung zerlegt: Wissensgraph-API (Knoten und Nachbarschaft in
`backend/services/graph_nodes.py`, `graph_neighborhood.py`), Chat-Retrieval (`chat_retrieval_scopes.py`,
`chat_code_focus.py`), Link-Builder (`link_entity_context.py`, `link_run_lock.py`), `app/page.tsx` (Hooks unter
`frontend/hooks/`), Code-/Dokument-Panel (`frontend/components/workspace/`) und Wissensgraph-Inspektor
(`frontend/components/graph/`). Der Kern des Produkts, das
Beweispaket, liegt in `backend/services/answer_context.py` und wird von Chat und MCP gemeinsam genutzt.
