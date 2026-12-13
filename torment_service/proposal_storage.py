"""Explicit offline proposal cutover, export and reversible pre-use rollback.

No startup path invokes this module. A migrated home must use this implementation;
retained JSONL files are evidence, not a second active writer.
"""
from pathlib import Path
from contextlib import contextmanager
import argparse
import hashlib
import json
import sqlite3
import time
import uuid
import zipfile

from .storage_maintenance import external_home, configuration as _configuration, maintenance as _maintenance

def _hash(raw):
    return hashlib.sha256(raw).hexdigest()

def _logical_digest(c):
    return _hash('\n'.join(c.iterdump()).encode('utf-8'))



def _backup(home, path, c, backup):
    backup.mkdir(parents=True, exist_ok=False)
    dst = sqlite3.connect(backup / 'core.db')
    try:
        c.backup(dst)
    finally:
        dst.close()
    files = []
    with zipfile.ZipFile(backup / 'home_files.zip', 'x', zipfile.ZIP_DEFLATED) as z:
        for p in home.rglob('*'):
            if not p.is_file() or p == path or p.suffix == '.lock' or p.name.endswith(('-wal', '-shm')):
                continue
            if p.name == 'selector.sqlite':
                src = sqlite3.connect(p.as_uri() + '?mode=ro', uri=True)
                dst = sqlite3.connect(backup / 'selector.sqlite')
                try:
                    src.backup(dst)
                finally:
                    dst.close(); src.close()
                raw = (backup / 'selector.sqlite').read_bytes()
            else:
                raw = p.read_bytes()
            rel = p.relative_to(home).as_posix()
            z.writestr(rel, raw)
            files.append(dict(path=rel, bytes=len(raw), sha256=_hash(raw)))
    with zipfile.ZipFile(backup / 'home_files.zip') as z:
        for item in files:
            if _hash(z.read(item['path'])) != item['sha256']:
                raise ValueError('Home backup verification failed')
    return dict(home=str(home), core_path=str(path), core_sha256=_hash((backup / 'core.db').read_bytes()), files=files)

