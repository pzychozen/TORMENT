"""Staged native deep export owner; existing DeepMemoryStore supplies the math.

Only atomically published, verified exports are visible. Preparation directories
are nonauthoritative residue. No legacy store or existing home is rewritten.
"""
from __future__ import annotations

import base64
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import shutil
from uuid import UUID, uuid4

import numpy as np

from torment_service.atomic_publication import publish_if_absent
from torment_service.compression import CompressionCandidate
from torment_service.deep_memory import DeepMemory, DeepMemoryStore
from torment_service.embedding_store import EmbeddingShardReader
from torment_service.substrate.errors import SubstrateIdempotencyConflict, SubstrateInvariantViolation


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


@dataclass(frozen=True)
class NativeDeepBinding:
    core_id: UUID
    source_namespace_id: UUID
    object_id: UUID
    revision_id: UUID
    representation_id: UUID
    idempotency_namespace_id: UUID
    idempotency_key: str
    eid: int
    revision_ordinal: int
    dimension: int
    export_ordinal: int

    def __post_init__(self):
        for name in ('core_id', 'source_namespace_id', 'object_id', 'revision_id',
                     'representation_id', 'idempotency_namespace_id'):
            if not isinstance(getattr(self, name), UUID):
                raise ValueError(name + ' must be a UUID')
        for name in ('eid', 'revision_ordinal', 'dimension', 'export_ordinal'):
            value = getattr(self, name)
            if type(value) is not int or value < (1 if name in ('dimension', 'revision_ordinal') else 0):
                raise ValueError('invalid ' + name)
        if not isinstance(self.idempotency_key, str) or not self.idempotency_key:
            raise ValueError('idempotency key is required')

    def payload(self):
        return {k: str(v) if isinstance(v, UUID) else v for k, v in asdict(self).items()}

    @property
    def key(self):
        return hashlib.sha256(_canonical([str(self.idempotency_namespace_id), self.idempotency_key])).hexdigest()


class _Readers:
    def __init__(self):
        self.readers = {}

    def load_one(self, ref):
        original_ref, vector = self.readers[ref['native_export']]
        if {k: v for k, v in ref.items() if k != 'native_export'} != original_ref:
            raise SubstrateInvariantViolation('native deep reference changed')
        return vector

    def close_checked(self):
        self.readers.clear()

    close = close_checked


