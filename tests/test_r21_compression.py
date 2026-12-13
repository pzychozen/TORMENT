"""Natural field development and actual native event-consumer evidence."""
import copy, math
from dataclasses import asdict
import numpy as np
from test_r21_lifecycle import setup,ingest,snapshot,save,reopen,plain,DIM
from torment_service.coherence_field import compute_coherence_field
from torment_service.compression import CompressionScorer,CompressionRouter
from torment_service.substrate.local_policy import local_request
from test_r21_lifecycle import bank

def fields(state):
    return compute_coherence_field([dict(motif_id=m['id'],label=m['id'],centroid=m['centroid'],members=len(m['members']),strength=m['strength'],stability_score=m['stability'],radius=m['radius']) for m in state['motifs']])

def field_bank():
    a=np.eye(DIM,dtype=np.float32)[0];b=.56*a+math.sqrt(1-.56**2)*np.eye(DIM,dtype=np.float32)[1]
    seq=[a,b]
    for i in range(12):seq.append(.85*a+math.sqrt(1-.85**2)*np.eye(DIM,dtype=np.float32)[i+2])
    for i in range(28):seq.append(.85*b+math.sqrt(1-.85**2)*np.eye(DIM,dtype=np.float32)[i+14])
    return seq

def independent(payload,field,rounded=True):
    s=float(payload.get('strength',.5) or .5);r=int(payload.get('retrieval_count',0) or 0)
    role=field['role'];j=1-(.35*s+.35*min(1,math.log1p(r)/math.log(11))+.30*dict(basin=.6,ridge=.3,plateau=0)[role])
    z=.4*(1-min(1,abs(field['phi'])))+.3*(1-min(1,field['tension']))+.3*dict(basin=.2,ridge=.5,plateau=.8)[role]
    if max(int(payload.get('phase_duration_steps',0) or 0),int(payload.get('corridor_duration_steps',0) or 0))>=10:j=max(0,j-.15)
    sr=payload.get('srg') or {}
    if sr.get('heartbeat_class')=='A':j*=.85
    if float(sr.get('R',0) or 0)>.15:j*=1-.10*min(1,float(sr['R'])/.176)
    score=.6*j+.4*z
    from torment_service.compression import derive_retention_tier
    tier=derive_retention_tier(payload)
    score=score*dict(relational=.85,identity=.70,echo=1.15,tool_result=1.10).get(tier,1)
    if tier in ('echo','tool_result'):score=min(1,score)
    raw=dict(j_score=j,z_score=z,score=score)
    return {k:round(v,4) for k,v in raw.items()} if rounded else raw

def test_natural_field_and_compression(tmp_path,monkeypatch):
    root,rt,cfg=setup(tmp_path,'native',retention=True);seq=field_bank();save(tmp_path/'frozen_field_vectors.json',seq)
    calls=[];original=CompressionScorer.score
    def spy(self,node,current_step,coherence_field=None):
        result=original(self,node,current_step,coherence_field)
        if current_step==601:calls.append(dict(node=plain(node),field=plain(coherence_field),candidate=asdict(result) if result else None))
        return result
    monkeypatch.setattr(CompressionScorer,'score',spy)
    trace=[]
    with local_request(root,'fast-solo'):
        try:
            for step,v in enumerate(seq,1):
                response=ingest(rt,step,v)
                if step in (1,2,14,42):
                    state=snapshot(rt,'native');trace.append(dict(step=step,response=response,state=state,field=fields(state)));save(tmp_path/'field_trace.json',trace)
            before=snapshot(rt,'native')
            trigger=ingest(rt,601,np.eye(DIM,dtype=np.float32)[127])
            after=snapshot(rt,'native')
            save(tmp_path/'compression.json',dict(before=before,trigger=trigger,after=after,scorer_calls=calls))
            assert calls,'The actual public post-write route must execute its compression scorer.'
            # The initial failure is retained; this assertion becomes the
            # connection regression once supported lifecycle evidence permits repair.
            ordinary=next(x for x in calls if x['node']['eid']==0)
            assert ordinary['node']['payload'].get('motif_id'),'R21 omitted current motif identity'
            f=next(x for x in ordinary['field'] if x['motif_id']==ordinary['node']['payload']['motif_id'])
            expected=independent(ordinary['node']['payload'],f)
            assert {k:ordinary['candidate'][k] for k in expected}==expected
            assert 'motif_id' not in after['sources']['0']['payload'],'Projection must not rewrite original source'
        finally:rt.close()

def test_post_split_compression(tmp_path,monkeypatch):
    root,rt,cfg=setup(tmp_path,'native',retention=True);seq=bank();save(tmp_path/'frozen_split_vectors.json',seq)
    calls=[];original=CompressionScorer.score
    def spy(self,node,current_step,coherence_field=None):
        result=original(self,node,current_step,coherence_field)
        if current_step==601:calls.append(dict(node=plain(node),field=plain(coherence_field),candidate=asdict(result) if result else None))
        return result
    monkeypatch.setattr(CompressionScorer,'score',spy)
    with local_request(root,'fast-solo'):
        try:
            birth=None
            for step,v in enumerate(seq,1):
                response=ingest(rt,step,v)
                if step==1:birth=response['motifs'][0]
                if step in (95,96,112):save(tmp_path/f'split_{step}.json',dict(response=response,state=snapshot(rt,'native')))
            before=snapshot(rt,'native');current=next(m['id'] for m in before['motifs'] if 0 in m['members'])
            assert current!=birth
            response=ingest(rt,601,np.eye(DIM,dtype=np.float32)[127])
            after=snapshot(rt,'native')
            save(tmp_path/'split_compression.json',dict(birth=birth,current=current,response=response,before=before,after=after,scorer_calls=calls))
            ordinary=next(x for x in calls if x['node']['eid']==0)
            assert ordinary['node']['payload']['motif_id']==current
            field=next(x for x in ordinary['field'] if x['motif_id']==current)
            assert {k:ordinary['candidate'][k] for k in independent(ordinary['node']['payload'],field)}==independent(ordinary['node']['payload'],field)
            assert 'motif_id' not in after['sources']['0']['payload']
            plans=list((root/'workspaces/workspace/agents/agent/native_retention/plans').glob('*.json'))
            assert plans,'Actual event must publish compression plans'
            save(tmp_path/'published_plans.json',[__import__('json').loads(p.read_text()) for p in plans])
        finally:rt.close()
