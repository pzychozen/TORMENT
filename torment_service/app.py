# app.py
from __future__ import annotations
from .diagnostic_query_timing import timed, QueryTimingMiddleware
from contextlib import asynccontextmanager
from typing import Dict, Any, Optional, List
import logging
import os, json
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import spine as _spine_module
from . import thinking_controller as _thinking_controller_module
from .conflicts import ConflictRegistryError
from .identity import PersistentIdentityCollisionError
from .pathing import validate_portable_new_identifier, validate_structural_path_component
from .profiles import PROFILES, apply_profile_env
from .config_view import build_config_view
from .auth import (
    get_request_context,
    require_request_trust,
    resolve_request_context,
    handle_trust_error,
    AUTH_ENABLED,
    get_key_store,
)
from .request_context import InsufficientTrustError, TRUST_OPERATOR
from .public_mutation_identity import PublicMutationKeyError, normalize_public_mutation_key
from .public_runtime import (
    PublicRuntimeConfiguration,
    PublicRuntimeStartupRefused,
    close_public_runtime,
    configure_public_runtime,
    create_public_runtime,
    load_public_runtime_configuration_from_host_environment,
)
from .thinking_controller import ThinkingController
from .scoring import derive_provenance_type as _derive_prov_type
# v0.2.4-A1: archive FILTER-A defense-in-depth at /retrieve. Used in
# the archive-hits filter step inserted between ArchiveStore.retrieve()
# and assemble_context().
from .governance import filter_llm_facing, SURFACE_LLM_CONTEXT

_log = logging.getLogger("torment.app")


PUBLIC_SAFE_REST_ROUTES = frozenset(
    {
        ("GET", "/retrieve/profiles"),
        ("GET", "/thinking/debug/geo_profiles"),
    }
)

# Archive is the existing independent document store, never the native core.
# Native access verifies its admitted owner before opening the external store.
NATIVE_EXPLICIT_ARCHIVE_REST_ROUTES = frozenset({
    ("POST", "/archive/ingest_document"), ("POST", "/archive/query"),
    ("POST", "/promote"),
})


def _rest_auth_path(path: str) -> str:
    if path != "/" and path.endswith("/"):
        return path.rstrip("/")
    return path


def is_public_safe_rest_route(method: str, path: str) -> bool:
    return (method.upper(), _rest_auth_path(path)) in PUBLIC_SAFE_REST_ROUTES


def _native_rest_route_is_classified(method: str, path: str) -> bool:
    if method.upper()=='POST' and _rest_auth_path(path)=='/agent/reflection':return True
    """Allow only R3-supported or frozen-external REST surfaces in NATIVE.

    A false result is intentionally a refusal, not a legacy fallback.  The
    explicit allowlist also makes new future REST routes fail closed until a
    work order classifies their memory authority.
    """
    normalized = _rest_auth_path(path)
    method = method.upper()
    exact = {
        ("GET", "/health"), ("GET", "/profiles"), ("GET", "/config"),
        ("GET", "/embedder/check"),
        ("GET", "/retrieve/profiles"), ("POST", "/agent/ingest"),
        ("POST", "/agent/query"), ("POST", "/retrieve"),
        ("POST", "/agent/chat/exchange"), ("GET", "/agent/continuation"),
        ("POST", "/agent/chat/query"), ("POST", "/agent/chat/archive"),
        ("POST", "/spine/submit_task"), ("GET", "/spine/operations"),
        ("POST", "/tool/ingest"),
        ("POST", "/workspace/motif_merges/decide"),
    }
    if (method, normalized) in exact:
        return True
    parts = normalized.strip('/').split('/')
    if (method == 'GET' and len(parts) == 5 and parts[0] == 'workspace'
            and parts[2] == 'domain' and parts[4] in {'motif_entropy', 'motif_merges'}):
        return True
    if len(parts) >= 4 and parts[0] == 'workspace' and parts[2] == 'collective':
        if method == 'GET' and ((len(parts) == 4 and parts[3] in {'status','packets','events'})
                or (len(parts) == 5 and parts[3] == 'events')):
            return True
        if method == 'POST' and len(parts) == 4 and parts[3] == 'reingest':
            return True
    if parts and parts[0] == 'archive':
        if method == 'GET' and len(parts) == 4 and parts[3] == 'documents':
            return True
        if method in {'GET','DELETE'} and len(parts) == 5 and parts[3] == 'document':
            return True
    if method == 'GET' and len(parts) == 4 and parts[:2] == ['promote','suggestions']:
        return True
    return (method, normalized) in NATIVE_EXPLICIT_ARCHIVE_REST_ROUTES


def _validate_path_component(name: str, label: str = "identifier") -> str:
    """Reject path-separator characters and traversal sequences in user input."""
    try:
        return validate_structural_path_component(name, label)
    except ValueError as exc:
        if name == ".":
            raise HTTPException(400, f"Invalid {label}: must not be '.'") from exc
        raise HTTPException(400, f"Invalid {label}: must not contain path separators or '..'")


DATA_DIR = os.path.normpath(
    os.environ.get("TORMENT_DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "data"))
)


def _safe_join_data_dir(*parts: str, validate_parts: bool = True) -> str:
    """Build a path under DATA_DIR with traversal protection.

    1. Optionally validates each user-supplied part via _validate_path_component
    2. Joins under DATA_DIR
    3. Normalizes/resolves
    4. Verifies the result stays under DATA_DIR

    Raises HTTPException 400 on any traversal attempt.
    """
    if validate_parts:
        for p in parts:
            _validate_path_component(p, "path component")
    joined = os.path.normpath(os.path.join(DATA_DIR, *parts))
    if not joined.startswith(DATA_DIR + os.sep) and joined != DATA_DIR:
        raise HTTPException(400, "Path escapes data directory")
    return joined


def _safe_log_value(value: str) -> str:
    """Escape CR/LF in values before logging to prevent log injection."""
    return str(value).replace("\r", "\\r").replace("\n", "\\n")


def _idempotency_key_from_request(request: Request) -> str | None:
    """Read the one REST mutation-key transport without logging its value."""

    # Unit-level endpoint characterization may pass a minimal request double;
    # its missing headers are equivalent to an absent optional header.
    headers = getattr(request, "headers", {})
    value = headers.get("Idempotency-Key")
    try:
        normalized = normalize_public_mutation_key(value)
    except PublicMutationKeyError as exc:
        raise HTTPException(status_code=400, detail="Invalid Idempotency-Key") from exc
    return None if normalized is None else normalized.value

# Apply optional preset profile (defaults only; explicit env vars always win)
ACTIVE_PROFILE = os.environ.get("TORMENT_PROFILE", "").strip().lower() or None
PROFILE_APPLIED = apply_profile_env(ACTIVE_PROFILE)
PROFILE_KNOWN = bool(ACTIVE_PROFILE) and (ACTIVE_PROFILE in PROFILES)
TEST_CONDITION = os.environ.get("TORMENT_TEST_CONDITION", "").strip()
SERVER_LAUNCHER_PATH = os.environ.get("TORMENT_SERVER_LAUNCHER_PATH", "").strip()


@asynccontextmanager
async def _fabric_lifespan(_: FastAPI):
    # Runtime construction is startup-owned, never import-owned.  The factory
    # only reads the B5 deployment resolver and refuses pending/corrupt
    # authority instead of silently constructing a legacy service.
    runtime=fabric.runtime()
    from .reflection_host import install as install_reflection
    try:
        install_reflection(runtime)
        yield
    finally:
        await _close_fabric_on_shutdown()


app = FastAPI(title="Torment Memory Fabric (TriOcta)", version='2.5.1', lifespan=_fabric_lifespan)


@app.middleware("http")
async def enforce_rest_auth_boundary(request: Request, call_next):
    """Require API-key auth for all non-public REST surfaces when enabled."""
    if AUTH_ENABLED and not is_public_safe_rest_route(request.method, request.url.path):
        try:
            request.state.torment_auth_context = resolve_request_context(request)
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=getattr(exc, "headers", None),
            )
    try:
        runtime = fabric.runtime()
        bound_home=request.headers.get('X-Torment-Home')
        if bound_home is not None and (not runtime.native_mode or bound_home != str(runtime.native_owner.authority_facts.core_id)):
            return JSONResponse(status_code=409,content={'detail':'client working state belongs to another native home'})
        if runtime.native_mode and not _native_rest_route_is_classified(request.method, request.url.path):
            return JSONResponse(
                status_code=409,
                content={"detail": "native public route is refused before legacy-memory effect"},
            )
    except PublicRuntimeStartupRefused as exc:
        _log.error("public runtime startup refused: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"detail": "public runtime startup refused"},
        )
    return await call_next(request)

app.add_middleware(QueryTimingMiddleware)


from .reflection_host import ReflectionRequest

@app.post('/agent/reflection')
def individual_reflection(req:ReflectionRequest,request:Request):
    from .reflection_host import handle
    return handle(req,request,service=__import__(__name__,fromlist=['app']))


@app.get('/agent/continuation')
def agent_continuation(request: Request, workspace_id: str, agent_id: str):
    from .auth import get_request_context
    get_request_context(request,workspace_id=workspace_id,agent_id=agent_id)
    runtime=fabric.runtime()
    if not runtime.native_mode:
        raise HTTPException(409,'Native continuation identity requires a native home')
    runtime.create_agent(workspace_id,agent_id)
    manager=vars(runtime).get('_numerical_continuity')
    if manager is None:
        raise HTTPException(409,'Start the native host with TORMENT_NUMERICAL_CONTINUATION=1')
    with manager.access(workspace_id,agent_id):
        _,chain,pending=manager.inspect(agent_id)
        latest=None if not chain else chain[-1][0]
        return dict(home_instance_id=str(runtime.native_owner.authority_facts.core_id),
            workspace_id=workspace_id,agent_id=agent_id,
            host_step=0 if latest is None else latest['host_step'],
            numerical_index=0 if latest is None else latest['index'],pending=bool(pending))


class _AppRuntimeProxy:
    """Keep existing endpoint call sites on one lazy public runtime surface."""

    def runtime(self):
        return create_public_runtime(DATA_DIR)

    def close(self) -> None:
        close_public_runtime(DATA_DIR)

    def __getattr__(self, name: str):
        return getattr(self.runtime(), name)


fabric = _AppRuntimeProxy()


def configure_app_public_runtime(configuration: PublicRuntimeConfiguration) -> None:
    """Host/test setup hook; it supplies proof facts but never selects mode."""
    configure_public_runtime(DATA_DIR, configuration)


def configure_app_public_runtime_from_host_environment() -> None:
    """Register optional host proof facts before this process starts serving."""

    configuration = load_public_runtime_configuration_from_host_environment()
    if configuration is not None:
        configure_app_public_runtime(configuration)


async def _close_fabric_on_shutdown() -> None:
    """Seal opt-in trajectory V2 tails before the service releases graphs."""
    errors = []
    manager=vars(fabric.runtime()).pop('_individual_reflection',None)
    if manager is not None:
        try:manager.close()
        except Exception as error:errors.append(('reflection',error))
    for name, store in tuple(_archive_stores.items()):
        try:
            store.close()
        except Exception as error:
            errors.append((name, error))
    _archive_stores.clear()
    try:
        fabric.close()
    except Exception as error:
        errors.append(("fabric", error))
    if errors:
        from .resource_cleanup import ResourceCloseError
        raise ResourceCloseError(errors, released=False) from errors[0][1]

thinking_controller = ThinkingController()


CANONICAL_COMPANION_RUNTIME_FLAGS = (
    "TORMENT_THINKING_ADVISORY",
    "TORMENT_SPINE_ENABLE",
    "TORMENT_IDENTITY_SENSITIVE",
    "TORMENT_ARCHIVE_RECALL",
    "TORMENT_LIVE_SOCIAL",
    "TORMENT_SRG_COGNITION",
    "TORMENT_CONTEXTUAL_ABSTENTION",
    "TORMENT_SQLITE_INDEX_ENABLE",
    "TORMENT_COMPRESS_MIN_STEP",
    "TORMENT_COGNITION_SHAPING_V2",
    "TORMENT_COGNITION_CORE_SHAPING_V1",
    "TORMENT_GEOMETRIC_MEMORY_SHAPING_V1",
    "TORMENT_GEOMETRIC_RELATIONAL_PROMINENCE_SHAPING_V1",
    "TORMENT_RELATIONAL_AMBIGUITY_PROMINENCE_V1",
    "TORMENT_AMBIGUITY_CONTEXT_DIVERSITY_V1",
    "TORMENT_PARTICIPATION_GUIDANCE_V1",
)


_THINKING_CONTROLLER_IMPORT_FLAGS = {
    "TORMENT_SPINE_ENABLE": "_SPINE_ENABLE",
    "TORMENT_IDENTITY_SENSITIVE": "_IDENTITY_SENSITIVE_ENABLE",
    "TORMENT_ARCHIVE_RECALL": "_ARCHIVE_RECALL_ENABLE",
    "TORMENT_LIVE_SOCIAL": "_LIVE_SOCIAL_ENABLE",
    "TORMENT_SRG_COGNITION": "_SRG_COGNITION_ENABLE",
    "TORMENT_COGNITION_SHAPING_V2": "_COGNITION_SHAPING_V2_ENABLE",
    "TORMENT_COGNITION_CORE_SHAPING_V1": "_COGNITION_CORE_SHAPING_V1_ENABLE",
    "TORMENT_GEOMETRIC_MEMORY_SHAPING_V1": "_GEOMETRIC_MEMORY_SHAPING_V1_ENABLE",
    "TORMENT_GEOMETRIC_RELATIONAL_PROMINENCE_SHAPING_V1": "_GEOMETRIC_RELATIONAL_PROMINENCE_SHAPING_V1_ENABLE",
    "TORMENT_RELATIONAL_AMBIGUITY_PROMINENCE_V1": "_RELATIONAL_AMBIGUITY_PROMINENCE_V1_ENABLE",
    "TORMENT_AMBIGUITY_CONTEXT_DIVERSITY_V1": "_AMBIGUITY_CONTEXT_DIVERSITY_V1_ENABLE",
    "TORMENT_PARTICIPATION_GUIDANCE_V1": "_PARTICIPATION_GUIDANCE_V1_ENABLE",
}


def _runtime_flag_entry(value: Any, read_timing: str, source: str) -> Dict[str, Any]:
    return {
        "effective_value": value,
        "read_timing": read_timing,
        "source": source,
    }


def build_companion_runtime_flags() -> Dict[str, Dict[str, Any]]:
    """Report the values loaded by the currently running process."""
    flags: Dict[str, Dict[str, Any]] = {
        "TORMENT_THINKING_ADVISORY": _runtime_flag_entry(
            bool(_spine_module._THINKING_ADVISORY_ENABLE),
            "import_time",
            "torment_service.spine._THINKING_ADVISORY_ENABLE",
        ),
        "TORMENT_CONTEXTUAL_ABSTENTION": _runtime_flag_entry(
            bool(_spine_module.contextual_abstention_enabled()),
            "per_request",
            "torment_service.spine.contextual_abstention_enabled()",
        ),
        "TORMENT_SQLITE_INDEX_ENABLE": _runtime_flag_entry(
            bool(getattr(fabric, "_sqlite_enable", False)),
            "service_start",
            "torment_service.app.fabric._sqlite_enable",
        ),
        "TORMENT_COMPRESS_MIN_STEP": _runtime_flag_entry(
            int(getattr(fabric, "_compress_min_step", 0)),
            "service_start",
            "torment_service.app.fabric._compress_min_step",
        ),
        "TORMENT_DATA_DIR": _runtime_flag_entry(
            DATA_DIR,
            "service_start",
            "torment_service.app.DATA_DIR",
        ),
        "TORMENT_TEST_CONDITION": _runtime_flag_entry(
            TEST_CONDITION,
            "service_start",
            "torment_service.app.TEST_CONDITION",
        ),
        "TORMENT_SERVER_LAUNCHER_PATH": _runtime_flag_entry(
            SERVER_LAUNCHER_PATH,
            "service_start",
            "torment_service.app.SERVER_LAUNCHER_PATH",
        ),
    }
    for env_name, attr_name in _THINKING_CONTROLLER_IMPORT_FLAGS.items():
        flags[env_name] = _runtime_flag_entry(
            bool(getattr(_thinking_controller_module, attr_name)),
            "import_time",
            f"torment_service.thinking_controller.{attr_name}",
        )
    return flags


@app.get("/workspace/{workspace_id}/embed_audit")
def workspace_embed_audit(workspace_id: str) -> Dict[str, Any]:
    """Return persisted embedding health index for a workspace (fast; no scan)."""
    path = _safe_join_data_dir("workspaces", workspace_id, "embed_audit.json")
    if not os.path.exists(path):
        return {
            "ok": False,
            "workspace_id": workspace_id,
            "detail": "No audit found yet. Run /workspace/repair_embeddings with mode=scan or repair.",
        }
    with open(path, "r", encoding="utf-8") as f:
        payload = json.load(f)
    payload["ok"] = True
    return payload


@app.get("/workspaces/embed_audit_summary")
def workspaces_embed_audit_summary(limit: int = 200) -> Dict[str, Any]:
    """Return embedding audit summaries across workspaces (fast; no scan)."""
    wroot = os.path.join(DATA_DIR, "workspaces")
    out: List[Dict[str, Any]] = []
    if not os.path.isdir(wroot):
        return {"ok": True, "workspaces": out}
    for wsid in sorted(os.listdir(wroot)):
        if len(out) >= int(limit):
            break
        path = os.path.join(wroot, wsid, "embed_audit.json")
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            payload["ok"] = True
            out.append(payload)
        except Exception:
            continue
    return {"ok": True, "workspaces": out}

