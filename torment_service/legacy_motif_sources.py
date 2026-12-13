"""Source ownership for the legacy domain motif catalog (no geometry here).

EIDs are local to a graph. Ordered references accompany, never replace, the
historical member list. Unqualified historical entries remain unresolved.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np

from .embedding_store import EmbeddingShardReader, load_embedding
from .pathing import safe_slug


class LegacyMotifSources:
    def __init__(self, data_dir: str, workspace_id: str, domain_id: str):
        self.root = Path(data_dir).resolve()
        self.workspace = safe_slug(workspace_id, 'workspace_id')
        self.domain = safe_slug(domain_id, 'domain_id')
        self.live_graphs: dict[str, Any] = {}
        self._rows: dict[str, tuple[tuple[int, int], dict[int, dict]]] = {}

    def _path(self, scope: str, qualifier: str) -> Path:
        qualifier = safe_slug(qualifier, 'source qualifier')
        if scope == 'private':
            tail = ('agents', qualifier, 'private')
        elif scope == 'shared' and qualifier == self.domain:
            tail = ('domains', qualifier, 'shared')
        else:
            raise ValueError('motif source scope mismatch')
        path = self.root.joinpath('workspaces', self.workspace, *tail).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError('motif source escapes root')
        return path

    def bind(self, graph: Any, eid: int) -> dict:
        """Called by the writer holding the exact source graph, before attach."""
        path = Path(graph.data_dir).resolve()
        base = self.root / 'workspaces' / self.workspace
        parts = path.relative_to(base).parts
        if len(parts) != 3:
            raise ValueError('unsupported motif source graph')
        scope = 'private' if parts[0] == 'agents' and parts[2] == 'private' else 'shared'
        qualifier = parts[1]
        if path != self._path(scope, qualifier):
            raise ValueError('motif source graph mismatch')
        ent = graph.entities[int(eid)]
        payload = ent.payload or {}
        ref = dict(version=1, workspace_id=self.workspace, domain_id=self.domain,
                   scope=scope, qualifier=qualifier, eid=int(eid),
                   born_step=int(ent.born_step), created_ts=payload.get('created_ts'))
        if not self._matches(ref, dict(born_step=ent.born_step, payload=payload)):
            raise ValueError('motif source ownership mismatch')
        self.live_graphs[str(path)] = graph
        return ref

    def _matches(self, ref: dict, row: dict) -> bool:
        p = row.get('payload') or {}
        # Some established seed/proposal writers carry ownership in the graph
        # rather than duplicate it in payload. Any supplied fact must agree.
        expected = dict(workspace_id=self.workspace, domain_id=self.domain, scope=ref['scope'])
        if ref['scope'] == 'private':
            expected['agent_id'] = ref['qualifier']
            if p.get('user_id') not in (None, ref['qualifier']):
                return False
        return (all(p.get(k, v) == v for k, v in expected.items())
                and row.get('born_step', 0) == ref['born_step']
                and p.get('created_ts') == ref['created_ts'])

    def resolve(self, ref: Any, eid: int):
        """Read the current canonical source, without creating a private home."""
        if not isinstance(ref, dict) or set(ref) != {
            'version','workspace_id','domain_id','scope','qualifier','eid','born_step','created_ts'
        }:
            return None
        if (ref['version'] != 1 or ref['workspace_id'] != self.workspace
            or ref['domain_id'] != self.domain or type(ref['eid']) is not int
            or ref['eid'] != eid or type(ref['born_step']) is not int
            or type(ref['created_ts']) is not int):
            return None
        try:
            path = self._path(ref['scope'], ref['qualifier'])
            graph = self.live_graphs.get(str(path))
            if graph is not None:
                ent = graph.entities.get(eid)
                row = None if ent is None else dict(born_step=ent.born_step, payload=ent.payload)
            else:
                nodes = path / 'nodes.jsonl'
                stat = nodes.stat()
                stamp = (stat.st_mtime_ns, stat.st_size)
                cached = self._rows.get(str(path))
                if cached is None or cached[0] != stamp:
                    rows = {}
                    with nodes.open(encoding='utf-8') as stream:
                        for line in stream:
                            if line.strip():
                                row = json.loads(line)
                                rows[int(row['eid'])] = row
                    cached = (stamp, rows)
                    self._rows[str(path)] = cached
                row = cached[1].get(eid)
            if row is None or not self._matches(ref, row):
                return None
            return path, row['payload'], graph
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def vector(self, ref: Any, eid: int):
        source = self.resolve(ref, eid)
        if source is None:
            return None
        path, payload, graph = source
        if graph is not None:
            return load_embedding(eid, payload, graph._shard_reader, str(path))
        reader = EmbeddingShardReader(str(path / 'embeddings'))
        try:
            vector = load_embedding(eid, payload, reader, str(path))
            return None if vector is None else np.array(vector, dtype=np.float32, copy=True)
        finally:
            reader.close()
