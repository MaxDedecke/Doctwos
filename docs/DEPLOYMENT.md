# Deployment

Zentrale Anleitung für Installation, Konfiguration und Betrieb von Codena beim Kunden. Codena ist single-tenant und
selbst gehostet: eine Instanz je Kunde, auf dessen Infrastruktur. Wer zum ersten Mal installiert, liest die
Abschnitte 1 bis 4 der Reihe nach und hakt am Ende die Abschlussprüfung (Abschnitt 11) ab. Alles danach ist Referenz.

Ergänzende Dokumente: Modellserver im Detail `docs/REMOTE_INFERENCE.md`, SSO für Administratoren
`docs/SSO_ADMIN_ANLEITUNG.md`, Testlizenz `docs/LIZENZ.md`, CI-Anbindung `docs/CI_INTEGRATION.md`,
Größengrenzen `docs/OPERATIONS_LIMITS.md`, Lizenzen und Provenienz `docs/OSS-CLEARING.md`.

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
(`docs/LIZENZ.md`).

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

`<version>` ist ohne Angabe der kurze Commit. Ergebnis ist `dist/codena-offline-bundle-<version>/` mit:

- `images.tar.gz`: die eigenen Images und die per Digest gepinnten Basisimages (pgvector, Valkey, ohne
  `--remote-inference` auch Ollama); die Basisimages tragen versionierte lokale Namen, das Imagemanifest hält die
  Upstream-Referenzen fest;
- `ollama-models.tar.gz` und `MODEL_MANIFEST.txt`: frisch gezogenes `bge-m3` und das konfigurierte `LLM_MODEL`
  mit Digests und Größen;
- Compose-Dateien (offline, GPU, Remote-Inferenz), `.env.example` mit der passenden `CODENA_VERSION`,
  `install-offline.sh`, Prüfskripte (`test-remote-inference.sh`, `check_remote_inference.py`,
  `check_confluence.py`), `generate_diagnostics.py`, dieses Dokument, `REMOTE_INFERENCE.md`, `OSS-CLEARING.md`,
  CI-Runner mit Beispielen, `THIRD-PARTY-NOTICES.txt`, `BUILD_MANIFEST.txt` und `SHA256SUMS` über alle Dateien.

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

Nur die drei eigenen Images werden übertragen; PostgreSQL, Valkey und optional Ollama zieht der Host mit den in
`docker-compose.yml` gepinnten Digests von Docker Hub. Geprüft am 16.11.2026 (Ubuntu 24.04.5, 4 vCPU, 7,7 GiB,
ohne GPU): alle Container gesund, im Leerlauf etwa 1,1 GiB RAM und 13 GB Platte. Die Installer werden auf diesem
Weg nicht benutzt; ihre Schritte stehen unten.

**Bauen** (Build-Maschine, alle Befehle in derselben Shell, sonst entsteht ein `latest` ohne Commit):

```sh
export CODENA_VERSION=pilot-20261116 GIT_SHA=$(git rev-parse HEAD) BUILD_TIME=$(date -u +%FT%TZ)
docker compose build backend-api && docker compose build parser-worker && docker compose build frontend
```

**Übertragen, direkt per SSH:**