# -------------------- models --------------------
class WorkspaceCreateReq(BaseModel):
    workspace_id: str = Field(default="default")
    domains: Optional[List[str]] = None  # if provided, only these domains are created (default: all 5)



class WorkspaceCloneReq(BaseModel):
    source_workspace_id: str
    target_workspace_id: str
    include_private: bool = True
    include_shared: bool = True
    reembed: bool = True
    reembed_mode: str = "selective"  # selective|all


class WorkspaceRepairReq(BaseModel):
    workspace_id: str
    mode: str = "scan"  # scan|repair
    include_private: bool = True
    include_shared: bool = True
    limit: Optional[int] = None

class WorkspaceMaintenanceReq(BaseModel):
    workspace_id: str
    mode: str = "scan_embeddings"  # scan_embeddings|repair_embeddings|compact_indexes
    include_private: bool = True
    include_shared: bool = True
    limit: Optional[int] = None

class AgentCreateReq(BaseModel):
    workspace_id: str = Field(default="default")
    agent_id: str
    seed: Optional[Dict[str, Any]] = None
    initial_overlay: Optional[Dict[str, float]] = None

class IngestReq(BaseModel):
    workspace_id: str = Field(default="default")
    agent_id: str
    text: str
    step: int = Field(default=0)
    domain_id: Optional[str] = None
    scope: str = Field(default="private")  # private | shared (shared requires policy later)
    supplied_summary: Optional[str] = None
    supplied_embedding: Optional[List[float]] = None


class IngestRouteProbeReq(BaseModel):
    workspace_id: str = Field(default="default")
    agent_id: str
    operation: str = Field(default="ingest")
    text: str = Field(default="")
    step: int = Field(default=0)
    domain_id: Optional[str] = None
    scope: str = Field(default="private")
    supplied_summary: Optional[str] = None


_AGENT_INGEST_SPINE_RESPONSE_FIELDS = (
    "ok",
    "allowed",
    "path",
    "escalated",
    "result_code",
    "decision_code",
    "escalation_reasons",
)
_READ_ONLY_INGEST_RESULT_CODES = {"cognition", "no_op", "none"}
_INGEST_READ_ONLY_FAILURE_REASON = (
    "Explicit ingest resolved to read-only cognition path; no memory was written"
)


def _project_agent_ingest_response(resp: Any) -> Dict[str, Any]:
    """Return the legacy ingest result plus safe Spine outcome metadata."""
    result = getattr(resp, "result", {})
    projected: Dict[str, Any] = dict(result) if isinstance(result, dict) else {}

    for field in _AGENT_INGEST_SPINE_RESPONSE_FIELDS:
        value = getattr(resp, field, None)
        if value is not None:
            projected[field] = value

    reason = getattr(resp, "reason", "")
    if reason and "reason" not in projected:
        projected["reason"] = reason

    # Spine full-cognition ingest handling is read-only. Surface that
    # as response metadata so clients need not equate HTTP 200 with storage.
    if (
        getattr(resp, "operation", "") == "ingest"
        and "stored" not in projected
        and "reinforced" not in projected
        and (
            getattr(resp, "path", "") == "full"
            or getattr(resp, "result_code", "") in _READ_ONLY_INGEST_RESULT_CODES
        )
    ):
        projected["stored"] = False
        projected["reinforced"] = False
        if bool(getattr(resp, "ok", False)):
            projected["ok"] = False
            projected["failure"] = True
            projected["refused"] = True
            projected.setdefault("reason", _INGEST_READ_ONLY_FAILURE_REASON)

    return projected


class QueryReq(BaseModel):
    workspace_id: str = Field(default="default")
    agent_id: str
    query: str
    top_k: int = Field(default=8)
    domain_id: Optional[str] = None
    peek_bridges: bool = Field(default=False)
    explain: bool = Field(default=False)
    continuity_debug: bool = Field(default=False)

class FeedbackReq(BaseModel):
    workspace_id: str = Field(default="default")
    agent_id: str
    retrieved_ids: List[int] = Field(default_factory=list)
    used_successfully: bool = False
    user_confirmed: bool = False
    contradiction_detected: bool = False
    novel_motif_created: bool = False
    shared_memory_used: bool = False
    bridges_used: Optional[List[Dict[str, str]]] = None



class MotifMergeDecideReq(BaseModel):
    workspace_id: str = Field(default="default")
    agent_id: Optional[str] = None
    domain_id: str
    suggestion_id: str
    decision: str  # approve | reject | reset
    note: str = Field(default="")


class ConflictDecideReq(BaseModel):
    workspace_id: str = Field(default="default")
    domain_id: str
    conflict_id: str
    decision: str  # keep_a | keep_b | fork | merge | demote_both | reject
    note: str = Field(default="")

class ProposeShareReq(BaseModel):
    workspace_id: str = Field(default="default")
    agent_id: str
    summary: str
    domain_id: Optional[str] = None
    mtype: str = Field(default="fact")
    confidence: float = Field(default=0.6)
    strength: float = Field(default=0.6)
    supplied_embedding: Optional[List[float]] = None

class ProcessProposalsReq(BaseModel):
    workspace_id: str = Field(default="default")
    domain_id: str
    max_to_process: int = Field(default=200)
    sim_threshold: float = Field(default=0.90)
    min_distinct_agents: int = Field(default=0)
    step: Optional[int] = Field(default=None, description="Explicit sim step for deterministic replay; defaults to int(time.time())")




class DecideBridgeReq(BaseModel):
    workspace_id: str = Field(default="default")
    from_domain: str
    from_motif: str
    to_domain: str
    to_motif: str
    decision: str  # approve|reject|reset

class ApproveDomainSuggestionReq(BaseModel):
    workspace_id: str = Field(default="default")
    domain_id: str


class TraceReq(BaseModel):
    workspace_id: str = Field(default="default")
    agent_id: str
    query: str
    eids: List[int] = Field(default_factory=list)
    domain_id: Optional[str] = None
    memory_plan: Optional[Dict[str, Any]] = None

class ChainReq(BaseModel):
    workspace_id: str = Field(default="default")
    eid: int
    scope: str = Field(default="shared")  # shared|private
    domain_id: Optional[str] = None       # for shared
    agent_id: Optional[str] = None        # for private

class TraceFullReq(BaseModel):
    workspace_id: str = Field(default="default")
    eid: int
    scope: str = Field(default="shared")  # shared|private
    domain_id: Optional[str] = None
    agent_id: Optional[str] = None
    depth: int = Field(default=2, ge=0, le=6)
    explain: bool = Field(default=False)
    export: str = Field(default="none")  # none|json|dot

class TraceBundleReq(BaseModel):
    workspace_id: str = Field(default="default")
    eid: int
    scope: str = Field(default="shared")  # shared|private
    domain_id: Optional[str] = None
    agent_id: Optional[str] = None
    depth: int = Field(default=2, ge=0, le=6)
    explain: bool = Field(default=False)
    export: str = Field(default="bundle")  # bundle|none


class TraceViewReq(BaseModel):
    workspace_id: str = Field(default="default")
    eid: int
    scope: str = Field(default="shared")  # shared|private
    domain_id: Optional[str] = None
    agent_id: Optional[str] = None
    depth: int = Field(default=2, ge=0, le=6)
    explain: bool = Field(default=False)

class DecideProposalReq(BaseModel):
    workspace_id: str = Field(default="default")
    domain_id: str
    proposal_id: str
    decision: str  # approve|reject
    note: Optional[str] = None

# -------------------- endpoints --------------------
@app.get("/health")
def health() -> Dict[str, Any]:
    runtime_mode = fabric.runtime().mode.value
    embedder = getattr(getattr(fabric, "kernel", None), "embedder", None)
    info = {
        "provider": str(getattr(embedder, "provider", "")),
        "model": str(getattr(embedder, "model", "")),
        "dim": int(getattr(embedder, "dim", 0) or 0),
        "cache_size": int(getattr(embedder, "max_size", 0) or 0),
    }
    degraded = bool(getattr(fabric, "embedder_error", "")) and (str(getattr(fabric, "requested_embed_provider", "hash")).strip().lower() not in ("hash", "det", "deterministic"))

    ws_meta = []
    try:
        ws_meta = fabric.list_workspaces_meta()
    except Exception:
        ws_meta = []
    sample_n = int(os.environ.get("TORMENT_HEALTH_WORKSPACE_SAMPLE", "10") or 10)
    ws_sample = ws_meta[:max(0, sample_n)]

    # Optional: include persisted embedding audit summaries in /health (fast; no scan)
    include_audits = str(os.environ.get("TORMENT_HEALTH_INCLUDE_AUDITS", "")).strip().lower() in ("1","true","yes","on")
    audit_sample = []
    audit_count = 0
    audit_dirty_count = 0
    if include_audits:
        try:
            wroot = os.path.join(DATA_DIR, "workspaces")
            if os.path.isdir(wroot):
                sample_m = int(os.environ.get("TORMENT_HEALTH_AUDIT_SAMPLE", "10") or 10)
                for wsid in sorted(os.listdir(wroot)):
                    path = os.path.join(wroot, wsid, "embed_audit.json")
                    if not os.path.exists(path):
                        continue
                    try:
                        with open(path, "r", encoding="utf-8") as f:
                            payload = json.load(f)
                        audit_count += 1
                        if bool(payload.get("dirty", False)):
                            audit_dirty_count += 1
                        if len(audit_sample) < max(0, sample_m):
                            # keep payload light in /health
                            audit_sample.append({
                                "workspace_id": payload.get("workspace_id", wsid),
                                "updated_ts": payload.get("updated_ts", ""),
                                "dirty": bool(payload.get("dirty", False)),
                                "total_nodes": int(payload.get("total_nodes", 0) or 0),
                                "counts": payload.get("counts", {}),
                            })
                    except Exception:
                        continue
        except Exception:
            audit_sample = []
            audit_count = 0
            audit_dirty_count = 0


    return {
        "ok": True,
        "public_memory_mode": runtime_mode,
        "version": app.version,
        "profile": {
            "name": ACTIVE_PROFILE or "",
            "known": bool(PROFILE_KNOWN),
            "applied_count": int(len(PROFILE_APPLIED)),
            "applied_keys": list(PROFILE_APPLIED.keys())[:40],
        },
        "workspace_meta_count": int(len(ws_meta)),
        "workspace_meta_sample": ws_sample,
        "embed_audit_count": int(audit_count) if include_audits else None,
        "embed_audit_dirty_count": int(audit_dirty_count) if include_audits else None,
        "embed_audit_sample": audit_sample if include_audits else None,
        "embedder": info,
        "embedder_degraded": degraded,
        "embedder_error": "embedder degraded" if degraded else "",
        "requested_embedder": {
            "provider": str(getattr(fabric, "requested_embed_provider", "")),
            "model": str(getattr(fabric, "requested_embed_model", "")),
            "strict": str(os.environ.get("TORMENT_EMBED_STRICT") or "").strip() in ("1", "true", "yes", "on"),
        },
        "auth": {
            "enabled": AUTH_ENABLED,
            "configured_keys": get_key_store().stats()["configured_keys"] if AUTH_ENABLED else 0,
        },
        "locks": fabric.locks.stats(),
    }




@app.get("/profiles")
def profiles() -> Dict[str, Any]:
    """Return built-in profile definitions and the currently active profile (if any)."""
    return {
        "ok": True,
        "active": {
            "name": ACTIVE_PROFILE or "",
            "known": bool(PROFILE_KNOWN),
            "applied_count": int(len(PROFILE_APPLIED)),
            "applied": PROFILE_APPLIED,
        },
        "profiles": PROFILES,
    }


@app.get("/config")
def config(request: Request) -> Dict[str, Any]:
    """Return a UI-friendly view of effective configuration.

    Read-only. Helps users/UI understand what settings are active, and where
    each value came from (default / profile_default / env_override).
    """
    ctx = get_request_context(request)
    result = build_config_view(
        active_profile=ACTIVE_PROFILE,
        profile_applied=PROFILE_APPLIED,
        profile_known=PROFILE_KNOWN,
        data_dir=DATA_DIR,
    )
    if ctx.trust_tier < TRUST_OPERATOR:
        # Project only this HTTP value; retain the raw builder's dictionaries.
        result = {**result, "effective": {
            **result["effective"],
            "TORMENT_DATA_DIR": {**result["effective"]["TORMENT_DATA_DIR"], "value": "<redacted>"},
        }}
    return result

@app.get("/workspaces/meta")
def workspaces_meta() -> Dict[str, Any]:
    """List persisted workspace embedding locks/metadata."""
    meta = fabric.list_workspaces_meta()
    return {"ok": True, "count": int(len(meta)), "workspaces": meta}


def _embedder_actionable_hint(provider: str, err: str) -> str:
    p = (provider or "").strip().lower()
    e = (err or "").lower()
    if p == "st":
        if "sentence_transformers" in e or "sentence-transformers" in e or "no module named" in e:
            return "Install sentence-transformers: pip install sentence-transformers"
    if p == "ollama":
        if "connection refused" in e or "timed out" in e or "urlopen error" in e:
            return "Check Ollama is running and TORMENT_OLLAMA_URL is correct (default http://127.0.0.1:11434)."
        if "404" in e or "not found" in e:
            return "Ollama endpoint not found. Expected POST /api/embeddings on the Ollama server."
    return ""


@app.get("/embedder/check")
def embedder_check() -> Dict[str, Any]:
    """One-shot embedding diagnostic: embeds a probe string and reports dim + latency."""
    import time as _time

    embedder = getattr(getattr(fabric, "kernel", None), "embedder", None)
    provider = str(getattr(embedder, "provider", "")) if embedder else ""
    model = str(getattr(embedder, "model", "")) if embedder else ""
    t0 = _time.perf_counter()
    try:
        v = embedder.embed("dim_probe") if embedder else None
        dt_ms = (_time.perf_counter() - t0) * 1000.0
        dim = int(getattr(embedder, "dim", 0) or (len(v) if v is not None else 0))
        # Ensure vector-like
        ok = True
        return {
            "ok": ok,
            "provider": provider,
            "model": model,
            "dim": dim,
            "elapsed_ms": float(dt_ms),
            "degraded": bool(getattr(fabric, "embedder_error", "")),
            "error": "",
            "hint": "",
        }
    except Exception as e:
        dt_ms = (_time.perf_counter() - t0) * 1000.0
        _log.exception("Embedder check failed (provider=%s, model=%s)", provider, model)
        # Build hint from error internally but don't expose raw error to caller
        internal_err = f"{type(e).__name__}: {e}"
        hint = _embedder_actionable_hint(provider, internal_err)
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "dim": int(getattr(embedder, "dim", 0) or 0) if embedder else 0,
            "elapsed_ms": float(dt_ms),
            "degraded": bool(getattr(fabric, "embedder_error", "")),
            "error": "Embedder check failed",
            "hint": hint,
        }



@app.post("/workspace/create")
def workspace_create(req: WorkspaceCreateReq, request: Request) -> Dict[str, Any]:
    require_request_trust(request, "workspace_create", workspace_id=req.workspace_id)
    try:
        validate_portable_new_identifier(req.workspace_id, "workspace_id")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    ws = fabric.get_workspace(req.workspace_id, domains=req.domains)
    return {"workspace_id": ws.workspace_id, "domains": ws.domains}


@app.post("/workspace/clone")
def workspace_clone(req: WorkspaceCloneReq, request: Request) -> Dict[str, Any]:
    require_request_trust(request, "workspace_clone", workspace_id=req.target_workspace_id)
    return fabric.clone_workspace(
        source_workspace_id=req.source_workspace_id,
        target_workspace_id=req.target_workspace_id,
        include_private=req.include_private,
        include_shared=req.include_shared,
        reembed=req.reembed,
        reembed_mode=req.reembed_mode,
    )


@app.post("/workspace/repair_embeddings")
def workspace_repair_embeddings(req: WorkspaceRepairReq, request: Request) -> Dict[str, Any]:
    """Scan or repair embeddings for a workspace without cloning."""
    mode = (req.mode or "scan").strip().lower()
    if mode == "scan":
        require_request_trust(request, "embedding_audit", workspace_id=req.workspace_id)
    elif mode == "repair":
        require_request_trust(request, "embedding_repair", workspace_id=req.workspace_id)
    return fabric.repair_embeddings(
        workspace_id=req.workspace_id,
        mode=req.mode,
        include_private=req.include_private,
        include_shared=req.include_shared,
        limit=req.limit,
    )

@app.post("/workspace/repair_embeddings/job")
def workspace_repair_embeddings_job(req: WorkspaceRepairReq, request: Request) -> Dict[str, Any]:
    """Start an async scan/repair job and return a job_id."""
    require_request_trust(request, "embedding_repair", workspace_id=req.workspace_id)
    return fabric.start_repair_embeddings_job(
        workspace_id=req.workspace_id,
        mode=req.mode,
        include_private=req.include_private,
        include_shared=req.include_shared,
        limit=req.limit,
    )

@app.get("/workspace/repair_embeddings/jobs")
def repair_jobs() -> Dict[str, Any]:
    return {"jobs": fabric.list_repair_jobs()}

@app.get("/workspace/repair_embeddings/job/{job_id}")
def repair_job(job_id: str) -> Dict[str, Any]:
    return fabric.get_repair_job(job_id)


@app.post("/workspace/repair_embeddings/job/{job_id}/cancel")
def cancel_repair_job(job_id: str, request: Request) -> Dict[str, Any]:
    require_request_trust(request, "embedding_repair_cancel")
    return fabric.cancel_repair_job(job_id)





