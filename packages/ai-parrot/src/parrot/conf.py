import base64
import os
import sys
from pathlib import Path

from navconfig import BASE_DIR, config
from navconfig.logging import logging

# # disable debug on some libraries:
# logging.getLogger(name='httpcore').setLevel(logging.INFO)
# logging.getLogger(name='httpx').setLevel(logging.INFO)
# logging.getLogger(name='groq').setLevel(logging.INFO)
# logging.getLogger(name='selenium.webdriver').setLevel(logging.WARNING)
# logging.getLogger(name='selenium').setLevel(logging.INFO)
# logging.getLogger(name='matplotlib').setLevel(logging.WARNING)
# logging.getLogger(name='PIL').setLevel(logging.INFO)
logging.getLogger("grpc").setLevel(logging.ERROR)
os.environ["GRPC_VERBOSITY"] = "ERROR"
# Silence botocore/aiobotocore DEBUG noise (hook rewrites, event renames,
# HTTP request dumps). `interfaces/aws.py` does the same but imports later;
# setting it here kills the noise at the earliest possible moment.
logging.getLogger("botocore").setLevel(logging.INFO)
logging.getLogger("aiobotocore").setLevel(logging.INFO)
# aiosqlite logs every connector callable + the full SQL and bind params at
# DEBUG ("executing <function connect.<locals>.connector ...>"), which both
# floods the console and leaks payloads into stdout/CloudWatch. Several call
# sites silence it locally (storage/backends/sqlite.py, knowledge/wiki/cli.py)
# but only once THAT module is imported; the wiki store, graphindex readers
# and memory planes hit aiosqlite without them. conf is imported first by
# everything, so this is the one place the silence is guaranteed.
logging.getLogger("aiosqlite").setLevel(logging.WARNING)
# Silence JAX/XLA compilation diagnostics when the app root logger runs at DEBUG.
logging.getLogger("jax").setLevel(logging.WARNING)
logging.getLogger("jaxlib").setLevel(logging.WARNING)
logging.getLogger("absl").setLevel(logging.WARNING)
# logging.getLogger("weasyprint").setLevel(logging.ERROR)  # Suppress WeasyPrint warnings
# # Suppress tiktoken warnings
# logging.getLogger("tiktoken").setLevel(logging.ERROR)
# logging.getLogger("fontTools").setLevel(logging.ERROR)

# Project Root:
PROJECT_ROOT = BASE_DIR
# Plugins Directory:
PLUGINS_DIR = config.get("PLUGINS_DIR", fallback=BASE_DIR.joinpath("plugins"))
if isinstance(PLUGINS_DIR, str):
    PLUGINS_DIR = Path(PLUGINS_DIR).resolve()
if not PLUGINS_DIR.exists():
    PLUGINS_DIR.mkdir(parents=True, exist_ok=True)

# Static directory
STATIC_DIR = config.get("STATIC_DIR", fallback=BASE_DIR.joinpath("static"))
if isinstance(STATIC_DIR, str):
    STATIC_DIR = Path(STATIC_DIR)

# Output directory (default base for tool-generated files)
OUTPUT_DIR = Path(config.get("OUTPUT_DIR", fallback=BASE_DIR.joinpath("outputs")))
if not OUTPUT_DIR.is_absolute():
    OUTPUT_DIR = BASE_DIR.joinpath(OUTPUT_DIR)
if not OUTPUT_DIR.exists():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# Main Database:
# DB Default (database used for interaction (rw))
DBHOST = config.get("DBHOST", fallback="localhost")
DBUSER = config.get("DBUSER")
DBPWD = config.get("DBPWD")
DBNAME = config.get("DBNAME", fallback="navigator")
DBPORT = config.get("DBPORT", fallback=5432)
if DBUSER:
    _pwd = f":{DBPWD}" if DBPWD else ""
    default_dsn = f"postgres://{DBUSER}{_pwd}@{DBHOST}:{DBPORT}/{DBNAME}"
    async_default_dsn = f"postgresql+asyncpg://{DBUSER}{_pwd}@{DBHOST}:{DBPORT}/{DBNAME}"
    sqlalchemy_url = f"postgresql://{DBUSER}{_pwd}@{DBHOST}:{DBPORT}/{DBNAME}"
else:
    default_dsn = None
    async_default_dsn = None
    sqlalchemy_url = None

# Admin DSN for schema migrations; defaults to the runtime DSN, which is already read/write.
PARROT_ADMIN_DSN = config.get("PARROT_ADMIN_DSN", fallback=default_dsn)

# GraphIndex Postgres DSN used by the live GraphIndex test suites; defaults to the runtime DSN,
# which is read/write. An exported GRAPHINDEX_PG_DSN still takes precedence.
GRAPHINDEX_PG_DSN = config.get("GRAPHINDEX_PG_DSN", fallback=default_dsn)

# Redis:
CACHE_HOST = config.get("CACHE_HOST", fallback="localhost")
CACHE_PORT = config.get("CACHE_PORT", fallback=6379)
CACHE_DB = config.get("CACHEDB", fallback=2)
CACHE_URL = f"redis://{CACHE_HOST}:{CACHE_PORT}/{CACHE_DB}"

REDIS_HOST = config.get("REDIS_HOST", fallback="localhost")
REDIS_PORT = config.get("REDIS_PORT", fallback=6379)
REDIS_DB = config.get("REDIS_DB", fallback=1)
REDIS_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}"


# Environment
ENVIRONMENT = config.get("ENVIRONMENT", fallback="development")
ENABLE_SWAGGER = config.getboolean("ENABLE_SWAGGER", fallback=False)
ENABLE_DASHBOARDS = config.getboolean("ENABLE_DASHBOARDS", fallback=False)
ENABLE_CREWS = config.getboolean("ENABLE_CREWS", fallback=False)
ENABLE_DATABASE_BOTS = config.getboolean("ENABLE_DATABASE_BOTS", fallback=False)
ENABLE_REGISTRY_BOTS = config.getboolean("ENABLE_REGISTRY_BOTS", fallback=True)
# Opt-in DocumentDB persistence for optional features (e.g. Telegram /add_mcp).
# Off by default so a deployment without DocumentDB never blocks on a connect.
USE_DOCUMENTDB = config.getboolean("USE_DOCUMENTDB", fallback=False)
# FEAT-249: enable the Redis structured-output transport (re-broadcasts
# structured outputs from any ai-parrot worker to the AgentChat UI over Redis).
# Renamed from ENABLE_LIVEAVATAR_VOICE (FEAT-243) — operators upgrading must
# rename the env var in their deployment config.
ENABLE_STRUCTURED_OUTPUT_TRANSPORT = config.getboolean("ENABLE_STRUCTURED_OUTPUT_TRANSPORT", fallback=False)
# FEAT-446: SaaS multi-tenant hardening mode. When true, auth/tenant
# resolution paths that otherwise fail open (PBAC init, tenant fallback
# to "global") fail closed instead. Defaults to false to preserve legacy
# single-tenant deployment behavior.
PARROT_SAAS_MODE = config.getboolean("PARROT_SAAS_MODE", fallback=False)

# FEAT-598: default policy directory for the data-plane PBAC guard
# (DataPlanePolicyGuard) built at BotManager startup via
# parrot.auth.pbac.setup_dataplane_guard(). When the directory is missing
# or navigator-auth is not installed, the guard is left unregistered and
# linked A2UI surfaces keep answering 403 (fail-closed).
PARROT_PBAC_POLICY_DIR = config.get("PARROT_PBAC_POLICY_DIR", fallback="policies")

# Bot Model Table Configuration:
PARROT_BOTS_TABLE = config.get("PARROT_BOTS_TABLE", fallback="ai_bots")
PARROT_SCHEMA = config.get("PARROT_SCHEMA", fallback="navigator")


# Planogram images directory
PLANOGRAM_FOLDER = Path(config.get("PLANOGRAM_FOLDER", fallback=BASE_DIR.joinpath("images")))
if not PLANOGRAM_FOLDER.is_absolute():
    PLANOGRAM_FOLDER = BASE_DIR.joinpath(PLANOGRAM_FOLDER)

# ── Ontology Configuration ──
# Base directory for ontology YAML files (base + domains + clients).
ONTOLOGY_DIR = Path(config.get("ONTOLOGY_DIR", fallback=BASE_DIR.joinpath("ontologies")))
if isinstance(ONTOLOGY_DIR, str):
    ONTOLOGY_DIR = Path(ONTOLOGY_DIR).resolve()
if not ONTOLOGY_DIR.exists():
    ONTOLOGY_DIR.mkdir(parents=True, exist_ok=True)

# Base ontology filename — foundational layer all tenants inherit.
ONTOLOGY_BASE_FILE = config.get("ONTOLOGY_BASE_FILE", fallback="base.ontology.yaml")

# Subdirectory for domain-specific ontology extensions.
ONTOLOGY_DOMAINS_DIR = config.get("ONTOLOGY_DOMAINS_DIR", fallback="domains")

# Subdirectory for client-specific ontology overrides.
ONTOLOGY_CLIENTS_DIR = config.get("ONTOLOGY_CLIENTS_DIR", fallback="clients")

# Global on/off switch for ontology-based RAG.
ENABLE_ONTOLOGY_RAG = config.getboolean("ENABLE_ONTOLOGY_RAG", fallback=False)

# ArangoDB database naming template per tenant ({tenant} is replaced at runtime).
ONTOLOGY_DB_TEMPLATE = config.get("ONTOLOGY_DB_TEMPLATE", fallback="{tenant}_ontology")

# PgVector schema naming template per tenant.
ONTOLOGY_PGVECTOR_SCHEMA_TEMPLATE = config.get("ONTOLOGY_PGVECTOR_SCHEMA_TEMPLATE", fallback="{tenant}")

# Redis key prefix for ontology traversal cache.
ONTOLOGY_CACHE_PREFIX = config.get("ONTOLOGY_CACHE_PREFIX", fallback="parrot:ontology")

# TTL for cached pipeline results in seconds (86400 = 24h, aligned with CRON refresh).
ONTOLOGY_CACHE_TTL = config.getint("ONTOLOGY_CACHE_TTL", fallback=86400)

# Maximum depth for dynamic AQL traversals generated by the LLM (security guardrail).
ONTOLOGY_MAX_TRAVERSAL_DEPTH = config.getint("ONTOLOGY_MAX_TRAVERSAL_DEPTH", fallback=4)

# LLM model for dynamic AQL generation and intent detection.
ONTOLOGY_AQL_MODEL = config.get("ONTOLOGY_AQL_MODEL", fallback="gemini-3.8-flash")

# Directory for review queue JSON files (ambiguous relation matches).
# Defaults to {ONTOLOGY_DIR}/review/ at runtime when None.
ONTOLOGY_REVIEW_DIR = config.get("ONTOLOGY_REVIEW_DIR", fallback=None)
if ONTOLOGY_REVIEW_DIR is not None:
    ONTOLOGY_REVIEW_DIR = Path(ONTOLOGY_REVIEW_DIR).resolve()

# AgentStudio meta-agent (FEAT-467 TASK-2521): which LLM provider drives
# AgentStudioAgent (``STUDIO_AGENT_LLM``: ``anthropic`` (default), ``google``,
# or any key registered in ``parrot.clients.factory.SUPPORTED_CLIENTS``) and
# which model it uses (``STUDIO_AGENT_MODEL``). When the model is unset the
# provider's own default applies (``anthropic`` -> ``claude-opus-5``,
# ``google`` -> ``gemini-3.6-flash``) — a Claude model is never sent to
# another provider. Per-user BYOK override (when a stored key for the
# configured provider exists) takes precedence at instance build time — see
# parrot/bots/studio/agent.py.
STUDIO_AGENT_LLM = config.get("STUDIO_AGENT_LLM", fallback="anthropic")
STUDIO_AGENT_MODEL = config.get("STUDIO_AGENT_MODEL", fallback=None)

# Agents Directory
AGENTS_DIR = config.get("AGENTS_DIR", fallback=BASE_DIR.joinpath("agents"))
if isinstance(AGENTS_DIR, str):
    AGENTS_DIR = Path(AGENTS_DIR).resolve()
if not AGENTS_DIR.exists():
    AGENTS_DIR.mkdir(parents=True, exist_ok=True)

SKILL_MAX_TOKENS: int = config.getint("SKILL_MAX_TOKENS", fallback=1500)

# Add AGENTS_DIR to sys.path for direct imports (e.g., from agents.troc import ...)
# Remove if already present to avoid duplicates, then insert at position 0
# This ensures AGENTS_DIR takes precedence over PLUGINS_DIR even if plugins/__init__.py
# has already inserted PLUGINS_DIR at position 0
agents_dir_str = str(AGENTS_DIR)
if agents_dir_str in sys.path:
    sys.path.remove(agents_dir_str)
sys.path.insert(0, agents_dir_str)


# MCP Server Directory:
MCP_SERVER_DIR = config.get("MCP_SERVER_DIR", fallback=BASE_DIR.joinpath("mcp_servers"))
if isinstance(MCP_SERVER_DIR, str):
    MCP_SERVER_DIR = Path(MCP_SERVER_DIR).resolve()
