"""R21 distinguish qualified membership from bare EID coincidence and services."""
import numpy as np
from test_r21_lifecycle import setup,snapshot,save,DIM
from _motif_split_fixture import _database,_memory,_state,_create
from torment_service.substrate.motif_runtime_reader import NativeMotifRuntimeReader
from torment_service.substrate.motifs import NativeMotifService
from torment_service.compression import _find_motifs_path
from test_r21_lifecycle import bank,public

def test_legacy_two_private_owners(tmp_path):
    root,rt,cfg=setup(tmp_path,'legacy')
    try:
        rt.create_agent('workspace','second')
        a=rt.ingest('workspace','agent','First owner distinct observation.',domain_id='personal',step=1,scope='private',supplied_embedding=np.eye(DIM)[0].tolist())
        b=rt.ingest('workspace','second','Second owner distinct observation.',domain_id='personal',step=1,scope='private',supplied_embedding=np.eye(DIM)[1].tolist())
        reg=rt.get_workspace('workspace').motif_regs['personal']
        observations=dict(first=a,second=b,motifs={k:vars(v) for k,v in reg.motifs.items()},
            loaded_member_vectors={str(a['eid']):reg._member_embedding(a['eid'])},
            actual_registry_path=reg.path,compression_motifs_path=_find_motifs_path(rt,'agent','workspace'))
        save(tmp_path/'ownership.json',observations)
        assert a['eid']==b['eid']==1
        assert len(reg.motifs)==2
        assert all(m.members==[1] for m in reg.motifs.values())
        assert reg._member_embedding(1) is None
        assert observations['compression_motifs_path'] is None
    finally:rt.close()

def test_specialized_simultaneous_membership_is_real(tmp_path):
    values=_database(tmp_path)
    try:
        source=_memory(values,1)
        one=_create(values,source,state=_state(values,centroid=(1.,0.,0.)))
        two=_create(values,source,key='second-motif',state=_state(values,motif_id='motif_reflection_0002',centroid=(.6,.8,0.)))
        reader=NativeMotifRuntimeReader(values['connection'])
        rows=reader.list_runtime_motifs(motif_alias_namespace_id=values['motif_alias'],domain_id='reflection',semantic_scope_id=values['motif_scope'])
        before={r.read_model.runtime_motif_id:[str(m.member_object_id) for m in reader.list_ordered_current_motif_members(r.motif_object_id)] for r in rows}
        assert len(before)==2 and all(x==[str(source.object_id)] for x in before.values())
        from test_substrate_native_motifs import _merge
        result=_merge(values,key='qualified-service-merge')
        after=reader.list_runtime_motifs(motif_alias_namespace_id=values['motif_alias'],domain_id='reflection',semantic_scope_id=values['motif_scope'])
        assert len(after)==1
        assert [x.member_object_id for x in reader.list_ordered_current_motif_members(after[0].motif_object_id)]==[source.object_id]
        save(tmp_path/'specialized_membership.json',dict(source=str(source.object_id),before=before,merge=vars(result),after=[vars(x) for x in after]))
    finally:values['qualified'].close()

def test_legacy_shared_normal_split_and_restart(tmp_path):
    root,rt,cfg=setup(tmp_path,'legacy')
    def state():
        reg=rt.get_workspace('workspace').motif_regs['personal']
        return [dict(id=m.motif_id,members=list(m.members),centroid=list(m.centroid),strength=m.strength,stability=m.stability_score,radius=reg._motif_radius(m)) for m in reg.motifs.values()]
    rows=[];admitted=[]
    try:
        for step,v in enumerate(bank(),1):
            result=rt.ingest('workspace','agent',f'Shared related experience number {step}.',domain_id='personal',scope='shared',step=step,supplied_embedding=v.tolist())
            admitted.append(result['eid'])
            if step in (1,95,96,112):rows.append(dict(step=step,response=result,motifs=state()))
        before=state();rt.close();rt=public.create_public_runtime(root);rt.create_agent('workspace','agent');after=state()
        save(tmp_path/'shared_lifecycle.json',dict(trace=rows,before=before,after=after))
        assert after==before
        assert len(before)==2 and sum(len(x['members']) for x in before)==112
        assert all(sum(eid in x['members'] for x in before)==1 for eid in admitted)
        assert rows[2]['step']==96 and sorted(len(m['members']) for m in rows[2]['motifs'])==[48,48]
    finally:rt.close()

def test_supported_legacy_merge_after_normal_centroid_motion(tmp_path):
    import math,copy
    root,rt,cfg=setup(tmp_path,'legacy')
    angles=[0.,math.acos(.56)]+[math.acos(.56)]*30+[math.acos(.56)*(1-i/96) for i in range(1,97)]
    try:
        for step,angle in enumerate(angles,1):
            v=np.zeros(DIM);v[0]=math.cos(angle);v[1]=math.sin(angle)
            rt.ingest('workspace','agent',f'Shared converging experience {step}.',domain_id='personal',scope='shared',step=step,supplied_embedding=v.tolist())
        reg=rt.get_workspace('workspace').motif_regs['personal'];before=copy.deepcopy({k:vars(v) for k,v in reg.motifs.items()})
        suggestions=reg.suggest_merges() # original .93 gate, no override
        assert len(reg.motifs)==2 and len(suggestions)==1
        a,b=(reg.motifs[suggestions[0][k]] for k in ('a','b'));keep,drop=(a,b) if a.strength>=b.strength else (b,a)
        expected=(np.array(keep.centroid,dtype=np.float32)*max(1e-6,keep.strength)+np.array(drop.centroid,dtype=np.float32)*max(1e-6,drop.strength))/(max(1e-6,keep.strength)+max(1e-6,drop.strength))
        expected=expected/(np.linalg.norm(expected)+1e-12)
        expected_members=sorted(set(keep.members+drop.members));keep_id,drop_id=keep.motif_id,drop.motif_id
        result=rt.decide_motif_merge('workspace','personal',suggestions[0]['suggestion_id'],'approve',note='R21 supported manual qualification')
        after=copy.deepcopy({k:vars(v) for k,v in reg.motifs.items()})
        assert list(after)==[keep_id] and after[keep_id]['members']==expected_members
        assert np.array_equal(np.asarray(after[keep_id]['centroid'],dtype=np.float32),expected)
        assert after[keep_id]['stability_score']==before[keep_id]['stability_score']
        rt.close();rt=public.create_public_runtime(root);rt.create_agent('workspace','agent')
        restarted={k:vars(v) for k,v in rt.get_workspace('workspace').motif_regs['personal'].motifs.items()}
        save(tmp_path/'supported_merge.json',dict(before=before,suggestions=suggestions,result=result,keep=keep_id,drop=drop_id,after=after,restarted=restarted))
        assert restarted==after
    finally:rt.close()
