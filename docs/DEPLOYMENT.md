# Deployment

Zentrale Anleitung für Installation, Konfiguration und Betrieb von Codena beim Kunden. Codena ist single-tenant und
selbst gehostet: eine Instanz je Kunde, auf dessen Infrastruktur. Wer zum ersten Mal installiert, liest die
Abschnitte 1 bis 4 der Reihe nach und hakt am Ende die Abschlussprüfung (Abschnitt 11) ab. Alles danach ist Referenz.

Die Abschnitte 16 bis 21 vertiefen einzelne Themen: SSO für Administratoren (16), Maven- und Testergebnisse aus
der CI (17), Ordner und Netzlaufwerke (18), Testlizenz (19), Betriebsgrenzen (20) und den Teams-Bot (21). Lizenzen und Provenienz
stehen in `docs/OSS-CLEARING.md`.

## 1. Vor dem Termin klären

| Voraussetzung | Warum | Prüfen |
|---|---|---|
| Linux-Server x86_64 (Ubuntu 22.04/24.04 geprüft) | Codena läuft in Docker-Containern | `cat /etc/os-release` |
| Docker Engine mit Compose-Plugin; der installierende Nutzer darf Docker benutzen (Gruppe `docker`, kein sudo nötig) | Alle Wege starten über `docker compose` | `docker compose version`, `docker info` |
| CPU/RAM/Platten nach Abschnitt 2 | Ohne lokales Chatmodell reicht ein kleiner Host | `nproc`, `free -h`, `df -h` |
| Modellserver: lokale GPU, interner Modellserver oder keiner | Bestimmt Installationsweg und KI-Profile (Abschnitt 6) | Mit der Kunden-IT klären |
| Internetzugang während der Installation | Bestimmt den Weg: online (A), Offline-Paket (B) oder nur Images (C) | `curl -I https://github.com` |
| Feste Adresse des Servers (IP oder DNS-Name), erreichbar für die Browser der Nutzer | Wird in `API_URL` und `FRONTEND_URL` eingetragen (Abschnitt 3) | `hostname -I`, `ip a` |
| Optional: Identity Provider (Keycloak, Entra ID, Okta, Authentik …) | SSO ist der zweite Anmeldeweg neben dem eigenen Passwort-Login | Issuer-URL, Client-ID, Client-Secret von der Kunden-IT |
| Optional: interne Zertifizierungsstelle | Für Confluence, Jira, GitLab, WebDAV und Modellserver mit eigenen Zertifikaten | PEM-Bundle von der Kunden-IT |
| Reverse Proxy mit TLS | Codena selbst spricht nur HTTP (Abschnitt 8) | Mit der Kunden-IT klären |

Docker auf Ubuntu installieren, falls es fehlt (braucht einmalig Root):

```sh
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2
sudo usermod -aG docker <nutzer>     # danach neu anmelden
```

## 2. Hardware und Modelle

Der Standard-Stack startet **ohne Chatmodell und ohne Modellserver**: `frontend`, `backend-api`, `parser-worker`,
`parser-beat`, `link-worker`, `db`, `redis`. Chat und Embeddings kommen über KI-Profile (Abschnitt 6).

| Ausbau | Empfehlung |
|---|---|
| Nur Suche, Index, Graph; Embeddings über das mitgelieferte Ollama (`bge-m3`, CPU) | 4 vCPU, 8 GB RAM, ab 25 GB frei. Geprüft auf Ubuntu 24.04 ohne GPU |
| Chat mit internem Modellserver | wie oben; die GPU steht beim Modellserver |
| Chat lokal mit `qwen3-coder:30b` (Untergrenze für Chatqualität, E-17) | NVIDIA-GPUs mit zusammen etwa 40 GB (z. B. 24 GB + 16 GB), 16 GB RAM, ab 60 GB frei. Bemessung in Abschnitt 6.4 |

Platz wächst mit `data/postgres` und `repos/` (Repository-Spiegel, Uploads). `bge-m3` belegt etwa 1,2 GB,
`qwen3-coder:30b` etwa 19 GB. Ein 30B-Modell auf der CPU ist nicht nutzbar.

## 3. Server-Adresse festlegen

Frontend, Backend und Identity Provider finden sich über eine feste Adresse. **Sie muss überall exakt gleich
eingetragen sein.** Der häufigste Fehler bei einer frischen Installation ist ein `localhost`, das stehen geblieben
ist, während der Browser auf einem anderen Rechner läuft.

- **Zugriff aus dem Firmennetz (Normalfall):** interne IP des Servers, `hostname -I` (meist die erste Adresse;
  `172.17.x.x` und Schnittstellen wie `docker0`, `br-…`, `veth…` gehören zu Docker).
- **Zugriff auch von außen:** öffentliche IP (`curl -4 ifconfig.me`); Ports 3000 und 8000 muss die Kunden-IT
  freigeben.
- **Fester DNS-Name** (z. B. `codena.kunde.de`): stabiler als eine IP und für TLS ohnehin nötig.

```dotenv
API_URL=http://192.168.1.50:8000
FRONTEND_URL=http://192.168.1.50:3000
```

Was mit falscher Adresse passiert: Die API-Aufrufe des Frontends scheitern an CORS (`FRONTEND_URL` passt nicht
zur Adresse im Browser), und nach einer SSO-Anmeldung leitet der IdP ins Leere, weil die Redirect-URI aus
`API_URL` gebildet wird (`<API_URL>/auth/oidc/callback`) und der **Browser** sie aufruft. Änderungen an `.env`
wirken erst nach `docker compose up -d`; `docker compose restart` liest `.env` nicht neu ein.

## 4. Installationswege

| Weg | Wann | Kern |
|---|---|---|
| A · Online | Server hat Internet | `./install.sh` baut und startet |
| B · Offline-Paket | Kein Internet, keine Registry | Paket auf einer Build-Maschine bauen, übertragen, `./install-offline.sh` |
| C · Nur Images | Server erreicht Docker Hub, soll aber nichts bauen und keinen Checkout bekommen | Drei Images übertragen, Basisimages zieht der Host |

Für eine zeitlich begrenzte Testinstallation wird auf jedem Weg `CODENA_LICENSE_REQUIRED=1` vor den Build gestellt
und eine signierte Lizenzdatei mitgegeben; ohne eingespielte Lizenz bleibt ein solcher Stack gesperrt
(Abschnitt 19).

### 4.1 Weg A · Online

```sh
git clone --branch main --single-branch <repository> Codena && cd Codena
./install.sh
```

`main` ist der Auslieferungszweig; entwickelt wird auf `develop`. Der Installer prüft Docker, legt `.env` an und
erzeugt `MASTER_ENCRYPTION_KEY`, `SESSION_SECRET_KEY` und `DEPLOYER_TOKEN`, baut die drei eigenen Images
nacheinander (`backend-api`, `parser-worker`, `frontend`; parallel bricht Docker 29 beim gemeinsamen Parser-Image
mit `image … already exists` ab), startet Compose und zeigt das erzeugte Admin-Passwort einmal an. Alembic-Migrationen
laufen beim Start des Backends automatisch. Läuft das mitgelieferte Ollama (Abschnitt 6.3), zieht der Installer
`bge-m3` und, falls `LLM_MODEL` gesetzt ist, auch dieses Modell. Mit NVIDIA-GPU und Container Toolkit trägt er
die GPU-Ergänzung selbst in `COMPOSE_FILE` ein.

Vor jedem späteren Update `CODENA_VERSION` in `.env` auf einen eindeutigen Wert setzen (z. B. den Commit), sonst
überschreibt der Build das vorherige Image und es gibt nichts mehr zum Zurückrollen:

```sh
git pull
docker compose build backend-api && docker compose build parser-worker && docker compose build frontend
docker compose up -d
```

### 4.2 Weg B · Offline-Paket

Die Build-Maschine braucht Internet, dieses Repository und Docker; der Zielhost nur Docker.

```sh
./scripts/build-offline-bundle.sh <version>                       # mit Ollama und Modellen
./scripts/build-offline-bundle.sh <version> --remote-inference    # ohne Ollama, für interne Modellserver
LLM_MODEL=qwen3-coder:30b ./scripts/build-offline-bundle.sh <version>   # mit lokalem Chatmodell (~20 GB mehr)
```

Pflicht ist `CODENA_NOTICE_CONTACT` (Postanschrift oder E-Mail des Lieferanten für Quellcode-Anfragen); der Wert
steht im Quellcode-Angebot der `THIRD-PARTY-NOTICES.txt`, ohne ihn bricht der Build sofort ab.

`<version>` ist ohne Angabe der kurze Commit. Ergebnis ist `dist/codena-offline-bundle-<version>/` mit:

- `images.tar.gz`: die eigenen Images (auch die Datenbank `codena-db`, pgvector mit Debian-Sicherheitsupdates,
  `db/Dockerfile`) und die per Digest gepinnten Basisimages (Valkey, ohne `--remote-inference` auch Ollama); die
  Basisimages tragen versionierte lokale Namen, das Imagemanifest hält die Upstream-Referenzen fest;
- `ollama-models.tar.gz` und `MODEL_MANIFEST.txt`: frisch gezogenes `bge-m3` und das konfigurierte `LLM_MODEL`
  mit Digests und Größen;
- Compose-Dateien (offline, GPU, Remote-Inferenz), `.env.example` mit der passenden `CODENA_VERSION`,
  `install-offline.sh`, Prüfskripte (`test-remote-inference.sh`, `check_remote_inference.py`,
  `check_confluence.py`), `generate_diagnostics.py`, dieses Dokument, `OSS-CLEARING.md`,
  CI-Runner mit Beispielen, `THIRD-PARTY-NOTICES.txt` (alle GPL-/LGPL-Systempakete aller ausgelieferten Images mit
  Version, Copyright-Datei, Lizenztexten und Quellcode-Angebot), `BUILD_MANIFEST.txt` und `SHA256SUMS` über alle Dateien.

Das Verzeichnis als ZIP oder tar über einen sicheren Kanal übertragen. Keine echte `.env`, Datenbank oder
Zugangsdaten beilegen. Build- und Zielmaschine müssen dieselbe Architektur haben; für eine andere vor dem Build
`DOCKER_DEFAULT_PLATFORM` setzen.

Auf dem Zielhost im entpackten Verzeichnis:

```sh
cp .env.example .env            # POSTGRES_PASSWORD, API_URL, FRONTEND_URL, ggf. Modellserver eintragen
./install-offline.sh            # bzw. ./install-offline.sh --remote-inference
./test-remote-inference.sh      # nur mit Modellserver: prüft Chat, Tool-Aufruf und Embedding
```

Der Installer prüft `SHA256SUMS`, lädt die Images, spielt die Modelle ein, erzeugt fehlende Schlüssel aus dem
geladenen Backend-Image (ohne Host-Python und Internet) und wartet auf gesunde Dienste. Ein Update ist derselbe
Ablauf mit neuem Paket: Der Installer übernimmt die Paketversion und erhält `.env` und Schlüssel. Vorher Datenbank,
`repos/` und `.env` sichern (Abschnitt 12).

### 4.3 Weg C · Nur Images

Nur die eigenen Images werden übertragen (seit 13.12.2026 vier: mit der Datenbank `codena-db`); Valkey und optional
Ollama zieht der Host mit den in `docker-compose.yml` gepinnten Digests von Docker Hub. Geprüft am 16.11.2026 (Ubuntu 24.04.5, 4 vCPU, 7,7 GiB,
ohne GPU): alle Container gesund, im Leerlauf etwa 1,1 GiB RAM und 13 GB Platte. Die Installer werden auf diesem
Weg nicht benutzt; ihre Schritte stehen unten.

**Bauen** (Build-Maschine, alle Befehle in derselben Shell, sonst entsteht ein `latest` ohne Commit):

```sh
export CODENA_VERSION=pilot-20261116 GIT_SHA=$(git rev-parse HEAD) BUILD_TIME=$(date -u +%FT%TZ)
docker compose build backend-api && docker compose build parser-worker && docker compose build frontend \
  && docker compose build db
```

**Übertragen, direkt per SSH:**

```sh
ssh <nutzer>@<server> 'mkdir -p ~/codena'
docker save codena-backend-api:$CODENA_VERSION codena-parser-worker:$CODENA_VERSION codena-frontend:$CODENA_VERSION \
  codena-db:$CODENA_VERSION | gzip | ssh <nutzer>@<server> 'gunzip | docker load'
scp -r docker-compose.yml docker-compose.gpu.yml .env.example config scripts/generate_diagnostics.py <nutzer>@<server>:~/codena/
```

`docker save` nicht durch Windows PowerShell 5.1 leiten (beschädigt Binärströme); aus WSL/Linux senden.

**Übertragen über die GitHub Container Registry**, wenn die Build-Maschine den Zielhost nicht erreicht, beide aber
GitHub: Images mit einem kurzlebigen Token (`write:packages`) nach `ghcr.io/<owner>/codena-<dienst>:<version>`
pushen, auf dem Zielhost mit Lesetoken ziehen und auf die lokalen Namen `codena-<dienst>:<version>` umtaggen (die
Compose-Datei kennt keinen Registry-Präfix). Die Begleitdateien kommen in ein privates Repository, nie eine
ausgefüllte `.env`. Pakete, Repository und Tokens nach dem Rollout löschen; die Images enthalten den Quellcode.
Erreicht der Zielhost auch Docker Hub nicht, passt dieser Weg nicht (Basisimages sind per Digest referenziert):
dann Weg B.

**Einmal konfigurieren** (Zielhost; der Block darf nur **einmal** laufen, ein zweiter Lauf erzeugt neue Schlüssel
und ein neues DB-Passwort, danach sind Datenbank und verschlüsselte Inhalte unbrauchbar):

```sh
cd ~/codena && cp --update=none .env.example .env && chmod 600 .env
V=pilot-20261116
MK=$(docker run --rm --network none --entrypoint python codena-backend-api:$V -c \
  'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')
sed -i \
  -e "s|^CODENA_VERSION=.*|CODENA_VERSION=$V|" \
  -e "s|^COMPOSE_FILE=.*|COMPOSE_FILE=docker-compose.yml|" \
  -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" \
  -e "s|^MASTER_ENCRYPTION_KEY=.*|MASTER_ENCRYPTION_KEY=$MK|" \
  -e "s|^SESSION_SECRET_KEY=.*|SESSION_SECRET_KEY=$(openssl rand -base64 32)|" \
  -e "s|^API_URL=.*|API_URL=http://<server-adresse>:8000|" \
  -e "s|^FRONTEND_URL=.*|FRONTEND_URL=http://<server-adresse>:3000|" \
  .env
```

`COMPOSE_FILE` darf nicht leer bleiben (sonst `read …: is a directory`). Das DB-Passwort ist hexadezimal, weil
`/`, `+` oder `@` die `DATABASE_URL` brechen. Für das mitgelieferte Ollama zusätzlich `LEGACY_OLLAMA_SERVICE=true`,
`OLLAMA_BASE_URL=http://ollama:11434` und `COMPOSE_PROFILES=local-ollama` setzen; für ein lokales Chatmodell die
Werte aus Abschnitt 6.4 und `COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml`.

**Starten und prüfen:**

```sh
docker compose up -d --no-build
docker exec codena-ollama ollama pull bge-m3                    # nur mit mitgeliefertem Ollama
docker compose logs backend-api | grep -A3 "Erster Start"       # erzeugtes Admin-Passwort, einmalig
curl -fsS http://localhost:8000/health && curl -fsS http://localhost:8000/version
```

`--no-build` ist nötig, weil `docker-compose.yml` `build:`-Abschnitte enthält. **Update:** neu bauen, Images
erneut übertragen, `CODENA_VERSION` in `.env` anpassen, `docker compose up -d --no-build`; Compose-Datei,
`.env.example` und `config/` nur bei Änderungen neu kopieren und neue Schlüssel in `.env` nachtragen.

## 5. `.env`-Referenz

Vorlage ist `.env.example`; die Installer legen `.env` an, wenn sie fehlt.

