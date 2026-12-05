# Deployment

Codena is single-tenant, self-hosted: one instance per customer, on their own infrastructure. There are two install paths depending on whether the customer's machine has internet/registry access (Path A, Path B), plus a lean image-only path for hosts that can pull public base images themselves (Path C).

## Verified fresh-host run (develop, 2026-07-16)

This section records the actual out-of-the-box run so the same traps are not rediscovered during delivery.

| Item | Result |
|---|---|
| Source | `develop` at `d1c8f0c` before the fixes documented here |
| Host | Ubuntu 24.04.4 LTS, 4 vCPU, 7.7 GiB RAM, no swap, no GPU |
| Initial OOTB score | **4/10**: clone and secret bootstrap worked, but the one-command install and demo seed both stopped on current-code regressions |
| Score after these fixes | **8/10**, assuming Docker/Compose and an IdP already exist; TLS/real IdP setup and optional demo seeding remain operator tasks |
| Final state | All 7 Compose services healthy with zero restarts; `/health` reported DB/Valkey/Ollama `ok`; full test-Keycloak login succeeded; 3 demo projects, 24/24 `bge-m3` embeddings, 31 IFC entities and 31 entity-document links |

Observed lessons:

- A plain Ubuntu host did not have Docker or Compose. `install.sh` validates these prerequisites but intentionally does not install system packages.
- `.env` creation and generation of `MASTER_ENCRYPTION_KEY`/`SESSION_SECRET_KEY` worked unattended.
- Docker 29 failed the original parallel `docker compose build`: `parser-worker` and `parser-beat` share `codena-parser-worker:<tag>`, so their simultaneous exports raced with `image ... already exists`. The installer and offline builder now build the three distinct images serially (`backend-api`, `parser-worker`, `frontend`).
- Ubuntu's Compose package printed `Docker Compose is configured to build using Bake, but buildx isn't installed`. This warning was harmless; all serial builds completed without Buildx.
- The old demo instructions had drifted behind the schema (`Repository` was migrated to `KnowledgeSource(type="Git")`), referenced a removed `IFC_FILE` constant, and omitted the Lindenhof fixture file. The scripts and fixture are now aligned with the current schema; keep the verification query in the demo section below.
- On this 8GB CPU-only host, Mistral NeMo 12B is not a viable default. The pilot now uses `LLM_MODEL=disabled`: only `bge-m3` is installed, so ingestion/search embeddings work while local chat and LLM-based compliance intentionally return a configuration error. Do not enable a local LLM here.
- The frontend polls `/chat/typing-statement` for a decorative start-screen question even when nobody chats. In embedding-only mode the endpoint now returns its static fallback immediately, avoiding hidden background LLM attempts and recurring log warnings.
- Measured idle memory for the 7-service Compose stack was about **671 MiB** after seeding, with `bge-m3` installed but unloaded. The disposable Keycloak used another ~529 MiB and is not part of the Codena Compose stack.

## Verified SSO run against a real IdP (develop, 2026-12-02)

The OIDC code from 2026-09 had only been tested against mocked IdP responses (the July run above predates it). This run used Keycloak **26.8.2** (`start-dev`, own realm with random secrets) on the test server `82.165.216.180:8080` and the local Compose stack (`API_URL=http://localhost:8000`) as relying party; four test users covered plain login, `OIDC_ADMIN_ROLES`, `OIDC_TEAM_MAPPING` via groups and `OIDC_DEFAULT_TEAM`.

| Check | Result |
|---|---|
| Discovery, redirect, code exchange, RS256 signature, `iss`/`aud`/`nonce` | ok |
| First login creates the user; repeat login links via `sub`, no duplicates | ok |
| IdP clock ~1 s ahead of Codena | **failed** — every token rejected as "issued in the future"; fixed with 60 s leeway (`core/oidc.py`) |
| Admin role and team mapping with stock Keycloak | **silently ineffective** — roles only in the access token, groups in no token; fixed in Keycloak with two client mappers (now in the shipped realm and the SSO guide), plus a backend warning when the ID token carries neither claim |
| After the mappers: `codena-admin` → superuser, `developers`/`operations` → teams | ok |
| Role revoked in the IdP → next login demotes to `user`; role restored → superuser again | ok |
| Tampered `state`, missing state cookie, IdP error (`access_denied`), deactivated Codena account | each redirects to the login page with a readable `oidc_error` |
| Codena logout | clears only the Codena session; the Keycloak session stays (RP-initiated logout is O-161, open) |

## Prerequisites (both paths)

- Docker Engine + the Compose plugin (`docker compose version` should work).
- An OIDC-compliant identity provider reachable from the backend (Keycloak, Entra ID, Okta, Authentik, ...). You'll need its issuer URL and a registered client ID/secret before first login.
- Enough disk for `bge-m3` (~1.2GB), the Docker images/build cache, and indexed repositories/documents. Add the size of an optional local LLM only on a suitably sized delivery host.

On Ubuntu 24.04, the verified package path was:

```sh
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2
docker --version
docker compose version
```

Also verify that the Docker daemon is active and the installing user may access its socket (`docker info`).

## Hardware sizing

The current pilot baseline is **embedding-only** (`LLM_MODEL=disabled`). It fits the verified 4-vCPU/8GB CPU-only host and keeps ingestion, vector search and the knowledge graph usable, but it deliberately has no local chat generation or LLM-based compliance verdicts.

For a delivery that enables the validated Mistral NeMo 12B model, **16GB RAM / 8 vCPU is the minimum recommendation and a GPU is strongly preferred**. Its Q4 weights alone are ~7.5GB; CPU-only inference on the current small host would leave no safe headroom for concurrent users, parsing, Postgres vector indexing or the OS. Do not infer delivery sizing from the embedding-only idle figure above.

If the customer's hardware has an NVIDIA GPU, wiring it up (see "GPU passthrough (Ollama)" below) improves both load time and tokens/sec substantially — worth asking about during scoping, since it changes the sizing math and the "is this fast enough" first impression. This is **not** automatic: Docker never hands a container a GPU unless a compose file explicitly requests one, so an unmodified `docker-compose.yml`/`docker-compose.offline.yml` runs Ollama CPU-only even on a GPU box.

### Internal certificate authority (Confluence, Jira, WebDAV)

On-premise servers usually use a certificate from the customer's own CA. Put the CA bundle (PEM) on the host and set
`CUSTOM_CA_FILE=/path/to/ca.pem` in `.env`; it is mounted into the backend and parser containers and used for
connection tests and syncs of all HTTP-based knowledge sources. A single source can instead carry `ca_bundle`
(path inside the container) or, for tests only, `verify_ssl: false` (checkbox "Disable certificate verification" in the
source dialog). The setting `FOLDER_MAX_FILE_MB` (default 200) limits files indexed from watched folders and WebDAV,
`UPLOAD_MAX_MB` (default 100) direct uploads.

### Local LLM deployments (Ollama, vLLM, llama.cpp)

The default stack contains **no LLM container and no deployer**. Codena runs without both: models are then
reached through *Remote on-premise* or cloud profiles, or through the legacy `local-ollama` profile below.

To let administrators start local model containers from the UI, switch the deployer on explicitly:

```bash
# .env
COMPOSE_PROFILES=deployer
DEPLOYER_ENABLED=true
docker compose up -d
```

