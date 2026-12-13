"""R19: one enrolled general-proposal decision in the existing native ledger.

External proposal and identity files remain their original owners. This is not
a public receipt stage, a collective draft deduper, or a numerical checkpoint.
"""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import base64
import hashlib
import json

from ..atomic_publication import _replacement_lock
from ..identity import _PROPOSAL_RUNTIME_KEYS
from ..proposals import ProposalRegistry, ShareProposal
from ..ingest_orchestration import serialize_prepared_fabric_ingest
from .ids import native_id_to_bytes
from .objects import execute_semantic
from .native_public_mutation_receipts import (
    NativePublicMutationReceiptStore, PublicMutationReceiptError,
    _SCHEMA, _encode_payload, _decode_payload, _digest, _key,
    _decode_prepared_payload,
)

CONTRACT = 'native-general-proposal/v1'
MARKER = 'general_proposal_recovery_contract'
PREFIX = 'NATIVE_GENERAL_PROPOSAL_V1'


class GeneralProposalRecoveryError(PublicMutationReceiptError):
    pass


def _require(condition, message):
    if not condition:
        raise GeneralProposalRecoveryError(message)


def _stage(name, plan):
    """Publication seam used by fault-injection fixtures; no production effect."""


def _counters(identity):
    return {k: identity.overlay[k] for k in sorted(_PROPOSAL_RUNTIME_KEYS) if k in identity.overlay}


class _ProposalReceiptStore(NativePublicMutationReceiptStore):
    phase_kind = 'receipt'

    def _open(self, workspace_id, agent_id):
        # Reuse the qualified owner/connection in its actual post-write phase.
        return super()._open(workspace_id, agent_id, _phase_kind=self.phase_kind)


