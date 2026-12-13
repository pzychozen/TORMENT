"""Bounded physical proof, mutable facts and fresh terminal corruption checks."""
import os,sqlite3,threading
from pathlib import Path
import pytest
from contextlib import contextmanager
from types import SimpleNamespace
from torment_service.substrate import schema
from torment_service.substrate.connection import open_existing_native_core_connection,open_temporary_test_connection
from torment_service.substrate.deployment_core_maintenance import _open_readonly_core
from torment_service.substrate.post_write_health import PhysicalIntegrityLifetime,physical_lifetime
from torment_service.substrate.errors import SubstrateConfigurationError,SubstrateSchemaCompatibilityError

pytestmark=pytest.mark.skipif(os.name!='nt',reason='Pinned Windows core')

@contextmanager
def core(tmp_path):
    path=tmp_path/'core.db'
    with open_temporary_test_connection(path) as opened:schema.create_schema(opened.connection)
    with open_existing_native_core_connection(path) as opened:
        yield SimpleNamespace(path=path,connection=opened.connection)

def external_write(path,label='other'):
    c=sqlite3.connect(path,isolation_level=None)
    try:c.execute('INSERT INTO identity_namespaces VALUES (?,?,0)',(os.urandom(16),label))
    finally:c.close()

def test_same_committed_file_shared_across_readers_keeps_logical_checks(tmp_path,monkeypatch):
    with core(tmp_path) as f:
        scans=[];old=schema._scan_sqlite_integrity
        monkeypatch.setattr(schema,'_scan_sqlite_integrity',lambda c:(scans.append(c),old(c))[1])
        with PhysicalIntegrityLifetime(tmp_path,f.path) as proof:
            with open_existing_native_core_connection(f.path) as opened:
                c=opened.connection;sql=[];c.set_trace_callback(sql.append)
                for _ in range(8):schema.require_current_schema(c)
                other=_open_readonly_core(f.path)
                try:schema.require_current_schema(other)
                finally:other.close()
                assert proof.statistics['scans']==1
                assert proof.statistics['reuses']>=8
                assert sum(x.startswith('SELECT core_id,core_role') for x in sql)==8
                # The existing proof already scans the complete physical/FK
                # pair. Catalogue reads remain on each qualified consumer.
                assert sql.count('PRAGMA foreign_key_check')==0
        assert len(scans)==2 and scans[0] is not scans[1]
        assert proof.statistics['terminal_scans']==1
        assert physical_lifetime() is None

@pytest.mark.parametrize('change',['foreign','owned','ddl','rollback'])
def test_changed_state_never_reuses_prior_physical_evidence(tmp_path,change):
    with core(tmp_path) as f,PhysicalIntegrityLifetime(tmp_path,f.path) as proof:
        with open_existing_native_core_connection(f.path) as opened:
            c=opened.connection;before=proof.statistics['scans']
            if change=='foreign':external_write(f.path)
            elif change=='ddl':
                c.execute('CREATE INDEX transient_test ON core_metadata(core_id)')
                c.execute('DROP INDEX transient_test')
            elif change=='owned':c.execute('UPDATE core_metadata SET created_at_ns=created_at_ns+1')
            else:
                c.execute('BEGIN');c.execute('UPDATE core_metadata SET created_at_ns=created_at_ns+1');c.execute('ROLLBACK')
            schema.require_current_schema(c)
            assert proof.statistics['scans']>before or change=='rollback'

def test_open_read_cursor_uses_original_connection_scan(tmp_path,monkeypatch):
    with core(tmp_path) as f,PhysicalIntegrityLifetime(tmp_path,f.path) as proof:
        c=_open_readonly_core(f.path)
        try:
            schema.require_current_schema(c)
            cur=c.execute('SELECT name FROM sqlite_master')
            scans=[];old=schema._scan_sqlite_integrity
            monkeypatch.setattr(schema,'_scan_sqlite_integrity',lambda x:(scans.append(x),old(x))[1])
            schema.require_current_schema(c)
            assert scans==[c] and proof.statistics['snapshot_fallbacks']
            cur.close()
        finally:c.close()


def test_uncommitted_fk_violation_uses_target_snapshot_not_committed_proof(tmp_path):
    with core(tmp_path) as f,PhysicalIntegrityLifetime(tmp_path,f.path) as proof:
        with open_existing_native_core_connection(f.path) as opened:
            c=opened.connection
            c.execute('BEGIN')
            c.execute('PRAGMA defer_foreign_keys=ON')
            c.execute('INSERT INTO objects(object_id,identity_namespace_id,object_kind,created_at_ns) VALUES (?,?,?,0)',(os.urandom(16),os.urandom(16),'BROKEN'))
            try:
                with pytest.raises(SubstrateSchemaCompatibilityError,match='foreign-key structural'):
                    schema._require_foreign_key_integrity(c)
                assert proof.statistics['snapshot_fallbacks']>0
            finally:c.execute('ROLLBACK')
            schema.require_current_schema(c)

