"""Explicit closed-Hive echo cutover, inspection export and reversible rollback.

Recover pending work with the existing host first. Startup never runs migration.
Original files remain immutable archival evidence; new records use the core.
"""
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import argparse,hashlib,json,time
from .storage_maintenance import external_home,configuration as _configuration,maintenance as _maintenance
from .proposal_storage import _backup,_logical_digest,rollback

def migrate(home,*,profile=None,workspace=None,confirm_offline=False,backup_directory=None,_boundary=lambda name:None):
    if not confirm_offline:raise ValueError('Close the host and all direct writers; --confirm-offline is required')
    home=external_home(home)
    config=_configuration(home,profile,workspace)
    from torment_service.substrate import echo_schema as es
    from torment_service.substrate.echo_sql import Store,exact,archive_paths,verify_archives
    from torment_service.substrate.collective_sql import discover as collective
    from torment_service.substrate.connection import open_existing_native_core_connection
    from torment_service.substrate.schema import require_current_schema,_validate_schema
    from torment_service.substrate.admitted_runtime import require_closed_maintenance
    from torment_service.substrate.deployment_selector import read_selector_state
    from torment_service.substrate.native_public_mutation_receipts import _decode_reservation,_key
    from torment_service.substrate.native_collective_delivery import deliveries
    root=Path(config['data_root']).resolve();ws=config['workspace']
    with _maintenance(config) as owner:
        verify_archives(root)
        if collective(root,ws) is None:raise ValueError('Explicit collective SQL migration is required first')
        path=Path(owner.authority_facts.core_database_path)
        with open_existing_native_core_connection(path) as opened:
            c=opened.connection;require_closed_maintenance(c);require_current_schema(c)
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='he_workspace'").fetchone():
                if c.execute('SELECT contract FROM he_workspace WHERE workspace=?',(ws,)).fetchone()!=(es.CONTRACT,):raise ValueError('Echo workspace contract differs')
                return dict(status='ALREADY_MIGRATED',workspace=ws)
            ops=c.execute("SELECT idempotency_namespace_id,idempotency_key,operation_kind,canonical_intent_json FROM operations WHERE operation_kind LIKE 'NATIVE_PUBLIC_MUTATION_RECEIPT_%' OR operation_kind='NATIVE_GENERAL_PROPOSAL_V1_PLAN'").fetchall()
            keys={(r[0],r[1]) for r in ops}
            for ns,key,kind,raw in ops:
                if kind=='NATIVE_PUBLIC_MUTATION_RECEIPT_RESERVED':
                    r=_decode_reservation(raw)
                    if (ns,_key('COMPLETE',r.native_operation_key)) not in keys:raise ValueError('Recover unfinished native work before cutover')
            if c.execute("SELECT 1 FROM hc_publication WHERE lifecycle!='COMPLETE' LIMIT 1").fetchone():raise ValueError('Recover collective publication before cutover')
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='pr_recovery'").fetchone() and c.execute('SELECT 1 FROM pr_recovery WHERE applied=0 LIMIT 1').fetchone():raise ValueError('Recover proposal publication before cutover')
            native=owner._recover_active_runtime(workspace_id=ws)
            roster=owner._genesis_completion.expanded_intent.initial_agents()
            # Admission declares the owners. Equal EIDs or matching text never
            # establish the private recipient of an old file.
            agent_ids=[x['agent_id'] for x in roster]
            scopes={agent:native.lookup_private(agent).fabric_routing_scope for agent in agent_ids}
            runtime=SimpleNamespace(native_owner=owner)
            plans=[]
            for agent in agent_ids:
                for delivery in deliveries(runtime,ws,agent):
                    delivery.validate_tracker()
                    entries={name:delivery._read(name) for name in ('accepted','ingested','successor','patched','complete')}
                    if entries['complete'] is None or entries['ingested'] is None:raise ValueError('Recover unfinished compound delivery before cutover')
                    if entries['ingested'].get('eid') is not None and (entries['successor'] is None or entries['patched'] is None):raise ValueError('Completed echo lacks original successor evidence')
                    completion=entries['complete'];plan=delivery._plan()
                    if completion.get('binding')!=delivery.binding or completion.get('event_id')!=delivery.event_id or completion['result'].get('eligible') is not True or completion['result'].get('echo_eid')!=entries['ingested'].get('eid'):
                        raise ValueError('Historical echo completion differs')
                    plans.append((delivery,entries))
            paths=archive_paths(root,ws);artifacts=[]
            admitted_paths={d._path(name) for d,entries in plans for name,value in entries.items() if value is not None}
            tracker=root/'workspaces'/ws/'collective/reingest_log.jsonl'
            for p in paths:
                if p.is_symlink() or not p.resolve().is_relative_to(root):raise ValueError('Echo source escapes owner')
                if p!=tracker and p not in admitted_paths:raise ValueError('Unqualified historical echo file; retained for review')
                raw=p.read_bytes();artifacts.append(dict(path=p.relative_to(root).as_posix(),sha256=hashlib.sha256(raw).hexdigest(),raw=raw))
            tracking=[]
            if tracker.exists():
                raw=tracker.read_bytes()
                if raw and not raw.endswith(b'\n'):raise ValueError('Incomplete tracker; recover before cutover')
                for line in raw.splitlines():
                    if not line.strip():continue
                    row=json.loads(line)
                    if not isinstance(row,dict) or not isinstance(row.get('agent_id'),str) or not row['agent_id'] or not isinstance(row.get('event_id'),str) or not row['event_id']:raise ValueError('Malformed tracker identities')
                    int(row['ts']);tracking.append(row)
            for d,entries in plans:
                if sum(r['agent_id']==d.agent and r['event_id']==d.event_id for r in tracking)!=1:raise ValueError('Completed echo lacks its unique original tracker')
            backup=Path(backup_directory).resolve() if backup_directory else home.parent/('echo_preimage_'+uuid4().hex)
            if backup.is_relative_to(home):raise ValueError('Backup must be outside the home')
            record=_backup(home,path,c,backup)
            (backup/'RESTORE.json').write_text(json.dumps(record,indent=2)+'\n')
            manifest=[{k:v for k,v in x.items() if k!='raw'} for x in artifacts]
            backend=Store(root,ws,path,read_selector_state(data_root=root));mid=uuid4().bytes;now=time.time_ns()
            c.execute('BEGIN IMMEDIATE')
            try:
                for sql in es.DDL.values():c.execute(sql)
                c.execute("INSERT INTO maintenance_events VALUES (?,'SCHEMA_UPGRADE',?,?,?)",(mid,now,now,es.DETAIL))
                c.execute('INSERT INTO schema_migration_ledger VALUES (?,?,?,?,?,?,?)',(es.MIGRATION,1,2,1,2,mid,now))
                c.execute('INSERT INTO he_workspace VALUES (?,?,?,?)',(ws,es.CONTRACT,mid,exact(manifest)))
                for agent,scope in scopes.items():
                    c.execute('INSERT INTO he_owner VALUES (?,?,?,?,?)',(scope.runtime_scope.legacy_source_namespace_id.bytes,scope.idempotency_namespace_id.bytes,ws,agent,native.representation_lane.dimension))
                for d,entries in plans:
                    for name,value in entries.items():
                        if value is not None:backend.put(c,d.binding,d.key,d.native_key,name,value,receipt_namespace=d.scope.idempotency_namespace_id.bytes)
                for row in tracking:
                    c.execute('INSERT INTO he_tracking(workspace,agent,event_id,ts,extras_json) VALUES (?,?,?,?,?)',(ws,row['agent_id'],row['event_id'],int(row['ts']),exact({k:v for k,v in row.items() if k not in ('agent_id','event_id','ts')})))
                _boundary('BEFORE_COMMIT')
                if {p.relative_to(root).as_posix() for p in archive_paths(root,ws)}!={a['path'] for a in artifacts}:raise ValueError('Archive set changed during migration')
                for a in artifacts:
                    if (root/a['path']).read_bytes()!=a['raw']:raise ValueError('Archive changed during migration')
                _validate_schema(c);c.execute('COMMIT')
            except BaseException:
                if c.in_transaction:c.execute('ROLLBACK')
                raise
            record.update(cutover_digest=_logical_digest(c),root=str(root),workspace=ws)
            (backup/'RESTORE.json').write_text(json.dumps(record,indent=2)+'\n')
            _boundary('AFTER_COMMIT')
            return dict(status='MIGRATED',contract=es.CONTRACT,workspace=ws,backup=str(backup),deliveries=len(plans),tracker_records=len(tracking),owners=len(scopes))

