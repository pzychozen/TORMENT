"""Accepted qualification boundaries on ORIGINAL per-owner continuation."""
import json,sqlite3,threading,time
from concurrent.futures import ThreadPoolExecutor
import pytest
from test_original_numerical_continuity import continued,runtime,request
from torment_service.substrate.admitted_runtime import owner_operation
from torment_service.substrate import schema

def test_epoch_scope_and_reused_structure(continued,monkeypatch):
    root,rt,cfg=continued;calls=[];original=schema._user_tables
    monkeypatch.setattr(schema,'_user_tables',lambda c:(calls.append(c),original(c))[1])
    with rt._qualified_host.operation(),owner_operation(rt.native_owner,'repair_hive','researcher',kind='receipt'):
        resource=rt.native_owner._admitted_runtime
        c=resource.session.borrow(resource.session.path,'rw')
        try:
            meta=schema.require_current_schema(c);n=len(calls)
            for _ in range(30):assert schema.require_current_schema(c)==meta
            assert len(calls)==n
            a=resource.private_owner('repair_hive','researcher');b=resource.private_owner('repair_hive','builder')
            assert a!=b and a.scope!=b.scope
            with pytest.raises(Exception,match='scope'):resource.private_owner('repair_hive','foreign')
            token=resource.require()
        finally:c.close()
    with pytest.raises(Exception,match='closed|unavailable|expired'):resource.require(token=token)
    assert rt.native_owner._contexts==set()

@pytest.mark.parametrize('change',['connection','schema','authority','identity'])
def test_changed_qualified_facts_are_detected(continued,change):
    root,rt,cfg=continued;owner=rt.native_owner
    if change=='identity':
        from torment_service.substrate import genesis_character_administration as i4
        p=root/i4._agent_owner_paths(owner._genesis_completion.expanded_intent,'researcher')[2]
        original=p.read_bytes()
        try:
            p.write_bytes(b'{}')
            with pytest.raises(Exception):rt.query('repair_hive','researcher','What is remembered?')
        finally:p.write_bytes(original)
        return
    with pytest.raises(Exception),rt._qualified_host.operation(),owner_operation(owner,'repair_hive','researcher',kind='receipt'):
        r=owner._admitted_runtime;s=r.session
        if change=='connection':
            old=s.connections['rw'];other=sqlite3.connect(s.path.as_uri()+'?mode=ro',uri=True)
            try:
                s.connections['rw']=other
                with pytest.raises(Exception,match='binding changed'):r.require()
                assert s.failure
            finally:s.connections['rw']=old;other.close()
        elif change=='schema':
            c=s.borrow(s.path,'rw')
            try:
                with pytest.raises(sqlite3.DatabaseError):c.execute('CREATE TABLE forbidden_extension(x)')
                assert s.failure
            finally:c.close()
        else:
            # Legitimate competing data change invalidates the observed epoch;
            # no old membership/profile evidence may remain usable.
            with sqlite3.connect(s.path) as c:c.execute('UPDATE core_metadata SET created_at_ns=created_at_ns+1')
            r.authorize('changed-external-data')

def test_concurrent_owners_and_status_share_outer_gate(continued):
    root,rt,cfg=continued
    rt.ingest(**request('researcher','source'))
    def query(owner):return rt.query('repair_hive',owner,'signal cable')['results']
    def status(owner):
        with rt._numerical_continuity.access('repair_hive',owner):
            return rt._numerical_continuity.inspect(owner)
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(query,'researcher'),pool.submit(query,'builder'),pool.submit(status,'builder')]
        result=[f.result(timeout=30) for f in futures]
    assert any(x['summary']=='The copper signal cable connects the sensor and amplifier.' for x in result[0])
    assert not any(x['summary']=='The copper signal cable connects the sensor and amplifier.' for x in result[1])
    assert result[2][1]==[]
    assert vars(rt).get('_live_session') is None

def test_same_host_proxy_and_no_cross_root(continued,tmp_path):
    from torment_service.public_runtime import create_public_runtime
    root,rt,cfg=continued
    with rt._qualified_host.operation(),owner_operation(rt.native_owner,'repair_hive','researcher',kind='receipt'):
        assert create_public_runtime(root,cfg) is rt
        with pytest.raises(Exception,match='active owner'):create_public_runtime(tmp_path/'foreign')

def test_failed_connection_release_retains_handle_until_explicit_close(continued,monkeypatch):
    from torment_service.public_runtime import close_public_runtime
    from torment_service.substrate.live_cleanup import LiveCleanupError
    root,rt,cfg=continued;session=None
    with monkeypatch.context() as patch:
        with pytest.raises(LiveCleanupError),rt._qualified_host.operation():
            session=rt._live_session
            def fail(_):raise OSError('controlled physical release failure')
            patch.setattr(session,'_close_connection',fail)
        assert rt._live_session is session and not session._closed
        with pytest.raises(Exception,match='cleanup is pending'):rt.query('repair_hive','researcher','Still closed?')
    close_public_runtime(root)
    assert session._closed

def test_actual_host_terminal_detects_raw_page_damage(continued):
    import os
    root,rt,cfg=continued;path=rt.native_owner.authority_facts.core_database_path
    with sqlite3.connect(path) as c:
        c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()
        page=c.execute("SELECT rootpage FROM sqlite_master WHERE name='identity_namespaces'").fetchone()[0]
        size=c.execute('PRAGMA page_size').fetchone()[0]
    offset=(page-1)*size;original=path.read_bytes()
    try:
        with pytest.raises(Exception),rt._qualified_host.operation():
            with path.open('r+b') as f:f.seek(offset);f.write(b'\xff');f.flush();os.fsync(f.fileno())
    finally:
        with path.open('r+b') as f:f.seek(offset);f.write(original[offset:offset+1]);f.flush();os.fsync(f.fileno())
    assert vars(rt).get('_live_session') is None


def test_reflection_original_reader_owns_its_query_phase(continued):
    from contextlib import nullcontext
    from torment_service.conversation_recall import fetch_eligible_original
    from torment_service.numerical_continuity import snapshot
    root,rt,cfg=continued
    q=request('researcher','reflection-original')
    result=rt.ingest(**q)
    source=dict(workspace_id=q['workspace_id'],agent_id=q['agent_id'],
                scope='private',domain_id=q['domain_id'],eid=result['eid'],text=q['text'])
    config=dict(workspace=q['workspace_id'],agent=q['agent_id'])
    before=snapshot(rt.cognition_fabric,q['workspace_id'],q['agent_id'])
    # Continued Thought reads the prior exchange inside numerical access, but
    # outside another memory query. The reader must own its read phase itself.
    for nested in (False,True):
        with rt._numerical_continuity.access(q['workspace_id'],q['agent_id']):
            boundary=(owner_operation(rt.native_owner,q['workspace_id'],q['agent_id'],kind='receipt')
                      if nested else nullcontext())
            with boundary:
                record=fetch_eligible_original(rt,config,source)
                assert record['text']==q['text'] and record['eid']==result['eid']
    assert snapshot(rt.cognition_fabric,q['workspace_id'],q['agent_id'])==before
    assert rt.native_owner._contexts==set()
