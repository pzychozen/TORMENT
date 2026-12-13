"""Composes unchanged compression decisions with native and deep storage owners.

This staged module does not enable a deployment profile or choose candidates.
Each frozen, source-bound operation can recover independently of public ingest.
"""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from .native_compression_successor import (
    CompressionSuccessorPatch, NativeCompressionSuccessorRequest,
    NativeCompressionSuccessorService, StaleCompressionPlanError, _current_memory,
    _successor_subkey,
)
from .native_deep_owner import NativeDeepBinding, NativeDeepMemoryOwner, _canonical
from torment_service.atomic_publication import publish_if_absent
from torment_service.compression import CompressionCandidate, CompressionExecutor
from torment_service.substrate.compat_embedding_reader import NativeCompatEmbeddingReader, QualifiedCompatEmbedding
from torment_service.substrate.errors import SubstrateIdempotencyConflict, SubstrateInvariantViolation
from torment_service.substrate.ids import native_id_to_bytes
from torment_service.substrate.schema import require_current_schema
from torment_service.substrate.native_srg_runtime import SRGSuccessorMaterialization
from torment_service.substrate.native_world_runtime import WorldDiagnosticSuccessorMaterialization


def executor_patch(candidate, payload, step):
    """Run the existing operator to obtain its exact patch, without storage writes."""
    patches = []
    exports = []
    graph = SimpleNamespace(entities={candidate.eid: SimpleNamespace(payload=payload)},
        update_payload=lambda eid,patch: patches.append((eid,patch)), _shard_reader=None, data_dir='')
    deep = SimpleNamespace(export=lambda *args,**kwargs: exports.append((args,kwargs)))
    executor = CompressionExecutor(graph,deep)
    if candidate.route == 'long_path':
        executor._execute_long_path(candidate,step)
        if len(exports) != 1:
            raise SubstrateInvariantViolation('long path did not request one export')
    elif candidate.route == 'short_path':
        executor._execute_short_path(candidate,step)
        if exports:
            raise SubstrateInvariantViolation('short path unexpectedly requested export')
    else:
        raise ValueError('only existing routed candidates are accepted')
    if len(patches) != 1 or patches[0][0] != candidate.eid:
        raise SubstrateInvariantViolation('existing executor did not produce one matching patch')
    return CompressionSuccessorPatch.from_executor_patch(patches[0][1]).payload_contribution()