| Variable | Bedeutung |
|---|---|
| `CODENA_VERSION` | Tag der eigenen Images. Bei Weg B die Paketversion; nie `latest`, wenn ein Rollback möglich bleiben soll |
| `COMPOSE_FILE` | Kombinierte Compose-Dateien; die Installer setzen sie (GPU-Ergänzung, Remote-Inferenz) |
| `COMPOSE_PROFILES` | Optionale Dienste: `local-ollama` (mitgeliefertes Ollama), `deployer` (lokale Modellcontainer, Abschnitt 6.2) |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | Datenbankzugang für `db`, Backend und Parser |
| `API_URL` / `FRONTEND_URL` | Adressen aus Abschnitt 3. `API_URL` liest das Frontend zur Laufzeit; `FRONTEND_URL` bestimmt CORS und das `Secure`-Flag des Sitzungscookies |
| `MASTER_ENCRYPTION_KEY` | Fernet-Schlüssel für Zugangsdaten und alle gespeicherten Inhalte (Chunks, Chat, Erkenntnisse; `codena_models/crypto_types.py`). **Nach dem ersten echten Datenbestand nie ändern**; ein Wechsel braucht vorher eine Neuverschlüsselung. Verlust macht den gesamten Inhalt unlesbar |
| `SESSION_SECRET_KEY` | Signiert das Sitzungscookie beider Anmeldewege |
| `DEPLOYER_TOKEN` / `DEPLOYER_ENABLED` | Gemeinsames Geheimnis zwischen Backend und Deployer; ohne `DEPLOYER_ENABLED=true` spricht das Backend den Deployer nie an |
| `BOOTSTRAP_SUPERUSER` / `BOOTSTRAP_SUPERUSER_PASSWORD` / `BOOTSTRAP_SUPERUSER_EMAIL` | Erster Administrator, einmal beim ersten Start angelegt. Leeres Passwort: Codena erzeugt eins und zeigt es einmal im Startlog und in der Installerausgabe |
| `OIDC_ISSUER` / `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` | SSO, aktiv erst wenn alle drei gesetzt sind. Der Name ist `OIDC_ISSUER`, nicht `OIDC_ISSUER_URL` |
| `OIDC_DEFAULT_TEAM` / `OIDC_TEAM_MAPPING` / `OIDC_ADMIN_ROLES` / `OIDC_ROLES_CLAIM` / `OIDC_GROUPS_CLAIM` | Teams und Adminrolle aus dem IdP (Abschnitt 16.4). Eine Redirect-URI-Variable gibt es nicht: sie ist immer `<API_URL>/auth/oidc/callback` |
| `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | Chat-Endpunkt, aus dem beim ersten Start ein KI-Profil entsteht. `LLM_MODEL=disabled` heißt: kein Chatmodell |
| `EMBEDDING_PROVIDER` / `EMBEDDING_BASE_URL` / `OLLAMA_EMBED_MODEL` / `EMBEDDING_API_KEY` / `EMBEDDING_DIMENSION` / `EMBEDDING_AUTO_PULL` | Embedding-Endpunkt (Vorgabe `bge-m3`, 1024 Dimensionen). Ohne Internet `EMBEDDING_AUTO_PULL=false` und das Modell vorab einspielen |
| `OLLAMA_BASE_URL` / `OLLAMA_API_KEY` / `LEGACY_OLLAMA_SERVICE` | Mitgeliefertes oder entferntes Ollama |
| `OLLAMA_NUM_CTX` | Kontextlänge für neue Profile (Vorgabe 8192); bemisst Belegpaket und Anhänge. Später je Profil änderbar |
| `OLLAMA_CONTEXT_LENGTH` / `OLLAMA_NUM_PARALLEL` / `OLLAMA_FLASH_ATTENTION` / `OLLAMA_KV_CACHE_TYPE` | Serverseite des mitgelieferten Ollama (Abschnitt 6.4) |
| `INFERENCE_MAX_CONCURRENCY` / `INFERENCE_CHAT_RESERVE` / `INFERENCE_BATCH_RESERVE` | Gemeinsame Inferenzplätze je Endpunkt über Valkey (Vorgabe 4, davon je 1 für Chat und Import reserviert). Backend und Worker brauchen dieselben Werte. `INFERENCE_CHAT_WAIT_SECONDS` (30) und `INFERENCE_BATCH_WAIT_SECONDS` (900) begrenzen das Warten |
| `ALLOW_CLOUD_LLM` | Gibt Cloud-Profile (OpenAI, Anthropic, Gemini) frei; nur auf ausdrücklichen Kundenwunsch |
| `CUSTOM_CA_FILE` | PEM-Bundle der internen CA (Abschnitt 8) |
| `HF_TOKEN` | Für zugangsbeschränkte Hugging-Face-Modelle bei lokalen Deployments |
| `WATCHED_FOLDER` | Absoluter Host-Pfad für überwachte Ordner (Abschnitt 18) |
| `FOLDER_MAX_FILE_MB` / `UPLOAD_MAX_MB` | Größengrenzen für Ordner/WebDAV (200) und Uploads (100) |
| `MCP_AUDIT_RETENTION_DAYS` / `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` | MCP-Protokoll (Vorgabe 90 Tage) und Freigaben für `/mcp` (Abschnitt 9) |
| `LOG_LEVEL` / `LOG_FILE_MAX_MB` / `LOG_FILE_KEEP` | Protokolldetail und Dateiprotokolle unter `data/logs/` (Abschnitt 13) |
| `CODENA_LICENSE_REQUIRED` | Build-Schalter für Testinstallationen mit Lizenzpflicht (Abschnitt 19) |

## 6. KI-Modelle anbinden

Codena braucht ein Embedding-Profil (Suche, Index) und für den Chat ein KI-Profil. Beide werden unter
**Einstellungen > KI** gepflegt; Werte aus `.env` legen beim ersten Start passende Profile an. Ein neues
Embedding-Profil gilt nur für neue Projekte; bestehende Projekte wechseln einzeln unter Einstellungen > Projekte
(E-20). Chat und Embeddings dürfen verschiedene Server und Schlüssel nutzen. Der Chat nutzt das **aktive**
KI-Profil, ein Wechsel gilt für alle Nutzer.

### 6.1 Interner Modellserver (Remote)

Der übliche Pilotfall: Chat und Embeddings laufen auf einem eigenen Server im OpenAI-Format (vLLM, llama.cpp,
Ollama oder ein Gateway). Paket mit `--remote-inference` bauen und installieren.

```dotenv
LLM_PROVIDER=vllm                         # jeder OpenAI-kompatible Server; llamacpp für llama-server
LLM_BASE_URL=http://chatserver.intern:8000/v1
LLM_MODEL=<exakte Modellkennung>
LLM_API_KEY=<schlüssel>                   # wird als Bearer-Token gesendet
OLLAMA_NUM_CTX=32768                      # tatsächliche Kontextlänge des Servers
EMBEDDING_PROVIDER=openai
EMBEDDING_BASE_URL=http://embeddingserver.intern:8000/v1
OLLAMA_EMBED_MODEL=<exakte Embedding-Modellkennung>
EMBEDDING_AUTO_PULL=false
```

- Ein solches Profil ist „Remote“, nicht „Cloud“, und braucht keine Cloud-Freigabe. Die Art „Cloud“ ist fest an
  OpenAI, Anthropic und Gemini gebunden und hat kein URL-Feld.
- Der Server muss **Tool-Aufrufe** im OpenAI-Format liefern, sonst arbeitet der Chat-Agent nicht: vLLM mit
  `--enable-auto-tool-choice --tool-call-parser qwen3_coder` (Qwen3-Coder), llama.cpp mit `--jinja`, Ollama ohne
  Zusatz. Der Chat sendet gestreamt mit `tools`, `tool_choice` und `stream_options.include_usage`; ein Gateway muss
  das unverändert durchreichen und `tool_calls` im Stream zurückgeben.
- `./test-remote-inference.sh` prüft Chat, einen erzwungenen Tool-Aufruf in der gestreamten Form des Chats und das
  Embedding. Der Profiltest in der Oberfläche prüft Erreichbarkeit und Modell, bei vLLM und llama.cpp auch einen
  ungestreamten Tool-Aufruf. Eigene Endpunkte übergeben:

  ```sh
  LLM_API_KEY=<schlüssel> ./test-remote-inference.sh --chat-url http://host.docker.internal:<port>/v1 \
    --chat-model <modellkennung> --chat-provider vllm \
    --embedding-url http://ollama:11434 --embedding-model bge-m3 --embedding-provider ollama
  ```

**Modellserver auf demselben Host:** `localhost` ist im Container der Container selbst. Entweder den Port des
Modellservers auf allen Schnittstellen veröffentlichen und `http://host.docker.internal:<port>/v1` nutzen (die
Compose-Dateien tragen den Namen für API, Parser und Link-Worker ein; die Host-Firewall muss das Docker-Bridge-Netz
zulassen), oder den Modellcontainer ins Codena-Netz hängen (`docker network connect codena_default <container>`) und
ihn über seinen Namen ansprechen.

**Brücke zu einem Firmen-LLM:** Fragen, Belegauszüge und Werkzeugergebnisse gehen dann an den Firmendienst; ob das
zulässig ist, entscheidet dessen Betreiber. Als Kontextlänge die echte Fensterlänge des Firmenmodells eintragen.
Läuft hinter der Brücke ein Modell auf denselben GPUs wie ein lokales Ollama, konkurrieren beide um den Speicher
(Ollama hält Modelle mit `OLLAMA_KEEP_ALIVE=-1` dauerhaft geladen).

Weitere Einzelheiten zu Protokollen, Kontextgrenze und Streaming: Abschnitt 6.6.

### 6.2 Lokale Modellcontainer über den Deployer

Administratoren können unter Einstellungen > KI *Profil hinzufügen > Lokales Deployment* Ollama-, vLLM- oder
llama.cpp-Container auf diesem Host starten. Dafür muss der Deployer ausdrücklich eingeschaltet sein:

```dotenv
COMPOSE_PROFILES=deployer
DEPLOYER_ENABLED=true
```

> **Sicherheit:** Der Deployer bindet `/var/run/docker.sock` ein. Zugriff auf den Docker-Socket ist Root auf dem
> Host: Wer den Deployer oder das Backend (mit `DEPLOYER_TOKEN`) kontrolliert, kann einen privilegierten Container
> mit dem Host-Dateisystem starten. Das Profil nur auf dedizierten Codena-Hosts einschalten und wieder abschalten,
> wenn keine lokalen Deployments mehr nötig sind (`COMPOSE_PROFILES=`, dann
> `docker compose stop deployer && docker compose rm -f deployer`). Entscheidung E-16.

Modelle landen im Volume `codena_llm_models` (vLLM und llama.cpp von Hugging Face, `HF_TOKEN` für
zugangsbeschränkte Modelle). Die Profilzeile zeigt den Containerstatus, Start/Stopp und das Containerprotokoll;
Löschen des Profils entfernt den Container. Images je Kunde pinnen mit `OLLAMA_IMAGE`, `VLLM_IMAGE`,
`LLAMACPP_IMAGE`, `LLAMACPP_CUDA_IMAGE`. vLLM braucht die NVIDIA-Runtime. Das Offline-Paket enthält die
Deployer-Images und -Modelle noch nicht.

### 6.3 Mitgeliefertes Ollama und GPU

Das feste Ollama ist ein optionales Compose-Profil (`COMPOSE_PROFILES=local-ollama`, `LEGACY_OLLAMA_SERVICE=true`);
im Offline-Paket ohne `--remote-inference` ist es enthalten. Es lauscht nur auf `127.0.0.1:11434`, weil Ollama
keine Anmeldung kennt.

GPU-Zugriff ist eine eigene Ergänzung (`docker-compose.gpu.yml`), damit Hosts ohne NVIDIA Container Toolkit
installierbar bleiben. Voraussetzung auf dem Host (einmalig, Root):

```sh
sudo apt-get install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

Beide Installer erkennen `nvidia-smi` plus NVIDIA-Runtime und setzen
`COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml` (offline entsprechend). Nachträglich: die Zeile in `.env`
ergänzen und `docker compose up -d`. Prüfen:

```sh
docker exec codena-ollama nvidia-smi       # GPU im Container sichtbar
docker exec codena-ollama ollama ps        # PROCESSOR zeigt „100% GPU“ bei geladenem Modell
```

**Nach einem NVIDIA-Treiberupdate den Container neu anlegen.** Ein laufender oder nur neu gestarteter Container
behält die alten Treiberdateien; CUDA scheitert dann (`CUDA driver version is insufficient`), und Ollama weicht still
auf die CPU aus, etwa zehnmal langsamer (`"size_vram":0` in `/api/ps`):

```sh
docker compose --profile local-ollama up -d --force-recreate --no-deps ollama
```

### 6.4 GPU-Bemessung: `qwen3-coder:30b` auf 24 GB + 16 GB

Pilotziel: **64k Kontext für höchstens 3 gleichzeitige Nutzer** auf zwei Karten mit zusammen 40 GB. Ollama verteilt
die Schichten selbst über beide Karten.

| Posten | Bedarf (Q4_K_M, 8-Bit-KV-Cache) |
|---|---|
| Gewichte `qwen3-coder:30b` | ~18,6 GB |
| KV-Cache je parallele Anfrage bei 64k | ~3,2 GB (48 Schichten × 4 KV-Köpfe × 128 × 2 ≈ 50 KB je Token) |
| Rechenpuffer und Laufzeit | ~1–1,5 GB |
| `bge-m3` | ~1,2 GB |

Mit drei parallelen Anfragen rund 31 GB, etwa 9 GB Reserve; bei vier wird es knapp. Ohne 8-Bit-Cache bräuchte jede
Anfrage bei 64k rund 6 GB.

```dotenv
LLM_MODEL=qwen3-coder:30b
OLLAMA_CONTEXT_LENGTH=65536    # Vorgabe des Ollama-Servers
OLLAMA_NUM_CTX=65536           # Vorgabe für neue Codena-Profile
OLLAMA_NUM_PARALLEL=3          # jede parallele Anfrage hält einen eigenen Cache
OLLAMA_FLASH_ATTENTION=1       # Voraussetzung für den 8-Bit-Cache
OLLAMA_KV_CACHE_TYPE=q8_0
INFERENCE_MAX_CONCURRENCY=3
```

Im KI-Profil unter Erweitert **Kontextlänge `65536`** und **Parallele Anfragen `3`** eintragen. Der Wert darf nicht
über `OLLAMA_NUM_PARALLEL` liegen, sonst warten Anfragen unsichtbar im Ollama. Auf kleineren GPUs Kontext und
Parallelität gemeinsam senken. Was 64k bringt: Anhänge dürfen 30 % des Fensters belegen (rund 69.000 statt 8.600
Zeichen), der Verlauf bleibt länger wörtlich, Belegpaket und Werkzeugergebnisse werden seltener gekürzt.

### 6.5 Cloud-Modelle

Nur als ausdrückliches Opt-in je Kunde: `ALLOW_CLOUD_LLM=true`, dann unter Einstellungen > KI ein OpenAI-,
Anthropic- oder Gemini-Profil anlegen. Für Entwicklungsrechner ohne GPU ist das der einfachste Weg zu einem
antwortenden Chat.

### 6.6 Remote-Profile im Einzelnen

Ein KI-Profil hat eine von drei Betriebsarten:

- **Lokale Bereitstellung:** Ollama, vLLM oder llama.cpp im Container über den Deployer (Abschnitt 6.2). Der feste
  Dienst `http://ollama:11434` wird nur noch von bestehenden Profilen genutzt.
- **Remote On-Premise:** URL mit Port und optionalem Basispfad. Als Protokoll stehen natives Ollama, allgemeines
  OpenAI-Format, vLLM und llama.cpp (`llama-server --jinja`) zur Wahl. Chat-Pfad, Modell und Schlüssel werden
  getrennt von URL, Pfad, Modell und Schlüssel der Embeddings gepflegt.