if not MCP_SERVER_DIR.exists():
    MCP_SERVER_DIR.mkdir(parents=True, exist_ok=True)

# Prompt caching default (FEAT-181). Bots that do not pass ``prompt_caching`` use this value;
# set PROMPT_CACHING_ENABLED=false to turn provider-side prompt caching off process-wide.
PROMPT_CACHING_ENABLED = config.getboolean("PROMPT_CACHING_ENABLED", fallback=True)

# Agent Context Directory (FEAT-181: per-agent context files for prompt caching)
# Each agent can have a Markdown context file at <AGENT_CONTEXT_DIR>/<agent_id>.md.
# AgentContextLoader reads and mtime-caches these files for injection into the
# CONFIGURE-phase prompt layer when prompt_caching=True.
# NOTE: The directory is NOT created here at import time to avoid side effects in
# read-only container filesystems and test environments. Creation is deferred to
# load_agent_context() in parrot/bots/prompts/agent_context.py.
AGENT_CONTEXT_DIR = config.get("AGENT_CONTEXT_DIR", fallback=BASE_DIR.joinpath("agent_context"))
if isinstance(AGENT_CONTEXT_DIR, str):
    AGENT_CONTEXT_DIR = Path(AGENT_CONTEXT_DIR).resolve()

# Docker file location (for generated docker-compose files, Dockerfiles, etc.)
DOCKER_FILE_LOCATION = config.get("DOCKER_FILE_LOCATION", fallback=BASE_DIR.joinpath("docker"))
if isinstance(DOCKER_FILE_LOCATION, str):
    DOCKER_FILE_LOCATION = Path(DOCKER_FILE_LOCATION).resolve()

# Per-bot cleanup timeout in seconds (FEAT-114 — bot-cleanup-lifecycle).
# Each bot's cleanup() coroutine is bounded by this value during aiohttp
# on_cleanup. A timeout is logged as a warning and does not block others.
BOT_CLEANUP_TIMEOUT = config.getint("BOT_CLEANUP_TIMEOUT", fallback=20)

# AgentTalk scoped agent instances (FEAT-969): one instance per (tenant, agent, user, session).
AGENT_TALK_SCOPED_AGENTS = config.getboolean("AGENT_TALK_SCOPED_AGENTS", fallback=True)
AGENT_TALK_SCOPED_IDLE_TTL = config.getint("AGENT_TALK_SCOPED_IDLE_TTL", fallback=1800)
AGENT_TALK_SCOPED_MAX_PER_USER = config.getint("AGENT_TALK_SCOPED_MAX_PER_USER", fallback=8)

# MCP Server defaults
MCP_SERVER_TRANSPORT = config.get("MCP_SERVER_TRANSPORT", fallback="http")
MCP_SERVER_HOST = config.get("MCP_SERVER_HOST", fallback="127.0.0.1")
MCP_SERVER_PORT = config.getint("MCP_SERVER_PORT", fallback=9090)
MCP_SERVER_NAME = config.get("MCP_SERVER_NAME", fallback="ai-parrot-tools")
MCP_SERVER_DESCRIPTION = config.get("MCP_SERVER_DESCRIPTION", fallback="AI-Parrot MCP Tooling")
MCP_SERVER_LOG_LEVEL = config.get("MCP_SERVER_LOG_LEVEL", fallback="INFO")

# Default tools that should be started with the MCP server
MCP_STARTED_TOOLS = {
    # 'MSTeamsToolkit': 'parrot.tools.msteams',
    # 'PDFPrintTool': 'parrot.tools.pdfprint',
    "JiraToolkit": "parrot.tools.jiratoolkit",
}

# Agents-Bots Prompt directory:
AGENTS_BOTS_PROMPT_DIR = config.get("AGENTS_BOTS_PROMPT_DIR", fallback=AGENTS_DIR.joinpath("prompts"))
if isinstance(AGENTS_BOTS_PROMPT_DIR, str):
    AGENTS_BOTS_PROMPT_DIR = Path(AGENTS_BOTS_PROMPT_DIR).resolve()
if not AGENTS_BOTS_PROMPT_DIR.exists():
    AGENTS_BOTS_PROMPT_DIR.mkdir(parents=True, exist_ok=True)

# LLM Model
# Opt-in global default for per-component LLM selection (FEAT-796), "provider:model".
# Unset -> each component keeps its builtin default. Independent of LLM_MODEL below.
DEFAULT_LLM: str | None = config.get("DEFAULT_LLM", fallback=None)


## MILVUS DB ##:
MILVUS_HOST = config.get("MILVUS_HOST", fallback="localhost")
MILVUS_PROTOCOL = config.get("MILVUS_PROTOCOL", fallback="http")
MILVUS_PORT = config.get("MILVUS_PORT", fallback=19530)
MILVUS_URL = config.get("MILVUS_URL")
MILVUS_TOKEN = config.get("MILVUS_TOKEN")
MILVUS_USER = config.get("MILVUS_USER")
MILVUS_PASSWORD = config.get("MILVUS_PASSWORD")
MILVUS_SECURE = config.getboolean("MILVUS_SECURE", fallback=False)
MILVUS_SERVER_NAME = config.get("MILVUS_SERVER_NAME")
MILVUS_CA_CERT = config.get("MILVUS_CA_CERT", fallback=None)
MILVUS_SERVER_CERT = config.get("MILVUS_SERVER_CERT", fallback=None)
MILVUS_SERVER_KEY = config.get("MILVUS_SERVER_KEY", fallback=None)
MILVUS_USE_TLSv2 = config.getboolean("MILVUS_USE_TLSv2", fallback=False)

# Postgres Database:
DBHOST = config.get("DBHOST", fallback="localhost")
DBUSER = config.get("DBUSER")
DBPWD = config.get("DBPWD")
DBNAME = config.get("DBNAME", fallback="navigator")
DBPORT = config.get("DBPORT", fallback=5432)
# sqlalchemy+asyncpg connector:
if DBUSER:
    default_sqlalchemy_pg = f"postgresql+asyncpg://{DBUSER}:{DBPWD}@{DBHOST}:{DBPORT}/{DBNAME}"
else:
    default_sqlalchemy_pg = None

PG_USER = config.get("PG_USER", fallback=DBUSER)
PG_PWD = config.get("PG_PWD", fallback=DBPWD)
PG_HOST = config.get("PG_HOST", fallback=DBHOST)
PG_PORT = config.get("PG_PORT", fallback=DBPORT)
PG_DATABASE = config.get("PG_DATABASE", fallback=DBNAME)

# asyncpg url for sqlalchemy:
if PG_USER:
    asyncpg_sqlalchemy_url = f"postgresql+asyncpg://{PG_USER}:{PG_PWD}@{PG_HOST}:{PG_PORT}/{PG_DATABASE}"
else:
    asyncpg_sqlalchemy_url = None

# ScyllaDB Database:
SCYLLADB_DRIVER = config.get("SCYLLADB_DRIVER", fallback="scylladb")
SCYLLADB_HOST = config.get("SCYLLADB_HOST", fallback="localhost")
SCYLLADB_PORT = config.getint("SCYLLADB_PORT", fallback=9042)
SCYLLADB_USERNAME = config.get("SCYLLADB_USERNAME", fallback="navigator")
SCYLLADB_PASSWORD = config.get("SCYLLADB_PASSWORD", fallback="navigator")
SCYLLADB_KEYSPACE = config.get("SCYLLADB_KEYSPACE", fallback="navigator")


# BigQuery Configuration:
BIGQUERY_CREDENTIALS = config.get("BIGQUERY_CREDENTIALS")
BIGQUERY_PROJECT_ID = config.get("BIGQUERY_PROJECT_ID", fallback="navigator")
BIGQUERY_DATASET = config.get("BIGQUERY_DATASET", fallback="navigator")

# Redis History Configuration:
REDIS_HOST = config.get("REDIS_HOST", fallback="localhost")
REDIS_PORT = config.get("REDIS_PORT", fallback=6379)
REDIS_DB = config.get("REDIS_DB", fallback=1)
REDIS_URL = config.get("REDIS_URL", fallback=f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DB}")

# Crew/flow execution result storage (FEAT-147)
CREW_RESULT_STORAGE = config.get("CREW_RESULT_STORAGE", fallback=None)  # FEAT-878: None → follows PARROT_USER_STORE
CREW_RESULT_STORAGE_PG_DSN = config.get("CREW_RESULT_STORAGE_PG_DSN", fallback=default_dsn)
CREW_RESULT_STORAGE_REDIS_URL = config.get("CREW_RESULT_STORAGE_REDIS_URL", fallback=REDIS_URL)
CREW_RESULT_STORAGE_REDIS_TTL = int(config.get("CREW_RESULT_STORAGE_REDIS_TTL", fallback=604800))

# Crew definition storage (FEAT-860)
CREW_DEFINITION_STORAGE = config.get("CREW_DEFINITION_STORAGE", fallback="redis")
CREW_DEFINITION_PG_DSN = config.get("CREW_DEFINITION_PG_DSN", fallback=default_dsn)
CREW_DEFINITION_MIGRATION = config.getboolean("CREW_DEFINITION_MIGRATION", fallback=False)

# AgentsFlow state checkpointing (FEAT-399)
FLOW_CHECKPOINT_STORE = config.get("FLOW_CHECKPOINT_STORE", fallback="redis")
FLOW_CHECKPOINT_DURABLE_STORE = config.get("FLOW_CHECKPOINT_DURABLE_STORE", fallback=None)
FLOW_CHECKPOINT_REDIS_TTL = int(config.get("FLOW_CHECKPOINT_REDIS_TTL", fallback=86400))
FLOW_CHECKPOINT_HISTORY = int(config.get("FLOW_CHECKPOINT_HISTORY", fallback=10))
FLOW_CHECKPOINT_SHUTDOWN_DEADLINE = int(config.get("FLOW_CHECKPOINT_SHUTDOWN_DEADLINE", fallback=15))
FLOW_CHECKPOINT_LEASE_TTL = int(config.get("FLOW_CHECKPOINT_LEASE_TTL", fallback=60))

# FEAT-886: True only when the operator set REDIS_HISTORY_URL themselves. Captured BEFORE the host/port default
# below is synthesized; REDIS_HISTORY_URL is the operator value when explicit, else the synthesized URL.
_explicit_history_url = str(config.get("REDIS_HISTORY_URL", fallback="") or "").strip()
REDIS_HISTORY_EXPLICIT: bool = bool(_explicit_history_url)
REDIS_HISTORY_DB = config.get("REDIS_HISTORY_DB", fallback=3)
REDIS_HISTORY_URL = _explicit_history_url or f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_HISTORY_DB}"
REDIS_SERVICES_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/4"
REDIS_DATASET_DB = config.get("REDIS_DATASET_DB", fallback=3)
REDIS_DATASET_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/{REDIS_DATASET_DB}"

# FEAT-886: hot-tier (ChatStorage Redis) history TTL in hours. 0 disables the TTL.
CHAT_HOT_TTL_HOURS = int(config.get("CHAT_HOT_TTL_HOURS", fallback=48))


def resolve_cert(crt):
    cert = Path(crt)
    if not cert.is_absolute():
        cert = BASE_DIR.joinpath(cert)
    else:
        cert.resolve()
    return cert


if MILVUS_SERVER_CERT:
    MILVUS_SERVER_CERT = str(resolve_cert(MILVUS_SERVER_CERT))
if MILVUS_CA_CERT:
    MILVUS_CA_CERT = str(resolve_cert(MILVUS_CA_CERT))
if MILVUS_SERVER_KEY:
    MILVUS_SERVER_KEY = str(resolve_cert(MILVUS_SERVER_KEY))

# QDRANT:
QDRANT_PROTOCOL = config.get("QDRANT_PROTOCOL", fallback="http")
QDRANT_HOST = config.get("QDRANT_HOST", fallback="localhost")
QDRANT_PORT = config.get("QDRANT_PORT", fallback=6333)
QDRANT_USE_HTTPS = config.getboolean("QDRANT_USE_HTTPS", fallback=False)
QDRANT_URL = config.get("QDRANT_URL")
# QDRANT Connection Type: server or cloud
QDRANT_CONN_TYPE = config.get("QDRANT_CONN_TYPE", fallback="server")

# ChromaDB:
CHROMADB_HOST = config.get("CHROMADB_HOST", fallback="localhost")
CHROMADB_PORT = config.get("CHROMADB_PORT", fallback=8000)

