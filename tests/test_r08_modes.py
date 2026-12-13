"""R08 approved configuration; disabled-Character application fixtures only."""
from pathlib import Path
import json,hashlib,math
import numpy as np
import pytest
from torment_service import srg_engine as srg
from torment_service.srg_character_modes import modes_from_selections,modes_from_export,import_export,load_modes,validate_modes
from test_r21_lifecycle import setup,reopen,snapshot,ingest,save,Encoder,DIM
from torment_service.substrate.local_policy import local_request

def selection(labels=('', '', ''),vocabulary=None):
    value=dict(schema='torment.creator-selection/1',fields={f'srg-mode{i}':v for i,v in enumerate(labels)})
    if vocabulary is not None:value['srg_mode_vocabulary']=vocabulary
    return value

def export(path,selected,workspace='workspace',agents=('agent',),hive=False):
    request=dict(workspace=dict(workspace_id=workspace))
    request.update(agents=[dict(agent_id=a) for a in agents]) if hive else request.update(agent=dict(agent_id=agents[0]))
    title='1. Save Genesis v2 request' if hive else '1. Native Genesis Request'
    path.write_text('## '+title+'\n\n```json\n'+json.dumps(request)+'\n```\n\n## Complete Creator Selections\n\n```json\n'+json.dumps(selected,ensure_ascii=False)+'\n```\n',encoding='utf-8')
    return path

@pytest.mark.parametrize('labels,vocabulary,text,want',[
    (('','',''),None,'playful curious fierce protective',''),
    (('playful','',''),None,'playful curious','playful'),
    (('playful','',''),None,'fierce protective',''),
    (('playful','',''),None,'playful',''),
    (('','','playful'),None,'playful curious','playful'),
    (('survey mode','',''),None,'I entered SURVEY MODE today.','survey mode'),
    (('survey mode','',''),None,'I entered presurvey mode.',''),
    (('survey mode','',''),None,'The survey model changed.',''),
    (('survey mode','',''),None,'map route',''),
    (('survey mode','',''),{'survey mode':['map','route']},'map and route','survey mode'),
    (('survey mode','',''),{'survey mode':['map','route']},'survey mode',''),
    (('survey mode','',''),{'survey mode':['map','route']},'map map map',''),
    (('á vakt','',''),None,'Við erum á vakt.','á vakt'),
    (('survey mode','guard mode',''),None,'survey mode and guard mode',''),
    (('playful','protector',''),None,'playful curious spark fierce protective',''),
    (('survey mode','survey mode',''),None,'survey mode',''),
])
def test_scoped_recognition(labels,vocabulary,text,want):
    modes=modes_from_selections(selection(labels,vocabulary))
    assert srg.detect_character_mode(text,modes)==want

def test_no_implicit_recognizer_and_empty_mapping_automatic():
    assert srg.detect_character_mode('playful curious')==''
    assert srg.assign_band(.5,0,'playful',character_bands={})==srg.assign_band(.5,0,'')
    assert srg.assign_band(.5,0,'playful',character_bands={'playful':2})==2

@pytest.mark.parametrize('value',[
    selection(('survey','',''),{'unconfigured':['map','route']}),
    selection(('survey','',''),{'survey':['map']}),
    selection(('survey','',''),{'survey':['map route','road']}),
    selection(('survey','',''),{'survey':'map route'}),
])
def test_invalid_vocabulary_is_not_silently_ignored(value):
    with pytest.raises(ValueError):modes_from_selections(value)

def test_solo_and_hive_export_bindings(tmp_path):
    selected=selection(('survey mode','',''))
    for hive,agents in [(False,('agent',)),(True,('agent','other'))]:
        p=export(tmp_path/('hive.md' if hive else 'solo.md'),selected,agents=agents,hive=hive)
        for agent in agents:assert modes_from_export(p.read_bytes(),'workspace',agent)==modes_from_selections(selected)
        for ws,ag in [('foreign','agent'),('workspace','foreign')]:
            with pytest.raises(ValueError):modes_from_export(p.read_bytes(),ws,ag)

def srgs(rt,route):
    raw=snapshot(rt,route)
    return {key:(value['payload'] if route=='native' else value).get('srg') for key,value in raw['sources'].items()}

def legacy_export(path,selected,hive=False):
    selected=dict(selected, deployment='hivemind' if hive else 'solo')
    selected['fields']=dict(selected['fields'], **{'char-name':'Agent','workspace-id':'workspace','hive-workspace-id':'workspace'})
    selected['hive_agents']=[{'name':'Agent'},{'name':'Other Agent'}]
    headings='## Workspace\n\n## Agents\n\n' if hive else '## 1. Create Workspace\n\n## 2. Create Agent + Seed\n\n'
    path.write_text(headings+'## Complete Creator Selections\n\n```json\n'+json.dumps(selected)+'\n```\n')
    return path

