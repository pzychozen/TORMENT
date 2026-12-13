"""Shared Archive owner and existing automatic recall accounting/filter lane.

No ordinary-memory query, kernel input or promotion is performed here. Caches
belong to the caller's application lifetime; native ownership is checked even
on cache hits, as on the original Archive HTTP route.
"""
import logging
import os

from .archive_memory import ArchiveStore
from .pathing import safe_join, validate_structural_path_component
from .governance import filter_llm_facing, SURFACE_LLM_CONTEXT

log = logging.getLogger(__name__)


class ArchivePathError(ValueError):
    """Keep the HTTP path error distinct from native qualification refusal."""


def get_archive_store(runtime, workspace_id, agent_id, *, cache, data_root=None):
    ws = validate_structural_path_component(workspace_id, 'workspace_id')
    agent = validate_structural_path_component(agent_id, 'agent_id')
    native = bool(getattr(runtime, 'native_mode', False))
    root = os.path.realpath(runtime.data_dir if native or data_root is None else data_root)
    if native:
        runtime._active_runtime(ws).lookup_private(agent)
        key = f'{root}|{id(runtime)}|{ws}/{agent}'
    else:
        key = f'{ws}/{agent}'
    if key not in cache:
        try:
            archive_dir = safe_join(root, 'workspaces', ws, 'agents', agent, 'memory_archive')
        except ValueError as exc:
            raise ArchivePathError('Archive path escapes data directory') from exc
        owner = runtime.cognition_fabric if native else runtime
        cache[key] = ArchiveStore(archive_dir=archive_dir, embedder=runtime.kernel.embedder,
            sqlite_index=owner._get_sqlite_index(ws, agent), trusted_root=root)
    return cache[key]


def retrieve_accounted(store, query, **options):
    """Original /retrieve ordering: select, count, then FILTER-A (no refill)."""
    hits = store.retrieve(query=query, **options) if store.chunk_count else []
    if hits:
        try:
            from .promotion import increment_retrieval_counts
            increment_retrieval_counts(store.archive_dir, [h['chunk_id'] for h in hits if h.get('chunk_id')])
        except Exception as exc:
            log.debug('Non-critical lookup failed: %s', exc)
    return hits


def filter_archive(hits):
    documents = {str(h.get('chunk_id')): str(h.get('doc_id', '')) for h in hits}
    result = filter_llm_facing(hits, surface=SURFACE_LLM_CONTEXT, id_field='chunk_id')
    excluded = [dict(chunk_id=str(e.get('chunk_id', '')),
        doc_id=documents.get(str(e.get('chunk_id', '')), ''),
        excluded_reason=str(e.get('excluded_reason', ''))) for e in result['excluded']]
    return result['results'], excluded
