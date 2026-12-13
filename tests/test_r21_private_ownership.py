"""R21: real legacy public ingestion; existing 112-experience fixture/gates."""
import json
import numpy as np
import pytest
from test_r21_lifecycle import setup, bank, save

def add(rt, owner, step, vector, scope='private'):
    return rt.ingest('workspace', owner, f'Controlled related experience number {step}.',
                     domain_id='personal', scope=scope, step=step,
                     supplied_embedding=vector.tolist())

def geometry(reg):
    import copy
    return [dict(id=m.motif_id, members=list(m.members), sources=copy.deepcopy(getattr(m,'member_sources',None)),
                 centroid=list(m.centroid),strength=m.strength,stability=m.stability_score,
                 radius=reg._motif_radius(m)) for m in reg.motifs.values()]

def test_cold_process_ownership_compression_and_continuation(tmp_path):
    import subprocess,sys
    from pathlib import Path
    import torment_service
    script=Path(__file__).with_name('_r21_private_restart.py')
    runtime=Path(torment_service.__file__).resolve().parent.parent
    for phase in ('prepare','recover','continue'):
        result=subprocess.run([sys.executable,str(script),str(runtime),str(script.parent),str(tmp_path),phase],capture_output=True,text=True)
        (tmp_path/(phase+'.stdout')).write_text(result.stdout,encoding='utf-8')
        (tmp_path/(phase+'.stderr')).write_text(result.stderr,encoding='utf-8')
        assert result.returncode==0,result.stderr
    assert len({json.loads((tmp_path/(phase+'.json')).read_text())['pid'] for phase in ('prepare','recover','continue')})==3

def test_overlapping_membership_keeps_unbound_compression(tmp_path,monkeypatch):
    import copy
    from torment_service.compression import CompressionScorer
    root,rt,cfg=setup(tmp_path,'legacy',retention=True);calls=[]
    try:
        add(rt,'agent',1,bank()[0])
        reg=rt.get_workspace('workspace').motif_regs['personal'];m=next(iter(reg.motifs.values()))
        duplicate=copy.deepcopy(m);duplicate.motif_id='overlap';reg.motifs['overlap']=duplicate
        original=CompressionScorer.score
        def spy(self,node,step,field=None):
            if step==601:calls.append(dict(node=node,field=field))
            return original(self,node,step,field)
        monkeypatch.setattr(CompressionScorer,'score',spy)
        add(rt,'agent',601,np.eye(128,dtype=np.float32)[127])
        first=next(x for x in calls if x['node']['eid']==1)
        assert not first['node']['payload'].get('motif_id')
        assert m.member_sources==duplicate.member_sources
        save(tmp_path/'overlap.json',calls)
    finally:rt.close()

def test_supported_merge_preserves_independent_equal_eids(tmp_path):
    import math,copy
    from torment_service.motif_decision import _unit
    root,rt,cfg=setup(tmp_path,'legacy')
    try:
        eye=np.eye(128,dtype=np.float32);theta=math.acos(.56)
        first=add(rt,'agent',1,eye[0])
        second=add(rt,'second',2,.56*eye[0]+math.sin(theta)*eye[1])
        assert first['eid']==second['eid']
        angles=[theta]*28+[theta*(1-i/96) for i in range(1,97)]
        for i,angle in enumerate(angles):
            # Distinct orthogonal evidence stays below the existing duplicate
            # gate; no production gate is changed to force accumulation.
            vector=math.sqrt(1-.5**2)*(math.cos(angle)*eye[0]+math.sin(angle)*eye[1])+.5*eye[i+2]
            result=add(rt,'second',i+3,vector)
            assert result['stored'] and not result.get('reinforced')
        reg=rt.get_workspace('workspace').motif_regs['personal']
        suggestions=reg.suggest_merges()  # unchanged .93 gate
        assert len(reg.motifs)==2 and len(suggestions)==1
        a,b=(reg.motifs[suggestions[0][k]] for k in ('a','b'))
        keep,drop=(a,b) if a.strength>=b.strength else (b,a)
        expected=_unit((np.asarray(keep.centroid,dtype=np.float32)*max(1e-6,keep.strength)+np.asarray(drop.centroid,dtype=np.float32)*max(1e-6,drop.strength))/(max(1e-6,keep.strength)+max(1e-6,drop.strength)))
        before=geometry(reg);stability=keep.stability_score
        identities={(r['scope'],r['qualifier'],r['eid']) for m in reg.motifs.values() for r in m.member_sources}
        result=rt.decide_motif_merge('workspace','personal',suggestions[0]['suggestion_id'],'approve',note='Existing R21 manual merge qualification, source ownership only')
        remaining=next(iter(reg.motifs.values()))
        assert np.array_equal(np.asarray(remaining.centroid,dtype=np.float32),expected)
        assert remaining.stability_score==stability
        assert {(r['scope'],r['qualifier'],r['eid']) for r in remaining.member_sources}==identities
        assert ('private','agent',1) in identities and ('private','second',1) in identities
        assert remaining.members.count(1)==2
        after=geometry(reg);rt.close()
        from test_r21_lifecycle import reopen
        rt=reopen(root,cfg);assert geometry(rt.get_workspace('workspace').motif_regs['personal'])==after
        save(tmp_path/'merge.json',dict(before=before,after=after,result=result))
    finally:rt.close()