# Embedding Device:
EMBEDDING_DEVICE = config.get("EMBEDDING_DEVICE", fallback="cpu")
EMBEDDING_DEFAULT_MODEL = config.get("EMBEDDING_DEFAULT_MODEL", fallback="sentence-transformers/all-mpnet-base-v2")
EMBEDDING_REGISTRY_MAX_MODELS = int(os.getenv("EMBEDDING_REGISTRY_MAX_MODELS", "10"))
KB_DEFAULT_MODEL = config.get("KB_DEFAULT_MODEL", fallback="sentence-transformers/paraphrase-MiniLM-L3-v2")
HUGGINGFACE_EMBEDDING_CACHE_DIR = config.get(
    "HUGGINGFACE_EMBEDDING_CACHE_DIR", fallback=BASE_DIR.joinpath("model_cache", "huggingface")
)
# Propagate the app-level cache dir to the *standard* HuggingFace env var so
# the whole HF stack (huggingface_hub, transformers, sentence-transformers)
# downloads into this directory — not only the `cache_folder` kwarg we pass to
# SentenceTransformer. Without this, hub snapshots land in the user's default
# ~/.cache/huggingface/hub regardless of HUGGINGFACE_EMBEDDING_CACHE_DIR.
#
# IMPORTANT: huggingface_hub freezes HF_HUB_CACHE at import time, so this MUST
# run before any HF library is imported. conf.py loads early enough to satisfy
# that. `setdefault` lets an explicitly-set HF_HOME in the environment win.
os.environ.setdefault("HF_HOME", str(HUGGINGFACE_EMBEDDING_CACHE_DIR))
# Kill switch of the prompt-injection detection, for deployments that do not need
# it. `false` turns it off everywhere and wins over the per-bot settings: the
# default guardrail, the ones requested by name, preset or instance, and the
# PageIndex import scan. No classifier is loaded. To turn it off for one bot
# only, use `injection_detection=False`.
PARROT_INJECTION_DETECTION_ENABLED = config.getboolean("PARROT_INJECTION_DETECTION_ENABLED", fallback=True)
# Prompt-injection classifier: flat directory holding `model.onnx`, its external
# weights (memory-mapped, so they do not inflate the process heap) and the
# tokenizer. Always set: when it does not exist yet, the guardrail fills it from
# the cached Hugging Face snapshot. One default directory per model.
PARROT_INJECTION_ONNX_MODEL = (
    config.get("PARROT_INJECTION_ONNX_MODEL") or "patronus-studio/wolf-defender-prompt-injection-small"
)
PARROT_INJECTION_ONNX_DIR = Path(
    config.get("PARROT_INJECTION_ONNX_DIR")
    or BASE_DIR.joinpath("model_cache", "onnx", PARROT_INJECTION_ONNX_MODEL.replace("/", "--"))
)
# Encoder of the skill registries (search and per-question skill routing).
SKILL_EMBEDDING_MODEL = config.get("SKILL_EMBEDDING_MODEL") or "sentence-transformers/all-mpnet-base-v2"
# Python REPL worker processes. Every chat session owns a pool, so these are
# PER SESSION: one bound worker plus the prewarmed spares, ~240 MB each.
# Spares only speed up the restart after a crash or a timeout kill.
PYTHON_REPL_MAX_WORKERS = config.getint("PYTHON_REPL_MAX_WORKERS", fallback=0)  # 0 = auto
PYTHON_REPL_PREWARM_WORKERS = config.getint("PYTHON_REPL_PREWARM_WORKERS", fallback=2)
PYTHON_REPL_IDLE_TTL_SECONDS = config.getint("PYTHON_REPL_IDLE_TTL_SECONDS", fallback=1800)
#: FEAT-1046: "turn" (private pool per turn, default) or "agent" (registry-shared, opt-in per agent).
PYTHON_REPL_POOL_SCOPE = config.get("PYTHON_REPL_POOL_SCOPE", fallback="turn")
HUGGINGFACEHUB_API_TOKEN = config.get("HUGGINGFACEHUB_API_TOKEN")
MAX_VRAM_AVAILABLE = config.get("MAX_VRAM_AVAILABLE", fallback=20000)
RAM_AVAILABLE = config.get("RAM_AVAILABLE", fallback=819200)
CUDA_DEFAULT_DEVICE = config.get("CUDA_DEFAULT_DEVICE", fallback="cpu")
CUDA_DEFAULT_DEVICE_NUMBER = config.getint("CUDA_DEFAULT_DEVICE_NUMBER", fallback=0)
MAX_BATCH_SIZE = config.get("MAX_BATCH_SIZE", fallback=2048)

# Enable Teams Bot:
ENABLE_AZURE_BOT = config.getboolean("ENABLE_AZURE_BOT", fallback=True)

## Google Services:
GOOGLE_API_KEY = config.get("GOOGLE_API_KEY")
# Default Google credential for crews built by the AgentCrew HTTP handlers
# (FEAT-575). Unset -> crew Google clients fall back to GOOGLE_API_KEY.
CREW_AI_KEY = config.get("CREW_AI_KEY")
### Google Service Credentials:
GA_SERVICE_ACCOUNT_NAME = config.get("GA_SERVICE_ACCOUNT_NAME", fallback="google.json")
GA_SERVICE_PATH = config.get("GA_SERVICE_PATH", fallback="env/google/")
if isinstance(GA_SERVICE_PATH, str):
    GA_SERVICE_PATH = Path(GA_SERVICE_PATH)

GOOGLE_TTS_SERVICE = config.get("GOOGLE_TTS_SERVICE", fallback=GA_SERVICE_PATH.joinpath("tts-service.json"))
if isinstance(GOOGLE_TTS_SERVICE, str):
    GOOGLE_TTS_SERVICE = Path(GOOGLE_TTS_SERVICE)
if not GOOGLE_TTS_SERVICE.is_absolute():
    GOOGLE_TTS_SERVICE = BASE_DIR.joinpath(GOOGLE_TTS_SERVICE)
if not GOOGLE_TTS_SERVICE.exists():
    GOOGLE_TTS_SERVICE = None

# BASE STATIC:
BASE_STATIC_URL = config.get("BASE_STATIC_URL", fallback="http://localhost:5000/static")

# Google SerpAPI:
SERPAPI_API_KEY = config.get("SERPAPI_API_KEY")

# Groq API Key:
GROQ_API_KEY = config.get("GROQ_API_KEY")
DEFAULT_GROQ_MODEL = config.get("DEFAULT_GROQ_MODEL", fallback="openai/gpt-oss-120b")

# Ethical Principle:
ETHICAL_PRINCIPLE = config.get(
    "ETHICAL_PRINCIPLE", fallback="The model should only talk about ethical and legal things."
)

# Embedding Configuration:

# VERTEX
VERTEX_PROJECT_ID = config.get("VERTEX_PROJECT_ID")
VERTEX_REGION = config.get("VERTEX_REGION")

# OpenAI:
OPENAI_API_KEY = config.get("OPENAI_API_KEY")
OPENAI_ORGANIZATION = config.get("OPENAI_ORGANIZATION")

## HTTPClioent
HTTPCLIENT_MAX_SEMAPHORE = config.getint("HTTPCLIENT_MAX_SEMAPHORE", fallback=5)
HTTPCLIENT_MAX_WORKERS = config.getint("HTTPCLIENT_MAX_WORKERS", fallback=1)

## Google API:
GOOGLE_API_KEY = config.get("GOOGLE_API_KEY")
GOOGLE_SEARCH_API_KEY = config.get("GOOGLE_SEARCH_API_KEY")
GOOGLE_SEARCH_ENGINE_ID = config.get("GOOGLE_SEARCH_ENGINE_ID")
GOOGLE_PLACES_API_KEY = config.get("GOOGLE_PLACES_API_KEY")
GOOGLE_CREDENTIALS_FILE = Path(
    config.get("GOOGLE_CREDENTIALS_FILE", fallback=BASE_DIR.joinpath("env", "google", "key.json"))
)

## LLM default config:
# FEAT-523 (TASK-2841): GoogleModel relocated out of parrot.models.google.
# Spec §3 Module 2 / Integration Points already prescribes this exact line's
# end state (literal fallback, no GoogleModel import) — applied here instead
# of deferring to TASK-2846 because `parrot.clients.google` (and any
# submodule under it) cannot be imported from conf.py without a circular
# import: parrot.clients.base -> parrot.memory -> parrot.tools ->
# parrot.plugins -> parrot.conf -> parrot.clients.google.__init__ ->
# parrot.clients.google.client -> parrot.clients.base (still mid-import).
# "gemini-3.6-flash" is GoogleModel.GEMINI_FLASH_LATEST.value, verified
# byte-identical in parrot/clients/google/models.py.
DEFAULT_LLM_MODEL = config.get("LLM_MODEL", fallback="gemini-3.6-flash")
DEFAULT_LLM_TEMPERATURE = config.get("LLM_TEMPERATURE", fallback=0.1)

"""
Amazon AWS Credentials
"""
aws_region = config.get("AWS_REGION", fallback="us-east-1")
aws_bucket = config.get("AWS_BUCKET", fallback="static-files")
aws_key = config.get("AWS_KEY")
aws_secret = config.get("AWS_SECRET")

AWS_ACCESS_KEY = config.get("AWS_ACCESS_KEY", fallback=aws_key)
AWS_SECRET_KEY = config.get("AWS_SECRET_KEY", fallback=aws_secret)
AWS_REGION_NAME = config.get("AWS_REGION_NAME", fallback=aws_region)
AWS_DEFAULT_CLOUDWATCH_LOG_GROUP = config.get("AWS_DEFAULT_CLOUDWATCH_LOG_GROUP", fallback="/parrot/logs")
# ── Anthropic Bedrock-specific AWS settings ────────────────────────────────
# FEAT-232: Anthropic AWS Bedrock / AWS-workspace extras.
# AWS_SESSION_TOKEN — optional STS session token for temporary credentials.
# ANTHROPIC_AWS_WORKSPACE_ID — Claude-on-AWS workspace ID (SDK param: workspace_id).
# BEDROCK_AWS_REGION — Bedrock-specific region; avoids polluting from general
#   AWS_REGION_NAME used by other services (e.g., DynamoDB in eu-west-1).
#   When unset, boto3 resolves the region via instance-metadata / env chain.
AWS_SESSION_TOKEN = config.get("AWS_SESSION_TOKEN", fallback=None)
ANTHROPIC_AWS_WORKSPACE_ID = config.get("ANTHROPIC_AWS_WORKSPACE_ID", fallback=None)
# ANTHROPIC_AWS_API_KEY — the Claude-on-AWS workspace API key. This is a
# DIFFERENT credential from ANTHROPIC_API_KEY (the direct api.anthropic.com
# key): a workspace is billed and scoped through AWS, and the direct key is
# not valid against it. AsyncAnthropicAWS takes it as ``api_key``.
ANTHROPIC_AWS_API_KEY = config.get("ANTHROPIC_AWS_API_KEY", fallback=None)
BEDROCK_AWS_REGION = config.get("BEDROCK_AWS_REGION", fallback=None)
#: Bedrock API key (bearer token). When set, the Anthropic ``bedrock`` backend authenticates with it instead of
#: AWS access keys, so S3-style AWS_KEY/AWS_SECRET in the same env do not collide with it.
AWS_BEARER_TOKEN_BEDROCK = config.get("AWS_BEARER_TOKEN_BEDROCK", fallback=None)
# Bedrock API key (bearer token, prefix "ABSK...") for NovaClient/
# BedrockConverseBase — a dedicated, scoped alternative to the generic
# AWS_ACCESS_KEY/AWS_SECRET_KEY IAM keypair (see BedrockConverseBase.__init__).
AWS_NOVA_API_KEY = config.get("AWS_NOVA_API_KEY", fallback=None)
# FEAT-407: Amazon Bedrock Mantle (OpenAI-compatible API) settings.
# BEDROCK_MANTLE_API_KEY — dedicated bearer key for BedrockMantleClient;
#   falls back to AWS_NOVA_API_KEY above when unset (see mantle.py).
# BEDROCK_MANTLE_BASE_URL — explicit override for the Mantle endpoint;
#   when unset, the base URL is constructed from the resolved region.
BEDROCK_MANTLE_API_KEY = config.get("BEDROCK_MANTLE_API_KEY", fallback=None)
BEDROCK_MANTLE_BASE_URL = config.get("BEDROCK_MANTLE_BASE_URL", fallback=None)
AWS_NOVA_REGION = config.get("AWS_NOVA_REGION", fallback=None)
# Dedicated Bedrock SigV4 credentials — the "bedrock" profile in
# AWS_CREDENTIALS, isolated from S3/DynamoDB/monitoring keys.
AWS_BEDROCK_KEY_ID = config.get("AWS_BEDROCK_KEY_ID", fallback=None)
AWS_BEDROCK_SECRET_KEY = config.get("AWS_BEDROCK_SECRET_KEY", fallback=None)
AWS_BEDROCK_REGION = config.get("AWS_BEDROCK_REGION", fallback=BEDROCK_AWS_REGION or AWS_NOVA_REGION or "us-east-2")

# Backend (DynamoDB) credentials — kept separate from the general AWS_ACCESS_KEY/
# AWS_SECRET_KEY so that the conversations/artifacts backend can run against a
# different AWS account/role than S3 and other services. See storage backend
# factory for the resolution order.
BACKEND_AWS_ACCESS_KEY = config.get("BACKEND_AWS_ACCESS_KEY", fallback=None)
BACKEND_AWS_SECRET_KEY = config.get("BACKEND_AWS_SECRET_KEY", fallback=None)
BACKEND_AWS_REGION = config.get("BACKEND_AWS_REGION", fallback=aws_region)