- **Cloud:** OpenAI (Responses API), Anthropic und Gemini, nur mit `llm.allowCloudProviders` in
  `config/features.json` (Abschnitt 6.5).

**Profiltest vor dem Aktivieren.** Er prüft Chat und Embeddings mit der jeweiligen URL und dem jeweiligen Schlüssel.
Bei vLLM kommen `/health`, `/v1/models` und ein erzwungener Tool-Aufruf gegen `/v1/chat/completions` dazu
(`tool_choice: "required"`, ab vLLM 0.8.3). Die Aktivierung gilt für die ganze Installation. API, Parser-Worker,
Suche und Link-Prüfung übernehmen sie ohne Neustart. Schlüssel liegen verschlüsselt in PostgreSQL. Die API meldet
nur, ob ein Schlüssel gesetzt ist (`*_api_key_set`).

**Embeddings.** `EMBEDDING_PROVIDER=ollama` nutzt `/api/embeddings` und `/api/embed`. `EMBEDDING_PROVIDER=openai`
nutzt `/embeddings` mit `{"model": …, "input": …}`. Ein nötiger Pfadteil wie `/v1` gehört in die Basis-URL. Ist ein
Schlüssel gesetzt, sendet der Parser `Authorization: Bearer …`. Bei verwalteten Endpunkten `EMBEDDING_AUTO_PULL=false`
setzen, dann ruft Codena nie den privilegierten Endpunkt `/api/pull` auf. Das Datenbankschema erwartet genau
1024 Dimensionen (`bge-m3`).

**vLLM.** Als Modellname den Eintrag aus `/v1/models` nehmen, als Basis-URL etwa `https://gpu-host.example/v1` mit
Chat-Pfad `/chat/completions`. Für Tool-Aufrufe braucht der Server einen passenden Parser
(`--enable-auto-tool-choice --tool-call-parser <parser>`). `--api-key` schützt nur die versionierten Pfade,
`/health` bleibt offen. Den Netzzugang zu vLLM deshalb auf Codena und Betreiber beschränken.

**Kontextlänge.** Das Profilfeld ist der Vertrag zwischen Codena und Modellserver:

- **Ollama** wird über das native `/api/chat` angesprochen. Der Profilwert geht mit jeder Anfrage als
  `options.num_ctx` mit. Das OpenAI-kompatible `/v1/chat/completions` von Ollama kennt weder `num_ctx` noch
  `tool_choice` und wird deshalb nicht genutzt.
- **OpenAI-kompatible Server** legen das Fenster selbst fest (vLLM `--max-model-len`, llama.cpp `-c`). Im Profil
  denselben Wert eintragen. Codena bemisst danach das vorab geladene Beweispaket und verwirft ältere
  Werkzeugergebnisse, bevor das Fenster überläuft. Ein zu kleiner Wert verwirft Belege zu früh, ein zu großer lässt
  den Server kürzen oder ablehnen.

Für ein Modell der 30B-Klasse mindestens 32768 Token einplanen, 8192 füllen Systemtext und Werkzeugschemata allein.
Jede Antwort protokolliert `model_turns`, `prompt_tokens_max` und `completion_tokens`. `scripts/eval_chat.py` zeigt
den größten Prompt je Frage.

**Denkende Modelle (Qwen3).** Codena trennt Begründung und Antwort. Gelesen werden `message.thinking` (Ollama),
`reasoning_content` bzw. `reasoning` im Stream (vLLM mit `--reasoning-parser`) und `<think>…</think>` im Text. Die
Antwort enthält die Begründung nie. Der Chat zeigt sie unter „Arbeitsschritte“ als vom Anbieter freigegebene
Begründung. Ein leerer Modellzug wird einmal wiederholt. Werkzeugargumente, die kein gültiges JSON sind, gehen als
Fehler an das Modell zurück, statt die Recherche abzubrechen.

**Fähigkeitsprüfung je Profil.** Das Protokoll allein belegt nicht, dass ein Modell Werkzeuge zuverlässig nutzt.
„Fähigkeiten prüfen“ in der Profilliste (Admins, `POST /ai-profiles/{id}/capabilities`) führt über denselben Adapter
wie der Chat einen kleinen Werkzeug-Rundlauf aus. Gespeichert wird, ob das Modell das Werkzeug aufruft, gültige
Argumente übergibt, das Ergebnis verwendet, streamt und die Begründung getrennt liefert. Bei der OpenAI Responses API
wird zusätzlich festgehalten, ob Begründungszusammenfassungen angenommen werden; nur dann fordert der Chat sie an.
Das Ergebnis gilt für Modell, Protokoll und Adresse. Ändert sich eines davon, gilt das Profil wieder als ungeprüft.
Ungeprüfte Profile nutzen Werkzeuge nach Protokoll. Nur ein negatives Ergebnis (`tools: false`) schaltet den Agenten
ab; der Chat antwortet dann im Evidenzmodus aus dem vorab geladenen Kontext.

**Lange Gespräche.** Neuere Nachrichten gehen wörtlich an das Modell, solange sie in ein Viertel des Kontextfensters
passen (höchstens 12). Ältere fasst das Chatmodell zusammen. Die Zusammenfassung wird an der Sitzung gespeichert und
geht als markierter Gesprächskontext in den Systemtext ein, nicht als Beleg. Ein langes Gespräch kostet so nur alle
paar Züge einen zusätzlichen Modellaufruf. Scheitert die Zusammenfassung, läuft der Zug mit den neueren Nachrichten
weiter und sagt das.

### 6.7 Zwei Maschinen: Codena-Host und Inferenz-Host

In abgeschotteten Netzen läuft Codena oft auf zwei Rechnern im selben LAN. Rechner A trägt Datenbank, Valkey, API,
Parser und Frontend. Rechner B trägt den Modellserver mit GPU (Ollama oder vLLM).

**Rechner B mit Ollama:**

```bash
docker run -d --gpus all -v ollama:/root/.ollama -p 0.0.0.0:11434:11434 \
  -e OLLAMA_HOST=0.0.0.0 -e OLLAMA_NO_CLOUD=1 --name ollama ollama/ollama:0.40.21
ollama pull bge-m3
```

Ollama hat keine Anmeldung. Port 11434 deshalb nur für Rechner A öffnen, etwa mit
`sudo ufw allow from <IP-von-A> to any port 11434 proto tcp`.

**Vorabprüfung von Rechner A:** `./scripts/test-remote-inference.sh http://<IP-von-B>:11434` prüft Erreichbarkeit,
das Vorhandensein von `bge-m3`, ein echtes Embedding und genau 1024 Dimensionen.

**Rechner A installieren:** `./install-offline.sh --remote-inference` aktiviert
`docker-compose.remote-inference.yml`. Der lokale Ollama-Container liegt dann im Profil `local-ollama` bereit und
verbraucht nichts. Fällt Rechner B aus, startet `docker compose --profile local-ollama up -d ollama` ihn. Danach unter
Einstellungen > KI das Profil „Lokales Ollama“ aktivieren.

**Keine externen Aufrufe:** Schriften und der Monaco-Editor sind im Frontend-Image enthalten,
`EMBEDDING_AUTO_PULL=false` verhindert Modell-Downloads.

## 7. Anmeldung und SSO

**Passwort-Login** ist immer verfügbar. Beim ersten Start legt Codena genau einen Administrator an (Abschnitt 5,
`BOOTSTRAP_SUPERUSER*`); das erzeugte Passwort wird beim ersten Login geändert. Admin heißt `role == "superuser"`:
sieht alle Teams und Projekte und pflegt Nutzer und Teams.

**SSO** (OIDC) ist der zweite Anmeldeweg und erst aktiv, wenn `OIDC_ISSUER`, `OIDC_CLIENT_ID` und
`OIDC_CLIENT_SECRET` gesetzt sind; der Issuer muss `/.well-known/openid-configuration` liefern. Beim IdP genau
`<API_URL>/auth/oidc/callback` als Redirect-URI registrieren. SSO-Nutzer kommen als `user` an; Administratorrechte
und Teams vergibt entweder ein Admin unter Einstellungen > Nutzer oder der IdP über `OIDC_ADMIN_ROLES`,
`OIDC_TEAM_MAPPING` und `OIDC_DEFAULT_TEAM`. Codena liest nur das **ID-Token**: Bei Keycloak müssen Rollen und Gruppen
per Client-Mapper hinein (Abschnitt 16.4). Abmelden in Codena beendet nicht die
IdP-Sitzung (O-161).

### Test-Keycloak ohne Kunden-IdP

Nur für Demos des SSO-Wegs; **nie mit echten Kundendaten**, Client-Secret und Passwörter stehen öffentlich im
Repository. `.github/keycloak/codena-realm.json` enthält den Realm `codena`, den Client `codena-backend` mit beiden
Mappern, `testuser`/`testpass` und `testadmin`/`testpass` (Rolle `codena-admin`, Gruppe `developers`).

```sh
docker run -d --name test-keycloak -p 8080:8080 --memory 1g \
  -e KC_BOOTSTRAP_ADMIN_USERNAME=admin -e KC_BOOTSTRAP_ADMIN_PASSWORD=admin \
  -e KC_HOSTNAME=http://<server-adresse>:8080 -e KC_HTTP_ENABLED=true \
  -v "$(pwd)/.github/keycloak:/opt/keycloak/data/import:ro" \
  quay.io/keycloak/keycloak:26.8.2 start-dev --import-realm
until curl -sf http://<server-adresse>:8080/realms/codena/.well-known/openid-configuration >/dev/null; do sleep 2; done
```

`<server-adresse>` muss vom Browser **und** vom Container `backend-api` erreichbar sein; das Backend ruft den Issuer
selbst auf. `localhost` scheitert deshalb auch, wenn der Browser auf dem Docker-Host läuft:

| Fall | `<server-adresse>` |
|---|---|
| Browser auf einem anderen Rechner | echte IP des Servers (Container erreicht sie über den Host) |
| Browser auf dem Docker-Host | Gateway des Compose-Netzes, `docker network inspect codena_default --format '{{(index .IPAM.Config 0).Gateway}}'` (meist `172.18.0.1`) |

Erreichbarkeit aus dem Backend prüfen:
`docker exec codena-backend python3 -c "import httpx; print(httpx.get('http://<server-adresse>:8080/realms/codena/.well-known/openid-configuration').status_code)"`
(erwartet `200`).

Die Realm-Datei kennt nur `http://localhost:8000/auth/oidc/callback` und `http://127.0.0.1:8000/auth/oidc/callback`;
Keycloak erlaubt keinen Platzhalter im Host. In der Admin-Konsole (`http://<server-adresse>:8080`, `admin`/`admin`)
unter *Clients → codena-backend → Settings* die eigene Callback-Adresse bei *Valid redirect URIs* und
`http://<server-adresse>:3000` bei *Web origins* ergänzen. Dann in `.env`:

```dotenv
OIDC_ISSUER=http://<server-adresse>:8080/realms/codena
OIDC_CLIENT_ID=codena-backend
OIDC_CLIENT_SECRET=ci-only-keycloak-client-secret
API_URL=http://<server-adresse>:8000
FRONTEND_URL=http://<server-adresse>:3000
# optional: OIDC_ADMIN_ROLES=codena-admin  OIDC_TEAM_MAPPING=developers=<vorhandenes Team>
```

`docker compose up -d`, dann unter `http://<server-adresse>:3000` mit `testuser` anmelden. Port 8080 nicht länger
als nötig offen lassen.

## 8. Netzwerk, TLS und Zertifikate

**Offene Ports:** Frontend (3000) und Backend (8000) lauschen auf allen Schnittstellen; Datenbank (5432), Valkey
(6379) und Ollama (11434) nur auf `127.0.0.1`. Eine Host-Firewall sollte nach außen nur 3000/8000 bzw. den Reverse
Proxy zulassen; Regeln mit der Kunden-IT abstimmen, damit SSH erreichbar bleibt.

**TLS:** Codena terminiert kein TLS. Für jeden echten Betrieb einen Reverse Proxy davorsetzen, den der Kunde
ohnehin betreibt (nginx, Traefik, Load Balancer). Ohne HTTPS geht das Sitzungscookie im Klartext über das Netz; als
`Secure` markiert wird es nur, wenn `FRONTEND_URL` mit `https://` beginnt. Beispiel mit Caddy:

```
codena.kunde.example {
    reverse_proxy /auth/* localhost:8000
    reverse_proxy /mcp localhost:8000
    reverse_proxy /mcp-tokens* localhost:8000
    reverse_proxy /* localhost:3000
}
```

Danach `FRONTEND_URL` und `API_URL` auf die `https://`-Adressen setzen und bei SSO die Callback-Adresse mit
`https://` neu registrieren.

**Interne Zertifizierungsstelle:** PEM-Bundle auf dem Host ablegen (bei Bedarf Unternehmens- und öffentliche
Root-CAs zusammen):

```dotenv
CUSTOM_CA_FILE=/absoluter/pfad/unternehmen-ca.pem
GIT_SSL_CAINFO=/certs/custom-ca.pem
SSL_CERT_FILE=/certs/custom-ca.pem
```

`CUSTOM_CA_FILE` wird in Backend und Parser eingebunden und gilt für Verbindungstests und Syncs aller
HTTP-Quellen; Git und die Inferenz-Clients nutzen die beiden anderen Werte. Eine einzelne Quelle kann stattdessen
`ca_bundle` tragen oder, nur für Tests, die Zertifikatsprüfung abschalten.

## 9. MCP-Zugang für IDEs

Das Backend bedient Streamable HTTP unter `<API_URL>/mcp`, ohne weiteren Dienst. Nutzer legen persönliche Tokens
unter Einstellungen > IDE / MCP an (Klartext nur einmal sichtbar, Ablauf nach 7, 30 oder 90 Tagen, sofort
widerrufbar); jeder Aufruf gilt mit den aktuellen Projekt- und Teamrechten des Nutzers, ein deaktivierter Nutzer
verliert auch den MCP-Zugang. In der IDE einen HTTP-MCP-Server mit der `/mcp`-Adresse und
`Authorization: Bearer <token>` eintragen, den Token im persönlichen Geheimnisspeicher der IDE, nie in einer
Projektdatei. Das SDK prüft Host- und Origin-Header: `API_URL`, Loopback und `FRONTEND_URL` sind erlaubt; ein
abweichender IDE-Host gehört nach `MCP_ALLOWED_HOSTS`, Browser-Clients nach `MCP_ALLOWED_ORIGINS`. Ausgehandelt wird
Protokollversion `2025-11-25`. IDE-Erweiterungen: `ide/README.md`.

Das Beweispaket (`answer_context`, auch im Chat) nimmt Stellen nach Beschreibung – Textstellen-Treffer und Stellen aus
Handbüchern, Tickets und Wiki – erst ab einer Kosinusähnlichkeit von 0,55 auf (`CODENA_EVIDENCE_MIN_SIMILARITY` am
Backend, E-31). Der Wert ist für bge-m3 gemessen; wer ein anderes Einbettungsmodell nutzt, prüft ihn mit einer Frage
ohne Bezug zum Bestand (darf nichts liefern) und einer passenden (muss die richtige Stelle liefern).

## 10. Quellen im Pilot anlegen

Alle Quellen werden im Konfigurationsdialog unter Wissensquellen angelegt; die Bedienung beschreibt das
Benutzerhandbuch. Für die Einrichtung beim Kunden wichtig:

- **GitLab (auch selbst gehostet):** Server-URL einschließlich Kontextpfad, Token mit Leserechten; ohne
  Benutzernamen wird `oauth2` verwendet. Untergruppen und paginierte Listen werden unterstützt. Maven-Plugins führt
  der Import nie aus.
- **Git ohne Zugang zum Git-Server:** Repository auf einem Rechner mit Zugang sichern und auf den Codena-Server
  kopieren, siehe Abschnitt 18.4.
