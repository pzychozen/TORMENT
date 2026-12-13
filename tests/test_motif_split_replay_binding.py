"""R15: replay must retain Stage-A identity without writing new Stage-B effects."""
from dataclasses import asdict, replace
import json
import pytest
from _motif_split_fixture import _database, _memory, _state, _create
from torment_service.substrate.motifs import NativeMotifService, NativeMotifSplitPlan
from torment_service.substrate.connection import open_existing_native_core_connection


@pytest.mark.parametrize('candidate_in_child', [False, True])
@pytest.mark.parametrize('interrupted', [False, True])
def test_completed_split_result_survives_replay_and_restart(tmp_path, candidate_in_child, interrupted):
    values = _database(tmp_path)
    conn = values['connection']
    service = NativeMotifService(conn)
    try:
        memories = [_memory(values, i) for i in range(1, 5)]
        first = _create(values, memories[0])
        common = dict(idempotency_namespace_id=values['idempotency'],
                      motif_alias_namespace_id=values['motif_alias'],
                      membership_identity_namespace_id=values['membership_identity'])
        cur = service.get_current_motif(first.motif_object_id)
        service.add_motif_member(**common, idempotency_key='second',
            motif_object_id=cur.motif_object_id, expected_motif_revision_id=cur.motif_revision_id,
            state=replace(cur.state,last_active_ts=103), member_object_id=memories[1].object_id)
        cur = service.get_current_motif(first.motif_object_id)
        plan = NativeMotifSplitPlan(cur.motif_object_id,cur.motif_revision_id,
            replace(cur.state,last_active_ts=104),
            replace(cur.state,runtime_motif_id='motif_reflection_0002',created_ts=104,last_active_ts=104),
            (memories[1].object_id,), memories[2].object_id, candidate_in_child)
        identity = {'fixture':'R15-original-split-contract'}
        attached = service.attach_member_for_precommit_split(**common,idempotency_key='stage-a',
            plan=plan,attached_parent_state=replace(cur.state,last_active_ts=104),
            request_identity=identity,precommit_context={})
        kwargs = dict(common,idempotency_key='stage-b',motif_identity_namespace_id=values['motif_identity'],
            plan=plan,attached_parent_revision_id=attached.motif_revision_id,
            attached_candidate_membership_id=attached.membership_relationship_id,request_identity=identity)
        if interrupted:
            before = tuple(conn.iterdump())
            with pytest.raises(RuntimeError,match='child object'):
                service.finalize_precommit_attached_split(**kwargs,_test_fail_after='child_object')
            assert tuple(conn.iterdump()) == before
        fresh = service.finalize_precommit_attached_split(**kwargs)
        original = asdict(fresh)
        # The retained relationship is historical result data, not a new effect.
        assert conn.execute("SELECT count(*) FROM operation_outputs WHERE operation_id=? AND output_role='PARENT_MOTIF_MEMBERSHIP'",(fresh.operation_id.bytes,)).fetchone()[0] == 0
        before = tuple(conn.iterdump())
        replay = service.finalize_precommit_attached_split(**kwargs)
        recovered = service.recover_precommit_attached_split_finalization(
            idempotency_namespace_id=values['idempotency'],idempotency_key='stage-b',request_identity=identity)
        evidence = dict(fresh=original,replay=asdict(replay),recovered=asdict(recovered),
                        database_unchanged=tuple(conn.iterdump())==before)
        (tmp_path/'evidence.json').write_text(json.dumps(evidence,indent=2,default=str))
        assert fresh == replay == recovered
        assert tuple(conn.iterdump()) == before
        # Further genuine evolution does not redefine an earlier result.
        current = service.get_current_motif(first.motif_object_id)
        service.add_motif_member(**common,idempotency_key='later-experience',motif_object_id=current.motif_object_id,
            expected_motif_revision_id=current.motif_revision_id,state=replace(current.state,last_active_ts=105),
            member_object_id=memories[3].object_id)
        before = tuple(conn.iterdump())
        assert service.finalize_precommit_attached_split(**kwargs) == fresh
        assert tuple(conn.iterdump()) == before
    finally:
        values['qualified'].close()
    # Same stored historical intent, with a new connection and service owner.
    with open_existing_native_core_connection(tmp_path/'native-motifs.db') as opened:
        reopened = opened.connection
        before = tuple(reopened.iterdump())
        cold = NativeMotifService(reopened).recover_precommit_attached_split_finalization(
            idempotency_namespace_id=values['idempotency'],idempotency_key='stage-b',request_identity=identity)
        assert asdict(cold) == original
        assert tuple(reopened.iterdump()) == before
