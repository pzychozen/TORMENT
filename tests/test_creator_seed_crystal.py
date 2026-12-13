from contextlib import closing
from copy import deepcopy
import json
import pytest

from torment_service.srg_engine import create_crystal_state
from torment_service.substrate import genesis_onboarding as onboarding
from torment_service.substrate import genesis_administration as i3
from torment_service.substrate import genesis_recovery as i7
from torment_service.substrate.genesis_contracts import GenesisContractError
from test_native_genesis_onboarding import request_payload, run_driver, DeterministicTestEmbedder, NoEmbeddingDependency
from test_native_genesis_completion import file_snapshot


@pytest.mark.parametrize('selected', [None, False, True])
@pytest.mark.parametrize('version', [1, 2])
def test_genesis_crystal_selection_and_exact_recovery(tmp_path, monkeypatch, selected, version):
    root, path = tmp_path/'root', tmp_path/'intent.json'
    payload = request_payload(root, True)
    if selected is not None:
        payload['seed_crystal_enabled'] = selected
    if version==2:
        first={**payload.pop('agent'),'character':payload.pop('character')}
        second=deepcopy(first)
        second['agent_id']='agent_two'
        second['identity_seed']['seed_id']='agent_two_v1'
        second['character']['definition'].update(seed_id='agent_two_v1',owner_agent_id='agent_two')
        payload.update(version=2,agents=[first,second])
    half_life=(payload['character'] if version==1 else payload['agents'][0]['character'])['definition']['core_half_life']
    request = onboarding.NativeGenesisOnboardingRequest.from_payload(payload)
    intent = onboarding.prepare_intent_plan(request, intent_path=path)
    assert onboarding.request_from_intent(intent) == request
    assert ('seed_crystal_enabled' in intent.payload()) == (selected is not None)
    monkeypatch.setenv('TORMENT_SRG_ENABLE', '0')
    monkeypatch.setenv('TORMENT_SRG_CRYSTAL', '0')
    result = run_driver(intent, path, embedder=DeterministicTestEmbedder())
    assert result['status'] == 'NATIVE_ACTIVE'
    core = root/i3.CORE_DIRECTORY/intent.payload()['allocations']['core_relative_path']
    with closing(i3._open_readonly(core)) as connection:
        seeds = [json.loads(row[0]) for row in connection.execute(
            "SELECT payload_text FROM object_revisions WHERE json_extract(payload_text,'$.type')='seed_canon'")]
        source_intents = [json.loads(row[0]) for row in connection.execute(
            "SELECT canonical_intent_json FROM operations WHERE json_extract(canonical_intent_json,'$.kind')='NATIVE_CHARACTER_SEED_PLANT'")]
    assert len(seeds) == (3 if version==1 else 6)
    assert source_intents
    for seed in seeds:
        assert seed['strength'] == .95 and seed['half_life'] == half_life
        if selected:
            assert seed['srg'] == create_crystal_state().to_dict()
        else:
            assert 'srg' not in seed
    assert all(row.get('seed_crystal_enabled', False) == bool(selected) for row in source_intents)
    before = file_snapshot(root)
    monkeypatch.setenv('TORMENT_SRG_ENABLE', '1')
    monkeypatch.setenv('TORMENT_SRG_CRYSTAL', '1')
    assert run_driver(intent, path, embedder=NoEmbeddingDependency()) == result
    assert file_snapshot(root) == before
    assert i7.recover_active_native_genesis(data_root=root).completion.expanded_intent == intent


@pytest.mark.parametrize('invalid', ['1', 1, None, {}, []])
def test_crystal_declaration_is_an_exact_boolean(tmp_path, invalid):
    payload = request_payload(tmp_path/'root', True)
    payload['seed_crystal_enabled'] = invalid
    with pytest.raises(GenesisContractError):
        onboarding.NativeGenesisOnboardingRequest.from_payload(payload)


def test_unknown_genesis_extension_still_refused(tmp_path):
    payload=request_payload(tmp_path/'root', True)
    payload['arbitrary_geometry']={}
    with pytest.raises(GenesisContractError):
        onboarding.NativeGenesisOnboardingRequest.from_payload(payload)


@pytest.mark.parametrize('point',['source','ready'])
def test_interrupted_crystal_creation_recovers_frozen_choice(tmp_path, monkeypatch, point):
    from test_native_genesis_character import interrupt_native
    root,path=tmp_path/'root',tmp_path/'intent.json'
    payload=request_payload(root,True)
    payload['seed_crystal_enabled']=True
    request=onboarding.NativeGenesisOnboardingRequest.from_payload(payload)
    intent=onboarding.prepare_intent_plan(request,intent_path=path)
    with monkeypatch.context() as patch:
        interrupt_native(patch,point)
        with pytest.raises(RuntimeError,match='I4 injected interruption'):
            run_driver(intent,path,embedder=DeterministicTestEmbedder())
    core=root/i3.CORE_DIRECTORY/intent.payload()['allocations']['core_relative_path']
    with closing(i3._open_readonly(core)) as connection:
        before=connection.execute('SELECT * FROM object_revisions').fetchall()
    assert before
    monkeypatch.setenv('TORMENT_SRG_ENABLE','0')
    monkeypatch.setenv('TORMENT_SRG_CRYSTAL','0')
    assert run_driver(intent,path,embedder=DeterministicTestEmbedder())['status']=='NATIVE_ACTIVE'
    with closing(i3._open_readonly(core)) as connection:
        after=connection.execute('SELECT * FROM object_revisions').fetchall()
        seeds=[json.loads(row[0]) for row in connection.execute(
            "SELECT payload_text FROM object_revisions WHERE json_extract(payload_text,'$.type')='seed_canon'")]
    assert all(row in after for row in before)
    assert len(seeds)==3 and all(row['srg']==create_crystal_state().to_dict() for row in seeds)


@pytest.mark.parametrize('srg,crystal', [(False,True),(True,False),(True,True)])
def test_legacy_seed_uses_existing_crystal_factory(tmp_path, monkeypatch, srg, crystal):
    from torment_service.character import plant_seed, CharacterSeed
    from torment_service.memory_graph import MemoryGraph
    from torment_service.motifs import MotifRegistry
    from torment_service.coherence_field import CoherenceField
    from torment_service.embeddings import HashEmbedding
    monkeypatch.setenv('TORMENT_SRG_ENABLE',str(int(srg)))
    monkeypatch.setenv('TORMENT_SRG_CRYSTAL',str(int(crystal)))
    embedder=HashEmbedding(dim=8)
    graph=MemoryGraph(str(tmp_path/'legacy'),embedder=embedder)
    motifs=MotifRegistry(data_dir=str(tmp_path/'legacy'),workspace_id='workspace',domain_id='personal')
    definition=request_payload(tmp_path/'unused',True)['character']['definition']
    seed=plant_seed(graph=graph,motif_registry=motifs,coherence_field=CoherenceField([]),
                    embedder=embedder,seed=CharacterSeed(**definition),agent_id='agent',step=0)
    assert seed.seed_eids
    for eid in seed.seed_eids:
        payload=graph.entities[eid].payload
        assert payload['strength']==.95
        if srg and crystal:
            assert payload['srg']==create_crystal_state().to_dict()
        else:
            assert 'srg' not in payload