Without `DEPLOYER_ENABLED=true` the backend never contacts the deployer, and the UI shows neither the deployer
status nor local deployments, so a stack without the deployer reports no deployer error.

> **Security:** the deployer mounts `/var/run/docker.sock`. Access to the Docker socket is root on the host: whoever
> controls the deployer — or the backend, which holds `DEPLOYER_TOKEN` — can start a privileged container that mounts
> the host file system. The token limits *who* may call the deployer, not what a compromised caller can do. Enable the
> profile only on hosts where that is acceptable (typically a dedicated Codena host), and switch it off again when no
> local deployments are needed (`COMPOSE_PROFILES=` and `docker compose stop deployer && docker compose rm -f deployer`).
> A socket proxy that only permits the deployer's fixed engine images is planned after OSS review.

With the profile active, an administrator creates a model in **Settings > AI**: *Add profile > Local deployment*
(LLM) and the same for the embedding profile. Codena then asks the `deployer` service to start an Ollama, vLLM or
llama.cpp container on this host, creates the matching profile and activates it when it is the first one. Without
the profile, the dialog states that local deployments are not enabled. Models are downloaded on first start into the shared volume
`codena_llm_models` (vLLM and llama.cpp from Hugging Face; set `HF_TOKEN` in `.env` for gated models).
The profile row shows the container status (starting, downloading, ready, stopped) and offers start/stop and the
container log. Deleting the profile removes the container.

- `DEPLOYER_TOKEN` in `.env` is the shared secret between backend and deployer (generated by `install.sh`; without
  it local deployments are unavailable but remote and cloud profiles keep working).
- GPU: the deployer reports whether the Docker NVIDIA runtime exists. vLLM requires it; llama.cpp uses the CUDA image
  when "Use NVIDIA GPU" is selected. The Container Toolkit prerequisite below applies to these containers as well.
- Images default to `ollama/ollama`, `vllm/vllm-openai` and `ghcr.io/ggml-org/llama.cpp:server[-cuda]`; pin them per
  customer with `OLLAMA_IMAGE`, `VLLM_IMAGE`, `LLAMACPP_IMAGE`, `LLAMACPP_CUDA_IMAGE` (tag or digest).
- Remote servers (another machine running Ollama, vLLM or llama.cpp) are added as *Remote on-premise* profiles; see
  `docs/REMOTE_INFERENCE.md`.
- The deployer has no published port and only accepts the token; see the security note above and E-16 in
  `docs/ENTSCHEIDUNGEN.md`.
- Existing installations keep working: their stored "Lokales Ollama" profile still points at `http://ollama:11434`. To
  keep the old fixed container, set `LEGACY_OLLAMA_SERVICE=true` and start it with
  `docker compose --profile local-ollama up -d`. The air-gapped bundle still ships that legacy Ollama; bundling the
  deployer engine images and models is a follow-up.

### Model mode: disabled pilot vs. delivery tiers (legacy Ollama service)

`LLM_MODEL=disabled` is the default until first delivery. Both `install.sh` and `scripts/build-offline-bundle.sh` then skip the chat/compliance model and pull only `bge-m3`.

On a suitably sized delivery host, set `LLM_MODEL=hf.co/bartowski/Mistral-Nemo-Instruct-2407-GGUF:Q4_K_M` explicitly before installing. This validated Standard-Tier model is ~7.5GB and needs at least the 16GB RAM / 8GB+ VRAM class described above.

On 24GB+ VRAM hardware, set `LLM_MODEL=hf.co/bartowski/Mistral-Nemo-Instruct-2407-GGUF:Q8_0` (~13GB) instead. It is a larger, validated delivery-tier model; the only trade-off is VRAM. This is a hardware-tier decision, not a license/feature tier: Q8_0 isn't gated behind anything, it just needs more VRAM than the 16GB-standard-tier host has to spare.

**Enabling or changing tiers on an existing deployment:** update `LLM_MODEL` in `.env`, pull the new tag (`docker exec codena-ollama ollama pull <new-tag>`), then `docker compose up -d` (an env var change needs container recreation, not just a restart). Remove an old tag with `docker exec codena-ollama ollama rm <old-tag>` if you want the disk space back.

### GPU passthrough (Ollama)

Neither `docker-compose.yml` nor `docker-compose.offline.yml` requests a GPU device for the `ollama` service by default — that's deliberate, so a CPU-only/dev host can install without the NVIDIA Container Toolkit present at all. GPU passthrough lives in a separate overlay, `docker-compose.gpu.yml`, layered on top via `COMPOSE_FILE` in `.env`.

**Host prerequisite** (once per GPU host, before installing): NVIDIA driver + the NVIDIA Container Toolkit, with its runtime registered with Docker:

```sh
sudo apt-get install -y nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
```

`install.sh` and `install-offline.sh` both detect this automatically (`nvidia-smi` present **and** `docker info` lists the `nvidia` runtime) and set `COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml` (or the offline equivalent) in `.env` — no manual step needed on a properly prepared GPU host, and every later `docker compose` command (including the "Enabling or changing tiers" step above and the "Updates later" step further down) then picks up the overlay automatically, no `-f` flags to remember.

**After an NVIDIA driver update, recreate the container.** A running or merely restarted `ollama` container keeps the
driver files it was created with. After a driver update on the host (on WSL2: the Windows driver) CUDA fails inside it
with `CUDA driver version is insufficient for CUDA runtime version`, and Ollama silently falls back to the CPU —
answers still arrive, roughly ten times slower. Symptom: `curl http://127.0.0.1:11434/api/ps` shows `"size_vram":0`
for a loaded model, and `docker exec codena-ollama nvidia-smi` fails. Fix:

```sh
docker compose --profile local-ollama up -d --force-recreate --no-deps ollama
```

To add it manually to an existing install (or if the toolkit was installed *after* the installer already ran once):

```sh
echo "COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml" >> .env   # or docker-compose.offline.yml for Path B
docker compose up -d
```

**Verify it actually took:**

```sh
docker exec codena-ollama nvidia-smi        # lists the GPU from inside the container
docker exec codena-ollama ollama ps         # PROCESSOR column should show GPU, not "100% CPU", once a model is loaded
```

**No GPU on this machine, but you still want chat/compliance to work for testing?** Don't chase GPU passthrough for that — use a cloud LLM profile instead: set `ALLOW_CLOUD_LLM=true` in `.env`, then add an OpenAI/Gemini/Anthropic profile with your API key under Settings > AI in the running app (per-browser, opt-in, no local model or GPU involved — see `CLAUDE.md`'s "Cloud nur als Opt-in"). Leave `LLM_MODEL=disabled`; it isn't needed for the cloud path.

## `.env` field reference

