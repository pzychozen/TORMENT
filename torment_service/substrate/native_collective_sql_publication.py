"""STORAGE-01A publication through the original private operation owner."""
from contextlib import contextmanager, ExitStack
from copy import deepcopy
from uuid import UUID
from pathlib import Path
import json,base64
from .collective_sql import exact,uid
from .collective_schema import CONTRACT
from .collective_qualification import qualified
from .native_collective_publication import NativeCollectivePublication,_Receipts,require,_stage
from .native_public_mutation_receipts import _encode_payload,_decode_payload,_decode_reservation,_decode_prepared_payload,_key,_digest,_SCHEMA
from .objects import execute_semantic
from ..collective_publication import collective_publication_scope,publish_row
from ..proposals import ProposalRegistry

class ScopedReceipts(_Receipts):
    def __init__(self,owner,c,runtime):
        super().__init__(owner);self.c=c;self.runtime=runtime
    def _receipt_scope(self,workspace_id,agent_id):
        scope=self.runtime.lookup_private(agent_id).fabric_routing_scope
        require(scope.runtime_scope.workspace_id==workspace_id,'SQL receipt workspace differs')
        return scope
    @contextmanager
    def _open(self,workspace_id,agent_id,**kwargs):
        scope=self._receipt_scope(workspace_id,agent_id)
        yield self.c,scope.idempotency_namespace_id