def test_private_vectors_do_not_use_equal_shared_eid(tmp_path):
    root,rt,cfg=setup(tmp_path,'legacy')
    try:
        a=add(rt,'agent',1,bank()[0]); b=add(rt,'second',1,bank()[1])
        assert a['stored'] and b['stored'] and a['eid']==b['eid']
        reg=rt.get_workspace('workspace').motif_regs['personal']
        before=geometry(reg);save(tmp_path/'before_shared.json',before)
        assert any(m['radius']>0 for m in before), 'private vectors are missing'
        from torment_service.motif_decision import _unit
        for motif in reg.motifs.values():
            for index,ref in enumerate(motif.member_sources):
                expected=bank()[0 if ref['qualifier']=='agent' else 1]
                assert np.array_equal(reg._member_vector(motif,index),_unit(expected))
        other=add(rt,'agent',3,np.eye(128,dtype=np.float32)[127],scope='shared')
        assert other['eid']==a['eid']
        after=geometry(reg);save(tmp_path/'after_shared.json',after)
        assert [m['radius'] for m in after[:len(before)]]==[m['radius'] for m in before]
    finally:rt.close()

def test_actual_private_compression_uses_current_child(tmp_path,monkeypatch):
    from dataclasses import asdict
    from torment_service.compression import CompressionScorer
    from test_r21_compression import independent
    from test_r21_lifecycle import plain,reopen
    root,rt,cfg=setup(tmp_path,'legacy',retention=True)
    calls=[]; original=CompressionScorer.score
    def spy(self,node,current_step,coherence_field=None):
        candidate=original(self,node,current_step,coherence_field)
        if current_step==601:
            calls.append(dict(node=plain(node),field=plain(coherence_field),
                              candidate=asdict(candidate) if candidate else None))
        return candidate
    monkeypatch.setattr(CompressionScorer,'score',spy)
    try:
        birth=None
        for step,v in enumerate(bank(),1):
            owner='agent' if step%2 else 'second'
            reply=add(rt,owner,step,v)
            if step==1:birth=reply['motifs'][0]
        reg=rt.get_workspace('workspace').motif_regs['personal']
        graph=rt.private_graphs[rt._agent_key('workspace','second')]
        current=reg.current_memberships(graph,scope='private',qualifier='second')[1]
        assert len(current)==1 and current[0]!=birth
        other=rt.private_graphs[rt._agent_key('workspace','agent')]
        before_other={k:dict(e.payload) for k,e in other.entities.items()}
        reply=add(rt,'second',601,np.eye(128,dtype=np.float32)[127])
        selected=next(x for x in calls if x['node']['eid']==1)
        assert selected['node']['payload']['motif_id']==current[0]
        field=next(x for x in selected['field'] if x['motif_id']==current[0])
        expected=independent(selected['node']['payload'],field)
        assert {k:selected['candidate'][k] for k in expected}==expected
        assert calls and rt._compression_executors[rt._agent_key('workspace','second')].history
        assert {k:dict(e.payload) for k,e in other.entities.items()}==before_other
        assert all('motif_id' not in e.payload for e in graph.entities.values())
        assert any(e.payload.get('compression_count',0)>0 or e.payload.get('compressed') for e in graph.entities.values())
        save(tmp_path/'compression.json',dict(reply=reply,birth=birth,current=current,calls=calls,
                                             sources={k:e.payload for k,e in graph.entities.items()}))
        before=geometry(reg);rt.close();rt=reopen(root,cfg)
        assert geometry(rt.get_workspace('workspace').motif_regs['personal'])==before
    finally:rt.close()