def migrate(home, *, profile=None, workspace=None, confirm_offline=False, backup_directory=None, _boundary=lambda name: None):
    if not confirm_offline:
        raise ValueError('Close all owners/direct writers and supply --confirm-offline')
    home = external_home(home)
    config = _configuration(home,profile,workspace)
    from torment_service.substrate import proposal_schema as ps
    from torment_service.substrate.proposal_sql import Store, exact, reference
    from torment_service.substrate.schema import require_current_schema, _validate_schema
    from torment_service.substrate.connection import open_existing_native_core_connection
    from torment_service.substrate.admitted_runtime import require_closed_maintenance
    from torment_service.substrate.deployment_selector import read_selector_state
    from torment_service.substrate.native_public_mutation_receipts import _decode_reservation, _decode_payload, _key
    from torment_service.substrate.native_general_proposal import PREFIX
    from torment_service.proposals import ShareProposal
    root, ws = Path(config['data_root']).resolve(), config['workspace']
    with _maintenance(config) as owner:
        path = Path(owner.authority_facts.core_database_path)
        with open_existing_native_core_connection(path) as opened:
            c = opened.connection
            require_closed_maintenance(c); require_current_schema(c)
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='pr_workspace'").fetchone():
                if c.execute('SELECT contract FROM pr_workspace WHERE workspace=?', (ws,)).fetchone() != (ps.CONTRACT,):
                    raise ValueError('Different proposal workspace/contract already installed')
                return dict(status='ALREADY_MIGRATED', workspace=ws)
            # One explicit offline historical walk. Runtime pending discovery is
            # indexed afterwards; historical receipt strings are never rewritten.
            ops = c.execute('SELECT idempotency_namespace_id,idempotency_key,operation_kind,canonical_intent_json,rowid FROM operations').fetchall()
            keys = {(r[0], r[1]) for r in ops}
            recovery = []
            for ns, key, kind, raw, order in ops:
                if kind == 'NATIVE_PUBLIC_MUTATION_RECEIPT_RESERVED':
                    r = _decode_reservation(raw)
                    if (ns, _key('COMPLETE', r.native_operation_key)) not in keys:
                        raise ValueError('Recover unfinished native operations before proposal cutover')
                if kind == PREFIX + '_PLAN':
                    p = _decode_payload(raw)
                    operation = p['parent']['operation']
                    done = (ns, PREFIX + ':APPLIED:' + operation) in keys
                    if not done:
                        raise ValueError('Recover unfinished R19 publication before cutover')
                    recovery.append((ns, operation, order, 1))
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='hc_publication'").fetchone() and c.execute("SELECT 1 FROM hc_publication WHERE lifecycle!='COMPLETE' LIMIT 1").fetchone():
                raise ValueError('Recover unfinished collective publication before cutover')
            artifacts = []
            base = root / 'workspaces' / ws / 'domains'
            for domain in sorted(p for p in base.glob('*') if p.is_dir()):
                for filename in ('proposals.jsonl', 'proposal_events.jsonl'):
                    p = domain / filename
                    if p.is_symlink() or not p.resolve().is_relative_to(root):
                        raise ValueError('Proposal source escapes its owner')
                    raw = p.read_bytes() if p.exists() else None
                    artifacts.append(dict(path=p.relative_to(root).as_posix(), domain=domain.name, kind=filename,
                        exists=raw is not None, sha256=_hash(raw) if raw is not None else None, raw=raw))
            backup = Path(backup_directory).resolve() if backup_directory else home.parent / ('proposal_preimage_' + uuid.uuid4().hex)
            if backup.is_relative_to(home):
                raise ValueError('Backup must be outside the character home')
            record = _backup(home, path, c, backup)
            (backup / 'RESTORE.json').write_text(json.dumps(record, indent=2) + '\n')
            mid, now = uuid.uuid4().bytes, time.time_ns()
            manifest = [{k: v for k, v in x.items() if k != 'raw'} for x in artifacts]
            backend = Store(root, ws, path, read_selector_state(data_root=root))
            counts = dict(proposals=0, events=0, historical_plans=len(recovery), collective_payload_references=0)
            c.execute('BEGIN IMMEDIATE')
            try:
                for sql in ps.DDL.values(): c.execute(sql)
                c.execute("INSERT INTO maintenance_events VALUES (?,'SCHEMA_UPGRADE',?,?,?)", (mid, now, now, ps.DETAIL))
                c.execute('INSERT INTO schema_migration_ledger VALUES (?,?,?,?,?,?,?)', (ps.MIGRATION, 1, 2, 1, 2, mid, now))
                c.execute('INSERT INTO pr_workspace VALUES (?,?,?,?)', (ws, ps.CONTRACT, mid, exact(manifest)))
                for artifact in artifacts:
                    for line in (artifact['raw'] or b'').splitlines():
                        if not line.strip(): continue
                        value = json.loads(line)
                        if artifact['kind'] == 'proposals.jsonl':
                            p = ShareProposal(**value)
                            if (p.workspace_id, p.domain_id) != (ws, artifact['domain']):
                                raise ValueError('Historical proposal owner differs; no relationship invented')
                            if backend.publish(c, value):
                                raise ValueError('Duplicate historical proposal UUID requires review; originals retained')
                            counts['proposals'] += 1
                        else:
                            # The old reader used the current clock if ts was
                            # absent. That cannot be frozen without changing its
                            # semantics, so such records require explicit review.
                            if 'ts' not in value:
                                raise ValueError('Historical event lacks a stable timestamp; originals retained')
                            backend.event(c, artifact['domain'], value)
                            counts['events'] += 1
                c.executemany('INSERT INTO pr_recovery VALUES (?,?,?,?)', recovery)
                if c.execute("SELECT 1 FROM sqlite_master WHERE name='hc_publication'").fetchone():
                    for pid, raw in c.execute('SELECT publication_id,proposal_bytes FROM hc_publication WHERE workspace=? AND proposal_bytes IS NOT NULL', (ws,)).fetchall():
                        payload_id = backend.freeze(c, json.loads(raw))
                        c.execute('UPDATE hc_publication SET proposal_bytes=? WHERE publication_id=?', (exact(reference(payload_id)).encode(), pid))
                        counts['collective_payload_references'] += 1
                _boundary('BEFORE_COMMIT')
                for item in artifacts:
                    p = root / item['path']
                    if (p.read_bytes() if p.exists() else None) != item['raw']:
                        raise ValueError('Proposal archive changed during migration')
                _validate_schema(c)
                c.execute('COMMIT')
            except BaseException:
                if c.in_transaction: c.execute('ROLLBACK')
                raise
            record.update(cutover_digest=_logical_digest(c), root=str(root), workspace=ws)
            (backup / 'RESTORE.json').write_text(json.dumps(record, indent=2) + '\n')
            _boundary('AFTER_COMMIT')
            return dict(status='MIGRATED', contract=ps.CONTRACT, workspace=ws, backup=str(backup), counts=counts)