Copy `.env.example` to `.env` (both install scripts do this automatically if `.env` doesn't exist yet, generating the two secrets below).

| Var | Meaning |
|---|---|
| `CODENA_VERSION` | Tag used for the 3 custom-built images. Must match the version baked into an offline bundle if using Path B. |
| `COMPOSE_FILE` | Which compose files `docker compose` layers together. Empty on a CPU-only/dev host; set by the installers to include `docker-compose.gpu.yml` when a GPU is detected — see "GPU passthrough (Ollama)" above. |
| `LLM_MODEL` | `disabled` for the current embedding-only pilot (default) or for a CPU-only/dev host using a cloud LLM profile instead (see above), or an explicit Ollama tag for local chat + Code Compliance Checker on a suitably sized GPU delivery host. |
| `OLLAMA_NUM_CTX` | Context window (tokens) Ollama is told to use for chat, the agent tool loop and the Code Compliance Checker. Default `8192` (O-168). Without this, Ollama silently falls back to its own small built-in default and truncates from the front once it's full — the model can lose the system prompt, retrieved knowledge or early agent tool-loop results without any error. Raise it on a delivery host with RAM/VRAM to spare, especially if agent-mode answers (multi-step tool use across up to 8 turns) seem to "forget" earlier steps; a bigger context window costs more memory per request, so don't raise it past what the host in "Hardware sizing" above actually has headroom for. |
| `INFERENCE_MAX_CONCURRENCY` / `INFERENCE_CHAT_RESERVE` / `INFERENCE_BATCH_RESERVE` | Shared per-endpoint inference slots coordinated through Valkey/Redis (O-258). Defaults: 4 total, 1 reserved for chat and 1 for imports/linking, so neither class can occupy all capacity. The backend and parser workers must use the same values. Tune against measured model-server capacity; `INFERENCE_CHAT_WAIT_SECONDS` (30) bounds interactive queueing and `INFERENCE_BATCH_WAIT_SECONDS` (900) lets imports wait for capacity rather than fail immediately. |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | DB credentials, used by both the `db` service and the backend/parser's `DATABASE_URL`. |
| `API_URL` | Public URL the **frontend container** uses to reach the backend — read server-side at request time (`frontend/app/layout.tsx`), not baked into the image at build time. Set to whatever address the browser can reach the backend on. |
| `MASTER_ENCRYPTION_KEY` | Fernet key encrypting `KnowledgeSource.token` **and** document/chat content (`DocumentChunk.content`, `ChatMessage.content`, `ComplianceAlert.source_passage`/`discrepancy_description` — every connector's parsed content: Git, Confluence, Jira, Notion, IFC, DWG, GAEB, uploads) at rest, see `backend/models/crypto_types.py`. Generate: `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. **Rotating this key requires re-encrypting all existing tokens and content first** — there's no automatic migration for that; treat it as fixed once you have real customer data. Losing this key makes the entire database's stored content permanently unreadable, not just connector credentials — back it up accordingly (see Backup section below). |
| `SESSION_SECRET_KEY` | Signs the app's own session cookie, issued after either login path (local password or OIDC). Generate: `openssl rand -base64 32`. |
| `OIDC_ISSUER` / `OIDC_CLIENT_ID` / `OIDC_CLIENT_SECRET` | **Optional** — SSO is a *second* login path next to the local password login (E-12), and it stays off until all three are set (`backend/core/config.py::oidc_enabled()`). From the customer's IdP; the issuer URL must serve `/.well-known/openid-configuration`. Note the name: `OIDC_ISSUER`, not `OIDC_ISSUER_URL`. |
| `OIDC_DEFAULT_TEAM` / `OIDC_TEAM_MAPPING` / `OIDC_ADMIN_ROLES` / `OIDC_ROLES_CLAIM` / `OIDC_GROUPS_CLAIM` | **Optional (O-164)** — Automatic team assignment and superuser role mapping for SSO logins. `OIDC_DEFAULT_TEAM` assigns every SSO user to a team (e.g. `Default Team`). `OIDC_ADMIN_ROLES` is a comma-separated list of IdP roles mapped to `superuser` (e.g. `codena-admin`). `OIDC_TEAM_MAPPING` maps IdP groups/roles to Codena teams as JSON (`'{"dev": "Entwicklung"}'`) or comma list. |
| *(no redirect-URI variable)* | The redirect URI is **derived**, not configured: `<API_URL>/auth/oidc/callback` (`backend/core/oidc.py::redirect_uri()`). Register exactly that string on the IdP client. Getting `API_URL` right is therefore what gets the redirect right. |
| `FRONTEND_URL` | Used for CORS (`allow_origins`) — must be the exact origin the browser loads the frontend from. |
| `LOG_LEVEL` | Backend log verbosity (`DEBUG`/`INFO`/`WARNING`/`ERROR`), default `INFO`. The parser worker's verbosity is set separately via `--loglevel` on its `celery` command (`parser/Dockerfile`), not by this var. |
| `MCP_AUDIT_RETENTION_DAYS` | Retention period for redacted MCP tool-call audit entries, default `90`; visible to administrators under Settings > Logs. |
| `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` | Optional comma-separated allowlists for the inbound `/mcp` endpoint. `API_URL` and loopback hosts are accepted by default; set the IDE-facing reverse-proxy host if different. Origins must be full origin URLs. |
| `BOOTSTRAP_SUPERUSER` / `BOOTSTRAP_SUPERUSER_PASSWORD` / `BOOTSTRAP_SUPERUSER_EMAIL` | The first admin account, created once on first start (F-001). Leave the password empty and the backend generates one and prints it **once** into the startup log and the installer output (O-070). Admin = `User.role == "superuser"` (`backend/core/teams.py::is_admin`): bypasses team-based visibility, manages teams/members. Users arriving via SSO are created with role `user` by default (or `superuser` if mapped via `OIDC_ADMIN_ROLES`); an existing admin can also promote them under Settings > Users. |

## TLS

Codena itself doesn't terminate TLS — `backend-api`/`frontend` listen on plain HTTP (ports 8000/3000), consistent with the project's "no extra infra beyond what's needed" stance (same reasoning as no bundled Kubernetes/Helm). Given the ICP this is built for (regulated/compliance-driven customers), **don't run a real deployment without HTTPS in front of it**: the session cookie set after OIDC login is only marked `Secure` (backend/api/auth.py) when `FRONTEND_URL` starts with `https://` — over plain HTTP, anyone on the network path can read it.

Put a reverse proxy the customer already trusts (or already runs) in front of both ports and terminate TLS there. Example with Caddy, picked for its automatic cert handling — substitute whatever the customer's infra team standardizes on (nginx, Traefik, an existing load balancer):

```
your-codena-domain.example.com {
    reverse_proxy /auth/* localhost:8000
    reverse_proxy /mcp localhost:8000
    reverse_proxy /mcp-tokens* localhost:8000
    reverse_proxy /* localhost:3000
}
```

Then set `FRONTEND_URL=https://your-codena-domain.example.com` and `API_URL` to the `https://` address the browser reaches the backend on — and, if SSO is in use, register `<API_URL>/auth/oidc/callback` with that same `https://` address on the IdP client.

## Read-only MCP access for IDEs

The existing backend serves Streamable HTTP at `<API_URL>/mcp`; no additional
container or database is required. Signed-in users create and revoke
personal MCP tokens under **Settings > IDE / MCP**. The cleartext token appears
only once. Tokens expire after 7, 30 or 90 days, can be revoked immediately,
and each call uses the user's current project and team permissions. Disabling a
user also disables their MCP access.
The pinned Python SDK negotiates protocol version `2025-11-25`; support for
the newer `2026-07-28` revision has not been claimed or accepted yet.

Configure an HTTP/Streamable HTTP MCP server in the IDE with the exact `/mcp`
URL and `Authorization: Bearer <personal-token>`. Store the token in the IDE's
personal secret store or user configuration, never in a project configuration
file. VS Code supports `headers.Authorization` with an input variable;
Continue supports `requestOptions.headers`; Cursor supports HTTP `headers`.
These are manual bearer credentials, not automatic MCP OAuth sign-in.

The SDK validates Host and Origin headers. `API_URL` and loopback hosts are
accepted by default. For an IDE-facing host that differs from `API_URL`, add
that `host:port` to `MCP_ALLOWED_HOSTS`. Native IDE clients typically omit
Origin; browser clients need their exact origin in `MCP_ALLOWED_ORIGINS` and
the backend CORS configuration. The Codena `FRONTEND_URL` is allowed by both
by default.
Keep TLS enabled at the existing reverse proxy for non-loopback access. The
same backend image and environment keys are used by the online and offline
Compose files and by the air-gap bundle.

> **The #1 way a fresh install ends up with broken login:** `FRONTEND_URL` and `API_URL` both default to `localhost` in `.env.example`. That only works if the browser you're testing with runs on the *same machine* as the Docker host. As soon as you (or the customer) open Codena from another machine against the server's IP/hostname, both break differently but simultaneously: the frontend's API calls get CORS-rejected (`FRONTEND_URL` no longer matches the real browser origin), and — with SSO in use — the post-login redirect from the IdP goes nowhere, because the redirect URI is derived from `API_URL` (`<API_URL>/auth/oidc/callback`) and it is the *browser*, not the backend, that navigates there. Set both to the server's actual reachable address before the first real login attempt, and re-register the derived callback URI on the IdP client — and remember `.env` edits need `docker compose up -d` (not `docker compose restart`) to actually take effect, since Compose only injects env vars at container creation.

## No IdP available yet? Throwaway Keycloak for testing

You don't need an IdP at all to get a fresh install running: the **local password login is the primary path**, and the first start creates a superuser for you (see `BOOTSTRAP_SUPERUSER*` above). Set up the throwaway Keycloak below only when the point is to demo or smoke-test the *SSO* path itself.

`.github/keycloak/codena-realm.json` ships a `codena` realm with a `codena-backend` client, a plain `testuser`/`testpass` and a `testadmin`/`testpass` that carries the realm role `codena-admin` and the group `developers`. The client already has the two mappers that put `roles` and `groups` into the **ID token** — stock Keycloak puts realm roles only into the access token and groups into no token at all, and Codena reads only the ID token (see `docs/SSO_ADMIN_ANLEITUNG.md`, section 4). **Test-only — never point this at real customer data; the client secret and user password are public in this repo.**

The login page keeps stock Keycloak branding — this is a throwaway IdP, not part of the product surface. Mount the realm and import it on start:

```sh
docker run -d --name test-keycloak -p 8080:8080 --memory 1g \
  -e KC_BOOTSTRAP_ADMIN_USERNAME=admin -e KC_BOOTSTRAP_ADMIN_PASSWORD=admin \
  -e KC_HOSTNAME=http://<server-address>:8080 -e KC_HTTP_ENABLED=true \
  -v "$(pwd)/.github/keycloak:/opt/keycloak/data/import:ro" \
  quay.io/keycloak/keycloak:26.8.2 start-dev --import-realm
```

Wait for it to be ready before touching `.env` (first boot takes a few seconds):

```sh
until curl -sf http://localhost:8080/realms/codena/.well-known/openid-configuration >/dev/null; do sleep 2; done
```

### Picking `<server-address>`

Every URL below must use the **same** `<server-address>`, and it has to be reachable from two different places, not just one:

- the **browser** you log in with (obviously), and
- the **`backend-api` container itself** — it does its own server-to-server calls to `OIDC_ISSUER` (OIDC discovery + the authorization-code→token exchange in `backend/core/oidc.py` / `backend/api/auth.py`), independent of whatever the browser can reach.

This is where `localhost` quietly breaks even when the browser *is* on the Docker host: `localhost` inside the `backend-api` container refers to the container itself, not your host, so the discovery call fails to connect. Pick based on your case:

| Case | `<server-address>` | Why it works for both sides |
|---|---|---|
| Testing from a browser on a **different machine** than the Docker host (the common case) | The server's real LAN/public IP, e.g. `192.168.1.50` or `82.165.216.180` | The browser reaches it normally; the container reaches it too via hairpin NAT back through the host's own interface (verify with `docker exec codena-backend python3 -c "import httpx; print(httpx.get('http://<server-address>:8080/realms/codena/.well-known/openid-configuration').status_code)"` — expect `200`) |
| Testing from a browser on the **same machine** as the Docker host | The Compose network's gateway IP, **not** `localhost` — find it with `docker network inspect codena_default --format '{{(index .IPAM.Config 0).Gateway}}'` (typically `172.18.0.1`; project prefix may differ if you cloned into a differently-named folder) | That gateway IP is reachable both from the container (it's the container's default route to the host) and from the host itself (it's one of the host's own bridge interfaces) |

Once you have it, register it on the Keycloak client — the realm file only ships `http://localhost:8000/auth/oidc/callback` and `http://127.0.0.1:8000/auth/oidc/callback` by default, and Keycloak does **not** accept a wildcard in the host part, so a different address has to be added explicitly. Either click through the admin console (`http://<server-address>:8080`, admin/admin → Clients → `codena-backend` → Settings → add to *Valid redirect URIs* / *Web origins*), or patch it in one shot via the admin API:

```sh
TOKEN=$(curl -s -X POST "http://localhost:8080/realms/master/protocol/openid-connect/token" \
  -d "client_id=admin-cli" -d "username=admin" -d "password=admin" -d "grant_type=password" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
CLIENT_UUID=$(curl -s -H "Authorization: Bearer $TOKEN" \
  "http://localhost:8080/admin/realms/codena/clients?clientId=codena-backend" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)[0]['id'])")
curl -s -H "Authorization: Bearer $TOKEN" "http://localhost:8080/admin/realms/codena/clients/$CLIENT_UUID" \
  | python3 -c "
import json, sys
c = json.load(sys.stdin)
c['redirectUris'] = list(set(c['redirectUris'] + ['http://<server-address>:8000/auth/oidc/callback']))
c['webOrigins'] = list(set(c['webOrigins'] + ['http://<server-address>:3000']))
json.dump(c, open('/tmp/kc-client.json', 'w'))
"
curl -s -o /dev/null -w "%{http_code}\n" -X PUT -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d @/tmp/kc-client.json "http://localhost:8080/admin/realms/codena/clients/$CLIENT_UUID"   # expect 204
```

Then set, using that same `<server-address>` consistently:

```
OIDC_ISSUER=http://<server-address>:8080/realms/codena
OIDC_CLIENT_ID=codena-backend
OIDC_CLIENT_SECRET=ci-only-keycloak-client-secret
API_URL=http://<server-address>:8000
FRONTEND_URL=http://<server-address>:3000
```

There is no redirect-URI variable: the backend derives it from `API_URL` as `<API_URL>/auth/oidc/callback`, which is why that exact string has to be on the client's *Valid redirect URIs* list. `testuser` arrives as a plain user. To also exercise the role and team mapping, add `OIDC_ADMIN_ROLES=codena-admin` and `OIDC_TEAM_MAPPING=developers=<existing Codena team>`: `testadmin` then arrives as superuser in that team. `docker compose up -d` to apply (Compose only injects env vars at container creation, so this step is required even though nothing in the images changed), then log in at `http://<server-address>:3000` — the SSO button appears once `oidc_enabled()` is satisfied — as `testuser` / `testpass`.

Firewall note: this throwaway Keycloak has its password and client secret sitting in plain sight in this repo. If `<server-address>` is a real public IP, don't leave port `8080` (or `3000`/`8000`) open to the internet longer than the demo needs — check `ufw status` / `iptables -L INPUT` before walking away from the box. The verified fresh-host run found UFW inactive; that was acceptable only for the short smoke test, not as a hand-off state. Replace this IdP and add TLS/firewall policy before real customer data is introduced.

## Path A — Online install

Use this when the customer's server has internet access during setup.

```sh
git clone --branch main --single-branch <repo> Codena && cd Codena
./install.sh
```

`main` is the customer-deployment branch; the fresh-host evaluation recorded above was deliberately performed on `develop`. The installer checks for Docker, bootstraps `.env`, builds each distinct custom image serially, starts Compose (Alembic migrations run automatically on backend startup), and pulls `bge-m3`. It pulls a local chat/compliance model only when `LLM_MODEL` is explicitly set to a tag other than `disabled`.

Updates later: `git pull && docker compose build backend-api && docker compose build parser-worker && docker compose build frontend && docker compose up -d`. Keeping the builds serial avoids the shared parser-worker/parser-beat image export race seen with Docker 29. An install carrying data from before the content-at-rest encryption fix (see `.env` field reference above) runs a one-time Alembic data migration on this restart that re-encrypts any plaintext still sitting in `document_chunks`/`chat_messages`/`compliance_alerts` — batched, so it's safe on a large table, but a very large existing install may take noticeably longer to come up on that first restart.

Before running this, set `CODENA_VERSION` in `.env` to a real, unique value (e.g. the git short SHA you're upgrading to) instead of leaving the `.env.example` default `latest` — a `latest`-tagged build silently overwrites the previous image with nothing kept to roll back to. See **Rollback** below.

## Optional demo/test projects

These synthetic fixtures are for evaluation and demos only. Do not seed them into a customer database. Set `WATCHED_FOLDER` in `.env` to the absolute host path of this checkout's `watched/` directory before starting Compose; relative or empty values do not mount the bundled files.

The parser image intentionally contains parser runtime code, not root-level maintenance scripts, so copy the current scripts in and run them explicitly:

```sh
docker cp scripts/demo_project_data.py codena-parser:/app/demo_project_data.py
docker cp scripts/seed_demo_architektur.py codena-parser:/app/seed_demo_architektur.py
docker cp scripts/compute_embeddings_and_ifc_chunks.py codena-parser:/app/compute_embeddings_and_ifc_chunks.py

docker exec codena-parser python /app/seed_demo_architektur.py
docker exec codena-parser python /app/compute_embeddings_and_ifc_chunks.py
```

The first script is idempotent. The embedding script rebuilds the three synthetic IFC compliance chunks and embeds all demo chunks through `bge-m3`; it does not invoke a chat LLM. On the verified run, expected data was:

- 3 projects: GFZ Potsdam, Interimsbüro Containeranlage Nord, and Lindenhof Holdout.
- 6 knowledge sources, 24 document chunks, 31 IFC entities, and 31 entity-document links.
- All 24 embeddings non-null and 1024-dimensional.

Verify instead of trusting the script's exit code:

```sh
docker compose ps
curl -fsS http://localhost:8000/health
docker exec codena-ollama ollama list       # pilot: bge-m3 only
docker compose exec -T db psql -U "$POSTGRES_USER" "$POSTGRES_DB" -c \
  "SELECT count(*) projects FROM projects; \
   SELECT count(*) chunks, count(*) FILTER (WHERE embedding IS NULL) missing_embeddings \
   FROM document_chunks;"
```

Re-running `seed_demo_architektur.py` should report the existing rows and finish without missing-file warnings. A warning for `Brandschutzkonzept_Lindenhof.pdf` means the checkout predates the completed third fixture or `WATCHED_FOLDER` points at the wrong directory.

## Java-Parser im Release

Der Java-Parser wird während der Entwicklung bzw. beim Build aus der gepinnten
ANTLR-Grammatik abgeleitet; auf dem Produktiv- oder Offline-Host ist keine
ANTLR-Generierung erforderlich. Die Provenienz, Lizenz und der vollständig
lokal mögliche Regenerierungsvorgang stehen in
`docs/OSS-CLEARING.md` und `parser/java/grammar/README.md`.

Für einen Produktions-Build werden die finalen Runtime-Stages von Backend,
Parser und Frontend verwendet. Tests, Entwicklungsabhängigkeiten, der
ANTLR-Generator und der Dev-Testdienst sind nicht Teil des Runtime-Images bzw.
des Offline-Stacks. Der Testdienst wird ausschließlich explizit mit
`--profile test` aus `docker-compose.dev.yml` gestartet:

```sh
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile test \
  run --rm parser-test python -m pytest tests/test_t51_integration.py -q
```

Vor der Auslieferung sind die Java-Golden-Tests nach einer Grammatikänderung
erneut auszuführen. Für die Dimensionierung und die noch fehlenden
per-Nutzer-/Speicherquoten siehe [Betriebs- und Nutzergrenzen](OPERATIONS_LIMITS.md).

Beim T5.4-Release-Gate am 16.09.2026 meldete `npm audit --omit=dev` zwei
offene Produktionsbefunde in der aktuellen Frontend-Abhängigkeitslinie:
eine kritische Next.js- und eine hohe `sharp`-Vulnerability. npm schlägt dafür
`next@16.3.5` außerhalb des aktuell deklarierten Versionsbereichs vor. Vor
dem produktiven Deployment ist dieses Update separat zu bewerten und zu testen;
es wurde im Java-Gate bewusst nicht ungeprüft erzwungen.

## Path B — Air-Gapped / Offline Installation

Use this when the customer's server has **no internet/registry egress at all** — common for the privacy-strict, on-prem customers Codena is positioned for. Here, the consultant builds and exports everything on a connected machine; the customer machine only loads and runs.

### Who runs what

| Step | Run by | Where |
|---|---|---|
| Build bundle | Consultant | Any machine with internet + this repo + Docker |
| Transfer bundle | Consultant | Your own secure channel — not scripted, pick whatever fits the engagement (encrypted USB, SFTP to a customer-controlled endpoint, etc.) |
| Install | Customer (or you, on-site) | The air-gapped target machine |

### 1. Build the bundle

For a time-limited trial, prefix the build with `CODENA_LICENSE_REQUIRED=1` and hand over a signed license file; such a stack stays locked until the license is installed (`docs/LIZENZ.md`).

```sh
./scripts/build-offline-bundle.sh [version]
```

`version` defaults to the current short git SHA. Output: `dist/codena-offline-bundle-<version>/`, containing:

- `images.tar.gz` — `docker save` of all 6 images: the 3 custom-built ones (`codena-backend-api`, `codena-parser-worker`, `codena-frontend`) plus the pinned-by-digest base images (`ankane/pgvector`, `valkey/valkey:8-alpine`, `ollama/ollama`) — Redis was replaced by its permissively-licensed fork Valkey, see `docker-compose.yml`. Pinning by digest means a bundle rebuilt later reproduces the exact same base images rather than silently drifting with upstream `:latest`.
- `ollama-models.tar.gz` — a **clean** pull of `bge-m3` plus the explicitly configured `LLM_MODEL`, if enabled (not a copy of any existing `./data/ollama`, which may carry stale/unused models from prior local testing).
- `docker-compose.offline.yml`, `docker-compose.gpu.yml` (GPU overlay, see "GPU passthrough (Ollama)" above), `.env.example` (pre-filled with the matching `CODENA_VERSION`), `install-offline.sh`, this doc.
- the AP-9 license/provenance artifact generated from the shipped lockfiles,
  images, and model manifest; it must travel with the air-gapped bundle.
- `MODEL_MANIFEST.txt` — the actual pulled model names/digests/sizes for this specific build (captured via `ollama list` at build time), plus the quantization-provenance note for the LLM tag. Lets a customer verify exactly which model artifact they received against the upstream Hugging Face repo, independent of `SHA256SUMS` (which only proves the bundle's own internal integrity, not where the weights originally came from).
- `SHA256SUMS` — covers every file in the bundle, checked by `install-offline.sh` before anything is loaded.

Size depends on `LLM_MODEL`. Even the embedding-only bundle is dominated by the large Ollama base image and build images; enabling Q4 adds another ~7.5GB. Measure the generated directory with the script's final `du -sh` output rather than relying on an old fixed estimate.

**Same CPU architecture is assumed** between the build machine and the customer's target (both x86_64 today). A customer on a different architecture (e.g. ARM) needs a rebuild with `docker buildx --platform`, which isn't currently scripted.

### 2. Install on the customer machine

Extract the bundle, then:

```sh
./install-offline.sh
```

This verifies `SHA256SUMS`, `docker load`s the images, restores the Ollama models into `./data/ollama`, bootstraps `.env` (same logic as Path A), and runs `docker compose -f docker-compose.offline.yml up -d` — no build step, no registry access at any point.

### 3. Updating later

There's no `git pull` on an air-gapped box. Updates mean repeating the full cycle: bump the code, re-run `build-offline-bundle.sh` with a new version, transfer the new bundle, run `install-offline.sh` again on the customer side (it's safe to re-run — it skips `.env` bootstrap if one already exists, and `docker load`/`docker compose up -d` simply replace the running containers with the new image tags).

Unlike Path A, each bundle already tags its images with its own `CODENA_VERSION` (never `latest`), and `docker load` adds images without deleting differently-tagged ones already on the host — so the previous version's images normally stay available locally for rollback even without keeping the old bundle around. See **Rollback** below.

If a `MASTER_ENCRYPTION_KEY` rotation is ever needed on an already-deployed customer instance, existing encrypted tokens must be re-encrypted first — same trap as on the online path, just harder to fix remotely. Avoid rotating it casually once real data exists.

## Path C — Image-only delivery

Use this when the target host has internet access for the public base images but should neither build Codena nor
receive a checkout or a full offline bundle. Only the three custom images are delivered; PostgreSQL, Valkey and
(optionally) Ollama are pulled by the host from Docker Hub using the digests pinned in `docker-compose.yml`.

Verified on 2026-11-16 with `pilot-20261116` (commit `64cadd9`) on a freshly installed Ubuntu 24.04.5 host
(4 vCPU, 7.7 GiB RAM, no swap, no GPU): all 8 containers healthy with zero restarts. Idle footprint: about
1.1 GiB RAM across all containers (`bge-m3` installed but not loaded), 1–3 % of one core, about 13 GB disk
(11.9 GB images, 1.1 GB embedding model, 50 MB empty database). Transfer variant 2a was used; variant 2b
(GitHub Container Registry) has not been run end to end yet.

The host needs, besides the images, exactly three things next to each other in one directory:
`docker-compose.yml`, a `.env` (created from `.env.example`) and the `config/` directory. The installers are not
used on this path, so the steps they normally perform are done by hand below.

### 1. Build (build machine, repository root)

Run all commands of this step in the same shell; the variables are lost in a new terminal, and the build would
then silently produce `latest` without a commit id.

```sh
export CODENA_VERSION=pilot-20261116 GIT_SHA=$(git rev-parse HEAD) BUILD_TIME=$(date -u +%FT%TZ)
docker compose build backend-api && docker compose build parser-worker && docker compose build frontend
```

The builds are serial on purpose (shared parser image, see Troubleshooting). `GET /version` on the running
backend later reports `GIT_SHA` and `BUILD_TIME`.

### 2a. Transfer directly over SSH

When the build machine can reach the target host:

```sh
ssh root@<server> 'apt-get update && apt-get install -y docker.io docker-compose-v2 && mkdir -p /root/codena'
docker save codena-backend-api:$CODENA_VERSION codena-parser-worker:$CODENA_VERSION codena-frontend:$CODENA_VERSION \
  | gzip | ssh root@<server> 'gunzip | docker load'
scp -r docker-compose.yml docker-compose.gpu.yml .env.example config scripts/generate_diagnostics.py root@<server>:/root/codena/
```

Do not pipe `docker save` through Windows PowerShell 5.1 (it corrupts binary streams); run it from WSL/Linux or
write a `.tar.gz` file first and copy that.

### 2b. Transfer through the GitHub Container Registry

When the build machine cannot reach the target host, but both can reach GitHub. Images cannot be committed into
a Git repository (100 MB file limit); they go to the registry `ghcr.io`, the three companion files into a small
private repository. Packages pushed this way are private by default. The images contain the application source,
so keep them private and remove them after the rollout.

Two personal access tokens (classic): one with `write:packages` for the build machine, one with `read:packages`
(plus `repo` if the companion repository is cloned with it) for the target host. Give both a short expiry.

Build machine (`<owner>` is the GitHub account or organisation in lower case):

```sh
docker login ghcr.io -u <owner>          # password: the write token
for i in backend-api parser-worker frontend; do
  docker tag codena-$i:$CODENA_VERSION ghcr.io/<owner>/codena-$i:$CODENA_VERSION
  docker push ghcr.io/<owner>/codena-$i:$CODENA_VERSION
done
```

Put `docker-compose.yml`, `docker-compose.gpu.yml`, `.env.example`, `config/` and `scripts/generate_diagnostics.py` into a private repository. For a separate OpenAI-compatible model endpoint, add `scripts/test-remote-inference.sh` and `scripts/check_remote_inference.py` next to `docker-compose.yml`. Never commit a filled-in `.env`.

Target host:

```sh
apt-get update && apt-get install -y docker.io docker-compose-v2 git   # skip docker.io/compose if Docker is already installed
git clone https://github.com/<owner>/<companion-repo>.git /root/codena
docker login ghcr.io -u <owner>          # password: the read token
V=pilot-20261116
for i in backend-api parser-worker frontend; do
  docker pull ghcr.io/<owner>/codena-$i:$V
  docker tag ghcr.io/<owner>/codena-$i:$V codena-$i:$V
done
docker logout ghcr.io
```

The re-tag is required: the Compose files reference the local names `codena-<service>:<version>` without a
registry prefix. Afterwards delete the packages (GitHub > profile > Packages > package settings), the companion
repository and both tokens.

If the target host cannot reach Docker Hub either, this path does not fit: the base images are referenced by
digest, which a re-tag from another registry does not satisfy. Use the offline bundle (Path B) instead.

### 3. Configure (target host, once)

```sh
cd /root/codena && cp --update=none .env.example .env && chmod 600 .env
V=pilot-20261116
MK=$(docker run --rm --network none --entrypoint python codena-backend-api:$V -c \
  'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')
sed -i \
  -e "s|^CODENA_VERSION=.*|CODENA_VERSION=$V|" \
  -e "s|^COMPOSE_FILE=.*|COMPOSE_FILE=docker-compose.yml|" \
  -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(openssl rand -hex 24)|" \
  -e "s|^MASTER_ENCRYPTION_KEY=.*|MASTER_ENCRYPTION_KEY=$MK|" \
  -e "s|^SESSION_SECRET_KEY=.*|SESSION_SECRET_KEY=$(openssl rand -base64 32)|" \
  -e "s|^API_URL=.*|API_URL=http://<server-address>:8000|" \
  -e "s|^FRONTEND_URL=.*|FRONTEND_URL=http://<server-address>:3000|" \
  .env
```

- **Run this block once.** A second run generates a new `MASTER_ENCRYPTION_KEY` and database password; after the
  first start the password no longer matches the database and encrypted content becomes unreadable.
- `COMPOSE_FILE` must not stay empty. `.env.example` ships `COMPOSE_FILE=` for the installers to fill in; left
  empty, every `docker compose` call fails with `read /root/codena: is a directory`.
- The database password is hex on purpose: it is embedded in `DATABASE_URL`, where `/`, `+` or `@` would break
  the URL.
- For the bundled Ollama (embeddings with `bge-m3`), additionally:

  ```sh
  sed -i -e "s|^LEGACY_OLLAMA_SERVICE=.*|LEGACY_OLLAMA_SERVICE=true|" \
         -e "s|^OLLAMA_BASE_URL=.*|OLLAMA_BASE_URL=http://ollama:11434|" .env
  echo "COMPOSE_PROFILES=local-ollama" >> .env
  ```

  With a separate model server, leave these out and set the `LLM_*`/`EMBEDDING_*` endpoints instead
  (`docs/REMOTE_INFERENCE.md`).
- For a local chat model on NVIDIA GPUs (driver and NVIDIA Container Toolkit installed, `docker info | grep -i nvidia`
  lists the runtime), additionally give Ollama the GPUs and set the model and its context before the first start;
  the first start then creates a ready chat profile (decision E-17):

  ```sh
  sed -i -e "s|^COMPOSE_FILE=.*|COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml|" \
         -e "s|^LLM_MODEL=.*|LLM_MODEL=qwen3-coder:30b|" \
         -e "s|^OLLAMA_NUM_CTX=.*|OLLAMA_NUM_CTX=65536|" \
         -e "s|^OLLAMA_CONTEXT_LENGTH=.*|OLLAMA_CONTEXT_LENGTH=65536|" \
         -e "s|^OLLAMA_NUM_PARALLEL=.*|OLLAMA_NUM_PARALLEL=3|" \
         -e "s|^INFERENCE_MAX_CONCURRENCY=.*|INFERENCE_MAX_CONCURRENCY=3|" .env
  ```

  These values are the pilot target for 24 GB + 16 GB (64k context, at most three users at once, about 31 of
  40 GB); `docs/PILOT_DEPLOYMENT.md` has the calculation. On smaller GPUs lower context and parallelism together.

  Without the GPU file Ollama runs on the CPU, which is unusable for a 30B model. Pull the model after the start
  (`docker exec codena-ollama ollama pull qwen3-coder:30b`, about 19 GB) and check in `docker logs codena-ollama`
  that the inference compute lines list the GPUs.

### 4. Start and verify

```sh
docker compose up -d --no-build
docker exec codena-ollama ollama pull bge-m3          # only with the bundled Ollama
docker compose logs backend-api | grep -A3 "Erster Start"   # generated admin password, shown once
docker compose ps
curl -fsS http://localhost:8000/health && curl -fsS http://localhost:8000/version
```

`--no-build` matters: `docker-compose.yml` carries `build:` sections, and without the flag a missing image tag
would make Compose try to build from source directories that do not exist on this host.

Back up `.env` right away (see **Backup**). Ports 3000 and 8000 are published on all interfaces without TLS; put
a firewall and a reverse proxy in front before real data is introduced (see **TLS**).

### 5. Updating later

Build with a new `CODENA_VERSION`, transfer the three images again (2a or 2b), set `CODENA_VERSION` in `.env` to
the new value and run `docker compose up -d --no-build`. Copy `docker-compose.yml`, `.env.example` and `config/`
again only when they changed; compare new keys in `.env.example` against the existing `.env`. Back up database
and `.env` first; **Rollback** applies as for Path B, since older image tags stay on the host.

## Backup

Single-tenant self-host means there's no managed backup behind the scenes — it's the customer's (or your, if you operate the box) responsibility. Three things need backing up; everything else is reproducible.

| Path | Why it matters | Reproducible without a backup? |
|---|---|---|
| `data/postgres` | All repository/entity/chunk/embedding data, knowledge sources, links, topics, chat history, users. | No — full reparse of every repo from scratch. |
| `./repos` (includes `./repos/uploads`) | Git checkouts (re-clonable from origin) **and** locally-uploaded documents (`upload_local_document`), which exist nowhere else. | Partially — git checkouts yes, uploaded files no. |
| `.env` | All secrets, especially `MASTER_ENCRYPTION_KEY`. | No — losing this key makes every encrypted `KnowledgeSource.token` **and every stored document/chat content column** permanently undecryptable, independent of whether Postgres itself is intact. |

`data/ollama` (the model weights) is normally **not** worth backing up — both install paths can restore `bge-m3` and any explicitly configured delivery LLM. The embedding-only pilot has only `bge-m3` here.

**Back up** (Postgres can be dumped live, no need to stop the stack):
```sh
docker compose exec -T db pg_dump -U ${POSTGRES_USER} ${POSTGRES_DB} | gzip > codena-db-$(date +%F).sql.gz
tar czf codena-repos-$(date +%F).tar.gz ./repos
cp .env codena-env-$(date +%F).bak
```

**Restore** (fresh host, or after wiping a broken one):
```sh
git clone <repo> && cd Codena
cp codena-env-<date>.bak .env
docker compose up -d db          # creates the empty codena DB/role from .env
gunzip -c codena-db-<date>.sql.gz | docker compose exec -T db psql -U ${POSTGRES_USER} ${POSTGRES_DB}
tar xzf codena-repos-<date>.tar.gz
docker compose up -d
```

Store the `.env` backup at least as securely as the live server — combined with a Postgres dump it fully decrypts every stored credential. Back up before every version upgrade at minimum; beyond that, follow the customer's existing backup cadence for self-hosted systems.

## Rollback

**Prerequisite:** a `.env` + Postgres dump backup taken *before* the upgrade (see **Backup** above — this is why "back up before every version upgrade" is not optional). Without it, rollback below is code-only and will not undo any data an already-migrated schema wrote.

**Path A (online):** rolling back means pointing `CODENA_VERSION` in `.env` at the previous value and running `docker compose up -d` — no rebuild, so this only works if that previous image is still present locally (`docker images | grep codena-`). This is why the "Updates later" step above says to set `CODENA_VERSION` to a real, unique value before building: a build left on the `latest` default overwrites the only copy of the prior image, and by the time a problem surfaces there is nothing left to roll back to.

**Path B (offline):** same idea, but each bundle already carries its own `CODENA_VERSION` tag and `docker load` doesn't delete older tags — so `CODENA_VERSION=<previous-version>` in `.env` + `docker compose -f docker-compose.offline.yml up -d` is normally enough, without needing the old bundle directory again — as long as no one has since run `docker image prune`.

**The part image rollback does not cover: the database.** Alembic migrations run automatically on every container start and are forward-only — there is no shipped `alembic downgrade` path, and manually downgrading against real customer data is not something to improvise under pressure. If the version you're rolling back from already ran a migration (check `docker compose logs backend-api` for Alembic output on that start), the old code image will not match the new schema. In that case, code rollback alone is not sufficient:

1. Stop the stack: `docker compose down` (keeps volumes).
2. Restore the pre-upgrade Postgres dump and `.env` from the **Backup** section above (this discards any data written between the upgrade and the rollback — there is no way around that without the dump).
3. Roll back `CODENA_VERSION` as described for Path A/B.
4. `docker compose up -d` and re-verify with the same health checks used after a fresh install (`docker compose ps`, `curl -fsS http://localhost:8000/health`).

**Before the pilot:** rehearse one full upgrade → rollback cycle on disposable data (e.g. the demo project, not real Dömges data) so this isn't the first time it's attempted under a real incident.

## Troubleshooting

**No SSO button on the login page.** Expected whenever `OIDC_ISSUER`/`OIDC_CLIENT_ID`/`OIDC_CLIENT_SECRET` aren't all three set — the frontend shows the button based on `auth.ssoEnabled` from `GET /config/features`, which mirrors `oidc_enabled()`. The password login works regardless. Check the values with `docker compose exec backend-api env | grep OIDC`, then `docker compose up -d` (not `restart`) to apply changes.

**SSO redirects to the IdP fine, but never makes it back / browser console shows CORS errors / the post-login redirect tries to load `localhost`.** `FRONTEND_URL` and/or `API_URL` are still set to `localhost` while the browser is on a different machine than the Docker host — see the callout under "TLS" above. Set both to the server's real address, register the resulting `<API_URL>/auth/oidc/callback` on the IdP client, then `docker compose up -d`. A rejected redirect URI shows up as the IdP's own error page ("Invalid parameter: redirect_uri"), not as a Codena error.

**Changed `.env` but nothing changed.** `docker compose restart` does not re-read `.env` — Compose only injects environment variables when a container is *created*. Use `docker compose up -d`, which recreates only the containers whose config actually changed.

**Build fails with `image "codena-parser-worker:<tag>" already exists`.** This is the Docker 29 parallel-export race from older checkouts where `parser-worker` and `parser-beat` both build the same tag. Pull the installer fix or build distinct images serially: `docker compose build backend-api`, `docker compose build parser-worker`, `docker compose build frontend`, then `docker compose up -d --no-build`.

**Chat/compliance says the local Ollama LLM is disabled.** This is expected on the current 4-vCPU/8GB CPU-only pilot. `bge-m3` still supports ingestion and vector search. Do not point chat at `bge-m3`; it is an embedding model, not a generator. Enable an explicit `LLM_MODEL` only after moving to appropriately sized hardware, pull that tag, and recreate the affected containers with `docker compose up -d`.

## Monitoring

No monitoring stack ships with Codena — that would be over-engineering for a single-tenant box (see the no-Kubernetes decision above). Point whatever the customer already runs (Nagios, Zabbix, Prometheus blackbox exporter, or just cron + curl) at:

- **Backend liveness:** `GET <API_URL>/health/live` returns HTTP 200 while the API process can serve requests. The container healthcheck uses this route, so an inference-provider discovery error does not mark the running API process unhealthy.
- **Backend dependency readiness:** `GET <API_URL>/health` checks Postgres, Redis and the active LLM discovery endpoint, returning HTTP 503 with the failing entry named in `checks`. A 404 here means the configured provider does not serve the discovery route selected by the active profile; correct the profile's protocol/base URL before relying on LLM functionality.
- **Container status:** `docker compose ps` — every service in `docker-compose.yml` now has a `healthcheck:` block, so a wedged-but-running container shows `(unhealthy)` here, not just plain `Up`; a genuinely crashed one still cycles through `Restarting` (every service is on `restart: always`), and neither state pages anyone on its own.
- **Dependency reachability**, for manual double-checking or when `/health` itself is unreachable:
  ```sh
  docker compose exec redis redis-cli ping
  docker compose exec db pg_isready -U ${POSTGRES_USER}
  curl -sf http://localhost:11434/api/tags >/dev/null && echo ollama-ok
  ```
- **Logs:** `docker compose logs -f <service>` for ad hoc debugging. Every service is capped at 10MB × 3 files via the `x-logging` anchor in `docker-compose.yml`/`docker-compose.offline.yml` — Docker's `json-file` driver has no size cap by default, and these containers run indefinitely on a customer's box.
- **Disk usage:** `data/postgres` and `./repos` are the two that grow with usage (CAD/BIM models and document repositories can be large). Not Codena-specific — alert on free disk space the same way you would for any self-hosted service.

## Diagnostics bundle

**Before restarting or redeploying anything to "fix" a reported problem, collect the bundle.** A container restart
clears its log buffer and Docker keeps only 3 × 10 MB per service; whatever explains the problem is gone the moment
you act on it.

On the host, in the installation directory (next to `docker-compose.yml` and `.env`; every delivery path ships the
script there, in the repository it is `scripts/generate_diagnostics.py`):

```sh
python3 generate_diagnostics.py
```

It needs only Python 3 and Docker and writes `codena-diagnostics-<timestamp>.tar.gz` with:
- host: OS, CPU, memory, disk of the data directories, `nvidia-smi`, Docker and Compose versions, `docker info`;
- containers: status, **restart count, OOM kill, exit code**, health, image and memory limit per container, `docker
  stats`, `docker compose images` and the pinned image references;
- running version: `/version` (release, commit, build time, model package, schema) and `/health` (including failing,
  paused and overdue sources) from inside the backend, `alembic current`;
- database state, never content: knowledge sources with error kind, failures in a row, last attempt and index age;
  AI and embedding profiles **without keys**; the active profiles; model changes; chunks per embedding model; link runs;
  files that failed to parse; table sizes, connections and database size; the last part of every source's sync log;
- Celery queue lengths, held sync locks and Redis memory;
- Docker logs of every service (last 5000 lines with timestamps) and the last 8 MB of each file log under `data/logs`
  (these survive restarts; see below);
- loaded and running Ollama models and the GPU as seen from the Ollama container;
- `.env` with secrets replaced; URL credentials, bearer tokens and `token=`/`password=` values in any collected text are
  replaced as well.

It does not include documents, chunks, vectors or chat text. Administrators can also generate a reduced bundle from
**Settings → Logs** without shell access (versions, source state and sync logs, profiles, model changes, file logs);
it cannot see container state, images or GPUs because the worker has no Docker socket.

**Logs that survive restarts.** Backend, parser worker, link worker and beat also write to `data/logs/<service>/`.
The worker caps these files hourly (`LOG_FILE_MAX_MB`, default 100, keeping `LOG_FILE_KEEP`, default 3, older parts
as `.1`, `.2`, …). Every log line carries the request's trace ID, and the frontend shows the same ID with error
messages, so a user's report can be matched to the exact log lines. `LOG_LEVEL=DEBUG` in `.env` plus
`docker compose up -d --no-build` raises the detail level of backend and workers.