def test_unresolved_history_overlap_and_wrong_sources_are_not_inferred(tmp_path):
    import copy
    from test_r21_lifecycle import reopen
    root,rt,cfg=setup(tmp_path,'legacy')
    try:
        add(rt,'agent',1,bank()[0]);add(rt,'second',2,bank()[1])
        reg=rt.get_workspace('workspace').motif_regs['personal']
        graph=rt.private_graphs[rt._agent_key('workspace','agent')]
        m=next(iter(reg.motifs.values())); original=copy.deepcopy(m.member_sources)
        assert reg.current_memberships(graph,scope='private',qualifier='agent')[1]==[m.motif_id]
        # Genuinely overlapping relationship, NOT the second owner's equal EID.
        duplicate=copy.deepcopy(m);duplicate.motif_id='overlap';reg.motifs['overlap']=duplicate
        assert reg.current_memberships(graph,scope='private',qualifier='agent')[1]==[m.motif_id,'overlap']
        del reg.motifs['overlap']
        m.member_sources[0]['workspace_id']='other'
        assert reg._member_vector(m,0) is None
        assert 1 not in reg.current_memberships(graph,scope='private',qualifier='agent')
        m.member_sources=original
        p=graph.entities[1].payload;p['agent_id']='second'
        assert reg._member_vector(m,0) is None
        p['agent_id']='agent'
        # Simulate the historical schema, retaining its exact original entries.
        reg.save();raw=json.loads(open(reg.path,encoding='utf-8').read())
        for row in raw['motifs'].values():row.pop('member_sources')
        with open(reg.path,'w',encoding='utf-8') as stream:json.dump(raw,stream)
        rt.close();rt=reopen(root,cfg)
        reg=rt.get_workspace('workspace').motif_regs['personal'];m=next(iter(reg.motifs.values()))
        assert m.members==[1,1]
        assert all(reg._member_vector(m,i) is None for i in range(2))
        contents=open(reg.path,'rb').read();assert reg._maybe_split_motif(m.motif_id) is None
        assert open(reg.path,'rb').read()==contents
        save(tmp_path/'unresolved.json',dict(historical=raw,loaded=geometry(reg)))
    finally:rt.close()

def test_private_natural_split_and_restart(tmp_path):
    root,rt,cfg=setup(tmp_path,'legacy');trace=[]
    try:
        for i,v in enumerate(bank(),1):
            owner='agent' if i%2 else 'second'
            response=add(rt,owner,i,v)
            trace.append(dict(step=i,owner=owner,response=response,
                              motifs=geometry(rt.get_workspace('workspace').motif_regs['personal'])))
        save(tmp_path/'trace.json',trace)
        split=[x for x in trace if len(x['response'].get('motifs',[]))==2]
        assert split and split[0]['step']==96, 'original natural split did not execute'
        reg=rt.get_workspace('workspace').motif_regs['personal']
        before=geometry(reg)
        refs=[r for m in before for r in m['sources']]
        assert len(refs)==112
        assert len({(r['scope'],r['qualifier'],r['eid']) for r in refs})==112
        assert {r['qualifier'] for r in refs}=={'agent','second'}
        rt.close()
        from test_r21_lifecycle import reopen
        rt=reopen(root,cfg)
        # No private graph is opened to make this read succeed.
        after=geometry(rt.get_workspace('workspace').motif_regs['personal'])
        save(tmp_path/'restart.json',dict(before=before,after=after))
        assert after==before
        assert add(rt,'agent',113,np.eye(128,dtype=np.float32)[127])['stored']
    finally:rt.close()