@app.post("/workspace/maintenance")
def workspace_maintenance(req: WorkspaceMaintenanceReq, request: Request) -> Dict[str, Any]:
    """Unified maintenance endpoint (simple UX wrapper)."""
    require_request_trust(request, "workspace_maintenance", workspace_id=req.workspace_id)
    mode = (req.mode or "").strip().lower()
    if mode in ("scan_embeddings", "scan"):
        return fabric.repair_embeddings(
            workspace_id=req.workspace_id,
            mode="scan",
            include_private=req.include_private,
            include_shared=req.include_shared,
            limit=req.limit,
        )
    if mode in ("repair_embeddings", "repair"):
        return fabric.repair_embeddings(
            workspace_id=req.workspace_id,
            mode="repair",
            include_private=req.include_private,
            include_shared=req.include_shared,
            limit=req.limit,
        )
    if mode in ("compact_indexes", "compact"):
        # Placeholder: graph/index compaction can be added later without changing the UX surface.
        return {"ok": True, "workspace_id": req.workspace_id, "mode": "compact_indexes", "detail": "No-op (not implemented yet)."}
    raise HTTPException(status_code=400, detail=f"Unknown maintenance mode: {req.mode}")


@app.post("/workspace/maintenance/job")
def workspace_maintenance_job(req: WorkspaceMaintenanceReq, request: Request) -> Dict[str, Any]:
    """Unified async maintenance job starter."""
    require_request_trust(request, "workspace_maintenance", workspace_id=req.workspace_id)
    mode = (req.mode or "").strip().lower()
    if mode in ("scan_embeddings", "scan"):
        out = fabric.start_repair_embeddings_job(
            workspace_id=req.workspace_id,
            mode="scan",
            include_private=req.include_private,
            include_shared=req.include_shared,
            limit=req.limit,
        )
        out.update({"ok": True, "maintenance_mode": "scan_embeddings", "job_kind": "repair_embeddings"})
        return out
    if mode in ("repair_embeddings", "repair"):
        out = fabric.start_repair_embeddings_job(
            workspace_id=req.workspace_id,
            mode="repair",
            include_private=req.include_private,
            include_shared=req.include_shared,
            limit=req.limit,
        )
        out.update({"ok": True, "maintenance_mode": "repair_embeddings", "job_kind": "repair_embeddings"})
        return out
    if mode in ("compact_indexes", "compact"):
        raise HTTPException(status_code=400, detail="compact_indexes is not implemented yet (no async job).")
    raise HTTPException(status_code=400, detail=f"Unknown maintenance mode: {req.mode}")
@app.get("/workspace/clone/jobs")
def clone_jobs() -> Dict[str, Any]:
    return {"jobs": fabric.list_clone_jobs()}

@app.get("/workspace/clone/job/{job_id}")
def clone_job(job_id: str) -> Dict[str, Any]:
    return fabric.get_clone_job(job_id)

@app.get("/workspace/{workspace_id}/domains")
def list_domains(workspace_id: str) -> Dict[str, Any]:
    ws = fabric.get_workspace(workspace_id)
    return {"workspace_id": ws.workspace_id, "domains": ws.domains}

@app.post("/agent/create")
def agent_create(req: AgentCreateReq, request: Request) -> Dict[str, Any]:
    require_request_trust(
        request,
        "agent_create",
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
    )
    options = {} if req.initial_overlay is None else {"initial_overlay": req.initial_overlay}
    ident = fabric.create_agent(req.workspace_id, req.agent_id, seed=req.seed, **options)
    return {"workspace_id": ident.workspace_id, "agent_id": ident.agent_id, "seed": ident.seed, "overlay": ident.overlay}

@app.get("/agent/{agent_id}/identity")
def get_identity(agent_id: str, workspace_id: str = "default") -> Dict[str, Any]:
    try:
        ident = fabric.ident_store.load(workspace_id, agent_id)
    except PersistentIdentityCollisionError as exc:
        raise HTTPException(
            status_code=409,
            detail="Persistent identity conflicts with the requested logical identifier",
        ) from exc
    if ident is None:
        raise HTTPException(status_code=404, detail="Unknown agent_id")
    return {"workspace_id": ident.workspace_id, "agent_id": ident.agent_id, "seed": ident.seed, "overlay": ident.overlay, "updated_ts": ident.updated_ts}


@app.get("/agent/{agent_id}/roles")
def get_roles(agent_id: str, workspace_id: str = "default") -> Dict[str, Any]:
    """Return the soft role profile for character continuity (guidance signal)."""
    try:
        rp = fabric.role_store.load(workspace_id, agent_id)
    except Exception:
        raise HTTPException(status_code=404, detail="Unknown agent_id")
    try:
        from .roles import dominant_role
        dom = dominant_role(rp)
    except Exception:
        dom = "explorer"
    return {
        "workspace_id": workspace_id,
        "agent_id": agent_id,
        "dominant_role": dom,
        "scores": rp.scores,
        "samples": rp.samples,
        "created_ts": rp.created_ts,
        "updated_ts": rp.updated_ts,
    }

@app.get("/agent/{agent_id}/character/state")
def get_character_state(agent_id: str, workspace_id: str = "default") -> Dict[str, Any]:
    """Return the living character self-state: drift, basin, tiers, phase timing."""
    from .character import build_self_state
    ident = fabric.ident_store.load(workspace_id, agent_id)
    if ident is None:
        raise HTTPException(status_code=404, detail="Unknown agent_id")
    seed_id = None
    if ident.seed and isinstance(ident.seed, dict):
        seed_id = ident.seed.get("seed_id")
    return build_self_state(
        workspace_id, agent_id, fabric.character_store,
        seed_id=seed_id,
        phase_timers=fabric._phase_timers,
        srg_enable=fabric._srg_enable,
    )


@app.get("/agent/{agent_id}/character/seed")
def get_character_seed(agent_id: str, workspace_id: str = "default") -> Dict[str, Any]:
    """Return the character seed metadata (read-only)."""
    ident = fabric.ident_store.load(workspace_id, agent_id)
    if ident is None:
        raise HTTPException(status_code=404, detail="Unknown agent_id")
    seed_id = None
    if ident.seed and isinstance(ident.seed, dict):
        seed_id = ident.seed.get("seed_id")
    if not seed_id:
        return {"workspace_id": workspace_id, "agent_id": agent_id, "seed": None}
    seed = fabric.character_store.load_seed(workspace_id, seed_id)
    if seed is None:
        return {"workspace_id": workspace_id, "agent_id": agent_id, "seed": None}
    return {
        "workspace_id": workspace_id,
        "agent_id": agent_id,
        "seed": seed.to_dict(),
    }


# ── Memory Governance ─────────────────────────────────────────────────────


class GovernanceSetRequest(BaseModel):
    workspace_id: str
    agent_id: str
    eid: int
    flags: Dict[str, bool] = Field(
        ...,
        description="Partial governance flag updates. Only specified flags are changed.",
    )
    actor: str = Field("operator", description="Who initiated the change.")
    source: str = Field("api", description="Where the change came from.")


@app.post("/memory/governance/set")
def set_governance_flags(req: GovernanceSetRequest, request: Request) -> Dict[str, Any]:
    """Legacy governance set endpoint — now shimmed through Spine governance."""
    from .spine import SpineRequest, submit_task

    ctx = get_request_context(request, workspace_id=req.workspace_id, agent_id=req.agent_id)
    spine_req = SpineRequest(
        workspace_id=req.workspace_id, agent_id=req.agent_id,
        operation="memory_governance_set",
        payload={
            "eid": req.eid, "flags": req.flags,
            "actor": req.actor, "source": req.source,
        },
    )
    resp = submit_task(spine_req, fabric, ctx)
    if not resp.allowed:
        raise HTTPException(status_code=403, detail=resp.reason)
    if not resp.ok:
        detail = resp.reason or resp.result.get("reason", "Governance update failed")
        status = resp.http_status if resp.http_status else 500
        raise HTTPException(status_code=status, detail=detail)
    # Backward-compatible: return the Fabric result directly
    # The fast handler returns {"ok": True, "eid": ..., "audit": ...}
    return resp.result


@app.get("/memory/governance/get")
def get_governance_flags(
    workspace_id: str,
    agent_id: str,
    eid: int,
) -> Dict[str, Any]:
    """Read governance flags for a specific memory."""
    from .governance import resolve_governance

    ak = fabric._agent_key(workspace_id, agent_id)
    graph = fabric.private_graphs.get(ak)
    if graph is None:
        raise HTTPException(status_code=404, detail="Agent graph not found")

    ent = graph.entities.get(eid)
    if ent is None:
        raise HTTPException(status_code=404, detail=f"Memory eid={eid} not found")

    gov = resolve_governance(ent.payload)
    return {
        "eid": eid,
        "agent_id": agent_id,
        "governance": gov.to_dict(),
    }


@app.get("/workspace/{workspace_id}/governance/audit")
def governance_audit(workspace_id: str, limit: int = 50) -> Dict[str, Any]:
    """Return recent governance change audit records for a workspace."""
    from .governance import GovernanceAuditLog

    audit_log = GovernanceAuditLog(data_dir=DATA_DIR, workspace_id=workspace_id)
    records = audit_log.recent(limit=limit)
    return {
        "workspace_id": workspace_id,
        "count": len(records),
        "records": records,
    }


# ── Collective (Hivemind) ─────────────────────────────────────────────────

@app.get("/workspace/{workspace_id}/collective/status")
def collective_status(workspace_id: str) -> Dict[str, Any]:
    """Return collective field summary: packet/event counts, active agents/domains."""
    if not fabric._hivemind_enable:
        return {"enabled": False, "workspace_id": workspace_id}
    field = fabric._get_collective_field(workspace_id)
    result = field.status()
    result["enabled"] = True
    return result