AWS_CREDENTIALS = {
    "default": {
        "use_credentials": config.get("aws_credentials", fallback=False),
        "aws_key": aws_key,
        "aws_secret": aws_secret,
        "region_name": aws_region,
        "bucket_name": aws_bucket,
    },
    "monitoring": {
        "use_credentials": config.get("aws_monitor_credentials", fallback=True),
        "aws_key": AWS_ACCESS_KEY,
        "aws_secret": AWS_SECRET_KEY,
        "region_name": AWS_REGION_NAME,
    },
    "cloudwatch": {
        "use_credentials": True,
        "aws_key": config.get("AWS_CLOUDWATCH_KEY"),
        "aws_secret": config.get("AWS_CLOUDWATCH_SECRET"),
        "region_name": config.get("AWS_CLOUDWATCH_REGION", fallback="us-east-1"),
    },
    "backend": {
        "use_credentials": bool(BACKEND_AWS_ACCESS_KEY and BACKEND_AWS_SECRET_KEY),
        "aws_key": BACKEND_AWS_ACCESS_KEY,
        "aws_secret": BACKEND_AWS_SECRET_KEY,
        "region_name": BACKEND_AWS_REGION,
    },
    "security": {
        "use_credentials": True,
        "aws_key": config.get("AWS_ACCESS_SECURITY_KEY_ID"),
        "aws_secret": config.get("AWS_SECRET_SECURITY_KEY"),
        "region_name": config.get("AWS_ACCESS_SECURITY_REGION", fallback="us-east-2"),
    },
    "security_bucket": {
        "use_credentials": True,
        "aws_key": config.get("AWS_ACCESS_SECURITY_KEY_ID"),
        "aws_secret": config.get("AWS_SECRET_SECURITY_KEY"),
        "region_name": config.get("AWS_SECURITY_REGION", fallback="us-east-2"),
        "bucket_name": config.get("AWS_SECURITY_BUCKET_NAME"),
    },
    "nova_sonic": {
        "use_credentials": True,
        "aws_key": config.get("AWS_NOVA_SONIC_KEY_ID"),
        "aws_secret": config.get("AWS_NOVA_SONIC_SECRET_KEY"),
        "region_name": config.get("AWS_NOVA_SONIC_REGION", fallback="us-east-1"),
    },
    "bedrock": {
        "use_credentials": bool(AWS_BEDROCK_KEY_ID and AWS_BEDROCK_SECRET_KEY),
        "aws_key": AWS_BEDROCK_KEY_ID,
        "aws_secret": AWS_BEDROCK_SECRET_KEY,
        "aws_bearer_token": AWS_NOVA_API_KEY,
        "region_name": AWS_BEDROCK_REGION,
    },
}

"""
DynamoDB & S3 Artifact Configuration (FEAT-103)
"""
DYNAMODB_CONVERSATIONS_TABLE = config.get("DYNAMODB_CONVERSATIONS_TABLE", fallback="parrot-conversations")
DYNAMODB_ARTIFACTS_TABLE = config.get("DYNAMODB_ARTIFACTS_TABLE", fallback="parrot-artifacts")
DYNAMODB_REGION = config.get("DYNAMODB_REGION", fallback=BACKEND_AWS_REGION)
DYNAMODB_ENDPOINT_URL = config.get("DYNAMODB_ENDPOINT_URL", fallback=None)
# Optional: name a profile in AWS_CREDENTIALS to use for DynamoDB. When unset,
# the backend factory falls back to BACKEND_AWS_* env vars, then to boto3's
# default credential chain (IAM role / ~/.aws/credentials).
DYNAMODB_AWS_PROFILE = config.get("DYNAMODB_AWS_PROFILE", fallback=None)
S3_ARTIFACT_BUCKET = config.get("S3_ARTIFACT_BUCKET", fallback=aws_bucket)

# --- Pluggable Storage Backends (FEAT-116) ---
# Default: sqlite — zero-dependency, works without AWS credentials or Docker.
# AWS production deployments must explicitly set PARROT_STORAGE_BACKEND=dynamodb.
_parrot_home_default = str(Path.home() / ".parrot")
PARROT_STORAGE_BACKEND = config.get("PARROT_STORAGE_BACKEND", fallback="sqlite")
PARROT_SQLITE_PATH = config.get(
    "PARROT_SQLITE_PATH",
    fallback=str(Path(_parrot_home_default) / "parrot.db"),
)
PARROT_POSTGRES_DSN = config.get("PARROT_POSTGRES_DSN", fallback=None)
PARROT_MONGODB_DSN = config.get("PARROT_MONGODB_DSN", fallback=None)
PARROT_OVERFLOW_STORE = config.get("PARROT_OVERFLOW_STORE", fallback=None)
PARROT_OVERFLOW_BUCKET = config.get("PARROT_OVERFLOW_BUCKET", fallback=None)
PARROT_OVERFLOW_LOCAL_PATH = config.get(
    "PARROT_OVERFLOW_LOCAL_PATH",
    fallback=str(Path(_parrot_home_default) / "artifacts"),
)
PARROT_STORAGE_METRICS = config.get("PARROT_STORAGE_METRICS", fallback=None)

# --- Durable conversation memory: turn bus (FEAT-886 M10) ---
# Redis Streams bus that carries conversation.turn.completed to ChatStorage. Separate from the
# observability fan-out bus. The outbox directory is REQUIRED (writable; one SQLite file per pod/pid).
# PARROT_TURN_BUS_CHANNEL_PREFIX is the Redis STREAM prefix (a Streams EventBus ignores channel_prefix).
# PARROT_TURN_BUS_DLQ_DSN is optional: without it, exhausted envelopes are retained as dead letters in a
# local SQLite store next to the outbox (never dropped).
PARROT_TURN_BUS_REDIS_URL = config.get("PARROT_TURN_BUS_REDIS_URL", fallback=None)
PARROT_TURN_BUS_OUTBOX_DIR = config.get("PARROT_TURN_BUS_OUTBOX_DIR", fallback=None)
PARROT_TURN_BUS_CHANNEL_PREFIX = config.get("PARROT_TURN_BUS_CHANNEL_PREFIX", fallback="parrot:turns:")
PARROT_TURN_BUS_DLQ_DSN = config.get("PARROT_TURN_BUS_DLQ_DSN", fallback=None)

## Tools:
OPENWEATHER_APPID = config.get("OPENWEATHER_APPID")

# NOTIFICATIONS:
TEAMS_NOTIFY_TENANT_ID = config.get("TEAMS_NOTIFY_TENANT_ID")
TEAMS_NOTIFY_CLIENT_ID = config.get("TEAMS_NOTIFY_CLIENT_ID")
TEAMS_NOTIFY_CLIENT_SECRET = config.get("TEAMS_NOTIFY_CLIENT_SECRET")
TEAMS_NOTIFY_USERNAME = config.get("TEAMS_NOTIFY_USERNAME")
TEAMS_NOTIFY_PASSWORD = config.get("TEAMS_NOTIFY_PASSWORD")
MS_TEAMS_DEFAULT_TEAMS_ID = config.get("MS_TEAMS_DEFAULT_TEAMS_ID")
MS_TEAMS_DEFAULT_CHANNEL_ID = config.get("MS_TEAMS_DEFAULT_CHANNEL_ID")

## MS Teams Toolkit:
MS_TEAMS_CLIENT_SECRET = config.get("MS_TEAMS_CLIENT_SECRET")
MS_TEAMS_CLIENT_ID = config.get("MS_TEAMS_CLIENT_ID")
MS_TEAMS_TENANT_ID = config.get("MS_TEAMS_TENANT_ID")
MS_TEAMS_USERNAME = config.get("TEAMS_NOTIFY_USERNAME")
MS_TEAMS_PASSWORD = config.get("TEAMS_NOTIFY_PASSWORD")

## Office 365:
O365_CLIENT_ID = config.get("O365_CLIENT_ID")
O365_CLIENT_SECRET = config.get("O365_CLIENT_SECRET")
O365_TENANT_ID = config.get("O365_TENANT_ID")
# Delegated OAuth2 (3LO) for the Office365Toolkit / OperatorAgent flow.
O365_REDIRECT_URI = config.get(
    "O365_REDIRECT_URI",
    fallback="http://localhost:5000/api/auth/oauth2/o365/callback",
)
OAUTH2_REDIS_URL = config.get(
    "OAUTH2_REDIS_URL",
    fallback="redis://localhost:6379/4",
)

# Sharepoint:
SHAREPOINT_APP_ID = config.get("SHAREPOINT_APP_ID")
SHAREPOINT_APP_SECRET = config.get("SHAREPOINT_APP_SECRET")
SHAREPOINT_TENANT_ID = config.get("SHAREPOINT_TENANT_ID")
SHAREPOINT_TENANT_NAME = config.get("SHAREPOINT_TENANT_NAME")
SHAREPOINT_SITE_ID = config.get("SHAREPOINT_SITE_ID")
SHAREPOINT_DEFAULT_HOST = config.get("SHAREPOINT_DEFAULT_HOST")

# Employee Hierarchy Configuration:
EMPLOYEES_TABLE = config.get("EMPLOYEES_TABLE", fallback="troc.troc_employees")

# Workday SOAP settings
WORKDAY_DEFAULT_TENANT = config.get("WORKDAY_DEFAULT_TENANT", fallback="nav")
WORKDAY_CLIENT_ID = config.get("WORKDAY_CLIENT_ID")
WORKDAY_CLIENT_SECRET = config.get("WORKDAY_CLIENT_SECRET")
WORKDAY_TOKEN_URL = config.get("WORKDAY_TOKEN_URL")
WORKDAY_WSDL_PATH = config.get(
    "WORKDAY_WSDL_PATH", fallback=BASE_DIR.joinpath("env", "workday", "staffing_custom_44_2.wsdl")
)
# Get_Positions only exists in the Staffing WSDL; WORKDAY_WSDL_PATH may point elsewhere.
WORKDAY_WSDL_STAFFING = config.get(
    "WORKDAY_WSDL_STAFFING", fallback=BASE_DIR.joinpath("env", "workday", "staffing_custom_44_2.wsdl")
)
WORKDAY_WSDL_TIME = config.get(
    "WORKDAY_WSDL_TIME", fallback=BASE_DIR.joinpath("env", "workday", "timetracking_custom_44_2.wsdl")
)
WORKDAY_WSDL_HUMAN_RESOURCES = config.get(
    "WORKDAY_WSDL_HUMAN_RESOURCES", fallback=BASE_DIR.joinpath("env", "workday", "humanresources_troc_44_2.wsdl")
)
WORKDAY_WSDL_FINANCIAL_MANAGEMENT = config.get(
    "WORKDAY_WSDL_FINANCIAL_MANAGEMENT", fallback=BASE_DIR.joinpath("env", "workday", "financial_management_45.wsdl")
)
WORKDAY_WSDL_RECRUITING = config.get(
    "WORKDAY_WSDL_RECRUITING", fallback=BASE_DIR.joinpath("env", "workday", "recruiting_44_2.wsdl")
)
WORKDAY_WSDL_ABSENCE_MANAGEMENT = config.get(
    "WORKDAY_WSDL_ABSENCE_MANAGEMENT", fallback=BASE_DIR.joinpath("env", "workday", "absence_management_45_custom.wsdl")
)
WORKDAY_WSDL_PAYROLL = config.get(
    "WORKDAY_WSDL_PAYROLL", fallback=BASE_DIR.joinpath("env", "workday", "payroll_v45_2.wsdl")
)
WORKDAY_WSDL_INTEGRATIONS = config.get(
    "WORKDAY_WSDL_INTEGRATIONS", fallback=BASE_DIR.joinpath("env", "workday", "integrations_45.wsdl")
)
WORKDAY_WSDL_CUSTOM_PUNCH_FIELD_REPORT = config.get(
    "WORKDAY_WSDL_CUSTOM_PUNCH_FIELD_REPORT",
    fallback=BASE_DIR.joinpath("env", "workday", "custom_punch_field_report_nav.wsdl"),
)
WORKDAY_WSDL_TIME_BLOCK_REPORT = config.get(
    "WORKDAY_WSDL_TIME_BLOCK_REPORT", fallback=BASE_DIR.joinpath("env", "workday", "extract_time_blocks_navigator.wsdl")
)
WORKDAY_REFRESH_TOKEN = config.get("WORKDAY_REFRESH_TOKEN", fallback=None)
WORKDAY_REPORT_USERNAME = config.get("WORKDAY_REPORT_USERNAME", fallback=None)
WORKDAY_REPORT_PASSWORD = config.get("WORKDAY_REPORT_PASSWORD", fallback=None)
WORKDAY_REPORT_PASSWORD_BASE64 = config.get("WORKDAY_REPORT_PASSWORD_BASE64", fallback=None)
if WORKDAY_REPORT_PASSWORD_BASE64 and not WORKDAY_REPORT_PASSWORD:
    WORKDAY_REPORT_PASSWORD = base64.b64decode(WORKDAY_REPORT_PASSWORD_BASE64).decode("utf-8")
WORKDAY_REPORT_OWNER = config.get("WORKDAY_REPORT_OWNER", fallback=None)
WORKDAY_URL = config.get("WORKDAY_URL", fallback="https://services1.wd501.myworkday.com")

