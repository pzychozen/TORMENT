"""Owner-qualified reflection observations, without Fabric.query or cognition.

Pinned native readers provide source/revision/vector eligibility and governance.
The namespace's established enumeration order supplies creation chronology;
reinforcement is not relabelled as a new occurrence. No new ranking equation.
"""
from copy import deepcopy
from dataclasses import asdict
import math


def select_sources(records, manual=None):
    if manual is not None:
        if (not isinstance(manual, (list, tuple)) or len(manual) > 8
                or any(type(eid) is not int for eid in manual)
                or len(set(manual)) != len(manual)):
            raise ValueError("Select at most eight distinct private EIDs")
        by_eid = {r['source']['eid']: r for r in records}
        if any(eid not in by_eid for eid in manual):
            raise ValueError("A selected source is not currently eligible")
        return [dict(deepcopy(by_eid[eid]), selection='manual') for eid in manual]
    ordered = sorted(records, key=lambda r: r['creation_order'])
    recent = [r for r in reversed(ordered) if r.get('type') == 'episode'][:4]
    recent_ids = {r['source']['object_id'] for r in recent}
    boundary = min((r['creation_order'] for r in recent), default=math.inf)
    older = sorted((r for r in ordered if r['source']['object_id'] not in recent_ids
                    and r['creation_order'] < boundary),
                   key=lambda r: (-r['strength'], r['creation_order']))[:4]
    return [dict(deepcopy(r), selection=kind) for kind, rows in
            (('recent', recent), ('older_strength', older)) for r in rows]


