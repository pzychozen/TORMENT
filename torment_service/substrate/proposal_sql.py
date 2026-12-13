"""Indexed proposal payloads, status events and R19 pending operations.

Payloads are lossless JSON numbers, not quantized vectors. Each independent
proposal identity has its own payload. Frozen decisions reference that payload;
only a registry row makes it visible. Identity counters keep their original owner.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict
from pathlib import Path
import hashlib
import json
import sqlite3
import uuid

from .proposal_schema import CONTRACT
from .collective_sql import Store as CoreStore, exact
from ..atomic_publication import PublicationConflict

_active = ContextVar('proposal_sql_operation', default=None)

def payload_key(workspace, domain, proposal_id):
    # Identity-addressed, never content deduplication. Concurrent publishers of
    # the SAME UUID choose the same reference before either transaction starts.
    return uuid.uuid5(uuid.NAMESPACE_URL, exact(['native-proposal-sql/v1', workspace, domain, proposal_id])).bytes

def discover(root, workspace):
    from .deployment_selector import selector_paths, read_selector_state
    from .deployment_core_maintenance import contained_core_path
    root = Path(root).resolve()
    active = _active.get()
    if active is not None and (active.root, active.workspace) == (root, workspace):
        return active
    if not selector_paths(root).marker_path.exists():
        return None
    state = read_selector_state(data_root=root)
    if state is None or state.core_relative_path is None:
        return None
    path = contained_core_path(data_root=root, core_relative_path=state.core_relative_path, require_exists=True)
    c = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    try:
        row = _selection(c, workspace)
    finally:
        c.close()
    if row is None:
        return None
    if row != (CONTRACT,):
        raise PublicationConflict('unsupported proposal storage contract')
    return Store(root, workspace, path, state)

def _selection(c, workspace):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='pr_workspace'").fetchone():
        return None
    return c.execute('SELECT contract FROM pr_workspace WHERE workspace=?', (workspace,)).fetchone()

def verify_archives(root):
    from .deployment_selector import selector_paths, read_selector_state
    from .deployment_core_maintenance import contained_core_path
    root = Path(root).resolve()
    if not selector_paths(root).marker_path.exists():
        return
    state = read_selector_state(data_root=root)
    if state is None or state.core_relative_path is None:
        return
    path = contained_core_path(data_root=root, core_relative_path=state.core_relative_path, require_exists=True)
    c = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
    try:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='pr_workspace'").fetchone():
            return
        for workspace, raw in c.execute('SELECT workspace,archive_manifest FROM pr_workspace'):
            manifest = json.loads(raw)
            expected = {x['path'] for x in manifest if x['exists']}
            base = root / 'workspaces' / workspace / 'domains'
            actual = {p.relative_to(root).as_posix() for pattern in ('*/proposals.jsonl', '*/proposal_events.jsonl') for p in base.glob(pattern)}
            if actual != expected:
                raise PublicationConflict('proposal archive file set changed; close old writers')
            for item in manifest:
                p = root / item['path']
                if p.is_symlink() or not p.resolve().is_relative_to(root):
                    raise PublicationConflict('proposal archive escapes owner')
                if p.exists() != item['exists'] or (item['exists'] and hashlib.sha256(p.read_bytes()).hexdigest() != item['sha256']):
                    raise PublicationConflict('proposal archive changed; restore original evidence')
    finally:
        c.close()

class Store(CoreStore):
    @contextmanager
    def operation(self, connection):
        if self.connection is not None:
            raise PublicationConflict('proposal connection already bound')
        self.connection = connection
        token = _active.set(self)
        try:
            yield self
        finally:
            _active.reset(token)
            self.connection = None

    @contextmanager
    def transaction(self):
        with self.opened() as c:
            if c.in_transaction:
                raise PublicationConflict('proposal publication requires its own transaction')
            c.execute('BEGIN IMMEDIATE')
            try:
                yield c
                c.execute('COMMIT')
            except BaseException:
                if c.in_transaction:
                    c.execute('ROLLBACK')
                raise

    def freeze(self, c, value, *, payload_id=None):
        from ..proposals import ShareProposal
        value = asdict(ShareProposal(**value))
        if value['workspace_id'] != self.workspace:
            raise PublicationConflict('proposal payload workspace differs')
        encoded = exact(value)
        sha = hashlib.sha256(encoded.encode()).hexdigest()
        row = c.execute('SELECT payload_id,original_json,original_sha256 FROM pr_payload WHERE workspace=? AND domain_id=? AND proposal_id=?',
                        (self.workspace, value['domain_id'], value['proposal_id'])).fetchone()
        if row:
            if json.loads(row[1]) != value or hashlib.sha256(row[1].encode()).hexdigest() != row[2]:
                raise PublicationConflict('proposal UUID already has different immutable facts')
            return row[0]
        pid = payload_id if payload_id is not None else payload_key(self.workspace, value['domain_id'], value['proposal_id'])
        c.execute('INSERT INTO pr_payload VALUES (?,?,?,?,?,?)', (pid, self.workspace, value['domain_id'], value['proposal_id'], encoded, sha))
        return pid

    def original(self, c, payload_id):
        row = c.execute('SELECT workspace,domain_id,proposal_id,original_json,original_sha256 FROM pr_payload WHERE payload_id=?', (payload_id,)).fetchone()
        if row is None or row[0] != self.workspace or hashlib.sha256(row[3].encode()).hexdigest() != row[4]:
            raise PublicationConflict('proposal payload missing or changed')
        value = json.loads(row[3])
        if (value['workspace_id'], value['domain_id'], value['proposal_id']) != row[:3]:
            raise PublicationConflict('proposal payload identity differs')
        return value

    def publish(self, c, value):
        pid = self.freeze(c, value)
        if c.execute('SELECT 1 FROM pr_registry WHERE payload_id=?', (pid,)).fetchone():
            return True
        domain = value['domain_id']
        order = c.execute('SELECT COALESCE(MAX(append_order),0)+1 FROM pr_registry WHERE workspace=? AND domain_id=?', (self.workspace, domain)).fetchone()[0]
        status, note, ts = value['status'], value.get('note'), value.get('processed_ts')
        # Previously unknown proposal events retain their original meaning if
        # their proposal is subsequently published. No new admission rule.
        for raw, in c.execute('SELECT event_json FROM pr_event WHERE workspace=? AND domain_id=? AND proposal_id=? ORDER BY event_order', (self.workspace, domain, value['proposal_id'])):
            e = json.loads(raw)
            status, note, ts = e.get('status', status), e.get('note', note), int(e['ts'])
        c.execute('INSERT INTO pr_registry VALUES (?,?,?,?,?,?,?,?,?)', (pid, self.workspace, domain, value['proposal_id'], value['created_ts'], order, status, note, ts))
        return False

    def event(self, c, domain, value):
        c.execute('INSERT INTO pr_event(workspace,domain_id,proposal_id,event_json) VALUES (?,?,?,?)', (self.workspace, domain, value['proposal_id'], exact(value)))
        row = c.execute('SELECT effective_status,effective_note,effective_ts FROM pr_registry WHERE workspace=? AND domain_id=? AND proposal_id=?', (self.workspace, domain, value['proposal_id'])).fetchone()
        if row:
            c.execute('UPDATE pr_registry SET effective_status=?,effective_note=?,effective_ts=? WHERE workspace=? AND domain_id=? AND proposal_id=?',
                      (value.get('status', row[0]), value.get('note', row[1]), int(value['ts']), self.workspace, domain, value['proposal_id']))

    def read(self, domain, *, identities=None, pending=False, limit=None, status=None, newest=False):
        from ..proposals import ShareProposal
        with self.opened() as c:
            where = 'r.workspace=? AND r.domain_id=?'
            args = [self.workspace, domain]
            if pending:
                where += " AND r.effective_status='pending'"
            elif status is not None and status != 'any':
                where += ' AND r.effective_status=?'
                args.append(status)
            if identities is not None:
                identities = list(dict.fromkeys(identities))
                if not identities:
                    return {}
                where += ' AND r.proposal_id IN (' + ','.join('?' for _ in identities) + ')'
                args.extend(identities)
            order = 'r.created_ts DESC,r.append_order' if newest else ('r.created_ts,r.append_order' if pending else 'r.append_order')
            query = 'SELECT r.payload_id,r.effective_status,r.effective_note,r.effective_ts FROM pr_registry r WHERE ' + where + ' ORDER BY ' + order
            if limit is not None and limit >= 0:
                query += ' LIMIT ?'
                args.append(limit)
            rows = c.execute(query, args).fetchall()
            if limit is not None and limit < 0:
                rows = rows[:limit]
            result = {}
            for pid, status, note, ts in rows:
                value = self.original(c, pid)
                value.update(status=status, note=note, processed_ts=ts)
                result[value['proposal_id']] = ShareProposal(**value)
            return result

def reference(payload_id):
    return {'native_proposal_reference': str(uuid.UUID(bytes=payload_id))}

def resolve(store, c, raw):
    value = json.loads(raw)
    if isinstance(value, dict) and set(value) == {'native_proposal_reference'}:
        return store.original(c, uuid.UUID(value['native_proposal_reference']).bytes)
    return value