def rollback(backup_directory, *, confirm_offline=False):
    """Reverse cutover before subsequent writes. Never discard later experiences."""
    if not confirm_offline:
        raise ValueError('--confirm-offline is required')
    backup = Path(backup_directory).resolve()
    record = json.loads((backup / 'RESTORE.json').read_text())
    home = external_home(record['home']); root = Path(record['root']).resolve()
    path = Path(record['core_path']).resolve()
    if root != home or not path.is_relative_to(root):
        raise ValueError('Rollback binding differs')
    if _hash((backup / 'core.db').read_bytes()) != record['core_sha256']:
        raise ValueError('Backup digest differs')
    from torment_service.substrate.home_ownership import HomeLock
    lock = HomeLock(root, exclusive=True)
    try:
        c = sqlite3.connect(path)
        try:
            if _logical_digest(c) != record['cutover_digest']:
                raise ValueError('Home has changed since cutover; rollback would discard later work. Export and retain both states instead.')
            src = sqlite3.connect((backup / 'core.db').as_uri() + '?mode=ro', uri=True)
            try: src.backup(c)
            finally: src.close()
        finally: c.close()
    finally:
        lock.close()
    return dict(status='ROLLED_BACK', home=str(home), original_archives_preserved=True)

def export(home, destination, *, profile=None, workspace=None, confirm_offline=False):
    if not confirm_offline: raise ValueError('--confirm-offline is required')
    home = external_home(home); config = _configuration(home,profile,workspace)
    out = Path(destination).resolve()
    if out.is_relative_to(home): raise ValueError('Export must be outside the home')
    from torment_service.substrate.proposal_sql import discover
    with _maintenance(config):
        backend = discover(config['data_root'], config['workspace'])
        if backend is None: raise ValueError('Proposal SQL storage is not selected')
        out.mkdir(parents=True, exist_ok=False)
        with backend.opened() as c:
            domains = c.execute('SELECT domain_id FROM pr_registry WHERE workspace=? UNION SELECT domain_id FROM pr_event WHERE workspace=?', (config['workspace'], config['workspace'])).fetchall()
            for domain, in domains:
                target = out / domain
                if not target.resolve().is_relative_to(out): raise ValueError('Export domain escapes destination')
                target.mkdir()
                rows = [backend.original(c, r[0]) for r in c.execute('SELECT payload_id FROM pr_registry WHERE workspace=? AND domain_id=? ORDER BY append_order', (config['workspace'], domain))]
                (target / 'proposals.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
                events = c.execute('SELECT event_json FROM pr_event WHERE workspace=? AND domain_id=? ORDER BY event_order', (config['workspace'], domain)).fetchall()
                (target / 'proposal_events.jsonl').write_text(''.join(r[0] + '\n' for r in events), encoding='utf-8')
    return dict(status='EXPORTED', destination=str(out), active_backend_unchanged=True)


def main(argv=None):
    from .storage_maintenance import command
    return command(globals(),argv)

if __name__ == '__main__': raise SystemExit(main())
