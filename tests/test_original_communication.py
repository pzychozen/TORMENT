"""Original generated reply boundary; provider/audio doubles are engineering only."""
from pathlib import Path
from types import SimpleNamespace
from copy import deepcopy
import json,ast
import pytest
from test_original_client_durability import clients,Transport
from voice_client.generated_communication import GeneratedCommunication
from voice_client.communication_config import validate


def test_hive_delivery_independent_of_native_retry(clients,tmp_path):
    ns=clients['hive'];t=Transport();calls=[];delivered=[]
    def provider(a,s,m):calls.append(a['agent_id']);return 'Complete generated reply. End remains retained.'
    c=ns['HiveClient'](transport=t,provider=provider,state_dir=str(tmp_path/'state'),
        deliver_reply=lambda text,owner,key:delivered.append((text,owner,key)))
    c.setup();t.fail=True
    assert not c.submit('Engineering utterance.')
    exact=deepcopy(t.writes[0]);assert len(delivered)==1
    assert json.loads(exact[1])['assistant_text']==delivered[0][0]
    c.close()
    c=ns['HiveClient'](transport=t,provider=lambda *a:pytest.fail('Reply regenerated'),state_dir=str(tmp_path/'state'),
        deliver_reply=lambda *a:pytest.fail('Already submitted playback repeated'))
    c.setup();t.fail=False
    try:
        assert c.retry() and t.writes[1]==exact and len(calls)==1
        assert c.switch('builder')
    finally:c.close()


def test_private_reflection_bypasses_ordinary_delivery(clients,tmp_path):
    ns=clients['hive'];shown=[];spoken=[]
    class ReflectionTransport(Transport):
        def post(self,path,payload,key=None):
            if path!='/agent/reflection':return super().post(path,payload,key)
            if payload['action']=='prepare':return dict(status='prepared',system_prompt='Internal fixture',messages=[])
            return dict(status='completed',candidate=dict(stop_reason='stop'))
    c=ns['HiveClient'](transport=ReflectionTransport(),state_dir=str(tmp_path),emit=shown.append,
        reflection_provider=lambda *a:dict(text='PRIVATE_BODY',stop_reason='stop'),deliver_reply=lambda *a:spoken.append(a))
    c.setup()
    try:assert c.reflect('run')
    finally:c.close()
    assert not spoken and 'PRIVATE_BODY' not in json.dumps(shown)


@pytest.mark.parametrize('text,voice',[(True,False),(False,True),(True,True)])
def test_selected_transport_preserves_outputs_and_events(tmp_path,text,voice):
    shown=[];events=[];instances=[]
    class Audio:
        def __init__(self,settings,**kw):self.settings=settings;self.kw=kw;self.closed=False;self.stopped=False;instances.append(self)
        def __enter__(self):return self
        def __exit__(self,*a):self.closed=True
        def deliver(self,value,owner,response_id):
            self.value=value;self.kw['event'](dict(event='generated',owner=owner,response_id=response_id))
            if self.settings['text_output']:self.kw['emit'](value)
        def interrupt(self):self.stopped=True
    options=SimpleNamespace(mode='text',communication_config=None,presentation_dir=None)
    with GeneratedCommunication(dict(text_output=text,voice_output=voice),options,receipt_directory=tmp_path,
            emit=shown.append,event=events.append,communication_factory=Audio) as a:
        a.deliver('Unchanged original','researcher','native-key','Researcher: ')
        assert a.command('/stop')
    assert instances[0].closed and instances[0].stopped
    assert instances[0].settings['voice_output']==voice and instances[0].value=='Unchanged original'
    assert shown==(['Researcher: Unchanged original'] if text else [])
    assert events==[dict(event='generated',owner='researcher',response_id='native-key')]
    assert 'Unchanged original' not in next(tmp_path.glob('*.jsonl')).read_text()


def test_manual_console_stop_does_not_wait_for_native_turn(tmp_path):
    options=SimpleNamespace(mode='voice',communication_config=None,presentation_dir=None)
    obj=GeneratedCommunication(dict(text_output=True,voice_output=False),options,receipt_directory=tmp_path)
    class Audio:
        stopped=False
        def interrupt(self):self.stopped=True
        def report(self,*a,**kw):raise AssertionError('Unexpected queue overrun')
    obj.audio=Audio()
    obj._console_submit('/stop')
    assert obj.audio.stopped and obj._commands.empty()
    obj._console_submit('/switch builder')
    assert obj.read('')=='/switch builder'


def test_saved_defaults_and_provider_calls_unchanged(clients):
    for kind in ('solo','hive'):
        ns=clients[kind];oldpath=Path(r'C:\TORMENT\diagnostics\FUNCTIONAL_22_ORIGINAL_REFLECTION_20261212\final_code2')/(kind+'_client.py')
        old={'__name__':'previous','__file__':str(oldpath)};exec(oldpath.read_text(encoding='utf-8'),old)
        cfg=ns['COMMUNICATION'] if kind=='solo' else ns['CONFIG']['communication']
        assert validate(cfg)['text_output'] and not validate(cfg)['voice_output']
        assert validate(cfg,voice_mode=True)['voice_output']
        if kind=='solo':assert ns['SYSTEM_PROMPT_TEMPLATE']==old['SYSTEM_PROMPT_TEMPLATE']
        names=['call_reflection_provider','call_provider'] if kind=='hive' else ['call_reflection_provider']
        newtree=ast.parse(Path(ns['__file__']).read_text(encoding='utf-8'));oldtree=ast.parse(oldpath.read_text(encoding='utf-8'))
        for name in names:
            def fn(tree):return ast.dump(next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name),include_attributes=False)
            assert fn(newtree)==fn(oldtree)
        if kind=='solo':
            def calls(tree):
                body=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_run_chat')
                return [ast.dump(n,include_attributes=False) for n in ast.walk(body) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='create']
            assert calls(newtree)==calls(oldtree)