class NativeGeneralProposalRecovery:
    def __init__(self, owner, prepared, route_key):
        self.store = _ProposalReceiptStore(owner)
        self.prepared = prepared
        self.workspace_id, self.agent_id = prepared.workspace_id, prepared.agent_id
        self.operation = prepared.native_operation_key
        self.route_key = route_key
        self.root = Path(owner.authority_facts.data_root).resolve()
        from .proposal_sql import discover
        self.sql_backend = discover(self.root, self.workspace_id)
        self.reservation = self.store.lookup_reservation(workspace_id=self.workspace_id,
            agent_id=self.agent_id, native_operation_key=self.operation)
        _require(self.reservation is not None, 'proposal parent reservation missing')
        self.enrolled = self.reservation.payload.get(MARKER) == CONTRACT
        self.parent = self._parent(self.operation)
        _require(self.parent['prepared_digest'] == _digest(serialize_prepared_fabric_ingest(prepared)),
                 'proposal prepared facts differ from durable parent')

    def _parent(self, operation):
        reservation = self.store.lookup_reservation(workspace_id=self.workspace_id,
            agent_id=self.agent_id, native_operation_key=operation)
        _require(reservation is not None, 'proposal parent missing')
        raw = self.store._read(self.workspace_id,self.agent_id,_key('PREPARED',operation))
        _require(raw is not None, 'proposal parent is not PREPARED')
        payload = _decode_prepared_payload(raw,reservation)
        return dict(core_id=self.store.core_id, workspace_id=self.workspace_id,
            agent_id=self.agent_id, operation=operation, reservation_digest=reservation.digest,
            prepared_digest=payload['prepared_digest'], contract=reservation.payload.get(MARKER))

    def _read(self, stage, operation):
        key=f'{PREFIX}:{stage}:{operation}'
        with self.store._open(self.workspace_id,self.agent_id) as (connection,namespace):
            row=connection.execute('SELECT operation_kind,canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',
                (native_id_to_bytes(namespace),key)).fetchone()
        if row is None:return None
        _require(row[0]==f'{PREFIX}_{stage}', 'proposal child kind differs')
        value=_decode_payload(row[1])
        if value.get('storage_contract') == 'native-proposal-sql/v1':
            _require(self.sql_backend is not None, 'proposal payload backend missing')
            from uuid import UUID
            with self.store._open(self.workspace_id,self.agent_id) as (connection,namespace):
                proposal = self.sql_backend.original(connection, UUID(value.pop('payload_reference')).bytes)
            value.pop('storage_contract')
            row_bytes = ProposalRegistry.proposal_bytes(ShareProposal(**proposal))
            value['row_utf8'] = base64.b64encode(row_bytes).decode('ascii')
            for key in value.pop('binding_payload_fields'):
                value['binding'][key] = proposal[key]
        _require(value.get('contract')==CONTRACT and value.get('stage')==stage
            and value.get('parent',{}).get('operation')==operation, 'proposal child binding differs')
        _require(value['parent']==self._parent(operation) and value['parent']['contract']==CONTRACT,
                 'proposal child parent no longer qualifies')
        return value

    def _write(self, value):
        stage=value['stage'];operation=value['parent']['operation']
        _require(value['parent']==self._parent(operation), 'proposal publication parent differs')
        with self.store._open(self.workspace_id,self.agent_id) as (connection,namespace):
            # A child operation is deliberately outside the four public stages.
            stored = deepcopy(value)
            proposal = None
            if self.sql_backend is not None and stage == 'PLAN' and value['proposal_id'] is not None:
                from .proposal_sql import payload_key
                proposal = json.loads(base64.b64decode(value['row_utf8'], validate=True))
                # Freeze the payload and operation in one transaction. The
                # deterministic logical reference is the proposal's own UUID;
                # no summary/vector is copied into the receipt a second time.
                existing = connection.execute('SELECT payload_id FROM pr_payload WHERE workspace=? AND domain_id=? AND proposal_id=?',
                    (self.workspace_id, proposal['domain_id'], proposal['proposal_id'])).fetchone()
                payload_id = existing[0] if existing else payload_key(self.workspace_id, proposal['domain_id'], proposal['proposal_id'])
                from uuid import UUID
                stored.update(storage_contract='native-proposal-sql/v1', payload_reference=str(UUID(bytes=payload_id)))
                stored.pop('row_utf8')
                fields = [key for key in ('summary', 'embedding') if stored['binding'][key] == proposal[key]]
                stored['binding_payload_fields'] = fields
                for key in fields: stored['binding'].pop(key)
            def effect(tx):
                if self.sql_backend is not None:
                    if proposal is not None:
                        self.sql_backend.freeze(connection, proposal, payload_id=payload_id)
                    ns = native_id_to_bytes(namespace)
                    if stage == 'PLAN':
                        order = connection.execute('SELECT COALESCE(MAX(plan_order),0)+1 FROM pr_recovery WHERE namespace=?', (ns,)).fetchone()[0]
                        connection.execute('INSERT INTO pr_recovery VALUES (?,?,?,0)', (ns,operation,order))
                    elif stage == 'APPLIED':
                        connection.execute('UPDATE pr_recovery SET applied=1 WHERE namespace=? AND operation_key=?', (ns,operation))
                return value
            execute_semantic(connection,namespace,f'{PREFIX}:{stage}:{operation}',f'{PREFIX}_{stage}',
                _encode_payload(stored),lambda _operation:value,effect)
        _stage(stage,value)
        return value

    def _plans(self):
        with self.store._open(self.workspace_id,self.agent_id) as (connection,namespace):
            if self.sql_backend is not None:
                rows = connection.execute('SELECT operation_key FROM pr_recovery INDEXED BY pr_recovery_pending WHERE namespace=? AND applied=0 ORDER BY plan_order', (native_id_to_bytes(namespace),)).fetchall()
                return [self._read('PLAN', operation) for (operation,) in rows]
            rows=connection.execute('SELECT idempotency_key FROM operations WHERE idempotency_namespace_id=? AND substr(idempotency_key,1,?)=? ORDER BY rowid',
                (native_id_to_bytes(namespace),len(PREFIX+':PLAN:'),PREFIX+':PLAN:')).fetchall()
        return [self._read('PLAN',key[len(PREFIX+':PLAN:'):]) for (key,) in rows]

    def _applied(self,plan):
        result=self._read('APPLIED',plan['parent']['operation'])
        if result is not None:
            _require(result.get('plan_digest')==_digest(plan) and result.get('proposal_id')==plan['proposal_id'],
                     'proposal applied receipt differs from plan')
        return result

    def _identity(self,deps):
        store=deps.owner.ident_store
        _require(Path(store.data_dir).resolve()==self.root,'proposal identity root differs')
        identity=store.read_strict_for_onboarding(self.workspace_id,self.agent_id,allow_runtime_overlay=True)
        _require(identity is not None,'proposal identity missing')
        _require(store.stable_identity_projection(identity)==store.stable_identity_projection(deps.identity),
                 'proposal authored identity differs')
        return identity

    def _binding(self,context):
        p=self.prepared
        _require(context.workspace_id==self.workspace_id and context.agent_id==self.agent_id
            and context.scope=='private' and context.chosen_domain==p.domain_id,'proposal context owner differs')
        if context.stored:
            _require(self.route_key==self.operation+':STORAGE' and context.eid is not None,
                     'proposal lacks qualified storage route')
        return dict(parent=self.parent, domain=context.chosen_domain, route_key=self.route_key,
            eid=context.eid, stored=context.stored, storage_outcome=context.storage_outcome.value,
            created_motif=context.created_motif, summary=context.summary,
            embedding=[float(x) for x in context.embedding.astype('float32').tolist()],
            memory_type=context.memory_type, confidence=context.confidence,strength=context.strength,
            half_life_days=context.half_life_days,promotion_score=context.promotion_score,
            tri_mod=dict(context.tri_mod))

    def _finish(self,plan,deps):
        if self._applied(plan) is not None:return plan['proposal_id']
        _require(plan.get('binding',{}).get('parent')==plan['parent'],'proposal plan binding differs')
        identity=self._identity(deps);store=deps.owner.ident_store
        _require(store.stable_identity_projection(identity)==plan['identity'], 'proposal plan identity differs')
        if plan['proposal_id'] is not None:
            row=base64.b64decode(plan['row_utf8'],validate=True)
            _require(hashlib.sha256(row).hexdigest()==plan['row_sha256'],'proposal row digest differs')
            proposal=ShareProposal(**json.loads(row))
            _require(proposal.proposal_id==plan['proposal_id'] and proposal.workspace_id==self.workspace_id
                and proposal.agent_id==self.agent_id and proposal.domain_id==plan['binding']['domain'],
                'proposal row owner differs')
            registry=deps.workspace.proposals.get(proposal.domain_id)
            _require(isinstance(registry,ProposalRegistry) and Path(registry.data_dir).resolve()==self.root,
                     'proposal registry owner unavailable')
            registry.publish_prepared(proposal,expected_bytes=row)
            _stage('REGISTRY',plan)
            store.apply_native_proposal_counters(self.workspace_id,self.agent_id,
                plan['identity'],plan['before'],plan['after'])
            _stage('COUNTERS',plan)
        else:
            _require(plan['before']==plan['after'] and plan['row_utf8'] is None and plan['row_sha256'] is None,
                     'no-proposal plan has external effects')
        applied=dict(schema=_SCHEMA,contract=CONTRACT,stage='APPLIED',parent=plan['parent'],
                     plan_digest=_digest(plan),proposal_id=plan['proposal_id'])
        self._write(applied)
        return plan['proposal_id']

    def run(self,context,deps,legacy):
        self.store.phase_kind = 'post-write'
        try:
            return self._run(context,deps,legacy)
        finally:
            self.store.phase_kind = 'receipt'

    def _run(self,context,deps,legacy):
        binding=self._binding(context)
        path=Path(deps.owner.ident_store._path(self.workspace_id,self.agent_id))
        _require(path.is_file(),'proposal identity file missing')
        # Same file-local rendezvous as identity publication; no home-wide lock.
        with _replacement_lock(path):
            for pending in self._plans():
                if self._applied(pending) is None:self._finish(pending,deps)
            if not self.enrolled:
                # Old operations keep their I4F decision/publication behavior.
                # Release the lock before the ordinary identity-save path.
                old=True
            else:
                old=False
                plan=self._read('PLAN',self.operation)
                if plan is not None:
                    _require(plan['binding']==binding,'proposal replay context differs')
                    return self._finish(plan,deps)
                identity=self._identity(deps);before=_counters(identity);working=deepcopy(identity)
                coupling=str(identity.seed.get('coupling_mode','read_only'))
                policy={};proposal=None;reason='OUTER_GATE'
                if context.stored and coupling in ('propose','sync') and context.half_life_days is not None:
                    policy=deepcopy(dict(deps.workspace.domain_policies.get(context.chosen_domain,{})))
                    if deps.proposal_allowed(working,policy,context.created_motif,context.promotion_score,
                            context.strength,context.confidence,tri_mod=dict(context.tri_mod)):
                        _require({k:v for k,v in working.overlay.items() if k not in _PROPOSAL_RUNTIME_KEYS}
                            =={k:v for k,v in identity.overlay.items() if k not in _PROPOSAL_RUNTIME_KEYS},
                            'proposal gate changed unrelated identity fields')
                        registry=deps.workspace.proposals.get(context.chosen_domain)
                        if registry is None:reason='NO_REGISTRY'
                        else:
                            _require(isinstance(registry,ProposalRegistry),'proposal registry type differs')
                            proposal=registry.prepare(agent_id=context.agent_id,summary=context.summary,
                                embedding=context.embedding,mtype=context.memory_type,confidence=context.confidence,
                                strength=context.strength,half_life_days=float(context.half_life_days))
                            reason='PROPOSAL'
                    else:reason='GATE_MISS'
                row=None if proposal is None else ProposalRegistry.proposal_bytes(proposal)
                plan=dict(schema=_SCHEMA,contract=CONTRACT,stage='PLAN',parent=self.parent,binding=binding,
                    identity=deps.owner.ident_store.stable_identity_projection(identity),policy=policy,
                    before=before,after=before if proposal is None else _counters(working),reason=reason,
                    proposal_id=None if proposal is None else proposal.proposal_id,
                    row_utf8=None if row is None else base64.b64encode(row).decode('ascii'),
                    row_sha256=None if row is None else hashlib.sha256(row).hexdigest())
                self._write(plan)
                result=self._finish(plan,deps)
                current=self._identity(deps)
                deps.identity.overlay=dict(current.overlay);deps.identity.updated_ts=current.updated_ts
                return result
        if old:return legacy(context)