WORKDAY_WSDL_PATHS = {
    "human_resources": WORKDAY_WSDL_HUMAN_RESOURCES,
    "absence_management": WORKDAY_WSDL_ABSENCE_MANAGEMENT,
    "time_tracking": WORKDAY_WSDL_TIME,
    "staffing": WORKDAY_WSDL_PATH,
    "financial_management": WORKDAY_WSDL_FINANCIAL_MANAGEMENT,
    "recruiting": WORKDAY_WSDL_RECRUITING,
    "payroll": WORKDAY_WSDL_PAYROLL,
}

# WORKDAY_ENV selects which credential set WorkdayConfig resolves:
#   "prod" (default) → WORKDAY_* ; "sandbox"/"impl"/"implementation" → WORKDAY_*_IMPL
WORKDAY_ENV = config.get("WORKDAY_ENV", fallback="prod")
# Sandbox / implementation tenant credentials (used when WORKDAY_ENV=sandbox)
WORKDAY_CLIENT_ID_IMPL = config.get("WORKDAY_CLIENT_ID_IMPL", fallback=None)
WORKDAY_CLIENT_SECRET_IMPL = config.get("WORKDAY_CLIENT_SECRET_IMPL", fallback=None)
WORKDAY_REFRESH_TOKEN_IMPL = config.get("WORKDAY_REFRESH_TOKEN_IMPL", fallback=None)
WORKDAY_TOKEN_URL_IMPL = config.get("WORKDAY_TOKEN_URL_IMPL", fallback=None)

# NetSuite MCP settings (OAuth2 Client Credentials M2M + certificate)
NETSUITE_ACCOUNT_ID = config.get("NETSUITE_ACCOUNT_ID")
NETSUITE_CLIENT_ID = config.get("NETSUITE_CLIENT_ID")
NETSUITE_CERTIFICATE_ID = config.get("NETSUITE_CERTIFICATE_ID")
NETSUITE_PRIVATE_KEY_PATH = config.get("NETSUITE_PRIVATE_KEY_PATH")

# Final sys.path adjustment: Ensure AGENTS_DIR takes precedence over PLUGINS_DIR
# This is necessary because parrot.plugins.__init__.py may have inserted PLUGINS_DIR
# at position 0 during module loading (after our initial AGENTS_DIR insertion above)
if agents_dir_str in sys.path:
    sys.path.remove(agents_dir_str)
sys.path.insert(0, agents_dir_str)


# WhatsApp Bridge:
WHATSAPP_BRIDGE_ENABLED = config.get("WHATSAPP_BRIDGE_ENABLED", fallback=True)
WHATSAPP_BRIDGE_URL = config.get("WHATSAPP_BRIDGE_URL", fallback="http://localhost:8765")
WHATSAPP_ALLOWED_PHONES = config.get("WHATSAPP_ALLOWED_PHONES", fallback=None)  # None = allow all
WHATSAPP_ALLOWED_GROUPS = config.get("WHATSAPP_ALLOWED_GROUPS", fallback=None)  # None = allow all
WHATSAPP_COMMAND_PREFIX = config.get("WHATSAPP_COMMAND_PREFIX", fallback="")  # Empty = no prefix required

JIRA_USERS = [
    {
        "id": "35",
        "name": "Jesus Lara",
        "jira_username": "jesuslarag@gmail.com",
        "telegram_chat_id": "286137732",
        "manager_chat_id": "286137732",
        "username": "jlara@trocglobal.com",
    }
]
JIRA_URL = config.get("JIRA_URL", fallback="")
JIRA_USERNAME = config.get("JIRA_USERNAME", fallback="")
JIRA_API_TOKEN = config.get("JIRA_API_TOKEN", fallback="")
JIRA_CLIENT_ID = config.get("JIRA_CLIENT_ID")
JIRA_CLIENT_SECRET = config.get("JIRA_CLIENT_SECRET")
JIRA_REDIRECT_URI = config.get("JIRA_REDIRECT_URI")
# FEAT-773: legacy channel-scoped OAuth2 keys are read (and migrated) only until this ISO date/datetime.
# Ops sets it to the S-1 prod deploy + 30 days; empty = window open.
OAUTH2_LEGACY_KEYS_UNTIL = config.get("OAUTH2_LEGACY_KEYS_UNTIL", fallback="")
# FEAT-773: YAML file of OAuth2ProviderDescriptor entries (client secrets come from OAUTH2_<PROVIDER>_*).
OAUTH2_PROVIDERS_FILE = config.get("OAUTH2_PROVIDERS_FILE", fallback="")
JIRA_OAUTH_REDIS_URL = config.get("JIRA_OAUTH_REDIS_URL", fallback="redis://localhost:6379/4")
# OAuth2 web-channel origin allowlist — comma-separated string or list.
# Used by IntegrationsHandler and jira_oauth_callback to validate that the
# popup's window.opener.postMessage target origin is trusted.
WEB_OAUTH_ALLOWED_ORIGINS = config.get("WEB_OAUTH_ALLOWED_ORIGINS", fallback=[])
if isinstance(WEB_OAUTH_ALLOWED_ORIGINS, str):
    WEB_OAUTH_ALLOWED_ORIGINS = [o.strip() for o in WEB_OAUTH_ALLOWED_ORIGINS.split(",") if o.strip()]
# FEAT-777 (D5): base URL of the admin UI used in Slack /login account-link DMs. Required — no default;
# when empty, Slack /login replies "account linking is not configured".
CONNECTIONS_LINK_BASE_URL = config.get("CONNECTIONS_LINK_BASE_URL", fallback="")
# FEAT-777: lifetime of a single-use channel-link nonce, in seconds.
CHANNEL_LINK_TTL_SECONDS = config.getint("CHANNEL_LINK_TTL_SECONDS", fallback=600)
JIRA_ALLOWED_REPORTERS: list[str] = config.getlist(
    "JIRA_ALLOWED_REPORTERS",
    fallback=[],
) or ["jesuslarag@gmail.com"]
JIRA_DEFAULT_REPORTER: str | None = config.get(
    "JIRA_DEFAULT_REPORTER",
    fallback="jesuslarag@gmail.com",
)
# Telegram channel (or group) the JiraSpecialist posts its standup digests to —
# e.g. the single list of developers who did not answer the morning standup,
# which goes there instead of one DM per manager. Channel ids are negative
# ("-1001234567890"), so this stays a string and the Telegram client coerces it.
JIRA_TELEGRAM_PUBLIC_CHANNEL_ID: str | None = config.get(
    "JIRA_TELEGRAM_PUBLIC_CHANNEL_ID",
    fallback=None,
)

# ── GitHub Reviewer Agent ──
# Comma-separated list of Telegram chat IDs notified when a PR review finds
# discrepancies against the linked Jira ticket. Integers only.
_raw_pr_chat_ids = config.getlist("GITHUB_REVIEW_TELEGRAM_CHAT_IDS", fallback=[]) or []
GITHUB_REVIEW_TELEGRAM_CHAT_IDS: list[int] = []
for _chat_id in _raw_pr_chat_ids:
    try:
        GITHUB_REVIEW_TELEGRAM_CHAT_IDS.append(int(str(_chat_id).strip()))
    except (TypeError, ValueError):
        continue
# Telegram chat / channel ID receiving the daily stale-PR summary. Accepts
# either a numeric chat_id (e.g. -1001234567890) or a public @username.
GITHUB_REVIEW_PUBLIC_CHANNEL_ID: str | None = config.get("GITHUB_REVIEW_PUBLIC_CHANNEL_ID", fallback=None)
# Telegram chat / channel ID receiving the MANAGEMENT reports (today's PRs,
# the weekly activity digest and the Jira ticket summary) — the reports people
# read to follow the project, as opposed to the stale-PR nag that goes to the
# public channel above. Same accepted shapes. Unset falls back to
# GITHUB_REVIEW_PUBLIC_CHANNEL_ID so those reports never go silent.
GITHUB_MANAGEMENT_TELEGRAM_CHAT_ID: str | None = config.get("GITHUB_MANAGEMENT_TELEGRAM_CHAT_ID", fallback=None)
# Shared secret used by GitHub to sign webhook deliveries. Required when
# HMAC verification is enabled on the GitHubWebhookHook.
GITHUB_REVIEW_WEBHOOK_SECRET: str | None = config.get("GITHUB_REVIEW_WEBHOOK_SECRET", fallback=None)
# Public HTTPS URL of the GitHubWebhookHook endpoint, used by the agent to
# auto-subscribe via the GitHub API when the PAT has admin:repo_hook scope.
GITHUB_REVIEW_WEBHOOK_PUBLIC_URL: str | None = config.get("GITHUB_REVIEW_WEBHOOK_PUBLIC_URL", fallback=None)
# Default GitHub repository in 'owner/name' format watched by the default
# GitHubReviewer subclass. Multiple repositories = multiple subclasses.
GITHUB_REVIEW_REPOSITORY: str | None = config.get("GITHUB_REVIEW_REPOSITORY", fallback=None)
# Further owner/name repositories watched beside the primary; empty means single-repository mode.
GITHUB_REVIEW_REPOSITORIES: list[str] = config.getlist("GITHUB_REVIEW_REPOSITORIES", fallback=[]) or []
# Hours an open PR must remain unattended before the daily report announces
# it to the public Telegram channel.
GITHUB_REVIEW_STALE_AFTER_HOURS: int = config.getint("GITHUB_REVIEW_STALE_AFTER_HOURS", fallback=24)
# Jira project key whose tickets the watched repository references. Drives
# the `<PROJECT>-\d+` regex that extracts ticket keys from PR titles/bodies.
GITHUB_REVIEW_JIRA_PROJECT: str = config.get("GITHUB_REVIEW_JIRA_PROJECT", fallback="NAV")
# SDD feature identifier prefix used when a PR has no Jira ticket key.
GITHUB_REVIEW_SDD_FEATURE_PREFIX: str = config.get("GITHUB_REVIEW_SDD_FEATURE_PREFIX", fallback="FEAT")
# Enables the SDD acceptance-criteria fallback for configured reviewers.
GITHUB_REVIEW_ENABLE_SDD_SPEC_FALLBACK: bool = config.getboolean(
    "GITHUB_REVIEW_ENABLE_SDD_SPEC_FALLBACK", fallback=True
)
# Maximum number of candidate specification files read during a lookup.
GITHUB_REVIEW_MAX_SPEC_SCAN_FILES: int = config.getint("GITHUB_REVIEW_MAX_SPEC_SCAN_FILES", fallback=500)
# Per-prompt clamp on the diff fed to the reviewer LLM. Larger diffs are
# truncated and the prompt notes the truncation so the model accounts for it.
GITHUB_REVIEW_MAX_DIFF_BYTES: int = config.getint("GITHUB_REVIEW_MAX_DIFF_BYTES", fallback=50_000)
# Per-field clamp on the Jira description and acceptance-criteria text
# spliced into the LLM prompt. Prevents a single oversized ticket from
# blowing the model's context window.
GITHUB_REVIEW_MAX_TICKET_BYTES: int = config.getint("GITHUB_REVIEW_MAX_TICKET_BYTES", fallback=20_000)
# Dedicated Google credential for the GitHub Reviewer agent, so its traffic
# can be metered and rotated apart from the process-wide GOOGLE_API_KEY.
# Unset -> the agent's Google client falls back to GOOGLE_API_KEY as before.
GITHUB_REVIEW_GOOGLE_API_KEY: str | None = config.get("GITHUB_REVIEW_GOOGLE_API_KEY", fallback=None)

# ── /review_pr — on-demand strict PR gate ──
# Share of a PR's CI checks that must be green for the reviewer to approve it
# ("all OK, or a great part of them"). Checks still running are excluded from
# the ratio: a pending pipeline defers the verdict instead of failing it.
# navconfig exposes no getfloat(), and a typo in the env must not kill startup.
try:
    GITHUB_REVIEW_MIN_CHECK_PASS_RATIO: float = float(config.get("GITHUB_REVIEW_MIN_CHECK_PASS_RATIO", fallback=0.8))
except (TypeError, ValueError):
    GITHUB_REVIEW_MIN_CHECK_PASS_RATIO = 0.8
# Makes test evidence mandatory for /review_pr. CI is an OPTIONAL gate by
# default: only a FAILING pipeline refuses a PR, while one that is absent or
# unreadable (no checks on the commit, an outage, or a permission a
# fine-grained PAT cannot hold) is a non-blocking warning — "no CI" is not
# "CI failed". Set this true and missing evidence blocks (drafts) too.
GITHUB_REVIEW_REQUIRE_CHECKS: bool = config.getboolean("GITHUB_REVIEW_REQUIRE_CHECKS", fallback=False)

