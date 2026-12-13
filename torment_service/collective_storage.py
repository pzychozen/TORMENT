"""Explicit closed-home STORAGE-01A migration; ordinary startup never migrates."""
from pathlib import Path
import argparse,json,hashlib,time,uuid,shutil,sqlite3,zipfile
from .storage_maintenance import external_home, configuration, maintenance
from .proposal_storage import _logical_digest, rollback

def migrate(home,*,profile=None,workspace=None,confirm_offline=False,backup_directory=None,_boundary=lambda name:None):
    if not confirm_offline:raise ValueError('Close all owners and direct writers; --confirm-offline is required')
    home=external_home(home);config=configuration(home,profile,workspace)
    from torment_service.substrate import collective_schema as cs
    from torment_service.substrate.collective_sql import Store,exact,uid
    from torment_service.substrate.schema import require_current_schema,_validate_schema
    from torment_service.substrate.connection import open_existing_native_core_connection
    from torment_service.substrate.deployment_selector import read_selector_state
    from torment_service.substrate.native_public_mutation_receipts import _decode_payload,_key,_decode_reservation
    from torment_service.substrate.native_collective_publication import NativeCollectivePublication,_Receipts
    from torment_service.substrate.admitted_runtime import require_closed_maintenance
    root=Path(config['data_root']);ws=config['workspace']
    with maintenance(config) as owner:
        path=owner.authority_facts.core_database_path
        with open_existing_native_core_connection(path) as opened:
            c=opened.connection;require_closed_maintenance(c);require_current_schema(c)
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='hc_workspace'").fetchone():
                row=c.execute('SELECT contract FROM hc_workspace WHERE workspace=?',(ws,)).fetchone()
                if row!=(cs.CONTRACT,):raise ValueError('Different workspace extension is already installed')
                return dict(status='ALREADY_MIGRATED',workspace=ws)
            ops=c.execute("SELECT idempotency_namespace_id,idempotency_key,operation_kind,canonical_intent_json FROM operations WHERE operation_kind LIKE 'NATIVE_PUBLIC_MUTATION_RECEIPT_%' OR operation_kind LIKE 'NATIVE_COLLECTIVE_PUBLICATION_V1_%'").fetchall()
            keys={(r[0],r[1]) for r in ops};sources={}
            for ns,key,kind,raw in ops:
                if kind=='NATIVE_PUBLIC_MUTATION_RECEIPT_RESERVED':
                    reservation=_decode_reservation(raw)
                    if (ns,_key('COMPLETE',reservation.native_operation_key)) not in keys:
                        raise ValueError('Unfinished native operation: recover it using the existing host before migration')
                if kind=='NATIVE_COLLECTIVE_PUBLICATION_V1_PLAN':
                    plan=_decode_payload(raw);parent=plan['parent']
                    if (ns,'NATIVE_COLLECTIVE_PUBLICATION_V1:APPLIED:'+parent['operation']) not in keys:
                        raise ValueError('Unfinished historical file publication: recover it before migration')
                    if plan['packet'] is not None:
                        check=object.__new__(NativeCollectivePublication);check.store=_Receipts(owner);check.workspace=ws
                        check._source(plan)
                        sources.setdefault(plan['packet']['packet_id'],[]).append((plan['packet'],plan['source']))
            base=root/'workspaces'/ws/'collective';artifacts=[]
            for filename,kind in [('packets.jsonl','PACKET'),('events.jsonl','EVENT'),('convergence_patterns.jsonl','TRACKING')]:
                p=base/filename;raw=p.read_bytes() if p.exists() else None
                artifacts.append(dict(path=p.relative_to(root).as_posix(),exists=raw is not None,sha256=hashlib.sha256(raw).hexdigest() if raw is not None else None,kind=kind,raw=raw))
            backup=Path(backup_directory) if backup_directory else home.parent/('storage01a_preimage_'+uuid.uuid4().hex)
            backup=backup.resolve()
            if backup.is_relative_to(home):raise ValueError("Backup must be outside the native root")
            backup.mkdir(parents=True,exist_ok=False)
            # A coherent database backup and exact configuration/log files; no deletion.
            dst=sqlite3.connect(backup/'core.db')
            try:c.backup(dst)
            finally:dst.close()
            inventory=[]
            # ZIP member names avoid adding another deep Windows path prefix.
            with zipfile.ZipFile(backup/'home_files.zip','x',zipfile.ZIP_DEFLATED) as archive:
                for p in home.rglob('*'):
                    if not p.is_file() or p==Path(path) or p.suffix=='.lock' or p.name.endswith(('-wal','-shm')):continue
                    relative=p.relative_to(home).as_posix();mode='exact_file'
                    if p.name=='selector.sqlite':
                        # Include committed WAL content without copying a live WAL pair.
                        src=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True);dst=sqlite3.connect(backup/'selector.sqlite')
                        try:src.backup(dst)
                        finally:dst.close();src.close()
                        raw=(backup/'selector.sqlite').read_bytes();mode='coherent_sqlite_backup'
                    else:raw=p.read_bytes()
                    archive.writestr(relative,raw)
                    inventory.append(dict(path=relative,sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw),mode=mode))
            with zipfile.ZipFile(backup/'home_files.zip') as archive:
                for item in inventory:
                    if hashlib.sha256(archive.read(item['path'])).hexdigest()!=item['sha256']:raise ValueError('Home preimage verification failed')
            (backup/'RESTORE.json').write_text(json.dumps(dict(home=str(home),core_path=str(path),core_sha256=hashlib.sha256((backup/'core.db').read_bytes()).hexdigest(),files=inventory),indent=2)+'\n')
            mid=uid();now=time.time_ns();manifest=[{k:v for k,v in a.items() if k!='raw'} for a in artifacts]
            store=Store(root,ws,path,read_selector_state(data_root=root));counts={}
            c.execute('BEGIN IMMEDIATE')
            try:
                for sql in cs.DDL.values():c.execute(sql)
                c.execute("INSERT INTO maintenance_events VALUES (?,'SCHEMA_UPGRADE',?,?,?)",(mid,now,now,cs.DETAIL))
                c.execute('INSERT INTO schema_migration_ledger VALUES (?,?,?,?,?,?,?)',(cs.MIGRATION,1,2,1,2,mid,now))
                c.execute('INSERT INTO hc_workspace VALUES (?,?,?,?)',(ws,cs.CONTRACT,mid,exact(manifest)))
                archive_ns=uid();snapshot=uid()
                c.execute('INSERT INTO legacy_source_namespaces VALUES (?,?,?)',(archive_ns,'collective-artifacts:'+ws+':'+str(uuid.UUID(bytes=mid)),now))
                c.execute('INSERT INTO legacy_snapshots VALUES (?,?,?,?)',(snapshot,archive_ns,'collective-storage01a:'+str(uuid.UUID(bytes=mid)),now))
                for artifact in artifacts:
                    raw=artifact['raw'];counts[artifact['kind']]=0
                    if raw is None:continue
                    aid=uid()
                    # Existing immutable legacy artifact owner references exact retained
                    # original bytes. No second full file copy is imported into SQLite.
                    c.execute('INSERT INTO legacy_artifacts VALUES (?,?,?,?,?,?,?,?)',(aid,snapshot,artifact['path'],'COLLECTIVE_JSONL',artifact['path'],'sha256',bytes.fromhex(artifact['sha256']),None))
                    offset=0
                    for i,line in enumerate(raw.splitlines(keepends=True)):
                        disposition='SKIPPED_NON_RECORD';resolved=None
                        try:value=json.loads(line)
                        except (ValueError,UnicodeError):value=None
                        if isinstance(value,dict):
                            kind=artifact['kind'];sid=None
                            if kind=='PACKET':
                                options=sources.get(value.get('packet_id'),[])
                                if len(options)==1:
                                    original,s=options[0]
                                    if any(value.get(k)!=original.get(k) for k in ('agent_id','workspace_id','domain_id','source_eid')) or s['eid']!=value.get('source_eid'):
                                        raise ValueError('Historical packet source owner/EID differs')
                                    args=(uuid.UUID(s['namespace']).bytes,uuid.UUID(s['object']).bytes,uuid.UUID(s['revision']).bytes,s['route_key'])
                                    prior=c.execute('SELECT source_id FROM hc_source WHERE namespace=? AND object_id=? AND revision_id=? AND route_key=?',args).fetchone()
                                    sid=prior[0] if prior else uid()
                                    if not prior:c.execute('INSERT INTO hc_source VALUES (?,?,?,?,?,?)',(sid,*args[:3],s['eid'],args[3]))
                            if kind=='TRACKING' and value.get('type','pattern') not in ('pattern','proposed'):
                                raise ValueError('Unknown tracker type retained; cutover requires review')
                            if kind=='TRACKING':value.setdefault('type','pattern')
                            resolved=store.put(c,kind,value,source=sid)
                            disposition='IMPORTED_QUALIFIED_SOURCE' if sid else 'IMPORTED_SNAPSHOT'
                            counts[kind]+=1
                        c.execute('INSERT INTO hc_legacy_row VALUES (?,?,?,?,?,?)',(aid,i,offset,len(line),disposition,resolved));offset+=len(line)
                _boundary('BEFORE_COMMIT')
                for artifact in artifacts:
                    p=root/artifact['path'];current=p.read_bytes() if p.exists() else None
                    if current!=artifact['raw']:raise ValueError('Historical file changed during closed migration')
                _validate_schema(c);c.execute('COMMIT')
            except BaseException:
                if c.in_transaction:c.execute('ROLLBACK')
                raise
            record=json.loads((backup/'RESTORE.json').read_text())
            record.update(cutover_digest=_logical_digest(c),root=str(root),workspace=ws)
            (backup/'RESTORE.json').write_text(json.dumps(record,indent=2)+'\n')
            _boundary('AFTER_COMMIT')
            return dict(status='MIGRATED',contract=cs.CONTRACT,workspace=ws,core=str(path),backup=str(backup),counts=counts,archive_owner='existing legacy_artifacts, retained original file bytes')


def export(home,destination,*,profile=None,workspace=None,confirm_offline=False):
    if not confirm_offline:raise ValueError('--confirm-offline is required')
    home=external_home(home);config=configuration(home,profile,workspace);out=Path(destination).resolve()
    if out.is_relative_to(home):raise ValueError('Export must be outside the native root')
    from .substrate.collective_sql import discover
    with maintenance(config):
        backend=discover(home,workspace)
        if backend is None:raise ValueError('Collective SQL is not selected')
        out.mkdir(parents=True,exist_ok=False)
        for kind,name in [('PACKET','packets.jsonl'),('EVENT','events.jsonl'),('TRACKING','convergence_patterns.jsonl')]:
            (out/name).write_text(''.join(json.dumps(v,ensure_ascii=False)+'\n' for v in backend.rows(kind)),encoding='utf-8')
    return dict(status='EXPORTED',destination=str(out),active_backend_unchanged=True)

def main(argv=None):
    from .storage_maintenance import command
    return command(globals(),argv)

if __name__=='__main__':raise SystemExit(main())
