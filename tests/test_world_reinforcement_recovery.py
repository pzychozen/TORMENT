"""R25: historical creation ownership versus current reinforced memory truth."""
from dataclasses import replace
from uuid import UUID,uuid4
import json,sqlite3,time
import pytest
import numpy as np
from _proposal_identity_fixture import setup,open_runtime,request,identity_path,proposals,public
from test_proposal_publication_recovery import call,plans,ledger,raw_identity,dump,isolate_factory
from test_native_world_operation_recovery import snapshot
from torment_service.kernel.seed_entities import SeedWorld
from torment_service.substrate import native_general_proposal as gp,native_post_write_runtime as post
from torment_service.substrate.native_public_ingest_executor import NativePublicIngestInterruption
from torment_service.substrate.native_world_runtime import NativeWorldRuntime

@pytest.fixture(autouse=True)
def source_witness(tmp_path,monkeypatch):
    register=NativeWorldRuntime.register_fresh_created;records=[]
    def observed(self,**kw):
        try:
            current=self._reads.get_memory_by_eid(legacy_source_namespace_id=self._namespace,eid=kw['eid'])
            old=self._reads.get_memory_revision(legacy_source_namespace_id=self._namespace,eid=kw['eid'],revision_id=kw['memory_revision_id'])
            fields=lambda v:{k:str(getattr(v,k)) for k in ['object_id','revision_id','revision_ordinal','semantic_scope_id']}
            records.append(dict(kwargs=kw,current=fields(current),original=fields(old)))
        except Exception as error:
            # Instrumentation must not supply the production rejection.
            records.append(dict(kwargs=kw,observation_error=repr(error)))
        dump(tmp_path,'source_witness',records)
        return register(self,**kw)
    monkeypatch.setattr(NativeWorldRuntime,'register_fresh_created',observed)

@pytest.fixture
def world_steps(monkeypatch):
    calls=[];original=SeedWorld.step
    def measured(world):
        before=[(e,e.pos.copy(),e.vel.copy(),len(e.r_history)) for e in world.entities if e.alive]
        original(world)
        for e,pos,vel,n in before:
            np.testing.assert_array_equal(e.vel,(1-world.drag)*vel+world.drift)
            np.testing.assert_array_equal(e.pos,pos+world.dt*e.vel)
            assert len(e.r_history)==n+1
        calls.append(len(before))
    monkeypatch.setattr(SeedWorld,'step',measured)
    return calls

def source_history(rt,object_id):
    with sqlite3.connect(str(rt.native_owner.authority_facts.core_database_path)) as db:
        rows=db.execute('SELECT hex(object_revision_id),revision_ordinal,hex(effective_semantic_scope_id),payload_text FROM object_revisions WHERE object_id=? ORDER BY revision_ordinal',(UUID(object_id).bytes,)).fetchall()
        current=db.execute('SELECT hex(current_revision_id),current_revision_ordinal FROM objects WHERE object_id=?',(UUID(object_id).bytes,)).fetchone()
    return dict(revisions=rows,current=current)

def cut_first(home,rt,mode,kind,monkeypatch,q):
    with monkeypatch.context() as patch:
        if kind=='POST_WRITE':
            execute=rt._executor.execute
            patch.setattr(rt._executor,'execute',lambda req:execute(req,_test_interrupt_after='POST_WRITE'))
            expected=NativePublicIngestInterruption
        elif kind=='BEFORE_WORLD':
            original=post.namespace_boundary
            def boundary(name):
                original(name)
                if name=='consumer-world':raise RuntimeError('R25 cut')
            patch.setattr(post,'namespace_boundary',boundary);expected=RuntimeError
        else:
            patch.setattr(gp,'_stage',lambda name,p:(_ for _ in ()).throw(RuntimeError('R25 cut')) if name=='REGISTRY' else None);expected=RuntimeError
        with pytest.raises(expected):call(home,rt,mode,q)