def export(home,destination,*,profile=None,workspace=None,confirm_offline=False):
    if not confirm_offline:raise ValueError('--confirm-offline is required')
    home=external_home(home);config=_configuration(home,profile,workspace);out=Path(destination).resolve()
    if out.is_relative_to(home):raise ValueError('Export must be outside the home')
    from torment_service.substrate.echo_sql import discover,verify_archives
    from torment_service.substrate.native_collective_delivery import deliveries
    with _maintenance(config) as owner:
        verify_archives(config['data_root']);backend=discover(config['data_root'],config['workspace'])
        if backend is None:raise ValueError('Echo SQL is not selected')
        out.mkdir(parents=True,exist_ok=False)
        with backend.opened() as c:agents=[r[0] for r in c.execute('SELECT agent FROM he_owner WHERE workspace=?',(config['workspace'],)).fetchall()]
        for agent in agents:
            for d in deliveries(SimpleNamespace(native_owner=owner),config['workspace'],agent):
                target=out/agent/d.directory.name
                if not target.resolve().is_relative_to(out):raise ValueError('Export escapes destination')
                target.mkdir(parents=True)
                for stage in ('accepted','ingested','successor','patched','complete'):
                    value=d._read(stage)
                    if value is not None:(target/(stage+'.json')).write_text(json.dumps(value,ensure_ascii=True,indent=2)+'\n')
        with backend.opened() as c:
            rows=[dict(json.loads(extra),agent_id=agent,event_id=event,ts=ts) for agent,event,ts,extra in c.execute('SELECT agent,event_id,ts,extras_json FROM he_tracking WHERE workspace=? ORDER BY tracking_order',(config['workspace'],)).fetchall()]
        (out/'reingest_log.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=True)+'\n' for r in rows))
    return dict(status='EXPORTED',destination=str(out),active_backend_unchanged=True)

def main(argv=None):
    from .storage_maintenance import command
    return command(globals(),argv)

if __name__=='__main__':raise SystemExit(main())
