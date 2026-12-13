"""Actual creator output, exact client persistence; no simulated LLM evidence."""
from pathlib import Path
import json,subprocess
import pytest

C=Path(r'C:\TORMENT\diagnostics\FUNCTIONAL_19_ORIGINAL_CONTINUITY_20261212')

@pytest.fixture
def clients(tmp_path):
    subprocess.run(['node',str(C/'creator.js'),str(tmp_path/'exports')],check=True,capture_output=True)
    result={}
    for mode in ('solo','hive'):
        file=tmp_path/'exports'/(mode+'_client.py')
        ns={'__name__':'creator_test','__file__':str(file)}
        exec(compile(file.read_text(encoding='utf-8'),str(file),'exec'),ns)
        result[mode]=ns
    return result

class Transport:
    def __init__(self):self.writes=[];self.fail=False;self.archive_reads=[]
    def get(self,path):return dict(home_instance_id='qualified-test-core',host_step=0)
    def post(self,path,payload,key=None):
        if path.endswith('/query'):return {}
        if path.endswith('/archive'):
            self.archive_reads.append(payload)
            return dict(status='ready',passages=[])
        assert path=='/agent/chat/exchange'
        self.writes.append((path,json.dumps(payload,sort_keys=True),key))
        if self.fail:raise OSError('lost acknowledgement')
        return dict(memory_outcome=dict(status='completed',receipt_stage='COMPLETE',execution='completed',workspace_id=payload['workspace_id'],agent_id=payload['agent_id'],scope='private',domain_id=payload['domain_id'],original_effect='no_change',eid=None))

def test_broadcast_reply_restart_exact_retry(clients,tmp_path):
    ns=clients['hive'];ns['CONFIG']['mode']='broadcast';t=Transport();calls=[]
    def provider(a,s,m):calls.append(a['agent_id']);return 'Generated '+a['agent_id']
    c=ns['HiveClient'](transport=t,provider=provider,state_dir=str(tmp_path/'client'))
    c.setup();t.fail=True
    assert not c.submit('Discuss the retained observation.')
    exact=t.writes[0];c.close()
    c=ns['HiveClient'](transport=t,provider=provider,state_dir=str(tmp_path/'client'));c.setup();t.fail=False
    assert c.retry()
    assert t.writes[1]==exact and calls==['researcher','builder']
    assert [q['agent_id'] for q in t.archive_reads]==['researcher','builder']
    assert c.turn is None and len(c.history['researcher'])==2
    c.close()
    c=ns['HiveClient'](transport=t,provider=provider,state_dir=str(tmp_path/'client'));c.setup()
    assert c.turn is None and calls==['researcher','builder'];c.close()

def test_solo_outbox_owner_and_exact_reply(clients,tmp_path):
    cls=clients['solo']['SoloClientState'];binding=dict(home_instance_id='home-a',workspace_id='ws',mode='solo',client_owner='researcher',config={})
    state=dict(step=9,conversation=[dict(role='user',content='cafe\u0301')],pending=dict(user_text='cafe\u0301',assistant_text='Reply',summary='Summary',step=9,idempotency_key='key-e\u0301'),delivered=False)
    c=cls(str(tmp_path/'solo'),binding,state);c.save(state)
    with pytest.raises(Exception,match='Another client'):cls(str(tmp_path/'solo'),binding,state)
    c.close();c=cls(str(tmp_path/'solo'),binding,{**state,'pending':None});assert c.session==state;c.close()
    with pytest.raises(Exception,match='another home'):cls(str(tmp_path/'solo'),{**binding,'home_instance_id':'wrong'},state)