class SqlCollectivePublication(NativeCollectivePublication):
    def __init__(self,owner,prepared,route_key,route_result,backend):
        self.owner,self.prepared,self.route_key,self.route_result=owner,prepared,route_key,route_result
        self.workspace,self.agent,self.operation=prepared.workspace_id,prepared.agent_id,prepared.native_operation_key
        self.backend=backend;self.root=backend.root;self.parents={}

    def _parent(self,agent,operation):
        key=(agent,operation)
        if key in self.parents:return deepcopy(self.parents[key])
        ns=self.store._receipt_scope(self.workspace,agent).idempotency_namespace_id.bytes
        def read(stage):
            row=self.c.execute('SELECT canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',(ns,_key(stage,operation))).fetchone()
            require(row is not None,'SQL collective parent missing');return row[0]
        reservation=_decode_reservation(read('RESERVED'));prepared=_decode_prepared_payload(read('PREPARED'),reservation)
        require(reservation.agent_id==agent and reservation.workspace_id==self.workspace and reservation.native_operation_key==operation,
            'SQL collective parent owner differs')
        parent=dict(core_id=self.store.core_id,workspace_id=self.workspace,agent_id=agent,namespace=str(UUID(bytes=ns)),operation=operation,
            reservation_digest=reservation.digest,prepared_digest=prepared['prepared_digest'],contract=reservation.payload.get('collective_publication_recovery_contract'))
        require(parent['contract']==CONTRACT,'historical file operation cannot become SQL')
        self.parents[key]=deepcopy(parent);return parent

    def _transaction(self,plan,purpose,mutate):
        parent=plan['parent'];namespace=UUID(parent['namespace'])
        self.owner._revalidate_authority()
        reference=dict(schema=_SCHEMA,publication_id=plan['publication_id'],plan_digest=plan['plan_digest'],purpose=purpose)
        if purpose=='PROPOSAL_ACK':reference['outcome_digest']=_digest(plan['proposal_outcome'])
        intent=_encode_payload(reference)
        def effect(tx):
            self._source(plan)  # Mutable current revision/ownership remains checked at the effect.
            return mutate(tx)
        return execute_semantic(self.c,namespace,'HC_SQL:'+purpose+':'+parent['operation'],'NATIVE_COLLECTIVE_SQL_'+purpose,intent,lambda _op:True,effect)

    def _source_id(self,plan):
        s=plan['source'];args=(UUID(s['namespace']).bytes,UUID(s['object']).bytes,UUID(s['revision']).bytes,s['route_key'])
        r=self.c.execute('SELECT source_id,eid FROM hc_source WHERE namespace=? AND object_id=? AND revision_id=? AND route_key=?',args).fetchone()
        if r is not None:
            require(r[1]==s['eid'],'source EID differs');return r[0]
        sid=uid();self.c.execute('INSERT INTO hc_source VALUES (?,?,?,?,?,?)',(sid,*args[:3],s['eid'],args[3]));return sid

    def _write(self,plan):
        # Called by the unchanged decision planner. Preserve its original live token.
        require(plan['stage']=='PLAN','SQL planner may only freeze a PLAN')
        plan=deepcopy(plan);live_token=_digest(plan);pid=uid()
        require(plan['parent']==self._parent(self.agent,self.operation),'SQL plan parent differs')
        self._source(plan)
        self._validate_payload(plan)
        for key,value in [('PACKET',plan['packet']),('EVENT',plan['event']),('PROPOSAL',plan['proposal'])]+[(r['type'].upper(),r) for r in plan['tracking']]:
            if value is not None:
                require(json.loads(base64.b64decode(plan['rows_utf8'][key],validate=True))==value,'collective frozen row differs')
        proposal=base64.b64decode(plan['rows_utf8']['PROPOSAL']) if plan['proposal'] is not None else None
        meta={k:v for k,v in plan.items() if k not in ('packet','event','tracking','proposal','source','parent','rows_utf8')}
        meta['binding']=dict(meta['binding']);meta['binding'].pop('source',None)
        meta['live_token']=live_token
        meta['contract']=CONTRACT
        payload=dict(metadata=meta,parent=plan['parent'],source=plan['source'],packet=plan['packet'],event=plan['event'],tracking=plan['tracking'],proposal=plan['proposal'])
        pdigest=_digest(payload)
        prepared=dict(plan,publication_id=str(UUID(bytes=pid)),plan_digest=pdigest)
        def mutate(tx):
            nonlocal proposal
            if proposal is not None and self.proposal_backend is not None:
                from .proposal_sql import reference
                payload_id = self.proposal_backend.freeze(self.c, plan['proposal'])
                proposal = exact(reference(payload_id)).encode('utf-8')
            sid=self._source_id(plan)
            order=self.c.execute('SELECT COALESCE(MAX(publication_order),0)+1 FROM hc_publication WHERE workspace=?',(self.workspace,)).fetchone()[0]
            self.c.execute('INSERT INTO hc_publication VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                (pid,self.workspace,UUID(plan['parent']['namespace']).bytes,self.operation,exact(plan['parent']),sid,pdigest,exact(meta),'PLANNED',order,proposal,None))
            for kind,key in (('PACKET','packet'),('EVENT','event')):
                if plan[key] is not None:self.backend.put(self.c,kind,plan[key],publication=pid,source=sid,published=0)
            for record in plan['tracking']:self.backend.put(self.c,'TRACKING',record,publication=pid,published=0)
            return True
        self._transaction(prepared,'PLAN',mutate)
        _stage('SQL_PLAN',prepared)
        return self._load(pid)

    def _read(self,stage,agent,operation):
        require(stage=='PLAN','unsupported SQL planning lookup')
        ns=self.store._receipt_scope(self.workspace,agent).idempotency_namespace_id.bytes
        r=self.c.execute('SELECT publication_id FROM hc_publication WHERE namespace=? AND operation_key=?',(ns,operation)).fetchone()
        return self._load(r[0]) if r else None

    def _load(self,pid):
        row=self.c.execute('SELECT parent_json,source_id,plan_digest,plan_metadata,lifecycle,proposal_bytes,proposal_outcome FROM hc_publication WHERE publication_id=? AND workspace=?',(pid,self.workspace)).fetchone()
        require(row is not None,'publication missing')
        parent=json.loads(row[0]);require(parent==self._parent(parent['agent_id'],parent['operation']),'SQL parent changed')
        source=self.c.execute('SELECT namespace,object_id,revision_id,eid,route_key FROM hc_source WHERE source_id=?',(row[1],)).fetchone()
        require(source is not None,'publication source missing')
        source=dict(namespace=str(UUID(bytes=source[0])),object=str(UUID(bytes=source[1])),revision=str(UUID(bytes=source[2])),eid=source[3],route_key=source[4])
        meta=json.loads(row[3]);values={}
        for kind,table,key in (('PACKET','hc_packet','packet'),('EVENT','hc_event','event')):
            r=self.c.execute('SELECT * FROM '+table+' WHERE publication_id=?',(pid,)).fetchone()
            values[key]=None if r is None else self.backend.project(self.c,kind,r)
        tracking=[self.backend.project(self.c,'TRACKING',r) for r in self.c.execute('SELECT * FROM hc_tracking WHERE publication_id=? ORDER BY append_order',(pid,))]
        if row[5] is None:
            proposal = None
        else:
            from .proposal_sql import resolve
            proposal = resolve(self.proposal_backend, self.c, row[5])
        payload=dict(metadata=meta,parent=parent,source=source,tracking=tracking,proposal=proposal,**values)
        require(_digest(payload)==row[2],'normalized publication integrity differs')
        marker=self.c.execute('SELECT canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',(UUID(parent['namespace']).bytes,'HC_SQL:PLAN:'+parent['operation'])).fetchone()
        require(marker is not None and _decode_payload(marker[0])==dict(schema=_SCHEMA,publication_id=str(UUID(bytes=pid)),plan_digest=row[2],purpose='PLAN'),'publication ledger reference differs')
        for purpose,present in (('EFFECTS',row[4]!='PLANNED'),('COMPLETE',row[4]=='COMPLETE'),('PROPOSAL_ACK',row[6] is not None)):
            receipt=self.c.execute('SELECT canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',(UUID(parent['namespace']).bytes,'HC_SQL:'+purpose+':'+parent['operation'])).fetchone()
            require(bool(receipt)==present,'publication lifecycle/receipt differs')
            if receipt:
                expected=dict(schema=_SCHEMA,publication_id=str(UUID(bytes=pid)),plan_digest=row[2],purpose=purpose)
                if purpose=='PROPOSAL_ACK':expected['outcome_digest']=_digest(json.loads(row[6]))
                require(_decode_payload(receipt[0])==expected,'publication outcome reference differs')
        for table,visible in (('hc_packet',row[4]!='PLANNED'),('hc_event',row[4]!='PLANNED')):
            require(not self.c.execute('SELECT 1 FROM '+table+' WHERE publication_id=? AND published!=?',(pid,int(visible))).fetchone(),'publication visibility differs')
        require(not self.c.execute("SELECT 1 FROM hc_tracking WHERE publication_id=? AND published!=CASE WHEN kind='pattern' THEN ? ELSE ? END",(pid,int(row[4]!='PLANNED'),int(row[4]=='COMPLETE'))).fetchone(),'tracker visibility differs')
        plan=dict(meta,parent=parent,source=source,tracking=tracking,proposal=proposal,**values)
        plan['binding']=dict(plan['binding'],source=source)
        from ..proposals import ShareProposal
        proposal_bytes = None if proposal is None else ProposalRegistry.proposal_bytes(ShareProposal(**proposal))
        plan.update(publication_id=str(UUID(bytes=pid)),plan_digest=row[2],lifecycle=row[4],proposal_bytes=proposal_bytes,proposal_outcome=None if row[6] is None else json.loads(row[6]))
        return plan

    def _validate_payload(self,plan):
        packet,event=plan['packet'],plan['event']
        if packet is not None:
            require(packet['workspace_id']==self.workspace and packet['agent_id']==plan['parent']['agent_id']
                and packet['source_eid']==plan['source']['eid'] and packet['domain_id']==plan['binding']['domain'],
                'collective packet owner differs')
        if event is not None:
            require(packet is not None and event['workspace_id']==self.workspace and event['domain_id']==packet['domain_id']
                and event['source_packets'][-1]==packet['packet_id'] and packet['agent_id'] in event['participating_agents'],
                'collective event owner differs')
        for record in plan['tracking']:
            require(event is not None and record['event_id']==event['event_id'], 'collective tracker event differs')
            if record['type']=='proposed':require(record['domain_id']==event['domain_id'],'collective proposed domain differs')
        if plan['proposal'] is not None:
            value=plan['proposal']
            require(event is not None and value['workspace_id']==self.workspace and value['domain_id']==event['domain_id']
                and value['agent_id']==event['participating_agents'][0],'collective proposal owner differs')

    def _registry(self,plan,deps):
        registry=deps.workspace.proposals.get(plan['proposal']['domain_id'])
        require(isinstance(registry,ProposalRegistry) and Path(registry.data_dir).resolve()==self.root,
            'external proposal registry differs')
        return registry

    def _finish_sql(self,plan,deps,field):
        if plan['lifecycle']=='COMPLETE':return
        self._validate_payload(plan)
        self._source(plan)
        pid=UUID(plan['publication_id']).bytes;token=plan['live_token']
        if plan['lifecycle']=='PLANNED':
            def publish(tx):
                for table in ('hc_packet','hc_event'):
                    self.c.execute('UPDATE '+table+' SET published=1 WHERE publication_id=?',(pid,))
                self.c.execute("UPDATE hc_tracking SET published=1 WHERE publication_id=? AND kind='pattern'",(pid,))
                self.c.execute("UPDATE hc_publication SET lifecycle='SQL_PUBLISHED' WHERE publication_id=?",(pid,))
                _stage('SQL_TRANSACTION',plan)
                return True
            self._transaction(plan,'EFFECTS',publish);_stage('SQL_PUBLISHED',plan)
        if plan['packet'] is not None:
            if token in field._native_publications:field.apply_native_live(token,packet=True,cooldown=plan['event'] is not None)
            else:
                field._warm_cache();retained={p.packet_id for p in field._recent_packets}
                field._recent_embeddings={k:v for k,v in field._recent_embeddings.items() if k in retained}
        _stage('SQL_LIVE',plan)
        bridge=deps.owner._get_proposal_bridge(self.workspace)
        # Successful SQL patterns need no unpublished live tracker overlay.
        for record in plan['tracking']:
            if record['type']=='pattern':bridge.tracker.finish_native_record(token,record,True)
        if plan['proposal'] is not None and plan['proposal_outcome'] is None:
            value=plan['proposal'];registry=self._registry(plan,deps)
            self.owner._revalidate_authority();self._source(plan)
            _stage('BEFORE_SQL_PROPOSAL',plan)
            from ..proposals import ShareProposal
            outcome=registry.publish_collective(ShareProposal(**value), expected_bytes=plan['proposal_bytes'])
            _stage('AFTER_SQL_PROPOSAL',plan)
            plan['proposal_outcome']=outcome
            self._transaction(plan,'PROPOSAL_ACK',lambda tx:self.c.execute('UPDATE hc_publication SET proposal_outcome=? WHERE publication_id=?',(exact(outcome),pid)) or True)
            _stage('SQL_PROPOSAL_ACK',plan)
        elif plan['proposal'] is not None and plan['proposal_outcome']['status']=='PUBLISHED':
            from ..proposals import ShareProposal
            registry=self._registry(plan,deps)
            registry.publish_collective(ShareProposal(**plan['proposal']), expected_bytes=plan['proposal_bytes'], verify_only=True)
        def complete(tx):
            self.c.execute("UPDATE hc_tracking SET published=1 WHERE publication_id=? AND kind='proposed'",(pid,))
            self.c.execute("UPDATE hc_publication SET lifecycle='COMPLETE' WHERE publication_id=?",(pid,));return True
        self._transaction(plan,'COMPLETE',complete)
        bridge.tracker.refresh();field._native_publications.pop(token,None)
        _stage('SQL_COMPLETE',plan)
        if deps.owner._hivemind_telemetry_enable:
            from ..collective_models import ConvergenceEvent
            try:
                deps.owner._emit_hivemind_packet_telemetry(
                    workspace_id=self.workspace,agent_id=plan['parent']['agent_id'],domain_id=plan['binding']['domain'],
                    source_eid=plan['source']['eid'],packet_emitted=plan['packet'] is not None,
                    gate_outcome='emitted' if plan['packet'] is not None else 'skipped',
                    skip_reason=None if plan['packet'] is not None else plan['reason'],
                    coherence=plan['telemetry']['coherence'],provenance_class=plan['telemetry']['provenance_class'],
                    convergence_event=ConvergenceEvent.from_dict(plan['event']) if plan['event'] is not None else None)
            except Exception:deps.owner._log.exception('Collective publication telemetry unavailable')

    def run(self,context,deps,consumers):
        field=deps.owner._get_collective_field(self.workspace)
        with collective_publication_scope(field._base),qualified(self.owner,self.backend) as (c,runtime), ExitStack() as stack:
            from .proposal_sql import discover
            self.proposal_backend = discover(self.root, self.workspace)
            if self.proposal_backend is not None:
                stack.enter_context(self.proposal_backend.operation(c))
            self.c=c;self.store=ScopedReceipts(self.owner,c,runtime)
            self.parent=self._parent(self.agent,self.operation)
            from ..ingest_orchestration import serialize_prepared_fabric_ingest
            require(self.parent['prepared_digest']==_digest(serialize_prepared_fabric_ingest(self.prepared)),'SQL PREPARED differs')
            binding,source=self._binding(context)
            for pid, in self.backend.pending(c):self._finish_sql(self._load(pid),deps,field)
            existing=c.execute('SELECT publication_id FROM hc_publication WHERE namespace=? AND operation_key=?',(UUID(self.parent['namespace']).bytes,self.operation)).fetchone()
            plan=self._load(existing[0]) if existing else self._plan(context,deps,consumers,binding,source,field)
            require(plan['binding']==binding and plan['source']==source,'SQL replay source differs')
            self._finish_sql(plan,deps,field)
