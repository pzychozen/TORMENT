"""R10: actual legacy query selection, active breathing and dormant/crystal boundaries.

The matching native public lifecycle, revision qualification, persistence and
interrupted recovery are exercised by active_witness.py and native port tests.
"""
import copy
import math
import pytest
from test_srg_query_breathing_writeback_characterization import TestSRGQueryBreathingWritebackBoundary as BoundaryCase


@pytest.fixture
def case():
    c=BoundaryCase();c.setUp()
    try:yield c
    finally:c.fabric.close();c.tearDown()


def test_flattened_active_state_follows_original_equation(case):
    eid,ent=case._ingest('Ordinary source whose retrieved heartbeat evolves.')
    old=copy.deepcopy(ent.payload['srg'])
    assert not old['is_crystal'] and old['heartbeat_class']!='crystal'
    hit=case._query_hit(eid,'Ordinary source whose retrieved heartbeat evolves.')
    now=ent.payload['srg'];step=old['srg_step']+1
    f=.005 if old['heartbeat_class']=='A' else .095
    assert now['L']==9*(1+.05*old['L_amplitude']*math.sin(2*math.pi*f*step+old['L_phase']))
    assert now['R']==old['R']+.01*old['gamma']*(.176329-old['R'])
    assert now['srg_step']==step
    assert all(now[k]==v for k,v in old.items() if k not in ('R','L','srg_step'))
    assert hit['srg']==old  # returned scoring snapshot is pre-evolution
    before=copy.deepcopy(now)
    case.fabric.trace('ws','agent','Ordinary source whose retrieved heartbeat evolves.',eids=[eid])
    assert ent.payload['srg']==before


def test_unreturned_candidates_do_not_breathe(case):
    a,ea=case._ingest('The engineering fixture observes the northern forest.',step=1)
    b,eb=case._ingest('A separate fixture calculates metal thermal conductivity.',step=2)
    assert a!=b
    graph=case.fabric.private_graphs[case.ak]
    before={eid:copy.deepcopy(ent.payload.get('srg')) for eid,ent in graph.entities.items()}
    result=case.fabric.query('ws','agent','The engineering fixture observes the northern forest.',top_k=1)
    active={h['eid'] for h in result['results']};assert len(active)==1
    for eid,old in before.items():
        now=graph.entities[eid].payload.get('srg')
        if eid in active:assert now['srg_step']==old['srg_step']+1
        else:assert now==old


def test_eligibility_excluded_memory_is_dormant(case):
    eid,ent=case._ingest('A qualified source with existing retrieval exclusion.')
    ent.payload['governance']={'non_shareable':True}
    old=copy.deepcopy(ent.payload['srg'])
    result=case.fabric.query('ws','agent','A qualified source with existing retrieval exclusion.',top_k=20)
    assert eid not in {h['eid'] for h in result['results']}
    assert ent.payload['srg']==old


@pytest.mark.parametrize('flag',['is_crystal','heartbeat_class'])
def test_ordinary_crystal_is_exactly_unchanged(case,flag):
    eid,ent=case._ingest('Existing protected crystal engineering fixture.')
    ent.payload['srg'][flag]=True if flag=='is_crystal' else 'crystal'
    before=copy.deepcopy(ent.payload['srg'])
    case._query_hit(eid,'Existing protected crystal engineering fixture.')
    assert ent.payload['srg']==before
