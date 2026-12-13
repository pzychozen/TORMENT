"""Operation-owned publication of the original collective decision (R24).

The private native ledger owns retry identity, not collective policy. Existing
packet/event/tracker/proposal files remain their original owners. Full vectors
and comparison cooldowns are never persisted here or recovered after restart.
"""
from dataclasses import asdict
from copy import deepcopy
from pathlib import Path
import json
import base64
import numpy as np

from ..collective_publication import collective_publication_scope, publish_row, verify_row, jsonl_bytes
from ..collective_models import ResonancePacket, ConvergenceEvent
from ..proposals import ProposalRegistry, ShareProposal
from ..ingest_orchestration import serialize_prepared_fabric_ingest
from .ids import native_id_to_bytes, native_id_from_bytes
from .objects import execute_semantic
from .compat import NativeMemoryCompatibilityFacade
from .native_public_mutation_receipts import (
    NativePublicMutationReceiptStore, PublicMutationReceiptError,
    _SCHEMA, _encode_payload, _decode_payload, _digest, _key, _decode_prepared_payload,
)

CONTRACT = 'native-collective-publication/v1'
MARKER = 'collective_publication_recovery_contract'
PREFIX = 'NATIVE_COLLECTIVE_PUBLICATION_V1'


class CollectivePublicationRecoveryError(PublicMutationReceiptError):
    pass


def require(value, reason):
    if not value:
        raise CollectivePublicationRecoveryError(reason)


def _stage(name, value):
    """No-op fault-injection seam, after the named durable/live boundary."""


class _Receipts(NativePublicMutationReceiptStore):
    phase_kind = 'receipt'

    def _open(self, workspace_id, agent_id):
        return super()._open(workspace_id, agent_id, _phase_kind=self.phase_kind)