@pytest.mark.parametrize('kind',['schema','foreign-key','terminal'])
def test_changed_authority_or_corruption_refuses_release(tmp_path,kind,monkeypatch):
    with core(tmp_path) as f:
        released=[]
        with pytest.raises((SubstrateConfigurationError,SubstrateSchemaCompatibilityError)):
            with PhysicalIntegrityLifetime(tmp_path,f.path) as proof:
                with open_existing_native_core_connection(f.path) as opened:
                    c=opened.connection
                    if kind=='terminal':
                        old=schema._scan_sqlite_integrity
                        def fail(fresh):
                            if fresh is not proof.observer:raise SubstrateSchemaCompatibilityError('terminal failure')
                            return old(fresh)
                        monkeypatch.setattr(schema,'_scan_sqlite_integrity',fail)
                    elif kind=='schema':
                        c.execute('CREATE TABLE unexpected(value TEXT)')
                        schema.require_current_schema(c)
                    else:
                        other=sqlite3.connect(f.path,isolation_level=None)
                        try:other.execute('INSERT INTO objects(object_id,identity_namespace_id,object_kind,created_at_ns) VALUES (?,?,?,0)',(os.urandom(16),os.urandom(16),'BROKEN'))
                        finally:other.close()
            released.append(True)
        assert released==[] and physical_lifetime() is None

def test_other_owner_connection_and_thread_cannot_borrow_proof(tmp_path):
    a=tmp_path/'a';b=tmp_path/'b';a.mkdir();b.mkdir()
    with core(a) as one,core(b) as two,PhysicalIntegrityLifetime(a,one.path) as proof:
        with open_existing_native_core_connection(two.path) as other:
            assert getattr(other.connection,'_integrity_lifetime',None) is None
        errors=[]
        def foreign():
            try:proof.require_active()
            except Exception as e:errors.append(e)
        t=threading.Thread(target=foreign);t.start();t.join()
        assert len(errors)==1 and isinstance(errors[0],SubstrateConfigurationError)
        with pytest.raises(OSError):os.replace(two.path,one.path)


def test_raw_page_damage_is_detected_by_fresh_terminal_pager(tmp_path):
    with core(tmp_path) as f:
        f.connection.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()
        page=f.connection.execute("SELECT rootpage FROM sqlite_master WHERE name='identity_namespaces'").fetchone()[0]
        size=f.connection.execute('PRAGMA page_size').fetchone()[0]
        offset=(page-1)*size
        original=f.path.read_bytes()
        try:
            with pytest.raises((sqlite3.DatabaseError,SubstrateSchemaCompatibilityError)):
                with PhysicalIntegrityLifetime(tmp_path,f.path):
                    c=_open_readonly_core(f.path)
                    try:schema.require_current_schema(c)
                    finally:c.close()
                    with f.path.open('r+b') as raw:
                        raw.seek(offset);raw.write(b'\xff');raw.flush();os.fsync(raw.fileno())
        finally:
            with f.path.open('r+b') as raw:
                raw.seek(offset);raw.write(original[offset:offset+1]);raw.flush();os.fsync(raw.fileno())


def test_concurrent_commit_uses_fresh_consistent_terminal_snapshot(tmp_path,monkeypatch):
    with core(tmp_path) as f:
        seen=[]
        with PhysicalIntegrityLifetime(tmp_path,f.path) as proof:
            with open_existing_native_core_connection(f.path):pass
            old=schema._scan_sqlite_integrity
            def scan(c):
                old(c)
                if c is not proof.observer:
                    assert c.in_transaction
                    before=c.execute('SELECT COUNT(*) FROM identity_namespaces').fetchone()
                    external_write(f.path,'during-terminal')
                    assert c.execute('SELECT COUNT(*) FROM identity_namespaces').fetchone()==before
                    seen.append(before[0])
            monkeypatch.setattr(schema,'_scan_sqlite_integrity',scan)
        assert len(seen)==1 and proof.statistics['terminal_scans']==1
        assert f.connection.execute('SELECT COUNT(*) FROM identity_namespaces').fetchone()[0]==seen[0]+1
        assert not proof.active and proof.proof._validated_version is None