class NativeCompressionOperationOwner:
    def __init__(self, connection, base_dir, *, trusted_root, source_namespace_id,
                 idempotency_namespace_id, dimension, read_only=False):
        self.connection = connection
        self.core_id = UUID(bytes=require_current_schema(connection).core_id)
        self.source_namespace_id = source_namespace_id
        self.idempotency_namespace_id = idempotency_namespace_id
        self.dimension = dimension
        self.base_dir = Path(base_dir).resolve()
        root = Path(trusted_root).resolve(strict=True)
        if self.base_dir == root or root not in self.base_dir.parents:
            raise ValueError('compression operation owner must be inside trusted root')
        self.read_only = read_only
        if read_only:
            if not self.base_dir.is_dir():
                raise SubstrateInvariantViolation('native retention directory is absent')
        else:
            self.base_dir.mkdir(parents=True,exist_ok=True)
        self.plans = self.base_dir / 'plans'
        if read_only:
            if not self.plans.is_dir():
                raise SubstrateInvariantViolation('native retention plans are absent')
        else:
            self.plans.mkdir(exist_ok=True)
        self.successors = NativeCompressionSuccessorService(connection)
        self.embeddings = NativeCompatEmbeddingReader(connection)
        self.deep = NativeDeepMemoryOwner(self.base_dir/'deep',trusted_root=root,
            core_id=self.core_id,source_namespace_id=source_namespace_id,dimension=dimension,
            completion_reader=self._deep_complete,read_only=read_only)

    def _key(self, key):
        if not isinstance(key,str) or not key:
            raise ValueError('compression operation key required')
        return hashlib.sha256(_canonical([str(self.idempotency_namespace_id),key])).hexdigest()

    def _read_plan(self, path):
        if path.is_symlink():
            raise SubstrateInvariantViolation('compression plan cannot be a symlink')
        plan = json.loads(path.read_bytes())
        if set(plan) != {'schema','binding','candidate','step','source_payload','e1_witness','patch','materializations'} or plan['schema'] != 'torment.native-compression-operation/1':
            raise SubstrateInvariantViolation('unknown native compression plan')
        b = plan['binding']
        if (b['core_id'],b['source_namespace_id'],b['idempotency_namespace_id'],b['dimension']) != (
                str(self.core_id),str(self.source_namespace_id),str(self.idempotency_namespace_id),self.dimension):
            raise SubstrateInvariantViolation('compression plan belongs to another native owner')
        if path.name != self._key(b['idempotency_key'])+'.json':
            raise SubstrateInvariantViolation('compression operation key binding differs')
        return plan

    @staticmethod
    def _binding(plan):
        b = dict(plan['binding'])
        for name in ('core_id','source_namespace_id','object_id','revision_id',
                     'representation_id','idempotency_namespace_id'):
            b[name] = UUID(b[name])
        return NativeDeepBinding(**b)

    def _request(self, plan):
        b = self._binding(plan)
        return NativeCompressionSuccessorRequest(legacy_source_namespace_id=b.source_namespace_id,
            eid=b.eid,expected_revision_id=b.revision_id,expected_representation_id=b.representation_id,
            idempotency_namespace_id=b.idempotency_namespace_id,idempotency_key=b.idempotency_key,
            expected_dimension=b.dimension,patch=CompressionSuccessorPatch.from_executor_patch(plan['patch']),
            srg_materialization=SRGSuccessorMaterialization.from_intent(plan['materializations']['srg']) if 'srg' in plan['materializations'] else None,
            world_diagnostic_materialization=WorldDiagnosticSuccessorMaterialization.from_intent(plan['materializations']['world']) if 'world' in plan['materializations'] else None)

    def _witness(self,plan):
        witness = QualifiedCompatEmbedding.from_intent(plan['e1_witness'],b'')
        b = self._binding(plan)
        if (witness.source_object_id,witness.source_revision_id,witness.source_revision_ordinal,
                witness.representation_id,witness.dimension) != (
                b.object_id,b.revision_id,b.revision_ordinal,b.representation_id,b.dimension):
            raise SubstrateInvariantViolation('compression predecessor representation binding differs')
        return self.embeddings.read_historical(witness)

    def _deep_complete(self,intent):
        b = intent['binding']
        plan = self._read_plan(self.plans/(self._key(b['idempotency_key'])+'.json'))
        if b != plan['binding'] or intent['candidate'] != plan['candidate'] or intent['step'] != plan['step'] or intent['source_payload'] != plan['source_payload']:
            raise SubstrateInvariantViolation('deep export differs from frozen compression operation')
        import base64
        if base64.b64decode(intent['vector'],validate=True) != self._witness(plan).payload_bytes:
            raise SubstrateInvariantViolation('deep export differs from qualified native representation')
        return self.successors.is_complete(self._request(plan))

    def execute_candidate(self,candidate,*,step,idempotency_key,export_ordinal,
                          srg_materialization=None,world_materialization=None,
                          on_source_committed=None,_test_stop_after=None):
        if self.read_only:
            raise SubstrateInvariantViolation('read-only retention cannot execute compression')
        if not isinstance(candidate,CompressionCandidate):
            raise ValueError('an existing CompressionCandidate is required')
        materializations = {}
        for name,value,kind in (('srg',srg_materialization,SRGSuccessorMaterialization),
                                ('world',world_materialization,WorldDiagnosticSuccessorMaterialization)):
            if value is not None:
                if not isinstance(value,kind):
                    raise ValueError('unknown native materialization type')
                materializations[name] = value.intent()
        path = self.plans/(self._key(idempotency_key)+'.json')
        if path.exists():
            plan = self._read_plan(path)
            if plan['candidate'] != asdict(candidate) or plan['step'] != step or plan['binding']['export_ordinal'] != export_ordinal:
                raise SubstrateIdempotencyConflict('compression operation replay differs')
            if materializations and materializations != plan['materializations']:
                raise SubstrateIdempotencyConflict('compression materialization replay differs')
        else:
            current = _current_memory(self.connection,self.source_namespace_id,candidate.eid)
            e1 = self.embeddings.read_current(current['object_id'],expected_dimension=self.dimension)
            if e1 is None or e1.source_revision_id != current['revision_id']:
                raise SubstrateInvariantViolation('compression requires current qualified vector')
            binding = NativeDeepBinding(core_id=self.core_id,source_namespace_id=self.source_namespace_id,
                object_id=current['object_id'],revision_id=current['revision_id'],representation_id=e1.representation_id,
                idempotency_namespace_id=self.idempotency_namespace_id,idempotency_key=idempotency_key,
                eid=candidate.eid,revision_ordinal=current['revision_ordinal'],dimension=self.dimension,export_ordinal=export_ordinal)
            effective_payload = dict(current['payload'])
            for materialization in (srg_materialization,world_materialization):
                if materialization is not None:
                    if not materialization.validates_predecessor(revision_id=current['revision_id'],revision_ordinal=current['revision_ordinal']):
                        raise StaleCompressionPlanError('compression live-state materialization is stale')
                    effective_payload.update(materialization.payload_contribution())
            plan = dict(schema='torment.native-compression-operation/1',binding=binding.payload(),
                candidate=asdict(candidate),step=step,source_payload=effective_payload,e1_witness=e1.intent(),
                patch=executor_patch(candidate,effective_payload,step),materializations=materializations)
            content = _canonical(plan)
            publish_if_absent(path,content)
            if path.read_bytes() != content:
                raise SubstrateIdempotencyConflict('compression operation publication differs')
        if _test_stop_after == 'plan':
            raise RuntimeError('forced interruption after plan')
        return self._execute_plan(plan,on_source_committed=on_source_committed,_test_stop_after=_test_stop_after)

    def recover(self,idempotency_key,*,on_source_committed=None,_test_stop_after=None):
        if self.read_only:
            raise SubstrateInvariantViolation('read-only retention cannot recover writes')
        plan = self._read_plan(self.plans/(self._key(idempotency_key)+'.json'))
        return self._execute_plan(plan,on_source_committed=on_source_committed,_test_stop_after=_test_stop_after)

    def _execute_plan(self,plan,*,on_source_committed=None,_test_stop_after=None):
        req = self._request(plan)
        prior = self.connection.execute('SELECT 1 FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',
            (native_id_to_bytes(self.idempotency_namespace_id),_successor_subkey(req.idempotency_key,'SOURCE'))).fetchone()
        if prior is None:
            # Validate the frozen predecessor before exporting. An unrelated
            # later revision is not silently treated as our compression result.
            self.successors._prepare_source(req)
        else:
            self.successors.is_complete(req)  # verifies retry contract even if pending
        if req.patch.route == 'long_path':
            self.deep.export(CompressionCandidate(**plan['candidate']),self._witness(plan).float32_vector(),
                plan['source_payload'],step=plan['step'],binding=self._binding(plan),
                _test_stop_after=_test_stop_after if _test_stop_after in ('intent','prepared','published') else None)
        if _test_stop_after == 'export':
            raise RuntimeError('forced interruption after export')
        result = self.successors.publish_compression(req,
            on_source_committed=on_source_committed,
            _test_stop_after=_test_stop_after if _test_stop_after in ('source','pending','expectation','ready') else None)
        if not self.successors.is_complete(req):
            raise SubstrateInvariantViolation('compression operation did not complete')
        return result

    def recover_pending(self, *, on_source_committed=None, on_completed=None):
        """Finish durable plans in logical order, without deciding or rescoring."""
        if self.read_only:
            raise SubstrateInvariantViolation('read-only retention cannot recover writes')
        plans = [self._read_plan(path) for path in self.plans.glob('*.json')]
        plans.sort(key=lambda p:(p['step'],p['binding']['export_ordinal'],p['binding']['idempotency_key']))
        recovered=[]
        for plan in plans:
            request=self._request(plan)
            if self.successors.is_complete(request):
                if request.patch.route == 'long_path':
                    key=self._binding(plan).key
                    manifest=json.loads((self.deep.entries/(key+'.json')).read_bytes())
                    intent=json.loads((self.deep.intents/(key+'.json')).read_bytes())
                    self.deep._verify(manifest,intent)
                    if not self._deep_complete(intent):
                        raise SubstrateInvariantViolation('completed native compression has incomplete export')
                continue
            result=self._execute_plan(plan,on_source_committed=on_source_committed)
            if on_completed is not None:
                on_completed(plan,result)
            recovered.append(plan['binding']['idempotency_key'])
        return tuple(recovered)

    def close_checked(self):
        self.deep.close_checked()

    close = close_checked
