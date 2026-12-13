"""Original supported owner/application paths; accepted Researcher/Builder fixture."""
from copy import deepcopy
from dataclasses import asdict,replace
from pathlib import Path
import json,sqlite3,uuid
import numpy as np
import pytest
from test_original_numerical_continuity import continued,runtime,request
from torment_service.public_runtime import create_public_runtime,close_public_runtime
from torment_service.numerical_continuity import snapshot
from torment_service import collective_storage as collective,proposal_storage as proposals
from torment_service.proposals import ProposalRegistry

def states(rt):return {a:snapshot(rt.cognition_fabric,'repair_hive',a) for a in ('researcher','builder')}
def options(root,cfg):return dict(home=root,profile=cfg.effective_profile,workspace='repair_hive',confirm_offline=True)
def both(root,cfg):
    return collective.migrate(**options(root,cfg)),proposals.migrate(**options(root,cfg))

def test_migration_rollback_exact_values_and_new_runtime(continued,tmp_path):
    root,rt,cfg=continued
    first=rt.ingest(**request('researcher','before-migration'))
    field=rt.cognition_fabric._get_collective_field('repair_hive');packets=field.all_packets()
    reg=ProposalRegistry(str(root),'repair_hive','research')
    p=reg.prepare(agent_id='researcher',summary='e\u0301 and é',embedding=np.array([1.,-.123456789,0.]),mtype='belief',confidence=.12345678912345678,strength=.7654321098765432)
    p=replace(p,created_ts=100);reg.publish_prepared(p)
    q=replace(p,proposal_id=str(uuid.uuid4()),summary='independent');reg.publish_prepared(q);reg.mark(p.proposal_id,'approved','original e\u0301')
    original=reg.apply_events();saved=states(rt);raw=Path(reg.path).read_bytes();packet_raw=Path(field._packets_path).read_bytes()
    close_public_runtime(root)
    with pytest.raises(ValueError,match='confirm-offline'):collective.migrate(root,profile=cfg.effective_profile,workspace='repair_hive')
    def cut(name):
        if name=='BEFORE_COMMIT':raise RuntimeError('cut migration')
    with pytest.raises(RuntimeError,match='cut migration'):collective.migrate(**options(root,cfg),_boundary=cut)
    from torment_service.substrate.collective_sql import discover
    assert discover(root,'repair_hive') is None
    c,pback=both(root,cfg)
    assert reg.apply_events()==original and reg.list_pending()==[q]
    assert discover(root,'repair_hive').rows('PACKET')==packets
    assert collective.migrate(**options(root,cfg))['status']=='ALREADY_MIGRATED'
    proposals.rollback(pback['backup'],confirm_offline=True);collective.rollback(c['backup'],confirm_offline=True)
    assert reg.apply_events()==original and discover(root,'repair_hive') is None
    c,pback=both(root,cfg);rt=create_public_runtime(root,cfg)
    assert states(rt)==saved and rt.ingest(**request('researcher','before-migration'))==first
    assert states(rt)==saved
    second=rt.ingest(**request('builder','after-migration'));assert second['stored']
    assert states(rt)['researcher']==saved['researcher']
    field=rt.cognition_fabric._get_collective_field('repair_hive');assert len(field.all_packets())==2
    reg.mark(q.proposal_id,'rejected','later');reg.publish_prepared(p)
    assert reg.list_pending()==[] and reg.get_many([p.proposal_id])[p.proposal_id].status=='approved'
    with pytest.raises(Exception,match='different immutable'):reg.publish_prepared(replace(p,summary='changed'))
    assert Path(reg.path).read_bytes()==raw and Path(field._packets_path).read_bytes()==packet_raw
    saved=states(rt);close_public_runtime(root)
    with pytest.raises(ValueError,match='discard later'):proposals.rollback(pback['backup'],confirm_offline=True)
    proposals.export(root,tmp_path/'export',profile=cfg.effective_profile,workspace='repair_hive',confirm_offline=True)
    rt=create_public_runtime(root,cfg);assert states(rt)==saved
    assert rt.query('repair_hive','builder','copper signal')['results']

@pytest.mark.parametrize('cut',['SQL_PLAN','SQL_TRANSACTION','SQL_PUBLISHED','SQL_LIVE','SQL_COMPLETE'])
def test_collective_sql_exact_interruption_and_restart(continued,monkeypatch,cut):
    from torment_service.substrate import native_collective_sql_publication as publication
    root,rt,cfg=continued;close_public_runtime(root);both(root,cfg);rt=create_public_runtime(root,cfg)
    rt.ingest(**request('researcher','first'))
    q=request('builder','interrupted-e\u0301');plans=[]
    def stop(name,plan):
        if name==cut:plans.append(deepcopy(plan));raise RuntimeError('SQL interruption')
    with monkeypatch.context() as m:
        m.setattr(publication,'_stage',stop)
        with pytest.raises(RuntimeError,match='SQL interruption'):rt.ingest(**q)
    saved=states(rt)
    def never(*a,**kw):raise AssertionError('Repeated frozen cognition or decision')
    with monkeypatch.context() as m:
        m.setattr(rt._executor,'_prepare',never);m.setattr(publication.SqlCollectivePublication,'_plan',never)
        result=rt.ingest(**q);assert rt.ingest(**q)==result
    assert states(rt)==saved
    field=rt.cognition_fabric._get_collective_field('repair_hive')
    assert len(field.all_packets())==2 and len(field.recent_events())==1
    assert len(field._recent_embeddings)==2 and len(field._event_cooldowns)==1
    original=(field.all_packets(),field.recent_events());close_public_runtime(root)
    rt=create_public_runtime(root,cfg);assert states(rt)==saved and rt.ingest(**q)==result
    field=rt.cognition_fabric._get_collective_field('repair_hive')
    assert (field.all_packets(),field.recent_events())==original
    assert not field._recent_embeddings and not field._event_cooldowns
    assert rt.ingest(**request('builder','next',step=11,axis=1))['stored']

