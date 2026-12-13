"""Indexed collective records in the selected native core. No new dynamics."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import json,hashlib,uuid
from .collective_schema import CONTRACT
from .errors import SubstrateInvariantViolation

_active=ContextVar('collective_sql_operation',default=None)
def exact(value):return json.dumps(value,ensure_ascii=True,allow_nan=False,separators=(',',':'))
def digest(value):return hashlib.sha256(exact(value).encode()).hexdigest()
def uid():return uuid.uuid4().bytes
def fail(message):raise SubstrateInvariantViolation('collective SQL: '+message)

def verify_archives(root):
    """Startup-only integrity check, not a long-lived qualification capability.

    The retained files are archival evidence, never the operational backend.
    Old binaries bypassing the supported home lock cannot be fenced by SQLite.
    """
    from .deployment_selector import selector_paths,read_selector_state
    from .deployment_core_maintenance import contained_core_path
    import sqlite3
    root=Path(root).resolve()
    if not selector_paths(root).marker_path.exists():return
    state=read_selector_state(data_root=root)
    if state is None or state.core_relative_path is None:return
    path=contained_core_path(data_root=root,core_relative_path=state.core_relative_path,require_exists=True)
    c=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='hc_workspace'").fetchone():return
        manifests=c.execute('SELECT archive_manifest FROM hc_workspace').fetchall()
        for raw, in manifests:
            for item in json.loads(raw):
                p=root/item['path']
                if p.is_symlink() or not p.resolve().is_relative_to(root):fail('archive path escapes owner')
                if p.exists()!=item['exists']:fail('retained archive presence changed; restore original evidence')
                if item['exists'] and hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:
                    fail('retained archive changed; old direct writers must remain closed')
    finally:c.close()

def discover(root,workspace):
    """Fresh selector inspection. No authority or schema cache across operations."""
    from .deployment_selector import selector_paths,read_selector_state
    from .deployment_core_maintenance import contained_core_path
    import sqlite3
    root=Path(root).resolve()
    active=_active.get()
    if active is not None and (active.root,active.workspace)==(root,workspace):return active
    if not selector_paths(root).marker_path.exists():return None
    state=read_selector_state(data_root=root)
    if state is None or state.core_relative_path is None:return None
    path=contained_core_path(data_root=root,core_relative_path=state.core_relative_path,require_exists=True)
    c=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    try:
        exists=c.execute("SELECT 1 FROM sqlite_master WHERE name='hc_workspace'").fetchone()
        row=c.execute('SELECT contract FROM hc_workspace WHERE workspace=?',(workspace,)).fetchone() if exists else None
    finally:c.close()
    if row is None:return None
    if row[0]!=CONTRACT:fail('unsupported backend')
    return Store(root,workspace,path,state)

class Store:
    def __init__(self,root,workspace,path,selector):
        self.root,self.workspace,self.path,self.selector=Path(root),workspace,Path(path),selector
        self.connection=None

    @contextmanager
    def opened(self):
        if self.connection is not None:
            yield self.connection;return
        from .deployment_selector import read_selector_state
        from .connection import open_existing_native_core_connection
        from .live_session import current_session
        from .admitted_runtime import owner_operation
        from contextlib import nullcontext
        if read_selector_state(data_root=self.root)!=self.selector:fail('selector changed')
        resource=getattr(current_session(),'_admitted_runtime',None)
        if resource is not None and (self.root!=resource.authority.data_root or self.path!=resource.session.path):
            fail('collective store belongs to another admitted host')
        # Direct status/event consumers have their own bounded operation. Nested
        # publication consumers already own their original semantic phase.
        boundary=(owner_operation(resource.owner,self.workspace,kind='receipt')
                  if resource is not None and resource._phase is None else nullcontext())
        with boundary:
            with open_existing_native_core_connection(self.path) as opened:
                yield opened.connection

    @contextmanager
    def operation(self,connection):
        if self.connection is not None:fail('operation already active')
        self.connection=connection;token=_active.set(self)
        try:yield self
        finally:_active.reset(token);self.connection=None

    def next_order(self,c,table):
        return c.execute('SELECT COALESCE(MAX(append_order),0)+1 FROM '+table+' WHERE workspace=?',(self.workspace,)).fetchone()[0]

    def put(self,c,kind,value,*,publication=None,source=None,published=1):
        value=dict(value);row=uid()
        if kind=='PACKET':
            fields=[value.pop(k) for k in ('packet_id','domain_id','agent_id','source_eid','ts')]
            if value.pop('workspace_id')!=self.workspace:fail('packet workspace differs')
            motifs=value.pop('motifs',[])
            c.execute('INSERT INTO hc_packet VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (row,self.workspace,publication,*fields[:4],source,fields[4],self.next_order(c,'hc_packet'),exact(value),published))
            c.executemany('INSERT INTO hc_packet_motif VALUES (?,?,?)',[(row,i,exact(v)) for i,v in enumerate(motifs)])
        elif kind=='EVENT':
            fields=[value.pop(k) for k in ('event_id','domain_id','ts_start','ts_end')]
            if value.pop('workspace_id')!=self.workspace:fail('event workspace differs')
            packets=value.pop('source_packets',[]);eids=value.pop('source_eids',[])
            if len(packets)!=len(eids):fail('event source arrays differ')
            labels={k:value.pop(k,[]) for k in ('participating_agents','dominant_motifs')}
            c.execute('INSERT INTO hc_event VALUES (?,?,?,?,?,?,?,?,?,?)',(row,self.workspace,publication,*fields,self.next_order(c,'hc_event'),exact(value),published))
            for i,(packet,eid) in enumerate(zip(packets,eids)):
                refs=c.execute('SELECT row_id,source_eid FROM hc_packet WHERE workspace=? AND packet_id=? ORDER BY append_order',(self.workspace,packet)).fetchall()
                # No invented source binding if an old identifier is ambiguous.
                ref=refs[0][0] if len(refs)==1 and refs[0][1]==eid else None
                c.execute('INSERT INTO hc_event_source VALUES (?,?,?,?,?)',(row,i,ref,exact(packet),exact(eid)))
            for k,vs in labels.items():c.executemany('INSERT INTO hc_event_label VALUES (?,?,?,?)',[(row,k,i,exact(v)) for i,v in enumerate(vs)])
        else:
            t=value.pop('type');event=value.pop('event_id');ts=value.pop('ts')
            if t not in ('pattern','proposed'):fail('unsupported tracker row')
            pattern=value.pop('pattern_key',None);domain=value.pop('domain_id',None)
            c.execute('INSERT INTO hc_tracking VALUES (?,?,?,?,?,?,?,?,?,?,?)',(row,self.workspace,publication,t,event,pattern,domain,ts,self.next_order(c,'hc_tracking'),exact(value),published))
        return row

    def project(self,c,kind,row):
        if kind=='PACKET':
            rid,ws,pub,pid,domain,agent,eid,source,ts,order,payload,visible=row
            return dict(json.loads(payload),packet_id=pid,workspace_id=ws,domain_id=domain,agent_id=agent,source_eid=eid,ts=ts,
                motifs=[json.loads(r[0]) for r in c.execute('SELECT label_json FROM hc_packet_motif WHERE packet_row=? ORDER BY ordinal',(rid,))])
        if kind=='EVENT':
            rid,ws,pub,eid,domain,start,end,order,payload,visible=row
            sources=c.execute('SELECT packet_id_json,eid_json FROM hc_event_source WHERE event_row=? ORDER BY ordinal',(rid,)).fetchall()
            return dict(json.loads(payload),event_id=eid,workspace_id=ws,domain_id=domain,ts_start=start,ts_end=end,
                source_packets=[json.loads(r[0]) for r in sources],source_eids=[json.loads(r[1]) for r in sources],
                **{k:[json.loads(r[0]) for r in c.execute('SELECT label_json FROM hc_event_label WHERE event_row=? AND kind=? ORDER BY ordinal',(rid,k))] for k in ('participating_agents','dominant_motifs')})
        rid,ws,pub,kind,eid,pattern,domain,ts,order,payload,visible=row
        value=dict(json.loads(payload),type=kind,event_id=eid,ts=ts)
        if pattern is not None:value['pattern_key']=pattern
        if domain is not None:value['domain_id']=domain
        return value

    def rows(self,kind,*,limit=None,domain=None,identity=None):
        table={'PACKET':'hc_packet','EVENT':'hc_event','TRACKING':'hc_tracking'}[kind]
        sql='SELECT * FROM '+table+' WHERE workspace=? AND published=1';args=[self.workspace]
        if domain is not None:sql+=' AND domain_id=?';args.append(domain)
        if identity is not None:sql+=' AND '+('packet_id' if kind=='PACKET' else 'event_id')+'=?';args.append(identity)
        sql+=' ORDER BY append_order'+(' DESC LIMIT ?' if limit is not None else '')
        if limit is not None:args.append(limit)
        with self.opened() as c:result=[self.project(c,kind,r) for r in c.execute(sql,args)]
        return list(reversed(result)) if limit is not None else result

    def append(self,kind,row):
        with self.opened() as c:
            c.execute('BEGIN IMMEDIATE')
            try:self.put(c,kind,row);c.execute('COMMIT')
            except BaseException:
                if c.in_transaction:c.execute('ROLLBACK')
                raise

    def packet_line_count(self):
        # Preserve the old status metric, which counted even malformed lines.
        # Archived skipped lines are evidence records, not active packets.
        with self.opened() as c:
            count=c.execute('SELECT COUNT(*) FROM hc_packet WHERE workspace=? AND published=1',(self.workspace,)).fetchone()[0]
            skipped=c.execute("SELECT COUNT(*) FROM hc_legacy_row r JOIN legacy_artifacts a ON a.legacy_artifact_id=r.artifact_id WHERE a.artifact_identity=? AND r.disposition='SKIPPED_NON_RECORD'",('workspaces/'+self.workspace+'/collective/packets.jsonl',)).fetchone()[0]
            return count+skipped

    def pending(self,c):
        return c.execute("SELECT publication_id FROM hc_publication INDEXED BY hc_pending WHERE workspace=? AND lifecycle!='COMPLETE' ORDER BY publication_order",(self.workspace,)).fetchall()