@pytest.mark.parametrize('hive',[False,True])
def test_legacy_complete_selections_owner(tmp_path,hive):
    p=legacy_export(tmp_path/'legacy.md',selection(('survey mode','','')),hive)
    expected=modes_from_selections(selection(('survey mode','','')))
    assert modes_from_export(p.read_bytes(),'workspace','agent')==expected
    if hive:assert modes_from_export(p.read_bytes(),'workspace','other_agent')==expected
    for ws,agent in [('foreign','agent'),('workspace','foreign')]:
        with pytest.raises(ValueError):modes_from_export(p.read_bytes(),ws,agent)

@pytest.mark.parametrize('route',['native','legacy'])
def test_complete_configuration_memory_query_path(tmp_path,route,monkeypatch):
    monkeypatch.setenv('TORMENT_SRG_ENABLE','1')
    root,rt,cfg=setup(tmp_path,route);calls=[];original=srg.build_memory_srg
    def capture(*a,**kw):
        value=original(*a,**kw);calls.append(dict(arguments=kw,result=value.to_dict()));return value
    monkeypatch.setattr(srg,'build_memory_srg',capture)
    identity=root/'workspaces/workspace/agents/agent/identity.json';identity_before=identity.read_bytes()
    cases=[
        (None,'playful curious',None),
        (selection(('','','playful')),'playful curious',2),
        (selection(('','','playful')),'fierce protective',None),
        (selection(('survey mode','guard mode','')),'SURVEY MODE',0),
        (selection(('survey mode','guard mode','')),'survey model',None),
        (selection(('survey mode','guard mode','')),'survey mode and guard mode',None),
        (selection(('','survey mode',''),{'survey mode':['map','route']}),'map route',1),
        (selection(),'playful curious',None),
    ]
    trace=[]
    try:
        with local_request(root,'fast-solo' if route=='native' else 'standard'):
            for i,(selected,text,band) in enumerate(cases,1):
                if selected is not None:
                    p=(legacy_export if route=='legacy' else export)(tmp_path/f'config-{i}.md',selected)
                    imported=import_export(root,'workspace','agent',p)
                    assert load_modes(root,'workspace','agent')==imported['modes']
                    # Identity/character are not the owner of this extra configuration.
                    assert identity.read_bytes()==identity_before
                    assert load_modes(root,'workspace','unrelated')==[]
                before=srgs(rt,route)
                result=ingest(rt,i,np.eye(DIM,dtype=np.float32)[i-1],key=f'r08-{i}',text=text)
                assert result['stored'],result
                states=srgs(rt,route);state=states[str(result['eid'])];args=calls[-1]['arguments']
                expected=band if band is not None else srg.assign_band(args['coherence'],args['phase_duration'],'')
                assert state['R_band']==expected
                assert state['R_frequency']==srg.golden_tower_frequency(expected)
                assert state['gamma']==srg.master_equation_gamma(state['R_frequency'])
                assert all(states[k]==v for k,v in before.items()),'historical SRG rewritten'
                q=rt.query('workspace','agent','playful curious',explain=True)
                for hit in q['results']:
                    expected_bonus=1.08 if states[str(hit['eid'])]['R_band']==expected else 1.0
                    assert hit['explain']['srg_same_band_bonus']==expected_bonus
                trace.append(dict(selected=selected,text=text,result=result,state=state,expected=expected,query=q,call=calls[-1]))
                save(tmp_path/'TRACE.json',trace)
            final=srgs(rt,route)
            if route=='native':
                count=len(calls);ingest(rt,8,np.eye(DIM,dtype=np.float32)[7],key='r08-8',text=cases[-1][1]);assert len(calls)==count
                assert srgs(rt,route)==final
            rt.close();rt=reopen(root,cfg)
            assert srgs(rt,route)==final
            assert load_modes(root,'workspace','agent')==[]
            result=ingest(rt,9,np.eye(DIM,dtype=np.float32)[8],key='r08-9',text='playful curious')
            args=calls[-1]['arguments'];assert srgs(rt,route)[str(result['eid'])]['R_band']==srg.assign_band(args['coherence'],args['phase_duration'],'')
            save(tmp_path/'RESTART.json',dict(final=final,reopened=srgs(rt,route),result=result))
    finally:rt.close()

def test_failed_import_preserves_prior_configuration(tmp_path,monkeypatch):
    monkeypatch.setenv('TORMENT_SRG_ENABLE','1')
    root,rt,cfg=setup(tmp_path,'legacy');rt.close()
    p=export(tmp_path/'selected.md',selection(('survey mode','','')))
    import_export(root,'workspace','agent',p)
    state=root/'workspaces/workspace/agents/agent/srg_modes.json';before=state.read_bytes()
    import_export(root,'workspace','agent',p);assert state.read_bytes()==before
    p=export(tmp_path/'foreign.md',selection(),workspace='foreign')
    with pytest.raises(ValueError):import_export(root,'workspace','agent',p)
    assert state.read_bytes()==before
    value=json.loads(before);value['agent_id']='foreign';state.write_text(json.dumps(value))
    with pytest.raises(ValueError):load_modes(root,'workspace','agent')