class NativeDeepMemoryOwner(DeepMemoryStore):
    """A per-native-owner read view over completed, immutable legacy exports.

    Query, normalization, ranking, recall and statistics are inherited unchanged.
    Publication controls storage visibility, not memory selection or importance.
    """

    def __init__(self, base_dir, *, trusted_root, core_id, source_namespace_id, dimension,
                 completion_reader,read_only=False):
        root = Path(trusted_root).resolve(strict=True)
        self.base_dir = Path(base_dir).resolve()
        if self.base_dir == root or root not in self.base_dir.parents:
            raise ValueError('native deep store must be inside its trusted root')
        if not isinstance(core_id, UUID) or not isinstance(source_namespace_id, UUID):
            raise ValueError('native owner identifiers must be UUIDs')
        if type(dimension) is not int or dimension < 1:
            raise ValueError('native dimension must be positive')
        self.core_id, self.source_namespace_id, self.dim = core_id, source_namespace_id, dimension
        if not callable(completion_reader):
            raise ValueError('native completion reader is required')
        self.completion_reader = completion_reader
        self.read_only = read_only
        if read_only:
            if not self.base_dir.is_dir():
                raise SubstrateInvariantViolation('native deep directory is absent')
        else:
            self.base_dir.mkdir(parents=True, exist_ok=True)
        self.intents = self.base_dir / 'intents'
        self.entries = self.base_dir / 'entries'
        self.preparations = self.base_dir / 'preparations'
        for path in (self.intents, self.entries, self.preparations):
            if path.is_symlink():
                raise ValueError('native deep owner paths cannot be symlinks')
            if read_only:
                if not path.is_dir():
                    raise SubstrateInvariantViolation('native deep evidence directory is absent')
            else:
                path.mkdir(exist_ok=True)
        self._shard_writer = None
        self._shard_reader = _Readers()
        self._memories, self._eid_index = [], {}
        self._emb_mat = self._emb_eid_list = None
        self._visible = ()

    def _binding(self, binding):
        if not isinstance(binding, NativeDeepBinding):
            raise ValueError('explicit native source binding required')
        if (binding.core_id, binding.source_namespace_id, binding.dimension) != (
                self.core_id, self.source_namespace_id, self.dim):
            raise ValueError('deep export owner or dimension mismatch')

    def export(self, candidate, embedding, original_payload, *, step, binding=None, _test_stop_after=None):
        if self.read_only:
            raise SubstrateInvariantViolation('read-only native deep owner cannot export')
        self._binding(binding)
        if candidate.eid != binding.eid or candidate.route != 'long_path':
            raise ValueError('native deep export candidate does not match source')
        if embedding is None:
            raise ValueError('native deep export requires the exact admitted vector')
        vector = np.asarray(embedding)
        if vector.dtype != np.dtype('float32') or vector.shape != (self.dim,) or not np.isfinite(vector).all():
            raise ValueError('native deep vector must be exact finite FP32 at the admitted dimension')
        if type(step) is not int or step < 0:
            raise ValueError('native deep export step must be nonnegative integer')
        vector_bytes = vector.tobytes()
        intent = dict(schema='torment.native-deep-export/1', binding=binding.payload(),
                      candidate=asdict(candidate), source_payload=original_payload, step=step,
                      vector=base64.b64encode(vector_bytes).decode('ascii'))
        content = _canonical(intent)
        intent_path = self.intents / (binding.key + '.json')
        publish_if_absent(intent_path, content)
        if intent_path.is_symlink() or intent_path.read_bytes() != content:
            raise SubstrateIdempotencyConflict('native deep export intent differs')
        if _test_stop_after == 'intent':
            raise RuntimeError('forced interruption after intent')
        manifest_path = self.entries / (binding.key + '.json')
        preparation = None
        if not manifest_path.exists():
            preparation = self.preparations / uuid4().hex
            store = DeepMemoryStore(preparation, dim=self.dim, trusted_root=str(self.base_dir))
            try:
                record = store.export(candidate, vector, original_payload, step=step)
                if record.embedding_ref is None:
                    raise SubstrateInvariantViolation('deep export did not retain its vector')
            finally:
                store.close_checked()
            record_bytes = (preparation / 'memories.jsonl').read_bytes()
            reader = EmbeddingShardReader(str(preparation / 'embeddings'))
            try:
                retained_vector = reader.load_one(record.embedding_ref)
                if retained_vector is None or np.asarray(retained_vector).tobytes() != vector_bytes:
                    raise SubstrateInvariantViolation('deep export vector differs from native source')
            finally:
                reader.close_checked()
            manifest = dict(schema='torment.native-deep-completion/1', key=binding.key,
                            intent_sha256=hashlib.sha256(content).hexdigest(),
                            original_record=base64.b64encode(record_bytes).decode('ascii'),
                            vector_sha256=hashlib.sha256(vector_bytes).hexdigest(),
                            record_sha256=hashlib.sha256(record_bytes).hexdigest())
            # Validate after close/reopen, before making anything visible.
            self._verify(manifest, intent)
            for path in preparation.rglob('*'):
                if path.is_file():
                    with path.open('r+b') as handle:
                        os.fsync(handle.fileno())
            if _test_stop_after == 'prepared':
                raise RuntimeError('forced interruption after prepared')
            publish_if_absent(manifest_path, _canonical(manifest))
        manifest = json.loads(manifest_path.read_bytes())
        record = self._verify(manifest, intent)
        if _test_stop_after == 'published':
            raise RuntimeError('forced interruption after published')
        # Delete only this invocation's disposable preparation, after durable
        # artifact reopen and verification. Earlier interrupted residues are not
        # adopted or silently removed. No source/native/legacy evidence is here.
        if preparation is not None:
            resolved = preparation.resolve(strict=True)
            expected_parent = self.preparations.resolve(strict=True)
            if resolved.parent != expected_parent or preparation.is_symlink():
                raise SubstrateInvariantViolation('preparation cleanup escaped its exact owner')
            shutil.rmtree(resolved)
        self._ensure_loaded()
        return record

    def _verify(self, manifest, intent):
        if set(manifest) != {'schema', 'key', 'intent_sha256', 'original_record', 'vector_sha256', 'record_sha256'}:
            raise SubstrateInvariantViolation('invalid native deep manifest')
        if manifest['schema'] != 'torment.native-deep-completion/1':
            raise SubstrateInvariantViolation('unknown native deep manifest')
        binding = intent['binding']
        if (binding['core_id'], binding['source_namespace_id'], binding['dimension']) != (
                str(self.core_id), str(self.source_namespace_id), self.dim):
            raise SubstrateInvariantViolation('deep manifest belongs to another native owner')
        expected_key = hashlib.sha256(_canonical([binding['idempotency_namespace_id'], binding['idempotency_key']])).hexdigest()
        if manifest['key'] != expected_key or manifest['intent_sha256'] != hashlib.sha256(_canonical(intent)).hexdigest():
            raise SubstrateInvariantViolation('deep export intent binding changed')
        data = base64.b64decode(manifest['original_record'], validate=True)
        if hashlib.sha256(data).hexdigest() != manifest['record_sha256']:
            raise SubstrateInvariantViolation('deep export record changed')
        rows = data.splitlines()
        if len(rows) != 1:
            raise SubstrateInvariantViolation('native deep export must contain exactly one record')
        record = DeepMemory.from_dict(json.loads(rows[0]))
        candidate = intent['candidate']
        if (record.eid, record.born_step, record.compressed_step, record.summary,
                record.compression_score, record.original_motif_id, record.memory_class) != (
                binding['eid'], candidate['born_step'], intent['step'], candidate['summary'],
                candidate['score'], candidate['motif_id'], candidate['memory_class']):
            raise SubstrateInvariantViolation('deep export record differs from frozen candidate')
        vector_bytes = base64.b64decode(intent['vector'], validate=True)
        if len(vector_bytes) != 4 * self.dim or not np.isfinite(np.frombuffer(vector_bytes, dtype=np.float32)).all():
            raise SubstrateInvariantViolation('deep export vector unavailable or wrong dimension')
        if hashlib.sha256(vector_bytes).hexdigest() != manifest['vector_sha256']:
            raise SubstrateInvariantViolation('deep export vector differs from native source')
        if record.embedding_ref is None or record.embedding_ref.get('dim') != self.dim:
            raise SubstrateInvariantViolation('deep export reference dimension differs')
        return record

    def _ensure_loaded(self):
        paths = tuple(sorted(self.entries.glob('*.json')))
        # A durable export alone is insufficient: native successor completion is
        # read on every access, including after recovery without new file writes.
        complete = {}
        for path in paths:
            intent = json.loads((self.intents / path.name).read_bytes())
            complete[path.name] = self.completion_reader(intent)
            if type(complete[path.name]) is not bool:
                raise SubstrateInvariantViolation('native completion reader must return Boolean')
        signatures = tuple((p.name, hashlib.sha256(p.read_bytes()).hexdigest(), complete[p.name]) for p in paths)
        if signatures == self._visible:
            return
        records = []
        readers = _Readers()
        try:
            for path in paths:
                if path.is_symlink():
                    raise SubstrateInvariantViolation('deep completion cannot be a symlink')
                manifest = json.loads(path.read_bytes())
                intent_path = self.intents / path.name
                if intent_path.is_symlink():
                    raise SubstrateInvariantViolation('deep intent cannot be a symlink')
                intent = json.loads(intent_path.read_bytes())
                if manifest['key'] + '.json' != path.name:
                    raise SubstrateInvariantViolation('deep completion key changed')
                record = self._verify(manifest, intent)
                if not complete[path.name]:
                    continue
                binding = intent['binding']
                key = manifest['key']
                vector = np.frombuffer(base64.b64decode(intent['vector'],validate=True),dtype=np.float32)
                readers.readers[key] = (record.embedding_ref,vector)
                ref = dict(record.embedding_ref, native_export=key)
                metadata = dict(record.metadata, native_deep_binding=binding)
                records.append(((intent['step'], binding['export_ordinal'], key),
                                replace(record, embedding_ref=ref, metadata=metadata)))
        except BaseException:
            readers.close_checked()
            raise
        self._shard_reader.close_checked()
        self._shard_reader = readers
        self._memories = [record for _, record in sorted(records)]
        self._eid_index = {record.eid: i for i, record in enumerate(self._memories)}
        self._visible = signatures
        self._invalidate_emb_cache()

    def query(self, embedding, top_k=5, min_similarity=0.4):
        self._ensure_loaded()
        if np.asarray(embedding).shape != (self.dim,):
            raise ValueError('query dimension differs from admitted representation')
        return super().query(embedding, top_k=top_k, min_similarity=min_similarity)

