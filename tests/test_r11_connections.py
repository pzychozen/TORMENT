"""R11 original I4D/R21 engineering fixtures; no new character definitions."""
from pathlib import Path
from dataclasses import replace
import copy,json,math
import numpy as np
import pytest
from test_r21_lifecycle import setup,ingest,snapshot,save,DIM
from _native_character_measurement_fixture import _native_runtime,_enable_character
from torment_service.substrate.local_policy import local_request
from torment_service.substrate.native_public_ingest_executor import NativePublicIngestInterruption
from torment_service.ingest_orchestration import serialize_prepared_fabric_ingest,deserialize_prepared_fabric_ingest
from torment_service.roles import dominant_role,role_multipliers
from torment_service.substrate.native_derived_memory_runtime import NativeDerivedMemoryRuntime


def test_prepared_role_inputs_are_detached_and_survive_recovery(tmp_path,monkeypatch):
    root,rt,cfg=setup(tmp_path,'native');fabric=rt.cognition_fabric;prepared=[];seen=[]
    execute=rt._executor.execute;configuration=rt._executor._post_write_configuration
    def observe(p):
        prepared.append(p);value=configuration(p);seen.append(value.derived_runtime_template);return value
    monkeypatch.setattr(rt._executor,'_post_write_configuration',observe)
    v=np.eye(DIM,dtype=np.float32)[0]
    try:
      with local_request(root,'fast-solo'):
        def interrupt(request,**kw):return execute(request,_test_interrupt_after='PREPARED',**kw)
        monkeypatch.setattr(rt._executor,'execute',interrupt)
        with pytest.raises(NativePublicIngestInterruption):ingest(rt,1,v,key='r11-inputs',text='Simple short concise minimal observation.')
        monkeypatch.setattr(rt._executor,'execute',execute)
        original=fabric.role_store.load('workspace','agent');assert original.samples==1
        # An independent external-owner update after PREPARED. Use the original
        # update rule, no changed scores, thresholds or clock implementation.
        later=copy.deepcopy(original)
        for _ in range(4):fabric.role_store.update_from_text(later,'why meaning purpose reflect')
        fabric.role_store.save(later);assert dominant_role(later)=='reflector'
        result=ingest(rt,1,v,key='r11-inputs',text='Simple short concise minimal observation.')
        assert seen[0].role_multiplier==role_multipliers(dominant_role(original))
        assert seen[0].role_multiplier!=role_multipliers(dominant_role(later))
        assert fabric.role_store.load('workspace','agent').samples==5
        assert ingest(rt,1,v,key='r11-inputs',text='Simple short concise minimal observation.')==result
        assert len(seen)==1
        p=prepared[0];encoded=serialize_prepared_fabric_ingest(p)
        assert serialize_prepared_fabric_ingest(deserialize_prepared_fabric_ingest(encoded))==encoded
        with pytest.raises(TypeError):p.derived_role_multiplier['anchor_count_mult']=99
        old=serialize_prepared_fabric_ingest(replace(p,derived_role_multiplier=None,derived_seed_eids=None))
        assert 'derived_role_multiplier' not in old['facts'] and 'derived_seed_eids' not in old['facts']
        assert serialize_prepared_fabric_ingest(deserialize_prepared_fabric_ingest(old))==old
        old_cfg=configuration(deserialize_prepared_fabric_ingest(old))
        assert old_cfg.derived_runtime_template.role_multiplier=={} and old_cfg.derived_runtime_template.seed_eids==()
        save(tmp_path/'frozen_inputs.json',dict(prepared=encoded,old_receipt=old,original_roles=original.to_dict(),later_roles=later.to_dict(),config=dict(seen[0].role_multiplier)))
    finally:rt.close()