- **GitLab Issues:** Server-URL, Read-API-Token und ausdrückliche Projekt-IDs oder Pfade (keine instanzweite
  Auswahl). Jeder Lauf liest offene und geschlossene Issues mit allen menschlichen Kommentaren neu; vertrauliche
  Issues und interne Kommentare werden ausgeschlossen, gelöschte nach einem vollständig erfolgreichen Lauf entfernt.
  Sichtbar sind die Inhalte für berechtigte Mitglieder des Codena-Projekts, die GitLab-Rechte werden nicht je Nutzer
  gespiegelt.
- **OpenProject:** Adresse der Instanz (mit Kontextpfad, ohne `/api/v3`), API-Token eines Kontos mit Leserechten
  (Kontoeinstellungen → Zugriffstokens; die API muss in der Administration aktiviert sein) und ausdrücklich gewählte
  Projekte (ID oder Kennung; Unterprojekte einzeln wählen). Der Quelltyp erscheint erst mit `"openproject": true` unter
  `connectors` in `config/features.json`. Gelesen werden Arbeitspakete (auch geschlossene) mit Kommentaren,
  Unteraufgaben, Relationen und benutzerdefinierten Feldern; interne Kommentare bleiben draußen. Titel verknüpfter
  Arbeitspakete aus nicht gewählten Projekten erscheinen mit, soweit das Token sie sieht. Wiki, Dokumente,
  Besprechungen und Anhang-Inhalte werden nicht indiziert. Je Lauf ein Abruf pro Arbeitspaket; nur geänderte werden
  neu eingebettet. Für interne Zertifizierungsstellen gilt `CUSTOM_CA_BUNDLE` wie bei den anderen Quellen.
- **Asana:** Personal Access Token oder Token eines Service-Kontos (Codena sieht, was dieses Konto sieht) und
  ausdrücklich gewählte Projekte; „Projekte aus Asana laden“ listet die nicht archivierten Projekte aller Workspaces
  des Tokens. Die Adresse ist `https://app.asana.com`; eine andere ist nur für Instanzen mit derselben API nötig.
  Der Quelltyp erscheint erst mit `"asana": true` unter `connectors` in `config/features.json`. Jeder Lauf liest
  alle Tasks samt Unteraufgaben und Kommentaren (ein Abruf je Task; Asana begrenzt je nach Tarif auf 150 bzw. 1.500
  Abrufe je Minute, Codena wartet bei 429), bettet aber nur geänderte Tasks neu ein. Systemeinträge des Verlaufs
  bleiben draußen. Codena holt Daten aus der Asana-Cloud ins Haus; es schreibt nichts zurück.
- **Confluence Server/Data Center:** Instanz-URL mit Kontextpfad, Spaces, Servicezugang (PAT ohne Benutzername oder
  Basic Auth). Lesebeschränkte Seiten bleiben ausgeschlossen. Vorab aus dem Paket prüfen:

  ```sh
  docker compose run --rm --no-deps --entrypoint python \
    -v "$PWD:/pilot:ro" backend-api /pilot/check_confluence.py \
    --url https://confluence.intern/confluence --token '<PAT>' --space DOCS --ca /certs/custom-ca.pem
  ```

- **CI-Ergebnisse (Maven):** Abschnitt 17; der CI-Runner liegt im Offline-Paket.
- **Ordner und Netzlaufwerke:** Abschnitt 18.
- **Symbol der Quelle:** Zu Beginn jedes Syncs holt der Parser-Worker höchstens einmal in sieben Tagen das Favicon des
  angebundenen Systems (Jira, Confluence, GitLab, OpenProject, WebDAV, Git über HTTP(S)), und zwar nur von der
  eingetragenen Adresse der Quelle, nie von einer fest eingebauten Domain; Asana bekommt deshalb kein Favicon. Die
  Anfrage geht ohne Zugangsdaten an den Host der Quelle, Weiterleitungen nur dorthin, mit derselben CA wie der Sync;
  höchstens 64 KB, nur Bilder. Schlägt sie fehl, zeigt Codena sein eigenes Symbol und versucht es nach einem Tag
  erneut; der Sync läuft immer weiter. `CODENA_SOURCE_ICONS=0` am Parser-Worker schaltet das Laden ab (E-29).

Keine Befehls- oder Diagnoseausgaben mit Zugangsdaten weitergeben. Nach der Einrichtung je eine Seite, ein Issue mit
Kommentar und eine Code-Fundstelle in Suche und Webansicht prüfen. Im Firmennetz bleiben DNS/Routing, CA,
Token-Rechte, Serverversionen, Maven-Profile und die fachliche Antwortqualität des Kundenmodells abzunehmen.

## 11. Abschlussprüfung

- [ ] `docker compose ps`: alle Dienste `healthy`, keine Neustarts
- [ ] `curl http://<server-adresse>:8000/health` liefert `{"status":"healthy"}`, `/version` die erwartete Version
- [ ] Browser auf `http://<server-adresse>:3000`: Anmeldeseite ohne CORS-Fehler in der Konsole (F12)
- [ ] Anmeldung mit dem Bootstrap-Admin, bei SSO zusätzlich über den IdP
- [ ] Embedding-Profil aktiv; erste Quelle indexiert, Suche liefert Treffer
- [ ] Bei Chat: Profiltest grün, eine Frage mit Belegen beantwortet
- [ ] TLS-Proxy und Firewall eingerichtet, bevor echte Daten kommen
- [ ] `.env` sicher abgelegt (Abschnitt 12)

## 12. Updates, Sicherung und Rollback

**Sichern** — drei Dinge, alles andere ist reproduzierbar:

| Pfad | Inhalt | Ohne Sicherung |
|---|---|---|
| `data/postgres` | Index, Quellen, Verknüpfungen, Topics, Erkenntnisse, Chats, Nutzer | vollständiger Neuimport |
| `./repos` (mit `repos/uploads`) | Git-Spiegel und hochgeladene Dokumente | Uploads verloren |
| `.env` | alle Geheimnisse, vor allem `MASTER_ENCRYPTION_KEY` | gesamter gespeicherter Inhalt unlesbar |

```sh
docker compose exec -T db pg_dump -U ${POSTGRES_USER} ${POSTGRES_DB} | gzip > codena-db-$(date +%F).sql.gz
tar czf codena-repos-$(date +%F).tar.gz ./repos
cp .env codena-env-$(date +%F).bak
```

Die `.env`-Sicherung so sicher aufbewahren wie den Server: zusammen mit dem Dump entschlüsselt sie alles. Vor jedem
Update sichern. Modellgewichte (`data/ollama`) lassen sich neu ziehen.

**Wiederherstellen:** `.env` zurücklegen, `docker compose up -d db`, Dump mit
`gunzip -c codena-db-<datum>.sql.gz | docker compose exec -T db psql -U ${POSTGRES_USER} ${POSTGRES_DB}` einspielen,
`repos/` entpacken, `docker compose up -d`.

**Rollback:** `CODENA_VERSION` in `.env` auf die vorige Version setzen und `docker compose up -d` (Weg C mit
`--no-build`, Weg B mit der Offline-Compose-Datei). Das geht nur, solange das alte Image noch lokal liegt
(`docker images | grep codena-`); Weg B und C behalten alte Tags, Weg A nur bei eindeutiger `CODENA_VERSION`.
Migrationen laufen beim Start automatisch und nur vorwärts. Hat die neue Version das Schema migriert (Alembic-Ausgabe
in `docker compose logs backend-api`), reicht das alte Image nicht: Stack mit `docker compose down` anhalten (Volumes
bleiben), Dump und `.env` von vor dem Update zurückspielen, Version zurücksetzen, starten und wie nach einer
Installation prüfen. Daten zwischen Update und Rollback gehen dabei verloren. Einen vollständigen Update-Rollback-Zyklus
vor dem Pilot einmal mit Wegwerfdaten üben.

**Datenbank-Image wechseln** (erstmals 13.12.2026: `pgvector/pgvector:0.8.6` auf das eigene `codena-db`,
pgvector 0.8.7, PostgreSQL 16.15 → 16.16): Innerhalb von PostgreSQL 16 bleibt `data/postgres` lesbar, es ist kein
Dump und Restore nötig. Der Katalog der Erweiterung folgt beim nächsten Backend-Start von selbst
(`ALTER EXTENSION vector UPDATE` in `backend/alembic/env.py`, nur wenn die Version abweicht); die Reihenfolge von
Backend- und DB-Update ist egal. Trotzdem vorher sichern wie oben: Zurück auf ein älteres DB-Image geht nur über den
Dump, weil die alte Bibliothek den neueren Erweiterungsstand nicht kennt. Ein Wechsel der PostgreSQL-Hauptversion
ist ein eigener Umzug mit Dump und Restore.

## 13. Betrieb: Überwachung und Diagnose

Codena bringt keinen Monitoring-Stack mit; das vorhandene Werkzeug des Kunden (Zabbix, Prometheus Blackbox, cron +
curl) zeigt auf:

- `GET <API_URL>/health/live`: 200, solange die API antwortet (nutzt auch der Container-Healthcheck);
- `GET <API_URL>/health`: prüft Postgres, Valkey und den aktiven Modellendpunkt, 503 mit dem fehlerhaften Eintrag in
  `checks`; nennt auch pausierte, fehlerhafte und überfällige Quellen;
- `docker compose ps`: jeder Dienst hat einen Healthcheck (`unhealthy` statt nur `Up`), alle laufen mit
  `restart: always`;
- Plattenplatz von `data/postgres` und `repos/`.

Docker-Protokolle sind je Dienst auf 3 × 10 MB begrenzt. Backend, Parser-Worker, Link-Worker und Beat schreiben
zusätzlich nach `data/logs/<dienst>/` (stündlich gekürzt auf `LOG_FILE_MAX_MB`, 100, mit `LOG_FILE_KEEP`, 3, älteren
Teilen); diese Dateien überstehen Neustarts. Jede Zeile trägt die Trace-ID der Anfrage, die das Frontend auch bei
Fehlermeldungen zeigt. Mehr Detail: `LOG_LEVEL=DEBUG` und `docker compose up -d`.

**Diagnosepaket — vor jedem Neustart erzeugen.** Ein Neustart leert den Protokollpuffer; was das Problem erklärt,
ist danach weg. Im Installationsverzeichnis (im Repository `scripts/generate_diagnostics.py`):

```sh
python3 generate_diagnostics.py
```

Braucht nur Python 3 und Docker und schreibt `codena-diagnostics-<zeit>.tar.gz` mit Host-Daten (OS, CPU, Speicher,
Platten, `nvidia-smi`, Docker-Versionen), Containerzustand (Neustarts, OOM, Exitcode, Health, Images, Limits),
`/version`, `/health`, `alembic current`, Datenbankzustand ohne Inhalte (Quellen mit Fehlerart und Sync-Protokoll,
KI- und Embedding-Profile ohne Schlüssel, Modellwechsel, fehlgeschlagene Dateien, Tabellengrößen), Celery-Queues,
Sync-Sperren, Protokollen aller Dienste und der Ollama-Sicht auf Modelle und GPU. `.env` und alle Zugangsdaten in den
gesammelten Texten sind geschwärzt; Dokumente, Vektoren und Chattexte sind nicht enthalten. Administratoren können
ein reduziertes Paket ohne Shell unter Einstellungen > Logs erzeugen (ohne Container-, Image- und GPU-Daten).

## 14. Fehlerbehebung

| Symptom | Ursache und Abhilfe |
|---|---|
| Kein SSO-Knopf auf der Anmeldeseite | Nicht alle drei OIDC-Werte gesetzt. `docker compose exec backend-api env \| grep OIDC`, dann `docker compose up -d`. Der Passwort-Login geht unabhängig davon |
| Nach dem IdP-Login Fehlerseite, CORS-Fehler oder Umleitung auf `localhost` | `API_URL`/`FRONTEND_URL` stehen noch auf `localhost` oder die Callback-Adresse ist beim IdP nicht exakt registriert (auch `http` vs. `https`). „Invalid parameter: redirect_uri“ kommt vom IdP |
| Jedes Token „issued in the future“ | Uhr von IdP und Server weichen ab; Codena toleriert 60 s, Zeitsynchronisation des Hosts prüfen |
| Admin-Rolle oder Teams aus dem IdP wirken nicht | Rollen/Gruppen stehen nicht im ID-Token; Mapper anlegen (Abschnitt 16.4). Das Backend warnt im Log |
| `.env` geändert, nichts passiert | `restart` liest `.env` nicht; `docker compose up -d` |
| Build bricht mit `image "codena-parser-worker:<tag>" already exists` ab | Parallelbuild unter Docker 29; die drei Images nacheinander bauen, dann `docker compose up -d --no-build` |
| `read …: is a directory` bei jedem Compose-Aufruf | `COMPOSE_FILE` ist leer |
| Chat meldet, dass kein Modell konfiguriert ist | `LLM_MODEL=disabled` und kein KI-Profil; Profil unter Einstellungen > KI anlegen. `bge-m3` ist kein Chatmodell |
| Chat-Agent nutzt keine Werkzeuge | Modellserver liefert keine Tool-Aufrufe (Abschnitt 6.1); mit `./test-remote-inference.sh` prüfen |
| `localhost` als Modelladresse erreicht nichts | Im Container ist `localhost` der Container selbst; `host.docker.internal` oder gemeinsames Netz (Abschnitt 6.1) |
| Ollama plötzlich sehr langsam | Nach Treiberupdate auf CPU ausgewichen; Container neu anlegen (Abschnitt 6.3) |
| `/health` meldet 404 beim Modellendpunkt | Protokoll oder Basis-URL im aktiven Profil passt nicht zum Server |
| Zertifikatsfehler bei Confluence, Jira, GitLab | Interne CA fehlt; `CUSTOM_CA_FILE` setzen (Abschnitt 8) |
| Stack nach Lizenzablauf gesperrt | Neue Lizenzdatei auf der Sperrseite oder im Konfigurationsdialog einspielen (Abschnitt 19) |

## 15. Release-Hinweise

Der Java-Parser wird zur Entwicklungszeit aus der gepinnten ANTLR-Grammatik erzeugt; auf dem Zielhost ist keine
Generierung nötig (`parser/java/grammar/README.md`, `docs/OSS-CLEARING.md`). Laufzeit-Images enthalten weder Tests
noch Entwicklungsabhängigkeiten; der Testdienst startet nur ausdrücklich:

```sh
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile test \
  run --rm parser-test python -m pytest tests/test_t51_integration.py -q
```

Nach jeder Grammatikänderung vor der Auslieferung die Golden-Tests (COBOL und Java) laufen lassen.

## 16. SSO im Einzelnen

Diese Anleitung richtet sich an Codena-Administratoren und beschreibt die Einrichtung von Single Sign-On über OpenID Connect (OIDC). Unterstützt werden unter anderem Keycloak, Microsoft Entra ID, Okta und Authentik.

SSO ergänzt den lokalen Passwort-Login. Der lokale Login bleibt als Notfall- und Administrationszugang erhalten.

### 16.1 Voraussetzungen

Benötigt werden:

- ein erreichbarer OIDC-Identity-Provider (IdP),
- die Issuer-URL des IdP,
- eine Client-ID,
- ein Client-Secret für einen vertraulichen OIDC-Client,
- eine von Browser und IdP erreichbare Codena-Adresse.

`API_URL` muss auf die öffentliche Backend-Adresse zeigen. Die Redirect-URI wird daraus automatisch gebildet:

```text
<API_URL>/auth/oidc/callback
```

Beispiel:

```text
https://codena.example.com/auth/oidc/callback
```

Diese URI muss im IdP exakt eingetragen werden. Schon ein anderer Hostname, Port, Pfad oder ein zusätzlicher Slash führt zu einem Redirect-Fehler.

### 16.2 OIDC-Client im IdP anlegen

Im Identity-Provider einen neuen OIDC-Client anlegen:

- Flow: Authorization Code / Standard Flow
- Client-Typ: vertraulich (`confidential`), sofern der IdP diese Unterscheidung anbietet
- Redirect-URI: die aus `API_URL` gebildete URI
- Scopes: mindestens `openid`, zusätzlich `profile` und `email`
- Client-Secret: erzeugen und sicher aufbewahren

