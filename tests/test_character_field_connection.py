"""Current public ingestion -> scoped field -> Character state, no LLM."""
from dataclasses import asdict
from types import SimpleNamespace
import json
import numpy as np
from _native_character_measurement_fixture import _native_runtime,_enable_character,_request
from torment_service.public_runtime import close_public_runtime
from torment_service.substrate.connection import open_existing_native_core_connection
from torment_service.substrate.motif_runtime_reader import NativeMotifRuntimeReader
from torment_service.coherence_field import compute_coherence_field
from torment_service.character import CharacterState,CharacterSeed,measure_drift
from torment_service.motifs import MotifRegistry
from torment_service.motif_runtime import LegacyMotifRuntimeAdapter

FIELDS={'seed_basin_phi':'phi','seed_basin_kappa':'kappa','seed_basin_tension':'tension','seed_basin_role':'role'}

def test_native_public_formation_delivers_current_seed_field(tmp_path,monkeypatch):
    root,runtime=_native_runtime(tmp_path,monkeypatch)
    runtime.cognition_fabric._hivemind_enable=False
    try:
        first=runtime._executor.execute(_request('field-seed','I4D seed geometry',[1.,0.,0.],step=1))
        seed=_enable_character(runtime,seed_eid=first['eid'],seed_motif_id=first['motifs'][0])
        traces=[]
        for i,vector in enumerate(([.6,.8,0.],[.8,0.,.6]),start=2):
            req=_request('field-'+str(i),'I4D surrounding geometry '+str(i),vector,step=i)
            result=runtime._executor.execute(req)
            assert result['stored'] and not result.get('reinforced')
            scope=runtime._active_runtime().lookup_private('aria').fabric_routing_scope
            with open_existing_native_core_connection(runtime.native_owner.authority_facts.core_database_path) as opened:
                rows=NativeMotifRuntimeReader(opened.connection).project_coherence_field_rows(
                    motif_alias_namespace_id=scope.motif_alias_namespace_id,domain_id='personal',
                    semantic_scope_id=scope.runtime_scope.semantic_scope_id,expected_dimension=3)
            field=compute_coherence_field(rows);expected=next(x for x in field if x['motif_id']==seed.seed_motif_id)
            state=runtime.cognition_fabric.character_store.load_state('orchard','aria').to_dict()
            traces.append(dict(result=result,rows=rows,field=field,state=state,expected=expected))
            assert runtime._executor.execute(req)==result
            assert runtime.cognition_fabric.character_store.load_state('orchard','aria').to_dict()==state
        (tmp_path/'NATIVE_FIELD.json').write_text(json.dumps(traces,indent=2,default=str))
        assert abs(expected['phi'])>1e-5
        for name,key in FIELDS.items():assert state[name]==expected[key],(name,state[name],expected[key])
        reinforced=runtime._executor.execute(_request('field-repeat','I4D repeated encounter',[.8,0.,.6],step=4))
        assert reinforced['reinforced']
        assert runtime.cognition_fabric.character_store.load_state('orchard','aria').to_dict()==state
        query=runtime.query('orchard','aria','I4D surrounding geometry',top_k=8,explain=True)
        assert query['results'] and query['character_context']['seed_id']==seed.seed_id
        from torment_service.geometric_harvester import harvest_geometric_context
        actual_stance=asdict(harvest_geometric_context(character_state=state))
        old_stance=asdict(harvest_geometric_context(character_state={**state,'seed_basin_phi':0.,'seed_basin_role':'plateau'}))
        assert actual_stance['identity_lock']==old_stance['identity_lock']
        assert actual_stance['stability']==.66
        assert actual_stance['ambiguity_tolerance']==round((state['seed_basin_phi']+1)/2,4)
        assert actual_stance['ambiguity_tolerance']!=old_stance['ambiguity_tolerance']
        (tmp_path/'APPLICATION_CONSUMERS.json').write_text(json.dumps(dict(query=query,reinforced=reinforced,actual_stance=actual_stance,old_stance=old_stance),indent=2,default=str))
    finally:close_public_runtime(root)