@pytest.mark.parametrize('boundary',['source','pending','expectation','ready','side_before','side_after'])
def test_anchor_public_recovery_finishes_original_child(tmp_path,monkeypatch,boundary):
    from test_r21_lifecycle import reopen
    from torment_service.substrate.derived_memory import NativeDerivedMemoryCreationService as Service,DerivedMemoryCreateKind as Kind
    root,rt,cfg=setup(tmp_path,'native');original=Service.create
    class Stop(BaseException):pass
    def put(i):
        v=np.zeros(DIM,dtype=np.float32);v[0]=.9;v[i]=math.sqrt(.19)
        return ingest(rt,i,v,key=f'r11-recovery-{i}',text=f'Simple short concise minimal observation {i}.')
    try:
      with local_request(root,'fast-solo'):
        for i in range(1,4):put(i)
        if boundary.startswith('side_'):
            side=rt._side_store;original_save=side.save_anchor_state
            def broken_save(**kw):
                if boundary=='side_after':original_save(**kw)
                raise Stop()
            monkeypatch.setattr(side,'save_anchor_state',broken_save)
        else:
            def broken(self,request,**kw):
                if request.operation_kind==Kind.IDENTITY_ANCHOR_CREATE:
                    try:original(self,request,_test_stop_after=boundary,**kw)
                    except RuntimeError as exc:raise Stop() from exc
                return original(self,request,**kw)
            monkeypatch.setattr(Service,'create',broken)
        with pytest.raises(Stop):put(4)
        monkeypatch.setattr(Service,'create',original)
        if boundary.startswith('side_'):monkeypatch.setattr(side,'save_anchor_state',original_save)
        rt.close();rt=reopen(root,cfg)
        interrupted=snapshot(rt,'native');result=put(4);completed=snapshot(rt,'native')
        anchors=[p['payload'] for p in completed['sources'].values() if p['payload'].get('type')=='identity_anchor']
        assert len(anchors)==1 and anchors[0]['anchor_member_count']==4
        assert anchors[0]['strength']==min(1.,.55+.08*4)
        assert rt._side_store.load_anchor_state(workspace_id='workspace',agent_id='agent')['motifs']
        assert put(4)==result and snapshot(rt,'native')==completed
        assert rt.cognition_fabric.role_store.load('workspace','agent').samples==4
        query=rt.query('workspace','agent','recurring theme',top_k=20)
        assert len([h for h in query['results'] if h.get('type')=='identity_anchor'])==1
        save(tmp_path/'recovery.json',dict(boundary=boundary,interrupted=interrupted,completed=completed,query=query))
    finally:rt.close()


def test_original_i4d_seed_relationship_reaches_anchor(tmp_path,monkeypatch):
    root,rt=_native_runtime(tmp_path,monkeypatch);captured=[];original=NativeDerivedMemoryRuntime.maybe_emit_identity_anchor
    def observe(self,context):
        result=original(self,context);captured.append(dict(seed_eids=self._config.seed_eids,role=dict(self._config.role_multiplier),result=result));return result
    monkeypatch.setattr(NativeDerivedMemoryRuntime,'maybe_emit_identity_anchor',observe)
    def put(step,vector,text):return rt.ingest('orchard','aria',text,domain_id='personal',scope='private',step=step,supplied_embedding=vector,public_mutation_key=f'r11-seed-{step}')
    try:
        first=put(1,[1.,0.,0.],'character seed geometry')
        seed=_enable_character(rt,seed_eid=first['eid'],seed_motif_id=first['motifs'][0])
        seed_path=Path(rt.cognition_fabric.character_store._seed_path('orchard',seed.seed_id));before=seed_path.read_bytes()
        for step,v in [(2,[.9,math.sqrt(.19),0]),(3,[.9,-math.sqrt(.19),0]),(4,[.9,0,math.sqrt(.19)])]:
            put(step,v,f'Simple short concise minimal observation {step}.')
        query=rt.query('orchard','aria','recurring theme',top_k=20)
        anchors=[h for h in query['results'] if h.get('type')=='identity_anchor']
        assert len(anchors)==1,query
        anchor=anchors[0];assert anchor['seed_overlap_count']==1 and anchor['seed_aligned'] is True
        assert first['eid'] in anchor['source_member_eids'] and anchor['anchor_member_count']==4
        assert anchor['strength']==min(1.,.55+.08*4) and anchor['canon'] is False and anchor['anchor_origin']=='derived'
        assert seed_path.read_bytes()==before
        state=rt.cognition_fabric.character_store.load_state('orchard','aria');assert state.drift_history
        assert all(x['seed_eids']==(first['eid'],) for x in captured[1:])
        save(tmp_path/'seed_relationship.json',dict(anchor=anchor,captured=captured,character=state.to_dict(),seed=json.loads(before)))
    finally:rt.close()