Die genaue Bezeichnung der Einstellungen hängt vom IdP ab. Für Keycloak ist die Issuer-URL normalerweise die Realm-URL, zum Beispiel:

```text
https://sso.example.com/realms/codena
```

Für Microsoft Entra ID stehen Registrierung, Issuer und Besonderheiten in Abschnitt 16.9.

### 16.3 Codena konfigurieren

In der `.env` des Codena-Deployments folgende Werte setzen:

```dotenv
API_URL=https://codena.example.com
FRONTEND_URL=https://codena.example.com

OIDC_ISSUER=https://sso.example.com/realms/codena
OIDC_CLIENT_ID=codena
OIDC_CLIENT_SECRET=<geheimes-client-secret>
```

SSO wird nur aktiviert, wenn alle drei `OIDC_*`-Werte gesetzt sind. Die Namen sind fest vorgegeben; insbesondere heißt die Variable `OIDC_ISSUER`, nicht `OIDC_ISSUER_URL`.

Die Änderungen übernehmen:

```sh
docker compose up -d
```

`docker compose restart` reicht für `.env`-Änderungen nicht zuverlässig aus, weil Compose die Variablen beim Erzeugen des Containers übergibt.

### 16.4 Rollen und Teams automatisch zuordnen

Ohne zusätzliche Konfiguration wird jeder neue SSO-Nutzer als normaler Codena-Nutzer (`user`) angelegt. Teams und Administratorrechte werden dann manuell unter **Einstellungen → Nutzer** vergeben.

#### Standard-Team

Alle neuen SSO-Nutzer können automatisch einem vorhandenen Codena-Team zugeordnet werden:

```dotenv
OIDC_DEFAULT_TEAM=Alle Mitarbeiter
```

Das Team muss in Codena bereits existieren. Nicht vorhandene Teams werden nicht automatisch angelegt.

#### IdP-Rollen zu Superusern abbilden

Nur ausdrücklich benannte IdP-Rollen dürfen Administratorrechte erhalten:

```dotenv
OIDC_ADMIN_ROLES=codena-admin,codena-superuser
```

Besitzt ein SSO-Nutzer eine dieser Rollen, erhält er in Codena die Rolle `superuser`. Ist `OIDC_ADMIN_ROLES` gesetzt, wird die Codena-Rolle bei jedem SSO-Login anhand der IdP-Rollen synchronisiert. Deshalb sollten hier nur vertrauenswürdige, eng gefasste Rollen stehen.

#### IdP-Gruppen oder Rollen auf Codena-Teams abbilden

Als JSON:

```dotenv
OIDC_TEAM_MAPPING={"developers":"Entwicklung","operations":"Betrieb"}
```

Oder als kurze Kommaliste:

```dotenv
OIDC_TEAM_MAPPING=developers=Entwicklung,operations=Betrieb
```

Die Zielteams müssen vorher in Codena angelegt werden. Die Synchronisation fügt die passenden Teammitgliedschaften hinzu und entfernt keine manuell vergebenen Mitgliedschaften.

#### Abweichende Claim-Namen

Standardmäßig liest Codena Rollen aus `roles` und Gruppen aus `groups`. Für abweichende Claim-Namen oder verschachtelte Claims können die Pfade angepasst werden:

```dotenv
OIDC_ROLES_CLAIM=realm_access.roles
OIDC_GROUPS_CLAIM=groups
```

Codena wertet ausschließlich das **ID-Token** aus. Rollen und Gruppen müssen dort ankommen; was nur im Access-Token steht, sieht Codena nicht. Stehen `realm_access.roles` oder `resource_access.*.roles` im ID-Token, werden sie zusätzlich berücksichtigt. Für andere IdPs die tatsächlich gelieferten Claims mit deren Token-/Claim-Ansicht prüfen (Entra ID: App-Rollen oder Gruppen-Claim, siehe Abschnitt 9; Okta: Groups-Claim im Authorization Server).

Fehlen bei gesetztem `OIDC_ADMIN_ROLES` oder `OIDC_TEAM_MAPPING` alle Rollen- und Gruppen-Claims im ID-Token, schreibt das Backend beim Login eine Warnung ins Log („enthält keine Rollen- oder Gruppen-Claims“). Bei einem Nutzer, der im IdP tatsächlich keine Rolle und keine Gruppe hat, ist sie harmlos. Achtung: Mit gesetztem `OIDC_ADMIN_ROLES` wird ein Nutzer ohne passende Rolle bei jedem Login auf `user` zurückgesetzt, auch wenn er in Codena von Hand zum Superuser gemacht wurde.

#### Keycloak: Rollen und Gruppen ins ID-Token aufnehmen

Ab Werk legt Keycloak (geprüft mit 26.8) Realm-Rollen **nur ins Access-Token** und Gruppen in **gar kein** Token. Ohne die folgenden zwei Mapper bleiben Admin-Rolle und Team-Zuordnung wirkungslos, der Login selbst funktioniert aber. Im Keycloak-Adminbereich unter *Clients → `<client>` → Client scopes → `<client>-dedicated` → Add mapper → By configuration*:

| Mapper-Typ | Name | Token Claim Name | Weitere Einstellungen |
|---|---|---|---|
| User Realm Role | `roles` | `roles` | Multivalued an, **Add to ID token an** |
| Group Membership | `groups` | `groups` | Full group path **aus**, **Add to ID token an** |

Prüfen unter *Client scopes → Evaluate*: Nutzer wählen, „Generated ID token“ muss `roles` und `groups` enthalten. Codena liest danach mit den Standardwerten (`OIDC_ROLES_CLAIM`/`OIDC_GROUPS_CLAIM` leer lassen).

#### Uhrzeit

IdP und Codena-Server sollten per NTP synchronisiert sein. Codena toleriert bis zu 60 Sekunden Abweichung bei der Prüfung von `iat`/`nbf`/`exp`; größere Abweichungen führen zu „Identity Provider hat ein ungültiges ID-Token geliefert“.

### 16.5 Einrichtung in der Codena-Oberfläche prüfen

Mit einem lokalen Codena-Administrator anmelden und **Einstellungen → System & SSO** öffnen.

Dort stehen zur Verfügung:

- SSO-Status, Issuer und Client-ID,
- Status des Client-Secrets, ohne das Secret anzuzeigen,
- die kopierbare Redirect-URI,
- **IdP-Verbindung testen** für die OIDC-Discovery,
- eine Mapping-Simulation für Rollen und Gruppen,
- die konfigurierten Zielteams und deren Existenz in Codena.

Die Oberfläche zeigt die Konfiguration nur an und testet sie. Änderungen an `.env` werden weiterhin auf dem Server vorgenommen und anschließend mit `docker compose up -d` übernommen.

### 16.6 Erster Login

1. Prüfen, dass die SSO-Schaltfläche auf der Codena-Anmeldeseite erscheint.
2. Mit einem Testkonto des IdP anmelden.
3. Prüfen, ob der Nutzer unter **Einstellungen → Nutzer** angelegt wurde.
4. Rolle und Teamzuordnung kontrollieren.
5. Erst danach die Einrichtung für weitere Benutzer freigeben.

Der erste SSO-Nutzer erhält nur dann automatisch Zugriff auf Inhalte, wenn ein passendes Standard-Team oder Mapping konfiguriert ist. Ohne Teamzuordnung kann ein Administrator den Nutzer nachträglich einem Team zuweisen.

### 16.7 Fehlersuche

#### Keine SSO-Schaltfläche

Prüfen, ob alle drei Variablen im Backend-Container vorhanden sind:

```sh
docker compose exec backend-api env | grep '^OIDC_'
```

Danach die Container mit `docker compose up -d` neu erzeugen.

#### Redirect-URI wird vom IdP abgelehnt

`API_URL` prüfen und die daraus gebildete URI exakt im IdP eintragen:

```text
<API_URL>/auth/oidc/callback
```

`API_URL` muss die Adresse sein, die der Browser erreicht. `localhost` funktioniert nur, wenn der Browser auf demselben Rechner wie der Codena-Server läuft.

#### Verbindungstest schlägt fehl

- `OIDC_ISSUER` auf Schreibfehler und den richtigen Realm/Tenant prüfen.
- Vom Backend-Container aus muss `https://<issuer>/.well-known/openid-configuration` erreichbar sein.
- Proxy-, Firewall- und DNS-Regeln prüfen.
- Backend-Logs ansehen:

```sh
docker compose logs --tail=100 backend-api
```

#### Login klappt, aber Admin-Rolle oder Teams werden nicht vergeben

Fast immer fehlen Rollen oder Gruppen im ID-Token (siehe Abschnitt 16.4, „Keycloak: Rollen und Gruppen ins ID-Token aufnehmen“). Im Backend-Log steht dann beim Login „enthält keine Rollen- oder Gruppen-Claims“. Die Mapping-Simulation in **System & SSO** hilft erst, wenn die Claims tatsächlich ankommen.

#### „Identity Provider hat ein ungültiges ID-Token geliefert“

Backend-Log prüfen. Steht dort `issued in the future` oder `expired`, weichen die Uhren von IdP und Codena-Server um mehr als 60 Sekunden ab: NTP auf beiden Hosts einrichten.

#### Nutzer wird angelegt, sieht aber keine Projekte

Prüfen, ob `OIDC_DEFAULT_TEAM` oder `OIDC_TEAM_MAPPING` auf ein tatsächlich vorhandenes Codena-Team zeigt. Alternativ den Nutzer unter **Einstellungen → Nutzer** manuell einem Team zuweisen.

### 16.8 Sicherheit

- Codena und den IdP produktiv nur über HTTPS betreiben.
- Das Client-Secret niemals in Git, Screenshots oder Support-Tickets veröffentlichen.
- `OIDC_ADMIN_ROLES` nur mit ausdrücklich freigegebenen Admin-Rollen befüllen.
- Den lokalen Bootstrap-Administrator als Notfallzugang geschützt aufbewahren.
- Nach einer Änderung der IdP-Rollen mit einem Testkonto prüfen, ob Rolle und Teamzuordnung wie erwartet synchronisiert werden.

### 16.9 Microsoft Entra ID

Entra ID (früher Azure AD) ist ein gewöhnlicher OIDC-Anbieter; Codena braucht dafür keine Sonderbehandlung. Die Schritte unten folgen dem dokumentierten Verhalten von Entra. Ein Lauf gegen einen echten Entra-Tenant steht noch aus (echt geprüft ist bisher Keycloak 26.8, siehe `docs/DEPLOYMENT.md`).

#### App registrieren

Im Microsoft Entra Admin Center unter *App registrations → New registration*:

- **Supported account types:** nur dieses Verzeichnis (*Single tenant*).
- **Redirect URI:** Plattform *Web*, Wert `<API_URL>/auth/oidc/callback`. Entra akzeptiert nur `https://`-Adressen; einzige Ausnahme ist `http://localhost`. Ein Codena-Server ohne TLS lässt sich mit Entra nicht anbinden.
- Unter *Certificates & secrets* ein **Client-Secret** anlegen. Der Wert wird nur einmal angezeigt. Codena unterstützt nur Secrets, keine Zertifikate.
- Unter *API permissions* genügen die delegierten Berechtigungen `openid`, `profile` und `email`. Ist die Nutzerzustimmung im Tenant abgeschaltet, muss ein Entra-Admin einmal *Grant admin consent* auslösen.

Werte für die `.env`:

```dotenv
OIDC_ISSUER=https://login.microsoftonline.com/<Directory (tenant) ID>/v2.0
OIDC_CLIENT_ID=<Application (client) ID>
OIDC_CLIENT_SECRET=<Secret-Wert>
```

Der Issuer muss die Tenant-ID enthalten. Mit `common` oder `organizations` liefert Entra einen Platzhalter statt des echten Issuers, und Codena lehnt jedes ID-Token ab.

#### Zugriff auf zugewiesene Nutzer beschränken

Ab Werk darf sich jeder Nutzer des Tenants anmelden; Codena legt ihn beim ersten Login an und ordnet ihn gegebenenfalls `OIDC_DEFAULT_TEAM` zu. Deshalb unter *Enterprise applications → <App> → Properties* **Assignment required** auf **Yes** stellen und unter *Users and groups* nur die vorgesehenen Nutzer oder Gruppen zuweisen.

#### Rollen und Teams über App-Rollen

Empfohlen ist, Admin-Rechte **und** Teams über App-Rollen abzubilden statt über Gruppen:

1. In der App-Registrierung unter *App roles* je Zweck eine Rolle anlegen, *Allowed member types* „Users/Groups“, zum Beispiel mit den Werten `Codena.Admin`, `Codena.Team.Entwicklung`, `Codena.Team.Betrieb`.
2. Unter *Enterprise applications → <App> → Users and groups* Nutzer oder Gruppen den Rollen zuweisen. Gruppen zuzuweisen setzt eine Entra-ID-P1-Lizenz voraus; ohne sie werden Nutzer einzeln zugewiesen.
3. In Codena:

```dotenv
OIDC_ADMIN_ROLES=Codena.Admin
OIDC_TEAM_MAPPING=Codena.Team.Entwicklung=Entwicklung,Codena.Team.Betrieb=Betrieb
```

Zugewiesene App-Rollen stehen ohne weitere Einstellung im Claim `roles` des ID-Tokens, `OIDC_ROLES_CLAIM` und `OIDC_GROUPS_CLAIM` bleiben leer. Codena wertet Rollen und Gruppen gemeinsam aus, deshalb funktioniert `OIDC_TEAM_MAPPING` auch mit Rollen.

#### Wenn doch Gruppen verwendet werden

Unter *Token configuration → Add groups claim* den Gruppen-Claim für das ID-Token aktivieren, am besten mit der Auswahl „Groups assigned to the application“. Zu beachten:

- Entra liefert für Cloud-Gruppen die **Objekt-ID** (GUID), nicht den Namen. Das Mapping lautet dann zum Beispiel `OIDC_TEAM_MAPPING={"3f2a8c1e-…": "Entwicklung"}`.
- Ist ein Nutzer in mehr als 200 Gruppen, lässt Entra den Gruppen-Claim ganz weg und verweist stattdessen auf Microsoft Graph. Codena fragt Graph nicht ab; die Teamzuordnung fällt für diesen Nutzer still aus. Die Auswahl „Groups assigned to the application“ oder App-Rollen vermeiden das.

#### E-Mail und Benutzername

Der Claim `email` ist bei Entra nicht garantiert. Unter *Token configuration → Add optional claim → ID* `email` hinzufügen; er kommt trotzdem nur, wenn beim Nutzer eine E-Mail-Adresse gepflegt ist. Fehlt er, bildet Codena den Benutzernamen aus `preferred_username` (meist der UPN, z. B. `max.muster-firma.de`) und lässt die E-Mail leer.

#### App-Registrierung nicht neu anlegen

Codena erkennt SSO-Nutzer an `sub`. Bei Entra ist `sub` je App-Registrierung verschieden. Wird die Registrierung gelöscht und neu angelegt (neue Client-ID), legt Codena beim nächsten Login für jeden Nutzer ein **zweites Konto** an; Rollen und Teams lassen sich über das Mapping neu herstellen, persönliche Daten wie Chats hängen am alten Konto. Bei abgelaufenem Secret deshalb nur ein neues Secret in der bestehenden Registrierung erzeugen.

#### Laufender Betrieb

- **Secret-Ablauf:** Entra-Secrets gelten höchstens 24 Monate. Nach Ablauf scheitert jeder SSO-Login mit „Anmeldung beim Identity Provider ist fehlgeschlagen“; im Backend-Log steht ein `AADSTS`-Fehlercode. Ablaufdatum im Betriebskalender führen und rechtzeitig ein neues Secret eintragen (`.env`, danach `docker compose up -d`).
- **Austritte:** Eine Sperre in Entra beendet keine laufende Codena-Sitzung; sie gilt bis zu 14 Tage weiter. Beim Offboarding das Codena-Konto zusätzlich unter **Einstellungen → Nutzer** deaktivieren.
- **Abmelden:** Die Abmeldung in Codena beendet nicht die Microsoft-Sitzung. Ein erneuter Klick auf SSO meldet ohne Passwortabfrage wieder an.
- **MFA und Conditional Access** greifen vollständig bei Microsoft; Codena muss dafür nichts einstellen.