# Number of past weeks to consider when computing "silent contributors".
GITHUB_REVIEW_WEEKLY_LOOKBACK_WEEKS: int = config.getint("GITHUB_REVIEW_WEEKLY_LOOKBACK_WEEKS", fallback=4)
# A contributor with zero commits across this many consecutive recent
# weeks is flagged in the weekly activity report as silent.
GITHUB_REVIEW_SILENT_WEEKS_THRESHOLD: int = config.getint("GITHUB_REVIEW_SILENT_WEEKS_THRESHOLD", fallback=3)
# GitHub computes /stats/* lazily: the first request on a cold repo returns 202
# and only starts the computation, which takes minutes on a large repository —
# longer than the toolkit's in-call 202 budget (~63s). When that budget runs
# out the weekly report defers instead of failing: it waits this many seconds
# and runs again, up to GITHUB_REVIEW_STATS_RETRY_MAX times, because the first
# attempt is what warms GitHub's cache.
GITHUB_REVIEW_STATS_RETRY_DELAY: int = config.getint("GITHUB_REVIEW_STATS_RETRY_DELAY", fallback=900)
GITHUB_REVIEW_STATS_RETRY_MAX: int = config.getint("GITHUB_REVIEW_STATS_RETRY_MAX", fallback=3)
# When True, the weekly report prose is generated by the agent's LLM.
# Numbers always come from the structured summary; only the wording varies.
# Falls back to the templated body on any LLM failure.
GITHUB_REVIEW_USE_LLM_SUMMARY: bool = config.getboolean("GITHUB_REVIEW_USE_LLM_SUMMARY", fallback=False)
GITHUB_REVIEW_WIKI_ENABLED: bool = config.getboolean("GITHUB_REVIEW_WIKI_ENABLED", fallback=False)
GITHUB_REVIEW_CACHE_DIR: str = config.get("GITHUB_REVIEW_CACHE_DIR", fallback="~/.cache/parrot/github-reviewer")
GITHUB_REVIEW_CLONE_BRANCH: str | None = config.get("GITHUB_REVIEW_CLONE_BRANCH", fallback=None)
GITHUB_REVIEW_CLONE_DEPTH: int | None = config.getint("GITHUB_REVIEW_CLONE_DEPTH", fallback=None)
GITHUB_REVIEW_CACHE_MAX_BYTES: int = config.getint("GITHUB_REVIEW_CACHE_MAX_BYTES", fallback=5 * 1024**3)
GITHUB_REVIEW_BUILD_TIMEOUT: int = config.getint("GITHUB_REVIEW_BUILD_TIMEOUT", fallback=900)
GITHUB_REVIEW_WIKI_CONTEXT_TOKENS: int = config.getint("GITHUB_REVIEW_WIKI_CONTEXT_TOKENS", fallback=4000)
GITHUB_REVIEW_WIKI_WAIT: int = config.getint("GITHUB_REVIEW_WIKI_WAIT", fallback=120)
GITHUB_REVIEW_FULL_MAX_TOOL_CALLS: int = config.getint("GITHUB_REVIEW_FULL_MAX_TOOL_CALLS", fallback=15)
GITHUB_REVIEW_COMMAND_MAX_RUNTIME: int = config.getint("GITHUB_REVIEW_COMMAND_MAX_RUNTIME", fallback=1800)

## Vector Store Handler:
VECTOR_HANDLER_MAX_FILE_SIZE = config.getint("VECTOR_HANDLER_MAX_FILE_SIZE", fallback=25 * 1024 * 1024)  # 25MB

## Infographic Render Endpoint (FEAT-327): template source directories for
## the server-owned, bot-less InfographicToolkit used by
## POST /api/v1/agents/infographic/render (data-splice/jinja HTML sources —
## NOT the block-spec metadata registry `parrot.helpers.infographics` uses
## for the pre-render 404 check; the two are intentionally separate
## registries, see wiki/server/api/infographic_render.md's Known Limitation).
## Comma-separated list of directories; empty by default — the render
## route logs a loud warning and every render request fails with
## TEMPLATE_ENGINE_UNSET until this is configured for a deployment.
INFOGRAPHIC_RENDER_TEMPLATE_DIRS: list[str] = config.getlist("INFOGRAPHIC_RENDER_TEMPLATE_DIRS", fallback=[])

## Security:
AWS_ACCESS_KEY_ID = config.get("AWS_ACCESS_KEY_ID", fallback=AWS_ACCESS_KEY)
AWS_SECRET_ACCESS_KEY = config.get("AWS_SECRET_ACCESS_KEY", fallback=AWS_SECRET_KEY)
AWS_DEFAULT_REGION = config.get("AWS_DEFAULT_REGION", fallback=AWS_REGION_NAME)

# ── Odoo ERP (JSON-RPC 2.0) ──
ODOO_URL = config.get("ODOO_URL", fallback=None)
ODOO_DATABASE = config.get("ODOO_DATABASE", fallback=None)
ODOO_USERNAME = config.get("ODOO_USERNAME", fallback=None)
ODOO_PASSWORD = config.get("ODOO_PASSWORD", fallback=None)
ODOO_TIMEOUT = config.getint("ODOO_TIMEOUT", fallback=30)
ODOO_VERIFY_SSL = config.getboolean("ODOO_VERIFY_SSL", fallback=True)

# ── Odoo Helpdesk (Softhealer sh_all_in_one_helpdesk, dedicated instance — FEAT-616) ──
# Never merged with the ODOO_* keys above: OdooHelpdeskToolkit reads only these.
ODOO_HELPDESK_URL = config.get("ODOO_HELPDESK_URL", fallback=None)
ODOO_HELPDESK_USER = config.get("ODOO_HELPDESK_USER", fallback=None)
ODOO_HELPDESK_PASSWORD = config.get("ODOO_HELPDESK_PASSWORD", fallback=None)
ODOO_HELPDESK_APIKEY = config.get("ODOO_HELPDESK_APIKEY", fallback=None)
ODOO_HELPDESK_DATABASE = config.get("ODOO_HELPDESK_DATABASE", fallback="")
ODOO_HELPDESK_TIMEOUT = config.getint("ODOO_HELPDESK_TIMEOUT", fallback=30)
ODOO_HELPDESK_VERIFY_SSL = config.getboolean("ODOO_HELPDESK_VERIFY_SSL", fallback=True)

# ── Zammad Helpdesk (REST API v1) ──
ZAMMAD_INSTANCE = config.get("ZAMMAD_INSTANCE", fallback=None)
ZAMMAD_TOKEN = config.get("ZAMMAD_TOKEN", fallback=None)
ZAMMAD_DEFAULT_CUSTOMER = config.get("ZAMMAD_DEFAULT_CUSTOMER", fallback=None)
ZAMMAD_DEFAULT_GROUP = config.get("ZAMMAD_DEFAULT_GROUP", fallback=None)
ZAMMAD_DEFAULT_CATALOG = config.get("ZAMMAD_DEFAULT_CATALOG", fallback=None)
ZAMMAD_ORGANIZATION = config.get("ZAMMAD_ORGANIZATION", fallback=None)
ZAMMAD_DEFAULT_ROLE = config.get("ZAMMAD_DEFAULT_ROLE", fallback="Customer")

# ── Dev-Loop Orchestration (FEAT-129) ──
# Two-level concurrency control: dispatcher-side and orchestrator-side caps.
CLAUDE_CODE_MAX_CONCURRENT_DISPATCHES: int = config.getint("CLAUDE_CODE_MAX_CONCURRENT_DISPATCHES", fallback=3)
FLOW_MAX_CONCURRENT_RUNS: int = config.getint("FLOW_MAX_CONCURRENT_RUNS", fallback=5)
# Service-account Jira accountId used by the dev-loop bot when posting
# comments / attachments / transitions. Empty string by default; downstream
# code MUST tolerate the empty default (no error at import time).
FLOW_BOT_JIRA_ACCOUNT_ID: str = config.get("FLOW_BOT_JIRA_ACCOUNT_ID", fallback="")
# Absolute path under which feature worktrees are created (FEAT-802: one resolver,
# parrot.sdd.config.worktree_root). Default BASE_DIR/.parrot/worktrees; a relative
# WORKTREE_BASE_PATH joins BASE_DIR, an absolute one is honored verbatim (FEAT-253 G1).
from parrot.sdd.config import worktree_root as _worktree_root  # noqa: E402 -- pydantic-only module, no cycle

WORKTREE_BASE_PATH: str = str(_worktree_root(BASE_DIR, override=config.get("WORKTREE_BASE_PATH", fallback=None)))
# FEAT-554: sdd-coder token telemetry. Master switch: False means no budget
# scope is bound, no rows are written and no new payload is produced.
DEV_LOOP_CODER_TELEMETRY: bool = config.getboolean("DEV_LOOP_CODER_TELEMETRY", fallback=False)
# With telemetry on: bind the OBSERVATIONAL ledger (True) or record provider
# totals only (False). There is no ceiling setting — an observational ledger
# admits everything, so a number would be decoration. When sizing a REAL
# ceiling later, note that a coding attempt's cumulative question total is
# measured in MILLIONS (~4.7M for 60 turns; see
# artifacts/logs/sdd-coder-count-input-overhead-20260912.md), NOT in
# context-window units.
DEV_LOOP_CODER_LEDGER: bool = config.getboolean("DEV_LOOP_CODER_LEDGER", fallback=True)
# Absolute durable directory for the telemetry dataset, or empty to derive the
# git main checkout at startup. Deliberately NOT defaulted through BASE_DIR:
# navconfig resolves a virtualenv's parent or an arbitrary SITE_ROOT/BASE_DIR
# override (navconfig/project.py:129-161), so a feature checkout with its own
# virtualenv would put the dataset inside the worktree /sdd-done deletes.
SDD_CODER_TELEMETRY_DIR: str = config.get("SDD_CODER_TELEMETRY_DIR", fallback="")
# Redis stream retention for both flow and dispatch streams (default 7 days).
FLOW_STREAM_TTL_SECONDS: int = config.getint("FLOW_STREAM_TTL_SECONDS", fallback=604800)
# Allow-list of command heads acceptable in ShellCriterion.command. The
# default covers the four lint/test command heads documented in the spec.
ACCEPTANCE_CRITERION_ALLOWLIST: list[str] = config.getlist(
    "ACCEPTANCE_CRITERION_ALLOWLIST",
    fallback=["task", "flowtask", "pytest", "ruff", "mypy", "pylint"],
) or ["task", "flowtask", "pytest", "ruff", "mypy", "pylint"]
# Plan-summary LLM override (FEAT-132). Empty string means "fall back to
# DEV_LOOP_SUMMARY_LLM" — see _plan_llm_default() in nodes/research.py.
# Set to any LLMFactory-compatible model string to pin a separate model
# for plan-summary generation without affecting log summarisation.
DEV_LOOP_PLAN_LLM: str = config.get("DEV_LOOP_PLAN_LLM", fallback="")
# Repositories the dev-loop run clones/pulls before Development (FEAT-250).
# Raw value parsed into RepoSpec objects by the flow config — NOT here (conf.py
# must not import dev_loop). Each entry may be an "owner/name" slug or a JSON
# object string; an empty list disables repo provisioning.
DEV_LOOP_REPOS: list[str] = config.getlist("DEV_LOOP_REPOS", fallback=[]) or []
# Absolute path for dev-loop clones (FEAT-253 G1). Defaults to <WORKTREE_BASE_PATH>/repos so the
# dispatcher's cwd-safety guard (_enforce_cwd_under_worktree_base) passes.
# Same relative→join / absolute→verbatim rule as WORKTREE_BASE_PATH.
_repos: str = config.get("DEV_LOOP_REPO_BASE_PATH", fallback=f"{WORKTREE_BASE_PATH}/repos")
DEV_LOOP_REPO_BASE_PATH: str = (
    os.path.normpath(_repos) if os.path.isabs(_repos) else os.path.normpath(str(BASE_DIR / _repos))
)
# What kind of PR feedback triggers a revision-mode run (FEAT-250):
#   "changes_requested" (default) — human, non-bot, change-requesting reviews,
#   "any_comment" — any non-bot human comment,
#   "command" — only comments with the /revise prefix.
DEV_LOOP_REVISION_TRIGGER: str = config.get("DEV_LOOP_REVISION_TRIGGER", fallback="changes_requested")
# Model used by the additive sdd-codereview QA gate (FEAT-250).
DEV_LOOP_CODEREVIEW_MODEL: str = config.get("DEV_LOOP_CODEREVIEW_MODEL", fallback="claude-sonnet-4-6")
# Which code-review dispatcher backs the QA node's code-review gate
# (FEAT-270, extended FEAT-375): "claude-code" (default), "codex",
# "codex-adversarial" / "nova-adversarial" / "mantle-adversarial"
# (read-only advisory second opinions), or "parallel" (primary +
# codex-adversarial composite). Selected via
# ``CodeReviewDispatcherFactory.create()`` at server startup — an
# unregistered name raises there and names the available set.
# "gemini" and "google_coding" were removed: the Gemini/agy family is
# barred from every reviewer role (see ``JudgeBackend`` in
# ``flows/dev_loop/models/base.py`` and CLAUDE.md). Both remain
# supported DEVELOPMENT backends via DEV_LOOP_DEVELOPMENT_AGENT.
DEV_LOOP_CODEREVIEW_AGENT: str = config.get("DEV_LOOP_CODEREVIEW_AGENT", fallback="claude-code")

# Default Jira workflow status chain for `jira_transition_to`'s multi-step
# walker. Covers the standard NAV simplified-workflow path so the dev-loop
# can reach "Resolved" from any earlier state without manual env config.
# Override per-project via ``JIRA_WORKFLOW_PATH_<PROJECT>`` env var.
DEV_LOOP_JIRA_WORKFLOW_PATH: str = config.get(
    "DEV_LOOP_JIRA_WORKFLOW_PATH",
    fallback="Backlog > Open > In Progress > Resolved > Closed",
)

