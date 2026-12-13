"""Actual cold-process R19 recovery with existing admission overrides."""
from pathlib import Path
import os,sys,json
import pytest
from _proposal_identity_fixture import setup,open_runtime,request,public,identity_path,proposals,local_request
from test_proposal_publication_recovery import call,plans,ledger,dump,raw_identity
from test_admission_overlay_compatibility import change_overlay
from torment_service.substrate.genesis_recovery import recover_active_native_genesis
from torment_service.substrate import native_general_proposal as gp
from torment_service.identity import IdentityStore

phase,parent,mode=sys.argv[1:];parent=Path(parent);home=parent/'root';q=request('original-e\u0301')
if phase=='prepare':
    home,cfg,_=setup(parent,mode=mode);rt=open_runtime(home,cfg,mode)
    change_overlay(home,rt,mode,write_threshold=1.0,write_band=.1)
    draws=[]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr('torment_service.fabric.random_chance',lambda p:draws.append(p) or True)
        patch.setattr(gp,'_stage',lambda stage,plan:(_ for _ in ()).throw(RuntimeError('cold registry cut')) if stage=='REGISTRY' else None)
        with pytest.raises(RuntimeError,match='cold registry cut'):call(home,rt,mode,q)
    assert len(draws)==1
    plan=plans(rt);rows=proposals(home);public.close_public_runtime(home)
    store=IdentityStore(str(home));identity=store.load('workspace','agent');identity.overlay.update(write_threshold=1.1,write_band=.2);store.save(identity)
    dump(parent,'prepared',dict(pid=os.getpid(),plans=plan,proposals=rows,draws=draws,identity=raw_identity(home)))
    os._exit(73)
with local_request(home,mode):
    cfg=public.PublicRuntimeConfiguration(recover_active_native_genesis(data_root=home).completion.qualified_deployment_profile)
rt=open_runtime(home,cfg,mode);before=json.loads((parent/'prepared.json').read_text())
try:
    with pytest.MonkeyPatch.context() as patch:
        def forbidden(*a,**kw):raise AssertionError('cold recovery repeated cognition/admission')
        patch.setattr(rt.cognition_fabric.kernel,'process',forbidden)
        patch.setattr('torment_service.fabric.random_chance',forbidden)
        result=call(home,rt,mode,q)
        receipts=ledger(rt);identity=identity_path(home).read_bytes()
        assert call(home,rt,mode,q)==result and ledger(rt)==receipts and identity_path(home).read_bytes()==identity
    assert result['proposal_id']==before['plans'][0]['proposal_id']
    assert plans(rt)==before['plans'] and proposals(home)==before['proposals']
    current=raw_identity(home);assert current['overlay']['write_threshold']==1.1 and current['overlay']['write_band']==.2
    assert current['overlay']['auto_propose_window_count']==1
    with local_request(home,mode):assert rt.query('workspace','agent','research observation')['results']
    dump(parent,phase,dict(pid=os.getpid(),result=result,identity=current,plans=plans(rt),proposals=proposals(home)))
finally:public.close_public_runtime(home)
