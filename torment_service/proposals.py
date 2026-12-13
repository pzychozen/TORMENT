# proposals.py
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Dict, List, Optional
import os, json, time, uuid
from pathlib import Path
from .atomic_publication import (_replacement_lock, _replace_if_exact_predecessor_locked, publish_if_absent, PublicationConflict)
import numpy as np

from .pathing import safe_join, validate_structural_path_component

def _now_ts() -> int:
    return int(time.time())

def _validate_path_component(value: str, label: str = "identifier") -> str:
    """Reject empty values and path traversal characters in user-provided identifiers."""
    try:
        return validate_structural_path_component(value, label)
    except ValueError as exc:
        if value == ".":
            raise ValueError(f"Invalid {label}: must not be '.'") from exc
        raise ValueError(f"Invalid {label}: must not contain path separators or '..'")

@dataclass
class ShareProposal:
    proposal_id: str
    workspace_id: str
    domain_id: str
    agent_id: str
    summary: str
    embedding: List[float]
    mtype: str
    confidence: float
    strength: float
    created_ts: int
    status: str  # pending|approved|rejected
    half_life_days: Optional[float] = None
    processed_ts: Optional[int] = None
    note: Optional[str] = None

class ProposalRegistry:
    """
    Workspace/domain proposals, using explicitly selected native SQLite storage
    or the unchanged historical JSONL backend for unmigrated homes.

    We keep it simple and auditable: each proposal is written once; status updates
    are written as new records in an events file (proposals_events.jsonl).
    """
    def __init__(self, data_dir: str, workspace_id: str, domain_id: str) -> None:
        self.data_dir = os.path.realpath(data_dir)
        self._trusted_root = self.data_dir
        self.workspace_id = workspace_id
        self.domain_id = domain_id
        _validate_path_component(workspace_id, "workspace_id")
        _validate_path_component(domain_id, "domain_id")
        self._domain_root(create=True)

    def _domain_root(self, *, create: bool) -> str:
        """Resolve the domain root against the original trusted data root."""
        parts = ("workspaces", self.workspace_id, "domains", self.domain_id)
        root = safe_join(self._trusted_root, *parts)
        if create:
            os.makedirs(root, exist_ok=True)
            # A directory may have been replaced while it was being created.
            root = safe_join(self._trusted_root, *parts)
        return root

    def _sink_path(self, filename: str) -> str:
        """Re-establish physical containment immediately before a file sink."""
        self._domain_root(create=True)
        return safe_join(
            self._trusted_root,
            "workspaces", self.workspace_id, "domains", self.domain_id, filename,
        )

    @property
    def path(self) -> str:
        return self._sink_path("proposals.jsonl")

    @property
    def events_path(self) -> str:
        return self._sink_path("proposal_events.jsonl")

    def prepare(
        self,
        agent_id: str,
        summary: str,
        embedding: np.ndarray,
        mtype: str,
        confidence: float,
        strength: float,
        half_life_days: Optional[float] = None,
    ) -> ShareProposal:
        p = ShareProposal(
            proposal_id=str(uuid.uuid4()),
            workspace_id=self.workspace_id,
            domain_id=self.domain_id,
            agent_id=agent_id,
            summary=summary,
            embedding=[float(x) for x in embedding.astype("float32").tolist()],
            mtype=mtype,
            confidence=float(confidence),
            strength=float(strength),
            half_life_days=half_life_days,
            created_ts=_now_ts(),
            status="pending",
        )
        return p

    def submit(self, agent_id, summary, embedding, mtype, confidence, strength, half_life_days=None):
        # Direct and collective calls still construct a fresh UUID each time.
        return self.publish_prepared(self.prepare(agent_id, summary, embedding,
            mtype, confidence, strength, half_life_days))

    @staticmethod
    def proposal_bytes(proposal):
        return (json.dumps(asdict(proposal), ensure_ascii=False) + os.linesep).encode("utf-8")

    def publish_prepared(self, proposal, *, expected_bytes=None):
        if (not isinstance(proposal, ShareProposal) or proposal.workspace_id != self.workspace_id
                or proposal.domain_id != self.domain_id):
            raise PublicationConflict("proposal registry binding differs")
        row = self.proposal_bytes(proposal)
        if expected_bytes is not None and row != expected_bytes:
            raise PublicationConflict("prepared proposal bytes differ")
        backend = self.native_backend()
        if backend is not None:
            with backend.transaction() as connection:
                backend.publish(connection, asdict(proposal))
            return proposal
        # Resolve the directory first. Resolving an existing target on Windows
        # briefly opens it without delete sharing, so do that only under its lock.
        path = Path(self._domain_root(create=True)) / "proposals.jsonl"
        with _replacement_lock(path):
            if Path(self.path) != path:
                raise PublicationConflict("proposal target was redirected")
            before = path.read_bytes() if path.exists() else None
            matches = []
            for line in (before or b'').splitlines():
                if line.strip():
                    value = json.loads(line)
                    if value.get('proposal_id') == proposal.proposal_id: matches.append(value)
            if matches:
                if len(matches) != 1 or matches[0] != asdict(proposal):
                    raise PublicationConflict("existing proposal identity differs or is duplicated")
                return proposal
            prefix = before or b''
            separator = b'' if not prefix or prefix.endswith(b'\n') else os.linesep.encode()
            after = prefix + separator + row
            if before is None:
                publish_if_absent(path, after)
                if path.read_bytes() != after: raise PublicationConflict("proposal registry appeared")
            else:
                _replace_if_exact_predecessor_locked(path, before, after)
        return proposal

    def list_pending(self, limit: int = 2000) -> List[ShareProposal]:
        """Return proposals whose *effective* status is still 'pending'.

        This replays the events file so that approved/rejected proposals
        are correctly excluded — the raw proposals.jsonl only stores the
        original submission status.
        """
        backend = self.native_backend()
        if backend is not None:
            return list(backend.read(self.domain_id, pending=True, limit=limit).values())
        latest = self.apply_events()
        if not latest:
            return []
        pending = [p for p in latest.values() if p.status == "pending"]
        # Sort by creation time (oldest first) for stable ordering
        pending.sort(key=lambda p: p.created_ts)
        return pending[:limit]

    def mark(self, proposal_id: str, status: str, note: Optional[str] = None) -> None:
        evt = {
            "proposal_id": proposal_id,
            "workspace_id": self.workspace_id,
            "domain_id": self.domain_id,
            "status": status,
            "note": note,
            "ts": _now_ts(),
        }
        backend = self.native_backend()
        if backend is not None:
            with backend.transaction() as connection:
                backend.event(connection, self.domain_id, evt)
            return
        with open(self.events_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(evt, ensure_ascii=False) + "\n")

    def apply_events(self) -> Dict[str, ShareProposal]:
        backend = self.native_backend()
        if backend is not None:
            return backend.read(self.domain_id)
        # Readers share the publication rendezvous so their Windows handles do
        # not deny replacement. Status-event interpretation remains unchanged.
        path = Path(self._domain_root(create=True)) / "proposals.jsonl"
        with _replacement_lock(path):
            if Path(self.path) != path:
                raise PublicationConflict("proposal target was redirected")
            return self._apply_events_locked()

    def native_backend(self):
        from .substrate.proposal_sql import discover
        return discover(self.data_dir, self.workspace_id)

    def get_many(self, proposal_ids):
        """Resolve only the source identities needed by approval/recovery."""
        backend = self.native_backend()
        if backend is not None:
            return backend.read(self.domain_id, identities=proposal_ids)
        selected = set(proposal_ids)
        return {k: v for k, v in self.apply_events().items() if k in selected}

    def list_status(self, status='pending', limit=200):
        backend = self.native_backend()
        if backend is not None:
            return list(backend.read(self.domain_id, status=status, newest=True, limit=limit).values())
        items = [p for p in self.apply_events().values() if status == 'any' or p.status == status]
        items.sort(key=lambda p: p.created_ts, reverse=True)
        return items[:limit]

    def publish_collective(self, proposal, *, expected_bytes, verify_only=False):
        """Original fail-soft distinction: proven rollback vs uncertain commit."""
        from .collective_publication import publish_row, verify_row
        backend = self.native_backend()
        if backend is None:
            if verify_only:
                verify_row(self.path, asdict(proposal), ('proposal_id',), expected_bytes, guard=lambda:self.path)
                return {'status': 'PUBLISHED', 'already_present': True}
            return publish_row(self.path, asdict(proposal), identity=('proposal_id',), encoded=expected_bytes, fail_soft=True, guard=lambda:self.path)
        if (proposal.workspace_id, proposal.domain_id) != (self.workspace_id, self.domain_id) or expected_bytes != self.proposal_bytes(proposal):
            raise PublicationConflict('collective proposal binding differs')
        import sqlite3
        with backend.opened() as c:
            def present():
                row = c.execute('SELECT p.payload_id FROM pr_payload p JOIN pr_registry r USING(payload_id) WHERE p.workspace=? AND p.domain_id=? AND p.proposal_id=?',
                    (self.workspace_id, self.domain_id, proposal.proposal_id)).fetchone()
                if row is not None and backend.original(c, row[0]) != asdict(proposal):
                    raise PublicationConflict('collective proposal changed')
                return row is not None
            if verify_only:
                if not present():
                    raise PublicationConflict('acknowledged collective proposal missing')
                return {'status': 'PUBLISHED', 'already_present': True}
            if c.in_transaction:
                raise PublicationConflict('collective proposal transaction already open')
            try:
                c.execute('BEGIN IMMEDIATE')
                existed = backend.publish(c, asdict(proposal))
                c.execute('COMMIT')
            except sqlite3.Error as exc:
                try:
                    if c.in_transaction:
                        c.execute('ROLLBACK')
                    published = present()
                except Exception as uncertain:
                    raise PublicationConflict('collective SQL publication outcome uncertain') from uncertain
                if published:
                    return {'status': 'PUBLISHED', 'already_present': False, 'late_error': type(exc).__name__}
                return {'status': 'FAILED', 'error': type(exc).__name__, 'reason': 'verified rollback; no publication effect'}
            except BaseException:
                if c.in_transaction:
                    c.execute('ROLLBACK')
                raise
            return {'status': 'PUBLISHED', 'already_present': existed}

    def _apply_events_locked(self) -> Dict[str, ShareProposal]:
        """
        Rebuild latest status for proposals by replaying events.
        Returns mapping proposal_id -> latest proposal object with updated status fields.
        """
        latest: Dict[str, ShareProposal] = {}
        if os.path.exists(self.path):
            with open(self.path, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    p = ShareProposal(**obj)
                    latest[p.proposal_id] = p
        if os.path.exists(self.events_path):
            with open(self.events_path, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    e = json.loads(line)
                    pid = e["proposal_id"]
                    p = latest.get(pid)
                    if p is None:
                        continue
                    p.status = e.get("status", p.status)
                    p.note = e.get("note", p.note)
                    p.processed_ts = int(e.get("ts", _now_ts()))
                    latest[pid] = p
        return latest