@app.get("/workspace/{workspace_id}/collective/packets")
def collective_packets(
    workspace_id: str,
    domain: Optional[str] = None,
    agent: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    """Return recent resonance packets, optionally filtered by domain or agent."""
    if not fabric._hivemind_enable:
        return {"enabled": False, "packets": []}
    field = fabric._get_collective_field(workspace_id)
    if domain:
        pkts = field.packets_by_domain(domain, limit=limit)
    elif agent:
        pkts = field.packets_by_agent(agent, limit=limit)
    else:
        pkts = field.recent_packets(limit=limit)
    return {"enabled": True, "count": len(pkts), "packets": pkts}


@app.get("/workspace/{workspace_id}/collective/events")
def collective_events(
    workspace_id: str,
    domain: Optional[str] = None,
    limit: int = 20,
) -> Dict[str, Any]:
    """Return recent convergence events."""
    if not fabric._hivemind_enable:
        return {"enabled": False, "events": []}
    field = fabric._get_collective_field(workspace_id)
    if domain:
        events = field.events_by_domain(domain, limit=limit)
    else:
        events = field.recent_events(limit=limit)
    return {"enabled": True, "count": len(events), "events": events}


@app.get("/workspace/{workspace_id}/collective/events/{event_id}")
def collective_event_detail(workspace_id: str, event_id: str) -> Dict[str, Any]:
    """Return a single convergence event by ID."""
    if not fabric._hivemind_enable:
        raise HTTPException(status_code=404, detail="Hivemind not enabled")
    field = fabric._get_collective_field(workspace_id)
    event = field.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")
    return event


class CollectiveReingestRequest(BaseModel):
    agent_id: str = Field(..., description="Target agent to receive the echo.")
    event_id: str = Field(..., description="Convergence event ID to reingest.")
    echo_strength_override: Optional[float] = Field(
        None,
        description="Optional echo strength override (capped at 0.40).",
    )


@app.post("/workspace/{workspace_id}/collective/reingest")
def collective_reingest(workspace_id: str, req: CollectiveReingestRequest, request: Request) -> Dict[str, Any]:
    """Legacy collective reingest endpoint — now shimmed through Spine governance."""
    from .spine import SpineRequest, submit_task
    ctx = get_request_context(request, workspace_id=workspace_id, agent_id=req.agent_id)
    if not fabric._hivemind_enable:
        raise HTTPException(status_code=404, detail="Hivemind not enabled")
    spine_req = SpineRequest(
        workspace_id=workspace_id, agent_id=req.agent_id,
        operation="collective_reingest",
        payload={
            "event_id": req.event_id,
            "echo_strength_override": req.echo_strength_override,
        },
    )
    resp = submit_task(spine_req, fabric, ctx)
    if not resp.allowed:
        raise HTTPException(status_code=403, detail=resp.reason)
    if not resp.ok:
        # Preserve existing 404 behavior for missing events
        reason = resp.reason or resp.result.get("reason", "")
        if "not found" in reason.lower():
            raise HTTPException(status_code=404, detail=reason)
        status = resp.http_status if resp.http_status else 500
        raise HTTPException(status_code=status, detail=resp.reason)
    result = resp.result
    if not result.get("eligible", False) and result.get("reason", "").startswith("Event "):
        raise HTTPException(status_code=404, detail=result["reason"])
    return result


@app.get("/workspace/{workspace_id}/collective/proposals/status")
def collective_proposals_status(workspace_id: str) -> Dict[str, Any]:
    """Return convergence-to-proposal bridge status for a workspace.

    Shows pattern tracking, persistence counts, and recent proposal activity.
    Collective proposals appear in the normal proposal review queue —
    this endpoint provides bridge-specific telemetry.
    """
    if not fabric._hivemind_enable:
        raise HTTPException(status_code=404, detail="Hivemind not enabled")
    try:
        bridge = fabric._get_proposal_bridge(workspace_id)
        tracker = bridge.tracker
        patterns = {k: len(v) for k, v in tracker._patterns.items()}
        return {
            "workspace_id": workspace_id,
            "tracked_patterns": len(patterns),
            "proposed_events": len(tracker._proposed_events),
            "domain_cooldowns": dict(tracker._domain_last_proposed),
            "pattern_detail": patterns,
            "config": {
                "confidence_threshold": bridge.confidence_threshold,
                "persistence_min": bridge.persistence_min,
                "persistence_window": bridge.persistence_window,
                "domain_cooldown": bridge.domain_cooldown,
                "max_pending_per_domain": bridge.max_pending_per_domain,
            },
        }
    except Exception as e:
        _log.exception("Collective proposals status failed for workspace %r", _safe_log_value(workspace_id))
        return {"workspace_id": workspace_id, "error": "Internal error retrieving proposal status"}


from .conversation import ExchangeRequest, submit_exchange


@app.post("/agent/chat/exchange")
def chat_exchange(req: ExchangeRequest, request: Request) -> Dict[str, Any]:
    """Exact, owner-attributed Solo/Hive exchange through ordinary native ingestion."""
    import sys
    return submit_exchange(req, request, service=sys.modules[__name__])


@app.post("/agent/ingest")
def ingest(req: IngestReq, request: Request) -> Dict[str, Any]:
    """Legacy ingest endpoint — now shimmed through Spine governance."""
    from .spine import SpineRequest, submit_task
    ctx = get_request_context(request, workspace_id=req.workspace_id, agent_id=req.agent_id)
    spine_req = SpineRequest(
        workspace_id=req.workspace_id, agent_id=req.agent_id,
        operation="ingest",
        payload={
            "text": req.text, "step": req.step, "domain_id": req.domain_id,
            "supplied_summary": req.supplied_summary,
            "supplied_embedding": req.supplied_embedding, "scope": req.scope,
        },
        idempotency_key=_idempotency_key_from_request(request),
    )
    resp = submit_task(spine_req, fabric, ctx)
    if not resp.allowed:
        raise HTTPException(status_code=403, detail=resp.reason)
    if not resp.ok:
        status = resp.http_status if resp.http_status else 500
        raise HTTPException(status_code=status, detail=resp.reason)
    projected = _project_agent_ingest_response(resp)
    if projected.get("failure") is True and projected.get("refused") is True:
        raise HTTPException(status_code=409, detail=projected.get("reason", _INGEST_READ_ONLY_FAILURE_REASON))
    return projected


@app.post("/agent/ingest/route_probe")
def ingest_route_probe(req: IngestRouteProbeReq, request: Request) -> Dict[str, Any]:
    """Read-only route prediction for explicit ingest preflight."""
    from .spine import SpineRequest, preview_route_decision
    ctx = get_request_context(request, workspace_id=req.workspace_id, agent_id=req.agent_id)
    spine_req = SpineRequest(
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
        operation=req.operation,
        payload={
            "text": req.text,
            "step": req.step,
            "domain_id": req.domain_id,
            "supplied_summary": req.supplied_summary,
            "scope": req.scope,
        },
    )
    return preview_route_decision(spine_req, fabric, ctx).to_dict()

@app.post("/agent/query")
@timed("http.endpoint", endpoint=True)
def query(req: QueryReq) -> Dict[str, Any]:
    # When thinking advisory is active, run the ThinkingController to
    # produce a MemoryPlan that influences lane-specific retrieval.
    _mp: Optional[Dict[str, Any]] = None
    if os.environ.get("TORMENT_THINKING_ADVISORY", "1").strip() == "1":
        try:
            from .thinking_controller import ThinkingController
            # Use the existing owner-qualified Spine reader. A native public
            # runtime intentionally has no legacy character_store fallthrough;
            # probing it discarded even the already available kernel geometry.
            # This also preserves the established SRG relational-signal bridge.
            _geo = _spine_module._harvest_geometric_context(
                fabric, req.workspace_id, req.agent_id,
            )
            _ctl = ThinkingController()
            _result = _ctl.think(
                workspace_id=req.workspace_id,
                agent_id=req.agent_id,
                raw_input=req.query,
                capabilities=_spine_module._resolve_capabilities(),
                geometric_context=_geo,
            )
            _plan = _result.memory_plan
            _mp = {
                "top_k_by_lane": _plan.top_k_by_lane,
                "weight_by_lane": _plan.weight_by_lane,
            }
        except Exception:
            _mp = None  # fall back to flat retrieval on any error

    return fabric.query(
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
        query_text=req.query,
        top_k=req.top_k,
        domain_id=req.domain_id,
        peek_bridges=req.peek_bridges,
        explain=req.explain,
        continuity_debug=req.continuity_debug,
        memory_plan=_mp,
    )


class ConversationQueryReq(QueryReq):
    expanded_memory_recall: bool = Field(default=False, strict=True)


@app.post('/agent/chat/query')
def conversation_query(req: ConversationQueryReq, request: Request):
    import sys
    from .conversation_delivery import query
    return query(req, request, service=sys.modules[__name__])


from .conversation_delivery import ArchiveRequest as ConversationArchiveReq


@app.post('/agent/chat/archive')
def conversation_archive(req: ConversationArchiveReq, request: Request):
    import sys
    from .conversation_delivery import archive
    return archive(req, request, service=sys.modules[__name__])


@app.post("/agent/trace")
def trace(req: TraceReq) -> Dict[str, Any]:
    return fabric.trace(
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
        query_text=req.query,
        eids=req.eids,
        domain_id=req.domain_id,
        memory_plan=req.memory_plan,
    )


@app.post("/memory/chain")
def memory_chain(req: ChainReq) -> Dict[str, Any]:
    return fabric.memory_chain(
        workspace_id=req.workspace_id,
        eid=req.eid,
        scope=req.scope,
        domain_id=req.domain_id,
        agent_id=req.agent_id,
    )


@app.post("/memory/trace_full")
def memory_trace_full(req: TraceFullReq) -> Dict[str, Any]:
    return fabric.trace_full_graph(
        workspace_id=req.workspace_id,
        eid=req.eid,
        scope=req.scope,
        domain_id=req.domain_id,
        agent_id=req.agent_id,
        depth=req.depth,
        explain=req.explain,
        export=req.export,
    )

@app.post("/memory/trace_bundle")
def memory_trace_bundle(req: TraceBundleReq) -> Dict[str, Any]:
    return fabric.trace_bundle(
        workspace_id=req.workspace_id,
        eid=req.eid,
        scope=req.scope,
        domain_id=req.domain_id,
        agent_id=req.agent_id,
        depth=req.depth,
        explain=req.explain,
        export=req.export,
    )


@app.post("/memory/trace_view")
def memory_trace_view(req: TraceViewReq) -> Dict[str, Any]:
    return fabric.trace_view(
        workspace_id=req.workspace_id,
        eid=req.eid,
        scope=req.scope,
        domain_id=req.domain_id,
        agent_id=req.agent_id,
        depth=req.depth,
        explain=req.explain,
    )

@app.post("/agent/feedback")
def feedback(req: FeedbackReq, request: Request) -> Dict[str, Any]:
    """Legacy feedback endpoint — shimmed through Spine for governed execution."""
    from .spine import SpineRequest, submit_task
    ctx = get_request_context(request, workspace_id=req.workspace_id, agent_id=req.agent_id)
    spine_req = SpineRequest(
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
        operation="feedback",
        payload={
            "retrieved_ids": req.retrieved_ids,
            "used_successfully": req.used_successfully,
            "user_confirmed": req.user_confirmed,
            "contradiction_detected": req.contradiction_detected,
            "novel_motif_created": req.novel_motif_created,
            "shared_memory_used": req.shared_memory_used,
            "bridges_used": req.bridges_used,
        },
    )
    resp = submit_task(spine_req, fabric, ctx)
    if not resp.ok:
        if not resp.allowed:
            raise HTTPException(status_code=403, detail=resp.reason)
        status = resp.http_status if resp.http_status else 500
        raise HTTPException(status_code=status, detail=resp.reason)
    return resp.result

@app.get("/workspace/{workspace_id}/domain/{domain_id}/motifs/active")
def active_motifs(workspace_id: str, domain_id: str) -> Dict[str, Any]:
    ws = fabric.get_workspace(workspace_id)
    if domain_id not in ws.motif_regs:
        raise HTTPException(status_code=404, detail="Unknown domain_id")
    return {"workspace_id": workspace_id, "domain_id": domain_id, "active": ws.motif_regs[domain_id].active(top_k=12)}

@app.get("/workspace/{workspace_id}/bridges")
def list_bridges(workspace_id: str) -> Dict[str, Any]:
    return fabric.list_bridges(workspace_id=workspace_id, status="any", limit=500)



@app.get("/workspace/{workspace_id}/bridges/queue")
def bridges_queue(workspace_id: str, status: str = "suggested", limit: int = 200) -> Dict[str, Any]:
    # status: suggested|approved|rejected|any
    return fabric.list_bridges(workspace_id=workspace_id, status=status, limit=limit)

@app.post("/workspace/bridges/decide")
def decide_bridge(req: DecideBridgeReq, request: Request) -> Dict[str, Any]:
    require_request_trust(request, "bridges_decide", workspace_id=req.workspace_id)
    return fabric.decide_bridge(
        workspace_id=req.workspace_id,
        from_domain=req.from_domain,
        from_motif=req.from_motif,
        to_domain=req.to_domain,
        to_motif=req.to_motif,
        decision=req.decision,
    )

@app.post("/agent/propose_share")
def propose_share(req: ProposeShareReq, request: Request) -> Dict[str, Any]:
    require_request_trust(
        request,
        "propose_share",
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
    )
    return fabric.propose_share(
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
        summary=req.summary,
        embedding=req.supplied_embedding,
        domain_id=req.domain_id,
        mtype=req.mtype,
        confidence=req.confidence,
        strength=req.strength,
    )

@app.post("/workspace/process_proposals")
def process_proposals(req: ProcessProposalsReq, request: Request) -> Dict[str, Any]:
    require_request_trust(request, "process_proposals", workspace_id=req.workspace_id)
    return fabric.process_proposals(
        workspace_id=req.workspace_id,
        domain_id=req.domain_id,
        max_to_process=req.max_to_process,
        sim_threshold=req.sim_threshold,
        min_distinct_agents=req.min_distinct_agents,
        step=req.step,
    )



@app.get("/workspace/{workspace_id}/domain/{domain_id}/proposals")
def list_proposals(workspace_id: str, domain_id: str, status: str = "pending", limit: int = 200) -> Dict[str, Any]:
    return fabric.list_proposals(workspace_id=workspace_id, domain_id=domain_id, status=status, limit=limit)

@app.post("/workspace/domain/proposals/decide")
def decide_proposal(req: DecideProposalReq, request: Request) -> Dict[str, Any]:
    require_request_trust(request, "proposals_decide", workspace_id=req.workspace_id)
    return fabric.decide_proposal(
        workspace_id=req.workspace_id,
        domain_id=req.domain_id,
        proposal_id=req.proposal_id,
        decision=req.decision,
        note=req.note,
    )


@app.post("/workspace/domain_suggestions/approve")
def approve_domain(req: ApproveDomainSuggestionReq, request: Request) -> Dict[str, Any]:
    require_request_trust(request, "domain_suggestion_approve", workspace_id=req.workspace_id)
    return fabric.approve_domain_suggestion(workspace_id=req.workspace_id, suggested_domain_id=req.domain_id)

@app.get("/workspace/{workspace_id}/domain_suggestions")
def domain_suggestions(workspace_id: str) -> Dict[str, Any]:
    _validate_path_component(workspace_id, "workspace_id")
    # Build path from trusted root + validated component (never use ws.domain_suggestions_path
    # which CodeQL traces as tainted through the Workspace constructor).
    _data = os.path.realpath(DATA_DIR)
    ds_path = os.path.realpath(os.path.join(
        _data, "workspaces", workspace_id, "domain_suggestions.json",
    ))
    if not ds_path.startswith(_data + os.sep):
        raise HTTPException(400, "Path escapes data directory")
    if not os.path.exists(ds_path):
        return {"workspace_id": workspace_id, "suggestions": []}
    with open(ds_path, "r", encoding="utf-8") as f:
        obj = json.load(f)
    return {"workspace_id": workspace_id, "suggestions": obj.get("suggestions", [])}

@app.get("/workspace/{workspace_id}/domain/{domain_id}/motif_entropy")
def motif_entropy(workspace_id: str, domain_id: str, agent_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        return fabric.motif_entropy(workspace_id, domain_id, **({"agent_id": agent_id} if agent_id is not None else {}))
    except ValueError as e:
        _log.debug("motif_entropy not found: %s", e)
        raise HTTPException(status_code=404, detail="Motif entropy not found for this domain")

@app.get("/workspace/{workspace_id}/domain/{domain_id}/motif_merges")
def list_motif_merges(workspace_id: str, domain_id: str, status: str = "suggested", limit: int = 200,
                      agent_id: Optional[str] = None) -> Dict[str, Any]:
    try:
        return fabric.list_motif_merges(workspace_id, domain_id, status=status, limit=limit,
            **({"agent_id": agent_id} if agent_id is not None else {}))
    except ValueError as e:
        _log.debug("list_motif_merges not found: %s", e)
        raise HTTPException(status_code=404, detail="Motif merges not found for this domain")

@app.post("/workspace/motif_merges/decide")
def decide_motif_merge(req: MotifMergeDecideReq, request: Request) -> Dict[str, Any]:
    require_request_trust(request, "motif_merges_decide", workspace_id=req.workspace_id)
    try:
        return fabric.decide_motif_merge(req.workspace_id, req.domain_id, req.suggestion_id, req.decision, note=req.note,
            **({"agent_id": req.agent_id} if req.agent_id is not None else {}))
    except ValueError as e:
        _log.debug("decide_motif_merge validation error: %s", e)
        raise HTTPException(status_code=400, detail="Invalid motif merge request")


@app.get("/workspace/{workspace_id}/domain/{domain_id}/conflicts")
def list_conflicts(workspace_id: str, domain_id: str, status: str = "open", limit: int = 200) -> Dict[str, Any]:
    try:
        return fabric.list_conflicts(workspace_id, domain_id, status=status, limit=limit)
    except ConflictRegistryError as e:
        _log.warning("list_conflicts unreadable registry: %s", e)
        raise HTTPException(status_code=500, detail="Conflict registry is unreadable")
    except ValueError as e:
        _log.debug("list_conflicts not found: %s", e)
        raise HTTPException(status_code=404, detail="Conflicts not found for this domain")


@app.post("/workspace/conflicts/decide")
def decide_conflict(req: ConflictDecideReq, request: Request) -> Dict[str, Any]:
    require_request_trust(request, "conflicts_decide", workspace_id=req.workspace_id)
    try:
        return fabric.decide_conflict(req.workspace_id, req.domain_id, req.conflict_id, req.decision, note=req.note)
    except ValueError as e:
        _log.debug("decide_conflict validation error: %s", e)
        raise HTTPException(status_code=400, detail="Invalid conflict decision request")


# ====================================================================
# Archive Memory Endpoints (Phase 2 — separate from core identity)
# ====================================================================
from .archive_memory import ArchiveStore

# Lazy archive store cache (per workspace+agent)
_archive_stores: Dict[str, ArchiveStore] = {}

def _get_archive_store(workspace_id: str, agent_id: str) -> ArchiveStore:
    from .archive_access import get_archive_store, ArchivePathError
    runtime = fabric.runtime() if hasattr(fabric, 'runtime') else fabric
    try:
        return get_archive_store(runtime, workspace_id, agent_id, cache=_archive_stores, data_root=DATA_DIR)
    except ArchivePathError as exc:
        raise HTTPException(400, str(exc)) from exc


class IngestDocumentReq(BaseModel):
    workspace_id: str
    agent_id: str
    text: str
    title: str = "Untitled"
    source_type: str = "text"
    doc_id: Optional[str] = None
    target_tokens: int = 350
    max_tokens: int = 500
    overlap_tokens: int = 60
    # v0.2.4 item #2: optional per-document governance metadata, passed
    # straight through to ArchiveStore.ingest_document (which has accepted it
    # since v0.2.4-A1). Omitting it preserves the exact pre-existing behavior:
    # chunks ingest with governance=None and FILTER-A default-passes them.
    governance: Optional[Dict[str, Any]] = None


class ArchiveQueryReq(BaseModel):
    workspace_id: str
    agent_id: str
    query: str
    top_k: int = 5
    min_score: float = 0.0
    doc_id_filter: Optional[str] = None


@app.post("/archive/ingest_document")
def ingest_document(req: IngestDocumentReq, request: Request) -> Dict[str, Any]:
    """Ingest a document into archive memory (NOT core identity).

    Chunks the text and stores embeddings in the archive lane.
    This never touches motifs, kernel, drift, or character state.
    """
    require_request_trust(
        request,
        "archive_ingest",
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
    )
    store = _get_archive_store(req.workspace_id, req.agent_id)
    return store.ingest_document(
        text=req.text,
        title=req.title,
        source_type=req.source_type,
        doc_id=req.doc_id,
        target_tokens=req.target_tokens,
        max_tokens=req.max_tokens,
        overlap_tokens=req.overlap_tokens,
        governance=req.governance,
    )


@app.post("/archive/query")
def archive_query(req: ArchiveQueryReq, request: Request) -> Dict[str, Any]:
    """Query archive memory by cosine similarity (no physics, no identity)."""
    get_request_context(request, workspace_id=req.workspace_id, agent_id=req.agent_id)
    store = _get_archive_store(req.workspace_id, req.agent_id)
    results = store.retrieve(
        query=req.query,
        top_k=req.top_k,
        min_score=req.min_score,
        doc_id_filter=req.doc_id_filter,
    )
    return {"results": results, "count": len(results)}


@app.get("/archive/{workspace_id}/{agent_id}/documents")
def archive_list_documents(workspace_id: str, agent_id: str, request: Request) -> Dict[str, Any]:
    """List all documents in an agent's archive memory."""
    get_request_context(request, workspace_id=workspace_id, agent_id=agent_id)
    store = _get_archive_store(workspace_id, agent_id)
    docs = store.list_documents()
    return {"documents": docs, "count": len(docs)}


@app.get("/archive/{workspace_id}/{agent_id}/document/{doc_id}")
def archive_get_document(workspace_id: str, agent_id: str, doc_id: str, request: Request) -> Dict[str, Any]:
    """Get a specific document and its chunks."""
    get_request_context(request, workspace_id=workspace_id, agent_id=agent_id)
    store = _get_archive_store(workspace_id, agent_id)
    doc = store.get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found")
    chunks = store.get_chunks_for_document(doc_id)
    return {"document": doc, "chunks": chunks}


@app.delete("/archive/{workspace_id}/{agent_id}/document/{doc_id}")
def archive_delete_document(workspace_id: str, agent_id: str, doc_id: str, request: Request) -> Dict[str, Any]:
    """Delete a document from archive memory. Safe — never affects core identity."""
    require_request_trust(
        request,
        "archive_delete",
        workspace_id=workspace_id,
        agent_id=agent_id,
    )
    store = _get_archive_store(workspace_id, agent_id)
    ok = store.delete_document(doc_id)
    if not ok:
        raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found")
    return {"deleted": True, "doc_id": doc_id}


# ====================================================================
# Retrieval Assembler Endpoint (Phase 3 — unified context assembly)
# ====================================================================
from .retrieval_assembler import assemble_context, PROFILES as ASSEMBLER_PROFILES


class AssembleContextReq(BaseModel):
    workspace_id: str
    agent_id: str
    query: str
    scope_tag: Optional[str] = None
    profile: str = "companion"
    token_budget: int = 4000
    top_k: int = 8
    archive_top_k: int = 5
    archive_min_score: float = 0.0
    domain_id: Optional[str] = None
    custom_weights: Optional[Dict[str, float]] = None
    # S5 (Memory-to-Prompt v0.2 §4.3) — opt-in character-memory
    # observability. Default False preserves backward-compat for existing
    # callers including live_agent/memory_bridge.py. When True, the
    # /retrieve response gains a top-level `assembly_audit` key per v0.2
    # §4.2; `results` / `blocks` / `assembled_text` are unchanged.
    include_assembly_audit: bool = False


@app.post("/retrieve")
def retrieve_assembled(req: AssembleContextReq) -> Dict[str, Any]:
    """Retrieve unified context combining core + archive memory.

    Uses the retrieval assembler (Phase 3) to produce a structured
    context object with hard precedence ordering:
      identity → relational → situational → archive

    Archive blocks NEVER outrank identity blocks.
    """
    # Archive recall retains its original independent document store and
    # retrieval counters. _get_archive_store binds it to the admitted owner.
    runtime = fabric.runtime()
    # A scoped reference foreground would call the legacy reference-load
    # owner below.  The native route qualifies only core query plus pure
    # assembly, so reject that optional composition before any query or
    # legacy-reference effect.
    if runtime.native_mode and req.scope_tag:
        raise HTTPException(
            status_code=409,
            detail="native reference-load composition is not yet qualified",
        )

    # 1. Core retrieval (existing fabric.query)
    core_result = fabric.query(
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
        query_text=req.query,
        top_k=req.top_k,
        domain_id=req.domain_id,
    )
    core_hits = core_result.get("results", [])

    # 2. Optional automatic Archive retrieval. The import-time flag is owned
    # by ThinkingController, so this endpoint shares its exact interpretation
    # without defining a second parser or affecting explicit /archive/* APIs.
    archive_hits = []
    if _thinking_controller_module._ARCHIVE_RECALL_ENABLE:
        try:
            store = _get_archive_store(req.workspace_id, req.agent_id)
            if store.chunk_count > 0:
                archive_hits = store.retrieve(
                    query=req.query,
                    top_k=req.archive_top_k,
                    min_score=req.archive_min_score,
                )
        except Exception:
            archive_hits = []

    # 2b. Track retrieval counts for promotion (Phase 5)
    if archive_hits:
        try:
            from .promotion import increment_retrieval_counts
            _arc_dir = _safe_join_data_dir(
                "workspaces", req.workspace_id,
                "agents", req.agent_id, "memory_archive",
            )
            _ret_ids = [h.get("chunk_id") for h in archive_hits if h.get("chunk_id")]
            increment_retrieval_counts(_arc_dir, _ret_ids)
        except Exception as e:
            _log.debug("Non-critical lookup failed: %s", e)

    # 3. Load seed text and drift info for identity context
    seed_text = ""
    character_name = ""
    drift_info = None
    char_ctx = core_result.get("character_context")
    if char_ctx:
        seed_text = str(char_ctx.get("seed_preamble") or "")
        character_name = str(char_ctx.get("character_name") or "")
        drift_info = {
            "drift_score": float(char_ctx.get("drift_score", 0.0)),
            "drift_direction": str(char_ctx.get("drift_direction", "stable")),
            "explanation": str(char_ctx.get("drift_summary") or ""),
        }

    # 3b. v0.2.4-A1 — apply FILTER-A to archive hits (defense-in-depth).
    # Archive content enters BLOCK_ARCHIVE / assembled_text once
    # assemble_context() runs below, which makes archive LLM-facing
    # context per the v0.2.4-A1 ratified invariant. Filter site is here
    # — between archive retrieval (§2) / Phase 5 tracking (§2b) /
    # drift loading (§3) and assembly (§4) — to mirror the core-memory
    # pattern at fabric.py:4156 and keep _archive_hit_to_block and
    # assemble_context() untouched.
    #
    # IMPORTANT: this filter step runs UNCONDITIONALLY. It is
    # independent of `req.include_assembly_audit`; the audit flag
    # controls only whether the audit payload is returned in the
    # response, never whether archive content is filtered. A
    # non-shareable archive chunk must be absent from blocks and from
    # assembled_text regardless of the audit flag state.
    #
    # We initialize archive_filter_excluded to [] so the audit payload
    # consistently reports archive_filter_applied=True in the
    # post-v0.2.4 era — even when archive_hits is empty (nothing to
    # filter conceptually still means the filter posture is active).
    archive_filter_excluded: List[Dict[str, Any]] = []
    if archive_hits:
        # Capture doc_id-by-chunk_id BEFORE filtering so we can augment
        # the canonical helper's excluded records with archive-surface
        # provenance (doc_id). filter_llm_facing only knows the
        # id_field it was given; doc_id must be added here.
        _arc_doc_id_by_chunk = {
            str(h.get("chunk_id")): str(h.get("doc_id", ""))
            for h in archive_hits
        }
        _arc_filtered = filter_llm_facing(
            archive_hits,
            surface=SURFACE_LLM_CONTEXT,
            id_field="chunk_id",
        )
        archive_filter_excluded = [
            {
                "chunk_id": str(e.get("chunk_id", "")),
                "doc_id": _arc_doc_id_by_chunk.get(
                    str(e.get("chunk_id", "")), ""
                ),
                "excluded_reason": str(e.get("excluded_reason", "")),
            }
            for e in _arc_filtered["excluded"]
        ]
        archive_hits = _arc_filtered["results"]

    # 4. Caller-controlled reference foregrounding.  A missing/null/empty
    # scope intentionally means no reference selection; it never falls back
    # to every active scope.  list_active_loads performs the exact
    # workspace/agent/scope match and resolves each live reference body.
    reference_loads = []
    if req.scope_tag:
        reference_loads = fabric.list_active_loads(
            req.workspace_id,
            req.agent_id,
            scope_tag=req.scope_tag,
        ).get("loads", [])

    # 5. Assemble context with hard precedence
    assembled = assemble_context(
        core_hits=core_hits,
        archive_hits=archive_hits,
        reference_loads=reference_loads,
        profile=req.profile,
        token_budget=req.token_budget,
        seed_text=seed_text,
        character_name=character_name,
        drift_info=drift_info,
        custom_weights=req.custom_weights,
    )

    response = assembled.to_dict()

    # 5. v0.2.2 Candidate A — surface stable character_context subset on
    # the /retrieve response so callers can see character-shaping
    # information that was previously dropped at this boundary. Default-on
    # (data is already computed in fabric.query; v0.2.2 just stops
    # discarding it). Stable ten-field subset only; raw internal
    # `assemble_character_context` dict is NOT exposed. Omitted entirely
    # when fabric.query did not produce a character_context (no seed /
    # character disabled). Does NOT modify `assembled_text`, `blocks`, or
    # any other existing response key.
    _char_ctx_full = core_result.get("character_context")
    if _char_ctx_full is not None:
        _surfaced_char_ctx: Dict[str, Any] = {
            "seed_id": str(_char_ctx_full.get("seed_id", "")),
            "character_name": str(_char_ctx_full.get("character_name", "")),
            "tier_breakdown": dict(_char_ctx_full.get("tier_breakdown") or {}),
            "drift_score": float(_char_ctx_full.get("drift_score", 0.0)),
            "drift_direction": str(_char_ctx_full.get("drift_direction", "stable")),
            "drift_summary": str(_char_ctx_full.get("drift_summary", "")),
            "recommendations": list(_char_ctx_full.get("recommendations") or []),
            "seed_basin_role": str(_char_ctx_full.get("seed_basin_role", "")),
            "relational_count": int(_char_ctx_full.get("relational_count", 0)),
        }
        # spirit_return_summary is optional — only include the sub-key
        # when fabric.query produced one (i.e., the query surfaced at
        # least one spirit-return hit).
        _spirit = _char_ctx_full.get("spirit_return_summary")
        if _spirit is not None:
            _surfaced_char_ctx["spirit_return_summary"] = dict(_spirit)
        response["character_context"] = _surfaced_char_ctx

    # 6. Optional character-memory observability (Memory-to-Prompt v0.2
    # observability lane). Opt-in via req.include_assembly_audit; default
    # False preserves backward-compat. When True, adds a top-level
    # `assembly_audit` key per v0.2 §4.2; `results` / `blocks` /
    # `assembled_text` are unchanged. No disk persistence (Option C per
    # v0.2 S3 Decision 1).
    if req.include_assembly_audit:
        from .assembly_audit import build_assembly_audit
        response["assembly_audit"] = build_assembly_audit(
            request_meta={
                "workspace_id": req.workspace_id,
                "agent_id": req.agent_id,
                "query": req.query,
                "profile": req.profile,
                "top_k": req.top_k,
                "token_budget": req.token_budget,
            },
            core_query_result=core_result,
            archive_hits=archive_hits,
            assembled=assembled,
            # v0.2.4-A1: surface archive-filter exclusions in the audit.
            # The filter ran unconditionally above (§3b); we just pass
            # the captured excluded list through. Presence of this kwarg
            # (even as []) signals to build_assembly_audit that the
            # filter ran, so it reports archive_filter_applied=True and
            # adds the archive_excluded key to filter_a.
            archive_filter_excluded=archive_filter_excluded,
        )

    return response


@app.get("/retrieve/profiles")
def list_retrieval_profiles() -> Dict[str, Any]:
    """List available retrieval assembler profiles and their weights."""
    return {"profiles": ASSEMBLER_PROFILES}


# ====================================================================
# SQLite Sidecar Index Endpoints (Phase 4 — fast metadata lookup)
# ====================================================================

@app.get("/index/{workspace_id}/{agent_id}/recent")
def index_recent_memories(workspace_id: str, agent_id: str, limit: int = 20) -> Dict[str, Any]:
    """Fast recent memory lookup from the SQLite sidecar index."""
    idx = fabric._get_sqlite_index(workspace_id, agent_id)
    if not idx or not idx.available:
        return {"ok": False, "detail": "SQLite index not available", "results": []}
    results = idx.get_recent_memories(limit=limit)
    return {"ok": True, "results": results, "count": len(results)}


@app.get("/index/{workspace_id}/{agent_id}/motif/{motif_id}")
def index_memories_by_motif(workspace_id: str, agent_id: str, motif_id: str, limit: int = 50) -> Dict[str, Any]:
    """Get memories belonging to a specific motif from the sidecar index."""
    idx = fabric._get_sqlite_index(workspace_id, agent_id)
    if not idx or not idx.available:
        return {"ok": False, "detail": "SQLite index not available", "results": []}
    results = idx.get_memories_by_motif(motif_id, limit=limit)
    return {"ok": True, "results": results, "count": len(results)}


@app.get("/index/{workspace_id}/{agent_id}/trajectory")
def index_trajectory_range(
    workspace_id: str, agent_id: str,
    step_from: int = 0, step_to: int = 999999, limit: int = 1000,
    mode: str = "legacy", eid: Optional[int] = None, row_limit: Optional[int] = None,
) -> Dict[str, Any]:
    """Read legacy-compatible, selected-EID, or explicitly bounded trajectory rows."""
    idx = fabric._get_sqlite_index(workspace_id, agent_id)
    if not idx or not idx.available:
        return {"ok": False, "detail": "SQLite index not available", "results": []}
    try:
        contract = idx.trajectory_query_contract(mode)
        results = idx.get_trajectory_range(
            step_from, step_to, limit=limit, mode=mode, eid=eid, row_limit=row_limit,
        )
    except ValueError as exc:
        return {
            "ok": False,
            "detail": str(exc),
            "results": [],
            **idx.trajectory_query_contract(mode),
        }
    return {"ok": True, "results": results, "count": len(results), **contract}


@app.get("/index/{workspace_id}/{agent_id}/events")
def index_events_by_type(
    workspace_id: str, agent_id: str,
    event_type: str = "", limit: int = 100,
) -> Dict[str, Any]:
    """Get events by type from the sidecar index."""
    idx = fabric._get_sqlite_index(workspace_id, agent_id)
    if not idx or not idx.available:
        return {"ok": False, "detail": "SQLite index not available", "results": []}
    results = idx.get_events_by_type(event_type, limit=limit)
    return {"ok": True, "results": results, "count": len(results)}


@app.get("/index/{workspace_id}/{agent_id}/archive/search")
def index_archive_search(workspace_id: str, agent_id: str, q: str = "", limit: int = 20) -> Dict[str, Any]:
    """Search archive documents by title from the sidecar index."""
    idx = fabric._get_sqlite_index(workspace_id, agent_id)
    if not idx or not idx.available:
        return {"ok": False, "detail": "SQLite index not available", "results": []}
    results = idx.search_archive_metadata(q, limit=limit)
    return {"ok": True, "results": results, "count": len(results)}


@app.get("/index/{workspace_id}/{agent_id}/stats")
def index_stats(workspace_id: str, agent_id: str) -> Dict[str, Any]:
    """Get stats about the SQLite sidecar index."""
    idx = fabric._get_sqlite_index(workspace_id, agent_id)
    if not idx or not idx.available:
        return {"ok": False, "detail": "SQLite index not available"}
    return {"ok": True, **idx.get_index_stats()}


class RebuildIndexReq(BaseModel):
    workspace_id: str
    agent_id: str


@app.post("/index/rebuild")
def index_rebuild(req: RebuildIndexReq, request: Request) -> Dict[str, Any]:
    """Rebuild the SQLite sidecar index from canonical JSONL sources.

    Safe to run at any time — the index is disposable and rebuildable.
    """
    require_request_trust(
        request,
        "index_rebuild",
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
    )
    idx = fabric._get_sqlite_index(req.workspace_id, req.agent_id)
    if not idx or not idx.available:
        return {"ok": False, "detail": "SQLite index not available"}

    # Locate canonical source files
    agent_dir = _safe_join_data_dir("workspaces", req.workspace_id, "agents", req.agent_id)
    private_dir = os.path.join(agent_dir, "private")
    archive_dir = os.path.join(agent_dir, "memory_archive")

    from .kernel.trajectory_v2 import TrajectoryIntegrityError
    try:
        counts = idx.rebuild_from_jsonl(
            nodes_path=os.path.join(private_dir, "nodes.jsonl"),
            events_path=os.path.join(private_dir, "memory_events.jsonl"),
            trajectories_path=os.path.join(
                private_dir, "logs", "trajectories", "daily"
            ),
            legacy_trajectories_path=os.path.join(private_dir, "trajectories.jsonl"),
            trajectory_v2_root=private_dir,
            archive_documents_path=os.path.join(archive_dir, "documents.jsonl"),
            archive_chunks_path=os.path.join(archive_dir, "chunks.jsonl"),
        )
    except TrajectoryIntegrityError as exc:
        return {
            "ok": False,
            "detail": "Trajectory history was not indexed because integrity verification failed",
            "integrity_report": "Trajectory integrity verification failed",
        }

    return {"ok": True, "rebuilt": counts, "trajectory_cache": idx.trajectory_cache_status()}


# ====================================================================
# Phase 5 — Checkpoint + Promotion endpoints
# ====================================================================

# --- Checkpoints ---

class CheckpointSaveReq(BaseModel):
    workspace_id: str
    agent_id: str

@app.post("/checkpoint/save")
def checkpoint_save(req: CheckpointSaveReq, request: Request) -> Dict[str, Any]:
    """Manually trigger a checkpoint save for an agent."""
    require_request_trust(
        request,
        "checkpoint_save",
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
    )
    _validate_path_component(req.workspace_id, "workspace_id")
    _validate_path_component(req.agent_id, "agent_id")
    from .checkpoint import (
        save_checkpoint,
        build_motif_summary, build_shard_snapshot,
    )
    from dataclasses import asdict

    _ak = fabric._agent_key(req.workspace_id, req.agent_id)
    state = fabric.agent_states.get(_ak)
    if state is None:
        raise HTTPException(404, f"Agent '{req.agent_id}' has no active state")
    runtime_ctx = fabric.get_kernel_runtime_context(req.workspace_id, req.agent_id)
    if runtime_ctx is None:
        raise HTTPException(409, f"Agent '{req.agent_id}' has no active kernel context")

    step = int(getattr(state, "step", 0))

    # Gather optional context
    motif_summary = None
    try:
        ws = fabric.get_workspace(req.workspace_id)
        for reg in ws.motif_regs.values():
            motif_summary = build_motif_summary(reg)
            break
    except Exception as e:
        _log.debug("Motif summary unavailable: %s", e)

    shard_snap = None
    try:
        emb_dir = _safe_join_data_dir(
            "workspaces", req.workspace_id,
            "agents", req.agent_id, "private", "embeddings",
        )
        shard_snap = build_shard_snapshot(emb_dir, base_dir=DATA_DIR)
    except Exception as e:
        _log.debug("Shard snapshot unavailable: %s", e)

    char_state_dict = None
    try:
        cstate = fabric.character_store.load_state(req.workspace_id, req.agent_id)
        if cstate:
            char_state_dict = asdict(cstate)
    except Exception as e:
        _log.debug("Character state unavailable: %s", e)

    path = save_checkpoint(
        data_dir=DATA_DIR,
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
        step=step,
        model_state=state,
        corridor_monitor=runtime_ctx.mon,
        kernel_runtime_context=runtime_ctx,
        character_state_dict=char_state_dict,
        motif_summary=motif_summary,
        shard_snapshot=shard_snap,
    )
    return {"ok": path is not None, "step": step, "path": path}


@app.get("/checkpoint/{workspace_id}/{agent_id}/latest")
def checkpoint_latest(workspace_id: str, agent_id: str) -> Dict[str, Any]:
    """Load and return the latest checkpoint metadata."""
    _validate_path_component(workspace_id, "workspace_id")
    _validate_path_component(agent_id, "agent_id")
    from .checkpoint import load_latest_checkpoint

    data = load_latest_checkpoint(DATA_DIR, workspace_id, agent_id)
    if data is None:
        return {"ok": False, "detail": "No checkpoints found"}
    # Return metadata only — not the full state arrays
    return {
        "ok": True,
        "step": data.get("step"),
        "timestamp_iso": data.get("timestamp_iso"),
        "has_model_state": "model_state" in data,
        "has_corridor_monitor": "corridor_monitor" in data,
        "has_character_state": data.get("character_state") is not None,
        "motif_summary": data.get("motif_summary"),
        "shard_snapshot": data.get("shard_snapshot"),
    }


@app.get("/checkpoint/{workspace_id}/{agent_id}/list")
def checkpoint_list(workspace_id: str, agent_id: str) -> Dict[str, Any]:
    """List all available checkpoints for an agent."""
    import re as _re
    _validate_path_component(workspace_id, "workspace_id")
    _validate_path_component(agent_id, "agent_id")
    from .checkpoint import _extract_step_from_filename

    # Build checkpoint dir inline from trusted root + validated components
    # (never pass through get_checkpoint_dir — CodeQL can't follow into it).
    _data = os.path.realpath(DATA_DIR)
    ckpt_dir = os.path.realpath(os.path.join(
        _data, "workspaces", workspace_id,
        "agents", agent_id, "private", "checkpoints",
    ))
    if not ckpt_dir.startswith(_data + os.sep):
        raise HTTPException(400, "Path escapes data directory")
    if not os.path.isdir(ckpt_dir):
        return {"ok": True, "checkpoints": []}

    # Use os.listdir + regex filter instead of glob to avoid tainted
    # glob patterns; reconstruct safe paths from the trusted root.
    try:
        entries = os.listdir(ckpt_dir)
    except OSError:
        return {"ok": True, "checkpoints": []}

    valid_names = sorted(
        name for name in entries
        if _re.match(r"^checkpoint_\d+\.json$", name)
    )
    items = []
    for name in valid_names:
        step = _extract_step_from_filename(name)
        fpath = os.path.realpath(os.path.join(ckpt_dir, name))
        if not fpath.startswith(ckpt_dir + os.sep):
            continue
        try:
            size = os.path.getsize(fpath)
        except OSError:
            size = 0
        items.append({"step": step, "file": name, "size_bytes": size})
    return {"ok": True, "checkpoints": items}


# --- Promotion ---

class PromoteReq(BaseModel):
    workspace_id: str
    agent_id: str
    chunk_id: str
    force: bool = False   # skip evaluation, force promote
    step: int = 0

@app.post("/promote")
def promote_chunk_endpoint(req: PromoteReq, request: Request) -> Dict[str, Any]:
    """Evaluate and optionally promote an archive chunk to core memory."""
    # Ordinary evaluator-governed promotion and the force bypass have distinct
    # authority requirements before either path touches the archive store.
    if req.force:
        require_request_trust(
            request,
            "promote_force",
            workspace_id=req.workspace_id,
            agent_id=req.agent_id,
        )
    else:
        require_request_trust(
            request,
            "promote",
            workspace_id=req.workspace_id,
            agent_id=req.agent_id,
        )
    # Get archive store
    archive_dir = _safe_join_data_dir(
        "workspaces", req.workspace_id,
        "agents", req.agent_id, "memory_archive",
    )
    store = _get_archive_store(req.workspace_id, req.agent_id)
    if store is None:
        raise HTTPException(404, "Archive store not found")

    runtime = fabric.runtime() if hasattr(fabric, "runtime") else fabric
    if getattr(runtime, "native_mode", False):
        from .substrate.errors import SubstrateIdempotencyConflict
        key = _idempotency_key_from_request(request)
        if key is None:
            raise HTTPException(400, "Native promotion requires Idempotency-Key")
        try:
            return _run_native_archive_promotion(runtime, request=req.model_dump(), store=store, idempotency_key=key)
        except SubstrateIdempotencyConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(404, "Archive chunk not found") from exc

    return _evaluate_and_promote_archive(req, store)


def _run_native_archive_promotion(runtime, *, request, store, idempotency_key, boundary=None):
    from .substrate.native_archive_promotion import _Promotion
    adapter = _Promotion(runtime, request, store, idempotency_key, boundary)
    with adapter.locked():
        prior = adapter.replay()
        if prior is not None:
            return prior
        return _evaluate_and_promote_archive(PromoteReq(**request), store, native=adapter)


def _evaluate_and_promote_archive(req: PromoteReq, store, *, native=None):
    """One original evaluator/writer call; only the storage owner differs."""
    from .promotion import evaluate_promotion, promote_chunk, load_retrieval_counts
    archive_dir = native.store.archive_dir if native is not None else _safe_join_data_dir(
        "workspaces", req.workspace_id, "agents", req.agent_id, "memory_archive")
    # Find the chunk
    chunk = store._chunks.get(req.chunk_id)
    if chunk is None:
        raise HTTPException(404, f"Chunk '{req.chunk_id}' not found")

    chunk_text = chunk.text or ""
    doc_id = chunk.doc_id or ""

    # Gather evaluation inputs
    retrieval_counts = load_retrieval_counts(archive_dir)
    ret_count = retrieval_counts.get(req.chunk_id, 0)

    chunk_emb = store._chunk_embeddings.get(req.chunk_id)
    if native is not None:
        from .substrate.native_archive_promotion import seed_embedding
        seed_emb = seed_embedding(native.runtime, req.workspace_id, req.agent_id)
    else:
        seed_emb = None
        try:
            ident = fabric.ident_store.load(req.workspace_id, req.agent_id)
            if ident:
                seed_id = str(ident.seed.get("seed_id", "") or "")
                if seed_id:
                    cseed = fabric.character_store.load_seed(req.workspace_id, seed_id)
                    if cseed and cseed.seed_eids:
                        _promote_ak = fabric._agent_key(req.workspace_id, req.agent_id)
                        graph = fabric.private_graphs.get(_promote_ak)
                        if graph:
                            embs = []
                            for seid in cseed.seed_eids[:5]:
                                ent = graph.entities.get(int(seid))
                                if ent and hasattr(ent, "embedding") and ent.embedding is not None:
                                    embs.append(ent.embedding)
                            if embs:
                                import numpy as np
                                seed_emb = np.mean(embs, axis=0)
        except Exception as e:
            _log.debug("Seed embedding unavailable: %s", e)

    # Evaluate
    result = evaluate_promotion(
        chunk_text=chunk_text,
        chunk_id=req.chunk_id,
        is_canon=bool(req.force),
        retrieval_count=ret_count,
        chunk_embedding=chunk_emb,
        seed_embedding=seed_emb,
        user_approved=bool(req.force),
    )

    if native is not None:
        native.accept(result, chunk)

    # Execute promotion if approved
    promoted_eid = None
    if result.promote or req.force:
        if native is not None:
            graph = native
        else:
            _exec_ak = fabric._agent_key(req.workspace_id, req.agent_id)
            graph = fabric.private_graphs.get(_exec_ak)
            if graph is None:
                # Ensure agent is initialized
                fabric.create_agent(req.workspace_id, req.agent_id)
                graph = fabric.private_graphs.get(_exec_ak)

        if graph:
            promoted_eid = promote_chunk(
                chunk_id=req.chunk_id,
                chunk_text=chunk_text,
                doc_id=doc_id,
                memory_graph=graph,
                embedder=native.runtime.kernel.embedder if native is not None else fabric.kernel.embedder,
                step=req.step,
                extra_payload={
                    "promotion_force_requested": bool(req.force),
                    "promotion_evaluator_promote": bool(result.promote),
                },
            )

    if native is not None:
        return native.finish(promoted_eid)

    return {
        "ok": True,
        "evaluation": result.to_dict(),
        "promoted_eid": promoted_eid,
    }


@app.get("/promote/suggestions/{workspace_id}/{agent_id}")
def promote_suggestions(
    workspace_id: str,
    agent_id: str,
    max_suggestions: int = 10,
) -> Dict[str, Any]:
    """Scan archive chunks and return top promotion candidates."""
    from .promotion import suggest_promotions, load_retrieval_counts

    archive_dir = _safe_join_data_dir(
        "workspaces", workspace_id,
        "agents", agent_id, "memory_archive",
    )
    store = _get_archive_store(workspace_id, agent_id)
    if store is None:
        return {"ok": True, "suggestions": []}

    retrieval_counts = load_retrieval_counts(archive_dir)

    runtime = fabric.runtime() if hasattr(fabric, "runtime") else fabric
    if getattr(runtime, "native_mode", False):
        from .substrate.native_archive_promotion import seed_embedding
        seed_emb = seed_embedding(runtime, workspace_id, agent_id)
    else:
        # Get seed embedding if available
        seed_emb = None
        try:
            ident = fabric.ident_store.load(workspace_id, agent_id)
            if ident:
                seed_id = str(ident.seed.get("seed_id", "") or "")
                if seed_id:
                    cseed = fabric.character_store.load_seed(workspace_id, seed_id)
                    if cseed and cseed.seed_eids:
                        graph = fabric.private_graphs.get(fabric._agent_key(workspace_id, agent_id))
                        if graph:
                            import numpy as np
                            embs = []
                            for seid in cseed.seed_eids[:5]:
                                ent = graph.entities.get(int(seid))
                                if ent and hasattr(ent, "embedding") and ent.embedding is not None:
                                    embs.append(ent.embedding)
                            if embs:
                                seed_emb = np.mean(embs, axis=0)
        except Exception as e:
            _log.debug("Seed embedding unavailable: %s", e)
    suggestions = suggest_promotions(
        archive_store=store,
        seed_embedding=seed_emb,
        retrieval_counts=retrieval_counts,
        max_suggestions=max_suggestions,
    )
    return {"ok": True, "suggestions": suggestions}


# ---------------------------------------------------------------------------
# Event-Gated Compression endpoints (Phase 6)
# ---------------------------------------------------------------------------

class CompressTriggerRequest(BaseModel):
    workspace_id: str
    agent_id: str
    step: int

@app.post("/workspace/{workspace_id}/compress/trigger")
async def trigger_compression(
    workspace_id: str,
    req: CompressTriggerRequest,
    request: Request,
):
    """Manual compression trigger. Bypasses event detection, runs scorer+router+executor."""
    require_request_trust(
        request,
        "compress_trigger",
        workspace_id=workspace_id,
        agent_id=req.agent_id,
    )
    if not fabric._compress_enable:
        return {"ok": False, "error": "compression disabled (set TORMENT_COMPRESS_ENABLE=1)"}
    try:
        from .compression import (
            CompressionScorer, CompressionRouter, CompressionExecutor,
            _get_or_create_deep_store, _find_motifs_path, _log_compression_event,
        )
        from .coherence_field import compute_coherence_field as _ccf

        _trig_ak = fabric._agent_key(workspace_id, req.agent_id)
        graph = fabric.private_graphs.get(_trig_ak)
        if graph is None:
            raise HTTPException(status_code=404, detail=f"No private graph for agent {req.agent_id}")

        deep_store = _get_or_create_deep_store(fabric, req.agent_id, workspace_id=workspace_id)

        # Load coherence field
        coherence_field = None
        try:
            mp = _find_motifs_path(fabric, req.agent_id, workspace_id=workspace_id)
            if mp:
                mp = os.path.normpath(mp)
            if mp and os.path.exists(mp):
                with open(mp, "r", encoding="utf-8") as f:
                    md = json.load(f)
                if isinstance(md, dict):
                    md = md.get("motifs", [])
                coherence_field = _ccf(md)
        except Exception as e:
            _log.debug("Coherence field unavailable: %s", e)

        nodes = []
        for eid, ent in graph.entities.items():
            nodes.append({
                "eid": int(eid),
                "born_step": int(getattr(ent, "born_step", 0) or 0),
                "payload": dict(ent.payload or {}),
            })

        scorer = CompressionScorer()
        candidates = scorer.select_candidates(nodes, req.step, coherence_field)

        if not candidates:
            return {"ok": True, "message": "no compression candidates", "compressed": 0, "exported": 0}

        router = CompressionRouter()
        router.route_all(candidates, req.step)

        executor = CompressionExecutor(graph, deep_store)
        event = executor.execute(candidates, req.step, "manual")

        _log_compression_event(fabric, req.agent_id, event)
        fabric._compression_executors[req.agent_id] = executor

        return {
            "ok": True,
            "compressed": event.compressed,
            "exported_deep": event.exported_deep,
            "retained": event.retained,
            "candidates_evaluated": event.candidates_evaluated,
        }
    except HTTPException:
        raise
    except Exception as exc:
        _log.exception("compress/trigger failed")
        raise HTTPException(status_code=500, detail="Internal error during compression")


@app.get("/workspace/{workspace_id}/compress/status")
async def compression_status(workspace_id: str, agent_id: str):
    """Returns compression history, deep memory stats, event detector state."""
    result: Dict[str, Any] = {
        "enabled": fabric._compress_enable,
        "min_step": fabric._compress_min_step,
    }

    ak = fabric._agent_key(workspace_id, agent_id)

    # Event detector state
    detector = fabric._event_detectors.get(ak)
    if detector:
        result["detector"] = detector.state_dict()
    else:
        result["detector"] = None

    # Compression history
    executor = fabric._compression_executors.get(ak)
    if executor:
        result["history"] = executor.get_history()
    else:
        result["history"] = []

    # Deep memory stats
    deep_store = fabric._deep_stores.get(ak)
    if deep_store:
        result["deep_memory"] = deep_store.stats()
    else:
        result["deep_memory"] = None

    return result


class DeepMemoryQueryRequest(BaseModel):
    workspace_id: str
    agent_id: str
    text: str
    top_k: int = 5

@app.get("/workspace/{workspace_id}/spirit-return/status")
async def spirit_return_status(workspace_id: str, agent_id: str):
    """Spirit return diagnostics for an agent.

    Returns warmup tracker stats (including warmth distribution),
    deep memory count, and compaction status. Pure read-only.
    """
    from pathlib import Path
    result: Dict[str, Any] = {"agent_id": agent_id, "workspace_id": workspace_id}

    # Warmup tracker stats + warmth distribution
    try:
        from .spirit_return import WarmupTracker
        warmup_dir = Path(_safe_join_data_dir("workspaces", workspace_id, "agents", agent_id, "warmup"))
        tracker = WarmupTracker(warmup_dir, base_dir=DATA_DIR)
        stats = tracker.stats()

        # Add warmth distribution buckets
        tracker._ensure_loaded()
        if tracker._states:
            warmths = [ws.current_warmth for ws in tracker._states.values()]
            stats["warmth_distribution"] = {
                "cold_0_25": sum(1 for w in warmths if w < 0.25),
                "cool_25_50": sum(1 for w in warmths if 0.25 <= w < 0.50),
                "warm_50_75": sum(1 for w in warmths if 0.50 <= w < 0.75),
                "hot_75_100": sum(1 for w in warmths if w >= 0.75),
            }
        result["warmup"] = stats
    except Exception as exc:
        result["warmup"] = None
        _log.debug("warmup tracker failed: %s", exc)
        result["warmup_error"] = "warmup data unavailable"

    # Deep memory stats (for context)
    deep_store = fabric._deep_stores.get(fabric._agent_key(workspace_id, agent_id))
    if deep_store is not None:
        try:
            result["deep_memory"] = deep_store.stats()
        except Exception:
            result["deep_memory"] = None
    else:
        result["deep_memory"] = None

    return result


# --------------------------------------------------------------------------
# Spirit Reflection — post-response write-back (Phase 7b)
# --------------------------------------------------------------------------

class SpiritReflectionProcessReq(BaseModel):
    """Request body for POST /spirit-reflections/process.

    Called by the external orchestrator AFTER generating a response,
    passing the assembled context blocks and the final response text.
    """
    workspace_id: str
    agent_id: str
    query_text: str
    response_text: str
    blocks: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Assembled context blocks from /retrieve (the ones that were "
                    "actually sent to the LLM). Must include spirit-return metadata.",
    )
    current_step: int = Field(
        default=0,
        description="Current step counter for the agent.",
    )
    influence_threshold: Optional[float] = Field(
        default=None,
        description="Override default influence threshold (0.30). Lower = more reflections.",
    )
    cooldown_steps: Optional[int] = Field(
        default=None,
        description="Override default cooldown window (50 steps).",
    )


@app.post("/workspace/{workspace_id}/spirit-reflections/process")
def process_spirit_reflections_endpoint(
    workspace_id: str, req: SpiritReflectionProcessReq, request: Request,
) -> Dict[str, Any]:
    """Run the post-response spirit reflection pipeline.

    This endpoint is called AFTER the LLM generates a response.
    It inspects which spirit-return hits were in the assembled context,
    scores their influence on the response, and stores qualified
    reflection events.

    Fail-soft: if anything goes wrong, returns an error dict but
    NEVER raises an HTTP exception. The main response path is never
    affected.
    """
    # This is 0.6 only while reflections remain derived/observational output.
    # Re-review its tier if reflections become governance or decision inputs.
    require_request_trust(
        request,
        "spirit_reflection_process",
        workspace_id=workspace_id,
        agent_id=req.agent_id,
    )
    try:
        from pathlib import Path
        from .spirit_reflection import (
            process_spirit_reflections,
            SpiritReflectionStore,
            DEFAULT_INFLUENCE_THRESHOLD,
            DEFAULT_COOLDOWN_STEPS,
        )

        sr_dir = Path(_safe_join_data_dir("workspaces", workspace_id, "agents", req.agent_id, "spirit_reflections"))
        store = SpiritReflectionStore(sr_dir, base_dir=DATA_DIR)

        threshold = req.influence_threshold if req.influence_threshold is not None else DEFAULT_INFLUENCE_THRESHOLD
        cooldown = req.cooldown_steps if req.cooldown_steps is not None else DEFAULT_COOLDOWN_STEPS

        stored = process_spirit_reflections(
            blocks=req.blocks,
            response_text=req.response_text,
            query_text=req.query_text,
            current_step=req.current_step,
            store=store,
            influence_threshold=threshold,
            cooldown_steps=cooldown,
        )

        return {
            "ok": True,
            "reflections_stored": len(stored),
            "reflections": [e.to_dict() for e in stored],
            "store_stats": store.stats(),
        }

    except Exception as exc:
        # Fail soft — never break the caller's response flow
        _log.warning("spirit reflection processing failed: %s", _safe_log_value(str(exc)))
        return {
            "ok": False,
            "reflections_stored": 0,
            "error": "spirit reflection processing failed",
        }


@app.get("/workspace/{workspace_id}/spirit-reflections/status")
def spirit_reflections_status(workspace_id: str, agent_id: str) -> Dict[str, Any]:
    """Read-only diagnostics for the spirit reflection store.

    Returns: total count, recent reflections, rejection reason distribution,
    average influence score, mode distribution.
    """
    try:
        from pathlib import Path
        from .spirit_reflection import SpiritReflectionStore

        sr_dir = Path(_safe_join_data_dir("workspaces", workspace_id, "agents", agent_id, "spirit_reflections"))
        if not sr_dir.exists():
            return {
                "ok": True,
                "agent_id": agent_id,
                "workspace_id": workspace_id,
                "stats": {
                    "total_reflections": 0,
                    "unique_sources": 0,
                    "avg_influence": 0.0,
                    "mode_counts": {},
                },
                "recent": [],
            }

        store = SpiritReflectionStore(sr_dir, base_dir=DATA_DIR)
        recent = store.recent(n=10)

        return {
            "ok": True,
            "agent_id": agent_id,
            "workspace_id": workspace_id,
            "stats": store.stats(),
            "recent": [e.to_dict() for e in recent],
        }

    except Exception as exc:
        _log.warning("spirit reflection status failed: %s", _safe_log_value(str(exc)))
        return {
            "ok": False,
            "agent_id": agent_id,
            "workspace_id": workspace_id,
            "error": "spirit reflection status unavailable",
        }


@app.post("/workspace/{workspace_id}/deep-memory/query")
async def deep_memory_query(workspace_id: str, req: DeepMemoryQueryRequest):
    """Direct query against deep memory store. For debugging/research."""
    _dm_ak = fabric._agent_key(workspace_id, req.agent_id)
    deep_store = fabric._deep_stores.get(_dm_ak)
    if deep_store is None:
        return {"ok": True, "results": [], "message": "no deep memory store for this agent"}

    try:
        q_emb = fabric.kernel.embedder.embed(req.text)
        q_vec = __import__("numpy").asarray(q_emb, dtype=__import__("numpy").float32).reshape(-1)
        hits = deep_store.query(q_vec, top_k=req.top_k)
        return {
            "ok": True,
            "results": [h.to_dict() for h in hits],
        }
    except Exception as exc:
        _log.exception("deep-memory/query failed")
        raise HTTPException(status_code=500, detail="Internal error querying deep memory")


# ==========================================================================
# Agent Spine — Cognition Pipeline (v0.1)
# ==========================================================================

class CognitionRunReq(BaseModel):
    """Request body for POST /cognition/run."""
    workspace_id: str = Field(default="default")
    agent_id: str
    user_input: str
    mode: str = Field(default="auto")       # auto | engineering | strategic | identity
    priority: str = Field(default="normal")  # low | normal | high


_COGNITION_ERROR_KEYS = {"error", "exception", "traceback", "stack", "stacktrace"}

# Explicit allowlist of client-safe top-level fields the /cognition/run success response may return.
# Any other top-level field (including internal diagnostics) is dropped by the response builder below.
_COGNITION_SAFE_KEYS = (
    "ok", "task_id", "final_answer", "merged_findings", "dissent",
    "memory_effects", "drift_report", "governance_rejections",
    "role_summaries", "routing",
)

# JSON-serialisable primitive types that pass through the scrubber unchanged.
_COGNITION_SAFE_SCALARS = (str, int, float, bool, type(None))


def _sanitize_cognition_response(value: Any) -> Any:
    """Recursively scrub internal diagnostic fields from a value.

    - dict: denylisted keys (error/exception/traceback/stack/stacktrace) -> generic string; recurse others.
    - list/tuple: recurse each element (always returns a list).
    - primitives (str/int/float/bool/None): returned unchanged.
    - any other object (custom object, dataclass, set, etc.): dropped (None) so it cannot leak internals.
    """
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower() in _COGNITION_ERROR_KEYS:
                out[key] = "Cognition pipeline failed"
            else:
                out[key] = _sanitize_cognition_response(item)
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitize_cognition_response(item) for item in value]
    if isinstance(value, _COGNITION_SAFE_SCALARS):
        return value
    return None


# Allowlisted keys for each memory-effect entry; anything else (e.g. raw "error"/"exception") is dropped.
_MEMORY_EFFECT_SAFE_KEYS = (
    "proposal_id", "ingested", "rejected", "rejection_reason", "parent_eids",
    "source_role", "target_domain", "memory_type", "provenance_write_path",
)


def _safe_memory_effects(effects: Any) -> Any:
    """Rebuild each memory-effect entry from an allowlist; drop raw diagnostic keys (error/exception/etc.)."""
    if not isinstance(effects, (list, tuple)):
        return []
    out = []
    for eff in effects:
        if isinstance(eff, dict):
            out.append({k: _sanitize_cognition_response(eff[k]) for k in _MEMORY_EFFECT_SAFE_KEYS if k in eff})
        else:
            out.append(_sanitize_cognition_response(eff))
    return out


def _safe_drift_reason(reason: Any) -> str:
    """Withhold internals in free-form drift reasons. The live drift-check FAILURE fallback embeds str(e)
    (cognition/drift.py) -> replace with a generic client-safe reason; other reasons pass through as text."""
    text = str(reason)
    if text.startswith("Live drift check failed"):
        return "Live drift check failed (details withheld)"
    return text


def _safe_drift_report(dr: Any) -> Any:
    """Keep the structured drift fields but never pass free-form reasons blindly (they can embed str(e))."""
    scrubbed = _sanitize_cognition_response(dr)
    if isinstance(scrubbed, dict) and isinstance(scrubbed.get("reasons"), list):
        scrubbed["reasons"] = [_safe_drift_reason(r) for r in scrubbed["reasons"]]
    return scrubbed


def _build_cognition_response(result: Any) -> Dict[str, Any]:
    """Build the /cognition/run client response from an explicit ALLOWLIST of known-safe fields.

    Returns only the fields in _COGNITION_SAFE_KEYS (each recursively scrubbed). Unknown/diagnostic top-level
    fields are omitted entirely, so the client never receives arbitrary pipeline-produced diagnostic data and
    never a top-level key named error/exception/traceback/stack/stacktrace. Structured nested fields that can
    carry free-form internal text (drift_report.reasons, memory_effects entries) are rebuilt field-by-field.
    """
    src = result if isinstance(result, dict) else {}
    out: Dict[str, Any] = {}
    for key in _COGNITION_SAFE_KEYS:
        if key not in src:
            continue
        if key == "drift_report":
            out[key] = _safe_drift_report(src[key])
        elif key == "memory_effects":
            out[key] = _safe_memory_effects(src[key])
        else:
            out[key] = _sanitize_cognition_response(src[key])
    return out


@app.post("/cognition/run")
def cognition_run(req: CognitionRunReq, request: Request) -> Dict[str, Any]:
    """Execute the Agent Spine cognition pipeline.

    Single-pass pipeline: TaskPacket → Router → Apertures → Roles →
    Reintegration → Response.  See docs/archive/AGENT_SPINE_PLAN.md for design.
    """
    from .spine import OPERATION_REGISTRY

    # /cognition/run predates Spine routing, but it can become write-capable
    # through the archivist-writeback gate. Use the same registry authority
    # threshold as the governed cognition operation before touching Fabric.
    ctx = get_request_context(
        request,
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
    )
    required_min_trust = OPERATION_REGISTRY["cognition_run"].min_trust
    if ctx.trust_tier < required_min_trust:
        handle_trust_error(
            InsufficientTrustError(
                client_id=ctx.client_id,
                operation="cognition_run",
                required=required_min_trust,
                actual=ctx.trust_tier,
            )
        )

    from cognition.task_models import TaskPacket
    from cognition.pipeline import run_cognition_pipeline
    from cognition.drift import make_live_drift_check

    # Validate workspace and agent exist
    try:
        ws = fabric.get_workspace(req.workspace_id)
    except Exception:
        raise HTTPException(
            status_code=404,
            detail=f"Workspace '{req.workspace_id}' not found"
        )
    try:
        fabric.create_agent(req.workspace_id, req.agent_id)
    except Exception as exc:
        _log.debug("cognition/run agent setup failed: %s", exc)
        raise HTTPException(
            status_code=404,
            detail="Agent not found or could not be initialised"
        )

    # Build TaskPacket
    try:
        task = TaskPacket(
            workspace_id=req.workspace_id,
            agent_id=req.agent_id,
            user_input=req.user_input,
            mode=req.mode,
            priority=req.priority,
        )
    except ValueError as exc:
        _log.debug("cognition/run invalid task: %s", exc)
        raise HTTPException(status_code=422, detail="Invalid cognition task parameters")

    # Build character context function
    def character_fn(workspace_id, agent_id):
        agent_ident = fabric.create_agent(workspace_id, agent_id)
        return {
            "seed": agent_ident.seed,
            "overlay": agent_ident.overlay,
            "agent_id": agent_ident.agent_id,
        }

    # Build drift check function
    drift_check_fn = make_live_drift_check(fabric)

    # Get domain ranking
    _raw_domains = getattr(ws, 'domains', [])
    primary_domains = list(_raw_domains.keys()) if isinstance(_raw_domains, dict) else list(_raw_domains)

    # --- Lane-aware retrieval (v2.4.4) ---
    # Build lane-specific query functions using the Phase 1 helpers
    # from TormentFabric. Each lane returns truly scope-separated hits.
    from cognition.apertures import LaneQueryProvider

    def _private_lane(ws_id, ag_id, query_text, top_k):
        ak = fabric._agent_key(ws_id, ag_id)
        # Current helper shape (66b5e319): the lane reads through the same
        # qualified legacy read model fabric.query() builds.
        _ws = fabric.get_workspace(ws_id)
        read_model = fabric._legacy_query_read_model(
            _ws,
            workspace_id=ws_id,
            agent_id=ag_id,
            preferred_private_domain=None,
        )
        return fabric._query_private_lane(
            ak,
            ws_id,
            query_text,
            ag_id,
            top_k=top_k,
            read_model=read_model,
        )

    def _shared_lane(ws_id, ag_id, query_text, top_k, domain_id):
        _ws = fabric.get_workspace(ws_id)
        qemb = fabric.kernel.embedder.embed(query_text)
        dom_scores = _ws.router.rank_domains(qemb, top_k=2)
        domains = [d.domain_id for d in dom_scores]
        if domain_id:
            domains = [domain_id] + [d for d in domains if d != domain_id]
            domains = domains[:2]
        # Current helper shape (66b5e319); returns (hits, bridge_peek_domains),
        # which LaneQueryProvider already supports.
        read_model = fabric._legacy_query_read_model(
            _ws,
            workspace_id=ws_id,
            agent_id=ag_id,
            preferred_private_domain=None,
        )
        return fabric._query_shared_lane(
            _ws,
            ws_id,
            query_text,
            top_k=top_k,
            domains=domains,
            read_model=read_model,
        )

    def _deep_lane(ws_id, ag_id, query_text, top_k):
        ak = fabric._agent_key(ws_id, ag_id)
        qemb = fabric.kernel.embedder.embed(query_text)
        canonical_step = fabric._get_canonical_step(ak)
        return fabric._query_deep_lane(
            ak, ws_id, ag_id, qemb, top_k=top_k,
            canonical_step=canonical_step,
        )

    _lane_provider = LaneQueryProvider(
        private_fn=_private_lane,
        shared_fn=_shared_lane,
        deep_fn=_deep_lane,
    )

    # Lookup function for parent provenance inspection (Rules A-F).
    # Returns the payload dict for a memory entity, or None.
    def _lookup_memory_payload(ws_id: str, ag_id: str, eid: int):
        ak = fabric._agent_key(ws_id, ag_id)
        graph = fabric.private_graphs.get(ak)
        if graph is None or not hasattr(graph, "entities"):
            return None
        entity = graph.entities.get(eid)
        if entity is None:
            return None
        return entity.payload

    # Run pipeline (with write-back: approved proposals → fabric.ingest)
    result = run_cognition_pipeline(
        task=task,
        character_fn=character_fn,
        drift_check_fn=drift_check_fn,
        primary_domains=primary_domains[:3],  # top 3 domains
        ingest_fn=fabric.ingest,
        lookup_fn=_lookup_memory_payload,
        lane_provider=_lane_provider,
    )

    result_failed = (
        isinstance(result, dict)
        and (not result.get("ok", False) or str(result.get("status", "")).lower() == "error")
    )
    if result_failed:
        _log.warning(
            "cognition pipeline failed: %s",
            _safe_log_value(result.get("error", "Cognition pipeline failed")),
        )
        raise HTTPException(
            status_code=500,
            detail="Cognition pipeline failed",
        )

    return _build_cognition_response(result)


# ---------------------------------------------------------------------------
# Governed Spine — primary write interface (Phase 1 MCP prep)
# ---------------------------------------------------------------------------

class SpineSubmitReq(BaseModel):
    """Request model for POST /spine/submit_task."""
    workspace_id: str = Field(default="default")
    agent_id: str
    operation: str                                  # registered operation name
    payload: Dict[str, Any] = Field(default_factory=dict)
    mode: str = Field(default="auto")               # fast | full | auto
    idempotency_key: Optional[str] = None             # retry identity; never task_id


@app.post("/spine/submit_task")
def spine_submit_task(req: SpineSubmitReq, request: Request) -> Dict[str, Any]:
    """Primary governed entry point for all meaningful external operations.

    This is the public API surface for MCP tools and external clients.
    All write operations should go through here instead of targeting
    raw Fabric endpoints directly.

    The Spine determines the path (fast governance vs full cognition),
    checks trust, acquires locks, enforces invariants, dispatches to
    Fabric, and returns a governed response envelope.
    """
    from .spine import SpineRequest, submit_task, OPERATION_REGISTRY

    # Resolve auth context
    ctx = get_request_context(
        request,
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
    )

    # Build Spine request
    try:
        spine_req = SpineRequest(
            workspace_id=req.workspace_id,
            agent_id=req.agent_id,
            operation=req.operation,
            payload=req.payload,
            mode=req.mode,
            idempotency_key=req.idempotency_key,
        )
    except PublicMutationKeyError as exc:
        raise HTTPException(status_code=400, detail="Invalid Idempotency-Key") from exc

    # Preserve the established pre-dispatch provisioning for authorized write
    # operations, but never create state for an operation the caller cannot
    # perform.  Spine remains the dispatcher and final policy authority.
    spec = OPERATION_REGISTRY.get(req.operation)
    if (
        spec
        and spec.min_trust > 0
        and ctx.trust_tier >= spec.min_trust
        and not fabric.runtime().native_mode
    ):
        try:
            fabric.create_agent(req.workspace_id, req.agent_id)
        except Exception as exc:
            _log.debug("Agent setup skipped (may already exist): %s", exc)

    # Submit to Spine
    response = submit_task(spine_req, fabric, ctx)

    return response.to_dict()


@app.get("/spine/operations")
def spine_list_operations() -> Dict[str, Any]:
    """List all registered Spine operations with their routing policy."""
    from .spine import OPERATION_REGISTRY
    ops = []
    for name, spec in sorted(OPERATION_REGISTRY.items()):
        ops.append({
            "name": spec.name,
            "default_path": spec.default_path,
            "min_trust": spec.min_trust,
            "op_class": spec.op_class,
            "exposure_tier": spec.exposure_tier,
            "can_escalate": spec.can_escalate,
            "description": spec.description,
        })
    return {"operations": ops, "count": len(ops)}


# ---------------------------------------------------------------------------
# Tool-result ingest — governed memory write for external tool output
# ---------------------------------------------------------------------------

class ToolResultIngestReq(BaseModel):
    """Request model for POST /tool/ingest.

    This is a MEMORY operation, not an execution operation.
    TORMENT may remember what tools returned; it does not decide what tools
    to run.
    """
    workspace_id: str = Field(default="default")
    agent_id: str
    tool_name: str = Field(..., description="Identity of the tool that produced this result")
    content: str = Field(..., description="Raw tool output to store as memory")
    summary: Optional[str] = Field(default=None, description="Optional retrieval-friendly summary")
    step: int = Field(default=0)
    domain_id: Optional[str] = Field(default=None)
    session_id: Optional[str] = Field(default=None)
    tool_metadata: Optional[Dict[str, Any]] = Field(default=None,
        description="Optional structured metadata about the tool invocation (audit only)")
    supplied_embedding: Optional[List[float]] = Field(default=None)
    scope: str = Field(default="private")


@app.post("/tool/ingest")
def tool_result_ingest(req: ToolResultIngestReq, request: Request) -> Dict[str, Any]:
    """Ingest externally obtained tool output as a governed memory artifact.

    Routes through Spine governance as a 'tool_result_ingest' operation.
    The result is stored with tool-result provenance (source_type='tool_result',
    write_path='tool_ingest') and is queryable in normal retrieval.

    This endpoint does NOT execute tools, trigger autonomous actions, or
    create automation loops. It only stores what was already obtained
    externally.
    """
    from .spine import SpineRequest, submit_task

    ctx = get_request_context(
        request,
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
    )

    spine_req = SpineRequest(
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
        operation="tool_result_ingest",
        payload={
            "tool_name": req.tool_name,
            "content": req.content,
            "summary": req.summary,
            "step": req.step,
            "domain_id": req.domain_id,
            "session_id": req.session_id,
            "tool_metadata": req.tool_metadata,
            "supplied_embedding": req.supplied_embedding,
            "scope": req.scope,
        },
        idempotency_key=_idempotency_key_from_request(request),
    )
    response = submit_task(spine_req, fabric, ctx)
    if not response.allowed:
        raise HTTPException(status_code=403, detail=response.reason)
    if not response.ok:
        raise HTTPException(
            status_code=response.http_status if response.http_status else 500,
            detail=response.reason,
        )
    return response.result


# ---------------------------------------------------------------------------
# Spine status — lightweight pulse check for observability
# ---------------------------------------------------------------------------

@app.get("/spine/status")
def spine_status(workspace_id: Optional[str] = None) -> Dict[str, Any]:
    """Lightweight Spine status surface.

    Returns:
      - Active agents and their trust contexts
      - Recent Spine decisions (aggregated counts)
      - Recent failures and escalations
      - Drift summary for workspace agents
      - Incident log summary

    Not a full dashboard — just enough to answer "what just happened?"
    """
    from .incident_log import get_incident_log

    log = get_incident_log()
    result: Dict[str, Any] = {"ok": True, "timestamp": __import__("time").time()}

    # --- Incident summary ---
    result["incidents"] = log.summary()

    # --- Recent failures (last 10) ---
    recent_failures = log.query(failures_only=True, limit=10,
                                workspace_id=workspace_id)
    result["recent_failures"] = [f.to_dict() for f in recent_failures]

    # --- Recent escalations ---
    recent_all = log.query(limit=50, workspace_id=workspace_id)
    escalations = [i.to_dict() for i in recent_all if i.escalated][:10]
    result["recent_escalations"] = escalations

    # --- Active agents from Fabric state ---
    agents: List[Dict[str, Any]] = []
    for key in fabric.agent_states:
        # Canonical format is "workspace/agent" — split on first "/" only.
        # Legacy ":"-separated keys are handled as fallback.
        if "/" in key:
            ws, ag = key.split("/", 1)
        elif ":" in key:
            ws, ag = key.split(":", 1)
        else:
            ws, ag = "unknown", key
        if workspace_id and ws != workspace_id:
            continue
        # Get drift for this agent
        drift_score = 0.0
        drift_dir = "stable"
        try:
            cstate = fabric.character_store.load_state(ws, ag)
            if cstate:
                drift_score = float(cstate.drift_score)
                drift_dir = str(cstate.drift_direction or "stable")
        except Exception as e:
            _log.debug("Drift lookup failed: %s", e)

        # Memory count
        mem_count = 0
        try:
            graph = fabric.private_graphs.get(key)
            if graph:
                mem_count = len(graph.entities)
        except Exception as e:
            _log.debug("Memory count lookup failed: %s", e)

        agents.append({
            "workspace_id": ws,
            "agent_id": ag,
            "memory_count": mem_count,
            "drift_score": round(drift_score, 4),
            "drift_direction": drift_dir,
            "drift_status": "green" if abs(drift_score) < 0.10 else
                           "yellow" if abs(drift_score) < 0.20 else "red",
        })
    result["agents"] = agents
    result["agent_count"] = len(agents)

    return result


# ---------------------------------------------------------------------------
# Thinking Layer — Debug Endpoint
# ---------------------------------------------------------------------------

class GeometricContextReq(BaseModel):
    """Optional geometric kernel state for stance modulation testing."""
    coherence: float = Field(default=0.5, ge=0.0, le=1.0)
    stability: float = Field(default=0.5, ge=0.0, le=1.0)
    identity_lock: float = Field(default=0.5, ge=0.0, le=1.0)
    ambiguity_tolerance: float = Field(default=0.5, ge=0.0, le=1.0)
    social_resonance: float = Field(default=0.5, ge=0.0, le=1.0)


# Named geometric profiles for quick debug testing.
# Use via geometric_profile field instead of hand-typing all 5 values.
_GEO_PROFILES: Dict[str, Dict[str, float]] = {
    "neutral":             {"coherence": 0.50, "stability": 0.50, "identity_lock": 0.50, "ambiguity_tolerance": 0.50, "social_resonance": 0.50},
    "stable_locked":       {"coherence": 0.92, "stability": 0.90, "identity_lock": 0.95, "ambiguity_tolerance": 0.80, "social_resonance": 0.50},
    "drifting_fragile":    {"coherence": 0.30, "stability": 0.15, "identity_lock": 0.10, "ambiguity_tolerance": 0.20, "social_resonance": 0.35},
    "socially_open":       {"coherence": 0.70, "stability": 0.60, "identity_lock": 0.50, "ambiguity_tolerance": 0.50, "social_resonance": 0.95},
    "ambiguity_tolerant":  {"coherence": 0.85, "stability": 0.70, "identity_lock": 0.60, "ambiguity_tolerance": 0.95, "social_resonance": 0.50},
}


class ThinkingDebugReq(BaseModel):
    workspace_id: str = Field(default="default")
    agent_id: str
    text: str
    source_type: str = Field(default="user_text")
    metadata: Optional[Dict[str, Any]] = None
    capabilities: Optional[Dict[str, bool]] = Field(
        default=None,
        description="Optional character capability flags (e.g. contextual_abstention). "
                    "Pass to test stance layer behavior.",
    )
    geometric_context: Optional[GeometricContextReq] = Field(
        default=None,
        description="Optional geometric kernel state (all 0-1 normalized). "
                    "When supplied, stance thresholds are multiplicatively modulated. "
                    "Ignored if geometric_profile is set.",
    )
    geometric_profile: Optional[str] = Field(
        default=None,
        description="Named geometric profile for quick testing. "
                    "One of: neutral, stable_locked, drifting_fragile, socially_open, ambiguity_tolerant. "
                    "Takes precedence over geometric_context if both are set.",
    )


@app.get("/thinking/debug/geo_profiles")
def list_geo_profiles() -> Dict[str, Any]:
    """Return available named geometric profiles for debug testing."""
    return {"ok": True, "profiles": _GEO_PROFILES}


@app.post("/thinking/debug")
def thinking_debug(req: ThinkingDebugReq) -> Dict[str, Any]:
    """Run the thinking controller on raw input and return the full decision chain.

    Returns task frame, mode decision, memory plan, action decision, review result,
    optional response draft, and optional stance — all as JSON.
    Pass ``capabilities: {"contextual_abstention": true}`` to see stance output.
    Pass ``geometric_context: {...}`` or ``geometric_profile: "stable_locked"`` to test
    kernel-informed stance modulation.
    """
    from .thinking_models import GeometricStanceContext

    geo = None
    if req.geometric_profile and req.geometric_profile in _GEO_PROFILES:
        vals = _GEO_PROFILES[req.geometric_profile]
        geo = GeometricStanceContext(**vals)
    elif req.geometric_context is not None:
        geo = GeometricStanceContext(
            coherence=req.geometric_context.coherence,
            stability=req.geometric_context.stability,
            identity_lock=req.geometric_context.identity_lock,
            ambiguity_tolerance=req.geometric_context.ambiguity_tolerance,
            social_resonance=req.geometric_context.social_resonance,
        )

    result = thinking_controller.think(
        workspace_id=req.workspace_id,
        agent_id=req.agent_id,
        raw_input=req.text,
        source_type=req.source_type,
        metadata=req.metadata,
        capabilities=req.capabilities,
        geometric_context=geo,
    )
    return {"ok": True, "result": result.to_dict()}


@app.get("/spine/thinking_alignment/recent")
@app.get("/spine/alignment")
def thinking_alignment_recent(last_n: int = 50) -> Dict[str, Any]:
    """Return a summary of recent Spine ↔ thinking-controller alignment records.

    Query params:
        last_n  — how many of the most-recent records to include (default 50, max 200)

    The ring buffer populates when advisory thinking actually runs during a
    Spine submission (submit_task with advisory text present and
    TORMENT_THINKING_ADVISORY enabled); the env var alone does not populate it.
    Accessible via both /spine/thinking_alignment/recent and /spine/alignment.
    """
    from .spine import get_alignment_summary
    clamped = max(1, min(last_n, 200))
    return {"ok": True, **get_alignment_summary(clamped)}


# ---------------------------------------------------------------------------
# Phase 6 — Unified Observability Endpoint (optional)
# ---------------------------------------------------------------------------

@app.get("/debug/metrics")
async def debug_metrics(request: Request, workspace_id: str = "default", agent_id: Optional[str] = None):
    """Unified observability endpoint — aggregates memory, coherence, compression,
    motif, and hive mind stats into a single response.

    Optional: designed to be the one-stop diagnostic view for any TORMENT deployment.
    Cheap to call — reads only in-memory state, no disk scans.

    Query params:
        workspace_id: workspace to inspect (default: "default")
        agent_id: if provided, include per-agent detail; otherwise summarize all agents
    """
    result: Dict[str, Any] = {
        "workspace_id": workspace_id,
        "agent_id": agent_id,
    }

    # --- Feature flags ---
    result["features"] = {
        "compress_enable": fabric._compress_enable,
        "hivemind_enable": fabric._hivemind_enable,
        "srg_enable": fabric._srg_enable,
        "character_enable": fabric._character_enable,
        "checkpoint_enable": fabric._checkpoint_enable,
    }
    ctx = get_request_context(request, workspace_id=workspace_id, agent_id=agent_id)
    flags = build_companion_runtime_flags()
    if ctx.trust_tier < TRUST_OPERATOR:
        # Copy the named entries before either the normal or missing-workspace
        # HTTP return; internal/operator consumers retain the full raw values.
        flags = dict(flags)
        for name in ("TORMENT_DATA_DIR", "TORMENT_SERVER_LAUNCHER_PATH", "TORMENT_TEST_CONDITION"):
            flags[name] = {**flags[name], "effective_value": "<redacted>"}
    result["companion_runtime_flags"] = flags

    # --- Workspace existence check ---
    ws = fabric.workspaces.get(workspace_id)
    if ws is None:
        result["error"] = f"workspace '{workspace_id}' not found"
        return result

    # --- Agent list ---
    agent_ids_list: List[str] = []
    if agent_id:
        agent_ids_list = [agent_id]
    else:
        # Discover agents from private_graphs keys
        prefix = f"{workspace_id}/"
        for ak in fabric.private_graphs:
            if ak.startswith(prefix):
                agent_ids_list.append(ak[len(prefix):])

    # --- Per-agent metrics ---
    agents_metrics: Dict[str, Any] = {}
    for aid in agent_ids_list:
        ak = fabric._agent_key(workspace_id, aid)
        am: Dict[str, Any] = {}

        # Memory count
        graph = fabric.private_graphs.get(ak)
        if graph is not None:
            am["memory_count"] = len(graph.entities) if hasattr(graph, "entities") else 0
        else:
            am["memory_count"] = 0

        # Compression state
        detector = getattr(fabric, "_event_detectors", {}).get(ak)
        if detector is not None:
            am["compression"] = {
                "last_compression_step": detector.last_compression_step,
                "compression_events_total": detector.compression_events_total,
                "warning_active": detector.warning_active,
                "prev_in_corridor": detector.prev_in_corridor,
            }
        else:
            am["compression"] = None

        # Compression history (last 5 events for brevity)
        executor = getattr(fabric, "_compression_executors", {}).get(ak)
        if executor is not None:
            history = executor.get_history()
            am["compression_recent"] = history[-5:] if history else []
        else:
            am["compression_recent"] = []

        # Deep memory stats
        deep_store = getattr(fabric, "_deep_stores", {}).get(ak)
        if deep_store is not None:
            try:
                am["deep_memory"] = deep_store.stats()
            except Exception:
                am["deep_memory"] = None
        else:
            am["deep_memory"] = None

        # Character drift (if available)
        if fabric._character_enable:
            try:
                cstate = fabric.character_store.load_state(workspace_id, aid)
                if cstate is not None:
                    am["character"] = {
                        "drift_score": cstate.drift_score,
                        "drift_direction": cstate.drift_direction,
                        "distance_to_seed": getattr(cstate, "distance_to_seed", None),
                        "core_count": getattr(cstate, "core_count", None),
                        "relational_count": getattr(cstate, "relational_count", None),
                        "situational_count": getattr(cstate, "situational_count", None),
                    }
                else:
                    am["character"] = None
            except Exception:
                am["character"] = None

        agents_metrics[aid] = am

    result["agents"] = agents_metrics

    # --- Domain-level metrics ---
    domains_metrics: Dict[str, Any] = {}
    for domain_id in ws.domains:
        dm: Dict[str, Any] = {}

        # Motif stats
        reg = ws.motif_regs.get(domain_id)
        if reg is not None:
            motifs = reg.motifs
            dm["motif_count"] = len(motifs)
            if motifs:
                strengths = [float(getattr(m, "strength", 0) or 0) for m in motifs.values()]
                dm["motif_avg_strength"] = round(sum(strengths) / len(strengths), 4) if strengths else 0
                dm["motif_max_strength"] = round(max(strengths), 4) if strengths else 0
            else:
                dm["motif_avg_strength"] = 0
                dm["motif_max_strength"] = 0

            # Entropy via coherence field
            try:
                from .coherence_field import compute_coherence_field as _cf_compute
                motif_rows = []
                for mid, mm in motifs.items():
                    motif_rows.append({
                        "motif_id": mid,
                        "label": getattr(mm, "label", mid),
                        "centroid": list(getattr(mm, "centroid", []) or []),
                        "strength": float(getattr(mm, "strength", 0) or 0),
                        "members": list(getattr(mm, "members", []) or []),
                    })
                if motif_rows:
                    field = _cf_compute(motif_rows)
                    roles = [r.get("role", "") for r in field]
                    dm["coherence_field"] = {
                        "basin_count": roles.count("basin"),
                        "ridge_count": roles.count("ridge"),
                        "plateau_count": roles.count("plateau"),
                    }
            except Exception as e:
                _log.debug("Coherence field unavailable: %s", e)
        else:
            dm["motif_count"] = 0

        # Shared memory count
        shared_graph = ws.shared_graphs.get(domain_id)
        if shared_graph is not None:
            dm["shared_memory_count"] = len(shared_graph.entities) if hasattr(shared_graph, "entities") else 0
        else:
            dm["shared_memory_count"] = 0

        # Proposal stats
        prop_reg = ws.proposals.get(domain_id)
        if prop_reg is not None:
            try:
                dm["proposals_total"] = len(getattr(prop_reg, "proposals", []))
            except Exception as e:
                _log.debug("Proposal count unavailable: %s", e)

        domains_metrics[domain_id] = dm

    result["domains"] = domains_metrics

    # --- Collective field summary ---
    try:
        cfield = getattr(fabric, "_collective_fields", {}).get(workspace_id)
        if cfield is not None:
            result["collective"] = {
                "packet_count": len(getattr(cfield, "packets", [])),
                "convergence_events": len(getattr(cfield, "convergence_log", [])),
            }
        else:
            result["collective"] = None
    except Exception:
        result["collective"] = None

    return result


@app.get("/debug/provenance")
async def debug_provenance(
    workspace_id: str = "default",
    agent_id: Optional[str] = None,
    limit: int = 50,
    source_role: Optional[str] = None,
    write_path: Optional[str] = None,
):
    """Inspect provenance metadata on stored memories.

    Returns provenance objects from the most recent memories, with optional
    filtering by source_role or write_path. This is the primary debug surface
    for verifying that provenance tagging works correctly.

    Query params:
        workspace_id: workspace to inspect (default: "default")
        agent_id: if provided, inspect only this agent's private graph
        limit: max memories to return (default: 50, max: 200)
        source_role: filter to only this source_role value
        write_path: filter to only this write_path value
    """
    limit = min(max(1, limit), 200)
    result: Dict[str, Any] = {
        "workspace_id": workspace_id,
        "agent_id": agent_id,
        "filters": {},
    }
    if source_role:
        result["filters"]["source_role"] = source_role
    if write_path:
        result["filters"]["write_path"] = write_path

    ws = fabric.workspaces.get(workspace_id)
    if ws is None:
        result["error"] = f"workspace '{workspace_id}' not found"
        return result

    # Collect memories from relevant graphs
    memories: List[Dict[str, Any]] = []

    # Discover agents
    agent_ids_list: List[str] = []
    if agent_id:
        agent_ids_list = [agent_id]
    else:
        prefix = f"{workspace_id}/"
        for ak in fabric.private_graphs:
            if ak.startswith(prefix):
                agent_ids_list.append(ak[len(prefix):])

    for aid in agent_ids_list:
        ak = fabric._agent_key(workspace_id, aid)
        graph = fabric.private_graphs.get(ak)
        if graph is None or not hasattr(graph, "entities"):
            continue
        for eid, entity in graph.entities.items():
            payload = entity.payload or {}
            prov = payload.get("provenance")
            # Derive compact classification BEFORE legacy normalization
            # so "collective" → "collective_echo" (canonical helper) rather
            # than being overwritten by the display-only SOURCE_MEMORY mapping.
            _prov_type = _derive_prov_type(prov)
            # Normalize legacy provenance strings to a synthetic dict for safe access.
            # Legacy bare string (e.g. "collective") is a pre-ProvenanceV1 artifact —
            # normalize to SOURCE_MEMORY and preserve the raw value in `notes` so the
            # read-path vocabulary stays inside VALID_SOURCE_TYPES (provenance_v1.py).
            # This is display-only; no writeback path uses this normalized dict.
            _prov_is_dict = isinstance(prov, dict)
            if prov and not _prov_is_dict:
                _legacy_raw = str(prov)
                prov = {
                    "source_type": "memory",  # SOURCE_MEMORY
                    "notes": f"legacy_bare_string={_legacy_raw!r}",
                }
                _prov_is_dict = True
            # Apply filters (only on dict provenance)
            if source_role and (not _prov_is_dict or prov.get("source_role") != source_role):
                continue
            if write_path and (not _prov_is_dict or prov.get("write_path") != write_path):
                continue
            memories.append({
                "eid": eid,
                "agent_id": aid,
                "scope": "private",
                "provenance_type": _prov_type,
                "summary": (payload.get("summary") or str(payload.get("text", ""))[:120]) if payload else "",
                "provenance": prov,
                "has_provenance": prov is not None,
                "created_step": payload.get("step"),
            })

    # Sort by eid descending (most recent first), then cap
    memories.sort(key=lambda m: m["eid"], reverse=True)
    memories = memories[:limit]

    # Summary stats
    total = len(memories)
    with_prov = sum(1 for m in memories if m["has_provenance"])
    by_source_type: Dict[str, int] = {}
    by_write_path: Dict[str, int] = {}
    by_source_role: Dict[str, int] = {}
    for m in memories:
        p = m.get("provenance")
        if p:
            st = p.get("source_type", "unknown")
            wp = p.get("write_path", "unknown")
            sr = p.get("source_role") or "(null)"
            by_source_type[st] = by_source_type.get(st, 0) + 1
            by_write_path[wp] = by_write_path.get(wp, 0) + 1
            by_source_role[sr] = by_source_role.get(sr, 0) + 1

    result["stats"] = {
        "total_inspected": total,
        "with_provenance": with_prov,
        "without_provenance": total - with_prov,
        "by_source_type": by_source_type,
        "by_write_path": by_write_path,
        "by_source_role": by_source_role,
    }
    result["memories"] = memories

    return result
