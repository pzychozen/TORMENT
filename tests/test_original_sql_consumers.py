"""Accepted materializer qualification seams on original TORMENT, SQL-backed.
Does not activate the refused general public materialization route.
"""
from pathlib import Path
from contextlib import contextmanager
import time,uuid
import pytest
from torment_service.proposals import ProposalRegistry
from torment_service.substrate.proposal_sql import Store
def _qualified_store(monkeypatch,original):
    previous=original._native_harness
    backends={}
    def create(fabric,tmp):
        harness=previous(fabric,tmp)
        from torment_service.substrate import proposal_schema as ps
        from torment_service.substrate.schema import _validate_schema
        c=harness.connection;mid=uuid.uuid4().bytes;now=time.time_ns()
        c.execute('BEGIN IMMEDIATE')
        for ddl in ps.DDL.values():c.execute(ddl)
        c.execute("INSERT INTO maintenance_events VALUES (?,'SCHEMA_UPGRADE',?,?,?)",(mid,now,now,ps.DETAIL))
        c.execute('INSERT INTO schema_migration_ledger VALUES (?,?,?,?,?,?,?)',(ps.MIGRATION,1,2,1,2,mid,now))
        c.execute('INSERT INTO pr_workspace VALUES (?,?,?,?)',(original.WORKSPACE,ps.CONTRACT,mid,'[]'))
        class QualifiedStore(Store):
            @contextmanager
            def opened(self):
                # This original private seam has an explicit capability, not
                # a production selector. Reuse that capability's core checks.
                with harness.storage.receipts._open_core() as connection:
                    yield connection
        backend=QualifiedStore(Path(fabric.data_dir).resolve(),original.WORKSPACE,Path(harness.capability.core_database_path),None)
        registry=fabric.get_workspace(original.WORKSPACE).proposals[original.DOMAIN]
        for p in registry.apply_events().values():backend.publish(c,p.__dict__)
        _validate_schema(c);c.execute('COMMIT')
        backends[Path(fabric.data_dir).resolve()]=backend
        return harness
    existing=ProposalRegistry.native_backend
    event_count=original._proposal_event_count
    def count(fabric):
        backend=backends.get(Path(fabric.data_dir).resolve())
        if backend is None:return event_count(fabric)
        with backend.opened() as c:
            return c.execute('SELECT COUNT(*) FROM pr_event WHERE workspace=? AND domain_id=?',(original.WORKSPACE,original.DOMAIN)).fetchone()[0]
    monkeypatch.setattr(original,'_native_harness',create)
    monkeypatch.setattr(original,'_proposal_event_count',count)
    monkeypatch.setattr(ProposalRegistry,'native_backend',lambda self:backends.get(Path(self.data_dir).resolve()) or existing(self))

@pytest.mark.parametrize('name',[
    'test_qualified_native_operator_approve_reject_and_collective_refusal',
    'test_partial_group_mark_recovers_across_cold_restart',
    'test_native_operator_receipt_recovers_lost_response_after_cold_restart',
    'test_native_receipt_operations_are_evidence_only_and_completed_replay_is_inert',
])
def test_original_native_materializer_qualification(tmp_path,monkeypatch,name):
    import test_proposal_orchestration_native_qualification as original
    generator=original.fabric.__wrapped__(tmp_path,monkeypatch)
    fabric=next(generator)
    try:
        _qualified_store(monkeypatch,original)
        getattr(original,name)(fabric,tmp_path,monkeypatch)
    finally:
        try:next(generator)
        except StopIteration:pass

def test_sql_quorum_exact_authority_trace_and_materialization(tmp_path,monkeypatch):
    import test_proposal_orchestration_native_qualification as original
    generator=original.fabric.__wrapped__(tmp_path,monkeypatch);fabric=next(generator)
    try:
        _qualified_store(monkeypatch,original)
        original._proposal_group(fabric)
        harness=original._native_harness(fabric,tmp_path)
        try:
            workspace=fabric.get_workspace(original.WORKSPACE)
            class Forbidden(dict):
                def __getitem__(self,key):raise AssertionError('native path read legacy motif truth')
                def items(self):raise AssertionError('native path read legacy motif truth')
            workspace.motif_regs=Forbidden();trace=[]
            result=fabric._process_proposals_with_qualified_native_storage(original.WORKSPACE,original.DOMAIN,
                storage=harness.storage,sim_threshold=.99,min_distinct_agents=2,step=41,_side_effect_trace=trace)
            assert result==dict(ok=True,processed=3,approved_groups=1,approved=3,created_shared_eids=[0])
            assert trace==['AUTHORITY_DECIDED','PRE_CONFLICT_READ','STORAGE_COMMITTED','CONFLICT_SIDE_EFFECT','MOTIF_MAINTENANCE','PROPOSAL_MARK','BRIDGE_SUGGEST','DOMAIN_SUGGEST','RETURN']
            assert set(original._statuses(fabric).values())=={'approved'}
            assert original._proposal_event_count(fabric)==3
            base=Path(fabric.data_dir)/'workspaces'/original.WORKSPACE/'domains'/original.DOMAIN
            assert not (base/'motifs.json').exists() and not (base/'proposal_events.jsonl').exists()
            assert len(harness.storage.pre_conflict_read(original._embed()))==1
        finally:harness.close()
    finally:
        try:next(generator)
        except StopIteration:pass