# Jira transition labels the dev-loop applies at each hand-off point. Every
# Jira project ships its own workflow, so each setting is an *ordered list of
# candidate labels* (most specific first); the dev-loop tries them against the
# issue's live available-transitions and applies the first that resolves. This
# keeps the flow working across projects with no config, while letting an
# operator pin exact labels via env when the defaults don't cover their
# workflow. Matching is alias/substring-tolerant (jira_transition_issue).
DEV_LOOP_JIRA_TRANSITIONS_READY: list[str] = config.getlist(
    "DEV_LOOP_JIRA_TRANSITIONS_READY",
    fallback=["Resolved", "Closed", "Done", "Ready to Deploy", "Resolve Issue", "Close Issue"],
) or ["Resolved", "Closed", "Done", "Ready to Deploy", "Resolve Issue", "Close Issue"]
DEV_LOOP_JIRA_TRANSITIONS_BLOCKED: list[str] = config.getlist(
    "DEV_LOOP_JIRA_TRANSITIONS_BLOCKED",
    fallback=["Deployment Blocked", "Blocked", "Blocked for Requirements", "On Hold", "Stop Progress"],
) or ["Deployment Blocked", "Blocked", "Blocked for Requirements", "On Hold", "Stop Progress"]
DEV_LOOP_JIRA_TRANSITIONS_REVISION: list[str] = config.getlist(
    "DEV_LOOP_JIRA_TRANSITIONS_REVISION",
    fallback=["In Review – revised", "In Review", "Resolve Issue", "In Progress", "Reopen"],
) or ["In Review – revised", "In Review", "Resolve Issue", "In Progress", "Reopen"]

# AHP-style session state / HITL approval gates (FEAT-322). Per-kind gate
# TTLs in seconds (read via ``runner.gate_ttl_for(kind)`` — conf stays out
# of the transport-free ``session_state`` module); per-gate overrides are
# still possible via ``SessionHost.open_gate(ttl_seconds=...)``. Defaults
# match the brainstorm-resolved policy (spec §8): deployment/manual/revision
# gates are fail-closed (long TTL, escalate on expiry); plan_approval is
# fail-open (short TTL, auto-approved by "system:ttl-auto-approve").
DEV_LOOP_GATE_TTL_DEPLOYMENT: int = config.getint("DEV_LOOP_GATE_TTL_DEPLOYMENT", fallback=86400)  # 24h, fail-closed
DEV_LOOP_GATE_TTL_MANUAL: int = config.getint("DEV_LOOP_GATE_TTL_MANUAL", fallback=259200)  # 72h, fail-closed
DEV_LOOP_GATE_TTL_REVISION: int = config.getint("DEV_LOOP_GATE_TTL_REVISION", fallback=86400)  # 24h, fail-closed
DEV_LOOP_GATE_TTL_PLAN: int = config.getint("DEV_LOOP_GATE_TTL_PLAN", fallback=14400)  # 4h, fail-open
# Retention window for the operational ``flow:{run_id}:actions`` stream
# (XADD MAXLEN ~100000 during the run); the terminal Snapshot is the
# durable audit record — the stream itself is swept after this many days.
DEV_LOOP_ACTIONS_RETENTION_DAYS: int = config.getint("DEV_LOOP_ACTIONS_RETENTION_DAYS", fallback=7)

# FEAT-377 (TASK-1910): bounded QA→development repair-loop cap. A failed QA
# attempt redispatches development (with QAReport feedback) while
# `QAReport.attempt < N`; at `attempt >= N` the run escalates to
# `failure_handler` as before. Read at ``build_dev_loop_definition()`` /
# ``build_dev_loop_flow()`` call time (not import time) so tests can
# monkeypatch it per-case.
DEV_LOOP_QA_MAX_RETRIES: int = config.getint("DEV_LOOP_QA_MAX_RETRIES", fallback=2)

# FEAT-377 (TASK-1914): dev-loop graph-memory wire (G2). Directory holding
# the SQLite graph plane DevLoopGraphMemory.from_config() opens (one
# `<tenant>.db` per tenant, same convention as build_graph_memory_toolkit).
# Unset (default) disables the facade entirely — every dev_loop node
# behaves byte-identically to today. SQLite-only in v1 (decided
# 2026-07-26); no Arango dual publish.
DEV_LOOP_GRAPH_MEMORY_PATH: str = config.get("DEV_LOOP_GRAPH_MEMORY_PATH", fallback="")

# FEAT-377 (TASK-1916): opt-in plan_approval gate (G5) — approve the Jira
# ticket + spec + task decomposition BEFORE the agent fleet burns tokens
# implementing it. False (default) preserves current behavior exactly
# (mirrors the FEAT-322 require_deployment_approval flag's shape; unlike
# that flag, this one IS conf-backed per this task's explicit design).
DEV_LOOP_REQUIRE_PLAN_APPROVAL: bool = config.getboolean("DEV_LOOP_REQUIRE_PLAN_APPROVAL", fallback=False)

# Skip the QA node entirely (deterministic checks + code review) and emit a
# synthetic passing QAReport. Useful for trivial fixes (e.g. syntax errors)
# where the QA cycle costs more than the research + development combined.
# False (default) preserves the full QA gate.
DEV_LOOP_SKIP_QA: bool = config.getboolean("DEV_LOOP_SKIP_QA", fallback=False)

# Global default cap on reasoning turns for a Claude Code dispatch whose
# profile leaves ``ClaudeCodeDispatchProfile.max_turns`` unset. 0 (default)
# means no global cap — byte-identical to the pre-cap behavior. Hitting the
# cap fails the dispatch loudly rather than truncating its output silently,
# so raise it rather than leaving a legitimate long dispatch to die on it.
DEV_LOOP_CLAUDE_MAX_TURNS: int = config.getint("DEV_LOOP_CLAUDE_MAX_TURNS", fallback=0)

# Turn cap for the post-merge synthesis reconciliation dispatch specifically.
# Reconciliation is bounded work (inspect the seams, run the suite, commit
# the fixes); an unbounded session is how a 40-turn seam hunt happens. 0
# disables the per-node cap and falls back to DEV_LOOP_CLAUDE_MAX_TURNS.
DEV_LOOP_SYNTHESIS_MAX_TURNS: int = config.getint("DEV_LOOP_SYNTHESIS_MAX_TURNS", fallback=30)

# FEAT-377 (TASK-1917): release a run's FLOW_MAX_CONCURRENT_RUNS slot while
# it is `awaiting_gate` (ANY gate kind, uniformly — no per-kind allowlist),
# re-acquiring it once the gate resolves. True (default) per spec §2 —
# unlike the other FEAT-377 flags, parking defaults ON since holding a slot
# for a gate's whole TTL (up to 72h for manual_criterion) is the behavior
# this task exists to fix. Set False to keep the pre-TASK-1917 behavior
# (a gate wait holds its slot for the run's entire duration).
DEV_LOOP_GATE_PARK: bool = config.getboolean("DEV_LOOP_GATE_PARK", fallback=True)

# FEAT-375: Codex CLI adversarial second-opinion agent. These settings back
# the "codex-adversarial" / "parallel" ``DEV_LOOP_CODEREVIEW_AGENT`` values
# above — kept append-only here (rather than reflowing the block near
# :927-932) to avoid merge conflicts with FEAT-374's in-flight conf.py edits.
# Model used by the read-only codex-adversarial reviewer's dispatch.
DEV_LOOP_ADVERSARIAL_MODEL: str = config.get("DEV_LOOP_ADVERSARIAL_MODEL", fallback="gpt-5.5")
# Default `codex exec review` scope for the adversarial reviewer:
# "uncommitted" (default), "base", or "commit".
DEV_LOOP_ADVERSARIAL_SCOPE: str = config.get("DEV_LOOP_ADVERSARIAL_SCOPE", fallback="uncommitted")
# Whether the "parallel" composite reviewer runs an additional LLM-judge
# dispatch to synthesize a narrative over the primary + adversarial
# verdicts. Off by default — the deterministic merge alone is authoritative.
DEV_LOOP_CODEREVIEW_JUDGE: bool = config.getboolean("DEV_LOOP_CODEREVIEW_JUDGE", fallback=False)
# HITL gate TTL for an ESCALATEd adversarial-review finding
# (``GateKind="review_escalation"``, FEAT-375). Fail-closed like the other
# DEV_LOOP_GATE_TTL_* settings above (:961-972).
DEV_LOOP_GATE_TTL_REVIEW_ESCALATION: int = config.getint(
    "DEV_LOOP_GATE_TTL_REVIEW_ESCALATION", fallback=86400  # 24h, fail-closed
)
# HITL gate TTL for a dev-flow ideation Open-Questions round
# (``GateKind="open_questions"``, FEAT-412). Fail-closed like the other
# DEV_LOOP_GATE_TTL_* settings: silence is not consent for spec decisions,
# so an unanswered round expires the run into the failure path rather than
# auto-approving an under-specified document.
DEV_FLOW_GATE_TTL_QUESTIONS: int = config.getint("DEV_FLOW_GATE_TTL_QUESTIONS", fallback=86400)  # 24h, fail-closed
# FEAT-412: maximum number of HITL Open-Questions rounds (i.e. gates) the
# dev-flow's IdeationNode may open per run. Once exhausted, questions still
# `[ ]` in the document are NOT re-asked and do NOT block the run — they are
# carried into the spec's §8 by the planner. Read at execute() time (not
# import time) so tests can monkeypatch it per-case.
DEV_FLOW_IDEATION_MAX_ROUNDS: int = config.getint("DEV_FLOW_IDEATION_MAX_ROUNDS", fallback=2)
# Model for the primary dev-flow research seat (IdeationNode), replacing
# the hardwired "claude-sonnet-4-6" that `IdeationNode._dispatch` used to
# carry in its dispatch profile (`dev_flow/nodes/ideation.py`).
#
# FEAT-482 (§8 Q13) and FEAT-486 (§3 Module 1) introduced this key
# INDEPENDENTLY, with the same name and the same default — a deliberate
# convergence, not a collision: FEAT-486's spec explicitly says to share
# FEAT-482's seam rather than duplicate it. Both rationales agree, and
# both are kept here so neither is lost to the merge:
#
#   * the primary seat does the deepest reasoning in the pipeline and its
#     output constrains every downstream phase, so it must be swappable
#     (`claude-fable-5` is one env var away for comparison);
#   * it writes the SDD document the whole pipeline is planned from, so it
#     is the seat where reasoning quality compounds most — hence Opus 5 by
#     default rather than Sonnet.
#
# Resolution order (FEAT-486): explicit constructor arg >
# DevFlowModelPlan.research_primary > this key > the built-in default.
DEV_FLOW_IDEATION_MODEL: str = config.get("DEV_FLOW_IDEATION_MODEL", fallback="claude-opus-5")
# Target ref for the adversarial reviewer when DEV_LOOP_ADVERSARIAL_SCOPE is
# "base" (e.g. "dev" or "origin/main"). Required in that case — the server
# bootstrap raises at startup rather than silently degrading every review if
# "base" scope is selected without a ref configured here (code-review fix,
# FEAT-375). Not used, and not required, for "uncommitted" (default) scope.
# "commit" scope is a per-run value (a fixed commit SHA doesn't make sense as
# a persistent server setting) and is intentionally NOT configurable here —
# the server bootstrap rejects "commit" scope with a clear error.
DEV_LOOP_ADVERSARIAL_BASE_REF: str = config.get("DEV_LOOP_ADVERSARIAL_BASE_REF", fallback="")

# FEAT-378: JSON spec of the feature-mode QA judge panel used by
# ``JudgePanelReviewDispatcher`` (registered as "judge-panel"), e.g.
# '{"judges": [{"agent": "claude-code", "model": "claude-sonnet-4-6"},
# {"agent": "codex", "model": "gpt-5.5"}, {"agent": "mantle"}],
# "decision": "majority"}' — matches ``JudgePanelConfig``'s shape. Empty
# (default) falls back to ``default_judge_panel()`` (3 judges: claude-code,
# codex via the adversarial ``sdd-secondopinion`` profile, and mantle
# (``gpt-5.6-sol``, read-only by construction); simple majority,
# tie/majority-breaking abstention → escalate, fail-closed).
# ``agent`` accepts only ``JudgeBackend`` values — claude-code, codex,
# mantle. The third seat was "gemini" until it was barred from every
# reviewer role; keeping the panel at THREE (rather than dropping to two)
# is deliberate — see ``default_judge_panel()``'s docstring for why a
# two-judge panel is fail-closed on any single judge erroring.
DEV_LOOP_JUDGE_PANEL: str = config.get("DEV_LOOP_JUDGE_PANEL", fallback="")

# FEAT-378: directory (relative to the feature worktree root) where
# ``FeatureHandoffNode`` generates ``feat-<id>-<slug>.md`` docs artifacts
# describing what was implemented — committed to the PR branch alongside
# the change. ``docs/migration/`` stays reserved for migrations/breaking
# changes (spec §2).
DEV_LOOP_DOCS_ARTIFACT_DIR: str = config.get("DEV_LOOP_DOCS_ARTIFACT_DIR", fallback="docs/features")
# FEAT-378: whether ``FeatureHandoffNode`` ingests the docs artifact as a
# queryable wiki page via ``LLMWikiToolkit.create_page``. Off by default —
# requires a wiki_toolkit to actually be wired by the caller; when on but
# no toolkit is configured (or the wiki is otherwise unavailable), the
# node degrades with a warning rather than blocking the handoff.
DEV_LOOP_WIKI_PAGE_INGEST: bool = config.getboolean("DEV_LOOP_WIKI_PAGE_INGEST", fallback=False)

