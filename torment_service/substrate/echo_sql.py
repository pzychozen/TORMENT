"""Indexed compound echo records. Core owners keep the event and native result.

No numerical state lives here. Every reference binds exact original identities
and content; current revisions are never substituted for historical evidence.
The existing core opener and STORAGE-03 lifetime own database qualification.
"""
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID
import hashlib,json,sqlite3

from .collective_sql import Store as CoreStore, exact
from .echo_schema import CONTRACT
from .canonical_intent import canonical_intent_text
from .errors import SubstrateInvariantViolation,SubstrateIdempotencyConflict

def fail(message): raise SubstrateInvariantViolation('echo SQL: '+message)
def canonical(value): return canonical_intent_text(value)
def digest(value): return hashlib.sha256(canonical(value).encode()).hexdigest()

def discover(root, workspace):
    from .deployment_selector import selector_paths,read_selector_state
    from .deployment_core_maintenance import contained_core_path
    root=Path(root).resolve()
    if not selector_paths(root).marker_path.exists(): return None
    state=read_selector_state(data_root=root)
    if state is None or state.core_relative_path is None: return None
    path=contained_core_path(data_root=root,core_relative_path=state.core_relative_path,require_exists=True)
    c=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:
        present=c.execute("SELECT 1 FROM sqlite_master WHERE name='he_workspace'").fetchone()
        row=c.execute('SELECT contract FROM he_workspace WHERE workspace=?',(workspace,)).fetchone() if present else None
    finally:c.close()
    if row is None:return None
    if row!=(CONTRACT,):fail('unsupported contract')
    return Store(root,workspace,path,state)

def archive_paths(root, workspace):
    base=Path(root)/'workspaces'/workspace
    paths=list((base/'agents').glob('*/native_collective_echo/*/*.json'))
    tracker=base/'collective/reingest_log.jsonl'
    if tracker.exists():paths.append(tracker)
    return paths

def verify_archives(root):
    from .deployment_selector import selector_paths,read_selector_state
    from .deployment_core_maintenance import contained_core_path
    root=Path(root).resolve()
    if not selector_paths(root).marker_path.exists():return
    state=read_selector_state(data_root=root)
    if state is None or state.core_relative_path is None:return
    path=contained_core_path(data_root=root,core_relative_path=state.core_relative_path,require_exists=True)
    c=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='he_workspace'").fetchone():return
        for ws,raw in c.execute('SELECT workspace,archive_manifest FROM he_workspace'):
            manifest=json.loads(raw)
            if {p.relative_to(root).as_posix() for p in archive_paths(root,ws)}!={x['path'] for x in manifest}:
                fail('retained file set changed; close old writers')
            for item in manifest:
                p=root/item['path']
                if p.is_symlink() or not p.resolve().is_relative_to(root) or hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:
                    fail('retained evidence changed')
    finally:c.close()