def collect(client, *, manual=None, focus=None):
    """One serial Solo inspection. Returned vectors never enter the live kernel."""
    from .reflection_adapter import _context
    from torment_service.governance import filter_llm_facing, SURFACE_LLM_CONTEXT
    from torment_service.coherence_field import CoherenceField, cosine
    from torment_service.motif_options import for_owner
    from torment_service.substrate.native_memory_runtime_access import NativePostWriteMemoryAccess
    from .reflection_adapter import verify_live_namespace

    context_result, mode, scope_identity = _context(client.context())
    if mode != 'adaptive':
        raise ValueError("Reflection requires an adaptive Solo home with retained experience")
    runtime, config = client.runtime, client.config
    owner, fabric = runtime.native_owner, runtime.cognition_fabric
    if str(owner.authority_facts.core_id) != scope_identity['home_instance_id']:
        raise ValueError("Reflection owner differs from the admitted home")
    embedder = fabric.kernel.embedder
    if focus is not None and (not isinstance(focus, str) or not focus.strip() or
                              len(focus.encode('utf-8')) > 4096):
        raise ValueError("Focus must be nonempty text of at most 4096 UTF-8 bytes")
    focus_vector = None if focus is None else embedder.embed(focus)
    records, vectors, fields, payloads = [], {}, [], {}
    motifs_enabled = for_owner(fabric, config['workspace'], config['agent']).memory
    with owner._query_operation(embedder=embedder, workspace_id=config['workspace']) as context:
        context._authorize_use()
        lane = context.private_lane(config['workspace'], config['agent'])
        vector = lane._runtime
        snapshot = vector._ensure_snapshot()
        if snapshot is None:
            raise RuntimeError("Current native vector qualification is unavailable")
        projected = vector._batch_project_current_rows(snapshot.rows)
        if projected is None:
            raise RuntimeError("Sources changed during reflection qualification")
        scope = lane._scope
        with scope.open_readers() as readers:
            connection = readers._qualified_connection.connection
            memory = NativePostWriteMemoryAccess(connection,
                legacy_source_namespace_id=scope.memory_runtime_scope.legacy_source_namespace_id,
                expected_dimension=scope.representation_lane.dimension)
            order = {r.eid: i for i, r in enumerate(memory.list_current())}
            if motifs_enabled:
                for domain in lane._motif_domain_ids:
                    native_motifs = readers.motifs.list_runtime_motifs_for_domain(
                        motif_alias_namespace_id=scope.fabric_routing_scope.motif_alias_namespace_id,
                        domain_id=domain, semantic_scope_id=scope.memory_runtime_scope.semantic_scope_id)
                    geometry = [dict(motif_id=m.read_model.runtime_motif_id, label=m.read_model.label,
                        centroid=list(m.read_model.centroid), strength=m.read_model.strength,
                        stability_score=m.read_model.stability_score, members=m.read_model.member_count,
                        radius=readers.motifs.motif_radius(m.motif_object_id,
                            expected_dimension=scope.representation_lane.dimension)) for m in native_motifs]
                    fields.extend(dict(row, domain_id=domain,
                        semantic_scope_id=str(scope.memory_runtime_scope.semantic_scope_id))
                        for row in CoherenceField(geometry).compute())
        memberships = lane._current_memberships() if motifs_enabled else {}
        for index, (row, native) in enumerate(zip(snapshot.rows, projected, strict=True)):
            payload = dict(native.payload)  # facade joins CURRENT structural governance (R20)
            if str(payload.get('user_id', '')) != config['agent']:
                continue
            if payload.get('memory_class') in {'baton', 'reference', 'environment', 'closure'}:
                continue
            if not filter_llm_facing([payload], surface=SURFACE_LLM_CONTEXT)['results']:
                continue
            for key, expected in (('workspace_id', config['workspace']), ('agent_id', config['agent']),
                                  ('scope', 'private'), ('eid', row.eid)):
                if key in payload and payload[key] != expected:
                    raise RuntimeError("Reflection source contradicts qualified ownership")
            strength = payload.get('strength')
            if type(strength) not in (int, float) or not math.isfinite(strength):
                raise ValueError("Existing source strength is unavailable")
            text = payload.get('summary') or payload.get('text')
            if not isinstance(text, str) or not text.strip():
                continue
            domain = config.get('private_domain','personal')
            if config.get('creator_hive') and payload.get('domain_id',domain) != domain:
                continue
            source = dict(scope_identity, scope='private', domain_id=domain, eid=row.eid,
                object_id=str(row.object_id), revision_id=str(row.object_revision_id),
                revision_ordinal=row.object_revision_ordinal, representation_id=str(row.representation_id),
                embedding_sha256=row.raw_representation_digest)
            records.append(dict(source=source, text=text, text_basis='current_native_summary',
                type=payload.get('type'), memory_class=payload.get('memory_class'), strength=strength,
                creation_order=order[row.eid], timestamp=payload.get('ts', payload.get('created_ts')),
                original_attribution=deepcopy(payload.get('chat_attribution')),
                generated_thought=(None if 'nornweave_reflection' not in payload else dict(
                    author=payload['nornweave_reflection']['character_name'], origin='internally_generated',
                    candidate_id=payload['nornweave_reflection']['candidate_id'],
                    thread_id=payload['nornweave_reflection']['thread_id'])),
                provenance_id=str(native.provenance_id), governance=deepcopy(payload.get('governance', {})),
                motifs=[{k: str(v) for k, v in asdict(m).items()}
                        for m in memberships.get(row.object_id, ())]))
            vectors[row.eid] = snapshot.matrix[index].copy()
            payloads[row.eid] = payload
        context._authorize_use()
    selected = select_sources(records, manual)
    for i, row in enumerate(selected, 1):
        row['label'] = 'R' + str(i)
    relationships = [dict(a=a['label'], b=b['label'], cosine=cosine(
        vectors[a['source']['eid']], vectors[b['source']['eid']]))
        for i, a in enumerate(selected) for b in selected[i + 1:]]
    focus_similarity = [] if focus_vector is None else [dict(label=r['label'],
        cosine=cosine(focus_vector, vectors[r['source']['eid']])) for r in selected]
    selected_motifs = {(m['domain_id'], m['motif_id']) for r in selected for m in r['motifs']}
    # All domain motifs participated in the existing field calculation; only
    # fields of selected memberships are delivered, with their neighbor facts.
    fields = [f for f in fields if (f['domain_id'], f['motif_id']) in selected_motifs]
    observation = (runtime.measure_character_drift(config['workspace'], config['agent'])
                   if config.get('character_enabled', True) else dict(status='disabled'))
    guidance = {}
    if config.get('character_enabled', True):
        from torment_service.character import assemble_character_context
        seed = fabric.character_store.load_seed(config['workspace'], context_result['identity']['seed_id'])
        if seed is not None:
            guidance = assemble_character_context(graph=None, seed=seed, agent_id=config['agent'],
                hits=[deepcopy(payloads[r['source']['eid']]) for r in selected],
                drift_info=observation, motif_memory_enabled=motifs_enabled)
    verify_live_namespace(runtime, 'reflection-inspection-release')
    return dict(schema='nornweave.solo-reflection-evidence/1', scope=scope_identity,
        authored_identity=deepcopy(context_result['identity']),
        saved_character_measurement=(deepcopy(context_result.get('experience_measurement')) if motifs_enabled
            else dict(status='not_supplied', reason='motif-disabled: use current read-only Character observation, not old active field diagnostics')),
        current_character_observation=deepcopy(observation), records=selected,
        character_guidance={key: deepcopy(guidance[key]) for key in
            ('seed_preamble', 'drift_summary', 'recommendations') if key in guidance},
        selection='manual' if manual is not None else 'four_recent_four_older_strength',
        eligible_count=len(records), chronology='native creation enumeration; recent episodes, older records before the earliest selected episode; reinforcement is not a new record',
        strength_basis='current stored strength; no decay blend or new threshold',
        motif_participation=motifs_enabled, motif_fields=fields,
        semantic_cosines=relationships, focus=focus, focus_cosines=focus_similarity,
        context_kind='read_only_observation; no kernel, SRG breathing, or admission')