#### Netzwerk und Proxy

Das Backend ruft `https://login.microsoftonline.com` selbst auf (Discovery, Token-Austausch, Signaturschlüssel). Ausgehendes HTTPS dorthin muss erlaubt sein. Braucht das Netz einen Proxy: `docker-compose.yml` reicht keine Proxy-Variablen durch. Sie lassen sich für alle Container über die Docker-Client-Konfiguration des Betriebsnutzers setzen (`~/.docker/config.json`, Abschnitt `proxies`). Dort unbedingt `noProxy` mit den internen Dienstnamen füllen (`db,redis,ollama,backend-api,frontend,localhost,127.0.0.1` sowie interne Modell-Endpunkte), sonst laufen auch interne Aufrufe über den Proxy. Danach die Container mit `docker compose up -d --force-recreate` neu erzeugen.

In vollständig abgeschotteten Netzen ist Entra ID nicht erreichbar. Dort kommt ein lokaler IdP in Frage, etwa AD FS ab Version 2016 (spricht OIDC) oder Keycloak mit Anbindung an das Active Directory.

## 17. Maven- und Testergebnisse aus der CI

Im Änderungspaket „CI-Anbindung verwalten“ öffnen. Ein Projekt-Admin wählt die
Git-Quelle, gibt dem Zugang einen Namen und erstellt ein CI-Token.
Das Token einmalig als Secret `CODENA_CI_TOKEN` in der Pipeline speichern.
`CODENA_SOURCE_ID` und `CODENA_URL` als Pipelinevariablen setzen. Die URL zeigt
auf die erreichbare Backend-Basis einschließlich etwaigem API-Präfix.
Token sind an Quelle, Repository, konfigurierten Branch und die Berechtigungen
ihres Erstellers gebunden. Die Oberfläche stellt standardmäßig 90 Tage
Gültigkeit aus. Projekt-Admins können Tokens widerrufen.

Der CI-Runner benötigt Python 3.11+, Git und das Projekt-JDK. Er verwendet den
vorhandenen Maven-Wrapper, andernfalls `mvn` aus dem PATH. Das Git-Checkout
muss dem gemeldeten Commit entsprechen und für versionierte Dateien sauber sein.
Die Codena-Instanz muss vom Runner aus erreichbar sein. Für Unternehmens-CAs
kann `CODENA_CA_FILE` auf ein PEM-Bundle zeigen.

### 17.1 GitHub Actions

`scripts/ci-examples/maven-ci.github.yml` zeigt einen vollständigen Job.
Die Composite Action führt `clean verify` aus, erzeugt anschließend das
effektive POM und JSON-Abhängigkeitsbäume und veröffentlicht die Ergebnisse.
Ein fehlgeschlagener Maven-Build liefert nach dem Upload weiterhin seinen
ursprünglichen Fehlercode. Für mehrere JDKs/Profile erhält jede Kombination
einen eigenen stabilen `variant`-Wert. Ein freigegebener Codena-Commit kann
anstelle von `@develop` als Action-Referenz verwendet werden.

Die Beispielpipeline läuft für den konfigurierten Main-Branch. Weitere Branches
verwenden die entsprechende Codena-Git-Quelle und deren Token.
Zugriff auf die private Action muss für das aufrufende Repository eingerichtet
sein. Selbst gehostete Codena-Instanzen benötigen gegebenenfalls einen
selbst gehosteten GitHub-Runner im selben Netz.

### 17.2 GitLab und andere CI-Systeme

Der Offline-Bundle enthält `ci-runner/`. Diesen Ordner auf dem CI-Runner
bereitstellen und `CODENA_CI_RUNNER` auf
`ci-runner/scripts/publish_maven_ci.py` setzen. Alternativ dieselbe Datei
aus einem vollständigen Codena-Checkout verwenden. Die beiden zugehörigen
Python-Helfer werden relativ zum Tool-Verzeichnis geladen. Eine zusätzliche
Python-Paketinstallation ist dafür nicht nötig.

`scripts/ci-examples/maven-ci.gitlab.yml` verwendet dieses Werkzeug. GitLab-Pipeline-ID,
Jobname, Job-ID als Wiederholungsnummer und Commit werden automatisch übernommen.
Jenkins verwendet Buildnummer und Jobname. Andere Systeme übergeben
`--provider generic --run-id <stabile-id> --job-name <job> --branch <branch>`.
`--profiles integration,soap` gilt sowohl für den Build als auch für die
Metadatenziele. Zusätzliche Maven-Argumente können wiederholt mit
`--maven-arg=-Dname=value` übergeben werden.

Für bestehende Buildjobs ist `--publish-only --status success|failed|cancelled`
verfügbar. Dann müssen deren Artefakte bereits für genau dieses Checkout
vorliegen. Der normale Runner entfernt alte bekannte Reportdateien vor dem
Build, damit ein früh abbrechender neuer Lauf keine alten Testergebnisse meldet.

### 17.3 Datenfluss und Anzeige

Die CI veröffentlicht einen abgeschlossenen Job an `POST /ci/builds` mit
`Authorization: Bearer <CI-Token>`. Der Browserzugang und persönliche
MCP-Tokens sind getrennt davon. Der Upload darf vor dem Git-Sync eintreffen.
Er wird dauerhaft gespeichert und erscheint automatisch im Änderungspaket,
sobald dessen vollständig indizierter Quellstand denselben Commit,
dieselbe Quelle und den passenden Branch/Repository-Kontext hat.

Pro Maven-Modul werden das effektive POM, der JSON-Abhängigkeitsbaum und
Surefire-/Failsafe-Ergebnisse gesammelt. Das effektive POM wird vor dem Upload
auf Modulkoordinaten und Abhängigkeiten reduziert. Properties, Plugin-Konfiguration,
Testausgaben und Stacktraces werden verworfen. Artefakt-Hashes halten den Bezug
zu den Originalberichten der Pipeline. Testergebnisse umfassen Zähler und eine
begrenzte Liste fehlgeschlagener Tests. Pipeline-Links öffnen die vollständigen
CI-Logs. Buildstatus und Teststatus sind getrennt sichtbar.

Identisch wiederholte Uploads desselben Jobs/Versuchs liefern denselben
Datensatz. Abweichende Inhalte derselben Identität liefern HTTP 409.
Ein neuer Versuch verwendet eine größere `attempt`-Nummer. Für dieselbe
Pipeline, Job und Variante wird im Paket der höchste vorhandene Versuch gezeigt.
Verspätet eintreffende frühere Versuche ersetzen ihn nicht. Unterschiedliche
Pipelines und Varianten bleiben einzeln sichtbar.

Fehlende oder beschädigte Testberichte bedeuten „unbekannt“ beziehungsweise
„unvollständig“. Eine grüne Pipeline allein bestätigt keine bestandenen Tests.
Es gibt keine automatische Aussage über Testabdeckung. Ein erfolgreicher Teil
eines begrenzten Berichtssatzes bestätigt keinen vollständigen Testlauf.

### 17.4 Grenzen und Betrieb

Ein Upload umfasst maximal 8 MB, 200 Modulberichte und 1.000 Testreports je Modul.
Der Runner begrenzt die Gesamtzahl der eingesammelten Testreports auf 1.000.
Große Maven-Artefakte werden mit explizitem Hinweis ausgelassen, wenn sonst der
gesamte Upload zu groß würde. Das Paket zeigt bis zu 20 passende CI-Jobs und
meldet eine Kürzung. Die gespeicherten Berichte bleiben unveränderlich.
Aufbewahrung und Bereinigung sind Teil der Projekt-/Quellenverwaltung.

Die Herkunft wird durch den quellengebundenen CI-Zugang belegt. Die Angaben
stammen aus dessen Pipeline. Codena führt beim Import keine Maven-Plugins aus
und übernimmt die Artefakte nicht automatisch in den Java-Resolver-Klassenpfad.