def test_migration_refuses_open_owner_and_unfinished_operation(continued,monkeypatch):
    root,rt,cfg=continued
    with pytest.raises(Exception):proposals.migrate(**options(root,cfg))
    original=rt._executor.execute
    with monkeypatch.context() as m:
        m.setattr(rt._executor,'execute',lambda r,**kw:original(r,_test_interrupt_after='PREPARED',**kw))
        with pytest.raises(Exception,match='interrupted'):rt.ingest(**request('researcher','pending'))
    close_public_runtime(root)
    for migration in (collective.migrate,proposals.migrate):
        with pytest.raises(ValueError,match='nfinished'):migration(**options(root,cfg))
    rt=create_public_runtime(root,cfg);assert rt.ingest(**request('researcher','pending'))['stored']

def test_legacy_rows_source_constraints_and_archive_writer_refusal(continued):
    from torment_service.substrate.collective_sql import discover
    root,rt,cfg=continued;rt.ingest(**request('researcher','qualified-source'))
    field=rt.cognition_fabric._get_collective_field('repair_hive');p=Path(field._packets_path)
    original=field.all_packets()[0];saved=states(rt);close_public_runtime(root)
    unknown=dict(original,packet_id='unresolved-old',agent_id='unknown-owner',future_field={'label':'e\u0301'})
    raw=p.read_bytes()+json.dumps(unknown,ensure_ascii=False).encode()+b'\n{malformed old line\n';p.write_bytes(raw)
    both(root,cfg);backend=discover(root,'repair_hive')
    assert backend.rows('PACKET')==[original,unknown]
    with backend.opened() as c:
        assert c.execute('SELECT COUNT(*) FROM hc_source').fetchone()[0]==1
        assert c.execute("SELECT source_id FROM hc_packet WHERE packet_id='unresolved-old'").fetchone()==(None,)
        source=c.execute('SELECT * FROM hc_source').fetchone()
        with pytest.raises(sqlite3.IntegrityError):c.execute('INSERT INTO hc_source VALUES (?,?,?,?,?,?)',(bytes(16),*source[1:]))
    p.write_bytes(raw+b'{}\n')
    with pytest.raises(Exception,match='archive changed'):create_public_runtime(root,cfg)
    p.write_bytes(raw);rt=create_public_runtime(root,cfg);assert states(rt)==saved
    assert rt.cognition_fabric._get_collective_field('repair_hive').all_packets()==[original,unknown]

@pytest.mark.parametrize('collective_sql',[False,True])
def test_original_collective_proposal_frozen_identity(continued,monkeypatch,collective_sql):
    import time
    from torment_service.substrate import native_collective_publication as filepub,native_collective_sql_publication as sqlpub
    root,rt,cfg=continued;close_public_runtime(root)
    if collective_sql:collective.migrate(**options(root,cfg))
    if collective_sql!='collective_only':proposals.migrate(**options(root,cfg))
    rt=create_public_runtime(root,cfg)
    u=np.eye(384,dtype=np.float32)[0];v=.9*u+np.sqrt(1-.9**2)*np.eye(384,dtype=np.float32)[1]
    def exp(a,k,s,vector):
        # Existing original F17 supplied-modulation fixture; no parameter tuning.
        return dict(request(a,k,step=s),supplied_embedding=vector.tolist(),tri_mod={'cycle_stage':2.,'identity_state':7.})
    for a,k,s,vector in [('researcher','a1',7,v),('builder','b1',9,v),('builder','b2',10,u)]:assert rt.ingest(**exp(a,k,s,vector))['stored']
    field=rt.cognition_fabric._get_collective_field('repair_hive')
    remaining=31-(time.time()-max(field._event_cooldowns.values()))
    if remaining>0:time.sleep(remaining)
    q=exp('researcher','proposal-e\u0301',11,u);plans=[]
    def stop(name,plan):
        if name==('AFTER_SQL_PROPOSAL' if collective_sql else 'AFTER_PROPOSAL'):
            plans.append(deepcopy(plan));raise RuntimeError('published cut')
    with monkeypatch.context() as m:
        m.setattr(sqlpub if collective_sql else filepub,'_stage',stop)
        with pytest.raises(RuntimeError,match='published cut'):rt.ingest(**q)
    saved=states(rt);reg=ProposalRegistry(str(root),'repair_hive','research');pid=plans[0]['proposal']['proposal_id']
    assert list(reg.apply_events())==[pid]
    close_public_runtime(root);rt=create_public_runtime(root,cfg)
    assert states(rt)==saved and rt.ingest(**q)['stored'] and states(rt)==saved
    assert list(reg.apply_events())==[pid]
    backend=reg.native_backend()
    if collective_sql=='collective_only':
        assert backend is None and Path(reg.path).exists()
        return
    assert backend is not None
    with backend.opened() as c:
        assert c.execute('SELECT COUNT(*) FROM pr_payload').fetchone()[0]==1
        if collective_sql:
            raw=c.execute('SELECT proposal_bytes FROM hc_publication WHERE proposal_bytes IS NOT NULL').fetchone()[0]
            assert set(json.loads(raw))=={'native_proposal_reference'}

def test_collective_sql_retains_file_proposal_compatibility(continued,monkeypatch):
    test_original_collective_proposal_frozen_identity(continued,monkeypatch,'collective_only')

