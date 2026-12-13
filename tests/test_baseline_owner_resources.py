"""R06: actual production disposition with Windows lock contention and cleanup."""
from pathlib import Path
import hashlib,json,multiprocessing,sqlite3,threading,time
import pytest
from torment_service.character import CharacterStore
from torment_service.substrate.character_baseline_disposition import CharacterBaselineDispositionOwner as Owner
from _baseline_owner_resource_fixture import run_production, _prepared


def hold_scope(root,ready,release):
    owner=Owner(data_root=root,store=CharacterStore(str(root)))
    key=hashlib.sha256(json.dumps(dict(workspace_id='ws',agent_id='agent'),sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    with owner._scope_lock(key):
        ready.set()
        assert release.wait(20),'parent never released scope'


def test_actual_production_disposition_waits_for_scope_owner(tmp_path):
    ctx=multiprocessing.get_context('spawn');ready=ctx.Event();release=ctx.Event()
    child=ctx.Process(target=hold_scope,args=(tmp_path,ready,release));child.start()
    assert ready.wait(10)
    timer=threading.Timer(.6,release.set);timer.start();error=None;start=time.perf_counter()
    try:
        run_production(tmp_path)
    except Exception as exc:
        error=dict(type=type(exc).__name__,message=str(exc));raise
    finally:
        elapsed=time.perf_counter()-start;release.set();timer.join();child.join(10)
        if child.is_alive():child.terminate();child.join()
        (tmp_path/'R06_CONTENTION.json').write_text(json.dumps(dict(child_pid=child.pid,exitcode=child.exitcode,elapsed=elapsed,error=error),indent=2))
    assert child.exitcode==0 and elapsed>=.5


def test_owner_closes_actual_database_handles_on_success_and_failure(tmp_path,monkeypatch):
    opened=[];original=sqlite3.connect
    def tracked(*args,**kwargs):
        connection=original(*args,**kwargs)
        if str(args[0]).endswith('character_baseline_disposition\\operations.sqlite') or str(args[0]).endswith('character_baseline_disposition/operations.sqlite'):opened.append(connection)
        return connection
    monkeypatch.setattr(sqlite3,'connect',tracked)
    store,owner,request,before=_prepared(tmp_path)
    receipt=owner.execute(request);owner.verify_completed_receipt_digest(receipt.digest);assert owner.execute(request)==receipt
    # A real failed INSERT takes the existing rollback branch, then closes too.
    with pytest.raises(sqlite3.IntegrityError):owner._record_prepared(receipt)
    statuses=[]
    for connection in opened:
        try:connection.execute('SELECT 1');statuses.append('OPEN')
        except sqlite3.ProgrammingError:statuses.append('CLOSED')
    (tmp_path/'R06_CONNECTIONS.json').write_text(json.dumps(dict(statuses=statuses,receipt=receipt.payload(),before=before.to_dict(),after=store.load_state('ws','agent').to_dict()),indent=2))
    try:assert opened and set(statuses)=={'CLOSED'}
    finally:
        for connection in opened:connection.close()


def test_failed_state_publication_recovers_without_losing_lock(tmp_path,monkeypatch):
    store,owner,request,before=_prepared(tmp_path);original=store.save_state
    def fail(*a,**kw):raise OSError('R06 simulated state publication failure')
    monkeypatch.setattr(store,'save_state',fail)
    with pytest.raises(OSError):owner.execute(request)
    assert store.load_state('ws','agent').to_dict()==before.to_dict()
    monkeypatch.setattr(store,'save_state',original)
    receipt=Owner(data_root=tmp_path,store=store).execute(request)
    assert owner.verify_completed_receipt_digest(receipt.digest)==receipt
    assert store.load_state('ws','agent').distance_to_seed==.8125


def test_setup_failure_closes_the_new_connection(tmp_path,monkeypatch):
    opened=[];original=sqlite3.connect
    class FailureConnection(sqlite3.Connection):
        def execute(self,sql,*args,**kwargs):
            if sql=='PRAGMA foreign_keys=ON':raise sqlite3.OperationalError('R06 setup fault')
            return super().execute(sql,*args,**kwargs)
    def tracked(*args,**kwargs):
        kwargs['factory']=FailureConnection
        conn=original(*args,**kwargs);opened.append(conn);return conn
    monkeypatch.setattr(sqlite3,'connect',tracked)
    with pytest.raises(sqlite3.OperationalError,match='setup fault'):
        Owner(data_root=tmp_path,store=CharacterStore(str(tmp_path)))
    assert len(opened)==1
    with pytest.raises(sqlite3.ProgrammingError):opened[0].execute('SELECT 1')
