"""Execute actual generated clients with stubbed SDK/network; never claim storage."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[1]
TEXT='The delivered unfinished sentence, and'

def generate(tmp_path,llm,mode):
    fixture='forge_solo_fixture.cjs' if mode=='solo' else 'forge_hivemind_fixture.cjs'
    result=subprocess.run(['node',str(ROOT/'scripts'/fixture)],input=json.dumps(dict(dataRoot=str(tmp_path/'unused'),llm=llm,interaction=mode,
        fields={'other-model':'fixture-model','other-url':'http://localhost:4444/v1'})),
        capture_output=True,text=True,encoding='utf-8',check=True)
    value=json.loads(result.stdout);assert not value['alerts'],value['alerts']
    source=value['outputs']['out-loop-python']
    (tmp_path/'generated_client.py').write_text(source,encoding='utf-8')
    namespace={'__name__':'fixture_generated_client'}
    exec(compile(source,str(tmp_path/'generated_client.py'),'exec'),namespace)
    return namespace

def sdk(monkeypatch,llm):
    calls=[]
    def create(**kwargs):
        calls.append(deepcopy(kwargs))
        return SimpleNamespace(content=[SimpleNamespace(type='text',text=TEXT)],stop_reason='max_tokens',
            choices=[SimpleNamespace(message=SimpleNamespace(content=TEXT),finish_reason='length')])
    instance=SimpleNamespace(messages=SimpleNamespace(create=create),chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setitem(sys.modules,'anthropic',SimpleNamespace(Anthropic=lambda **kw:instance))
    monkeypatch.setitem(sys.modules,'openai',SimpleNamespace(OpenAI=lambda **kw:instance))
    return calls

@pytest.mark.parametrize('llm',['claude','openai','ollama','other'])
def test_generated_solo_partial_text_uses_existing_summary_and_exact_retry(tmp_path,monkeypatch,capsys,llm):
    calls=sdk(monkeypatch,llm);ns=generate(tmp_path,llm,'solo');writes=[]
    class Response:
        def raise_for_status(self):pass
        def json(self):return dict(stored=True,hits=[])
    def post(url,**kwargs):
        if url.endswith('/agent/ingest'):
            writes.append(deepcopy(kwargs))
            if len(writes)==1:
                shown=capsys.readouterr().out
                assert TEXT in shown and 'Reply reached the output limit.' in shown
            if len(writes)==1:raise OSError('simulated unknown outcome')
        return Response()
    monkeypatch.setattr(ns['requests'],'post',post)
    monkeypatch.setattr(ns['requests'],'get',lambda *a,**kw:Response())
    inputs=iter(['The exact user message.','/retry','quit'])
    ns['input']=lambda _:next(inputs)
    ns['main']()
    assert len(calls)==1 and len(writes)==2 and writes[0]==writes[1]
    assert writes[0]['json']['text']==ns['build_summary']('The exact user message.',TEXT)
    assert 'output limit' not in writes[0]['json']['text']
    assert writes[0]['headers']['Idempotency-Key']
    if llm=='claude':assert calls[0]['max_tokens']==1024
    else:assert 'max_tokens' not in calls[0]

@pytest.mark.parametrize('mode',['window','basic_hive','broadcast'])
@pytest.mark.parametrize('llm',['claude','openai','ollama','other'])
def test_generated_hive_partial_text_and_progress_keep_retry_identity(tmp_path,monkeypatch,capsys,llm,mode):
    calls=sdk(monkeypatch,llm);ns=generate(tmp_path,llm,mode);writes=[];events=[]
    class Transport:
        def post(self,path,payload,key=None):
            if path=='/agent/query':return dict(hits=[])
            writes.append((deepcopy(payload),key))
            assert any(TEXT in event for event in events)
            if len(writes)==1:raise OSError('simulated unknown outcome')
            return dict(stored=True)
    first=ns['CONFIG']['agents'][0]['agent_id']
    client=ns['HiveClient'](first,transport=Transport(),emit=events.append)
    assert not client.submit('The exact user message.')
    assert len(calls)==1 and client.progress()[0]==(first,'PENDING_WRITE')
    assert client.retry()
    assert writes[0]==writes[1]
    expected=len(ns['CONFIG']['agents']) if mode=='broadcast' else 1
    assert len(calls)==expected and len(writes)==expected+1
    assert all(state=='COMPLETE' for _,state in client.progress())
    for payload,key in writes:
        assert payload['text'].endswith(TEXT) and 'The exact user message.' in payload['text']
        assert 'output limit' not in payload['text'] and key.startswith('hive:')
    assert 'Reply reached the output limit.' in capsys.readouterr().out
    if llm=='claude':assert all(call['max_tokens']==1024 for call in calls)
    else:assert all('max_tokens' not in call for call in calls)