class NativeCollectivePublication:
    def __init__(self, owner, prepared, route_key, route_result):
        self.owner = owner
        self.store = _Receipts(owner)
        self.prepared = prepared
        self.workspace = prepared.workspace_id
        self.agent = prepared.agent_id
        self.operation = prepared.native_operation_key
        self.route_key, self.route_result = route_key, route_result
        self.root = Path(owner.authority_facts.data_root).resolve()
        self.parent = self._parent(self.agent, self.operation)
        require(self.parent['prepared_digest'] == _digest(serialize_prepared_fabric_ingest(prepared)),
                'collective PREPARED differs from original parent')
        self.enrolled = self.parent['contract'] == CONTRACT

    def _parent(self, agent, operation):
        reservation = self.store.lookup_reservation(workspace_id=self.workspace,
            agent_id=agent, native_operation_key=operation)
        require(reservation is not None, 'collective parent reservation missing')
        raw = self.store._read(self.workspace, agent, _key('PREPARED', operation))
        require(raw is not None, 'collective parent PREPARED missing')
        payload = _decode_prepared_payload(raw, reservation)
        scope = self.store._receipt_scope(self.workspace, agent)
        return dict(core_id=self.store.core_id, workspace_id=self.workspace, agent_id=agent,
            namespace=str(scope.idempotency_namespace_id), operation=operation,
            reservation_digest=reservation.digest, prepared_digest=payload['prepared_digest'],
            contract=reservation.payload.get(MARKER))

    def _read(self, stage, agent, operation):
        with self.store._open(self.workspace, agent) as (connection, namespace):
            row = connection.execute('SELECT operation_kind,canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',
                (native_id_to_bytes(namespace), f'{PREFIX}:{stage}:{operation}')).fetchone()
        if row is None:
            return None
        require(row[0] == f'{PREFIX}_{stage}', 'collective child kind differs')
        value = _decode_payload(row[1])
        if value.get('proposal_storage_contract') == 'native-proposal-sql/v1':
            from .proposal_sql import discover, resolve
            backend = discover(self.root, self.workspace)
            require(backend is not None, 'collective proposal backend missing')
            with self.store._open(self.workspace, agent) as (connection, namespace):
                value['proposal'] = resolve(backend, connection, json.dumps(value['proposal']))
            value['rows_utf8']['PROPOSAL'] = base64.b64encode(ProposalRegistry.proposal_bytes(ShareProposal(**value['proposal']))).decode('ascii')
            value.pop('proposal_storage_contract')
        require(value.get('contract') == CONTRACT and value.get('stage') == stage
            and value.get('parent') == self._parent(agent, operation)
            and value['parent']['contract'] == CONTRACT, 'collective child owner/parent differs')
        return value

    def _write(self, value):
        parent = value['parent']; stage = value['stage']
        require(parent == self._parent(parent['agent_id'], parent['operation']),
                'collective write parent differs')
        with self.store._open(self.workspace, parent['agent_id']) as (connection, namespace):
            stored = deepcopy(value)
            backend = None
            if stage == 'PLAN' and value.get('proposal') is not None:
                from .proposal_sql import discover, payload_key, reference
                backend = discover(self.root, self.workspace)
                if backend is not None:
                    p = value['proposal']
                    existing = connection.execute('SELECT payload_id FROM pr_payload WHERE workspace=? AND domain_id=? AND proposal_id=?',
                        (self.workspace,p['domain_id'],p['proposal_id'])).fetchone()
                    payload_id = existing[0] if existing else payload_key(self.workspace,p['domain_id'],p['proposal_id'])
                    stored['proposal'] = reference(payload_id)
                    stored['rows_utf8'].pop('PROPOSAL')
                    stored['proposal_storage_contract'] = 'native-proposal-sql/v1'
            def effect(tx):
                if backend is not None:
                    backend.freeze(connection, value['proposal'], payload_id=payload_id)
                return value
            execute_semantic(connection, namespace, f"{PREFIX}:{stage}:{parent['operation']}",
                f'{PREFIX}_{stage}', _encode_payload(stored), lambda _op: value, effect)
        _stage(stage, value)
        return value

    def _child(self, plan, stage, **values):
        return dict(schema=_SCHEMA, contract=CONTRACT, stage=stage, parent=plan['parent'],
                    plan_digest=_digest(plan), **values)

    def _result(self, plan, stage):
        value = self._read(stage, plan['parent']['agent_id'], plan['parent']['operation'])
        if value is not None:
            require(value.get('plan_digest') == _digest(plan), 'collective child plan digest differs')
        return value

    def _plans(self):
        # Enumerate only qualified private owners in this actual workspace.
        runtime = self.owner._recover_active_runtime(workspace_id=self.workspace)
        result = []
        for scope in runtime.scopes:
            memory = scope.memory_runtime_scope
            if memory.scope_kind != 'PRIVATE_AGENT':
                continue
            agent = memory.qualifier
            with self.store._open(self.workspace, agent) as (connection, namespace):
                rows = connection.execute('SELECT rowid,idempotency_key FROM operations WHERE idempotency_namespace_id=? AND substr(idempotency_key,1,?)=? ORDER BY rowid',
                    (native_id_to_bytes(namespace), len(PREFIX+':PLAN:'), PREFIX+':PLAN:')).fetchall()
            for ordinal, key in rows:
                plan = self._read('PLAN', agent, key[len(PREFIX+':PLAN:'):])
                result.append((ordinal, plan))
        return [plan for _, plan in sorted(result, key=lambda entry: entry[0])]

    def _source(self, plan):
        """Qualify original creation and current owner, never roll back revision."""
        source = plan['source']; parent = plan['parent']
        agent = parent['agent_id']
        scope = self.store._receipt_scope(self.workspace, agent)
        memory = scope.runtime_scope
        require(source['namespace'] == str(memory.legacy_source_namespace_id)
            and source['route_key'] == parent['operation']+':STORAGE', 'collective source scope differs')
        from uuid import UUID
        with self.store._open(self.workspace, agent) as (connection, namespace):
            reads = NativeMemoryCompatibilityFacade(connection)
            original = reads.get_memory_revision(legacy_source_namespace_id=memory.legacy_source_namespace_id,
                eid=source['eid'], revision_id=UUID(source['revision']))
            current = reads.get_memory_by_eid(legacy_source_namespace_id=memory.legacy_source_namespace_id,
                eid=source['eid'])
            require(str(original.object_id) == source['object'] and current.object_id == original.object_id
                and current.semantic_scope_id == original.semantic_scope_id
                and current.revision_ordinal >= original.revision_ordinal,
                'collective original/current source differs')
            rows = connection.execute('SELECT o.operation_id FROM operations o JOIN operation_outputs x ON x.operation_id=o.operation_id WHERE o.idempotency_namespace_id=? AND o.idempotency_key=? AND x.object_id=? AND x.object_revision_id=?',
                (native_id_to_bytes(namespace), 'NATIVE_FABRIC_NEW_MEMORY:SOURCE:'+source['route_key'],
                 native_id_to_bytes(original.object_id), native_id_to_bytes(original.revision_id))).fetchall()
            require(len(rows) == 1, 'collective original source output is unqualified')

    def _binding(self, context):
        result = self.route_result
        require(context.scope == 'private' and context.workspace_id == self.workspace
            and context.agent_id == self.agent and context.chosen_domain == self.prepared.domain_id,
            'collective context owner differs')
        require(result is not None and result.stored and not result.reinforced
            and context.eid == result.eid and context.stored
            and self.route_key == self.operation+':STORAGE', 'collective creation route differs')
        scope = self.store._receipt_scope(self.workspace, self.agent).runtime_scope
        source = dict(namespace=str(scope.legacy_source_namespace_id), route_key=self.route_key,
            eid=result.eid, object=str(result.memory_object_id), revision=str(result.memory_revision_id))
        binding = dict(domain=context.chosen_domain, source=source, summary=context.summary,
            created_motif=context.created_motif, motif_ids=list(context.motif_ids),
            skip_packet_emission=context.skip_packet_emission)
        return binding, source

    def _plan(self, context, deps, consumers, binding, source, field):
        packet = event = cooldown = proposal = draft = None
        tracking = []; reason = 'OUTER_GATE'; failure = None
        coherence = provenance = None
        try:
            if deps.owner._hivemind_enable and not context.skip_packet_emission:
                packet, coherence, provenance, reason = consumers._prepare_hivemind_packet(context)
                if packet is not None:
                    event, cooldown = field.plan_packet(packet, context.embedding)
                    reason = 'EMITTED'
                    if event is not None:
                        bridge = deps.owner._get_proposal_bridge(self.workspace)
                        draft, tracking, proposal, failure = bridge.plan_proposal(event.to_dict(),
                            deps.workspace.proposals.get(context.chosen_domain), context.embedding)
        except Exception as exc:
            # Original packet/bridge construction errors were nonfatal. No
            # external publication has occurred; preserve this original result.
            failure = dict(type=type(exc).__name__, message=str(exc))
        plan = dict(schema=_SCHEMA, contract=CONTRACT, stage='PLAN', parent=self.parent,
            binding=binding, source=source, reason=reason, decision_failure=failure,
            packet=None if packet is None else packet.to_dict(),
            event=None if event is None else event.to_dict(),
            draft=None if draft is None else draft.to_dict(), tracking=tracking,
            proposal=None if proposal is None else asdict(proposal),
            detector_decision=None if cooldown is None else dict(pair_key=cooldown[0], decision_ts=cooldown[1]),
            detector_configuration=dict(similarity_threshold=field.CONVERGENCE_SIM_THRESHOLD,
                cooldown_seconds=field.CONVERGENCE_COOLDOWN, cache_limit=field._recent_max),
            telemetry=dict(coherence=coherence, provenance_class=provenance))
        rows = {}
        for name in ('packet', 'event', 'proposal'):
            value = plan[name]
            if value is not None:
                raw = ProposalRegistry.proposal_bytes(proposal) if name == 'proposal' else jsonl_bytes(value)
                rows[name.upper()] = base64.b64encode(raw).decode('ascii')
        for value in tracking:
            rows[value['type'].upper()] = base64.b64encode(jsonl_bytes(value)).decode('ascii')
        plan['rows_utf8'] = rows
        # Retain only the original process's live operands. Never put them in a
        # receipt. A retry may use this entry, a cold process necessarily cannot.
        token = _digest(plan)
        if packet is not None:
            field._native_publications[token] = dict(packet=packet,
                embedding=np.array(context.embedding, dtype=np.float32, copy=True), cooldown=cooldown,
                packet_applied=False, cooldown_applied=False)
        try:
            _stage('BEFORE_PLAN', plan)
            return self._write(plan)
        except BaseException:
            # Do not retain unused full vectors after a known pre-PLAN failure.
            # A committed/uncertain PLAN keeps its original same-process aid.
            try:
                missing = self._read('PLAN', self.agent, self.operation) is None
            except Exception:
                missing = False
            if missing:
                field._native_publications.pop(token, None)
            raise

    def _publish(self, plan, name, path, row, identity, guard=None, registry=None):
        encoded = base64.b64decode(plan['rows_utf8'][name], validate=True)
        require(json.loads(encoded) == row, 'collective frozen row differs from decision')
        stage = 'EFFECT_'+name
        outcome = self._result(plan, stage)
        if outcome is None:
            _stage('BEFORE_'+name, plan)
            outcome = (registry.publish_collective(ShareProposal(**row), expected_bytes=encoded)
                       if registry is not None else publish_row(path, row, identity=identity, encoded=encoded, fail_soft=True, guard=guard))
            _stage('AFTER_'+name, plan)
            outcome = self._write(self._child(plan, stage, outcome=outcome))
        elif outcome['outcome']['status'] == 'PUBLISHED':
            if registry is not None:
                registry.publish_collective(ShareProposal(**row), expected_bytes=encoded, verify_only=True)
            else:
                verify_row(path, row, identity, encoded, guard)
        return outcome['outcome']['status'] == 'PUBLISHED'

    def _finish(self, plan, deps, field):
        if self._result(plan, 'APPLIED') is not None:
            field._native_publications.pop(_digest(plan), None)
            return
        self._source(plan)
        token = _digest(plan); packet = plan['packet']; event = plan['event']
        # Validate exact payload ownership before opening any external sink.
        if packet is not None:
            require(packet['workspace_id'] == self.workspace
                and packet['agent_id'] == plan['parent']['agent_id']
                and packet['source_eid'] == plan['source']['eid']
                and packet['domain_id'] == plan['binding']['domain'], 'collective packet owner differs')
        if event is not None:
            require(packet is not None and event['workspace_id'] == self.workspace
                and event['domain_id'] == packet['domain_id']
                and event['source_packets'][-1] == packet['packet_id']
                and packet['agent_id'] in event['participating_agents'], 'collective event owner differs')
        published = False; event_published = False; proposal_published = False
        if packet is not None:
            published = self._publish(plan, 'PACKET', field._guard(field._packets_path), packet, ('packet_id',),
                guard=lambda:field._guard(field._packets_path))
            if published:
                if token in field._native_publications:
                    field.apply_native_live(token, packet=True)
                else:
                    # Metadata alone warms from original durable packet order.
                    field._warm_cache()
                    retained = {p.packet_id for p in field._recent_packets}
                    field._recent_embeddings = {k:v for k,v in field._recent_embeddings.items() if k in retained}
                _stage('LIVE_PACKET', plan)
                if event is not None:
                    event_published = self._publish(plan, 'EVENT', field._guard(field._events_path), event, ('event_id',),
                        guard=lambda:field._guard(field._events_path))
                    if event_published:
                        field.apply_native_live(token, cooldown=True)
                        _stage('LIVE_COOLDOWN', plan)
                        bridge = deps.owner._get_proposal_bridge(self.workspace)
                        pattern = [r for r in plan['tracking'] if r['type'] == 'pattern']
                        proposed = [r for r in plan['tracking'] if r['type'] == 'proposed']
                        require(len(pattern) <= 1 and len(proposed) <= 1, 'collective tracker plan differs')
                        ok = True
                        for record in pattern:
                            require(record['event_id'] == event['event_id'], 'collective tracker event differs')
                            previous = self._result(plan, 'EFFECT_PATTERN')
                            if token in field._native_publications or previous is None:
                                bridge.tracker.apply_native_record(token, record)
                            ok = self._publish(plan, 'PATTERN', bridge.tracker._guard(bridge.tracker._log_path), record, ('type','event_id'),
                                guard=lambda:bridge.tracker._guard(bridge.tracker._log_path))
                            bridge.tracker.finish_native_record(token, record, ok)
                        if ok and plan['proposal'] is not None:
                            value = ShareProposal(**plan['proposal'])
                            require(value.workspace_id == self.workspace and value.domain_id == event['domain_id']
                                and value.agent_id == event['participating_agents'][0], 'collective proposal owner differs')
                            registry = deps.workspace.proposals.get(value.domain_id)
                            require(isinstance(registry, ProposalRegistry) and Path(registry.data_dir).resolve() == self.root,
                                    'collective proposal registry differs')
                            proposal_published = self._publish(plan, 'PROPOSAL', registry.path, asdict(value),
                                ('proposal_id',), guard=lambda:registry.path, registry=registry)
                        # The original bridge marks drafted even if submission
                        # failed definitively. It does not retry that decision.
                        if ok:
                            for record in proposed:
                                require(record['event_id'] == event['event_id'] and record['domain_id'] == event['domain_id'],
                                        'collective proposed tracking differs')
                                previous = self._result(plan, 'EFFECT_PROPOSED')
                                if token in field._native_publications or previous is None:
                                    bridge.tracker.apply_native_record(token, record)
                                delivered = self._publish(plan, 'PROPOSED', bridge.tracker._guard(bridge.tracker._log_path), record, ('type','event_id'),
                                    guard=lambda:bridge.tracker._guard(bridge.tracker._log_path))
                                bridge.tracker.finish_native_record(token, record, delivered)
                        bridge.tracker.refresh()
        self._write(self._child(plan, 'APPLIED', packet_published=published,
            event_published=event_published, proposal_published=proposal_published))
        field._native_publications.pop(token, None)
        if deps.owner._hivemind_telemetry_enable:
            # Diagnostic output never substitutes for a qualified effect receipt.
            # Like other process-local telemetry it is not replayed after loss.
            try:
                deps.owner._emit_hivemind_packet_telemetry(
                    workspace_id=self.workspace, agent_id=plan['parent']['agent_id'],
                    domain_id=plan['binding']['domain'], source_eid=plan['source']['eid'],
                    packet_emitted=published, gate_outcome='emitted' if published else 'skipped',
                    skip_reason=None if published else plan['reason'],
                    coherence=plan['telemetry']['coherence'],
                    provenance_class=plan['telemetry']['provenance_class'],
                    convergence_event=ConvergenceEvent.from_dict(event) if event_published else None)
            except Exception:
                deps.owner._log.exception('Collective publication telemetry unavailable')

    def run(self, context, deps, consumers):
        self.store.phase_kind = 'post-write'
        try:
            binding, source = self._binding(context)
            field = deps.owner._get_collective_field(self.workspace)
            # Existing host locks target agent before arriving here. Settlement
            # only publishes frozen records; it never locks or restores a peer.
            with collective_publication_scope(field._base):
                for pending in self._plans():
                    self._finish(pending, deps, field)
                if not self.enrolled:
                    return consumers._run_hivemind(context)
                plan = self._read('PLAN', self.agent, self.operation)
                if plan is None:
                    plan = self._plan(context, deps, consumers, binding, source, field)
                else:
                    require(plan['binding'] == binding and plan['source'] == source,
                            'collective replay source differs')
                self._finish(plan, deps, field)
        finally:
            self.store.phase_kind = 'receipt'
