"""Original-kernel operation continuation. No recurrence or memory policy lives here.

Opt-in, exclusive native home; immutable PREPARED carriers use the existing
receipt transaction and exact-text codec. Historical missing states are refused.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, fields
from functools import wraps
from inspect import signature
from hashlib import sha256
from pathlib import Path
import json
import os
import threading
import numpy as np

from . import checkpoint as cp
from .phase_timer import PhaseTimer
from .substrate import native_public_mutation_receipts as receipts
from .substrate.native_public_ingest_executor import NativePublicIngestRequest, _fingerprint, _fingerprint_version
from .public_mutation_identity import derive_native_operation_key, normalize_public_mutation_key

SCHEMA = 'torment.original-kernel-continuation/1'

def require(ok, message):
    if not ok:
        raise receipts.PublicMutationRecoveryRequired(message)

def enabled(root):
    marker=Path(root)/'original_numerical_continuation.json'
    requested=os.environ.get('TORMENT_NUMERICAL_CONTINUATION')
    selected=requested is not None and requested.lower() in ('1','true','yes','on')
    if marker.exists():
        require(not marker.is_symlink(),'numerical host contract is a link')
        require(requested is None or selected,'enrolled numerical home cannot reopen with continuation disabled')
        return True
    return selected

def plain(value):
    if isinstance(value, np.ndarray):return plain(value.tolist())
    if isinstance(value, complex):return [value.real,value.imag]
    if isinstance(value, np.generic):return plain(value.item())
    if isinstance(value, dict):return {k:plain(v) for k,v in value.items()}
    if isinstance(value, (tuple,list)):return [plain(v) for v in value]
    return value

def snapshot(fabric, workspace, agent):
    key=fabric._agent_key(workspace,agent)
    timer=fabric._phase_timers.get(key)
    return dict(model=cp.serialize_model_state(fabric.agent_states[key]),
        context=cp.serialize_kernel_runtime_context(fabric._kernel_contexts[key]),
        timer=None if timer is None else timer.state_dict())

def decode(body):
    """Exact original fields; never recompute them with default parameters."""
    from .kernel.model_core import ModelState
    m=body['model']
    require(set(body)=={'model','context','timer'} and m['z_semantics']==cp.Z_SEMANTICS,'unsupported numerical body')
    values={f.name:m[f.name] for f in fields(ModelState)}
    values['Omega']=cp._json_to_complex_array(m['Omega'])
    for key in ('Z_macro','Z_chiral','Z_vec'):values[key]=np.asarray(m[key],dtype=np.float64)
    state=ModelState(**values)
    state._char_mod=cp._deserialize_character_modulation(m['_char_mod'])
    context=cp.deserialize_kernel_runtime_context(body['context'])
    timer=None if body['timer'] is None else PhaseTimer.from_state_dict(body['timer'])
    require(state.Omega.shape==(3,) and all(getattr(state,k).shape==(3,) for k in ('Z_macro','Z_chiral','Z_vec')),'invalid numerical dimensions')
    rebuilt=dict(model=cp.serialize_model_state(state),context=cp.serialize_kernel_runtime_context(context),timer=None if timer is None else timer.state_dict())
    require(receipts._digest(rebuilt)==receipts._digest(body),'numerical carrier does not round-trip exactly')
    require(type(state.step) is int and state.step>=0,'invalid numerical index')
    return state,context,timer

def guarded(method):
    sig=signature(method)
    @wraps(method)
    def call(self,*args,**kwargs):
        continuity=vars(self).get('_numerical_continuity')
        if continuity is None:return method(self,*args,**kwargs)
        bound_args=sig.bind(self,*args,**kwargs).arguments
        workspace_id=bound_args['workspace_id']
        agent_id=bound_args.get('agent_id',bound_args.get('target_agent_id'))
        with continuity.access(workspace_id,agent_id):
            if method.__name__=='ingest' and str(kwargs.get('public_mutation_key','')).startswith('collective-echo:'):
                from .substrate.native_collective_delivery import NativeCollectiveDelivery
                callback=kwargs.get('_completion_binding')
                bound=getattr(callback,'__self__',None)
                require(isinstance(bound,NativeCollectiveDelivery) and bound.runtime is self
                    and getattr(callback,'__func__',None) is NativeCollectiveDelivery.bind_completed_source
                    and (bound.workspace,bound.agent)==(workspace_id,agent_id),
                    'echo ingestion requires original compound recovery owner')
            if method.__name__=='query':
                require(not continuity.inspect(agent_id)[2],'recover pending owner operation before ordinary query')
            return method(self,*args,**kwargs)
    return call

def _receipt_reads(function):
    """One existing owner phase for a pure read; no lifetime spans cognition."""
    @wraps(function)
    def grouped(self,source,*args,**kwargs):
        from .substrate.admitted_runtime import owner_operation
        with owner_operation(self.runtime.native_owner,source.workspace_id,source.agent_id,kind='receipt'):
            return function(self,source,*args,**kwargs)
    return grouped

class OriginalContinuity:
    def __init__(self,runtime):
        self.runtime=runtime;self.fabric=runtime.cognition_fabric
        self.store=receipts.NativePublicMutationReceiptStore(runtime.native_owner)
        self.ready=False;self.recovering=None;self.states={};self.status={}
        self.active=ContextVar('original_numerical_owner',default=None)
        owner=runtime.native_owner
        require(owner._genesis_completion is not None,'continuation requires an admitted Genesis roster')
        intent=owner._genesis_completion.expanded_intent
        self.workspace=intent.payload()['workspace']['workspace_id']
        self.agents=[a['agent_id'] for a in intent.initial_agents()]
        require(float(runtime.kernel.params.omega_noise_sigma)==0.,'process-global stochastic forcing is outside independent numerical continuation qualification')
        code=Path(__file__).parent
        paths=['memory_kernel.py','cognitive_core.py','phase_timer.py','kernel/model_core.py',
            'kernel/staged_readouts.py','kernel/phase_triad_sync.py','kernel/identity_rules.py','kernel/stochastic_forcing.py']
        self.common=dict(schema=SCHEMA,home=str(Path(runtime.data_dir).resolve()),
            core=str(owner.authority_facts.core_id),genesis=plain(intent.payload()),
            params=plain(asdict(runtime.kernel.params)),
            constants={k:plain(v) for k,v in vars(runtime.kernel).items() if k.isupper()},
            code={p:sha256((code/p).read_bytes()).hexdigest() for p in paths},
            embed=dict(provider=runtime.requested_embed_provider,model=runtime.requested_embed_model))

    def identity(self,agent):
        require(agent in self.agents,'numerical owner is not in admitted roster')
        return dict(self.common,workspace=self.workspace,agent=agent)

    @contextmanager
    def access(self,workspace,agent):
        require(workspace==self.workspace and agent in self.agents,'numerical owner differs')
        require(not self.runtime._closed,'numerical host is closed')
        require(self.ready or self.recovering==agent,'ordinary service is closed during recovery')
        from .substrate.admitted_runtime import _maintenance_owner
        current=(Path(self.runtime.data_dir).resolve(),threading.get_ident())
        held=_maintenance_owner.get()
        require(held is None or held==current,'numerical access belongs to another owner/thread')
        token=_maintenance_owner.set(current)
        active=self.active.set((workspace,agent))
        try:
            from contextlib import nullcontext
            from .substrate.post_write_health import integrity_operation
            host = vars(self.runtime).get('_qualified_host')
            boundary = host.operation() if host is not None else nullcontext()
            with integrity_operation(self.runtime.data_dir), boundary:
                with self.fabric.locks.agent_lock(workspace,agent):yield
        finally:self.active.reset(active);_maintenance_owner.reset(token)

    def ledger(self,agent):
        with self.store._open(self.workspace,agent) as (connection,namespace):
            rows=connection.execute('SELECT idempotency_key,canonical_intent_json FROM operations '
                'WHERE idempotency_namespace_id=? AND idempotency_key LIKE ?',
                (namespace.bytes,receipts._PREFIX+':%')).fetchall()
        groups={}
        for key,raw in rows:
            _,stage,operation=key.split(':',2)
            require(stage not in groups.setdefault(operation,{}),'duplicate operation stage')
            groups[operation][stage]=raw
        return groups

    def inspect(self,agent):
        groups=self.ledger(agent);chain=[];pending=[]
        for operation,stages in groups.items():
            require('RESERVED' in stages,'orphan numerical operation')
            reservation=receipts._decode_reservation(stages['RESERVED'])
            require(reservation.workspace_id==self.workspace and reservation.agent_id==agent
                and reservation.native_operation_key==operation,'receipt owner differs')
            if 'COGNITION_STARTED' in stages:receipts._decode_stage(stages['COGNITION_STARTED'],reservation,'COGNITION_STARTED')
            if 'PREPARED' not in stages:
                require(set(stages)=={'RESERVED'},'cognition interrupted before recoverable PREPARED')
                pending.append((operation,None,None));continue
            require('COGNITION_STARTED' in stages,'prepared operation has no cognition fence')
            outer=receipts._decode_prepared_payload(stages['PREPARED'],reservation)
            prepared=receipts._decode_prepared(stages['PREPARED'],reservation)
            carrier=outer.get('continuation')
            require(isinstance(carrier,dict),'historical operation has no complete original numerical state')
            self.validate(carrier,reservation,prepared,agent)
            complete='COMPLETE' in stages
            if complete:
                receipts._decode_complete(stages['COMPLETE'],reservation,expected_prepared_digest=outer['prepared_digest'],expected_continuation_digest=carrier['digest'])
            else:pending.append((operation,carrier,prepared))
            chain.append((carrier,complete))
        chain.sort(key=lambda row:row[0]['index'])
        previous=None;high=0
        for index,(carrier,complete) in enumerate(chain,1):
            require(carrier['index']==index and carrier['previous']==previous,'numerical sequence is missing, stale or forked')
            require(complete or index==len(chain),'unfinished cognition precedes later experience')
            high=max(high,carrier['request']['step'])
            require(carrier['host_step']==high,'host chronology differs')
            previous=carrier['digest']
        require(len(pending)<=1,'multiple pending owner operations')
        return groups,chain,pending

    def validate(self,c,reservation,prepared,agent):
        from .ingest_orchestration import serialize_prepared_fabric_ingest
        require(set(c)=={'identity','index','previous','host_step','request','reservation_digest','prepared_digest','body','digest'},'unsupported continuation fields')
        require(c['identity']==self.identity(agent) and c['digest']==receipts._digest({k:v for k,v in c.items() if k!='digest'}),'numerical identity or digest differs')
        require(c['reservation_digest']==reservation.digest and c['prepared_digest']==receipts._digest(serialize_prepared_fabric_ingest(prepared)),'numerical candidate differs from PREPARED')
        request=NativePublicIngestRequest(**c['request'])
        key=normalize_public_mutation_key(request.public_mutation_key)
        require(key is not None and request.workspace_id==self.workspace and request.agent_id==agent
            and derive_native_operation_key(operation='ingest',workspace_id=self.workspace,agent_id=agent,key=key)==reservation.native_operation_key
            and _fingerprint(request,version=_fingerprint_version(reservation.public_request_fingerprint))==reservation.public_request_fingerprint
            and reservation.payload.get('source')==dict(schema='NORNWEAVE_PUBLIC_WRITE_SOURCE_V1',write_id=key.value,text=request.text)
            and request.step==prepared.logical_step,'original request/source differs')
        state,_,timer=decode(c['body'])
        require(state.step==c['index'] and timer is not None,'numerical experience index differs')

    @_receipt_reads
    def preflight(self,request):
        require(self.active.get()==(request.workspace_id,request.agent_id),'numerical execution requires its qualified owner entry')
        _,chain,pending=self.inspect(request.agent_id)
        key=derive_native_operation_key(operation='ingest',workspace_id=request.workspace_id,agent_id=request.agent_id,key=normalize_public_mutation_key(request.public_mutation_key))
        if request.public_mutation_key.startswith('collective-echo:'):
            d=self.plans(request.agent_id).get(key)
            require(d is not None,'echo has no accepted source plan')
            plan=d._plan()
            require(request==NativePublicIngestRequest(workspace_id=request.workspace_id,agent_id=request.agent_id,
                text=plan['text'],public_mutation_key=d.key,step=0,domain_id=plan['domain_id'],
                supplied_summary=plan['text'],scope='private',provenance=plan['provenance'],skip_packet_emission=True),
                'echo differs from original accepted experience')
        require(not pending or pending[0][0]==key,'recover pending owner operation first')
        if chain:
            require(snapshot(self.fabric,self.workspace,request.agent_id)==chain[-1][0]['body'],'live state differs from latest prepared numerical state')
        # A completed retry never changes the host chronology. Echoes retain
        # their original step zero; no high-water substitution enters the timer.
        if key not in self.ledger(request.agent_id) and chain:
            if request.public_mutation_key.startswith('collective-echo:'):
                plans=self.plans(request.agent_id)
                require(key in plans and plans[key].pending(),'step-zero echo requires its original accepted plan')
            else:
                require(request.step>=chain[-1][0]['host_step'],'ordinary host chronology went backwards')

    @_receipt_reads
    def capture(self,reservation,prepared,request):
        from .ingest_orchestration import serialize_prepared_fabric_ingest
        # The in-memory prior was qualified immediately before RESERVED/cognition.
        previous=self.states[request.agent_id]
        body=snapshot(self.fabric,self.workspace,request.agent_id)
        index=body['model']['step']
        require(index==(0 if previous is None else previous['index'])+1,'cognition advanced an unexpected number of times')
        carrier=dict(identity=self.identity(request.agent_id),index=index,
            previous=None if previous is None else previous['digest'],
            host_step=max(request.step,0 if previous is None else previous['host_step']),
            request=plain(asdict(request)),reservation_digest=reservation.digest,
            prepared_digest=receipts._digest(serialize_prepared_fabric_ingest(prepared)),body=body)
        carrier['digest']=receipts._digest(carrier)
        self.validate(carrier,reservation,prepared,request.agent_id)
        return carrier

    @_receipt_reads
    def completed(self,request):
        _,chain,_=self.inspect(request.agent_id)
        self.states[request.agent_id]=None if not chain else chain[-1][0]

    def plans(self,agent):
        from .substrate.admitted_runtime import owner_operation
        from .substrate.echo_sql import discover
        from .substrate.native_collective_delivery import deliveries,IndexedDeliveryPlans
        with owner_operation(self.runtime.native_owner,self.workspace,agent,kind='receipt'):
            backend=discover(self.runtime.data_dir,self.workspace)
            if backend is not None:
                declared=next(a for a in self.runtime.native_owner._genesis_completion.expanded_intent.initial_agents() if a['agent_id']==agent)
                return IndexedDeliveryPlans(self.runtime,self.workspace,agent,declared['private_motif_domain_id'],backend)
            result={}
            for d in deliveries(self.runtime,self.workspace,agent):
                require(d._plan() is not None,'echo plan is missing')
                require(d.native_key not in result,'duplicate echo operation identity')
                result[d.native_key]=d
            return result

    def open(self):
        # Install dispatcher before any accepted-but-unstarted compound echo.
        executor=self.runtime._executor
        executor._continuation_preflight=self.preflight
        executor._continuation_carrier_factory=self.capture
        executor._continuation_completed=self.completed
        plans={};pending={}
        for agent in self.agents:
            self.runtime._prepare_native_agent(self.workspace,agent)
            _,chain,pending[agent]=self.inspect(agent)
            latest=None if not chain else chain[-1][0]
            self.states[agent]=latest
            if latest is not None:
                state,context,timer=decode(latest['body']);key=self.fabric._agent_key(self.workspace,agent)
                self.fabric.agent_states[key]=state;self.fabric._kernel_contexts[key]=context
                self.fabric._phase_timers[key]=timer
            plans[agent]=self.plans(agent)
        for agent in self.agents:
            self.recovering=agent
            try:
                for operation,carrier,_ in pending[agent]:
                    # Mapping membership may materialize an indexed echo plan.
                    # Its current owner must be qualified even before the
                    # compound dispatcher resumes the pending operation.
                    from .substrate.admitted_runtime import owner_operation
                    with owner_operation(self.runtime.native_owner,self.workspace,agent,kind='receipt'):
                        compound=operation in plans[agent]
                    if compound:continue
                    if carrier is not None:
                        before=snapshot(self.fabric,self.workspace,agent)
                        self.runtime.ingest(**carrier['request'])
                        require(snapshot(self.fabric,self.workspace,agent)==before,'recovery repeated numerical cognition')
                from .substrate.admitted_runtime import owner_operation
                with owner_operation(self.runtime.native_owner,self.workspace,agent,kind='receipt'):
                    catalogue=plans[agent]
                    items=catalogue.pending_items() if hasattr(catalogue,'pending_items') else catalogue.items()
                    unfinished=[d for _,d in items if d.pending()]
                for d in unfinished:
                    self.runtime.reingest_convergence(self.workspace,agent,d.event_id,echo_strength_override=d.override)
                self.status[agent]=dict(restored=self.states[agent] is not None,
                    index=0 if self.states[agent] is None else self.states[agent]['index'],
                    host_step=0 if self.states[agent] is None else self.states[agent]['host_step'])
            finally:self.recovering=None
        self.ready=True

def install(runtime):
    require(runtime.native_mode,'original numerical continuation requires native storage')
    manager=OriginalContinuity(runtime)
    runtime._numerical_continuity=manager
    marker=Path(runtime.data_dir)/'original_numerical_continuation.json'
    contract=dict(schema=SCHEMA,core=manager.common['core'],home=manager.common['home'])
    if marker.exists():require(json.loads(marker.read_bytes())==contract,'numerical enrollment belongs to another home/core')
    manager.open()
    from .atomic_publication import publish_if_absent
    publish_if_absent(marker,(json.dumps(contract,sort_keys=True)+'\n').encode('utf-8'))
