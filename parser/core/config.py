"""
parser/core/config.py
=====================
Zentrale Konfiguration für den Codena-Parser-Worker.

Alle Konstanten, die in mehreren Modulen gebraucht werden, sind hier definiert.
Neue Module importieren von hier statt Werte zu duplizieren — so reicht eine
Änderung an einer Stelle, um z. B. das Embedding-Modell zu wechseln.

Umgebungsvariablen überschreiben die Defaults (Docker-Compose-kompatibel).
"""

import os

# ── Ollama (lokales LLM + Embedding) ─────────────────────────────────────────

OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL") or "http://ollama:11434"

# Modell für Vektor-Embeddings. Alle Connectoren, Tasks und der Link Builder
# referenzieren diesen Namen — Modell-Wechsel hier, nirgendwo sonst.
EMBED_MODEL: str = os.getenv("EMBED_MODEL", "bge-m3")
# pgvector's current HNSW column is fixed at this dimension. A model that
# returns another size must fail the indexing operation explicitly; otherwise
# a model switch would create an unusable or mixed vector space.
EMBEDDING_DIMENSION: int = 1024

# Chatmodell aus `.env` für Link-Prüfung und Querverknüpfung, solange kein KI-Profil aktiv ist.
# `disabled` heißt: kein Chatmodell.
LLM_MODEL: str = os.getenv("LLM_MODEL", "disabled")

# ── Datenbank & Queue ─────────────────────────────────────────────────────────

DATABASE_URL: str = os.getenv("DATABASE_URL", "postgresql://admin:password@db:5432/codena")
REDIS_URL: str = os.getenv("REDIS_URL", "redis://redis:6379/0")

# Pfad innerhalb des Containers, in den Repositories geklont werden
REPOS_ROOT: str = "/repos"

# ── Chunking ──────────────────────────────────────────────────────────────────

# Maximale Zeichenanzahl pro Dokument-Chunk vor dem Einbetten. This is a
# character limit, not the embedding endpoint's token limit.
# Größere Chunks = mehr Kontext pro Suchtreffer, aber langsameres Embedding.
CHUNK_SIZE: int = int(os.getenv("CHUNK_SIZE", "1000"))

# O-251: keep the provider/token limit independent from chunk characters and
# from the chat context window.
EMBEDDING_CONTEXT_LENGTH: int = int(os.getenv("EMBEDDING_CONTEXT_LENGTH", "8100"))

# O-314: Standard-Embedding-Nebenläufigkeit auf die Admission-Batch-Kapazität (3)
# begrenzen (bei MAX_CONCURRENCY=4 und CHAT_RESERVE=1), um Redis-Warteschlangen
# und Slot-Blockaden zu verhindern. Env-steuerbar für dedizierte GPU-Hardware.
EMBED_CONCURRENCY: int = int(os.getenv("EMBED_CONCURRENCY", "3"))

# O-071: EMBED_CONCURRENCY parallele Batch-Anfragen an eine CPU-only-Ollama-
# Instanz stauen sich (die intern sequentiell rechnet), reißen den
# EMBED_BATCH_TIMEOUT und fallen in den noch langsameren Einzel-Chunk-
# Fallback -- selbstverschuldete Verlangsamung. GitConnector.sync() erkennt
# CPU-only per ollama_client.is_gpu_accelerated() und drosselt dann auf
# diesen Wert statt EMBED_CONCURRENCY.
EMBED_CONCURRENCY_CPU_ONLY: int = int(os.getenv("EMBED_CONCURRENCY_CPU_ONLY", "2"))
# Wie viele Dokumente Confluence, Jira, Ordner und WebDAV gleichzeitig verarbeiten (Chunking, Embedding, Speichern).
# 0 = automatisch wie bei Git (EMBED_CONCURRENCY, bei CPU-only-Ollama gedrosselt, höchstens die freien Batch-Slots);
# eine Zahl > 0 setzt den Wert fest (weiterhin begrenzt durch die Batch-Slots der Inferenz-Steuerung).
DOC_CONCURRENCY: int = int(os.getenv("DOC_CONCURRENCY", "0"))