def wait_gap(rt):
    existing=plans(rt)
    if existing:
        remaining=existing[0]['after'].get('auto_propose_last_ts',0)+5-time.time()
        if remaining>0:time.sleep(remaining+.03)

@pytest.mark.parametrize('mode,kind',[('standard','REGISTRY'),('standard','BEFORE_WORLD'),('standard','POST_WRITE'),('fast-solo','POST_WRITE')])
def test_live_interleaving_retains_reinforcement_and_world(tmp_path,monkeypatch,world_steps,mode,kind):
    home,cfg,_=setup(tmp_path,mode=mode);rt=open_runtime(home,cfg,mode);q=request('original-e\u0301')
    try:
        cut_first(home,rt,mode,kind,monkeypatch,q)
        first=snapshot(rt.native_owner);object_id=first[0]['object_id'];creation=source_history(rt,object_id)
        wait_gap(rt)
        second=call(home,rt,mode,request('independent-e\u0301'))
        assert second['reinforced'] and second['eid']==0
        evolved=snapshot(rt.native_owner);durable=source_history(rt,object_id)
        assert durable['revisions'][:len(creation['revisions'])]==creation['revisions'] and len(durable['revisions'])>len(creation['revisions'])
        before_calls=len(world_steps);before_rows=proposals(home);before_identity=identity_path(home).read_bytes()
        recovered=call(home,rt,mode,q);after=snapshot(rt.native_owner)
        assert source_history(rt,object_id)==durable
        if kind=='BEFORE_WORLD':
            assert len(world_steps)==before_calls+1
            assert len(after[0]['r'])==len(evolved[0]['r'])+1
        else:
            assert after==evolved and len(world_steps)==before_calls
            assert proposals(home)==before_rows and identity_path(home).read_bytes()==before_identity
        assert len(world_steps)==2
        state=snapshot(rt.native_owner);rows=ledger(rt);identity=identity_path(home).read_bytes()
        assert call(home,rt,mode,q)==recovered and call(home,rt,mode,request('independent-e\u0301'))==second
        assert snapshot(rt.native_owner)==state and len(world_steps)==2 and ledger(rt)==rows and identity_path(home).read_bytes()==identity
        # A third genuine experience with identical step/content remains real.
        third=call(home,rt,mode,request('third'))
        assert third['reinforced'] and len(world_steps)==3
        dump(tmp_path,'R25_live',dict(mode=mode,kind=kind,first=first,evolved=evolved,recovered=after,creation=creation,durable=durable,answers=[recovered,second,third],proposals=proposals(home),identity=raw_identity(home)))
    finally:public.close_public_runtime(home)

@pytest.mark.parametrize('mode',['standard','fast-solo'])
def test_actual_process_restart_and_completed_replay(tmp_path,mode):
    import os,sys,subprocess
    from pathlib import Path
    import torment_service
    helper=Path(__file__).with_name('_world_reinforcement_restart.py')
    env=dict(os.environ,PYTHONPATH=os.pathsep.join([str(Path(torment_service.__file__).parents[1]),str(helper.parent)]),PYTHONDONTWRITEBYTECODE='1')
    for phase,expected in [('prepare',73),('recover',0),('replay',0)]:
        child=subprocess.run([sys.executable,str(helper),phase,str(tmp_path),mode],env=env,capture_output=True,text=True,timeout=180)
        (tmp_path/(phase+'.stdout.txt')).write_text(child.stdout)
        (tmp_path/(phase+'.stderr.txt')).write_text(child.stderr)
        assert child.returncode==expected,child.stdout+'\n'+child.stderr
    pids=[json.loads((tmp_path/(phase+'.json')).read_text())['pid'] for phase in ['prepared','recover','replay']]
    assert len(set(pids))==3 and os.getpid() not in pids