```sh
ssh <nutzer>@<server> 'mkdir -p ~/codena'
docker save codena-backend-api:$CODENA_VERSION codena-parser-worker:$CODENA_VERSION codena-frontend:$CODENA_VERSION \
  | gzip | ssh <nutzer>@<server> 'gunzip | docker load'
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
| `OIDC_DEFAULT_TEAM` / `OIDC_TEAM_MAPPING` / `OIDC_ADMIN_ROLES` / `OIDC_ROLES_CLAIM` / `OIDC_GROUPS_CLAIM` | Teams und Adminrolle aus dem IdP (`docs/SSO_ADMIN_ANLEITUNG.md`). Eine Redirect-URI-Variable gibt es nicht: sie ist immer `<API_URL>/auth/oidc/callback` |
| `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | Chat-Endpunkt, aus dem beim ersten Start ein KI-Profil entsteht. `LLM_MODEL=disabled` heißt: kein Chatmodell |
| `EMBEDDING_PROVIDER` / `EMBEDDING_BASE_URL` / `OLLAMA_EMBED_MODEL` / `EMBEDDING_API_KEY` / `EMBEDDING_DIMENSION` / `EMBEDDING_AUTO_PULL` | Embedding-Endpunkt (Vorgabe `bge-m3`, 1024 Dimensionen). Ohne Internet `EMBEDDING_AUTO_PULL=false` und das Modell vorab einspielen |
| `OLLAMA_BASE_URL` / `OLLAMA_API_KEY` / `LEGACY_OLLAMA_SERVICE` | Mitgeliefertes oder entferntes Ollama |
| `OLLAMA_NUM_CTX` | Kontextlänge für neue Profile (Vorgabe 8192); bemisst Belegpaket und Anhänge. Später je Profil änderbar |
| `OLLAMA_CONTEXT_LENGTH` / `OLLAMA_NUM_PARALLEL` / `OLLAMA_FLASH_ATTENTION` / `OLLAMA_KV_CACHE_TYPE` | Serverseite des mitgelieferten Ollama (Abschnitt 6.4) |
| `INFERENCE_MAX_CONCURRENCY` / `INFERENCE_CHAT_RESERVE` / `INFERENCE_BATCH_RESERVE` | Gemeinsame Inferenzplätze je Endpunkt über Valkey (Vorgabe 4, davon je 1 für Chat und Import reserviert). Backend und Worker brauchen dieselben Werte. `INFERENCE_CHAT_WAIT_SECONDS` (30) und `INFERENCE_BATCH_WAIT_SECONDS` (900) begrenzen das Warten |
| `ALLOW_CLOUD_LLM` | Gibt Cloud-Profile (OpenAI, Anthropic, Gemini) frei; nur auf ausdrücklichen Kundenwunsch |
| `CUSTOM_CA_FILE` | PEM-Bundle der internen CA (Abschnitt 8) |
| `HF_TOKEN` | Für zugangsbeschränkte Hugging-Face-Modelle bei lokalen Deployments |
| `WATCHED_FOLDER` | Absoluter Host-Pfad für überwachte Ordner (`docs/FOLDER_WATCH.md`) |
| `FOLDER_MAX_FILE_MB` / `UPLOAD_MAX_MB` | Größengrenzen für Ordner/WebDAV (200) und Uploads (100) |
| `MCP_AUDIT_RETENTION_DAYS` / `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` | MCP-Protokoll (Vorgabe 90 Tage) und Freigaben für `/mcp` (Abschnitt 9) |
| `LOG_LEVEL` / `LOG_FILE_MAX_MB` / `LOG_FILE_KEEP` | Protokolldetail und Dateiprotokolle unter `data/logs/` (Abschnitt 13) |
| `CODENA_LICENSE_REQUIRED` | Build-Schalter für Testinstallationen mit Lizenzpflicht (`docs/LIZENZ.md`) |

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

Weitere Einzelheiten zu Protokollen, Kontextgrenze und Streaming: `docs/REMOTE_INFERENCE.md`.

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

## 7. Anmeldung und SSO

**Passwort-Login** ist immer verfügbar. Beim ersten Start legt Codena genau einen Administrator an (Abschnitt 5,
`BOOTSTRAP_SUPERUSER*`); das erzeugte Passwort wird beim ersten Login geändert. Admin heißt `role == "superuser"`:
sieht alle Teams und Projekte und pflegt Nutzer und Teams.

**SSO** (OIDC) ist der zweite Anmeldeweg und erst aktiv, wenn `OIDC_ISSUER`, `OIDC_CLIENT_ID` und
`OIDC_CLIENT_SECRET` gesetzt sind; der Issuer muss `/.well-known/openid-configuration` liefern. Beim IdP genau
`<API_URL>/auth/oidc/callback` als Redirect-URI registrieren. SSO-Nutzer kommen als `user` an; Administratorrechte
und Teams vergibt entweder ein Admin unter Einstellungen > Nutzer oder der IdP über `OIDC_ADMIN_ROLES`,
`OIDC_TEAM_MAPPING` und `OIDC_DEFAULT_TEAM`. Codena liest nur das **ID-Token**: Bei Keycloak müssen Rollen und Gruppen
per Client-Mapper hinein (`docs/SSO_ADMIN_ANLEITUNG.md`, Abschnitt 4). Abmelden in Codena beendet nicht die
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

## 10. Quellen im Pilot anlegen

Alle Quellen werden im Konfigurationsdialog unter Wissensquellen angelegt; die Bedienung beschreibt das
Benutzerhandbuch. Für die Einrichtung beim Kunden wichtig:

- **GitLab (auch selbst gehostet):** Server-URL einschließlich Kontextpfad, Token mit Leserechten; ohne
  Benutzernamen wird `oauth2` verwendet. Untergruppen und paginierte Listen werden unterstützt. Maven-Plugins führt
  der Import nie aus.
- **GitLab Issues:** Server-URL, Read-API-Token und ausdrückliche Projekt-IDs oder Pfade (keine instanzweite
  Auswahl). Jeder Lauf liest offene und geschlossene Issues mit allen menschlichen Kommentaren neu; vertrauliche
  Issues und interne Kommentare werden ausgeschlossen, gelöschte nach einem vollständig erfolgreichen Lauf entfernt.
  Sichtbar sind die Inhalte für berechtigte Mitglieder des Codena-Projekts, die GitLab-Rechte werden nicht je Nutzer
  gespiegelt.