def test_legacy_measurement_delivers_field_without_changing_drift_math(tmp_path):
    reg=MotifRegistry(str(tmp_path),'fixture','personal')
    vectors={1:np.array([1.,0.,0.],dtype=np.float32),2:np.array([.6,.8,0.],dtype=np.float32),3:np.array([.8,0.,.6],dtype=np.float32)}
    for eid,v in vectors.items():reg.attach_or_create(v,eid,'aria','Original geometry fixture')
    seed=CharacterSeed(seed_id='i4d-aria-v1',character_name='Aria',
        seed_text='Aria is patient and enduring. Aria remains carefully grounded.',seed_motif_id=next(iter(reg.motifs)),seed_eids=[1])
    graph=SimpleNamespace(entities={eid:SimpleNamespace(payload=dict(user_id='aria',born_step=eid,half_life=30.,strength=.7)) for eid in vectors},_emb_by_eid=vectors)
    kwargs=dict(graph=graph,motif_registry=reg,seed=seed,agent_id='aria',current_step=3,previous_state=None)
    fields=compute_coherence_field(LegacyMotifRuntimeAdapter(reg).project_coherence_field_rows())
    view=SimpleNamespace(last_result={'motifs':{r['motif_id']:r for r in fields}})
    supplied=measure_drift(**kwargs,coherence_field=view)
    actual=measure_drift(**kwargs,coherence_field=None)
    neutral=measure_drift(**kwargs,coherence_field=SimpleNamespace(last_result={}))
    (tmp_path/'LEGACY_FIELD.json').write_text(json.dumps(dict(actual=actual,supplied=supplied,neutral=neutral,field=fields),indent=2))
    for key in ('drift_score','drift_direction','distance_to_seed','core_count','derived_count','relational_count','situational_count','total_recent'):assert actual[key]==neutral[key]
    assert actual==supplied


def test_field_equations_independent_scalar_reference(tmp_path):
    """Independent two-point calculation; no field implementation in reference."""
    import math
    import pytest
    from torment_service.character import character_field_observation,assemble_character_context
    rows=[dict(motif_id='a',label='a',centroid=[1.,0.,0.],members=list(range(12)),strength=.8,stability_score=.9,radius=.1),
          dict(motif_id='b',label='b',centroid=[.6,.8,0.],members=[20,21,22],strength=.3,stability_score=.4,radius=.25)]
    density=[math.log(13)/math.log(129),math.log(4)/math.log(129)]
    mass=[.5*r['strength']+.3*d+.2*r['stability_score'] for r,d in zip(rows,density)]
    overlap=.6*(1-abs(mass[0]-mass[1]));imbalance=.6*(4-1)/11
    tension=[.42*r['radius']+.33*overlap+.15*imbalance for r in rows]
    phi=[.42*r['strength']+.26*d+.24*r['stability_score']-t for r,d,t in zip(rows,density,tension)]
    expected=[dict(phi=phi[0],kappa=phi[1]-phi[0],tension=tension[0],role='basin'),dict(phi=phi[1],kappa=phi[0]-phi[1],tension=tension[1],role='ridge')]
    actual=character_field_observation(rows).last_result['motifs']
    for mid,e in zip(('a','b'),expected):
        assert actual[mid]['role']==e['role']
        for k in ('phi','kappa','tension'):assert actual[mid][k]==pytest.approx(e[k],abs=2e-8)
    # Exercise the existing recommendation consumer without altering its text.
    seed=CharacterSeed('i4d-aria-v1','Aria','Aria is patient and enduring. Aria remains carefully grounded.')
    common=dict(graph=None,seed=seed,agent_id='aria',hits=[])
    basin=assemble_character_context(**common,drift_info={'seed_basin_role':'basin'})
    ridge=assemble_character_context(**common,drift_info={'seed_basin_role':'ridge'})
    assert len(ridge['recommendations'])==len(basin['recommendations'])+1
    (tmp_path/'SCALAR_FIELD_AND_CONTEXT.json').write_text(json.dumps(dict(rows=rows,expected=expected,actual=actual,basin_context=basin,ridge_context=ridge),indent=2))