@pytest.mark.parametrize('finished',[True,False])
def test_classification_interleaving_keeps_existing_revision_contract(tmp_path,monkeypatch,world_steps,finished):
    from torment_service.substrate import native_world_runtime as world_module
    home,cfg,_=setup(tmp_path);rt=open_runtime(home,cfg);q=dict(request('first'),step=50)
    try:
        if finished:
            cut_first(home,rt,'standard','POST_WRITE',monkeypatch,q)
        else:
            boundary=world_module.namespace_boundary
            class HardStop(BaseException):pass
            with monkeypatch.context() as patch:
                def cut(name):
                    boundary(name)
                    if name=='world-classification':raise HardStop('R25 classification cut')
                patch.setattr(world_module,'namespace_boundary',cut)
                with pytest.raises(HardStop,match='R25 classification cut'):call(home,rt,'standard',q)
        first=snapshot(rt.native_owner)
        second=call(home,rt,'standard',request('second'))
        assert second['reinforced'] and len(world_steps)==2
        evolved=snapshot(rt.native_owner);durable=source_history(rt,evolved[0]['object_id'])
        if finished:
            call(home,rt,'standard',q)
            assert first[0]['diagnostic'] is not None
        else:
            # Observe the original fail-soft application boundary, do not turn
            # its rejected diagnostic into a successful classification.
            advance=NativeWorldRuntime._advance_for_post_write;errors=[]
            def observe(self,**kwargs):
                try:return advance(self,**kwargs)
                except Exception as error:
                    errors.append(str(error));raise
            with monkeypatch.context() as patch:
                patch.setattr(NativeWorldRuntime,'_advance_for_post_write',observe)
                completed=call(home,rt,'standard',q)
            assert errors==['unfinished world classification source changed']
            assert evolved[0]['diagnostic'] is None
            dump(tmp_path,'retained_classification_limit',dict(errors=errors,completed=completed,first=first,evolved=evolved))
        assert snapshot(rt.native_owner)==evolved and len(world_steps)==2
        assert source_history(rt,evolved[0]['object_id'])==durable
        dump(tmp_path,'classification',dict(finished=finished,first=first,evolved=evolved))
    finally:public.close_public_runtime(home)

@pytest.mark.parametrize('bad',['object','revision','ordinal','eid','route-key','route-revision'])
def test_recovery_rejects_unqualified_source(tmp_path,monkeypatch,world_steps,bad):
    home,cfg,_=setup(tmp_path);rt=open_runtime(home,cfg);q=request('first')
    try:
        cut_first(home,rt,'standard','POST_WRITE',monkeypatch,q)
        second=call(home,rt,'standard',request('second'))
        before=snapshot(rt.native_owner);durable=source_history(rt,before[0]['object_id']);count=len(world_steps)
        register=NativeWorldRuntime.register_fresh_created;validate=post.NativeFabricPostWriteAdapter._validate_context_and_route
        def wrong(self,**kwargs):
            if bad=='object':kwargs['memory_object_id']=uuid4()
            elif bad=='revision':kwargs['memory_revision_id']=uuid4()
            elif bad=='ordinal':kwargs['memory_revision_ordinal']+=1
            elif bad=='eid':kwargs['eid']=999
            return register(self,**kwargs)
        def wrong_route(self,connection,context,witness):
            if bad=='route-key':witness=replace(witness,native_operation_key='not-this-source')
            if bad=='route-revision':witness=replace(witness,route_result=replace(witness.route_result,memory_revision_id=UUID(before[0]['revision_id'])))
            return validate(self,connection,context,witness)
        with monkeypatch.context() as patch:
            patch.setattr(NativeWorldRuntime,'register_fresh_created',wrong)
            patch.setattr(post.NativeFabricPostWriteAdapter,'_validate_context_and_route',wrong_route)
            with pytest.raises(Exception):call(home,rt,'standard',q)
        assert snapshot(rt.native_owner)==before and len(world_steps)==count and source_history(rt,before[0]['object_id'])==durable
        call(home,rt,'standard',q)
        assert snapshot(rt.native_owner)==before and len(world_steps)==count
    finally:public.close_public_runtime(home)