# Whether ``ResearchNode`` fetches REMOTE log excerpts (CloudWatch,
# Elasticsearch) for a run. Local sources (``inline`` pasted traces and
# ``attached_file``) are never gated by this — they cost no API call.
#   "auto"   (default) — only for ``kind == "bug"`` briefs. Enhancement /
#                        new-feature / spec-driven runs have no incident to
#                        triage, so the query is pure latency + AWS spend.
#   "always" — pre-existing behavior: fetch for every work kind.
#   "never"  — never call a remote log backend, not even for bugs.
DEV_LOOP_LOG_FETCH_MODE: str = config.get("DEV_LOOP_LOG_FETCH_MODE", fallback="auto")

# Server-wide CloudWatch kill switch for the dev-loop console. ``False``
# stops the console building a ``CloudWatchToolkit`` at all AND stops it
# attaching a ``cloudwatch`` log source to a bug brief — the case for a
# laptop run with no AWS profile, where the query is pure latency and a
# guaranteed credential error. Orthogonal to ``DEV_LOOP_LOG_FETCH_MODE``:
# that one decides for WHICH work kinds a remote fetch is allowed, this one
# decides whether CloudWatch is available at all. A run may also opt out
# individually via the console's "Skip CloudWatch" toggle
# (``skip_cloudwatch`` on the request payload).
DEV_LOOP_CLOUDWATCH_ENABLED: bool = config.getboolean("DEV_LOOP_CLOUDWATCH_ENABLED", fallback=True)

# FEAT-405: Nova (AWS Bedrock) dev-loop backend. The dev-seat coding loop
# (``NovaCodeDispatcher``) reaches MiniMax/Kimi/GLM models over the
# OpenAI-compatible ``bedrock-mantle`` endpoint rather than through
# ``NovaClient``/Converse (which exposes no chat-completion shape) — see
# spec ``novaclient-dev-loop`` §2 Component Diagram. Authentication reuses
# the existing ``AWS_NOVA_API_KEY`` Bedrock API key (bearer token) — the
# same physical credential ``BedrockConverseBase`` uses for the Converse
# seats, not a duplicate secret.
# Explicit override for the full bedrock-mantle base URL. Empty (default)
# derives it as ``https://bedrock-mantle.{DEV_LOOP_NOVA_MANTLE_REGION}.api.aws/v1``.
DEV_LOOP_NOVA_MANTLE_BASE_URL: str = config.get("DEV_LOOP_NOVA_MANTLE_BASE_URL", fallback="")
# Region used to derive the default bedrock-mantle base URL above. Falls
# back to the same region BedrockConverseBase/NovaClient use.
DEV_LOOP_NOVA_MANTLE_REGION: str = config.get(
    "DEV_LOOP_NOVA_MANTLE_REGION",
    fallback=BEDROCK_AWS_REGION or AWS_REGION_NAME or "us-east-1",
)
# Both Nova Converse seats below default to Amazon's OWN Nova models rather
# than to ``us.anthropic.*`` ids. Rationale: Bedrock gates every Anthropic
# model behind a per-account "Anthropic use case details" form, so an
# account holding a perfectly valid Bedrock API key still gets
# ``ResourceNotFoundException`` ("Model use case details have not been
# submitted for this account") on the very first call. Native Nova ids need
# no such form, which makes them the correct default for a *NOVA* backend —
# an operator who has completed the Anthropic form can still point either
# key back at a ``us.anthropic.*`` id.
#
# ``us.amazon.nova-2-lite-v1:0`` is the current-generation Nova text model,
# Converse-capable, and the id ``NovaClient`` itself defaults to. The ``us.``
# geo prefix is REQUIRED — Nova 2 Lite has no in-region access (spec
# ``novaclient-amazon-aws`` §"Verified AWS Facts"). Nova Premier is
# deliberately NOT used: it is Legacy on Bedrock with EOL 2026-09-14.
#
# Duplicated (not imported) from
# ``parrot.flows.dev_loop.models.nova.NOVA_DEFAULT_CONVERSE_MODEL``: conf.py
# is a foundational module imported almost everywhere and must not pull in
# ``parrot.flows``. ``test_nova_profiles.py`` pins the two literals equal.
_NOVA_DEFAULT_CONVERSE_MODEL: str = "us.amazon.nova-2-lite-v1:0"

# Model used by the read-only nova-adversarial reviewer's single Converse
# call (``NovaAdversarialReviewDispatcher``). Mirrors
# ``DEV_LOOP_ADVERSARIAL_MODEL`` (the codex-adversarial equivalent, :1048).
DEV_LOOP_NOVA_REVIEW_MODEL: str = config.get("DEV_LOOP_NOVA_REVIEW_MODEL", fallback=_NOVA_DEFAULT_CONVERSE_MODEL)
# Model used by the mechanical (PR-summary) seat (TASK-2092's enrichment
# call), consumed by ``dispatchers.nova.summarize_pr_changes``.
DEV_LOOP_NOVA_MECHANICAL_MODEL: str = config.get(
    "DEV_LOOP_NOVA_MECHANICAL_MODEL",
    fallback=_NOVA_DEFAULT_CONVERSE_MODEL,
)
# FEAT-486: model used by the read-only mantle-adversarial counter-reviewer
# (``MantleAdversarialReviewDispatcher``), served over the OpenAI-compatible
# bedrock-mantle endpoint. A NEW key rather than a repoint of
# ``DEV_LOOP_ADVERSARIAL_MODEL`` (:1048), which stays the codex seat's —
# the two seats can run different models in the same deployment (they do by
# default: gpt-5.5 on codex, gpt-5.6-sol here). Duplicated (not imported)
# from ``dispatchers.mantle.MANTLE_DEFAULT_REVIEW_MODEL`` for the same
# reason as _NOVA_DEFAULT_CONVERSE_MODEL above — conf.py must not import
# ``parrot.flows``; the two literals are pinned equal by test.
DEV_LOOP_MANTLE_REVIEW_MODEL: str = config.get(
    "DEV_LOOP_MANTLE_REVIEW_MODEL",
    fallback="gpt-5.6-sol",
)
# Adversarial-seat backend selector (FEAT-405 Module 5, [R3]; widened by
# FEAT-486): choice over {"codex", "nova", "mantle"}, defaulting to "codex"
# — unconfigured deployments see byte-identical behaviour to pre-FEAT-405.
# Resolved through ``catalog.resolve_adversarial_backend()`` (validates the
# value and raises naming the valid options); this constant exists for
# discoverability alongside the sibling DEV_LOOP_ADVERSARIAL_* keys above
# (:1048,1053,1076).
DEV_LOOP_ADVERSARIAL_BACKEND: str = config.get("DEV_LOOP_ADVERSARIAL_BACKEND", fallback="codex")

# FEAT-482: opt-in complementary (collaborative) research partner for the
# dev-flow's `IdeationNode` / dev-loop's `ResearchNode`. A second, read-only
# researcher investigates the same request in parallel with the primary
# Claude seat via `ComplementaryResearchCoordinator`; its findings are
# additive, never authoritative (`AbstractResearchPartner.advisory = True`).
# Empty (default) disables the seat entirely — an operator who configures
# nothing sees byte-identical behavior to pre-FEAT-482. Resolved through
# `parrot.flows.dev_loop.catalog.resolve_research_partner_backend()`, which
# validates the value (must be "gpt" or "nova") and hard-rejects an
# Anthropic partner model (see the sibling *_MODEL keys below) — an
# Anthropic partner would correlate priors with the primary Claude seat and
# 400 on the Bedrock thinking path.
DEV_FLOW_RESEARCH_PARTNER: str = config.get("DEV_FLOW_RESEARCH_PARTNER", fallback="")
# Bedrock-mantle model for the "gpt" backend (default backend once the seat
# is enabled). Reached via the OpenAI-compatible bedrock-mantle endpoint
# (`BedrockMantleClient`), authenticated with the SAME `AWS_NOVA_API_KEY`
# bearer token the Converse seats use below — no second vendor credential,
# no `OPENAI_API_KEY`.
DEV_FLOW_RESEARCH_PARTNER_GPT_MODEL: str = config.get("DEV_FLOW_RESEARCH_PARTNER_GPT_MODEL", fallback="gpt-5.6-sol")
# Converse model for the "nova" backend. Mirrors DEV_LOOP_NOVA_REVIEW_MODEL
# (:1069 above) but is independently configurable — the research-partner
# seat and the adversarial-review seat may run different Nova models.
DEV_FLOW_RESEARCH_PARTNER_NOVA_MODEL: str = config.get(
    "DEV_FLOW_RESEARCH_PARTNER_NOVA_MODEL", fallback="us.amazon.nova-2-lite-v1:0"
)
# Converse-only reasoning knob (`BedrockConverseBase.ask(thinking_budget=...)`,
# bedrock.py:715). Ignored on the mantle ("gpt") path.
DEV_FLOW_RESEARCH_PARTNER_THINKING_BUDGET: int = config.getint(
    "DEV_FLOW_RESEARCH_PARTNER_THINKING_BUDGET", fallback=4096
)
# Mantle-only reasoning knob (OpenAI-shaped effort). Ignored on the Converse
# ("nova") path.
DEV_FLOW_RESEARCH_PARTNER_EFFORT: str = config.get("DEV_FLOW_RESEARCH_PARTNER_EFFORT", fallback="high")
# Hard deadline (seconds) `ComplementaryResearchCoordinator` gives the
# partner under `asyncio.timeout` before soft-degrading the run to
# single-agent.
DEV_FLOW_RESEARCH_PARTNER_TIMEOUT: int = config.getint("DEV_FLOW_RESEARCH_PARTNER_TIMEOUT", fallback=600)
# Cost ceiling passed to the partner's `ask(max_tokens=...)` call.
DEV_FLOW_RESEARCH_PARTNER_MAX_TOKENS: int = config.getint("DEV_FLOW_RESEARCH_PARTNER_MAX_TOKENS", fallback=16384)
# External web-search egress via the partner's `ReadOnlyRepoToolkit`
# (keyless `DdgSearchTool`, FEAT-484). ON by default when the seat itself is
# enabled — inert while `DEV_FLOW_RESEARCH_PARTNER` is unset, so the
# pure-addition guarantee holds. Set False if brief content reaching a
# third-party search provider is unacceptable for this deployment.
DEV_FLOW_RESEARCH_PARTNER_WEB_SEARCH: bool = config.getboolean("DEV_FLOW_RESEARCH_PARTNER_WEB_SEARCH", fallback=True)

# ---------------------------------------------------------------------------
# Remote Tool Executors (parrot.tools.executors)
# ---------------------------------------------------------------------------
# Qworker service — used by QworkerToolExecutor(transport="http").
QWORKER_URL: str = config.get("QWORKER_URL", fallback="")
QWORKER_API_TOKEN: str = config.get("QWORKER_API_TOKEN", fallback="")
QWORKER_TIMEOUT: int = config.getint("QWORKER_TIMEOUT", fallback=300)

# Kubernetes — used by K8sToolExecutor. K8S_KUBECONFIG_PATH defaults
# to None so the executor falls back to in-cluster config when set,
# then to ~/.kube/config.
K8S_KUBECONFIG_PATH: str = config.get("K8S_KUBECONFIG_PATH", fallback="") or None
K8S_NAMESPACE: str = config.get("K8S_NAMESPACE", fallback="parrot-tools")
K8S_TOOL_IMAGE: str = config.get("K8S_TOOL_IMAGE", fallback="parrot-tools:latest")
K8S_JOB_TTL_SECONDS: int = config.getint("K8S_JOB_TTL_SECONDS", fallback=60)

# Docker — used by DockerToolExecutor. DOCKER_HOST empty means the
# client auto-detects (DOCKER_HOST env var, then the default unix
# socket). DOCKER_TOOL_IMAGE shares the worker image with the K8s
# executor. Mode "warm" reuses one container across calls; "ephemeral"
# creates one per call.
DOCKER_HOST: str = config.get("DOCKER_HOST", fallback="")
DOCKER_TOOL_IMAGE: str = config.get("DOCKER_TOOL_IMAGE", fallback="parrot-tools:latest")
DOCKER_EXECUTOR_MODE: str = config.get("DOCKER_EXECUTOR_MODE", fallback="warm")
DOCKER_IDLE_TTL_SECONDS: int = config.getint("DOCKER_IDLE_TTL_SECONDS", fallback=300)
DOCKER_NETWORK_MODE: str = config.get("DOCKER_NETWORK_MODE", fallback="bridge")

# Base URL the worker posts opt-in webhook deliveries to. Empty string
# disables async delivery.
TOOL_EXECUTOR_WEBHOOK_BASE_URL: str = config.get("TOOL_EXECUTOR_WEBHOOK_BASE_URL", fallback="")