- **Confluence Server/Data Center:** Instanz-URL mit Kontextpfad, Spaces, Servicezugang (PAT ohne Benutzername oder
  Basic Auth). Lesebeschränkte Seiten bleiben ausgeschlossen. Vorab aus dem Paket prüfen:

  ```sh
  docker compose run --rm --no-deps --entrypoint python \
    -v "$PWD:/pilot:ro" backend-api /pilot/check_confluence.py \
    --url https://confluence.intern/confluence --token '<PAT>' --space DOCS --ca /certs/custom-ca.pem
  ```

- **CI-Ergebnisse (Maven):** `docs/CI_INTEGRATION.md`; der CI-Runner liegt im Offline-Paket.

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
| Admin-Rolle oder Teams aus dem IdP wirken nicht | Rollen/Gruppen stehen nicht im ID-Token; Mapper anlegen (`docs/SSO_ADMIN_ANLEITUNG.md`). Das Backend warnt im Log |
| `.env` geändert, nichts passiert | `restart` liest `.env` nicht; `docker compose up -d` |
| Build bricht mit `image "codena-parser-worker:<tag>" already exists` ab | Parallelbuild unter Docker 29; die drei Images nacheinander bauen, dann `docker compose up -d --no-build` |
| `read …: is a directory` bei jedem Compose-Aufruf | `COMPOSE_FILE` ist leer |
| Chat meldet, dass kein Modell konfiguriert ist | `LLM_MODEL=disabled` und kein KI-Profil; Profil unter Einstellungen > KI anlegen. `bge-m3` ist kein Chatmodell |
| Chat-Agent nutzt keine Werkzeuge | Modellserver liefert keine Tool-Aufrufe (Abschnitt 6.1); mit `./test-remote-inference.sh` prüfen |
| `localhost` als Modelladresse erreicht nichts | Im Container ist `localhost` der Container selbst; `host.docker.internal` oder gemeinsames Netz (Abschnitt 6.1) |
| Ollama plötzlich sehr langsam | Nach Treiberupdate auf CPU ausgewichen; Container neu anlegen (Abschnitt 6.3) |
| `/health` meldet 404 beim Modellendpunkt | Protokoll oder Basis-URL im aktiven Profil passt nicht zum Server |
| Zertifikatsfehler bei Confluence, Jira, GitLab | Interne CA fehlt; `CUSTOM_CA_FILE` setzen (Abschnitt 8) |
| Stack nach Lizenzablauf gesperrt | Neue Lizenzdatei auf der Sperrseite oder im Konfigurationsdialog einspielen (`docs/LIZENZ.md`) |

## 15. Release-Hinweise

Der Java-Parser wird zur Entwicklungszeit aus der gepinnten ANTLR-Grammatik erzeugt; auf dem Zielhost ist keine
Generierung nötig (`parser/java/grammar/README.md`, `docs/OSS-CLEARING.md`). Laufzeit-Images enthalten weder Tests
noch Entwicklungsabhängigkeiten; der Testdienst startet nur ausdrücklich:

```sh
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile test \
  run --rm parser-test python -m pytest tests/test_t51_integration.py -q
```

Nach jeder Grammatikänderung vor der Auslieferung die Golden-Tests (COBOL und Java) laufen lassen.

## Anhang: Geprüfte Läufe

| Datum | Lauf | Ergebnis |
|---|---|---|
| 16.07.2026 | Frischer Host, Weg A (Ubuntu 24.04, 4 vCPU, 7,7 GiB, ohne GPU) | Docker fehlte auf dem nackten Host (Installer installiert keine Pakete); paralleler Build scheiterte unter Docker 29, seitdem seriell. Danach alle Dienste gesund, Leerlauf ~0,7 GiB |
| 16.11.2026 | Weg C, Übertragung per SSH (Ubuntu 24.04.5, 4 vCPU, 7,7 GiB) | alle Container gesund, ~1,1 GiB RAM, ~13 GB Platte. GHCR-Variante noch nicht durchgehend geprüft |
| 02.12.2026 | SSO gegen Keycloak 26.8.2 auf dem Testserver | Discovery, Code-Austausch, Signatur, `iss`/`aud`/`nonce`, Erstanlage und Wiedererkennung über `sub` in Ordnung. Uhrabweichung von 1 s ließ alle Tokens scheitern, seitdem 60 s Toleranz. Rollen und Gruppen fehlten ohne Mapper im ID-Token, seitdem Mapper im Realm und Warnung im Backend. Entzug der Rolle stuft beim nächsten Login zurück. Manipulierter `state`, fehlendes Cookie, IdP-Fehler und deaktiviertes Konto führen lesbar zur Anmeldeseite zurück |