class Store(CoreStore):
    @contextmanager
    def transaction(self):
        with self.opened() as c:
            if c.in_transaction:fail('publication requires its original transaction boundary')
            c.execute('BEGIN IMMEDIATE')
            try:
                yield c
                c.execute('COMMIT')
            except BaseException:
                if c.in_transaction:c.execute('ROLLBACK')
                raise

    def owner(self,c,binding,receipt_namespace=None):
        ns=UUID(binding['namespace_id']).bytes
        row=c.execute('SELECT receipt_namespace,workspace,agent,dimension FROM he_owner WHERE namespace=?',(ns,)).fetchone()
        core=c.execute('SELECT core_id FROM core_metadata').fetchone()
        if core is None or UUID(bytes=core[0])!=UUID(binding['core_id']) or binding['workspace_id']!=self.workspace:
            fail('core/workspace differs')
        expected=(self.workspace,binding['agent_id'],binding['dimension'])
        if row is None or row[1:]!=expected or (receipt_namespace is not None and row[0]!=receipt_namespace):
            fail('recipient namespace/owner differs')
        return ns,row[0]

    def descriptors(self, agent, *, pending=False):
        with self.opened() as c:
            row=c.execute('SELECT namespace FROM he_owner WHERE workspace=? AND agent=?',(self.workspace,agent)).fetchone()
            if row is None:fail('recipient not admitted to echo storage')
            sql='SELECT delivery_key,native_key,event_id,override_json FROM he_delivery'+(' INDEXED BY he_pending' if pending else '')+' WHERE namespace=?'
            if pending:sql+=' AND complete_json IS NULL'
            return [(a,b,d,json.loads(e)) for a,b,d,e in c.execute(sql+' ORDER BY append_order',(row[0],)).fetchall()]

    def _row(self,c,ns,key):
        return c.execute('SELECT native_key,event_id,override_json,event_row,event_json,accepted_json,accepted_digest,complete_json FROM he_delivery WHERE namespace=? AND delivery_key=?',(ns,key)).fetchone()

    def _plan(self,c,binding,key,row):
        if row[3] is not None:
            event=c.execute('SELECT * FROM hc_event WHERE row_id=? AND workspace=? AND published=1',(row[3],self.workspace)).fetchone()
            if event is None:fail('original event reference unavailable')
            event=self.project(c,'EVENT',event)
        else:event=json.loads(row[4])
        plan=dict(json.loads(row[5]),binding=binding,event=event)
        if plan.get('event_id')!=row[1] or plan.get('override')!=json.loads(row[2]) or event.get('event_id')!=row[1] or digest(plan)!=row[6]:
            fail('accepted event or frozen facts changed')
        return json.loads(canonical(plan))

    def _reference(self,c,ns,receipt_ns,key,native_key,stage,op):
        row=c.execute('SELECT idempotency_namespace_id,idempotency_key,operation_kind,canonical_intent_json FROM operations WHERE operation_id=?',(op,)).fetchone()
        if row is None or row[0]!=receipt_ns:fail('reference belongs to another recipient')
        if stage=='ingested':
            from .native_public_mutation_receipts import _key,_decode_payload,_decode_reservation,_decode_complete
            if row[1:] and (row[1]!=_key('COMPLETE',native_key) or row[2]!='NATIVE_PUBLIC_MUTATION_RECEIPT_COMPLETE'):
                fail('reference is not the original native COMPLETE')
            reservation=c.execute('SELECT canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',(receipt_ns,_key('RESERVED',native_key))).fetchone()
            if reservation is None:fail('reference lacks reservation')
            r=_decode_reservation(reservation[0]);value=_decode_complete(row[3],r)
        elif stage=='successor':
            if row[1]!=key+':complete' or row[2]!='NATIVE_COLLECTIVE_ECHO_COMPLETE':fail('successor operation differs')
            value=json.loads(row[3])
            if value.get('source_namespace_id')!=str(UUID(bytes=ns)):fail('successor source owner differs')
            value=value['request']
        else:fail('unsupported reference stage')
        return json.loads(canonical(value))

    def read(self,binding,key,stage,*,receipt_namespace=None):
        return self.read_many(binding,key,(stage,),receipt_namespace=receipt_namespace)[stage]

    def read_many(self,binding,key,stages,*,receipt_namespace=None):
        with self.opened() as c:
            ns,receipt_ns=self.owner(c,binding,receipt_namespace);row=self._row(c,ns,key)
            return {stage:self._read_stage(c,binding,ns,receipt_ns,key,row,stage) for stage in stages}

    def read_pending(self,binding,key,*,receipt_namespace=None):
        # Preserve the original completed-first branch. A completed duplicate
        # does not need to reconstruct an accepted event or inspect its override.
        with self.opened() as c:
            ns,receipt_ns=self.owner(c,binding,receipt_namespace);row=self._row(c,ns,key)
            complete=self._read_stage(c,binding,ns,receipt_ns,key,row,'complete')
            accepted=None if complete is not None else self._read_stage(c,binding,ns,receipt_ns,key,row,'accepted')
            return complete,accepted

    def _read_stage(self,c,binding,ns,receipt_ns,key,row,stage):
        if row is None:return None
        if stage=='accepted':return self._plan(c,binding,key,row)
        if stage=='complete':
            return None if row[7] is None else dict(binding=binding,event_id=row[1],**json.loads(row[7]))
        found=c.execute('SELECT payload_json,operation_id,payload_digest FROM he_stage WHERE namespace=? AND delivery_key=? AND stage=?',(ns,key,stage)).fetchone()
        if found is None:return None
        value=json.loads(found[0]) if found[0] is not None else self._reference(c,ns,receipt_ns,key,row[0],stage,found[1])
        if digest(value)!=found[2]:fail('frozen stage differs from original evidence')
        return value

    def save(self,binding,key,native_key,stage,value,*,receipt_namespace=None):
        # Retain the original file owner's canonical serialization semantics.
        value=json.loads(canonical(value))
        with self.transaction() as c:self.put(c,binding,key,native_key,stage,value,receipt_namespace=receipt_namespace)

    def put(self,c,binding,key,native_key,stage,value,*,receipt_namespace=None):
        ns,receipt_ns=self.owner(c,binding,receipt_namespace);row=self._row(c,ns,key)
        if stage=='accepted':
            if row:
                if self._plan(c,binding,key,row)!=value:raise SubstrateIdempotencyConflict('echo acceptance changed')
                return
            if value.get('binding')!=binding:fail('acceptance binding differs')
            event=value['event'];event_row=None
            candidate=c.execute('SELECT * FROM hc_event WHERE workspace=? AND event_id=? AND published=1 ORDER BY append_order LIMIT 1',(self.workspace,value['event_id'])).fetchone()
            if candidate is not None and canonical(self.project(c,'EVENT',candidate))==canonical(event):event_row=candidate[0]
            # Historical accepted snapshots may differ from today's event owner;
            # preserve them inline rather than inventing a reference.
            payload={k:v for k,v in value.items() if k not in ('binding','event')}
            order=c.execute('SELECT COALESCE(MAX(append_order),0)+1 FROM he_delivery WHERE namespace=?',(ns,)).fetchone()[0]
            c.execute('INSERT INTO he_delivery VALUES (?,?,?,?,?,?,?,?,?,?,?)',(ns,key,native_key,value['event_id'],exact(value['override']),event_row,None if event_row else canonical(event),canonical(payload),digest(value),None,order))
            return
        if row is None or row[0]!=native_key:fail('stage lacks its exact accepted operation')
        if stage=='complete':
            if value.get('binding')!=binding or value.get('event_id')!=row[1]:fail('completion binding differs')
            payload={k:v for k,v in value.items() if k not in ('binding','event_id')}
            if row[7] is not None and json.loads(row[7])!=payload:raise SubstrateIdempotencyConflict('echo completion changed')
            c.execute('UPDATE he_delivery SET complete_json=? WHERE namespace=? AND delivery_key=?',(canonical(payload),ns,key));return
        prior=c.execute('SELECT payload_digest FROM he_stage WHERE namespace=? AND delivery_key=? AND stage=?',(ns,key,stage)).fetchone()
        if prior:
            if prior[0]!=digest(value):raise SubstrateIdempotencyConflict('echo stage changed: '+stage)
            if self._read_stage(c,binding,ns,receipt_ns,key,row,stage)!=value:fail('existing stage reference differs')
            return
        payload=canonical(value);reference=None
        if stage=='ingested':
            from .native_public_mutation_receipts import _key
            op=c.execute('SELECT operation_id FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',(receipt_ns,_key('COMPLETE',native_key))).fetchone()
            if op is None or self._reference(c,ns,receipt_ns,key,native_key,stage,op[0])!=value:fail('ingested result differs from its native owner')
            reference=op[0];payload=None
        c.execute('INSERT INTO he_stage VALUES (?,?,?,?,?,?)',(ns,key,stage,payload,reference,digest(value)))
        if stage=='patched':
            # The original pre-commit frozen successor is now authoritatively
            # retained by the exact committed semantic operation. Qualify then
            # remove only that duplicate; never recompute its live-state inputs.
            op=UUID(value['operation_id']).bytes
            original=self._reference(c,ns,receipt_ns,key,native_key,'successor',op)
            frozen=c.execute("SELECT payload_digest FROM he_stage WHERE namespace=? AND delivery_key=? AND stage='successor'",(ns,key)).fetchone()
            if frozen is None or digest(original)!=frozen[0]:fail('committed successor differs from frozen request')
            c.execute("UPDATE he_stage SET payload_json=NULL,operation_id=? WHERE namespace=? AND delivery_key=? AND stage='successor'",(op,ns,key))

    def duplicate(self,agent,event):
        with self.opened() as c:return c.execute('SELECT 1 FROM he_tracking WHERE workspace=? AND agent=? AND event_id=? LIMIT 1',(self.workspace,agent,event)).fetchone() is not None

    def validate_tracker(self,agent,event):
        with self.opened() as c:
            if c.execute('SELECT COUNT(*) FROM he_tracking WHERE workspace=? AND agent=? AND event_id=?',(self.workspace,agent,event)).fetchone()[0]>1:fail('conflicting duplicate tracker records')

    def recent(self,agent,cutoff):
        with self.opened() as c:return c.execute('SELECT COUNT(*) FROM he_tracking WHERE workspace=? AND agent=? AND ts>=?',(self.workspace,agent,cutoff)).fetchone()[0]

    def track(self,agent,event,ts):
        # Same explicit native workspace delivery lock surrounds this operation.
        # Retain independent calls and original timestamps; no content dedup.
        with self.transaction() as c:c.execute('INSERT INTO he_tracking(workspace,agent,event_id,ts,extras_json) VALUES (?,?,?,?,?)',(self.workspace,agent,event,ts,'{}'))