Maven dokumentiert das aggregierte effektive POM und das JSON-Format des
Dependency-Plugins in den offiziellen Pluginbeschreibungen.
[Effective POM](https://maven.apache.org/plugins/maven-help-plugin/effective-pom-mojo.html),
[Dependency Tree](https://maven.apache.org/plugins/maven-dependency-plugin/tree-mojo.html).

### 17.5 Lokale Abnahme am 07.11.2026

911 Backend-Tests (1 Skip), 854 Parser-Tests (7 Skips) und 1.108 Frontend-Tests
bestanden. Zusätzlich bestanden 15 Installer-/Offline-Tests, TypeScript,
ESLint, Design-Token-Prüfung, Ruff, Formatprüfung und Shell-Syntaxprüfung.
Migration 0047 wurde auf einer isolierten Datenbank vorwärts und rückwärts
geprüft. Der Runner-End-to-End-Test verwendet simuliertes Maven und einen
echten HTTP-Upload durch die API bis zur Datenbank. Eine externe
Unternehmenspipeline wird mit deren URL, Quell-ID, Runner und CI-Secret
in ihrer Zielumgebung aktiviert.

### 17.6 Nutzung über Chat und MCP

CI-Läufe sind auch in `answer_context`, `search_knowledge` und
`inspect_change_package` verfügbar. Die kompakte Darstellung zeigt denselben
Build-/Teststatus und dieselbe Commit-Zuordnung wie das Web-Änderungspaket,
begrenzt aber die Detailmenge und weist Kürzungen aus. Das reine Lesen benötigt
den bestehenden persönlichen MCP-Zugang; CI-Upload-Tokens bleiben getrennt.

Der Chat zitiert einen gelieferten Lauf mit `[CI:id]` und speichert dessen
Snapshot an der Antwort. Die Quellenanzeige öffnet die Build-/Testdetails und
den Pipeline-Link. Ein späterer CI-Lauf verändert keine alte Chat-Antwort.

## 18. Ordner und Netzlaufwerke

Codena indiziert Dokumente aus einem lokalen Ordner oder einer Netzfreigabe und hält sie aktuell. Ein API-Zugang
oder Cloud-Connector ist dafür nicht nötig.

### 18.1 Ablauf

`parser-beat` startet stündlich einen Scan jeder Ordnerquelle. Der Scan:

1. durchläuft den Ordner rekursiv,
2. bildet für jede unterstützte Datei einen MD5-Hash; Dateien mit unveränderter Größe und Änderungszeit werden nicht
   neu gelesen, das schont das NAS,
3. vergleicht mit dem letzten Scan (`folder_scan_files`) und indiziert nur neue oder geänderte Dateien,
4. entfernt gelöschte Dateien aus dem Index, aber **nur nach einem vollständigen Scan**. War ein Verzeichnis nicht
   lesbar, wird in diesem Lauf nichts gelöscht, und das Sync-Log sagt das.

Ignoriert werden versteckte Dateien und Ordner, Office-Sperrdateien (`~$…`), `Thumbs.db`, `desktop.ini`,
`.DS_Store`, `*.tmp`, `*.bak`, `*.swp`, `*.lnk` und Papierkorb- oder Vorschauordner von NAS-Systemen (`#recycle`,
`@eaDir`, `$RECYCLE.BIN`). Dateien über `FOLDER_MAX_FILE_MB` (Standard 200) werden übersprungen und im Log gezählt.
Ist der Embedding-Dienst nicht erreichbar, endet der Lauf mit Fehler, und das Dokument wird beim nächsten Lauf erneut
versucht. Der Sync-Knopf in der Quellenkarte startet jederzeit einen Scan von Hand.

**Formate:** `.pdf` (Textebene, sonst OCR), `.docx`, `.xlsx`, `.pptx`, `.odt`, `.ods`, `.odp`, `.html`, `.htm`,
`.csv`, `.txt`, `.md`. Textdateien werden als UTF-8, UTF-16 mit BOM, Windows-1252 oder Latin-1 gelesen. `.doc`
(Word 97–2003) und `.rtf` liest Codena ohne externe Konverter. Nicht lesbar sind Word 6/95, passwortgeschützte und
beschädigte Dateien; das Log nennt sie und bittet um `.docx`.

### 18.2 Einrichtung

1. In `.env` den absoluten Host-Pfad setzen, etwa `WATCHED_FOLDER=/mnt/nas/Wissensbasis`. Er wird nur lesend als
   `/watched` in `backend-api`, `parser-worker` und `parser-beat` eingebunden. Danach `docker compose up -d`
   (ein `restart` liest Volumes nicht neu ein).
2. Im Konfigurationsdialog unter Wissensquellen „Ordner verbinden“ wählen, einen Namen vergeben und den Ordner über
   *Ordner durchsuchen* auswählen.

Angenommen werden nur Pfade unterhalb von `/watched`, beim Anlegen wie beim Synchronisieren. Symlinks, die aus dem
Mount herausführen, werden abgelehnt. `WATCHED_ROOT` ändert die Wurzel, wenn das Mount-Ziel abweicht.

**Mehrere Freigaben:** Freigaben auf dem Host unter einem gemeinsamen Elternordner einhängen, `WATCHED_FOLDER` auf
den Elternordner setzen und je Freigabe eine eigene Quelle anlegen. Jede Quelle wird unabhängig indiziert.

```sh
# /etc/fstab, Beispiel mit CIFS
//nas.firma.local/Projektarchiv  /mnt/codena-watched/projekte  cifs  credentials=/etc/codena-nas.creds,ro,uid=1000  0  0
//nas.firma.local/Normen         /mnt/codena-watched/normen    cifs  credentials=/etc/codena-nas.creds,ro,uid=1000  0  0
```

**Neue Freigaben ohne Neustart (optional):** Das Overlay `docker-compose.watch-live.yml` bindet `WATCHED_FOLDER` mit
`rslave` ein, sodass später eingehängte Freigaben sofort sichtbar sind. Dafür muss der Host-Ordner auf einem
Shared- oder Slave-Mount liegen (Standard bei systemd), sonst verweigert Docker den Start. Abhilfe ist
`mount --make-rshared <pfad>` auf dem Host. Auf einem systemd-Host noch nicht geprüft.

### 18.3 Grenzen und Fehlersuche

- **Gescannte PDFs** ohne Textebene laufen über Tesseract-OCR (Deutsch und Englisch). Das ist deutlich langsamer,
  und die Qualität hängt von der Scanauflösung ab.
- **`.doc`:** Haupttext und Fußnoten werden gelesen, Textfelder, Kopf- und Fußzeilen und Kommentare nicht. Geprüft
  mit Dateien aus LibreOffice, noch nicht mit einem Bestand aus Word.
- **Kein Echtzeit-Abgleich:** Eine neue Datei ist spätestens zur nächsten vollen Stunde indiziert.
- **NAS nicht erreichbar:** Der Lauf endet mit Fehler im Sync-Log, der nächste Lauf setzt normal fort.
- **„Ordnerpfad nicht gefunden“:** `WATCHED_FOLDER` zeigt auf keinen existierenden Ordner, der Stack wurde nach der
  Änderung nicht mit `up -d` neu erzeugt, oder die Groß- und Kleinschreibung des Pfads stimmt nicht.
- **Datei fehlt in der Suche:** Sync-Log prüfen. Häufige Ursachen sind ein nicht unterstütztes Format, eine
  Ignorierregel, ein fehlendes Embedding-Modell oder eine gesperrte Datei.
- **Inhalt unverändert, Datei nicht neu indiziert:** gewollt, der Abgleich vergleicht Hashes. Für eine vollständige
  Neuindizierung die Quelle löschen und neu anlegen.

### 18.4 Git-Repository als Kopie

Kommt der Parser-Worker nicht an den Git-Server, aber ein Arbeitsplatzrechner, wird das Repository dort gesichert und
in den überwachten Ordner kopiert. Codena liest die Kopie wie einen Git-Server, mit Historie, Branches und
inkrementellen Syncs.

1. Auf dem Arbeitsplatzrechner eine der beiden Formen erzeugen:

   ```sh
   git clone --mirror https://git.intern/team/projekt.git projekt.git    # Verzeichnis, alle Branches
   git bundle create projekt.bundle --all                                # eine Datei, im vorhandenen Klon
   ```

   Ein gewöhnlicher Klon (mit `.git`) geht auch; seine weiteren Branches liest Codena aus `origin/*`.
2. Ergebnis auf den Server kopieren, etwa nach `$WATCHED_FOLDER/repos/` (Abschnitt 18.2; das Mount muss gesetzt
   sein, Lesen genügt).
3. Im Konfigurationsdialog unter Wissensquellen „Git“ → „Kopie auf dem Server“ wählen. *Ordner durchsuchen* markiert
   Klone, Mirrors und Bundles; ein Klick darauf prüft die Kopie und bietet ihre Branches an. Alternativ den Pfad
   (`/watched/repos/projekt.git`) eintragen und *Verifizieren* wählen.

**Aktualisieren:** Kopie ersetzen (neues Bundle, oder im Mirror `git remote update`), dann synchronisieren. Codena
holt nur die neuen Commits und indiziert nur geänderte Dateien. Pfad und Dateiname müssen gleich bleiben; ein Bundle
muss den indizierten Stand nicht enthalten.

Angenommen werden nur Pfade unterhalb von `/watched`; `file://`-Adressen auf andere Pfade lehnt Codena ab. Codena
klont die Kopie in seinen eigenen Spiegel unter `/repos`; danach darf sie bis zum nächsten Sync fehlen. Fehlt sie
beim Sync, meldet die Quelle „nicht gefunden“ mit dem Pfad, und der vorhandene Index bleibt erhalten. Die Kopie
gehört meist einem anderen Nutzer als dem Container. Die Images erlauben Git das Lesen unter `/watched/*`
(`safe.directory`); weicht `WATCHED_ROOT` ab, gilt das dort nicht.

## 19. Testlizenz mit Enddatum

Codena kann zeitlich begrenzt beim Kunden laufen und sperrt sich danach selbst. Das ersetzt den
Vertrag nicht (Testlizenz-Vereinbarung mit Verbot von Umgehung und Reverse Engineering), sorgt aber
dafür, dass Weiterarbeiten nach Ablauf eine bewusste Manipulation der Software erfordert.

**Grenze:** Backend und Parser liegen als Python-Quelltext im Image. Wer Root auf dem Host hat, kann
die Prüfung entfernen. Stufe 1+2 (dieser Abschnitt) verhindert versehentliche und beiläufige
Weiternutzung, inklusive Zurückstellen der Systemuhr. Gegen gezielte Manipulation hilft erst Stufe 3
(kompilierte Module, kundenindividuelle Images), die noch nicht umgesetzt ist.

### 19.1 Ablauf

| Zeitraum | Zustand | Verhalten |
|---|---|---|
| bis 14 Tage vor Ende | `valid` | normal |
| letzte 14 Tage | `expiring` | Hinweis unten in der Mitte, je Sitzung ausblendbar |
| nach dem letzten gültigen Tag, für `grace_days` (Standard 7) | `grace` | voller Funktionsumfang, roter Hinweis, nicht ausblendbar |
| danach | `expired` | Sperre |

Weitere Sperrgründe: `missing` (Testlizenz-Build ohne Lizenz), `invalid` (Signatur oder Format
falsch), `not_yet_valid`, `clock_rollback` (Systemuhr liegt mehr als 24 h vor einem bereits
erreichten Zeitpunkt).

**Gesperrt** heißt:
- Das Backend beantwortet alle Anfragen mit 403 und `code: license_locked`. Das gilt auch für MCP
  und die CI-Schnittstelle.
- Erreichbar bleiben Anmeldung (`/auth/*`), Lizenz (`/license*`), Branding, Healthchecks und
  `DELETE`, damit der Kunde seine Daten entfernen kann.
- Der Parser-Worker startet keine Importe, Syncs oder Verknüpfungen mehr. Ein schon wartender Sync
  endet mit einer lesbaren Meldung an der Quelle. Log-Pflege, Diagnosepaket und das Aufräumen
  gelöschter Git-Quellen (Abschnitt 20.2) laufen weiter.
- Das Frontend zeigt statt der Anwendung die Sperrseite. Admins spielen dort eine neue Lizenz ein.
- Daten werden nie gelöscht. Nach dem Einspielen einer gültigen Lizenz ist alles wieder da.

### 19.2 Testlizenz-Build

Ohne den Schalter laufen die Images wie bisher auch ohne Lizenz (Entwicklung,
Bestandsinstallationen). Eine eingespielte Lizenz gilt aber immer, auch in Images ohne den Schalter.

```bash
CODENA_LICENSE_REQUIRED=1 scripts/build-offline-bundle.sh trial-kunde-20261205
```

Der Schalter legt `/etc/codena/license-required` in Backend- und Parser-Image an, als Datei statt
als Umgebungsvariable, die sich per `.env` abschalten ließe. `BUILD_MANIFEST.txt` im Bundle nennt
`License required: 1`.

### 19.3 Lizenz ausstellen

Der private Signierschlüssel liegt außerhalb des Repositorys, Standard
`~/.config/codena/license-signing-key.pem` (Pfad über `CODENA_LICENSE_KEY` änderbar). Er muss
gesichert werden: Wer ihn hat, kann beliebige Lizenzen ausstellen. Geht er verloren, braucht es
einen neuen Schlüssel und neue Images.

```bash
python3 scripts/codena_license.py issue --customer "Kunde AG" --until 2027-01-31 --out kunde-ag.lic
```

```bash
python3 scripts/codena_license.py show kunde-ag.lic
```

Optionen von `issue`:
- `--from JJJJ-MM-TT`: Beginn, Standard heute.
- `--grace-days N`: Nachfrist, Standard 7.
- `--kind full`: Volllizenz, dann ist `--until` optional (unbefristet).

Der Kunde spielt die Datei im Konfigurationsdialog unter **Lizenz** ein, bei Sperre direkt auf der
Sperrseite. Verlängern heißt: neue Datei ausstellen und einspielen, ohne Neuinstallation.

Neuer Schlüssel: `python3 scripts/codena_license.py keygen --key-id codena-JJJJ-MM` und den
ausgegebenen öffentlichen Schlüssel in `TRUSTED_KEYS`
(`packages/codena-models/codena_models/licensing.py`) ergänzen. Alte Schlüssel bleiben dort,
solange mit ihnen signierte Lizenzen im Umlauf sind.

### 19.4 Format

Die Lizenzdatei ist JSON mit diesen Feldern:
- `format`: `codena-license/1`
- `key_id`
- `payload`: base64url
- `signature`: Ed25519 über die Payload-Bytes

Die Payload enthält `license_id`, `customer`, `kind` (`trial`/`full`), `issued_at`, `valid_from`,
`valid_until` (letzter gültiger Tag, UTC) und `grace_days`. Gespeichert wird sie in der Tabelle
`license_state` (eine Zeile).

### 19.5 Schutz gegen zurückgestellte Uhr

Die Prüfung rechnet mit dem spätesten bekannten Zeitpunkt aus diesen Quellen:
- Systemuhr
- Ausstellungszeit der Lizenz
- `license_state.clock_high_water`: die höchste je gesehene Uhrzeit, steigt nur
- letzte Anmeldung (`users.last_login_at`)
- letzter Sync (`knowledge_sources.last_synced_at`)

Liegt die Systemuhr mehr als 24 h davor, sperrt Codena (`clock_rollback`).

War die Uhr versehentlich vorgestellt und ist korrigiert:
- Eine **neu ausgestellte** Lizenz (späteres `issued_at` als die eingespielte) setzt
  `clock_high_water` zurück.
- Das erneute Einspielen der alten Lizenz setzt nichts zurück.
- Liegen Anmelde- oder Sync-Zeitpunkte in der Zukunft, müssen diese per SQL korrigiert werden
  (Support-Fall).

### 19.6 Code

- `packages/codena-models/codena_models/licensing.py`: Format, Signatur, Bewertung (ohne Datenbank)
- `packages/codena-models/codena_models/license_state.py`: Speichern, Zeitzeugen, Zwischenspeicher
- `backend/core/license_gate.py`: Middleware
- `backend/api/license.py`: Status, Details, Upload
- `parser/core/license_gate.py`: Task-Basisklasse des Workers
- `frontend/components/license/`, `frontend/components/settings/tabs/LicenseSettingsTab.tsx`
- `scripts/codena_license.py`: Signierwerkzeug

## 20. Betriebs- und Nutzergrenzen

Technische Schutzgrenzen und Produkt- oder Abrechnungsquoten werden hier getrennt. Codena ist single-tenant und
selbst gehostet; Docker, PostgreSQL, Valkey und der Speicherplatz bleiben zusätzliche Grenzen der Kundenumgebung.

### 20.1 Wirksame technische Grenzen

| Bereich | Grenze / Default | Quelle und Bedeutung |
|---|---:|---|
| Kontextnotiz einer Wissensquelle | 2.000 Zeichen | `backend/api/knowledge_sources.py::SOURCE_CONTEXT_NOTE_MAX_CHARS`; die Notiz wird bei jeder Chat-Anfrage in den Kontext übernommen. |
| Einzelner Git-Dateiread | 2 MiB, `GIT_MAX_FILE_MB` | `parser/git_utils.py::MAX_READ_BYTES`; größere Dateien werden als übersprungen ausgewiesen. Nach einer Erhöhung prüft der nächste Sync sie erneut. |
| Sync-Laufzeit | 24 h je Wissensquelle, 2 h je hochgeladenem Dokument | `SYNC_TIME_LIMIT_HOURS`, `DOCUMENT_TIME_LIMIT_HOURS` (`parser/worker.py`). Danach endet der Lauf mit Fehlerstatus; Verarbeitetes bleibt, der nächste Sync setzt fort. Blockiert der Prozess selbst, beendet Celery ihn 10 Minuten später. |
| Strukturparser je Datei | 900 s | `PARSE_FILE_TIMEOUT_SECONDS` (`parser/parse_pool.py`); die Datei landet im Text-Fallback (`partial`), der Parse-Pool wird neu gestartet. |
| Sync-Sperre und Abbruch-Erkennung | Lease 300 s, Herzschlag alle 60 s | `SYNC_LOCK_LEASE_SECONDS` (`parser/core/sync_lock.py`). Eine Quelle mit Status `syncing` ohne Sperre gilt als abgebrochen und wird beim Worker-Start und bei jedem Beat-Scan (15 min) als Fehler mit Hinweis beendet (`parser/tasks/recovery.py`). |
| Sync-Log | 1.000.000 Zeichen, geschrieben alle 2 s | `SYNC_LOG_MAX_CHARS`; ältere Zeilen werden gekürzt. |
| Confluence-Anhang | 20 MiB | `parser/connectors/confluence.py::ATTACHMENT_MAX_BYTES`. |
| Java-/Text-Chunk | 1.000 Zeichen | `parser/core/config.py::CHUNK_SIZE`; per Env anpassbar. Java-Struktur-Chunks werden zusätzlich symbolorientiert erzeugt. |
| Embedding-Nebenläufigkeit | 20, CPU-only 2 | `EMBED_CONCURRENCY` und `EMBED_CONCURRENCY_CPU_ONLY`; per Env anpassbar, um Ollama nicht zu überlasten. |
| Gemeinsame Inferenzkapazität | 4 Slots pro Endpoint (oder das Limit des aktiven LLM-Profils), davon mindestens 1 für Chat und 1 für Batch-Arbeit | `INFERENCE_MAX_CONCURRENCY`, `INFERENCE_CHAT_RESERVE`, `INFERENCE_BATCH_RESERVE`; Backend und Parser koordinieren Slots über Valkey/Redis mit demselben Modul (`codena_models/inference_admission.py`) und sehen damit dasselbe Profil-Limit. Der Parser bemisst seine Embedding-Parallelität an den freien Batch-Slots des Endpunkts. Die Batch-Queue wartet bis zu 900 s, Chat bis zu 30 s. Logs zeigen Queue-Eintritt, Wartezeit und belegte Slots; der Redis-Metrik-Hash enthält Requests, Drosselungen, Wartezeit und Slot-Auslastung. Slot-Auslastung ist ein Belegungsproxy des Endpunkts, keine GPU-Telemetrie. |
| LinkBuilder-Run-Recovery | Dispatch ohne gespeicherte Task-ID: 120 s; maximales `pending`: 30 min | Job Center und `/knowledge-links/runs` beenden verwaiste und doppelte aktive Runs automatisch. Festhängende Runs werden `failed` und sind wiederaufnehmbar; bei gleichem Projekt-/Quell-Scope wird ein aktiver Run wiederverwendet. |
| Embedding-Batch | 20 Chunks | `EMBED_BATCH_MAX_CHUNKS` im Git-Konnektor; große Läufe werden in kleinere Ollama-Anfragen geteilt. |
| Knowledge-Graph-Übersicht | 10.000 Nodes | `KNOWLEDGE_GRAPH_OVERVIEW_MAX_NODES`; per Env anpassbar. Requests dürfen die Grenze nur verkleinern. Die API meldet eine abgeschnittene Übersicht. |
| Dateikanten (Code) für die Graph-Übersicht | 100.000 | `KNOWLEDGE_GRAPH_OVERVIEW_MAX_CODE_EDGES`; zusätzlich höchstens 20 pro zugelassenem Knoten. Ab 1.000 Dateikanten liefert die Übersicht nur das Grundgerüst (je Datei die 3 gewichtigsten Kanten, je Beziehungsart mindestens 3), `edges_sampled` zeigt das an; jeder Knoten trägt seine echte Verbindungszahl `degree`. Dokumentations-/manuelle Kanten haben keinen eigenen harten Kantendeckel. Das Grundgerüst berechnet der Parser am Ende jedes Syncs je Projekt vor (`code_file_edges`, Task `rebuild_code_file_edges`); die Übersicht liest nur diese Tabelle. Neuberechnung: Syncope (325.000 Beziehungen) 2 s, synthetisch 10 Mio. Beziehungen 142 s im Hintergrund. Sie läuft bei jedem Sync für das ganze Projekt, auch wenn sich nur eine Datei geändert hat. |
| Gruppen-Knoten der Graph-Übersicht | 150 Dateien je Gruppe, 1 Mio. Dateikanten | Am Sync-Ende und nach Topic-Änderungen gruppiert Louvain die vernetzten Dateien eines Projekts (`codena_models/code_file_groups.py`); Gruppen über 150 Dateien werden unterteilt. Gemessen: Syncope 1,2 s; synthetisch 1 Mio. Dateikanten 26 s und 1 GB im Parser. Darüber (`LOUVAIN_MAX_FILE_EDGES`) gruppiert Louvain Verzeichnisse statt Dateien. |
| Call-Graph-Fokus | 500 Nodes | `backend/api/callgraph.py::MAX_NODES`; verhindert unbounded BFS und übergroße Browser-Graphen. |
| Agenten-Ablauftrace | 150 Nodes, maximal 5 Hops | `backend/services/call_flow.py`; begrenzt Tool-Kontext und Mermaid-Diagramme bei hoher Aufruffächerung. |
| Graph-Retrieval im Chat | 1.800 Tokens | `backend/services/graph_retrieval.py::DEFAULT_GRAPH_TOKEN_BUDGET`; bleibt innerhalb des bestehenden Chat-Kontextbudgets. |
| MCP-Tool-Ergebnis im Agenten | 8.000 Zeichen | `backend/agent.py::MAX_MCP_TOOL_RESULT_CHARS`; lange Tool-Ergebnisse werden begrenzt. |
| MCP-Auditwerte | String 500 / Fehler 1.000 Zeichen, 50 Collection-Elemente, Tiefe 6 | `backend/services/mcp_audit.py`; sensible Werte werden vor der Speicherung redigiert. |
| Audit-Abfrage | 1–500 Einträge, Default 100 | `backend/api/audit.py`; Aufbewahrung standardmäßig 90 Tage über `MCP_AUDIT_RETENTION_DAYS`. |
| Diagnose-Laufhistorie | 50 Einträge | `backend/api/diagnostics.py`; dies begrenzt die Anzeige, nicht automatisch die Größe aller Diagnoseartefakte. |
| Fehlgeschlagene Logins | 5 freie Versuche, danach Backoff bis maximal 1 Stunde | `backend/core/login_throttle.py`; Redis- und dauerhafte DB-Sperre ergänzen sich. |
| Anwendungssession | 14 Tage | `backend/core/auth_dependency.py::SESSION_MAX_AGE_SECONDS`. |
| OIDC-State | 10 Minuten | Konstante in `backend/core/oidc.py`, nicht konfigurierbar; schützt den Login-Callback gegen veraltete Zustände. |

Die O-258-Metriken liegen als Redis-Hashes `codena:inference:v1:{endpoint-hash}:metrics` vor. Der Hash enthält aktuelle belegte Slots und Auslastung sowie Request-, Drosselungs-, Timeout- und Wartezeit-Zähler je Klasse (`chat`/`batch`). Den Hash findet man über den im Anwendungslog ausgegebenen Endpoint-Hash:

```bash
docker compose exec -T redis redis-cli --scan --pattern 'codena:inference:v1:*:metrics'
docker compose exec -T redis redis-cli HGETALL 'codena:inference:v1:{ENDPOINT_HASH}:metrics'
docker compose logs --since=30m backend-api parser-worker | rg inference_admission
```

`utilization_percent` beschreibt die belegten Codena-Slots relativ zum konfigurierten Limit. Für GPU-/CPU-Auslastung des eigentlichen Modellservers gelten weiterhin dessen eigene Telemetriedaten.

O-258 ist lokal ohne Modellaufruf abgedeckt. Für die spätere Live-Abnahme werden
Codena-Logs und Redis-Zähler im selben Zeitfenster wie die Modellserver-/GPU-
Telemetrie aufgezeichnet. Bei lokalem NVIDIA-Ollama kann dafür `nvidia-smi dmon`
auf dem Modellhost mit dem Zeitraum der parallelen Chat- und Importanfragen
verwendet werden. Bei einem Remote-Endpunkt müssen dessen Betreiber-Metriken für
Queue, aktive Requests und GPU-Auslastung herangezogen werden. Vor dem Lauf wird
mit dem Betreiber ein First-Token-SLO festgelegt; ohne diesen Zielwert wird die
O-258-Live-Abnahme nicht als bestanden markiert.

Einige Grenzwerte sind bewusst konfigurierbar. Eine Erhöhung muss immer gegen
RAM/VRAM, Ollama-Durchsatz, PostgreSQL und Browserlast geprüft werden; sie ist
keine automatische Skalierung.

### 20.2 Keine Nutzer- oder Speicherquote

Aktuell gibt es keine harte, per Nutzer durchgesetzte Quote für:

- Anzahl der Benutzer, Projekte oder Wissensquellen insgesamt,
- Gesamtgröße eines Repositorys oder der Uploads,
- Anzahl indexierter Dateien, Chunks, Entities oder Kanten,
- Embedding-/LLM-Verbrauch pro Nutzer oder Team.

Die oben genannten Werte sind Endpunkt-, Kontext- oder Laufzeit-Schutzgrenzen,
keine Kundenquoten. Für ein produktives Deployment müssen daher insbesondere
Docker-Volumes, PostgreSQL, `/repos` und die Ollama-Modellablage überwacht und
mit der Kundengröße dimensioniert werden. T5.2 ergänzt die noch offene Messung
für Referenzkorpus, Durchsatz, Peak-RAM, Graphgröße und Resolverzeit.

**Platz gelöschter Git-Quellen.** Jede Git-Quelle hat einen Worktree unter `repos/wt/ks_<id>`; Quellen mit
derselben Repository-URL teilen sich einen Spiegel unter `repos/bare/<fingerprint>.git`. Wird eine Quelle oder ein
ganzes Projekt gelöscht, entfernt der Parser-Worker danach den Worktree und den Spiegel, sobald keine Quelle ihn mehr
nutzt (Task `cleanup_git_source`). Er wartet dafür auf einen laufenden Sync desselben Spiegels; synchronisiert die
gelöschte Quelle selbst noch, versucht er es bis zu vier Stunden lang erneut. Die Verzeichnisse wandern zuerst nach
`repos/trash` und werden von dort gelöscht, ein abgebrochener Lauf wird beim nächsten geleert. Nachts um 3:41 Uhr
entfernt `sweep_git_checkouts` alles, was keiner Quelle mehr gehört, auch Reste aus der Zeit vor dieser Bereinigung.
Wer den Platz sofort braucht, stößt den Durchlauf von Hand an:

```sh
docker compose exec parser-worker celery -A worker call sweep_git_checkouts
```

Die Konstante `MAX_KNOWLEDGE_SOURCES_PER_REPO = 2` existiert in
`backend/api/knowledge_sources.py`, die aktuell aufgerufene Funktion
`_check_knowledge_source_cap()` setzt diese Grenze jedoch noch nicht durch.
Sie darf deshalb bis zu einer separaten Implementierung nicht als zugesicherte
Nutzergrenze kommuniziert werden.

### 20.3 Verantwortlichkeit im Betrieb

Vor produktiver Nutzung:

1. Speicher- und Backup-Überwachung für `data/postgres`, `repos` und
   `data/ollama` einrichten.
2. `OLLAMA_NUM_CTX`, Embedding-Nebenläufigkeit und Graph-Deckel nur nach einem
   Messlauf auf dem Zielhost ändern.
3. Bei kundenspezifischen Quoten einen vorgeschalteten Reverse Proxy,
   Container-/Volume-Limits oder eine separate Produktanforderung verwenden;
   solche Quoten sind derzeit nicht Bestandteil der Anwendung.

## 21. Teams-Bot (optional)

Fragen an Codena direkt im persönlichen Teams-Chat stellen (O-049, Entscheidung E-24). Die Antwort trägt ihre Quellen
als `datei:zeile`, einen Link „In Codena öffnen“ und 👍/👎 für die Bewertung. Jede Teams-Unterhaltung ist eine
Chatsitzung in Codena mit den Rechten des zugeordneten Nutzers.

**Vorher mit dem Kunden klären:** Antworttexte liegen nach dem Senden bei Microsoft (Teams-Verlauf). Codeblöcke
schickt der Bot nur mit `CODENA_TEAMS_ALLOW_CODE=true`; ohne diese Freigabe ersetzt er sie durch einen Hinweis.
Installationen ohne Internetzugang können den Teams-Bot nicht nutzen.

### 21.1 Einrichtung

1. **App-Registrierung in Entra ID** (Single-Tenant) mit einem Client-Secret anlegen. Die Anwendungs-ID, das Secret
   und die Tenant-ID werden gebraucht.
2. **Bot registrieren**: als Azure-Bot-Ressource (Typ Single Tenant, vorhandene App-Registrierung) oder ohne
   Azure-Abonnement im Teams Developer Portal unter „Bot management“. Messaging-Endpunkt:
   `https://<öffentlicher Name>/bot/teams/messages` (Pfad hinter dem Reverse Proxy so, dass er beim Backend als
   `/bot/teams/messages` ankommt). Kanal „Microsoft Teams“ einschalten.
3. **Teams-App** im Developer Portal anlegen, den Bot mit Bereich „Persönlich“ eintragen und das App-Paket im
   Teams Admin Center für die gewünschten Nutzer freigeben.
4. **`.env` ergänzen** und das Backend neu starten:

| Variable | Bedeutung |
|---|---|
| `CODENA_TEAMS_BOT_ENABLED` | `true` schaltet den Endpunkt ein; leer: Antwort 404. |
| `CODENA_TEAMS_APP_ID` | Anwendungs-ID der App-Registrierung; Zielgruppe der eingehenden Tokens. |
| `CODENA_TEAMS_APP_PASSWORD` | Client-Secret für Antworten an den Bot Connector. |
| `CODENA_TEAMS_TENANT_ID` | Tenant, aus dem Aktivitäten angenommen werden; zugleich Aussteller der Antworttokens. |
| `CODENA_TEAMS_ALLOW_CODE` | `true` erlaubt Codeblöcke in Teams-Antworten (E-24). Default aus. |
| `FRONTEND_URL` | Ziel von „In Codena öffnen“; die HTTPS-Adresse, unter der Nutzer Codena im Intranet erreichen. |

### 21.2 Netzwerk

- **Eingehend:** HTTPS von Microsoft auf den Messaging-Endpunkt. Im Reverse Proxy nur diesen Pfad nach außen
  freigeben; jede Anfrage muss ein gültiges Token des Bot Connectors tragen, sonst 401.
- **Ausgehend** (auch über `HTTPS_PROXY`): `login.microsoftonline.com` (Antworttoken, Tenant-Schlüssel),
  `login.botframework.com` (Schlüssel der eingehenden Tokens) und die Antwortadresse aus der Aktivität, für die
  öffentliche Cloud `smba.trafficmanager.net`.

### 21.3 Nutzer und Bedienung

- Zugeordnet wird über die E-Mail-Adresse: Der Bot fragt die Adresse des Absenders beim Bot Connector ab und nimmt
  nur einen **eindeutigen aktiven** Codena-Nutzer mit genau dieser Adresse. Mit SSO über Entra ID passt das
  automatisch; lokale Konten brauchen die Teams-Adresse als E-Mail. Ohne Treffer antwortet der Bot ohne Inhalt.
- Befehle im Chat: `hilfe`, `neu` (neues Gespräch), `projekt` (gewähltes und verfügbare Projekte),
  `projekt <Name>` (Fragen auf ein Projekt beschränken), `projekt alle`. Ohne Projekt sucht Codena wie der Web-Chat
  über alle sichtbaren Projekte.
- Der Bot antwortet sofort mit „Codena sucht …“ und ersetzt diese Nachricht durch die Antwort. Je Unterhaltung läuft
  eine Frage zur Zeit; er nutzt die Chat-Plätze der Inferenz (Abschnitt 20).
- In Kanälen und Gruppenchats antwortet der Bot nur mit einem Hinweis (O-406).

### 21.4 Prüfen

- `curl -sk -o /dev/null -w '%{http_code}' -X POST https://<öffentlicher Name>/bot/teams/messages` liefert `401`
  (eingeschaltet, ohne Token) oder `404` (ausgeschaltet).
- In Teams die App öffnen, `hilfe` senden, dann eine Frage. Im Backend-Log stehen abgewiesene Aktivitäten als
  `Teams-Aktivität abgewiesen` mit Grund, Zustellfehler als `Bot Connector … lieferte <Status>`.

## 22. Auswertung der Antworten (optional)

Kennzahlen zur Nutzung und eine Arbeitsliste der Fragen, die Codena nicht belegt beantworten konnte (E-30). Die
Auswertung ist nach der Installation **aus**; erfasst wird erst, wenn ein Admin sie einschaltet.

**Vorher mit dem Kunden klären:** Auch zusammengefasste Nutzungsdaten unterliegen in vielen Häusern der Mitbestimmung
(§87 Abs. 1 Nr. 6 BetrVG) und einer Datenschutz-Folgenabschätzung. Einschalten erst nach Zustimmung von Betriebsrat
bzw. Datenschutz.

### 22.1 Einschalten und Rechte

- Konfigurationsdialog, Tab „Evaluation“, Bereich „Auswertung“: einschalten, Frist (7–730 Tage, Standard 90),
  Mindestgruppe (ab 5) und Minuten je selbst gelöster Frage (Grundlage der Zeitschätzung) setzen. Dort lassen sich auch
  alle Signale löschen.
- Tab „Nutzer“: Recht „Auswertung“ über das Diagrammsymbol in der Zeile eines Nicht-Admins vergeben (Wissenspflege, Doku, Support). Sie sehen nur Projekte,
  in denen sie selbst Mitglied sind.
- Die Ansicht „Auswertung“ erscheint in der Ansichtswahl des Arbeitsbereichs für Admins und Nutzer mit diesem Recht.

### 22.2 Was erfasst wird

| Erfasst | Nicht erfasst |
|---|---|
| Kanal (Web, Teams), Projekt, Topic, Chat-Modus | Nutzer, Name, E-Mail, Team |
| Absicht der Frage (Stichwortregeln) | Antworttext, Anhänge |
| Zahl der Belege, verworfene Zitate, benannte Lücken | Freitext einer Bewertung |
| 👍/👎 und Grund, Wiederholungen | Uhrzeit genauer als die Woche in der Anzeige |
| Fragetext verschlüsselt und ein Pseudonym zum Zählen, beides nur bis Fristende | |

Nach Fristablauf leert der Parser-Worker Fragetext, Embedding und Pseudonym; übrig bleiben anonyme Zahlen. Gruppen mit
weniger verschiedenen Fragenden als der Mindestgruppe zeigt Codena nicht. Löscht ein Nutzer ein Gespräch, gehen dessen
Signale mit.

Erledigt wird eine Lücke nur über „Nachprüfen“: Bis zu drei Beispielfragen werden eingefroren und im Chat erneut gestellt
(„Im Chat fragen“ öffnet einen neuen Evidenz-Chat im Projekt der Lücke). Diese Prüfantworten zählen nicht in den
Kennzahlen. Sind alle belegt beantwortet, ist die Lücke erledigt; eine unbelegte oder negativ bewertete Antwort setzt sie
auf „In Arbeit“ zurück.

Themen bündeln alle Fragen eines Projekts nach Ähnlichkeit. Sobald ein Thema die Mindestgruppe erreicht, benennt das
konfigurierte Chatmodell es stündlich über die Batch-Slots. Es bekommt dafür nur bis zu zwölf Beispielfragen und die
Topic-Namen des Projekts. Ohne erreichbares Chatmodell bleiben Themen unbenannt, alles andere läuft weiter.

### 22.3 Textbaustein für Betriebsvereinbarung und Datenschutz

> Codena erfasst nach Freischaltung je Antwort ein Signal ohne Nutzerbezug (Kanal, Projekt, Thema, Belegzahl,
> Bewertung). Zum Zählen verschiedener Fragender dient ein Pseudonym, das ohne den Hauptschlüssel der Installation
> nicht auf Personen zurückgeführt werden kann. Fragetexte werden verschlüsselt gespeichert und nach [Frist] Tagen
> zusammen mit dem Pseudonym gelöscht. Auswertungen zeigen nur Gruppen ab [Mindestgruppe] verschiedenen Fragenden;
> eine Auswertung je Person, Ranglisten oder eine Leistungs- und Verhaltenskontrolle finden nicht statt. Zugriff haben
> Administratoren und namentlich berechtigte Personen, beschränkt auf ihre Projekte. Die Daten verlassen die
> Installation nicht.

## Anhang: Geprüfte Läufe

| Datum | Lauf | Ergebnis |
|---|---|---|
| 16.07.2026 | Frischer Host, Weg A (Ubuntu 24.04, 4 vCPU, 7,7 GiB, ohne GPU) | Docker fehlte auf dem nackten Host (Installer installiert keine Pakete); paralleler Build scheiterte unter Docker 29, seitdem seriell. Danach alle Dienste gesund, Leerlauf ~0,7 GiB |
| 16.11.2026 | Weg C, Übertragung per SSH (Ubuntu 24.04.5, 4 vCPU, 7,7 GiB) | alle Container gesund, ~1,1 GiB RAM, ~13 GB Platte. GHCR-Variante noch nicht durchgehend geprüft |
| 02.12.2026 | SSO gegen Keycloak 26.8.2 auf dem Testserver | Discovery, Code-Austausch, Signatur, `iss`/`aud`/`nonce`, Erstanlage und Wiedererkennung über `sub` in Ordnung. Uhrabweichung von 1 s ließ alle Tokens scheitern, seitdem 60 s Toleranz. Rollen und Gruppen fehlten ohne Mapper im ID-Token, seitdem Mapper im Realm und Warnung im Backend. Entzug der Rolle stuft beim nächsten Login zurück. Manipulierter `state`, fehlendes Cookie, IdP-Fehler und deaktiviertes Konto führen lesbar zur Anmeldeseite zurück |
