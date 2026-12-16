# Codena — Lizenz-/Provenienzbericht (NF-003, AP-9)

Release-Voraussetzung für alle Bestandteile, die im Betrieb tatsächlich
ausgeliefert werden: Python-
(Backend, Parser), Node-Abhängigkeiten (Frontend), Container-Basisimages und
die beiden Ollama-Modelle. Wird laufend über die CI-Jobs `licenses` (Code)
gepflegt — für die Container-Images und Modelle ist die Prüfung manuell und
muss vor jedem Release wiederholt werden (siehe Abschnitt „Nicht automatisch
geprüft" unten).

Wichtig für die Interpretation eines externen Scanners: Die Allowlist und die
Ausnahmelisten definieren die Codena-Freigabepolitik, sie behaupten nicht, dass
ein Scanner keinerlei Lizenzbefund ausgeben wird. LGPL-, MPL- und CC-BY-Artefakte
bleiben bei einer strengen „nur MIT/BSD/Apache"-Richtlinie sichtbare Treffer,
werden hier aber als begründete, nicht blockierende Ausnahmen behandelt. Ein
Clearing mit dieser Policy kann daher grün sein, obwohl ein Rohscan Treffer
meldet.

Der Bericht ist außerdem kein Open-Source-Lizenzhinweis für Codena selbst:
Das eigene Projekt ist laut `README.md` „All rights reserved". Für eine
Weitergabe braucht Codena daher zusätzlich eine eigene Nutzungs-/Lieferlizenz.

**Regel (CLAUDE.md):** strikt Open Source, nur MIT/BSD/Apache-2.0. Jede
Abhängigkeit mit abweichender Lizenz braucht eine benannte, begründete
Ausnahme hier **und** in `scripts/license_exceptions_python.json` /
`scripts/license_exceptions_node.json`.

**Stand 31.07.2026:** Ein Fund (`Unidecode`, GPL-2.0-or-later, transitiv über
`mcp-atlassian`) verstieß gegen diese Regel und war nicht freigegeben, CI-Job
`licenses` bewusst rot. **Update 08.08.2026: gelöst.** Ein MIT-lizenziertes
Shim-Paket (`backend/vendor/unidecode_shim/`) ersetzt die GPL-Abhängigkeit
vollständig — `mcp-atlassian` selbst bleibt unverändert, die eine Funktion,
die es aus `Unidecode` nutzt, wurde unter MIT nachgebaut. `licenses` ist
seitdem grün, kein Release-Blocker mehr. Details: `docs/ENTSCHEIDUNGEN.md`
E-7, `backend/vendor/unidecode_shim/README.md`.

---

## 1. Python — Backend (`backend/requirements.txt`)

O-324 pins the official `mcp` SDK (MIT, seit 10.12.2026 `mcp==1.30.0`) directly for the inbound server; it
uses the bundled `mcp.server.fastmcp` module. Seit O-393 (10.12.2026) steht `mcp-atlassian==0.24.10`, das das
eigenständige `fastmcp` 3.4.13 (Apache-2.0) mitbringt und mit ihm `orjson` und `pathspec` (MPL-2.0, siehe Tabelle).

Geprüft mit `pip-licenses` gegen `scripts/license_allowlist_python.txt`
(alle MIT-/BSD-/Apache-2.0-Varianten plus PSF-2.0 und Unlicense/Public
Domain, wie sie pip-licenses tatsächlich meldet). 145 installierte Pakete
(inkl. transitiver Abhängigkeiten), davon drei Ausnahmen (Stand 06.10.2026,
CI-Skript im `python:3.11-slim`-Container erneut gelaufen, grün; seit der
E-7-Lösung vom 08.08.2026 unverändert drei statt vorher vier, seit O-393 am 10.12.2026 fünf):

| Paket | Lizenz | Status | Begründung |
|---|---|---|---|
| `psycopg2-binary` | LGPL-3.0-or-later | akzeptiert | Reiner DB-Treiber, unverändert, dynamisch verlinkt — keine Copyleft-Pflicht für Codena selbst. Seit AP-0 gesetzt. |
| `certifi` | MPL-2.0 | akzeptiert | Transitiv über `httpx`/`requests` (CA-Bundle). Datei-basierte Weak-Copyleft-Lizenz, unverändert eingebunden, De-facto-Standardabhängigkeit im Python-Ökosystem. |
| `mcp-atlassian` | von pip-licenses als „UNKNOWN" gemeldet | akzeptiert | PyPI-Metadaten tragen keinen License-Classifier. Tatsächliche Lizenz laut Quell-Repo (`github.com/sooperset/mcp-atlassian/blob/main/LICENSE`, geprüft 31.07.2026): **MIT**. Nur eine Metadatenlücke beim Upstream-Projekt, kein Verstoß. |
| `orjson` | MPL-2.0 AND (Apache-2.0 OR MIT) | akzeptiert (10.12.2026) | Transitiv über `fastmcp` 3 (`mcp-atlassian`, O-393). JSON-Bibliothek, unverändert als Wheel eingebunden; MPL-2.0 ist dateibasiert und betrifft nur die eigenen Dateien des Pakets. Vom Auftraggeber freigegeben wie `certifi`. |
| `pathspec` | MPL-2.0 | akzeptiert (10.12.2026) | Transitiv über `fastmcp` 3 (`mcp-atlassian`, O-393). Reines Python, unverändert eingebunden; Begründung wie `orjson`. |

`Unidecode` (GPL-2.0-or-later, transitive Pflichtabhängigkeit von
`mcp-atlassian`) stand bis 08.08.2026 hier als nicht freigegebener,
blockierender Fund. Gelöst durch `backend/vendor/unidecode_shim/` — ein
MIT-lizenziertes Paket, das sich selbst als `unidecode` deklariert, sodass
`pip` `mcp-atlassian`s `unidecode>=1.3.0`-Anforderung dagegen auflöst statt
das echte PyPI-Paket zu laden. `pip-licenses` meldet seitdem `unidecode`/MIT
(Teil der normalen Allowlist, keine Ausnahme mehr nötig). Details:
`docs/ENTSCHEIDUNGEN.md` E-7, `backend/vendor/unidecode_shim/README.md`.

Alle übrigen 142 Pakete tragen eine erlaubte Lizenz (MIT/BSD/Apache-2.0 oder
gleichwertige Varianten wie `MIT-0`, `MIT-CMU`, `PSF-2.0`, `The Unlicense`).
Seit dem letzten Stand dazugekommen, alle auf der Allowlist: `mammoth` 1.12.0
(BSD-2-Clause), `Markdown` 3.10.2 (BSD-3-Clause), `Pillow` 12.3.0 (MIT-CMU, früher
HPND), `argon2-cffi` 25.1.0 (MIT), `joserfc` 1.7.5 (BSD), `itsdangerous` 2.2.0 (BSD),
`python-docx` 1.2.0 (MIT), `pypdf` 6.16.1 (BSD-3-Clause), `redis` (Client) 8.0.1 (MIT).

## 2. Python — Parser (`parser/requirements.txt`)

Gleiche Prüfung, 60 installierte Pakete (Stand 06.10.2026, grün). Drei Ausnahmen: `psycopg2-binary`
(LGPL-3.0) und `certifi` (MPL-2.0), beide oben begründet, sowie `pypdfium2` (siehe unten). `mcp-atlassian`/`unidecode` sind hier **nicht**
installiert — der Parser-Service braucht keinen Confluence-/Jira-Client.

**Office-Formate (06.10.2026):** `openpyxl==3.1.5` (MIT) mit `et_xmlfile` (MIT) für Excel und `python-pptx==1.0.2`
(MIT) mit `lxml` (BSD-3-Clause) und `XlsxWriter` (BSD) für PowerPoint; Versionen und Lizenzen mit `pip-licenses`
im Parser-Image geprüft, alle auf der Allowlist. Ebenfalls geprüft: `pytesseract` 0.3.13 (Apache-2.0),
und `psutil` 7.2.2 (BSD-3-Clause). `pytesseract` ist nur ein Python-Wrapper um das Systemprogramm
`tesseract` (siehe „Nicht automatisch geprüft").

**PDF-Rendering (06.10.2026):** `pypdfium2==5.14.0` ersetzt `pdf2image` (MIT) samt dem GPL-lizenzierten
Debian-Paket `poppler-utils`, damit das Parser-Image kein GPL-Programm für PDFs mehr enthält.
`pip-licenses` meldet `BSD-3-Clause, Apache-2.0, dependency licenses`; das steht deshalb als begründete
Ausnahme in `scripts/license_exceptions_python.json`. Das Wheel bündelt PDFium (BSD-3-Clause/Apache-2.0)
und dessen Fremdbibliotheken (abseil, agg, lcms, libjpeg-turbo, libpng, zlib, OpenJPEG, ICU, LLVM-libc,
simdutf, fast_float); alle mitgelieferten `BUILD_LICENSES` am 06.10.2026 geprüft, kein GPL/LGPL.
Verwendet nur in `parser/utils.py` (OCR-Fallback für Bild-PDFs); Ende-zu-Ende-Test:
`parser/tests/test_pdf_ocr_render.py`. Verwendet in `parser/connectors/office.py` (Ordner, WebDAV,
Upload, Confluence-Anhänge). `olefile==0.47` (BSD-2-Clause) liest den OLE-Container des binären Word-Formats
(`parser/connectors/msdoc.py`); den RTF-Leser (`rtf.py`) hat Codena selbst geschrieben, er hat keine Abhängigkeit. Bewusst
kein antiword/catdoc (GPL) und kein LibreOffice (Größe, MPL/LGPL-Mischlizenz) als Konverter.

### Python-Entwicklungswerkzeuge (O-064, 06.09.2026)

| Paket | Version | Lizenz | Herkunft / Verwendung |
|---|---|---|---|
| `ruff` | `0.16.6` | MIT | [Astral / Ruff](https://github.com/astral-sh/ruff), [Release auf PyPI](https://pypi.org/project/ruff/0.16.6/). `License-Expression: MIT` in den installierten Wheel-Metadaten geprüft. Gepinnt in `requirements-lint.txt`; ausschließlich lokales Entwicklungswerkzeug und CI-Job `python-quality`, keine Installation über die Runtime-Requirements. |
| `coverage` | `7.13.5` | Apache-2.0 | [coveragepy](https://github.com/nedbat/coveragepy), [Release auf PyPI](https://pypi.org/project/coverage/7.13.5/). `License: Apache-2.0` in den Wheel-Metadaten geprüft (09.12.2026). Gepinnt in `backend/requirements-dev.txt` und `parser/requirements-dev.txt`; misst im CI die Testabdeckung, keine Runtime-Abhängigkeit. |

Ruff und coverage erfüllen die reguläre Lizenz-Allowlist; keine Ausnahme erforderlich.
Die Runtime-Lizenzprüfung bleibt auf die ausgelieferten Abhängigkeiten begrenzt.

## 3. Node — Frontend (`frontend/package.json`, nur `dependencies`)

Geprüft mit `license-checker --production` gegen
`scripts/license_allowlist_node.txt`. 327 Pakete (Stand 06.10.2026, grün; 05.09.2026: `@tanstack/react-virtual`
+ `@tanstack/virtual-core` für O-036 hinzugekommen, beide MIT, keine neue
Ausnahme nötig), vier Ausnahmen:

| Paket | Lizenz | Status | Begründung |
|---|---|---|---|
| `@img/sharp-libvips-linux-x64`, `@img/sharp-libvips-linuxmusl-x64` | LGPL-3.0-or-later | akzeptiert | Natives Binärpaket von `sharp` (Next.js-Bildoptimierung), unverändert, als separater Prozess eingebunden — analog zu `psycopg2-binary`. |
| `caniuse-lite` | CC-BY-4.0 | akzeptiert | Reine Build-Zeit-Kompatibilitätsdaten (Browserslist/PostCSS), kein Code. Namensnennungspflicht ist mit diesem Eintrag erfüllt. |
| `codena-frontend` | UNLICENSED | akzeptiert | Das eigene Paket selbst, keine Fremdabhängigkeit. |

`devDependencies` (Playwright, ESLint, Vitest samt `@vitest/coverage-v8` 4.1.12, MIT, u.a.) werden nicht ausgeliefert
und sind hier bewusst ausgenommen (`--production`).

**Mitgelieferte Grafiken (E-29, 16.12.2026):** `frontend/public/source-icons/git.svg` ist das Git-Logo von Jason Long
(git-scm.com/downloads/logos, Datei `Git-Icon-1788C.svg`, unverändert), Lizenz Creative Commons Attribution 3.0
Unported. Namensnennung: „Git Logo by Jason Long is licensed under the Creative Commons Attribution 3.0 Unported
License.“ Keine weiteren Herstellerlogos; Symbole anderer Quellen sind Lucide-Glyphen (ISC, über `lucide-react`) oder
das zur Laufzeit geladene Favicon der Kundeninstanz, das Codena nicht ausliefert.

## 4. Container-Basisimages (`docker-compose.yml`, digest-gepinnt)

| Image | Lizenz | Bemerkung |
|---|---|---|
| `pgvector/pgvector` (Basis von `codena-db`) | PostgreSQL-Lizenz (Kern) + PostgreSQL-Lizenz (pgvector-Extension) | Beide permissiv, BSD-/MIT-äquivalent. |
| `valkey/valkey` | BSD-3-Clause | Bewusst statt Redis (seit dessen Lizenzwechsel auf SSPL/RSALv2) — siehe CLAUDE.md-Umgebungsabschnitt. |
| `ollama/ollama` | MIT | Server/CLI, nicht die Modelle selbst (siehe unten). Version 0.40.21 (ab ihr Qwen4), mit `OLLAMA_NO_CLOUD=1` ohne Aufrufe zu ollama.com. |
| `vllm/vllm-openai` | Apache-2.0 | Nur auf Anforderung durch den Deployer gestartet (E-16), nicht im Standard-Stack; Tag, nicht digest-gepinnt (`VLLM_IMAGE` pro Kunde festschreiben). Modelle siehe unten. |
| `ghcr.io/ggml-org/llama.cpp` (`server`, `server-cuda`) | MIT | Wie vLLM: nur durch den Deployer gestartet; `LLAMACPP_IMAGE` / `LLAMACPP_CUDA_IMAGE` pro Kunde festschreiben. Das CUDA-Image enthält NVIDIA-CUDA-Laufzeitbibliotheken (proprietäre NVIDIA-EULA, kein Copyleft) — vor Auslieferung des CUDA-Images prüfen. |
| `docker` (PyPI, nur `deployer/`) | Apache-2.0 | Docker-SDK des Deployer-Dienstes; weitere Deployer-Abhängigkeiten (`fastapi`, `uvicorn`, `httpx`, `pydantic`) entsprechen dem Backend. |

Backend-, Parser- und Frontend-Images werden selbst gebaut (kein Basisimage
mit fremder Lizenz außer den o.g. Python-/Node-Abhängigkeiten).

## 5. Ollama-Modelle

| Modell | Lizenz | Quelle |
|---|---|---|
| `bge-m3` (Embeddings) | MIT | BAAI, geprüft 31.07.2026 gegen die Modellkarte auf Hugging Face. |
| `qwen3-coder:30b` (Chat, nur wenn `LLM_MODEL` gesetzt ist, E-17) | Apache-2.0 | Qwen/Alibaba laut Modellkarte `Qwen/Qwen3-Coder-30B-A3B-Instruct`; vor der ersten Auslieferung im Paket gegen die Modellkarte bestätigen. |

Die Modelllizenzen sind permissiv und erlauben On-Premise-Redistribution
im Offline-Bundle (NF-002) ohne Sonderklausel.

---

## 6. Grammatik-Provenienz (E-11 — Spike Phase 1, seit Phase 3 produktiv)

`antlr4-python3-runtime` ist seit Phase 3 (E-11) eine reguläre Laufzeit-
Abhängigkeit in `parser/requirements.txt` — läuft also mit durch
`scripts/check_licenses_python.py`/CI-Job `licenses` wie jedes andere Paket.
Dieser Abschnitt bleibt trotzdem bestehen, weil die Grammatik selbst
(`Cobol85.g4`/`Cobol85Preprocessor.g4`) eine **separate** Lizenzquelle ist,
die kein automatisierter `pip-licenses`-Lauf erfasst — nur die generierten
`.py`-Dateien unter `parser/cobol/_antlr/` sind aus ihr abgeleitet, nicht das
Pip-Paket selbst.

| Artefakt | Lizenz | Quelle |
|---|---|---|
| `antlr4-python3-runtime==4.13.2` | BSD-3-Clause | PyPI, `parser/requirements.txt` — läuft automatisiert über CI-Job `licenses`. |
| `Cobol85.g4` / `Cobol85Preprocessor.g4` (Quelle für `parser/cobol/_antlr/*.py`, generiert zur Entwicklungszeit, committet wie normaler Code) | MIT | `github.com/antlr/grammars-v4`, Pfad `cobol85/`, gepinnter Commit `e1c222f3f0e7c1b2fec799e94e34fc388b03f887` (2026-08-08), Kopie unter `parser/cobol/grammar/` (O-065: am 06.09.2026 byte-identisch aus dem entfernten Spike verschoben). Grammatik-Header verweist auf `github.com/uwol/cobol85parser` als Ursprung; dessen `LICENSE`-Datei (MIT, Copyright (c) 2017 Ulrich Wolffgang) am 11.08.2026 direkt eingesehen und als `parser/cobol/grammar/LICENSE-upstream-cobol85parser` mitgeführt — `grammars-v4` selbst hat kein Root-`LICENSE`, das den Cobol85-Grammatikordner abdeckt, deshalb Verifikation direkt an der Quelle statt Annahme. |

Beide MIT/BSD-3-Clause, kompatibel mit Architekturprinzip 2. Ergebnis auch in
`docs/ENTSCHEIDUNGEN.md` E-11 referenziert.

## 7. Java-Grammatik und Release-Artefakte

Die Java-Quellgrammatik stammt aus
`antlr/grammars-v4/java/java` und ist auf den Commit
`20efa537586610f5aebd584429ac1b5993a30381` gepinnt. `JavaLexer.g4` und
`JavaParser.g4` tragen den BSD-3-Clause-Lizenztext; die mitgeführte Kopie der
Lizenz liegt unter `parser/java/LICENSE-upstream-grammars-v4-java`. Herkunft,
Sprachstand und Regenerierung sind zusätzlich in
`parser/java/grammar/README.md` festgehalten.

Die eingecheckten Dateien unter `parser/java/_antlr/` sind daraus abgeleitete
Python-Artefakte. Die ANTLR-Generierung ist ein Build-/Entwicklungsschritt und
kein Bestandteil der Produktions-Runtime. Für eine nachvollziehbare Änderung
müssen Grammatik-Pin, Lizenzkopie, generierte Dateien und Java-Golden-Korpus
gemeinsam geprüft werden.

Offline-Regenerierung ist möglich, wenn das ANTLR-4.13.2-Complete-JAR bereits
lokal vorliegt:

```bash
cd parser
ANTLR_JAR=/path/to/antlr-4.13.2-complete.jar ./java/generate_parser.sh
PYTHONPATH=. python tests/update_java_goldens.py
python -m pytest tests/test_java_antlr_bridge.py tests/test_java_golden.py -q
```

Der Vorgang benötigt keine Netzverbindung. Ein Release darf nicht aus einer
unversionierten oder spontan aus dem Internet geladenen Grammatik regeneriert
werden. Änderungen an der Upstream-Revision brauchen einen neuen Provenienz-
und Lizenznachtrag.

Die Produktions- und Offline-Images enthalten weder `tests/`,
`requirements-dev.txt` noch das ANTLR-Generator-JAR. Das Parser-Dev-Target ist
nur über den Test-/Entwicklungsdienst in `docker-compose.dev.yml` verfügbar
(`--profile test`) und wird nicht in `docker-compose.offline.yml` gestartet.
Damit bleibt der ausgelieferte Runtime-Inhalt auf die benötigten Parser- und
Runtime-Abhängigkeiten begrenzt.

---

## Nicht automatisch geprüft (manueller Nachzug vor jedem Release)

- **Security-Advisories der Node-Abhängigkeiten**: Der Lizenzscan ist kein
  Vulnerability-Scan. Beim T5.4-Lauf am 16.09.2026 meldete `npm audit
  --omit=dev` eine kritische Next.js- und eine hohe `sharp`-Vulnerability;
  npm bot ein Update auf `next@16.3.5` außerhalb des aktuellen deklarativen
  Versionsbereichs an. Vor produktiver Auslieferung separat bewerten und
  testen.

- **Container-Images / SBOM (06.10.2026, erster Lauf):** `scripts/sbom-scan.sh` erzeugt per `syft` ein
  CycloneDX-SBOM und per `grype` einen Schwachstellenbericht je Image (Ergebnisse und Bewertung liegen
  außerhalb des Repos in `~/codena-berichte/`). Lizenzbefund: Die Debian-/Alpine-Basis der Images enthält
  erwartungsgemäß GPL-/LGPL-Systempakete (bash, coreutils, glibc, libgmp, busybox …), die Codena nicht
  linkt; hinzu kamen in den Python-Images `autocommand` (LGPL-3.0, von `setuptools/_vendor` mitgebracht,
  von `pip-licenses` nicht erfasst, nicht von Codena genutzt). Seit 10.12.2026 (O-390) entfernen die Laufzeit-Stages
  von Backend, Parser und Deployer `setuptools` und `wheel` des Basisimages, das Python-Basisimage stand damals auf 3.11.18 (seit 12.12.2026 3.13);
  der Scan findet weder `autocommand` noch `jaraco.context` mehr. Im Frontend-Image liegen die
  `devDependencies` (u. a. `@axe-core/playwright`, `axe-core` MPL-2.0), weil die Runner-Stage das komplette
  `node_modules` kopiert — das widerspricht der Aussage in Abschnitt 3, dass sie nicht ausgeliefert werden.
  Schwachstellen mit verfügbarem Fix: `pypdf` 6.16.1 → ≥ 6.19.0, `axios` 1.18.1 → ≥ 1.20.0, `next` 16.3.3 →
  ≥ 16.3.6 (kritisch), `fastmcp` 2.14.7 → 3.2.0 (transitiv über `mcp-atlassian`; seit 10.12.2026 3.4.13, O-393), Python-Basisimage 3.11.15 →
  ≥ 3.11.17. Für die Debian-Basis ist ein Großteil „wont-fix". Vor Auslieferung bewerten und beheben.
- **Schwachstellen-Nachzug (10.12.2026, O-400):** Python-Pakete `Pillow` 13.0.0, `pypdf` 6.21.4, `joserfc` 1.7.6;
  Frontend auf Node 24 LTS (Node 20 ist seit April 2026 ohne Korrekturen), `next` 16.4.6, `sharp` 0.35.6,
  `dompurify` 3.5.1, per Override `follow-redirects`, `source-map-js`, `postcss-selector-parser`. Die
  Laufzeit-Images enthalten kein `pip` und kein `npm`/`npx` mehr (deren gebündelte Pakete trugen die übrigen
  Funde); das Frontend startet Next direkt, ein Ersatzskript für `npm run start` hält ältere Compose-Dateien
  lauffähig. Alle Laufzeit-Stages ziehen beim Bau die Debian-Sicherheitsupdates (`apt-get upgrade`), die neuer
  sind als das gepinnte Basisimage; der Bau ist damit nicht mehr bitgleich wiederholbar, der Stand steht im
  SBOM. Nach dem Lauf bleiben nur Funde ohne verfügbare Korrektur (Debian „wont-fix"/„not-fixed"), `katex`
  (Low, über `mermaid` 11) und CVEs von Python 3.11 ohne Backport (O-401).
- **Python 3.13 und Frontend-Nachzug (12.12.2026, O-401):** Backend, Parser und Deployer laufen auf
  `python:3.13-slim` (3.13.18). Der Scan findet die 15 Python-CVEs von 3.11.18 nicht mehr und keinen behebbaren
  High-Fund in den Codena-Images; es bleiben 9 Python-Funde (Medium/Low), deren Korrektur erst in 3.16 bzw. einer
  bei 3.14.11 liegt. `katex` steht per Override auf 0.18 (Korrektur ab 0.18.2), `mermaid` bleibt bei 11: Mermaid 12
  bindet `elkjs` fest ein (EPL-2.0 OR GPL-3.0), das die Lizenzregel ausschließt. Mermaid ruft KaTeX nur über
  `renderToString` auf; das ist mit 0.18 geprüft. Dazu nach `npm audit` ohne Major-Sprung: `vitest` 4.1.12,
  `undici`, `zod`, `vite`, `cross-spawn` und weitere Dev-Werkzeuge; `npm audit` meldet 0 Funde. Valkey steht auf
  dem aktuellen Digest von `8-alpine` (keine behebbaren Critical/High mehr).
  Berichte: `~/codena-berichte/sbom-2026-12-12/`.
- **Eigenes Datenbank-Image (13.12.2026, O-408):** `codena-db` aus `db/Dockerfile` auf `pgvector/pgvector:0.8.7-pg16-trixie`
  (per Digest) mit `apt-get upgrade`; PostgreSQL und `libpq` bleiben auf dem Stand des Basisimages (`apt-mark hold`).
  `gosu` (Go-Binary, 35 Funde im Go-Laufzeitcode, darunter 3 Critical) ist durch einen Aufruf von `setpriv` aus
  `util-linux` (Debian-Systempaket, ohnehin im Image) ersetzt. Ergebnis: 0 behebbare Critical/High
  (0.8.6: 33/205, 0.8.7 ohne Updates: 3/100), insgesamt 324 statt 596 Funde. Bericht:
  `~/codena-berichte/sbom-2026-12-12/vergleich/codena-db_hardtest.grype.json`.
- **Container-Basisimages**: keine automatisierte Lizenzprüfung der
  Image-Inhalte in der CI (nur manueller Lauf, siehe oben). Ein Rohscan der Distribution-Basis und der darin enthaltenen
  Systembibliotheken kann zusätzliche LGPL-/GPL-Befunde liefern; bis dieser
  Lauf erfolgt ist, gibt es dafür keinen vollständigen „keine Treffer"-Nachweis.
- **Betriebssystempaket `git`** (Debian, GPL-2.0-only) — das einzige verbliebene GPL-Programm in den Images — steht im Backend- und im Parser-Image. Das
  Programm wird nur als eigener Prozess aufgerufen (Subprozess `git rev-parse`/`git diff` im
  lokalen Worktree), nicht gelinkt und nicht verändert; es liegt weder in `requirements.txt` noch
  im Codena-Code. Im Backend seit 03.10.2026, weil die Änderungsfolgenanalyse im Git-Diff-Modus
  (O-273) Revisionen auflöst. Die Einordnung als „Aufruf eines separaten GPL-Programms" ist
  vor produktiver Auslieferung vom Lizenzverantwortlichen zu bestätigen.
  Die GPL-/LGPL-Weitergabepflichten für das Offline-Bundle (NF-002, O-391) sind umgesetzt: `scripts/build-offline-bundle.sh`
  erzeugt über `scripts/gen-third-party-notices.sh` eine `THIRD-PARTY-NOTICES.txt` im Bundle. Seit 10.12.2026 listet
  sie für **jedes** ausgelieferte Image (eigene Images, pgvector, Valkey, ggf. Ollama) alle Systempakete mit GPL-,
  LGPL- oder AGPL-Anteil samt Version und Lizenzkennung (Debian über `dpkg`, Alpine über `apk`), hängt die
  Debian-Copyright-Dateien und die Volltexte GPL-2/GPL-3/LGPL-2.1/LGPL-3 an und enthält ein schriftliches
  Quellcode-Angebot für drei Jahre. Die Kontaktadresse dafür kommt aus `CODENA_NOTICE_CONTACT`; ohne sie bricht der
  Bundle-Build ab. Neue GPL-Pakete in einem Image werden automatisch erfasst.
- **Betriebssystempaket `tesseract-ocr`** im Parser-Image (Debian 13 „trixie", Lizenzen aus
  `/usr/share/doc/*/copyright` geprüft am 06.10.2026): `tesseract-ocr` 5.5.0 samt
  `tesseract-ocr-deu` (Apache-2.0, vereinzelt MIT) — unkritisch. `poppler-utils` (GPL) ist seit
  06.10.2026 **nicht mehr** im Image (ersetzt durch `pypdfium2`, siehe Abschnitt 2).
- **Modelllizenzen**: ändern sich mit jedem `OLLAMA_MODEL`-Wechsel in
  `.env` — bei Modellwechsel diesen Abschnitt manuell nachziehen.
- **Transitive Docker-Build-Werkzeuge** (z.B. `build-essential` im
  Parser-Image für Compile-Schritte) sind Betriebssystempakete der
  Basisdistribution, nicht Teil des ausgelieferten Codes — hier bewusst
  nicht erfasst.

## Werkzeuge

- `scripts/check_licenses_python.py` (+ `license_allowlist_python.txt` +
  `license_exceptions_python.json`) — CI-Job `licenses`, Schritte
  „Backend-/Parser-Abhängigkeiten prüfen".
- `scripts/check_licenses_node.mjs` (+ `license_allowlist_node.txt` +
  `license_exceptions_node.json`) — CI-Job `licenses`, Schritt
  „Frontend-Lizenzen prüfen".
- Neues Paket mit permissiver Lizenz, die pip-licenses/license-checker mit
  einem neuen String meldet → Allowlist ergänzen. Neues Paket mit
  Copyleft-/unklarer Lizenz → Ausnahmeliste **und** diesen Bericht ergänzen,
  nicht stillschweigend durchwinken.
