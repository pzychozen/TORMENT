"""One pinned collective operation/connection; never a host-wide cache."""
from contextlib import contextmanager
from contextvars import ContextVar
import sqlite3,threading
from .errors import SubstrateConfigurationError

_proof=ContextVar('collective_qualification',default=None)

def schema(connection):
    proof=_proof.get()
    if proof is None or connection is not proof['connection']:return None
    if proof['thread']!=threading.get_ident() or proof['failed']:
        raise SubstrateConfigurationError('collective qualification expired or invalidated')
    proof['pin'].verify(connection)
    if connection.execute('PRAGMA schema_version').fetchone()[0]!=proof['cookie']:
        proof['failed']=True
        raise SubstrateConfigurationError('collective schema changed during operation')
    return proof['schema']

@contextmanager
def qualified(owner,backend):
    from .post_write_health import WindowsCoreFilePin
    from .connection import open_existing_native_core_connection
    from .schema import require_current_schema
    if _proof.get() is not None:raise SubstrateConfigurationError('nested collective qualification')
    resource = getattr(owner, '_admitted_runtime', None)
    if resource is not None:
        from .admitted_runtime import owner_operation
        phase = resource._phase
        if phase is not None and phase.kind not in ('write', 'post-write'):
            raise SubstrateConfigurationError('collective publication requires a write phase')
        with owner_operation(owner, backend.workspace, kind=phase.kind if phase is not None else 'write'):
            runtime = resource.resources(backend.workspace)
            if backend.path != resource.session.path or backend.root != resource.authority.data_root:
                raise SubstrateConfigurationError('collective backend differs from admitted host')
            writes={'hc_publication','hc_source','hc_packet','hc_packet_motif','hc_event','hc_event_source','hc_event_label','hc_tracking'}
            writes.update(('pr_payload', 'pr_registry'))
            with open_existing_native_core_connection(backend.path) as opened:
                c = opened.connection
                with resource.session.restrict_writes(writes), backend.operation(c):
                    yield c,runtime
                resource.authorize('collective-release')
        return
    owner._require_open()
    runtime=owner._recover_active_runtime(workspace_id=backend.workspace)
    with WindowsCoreFilePin(backend.path) as pin:
        with open_existing_native_core_connection(backend.path,_post_write_pin=pin) as opened:
            c=opened.connection;metadata=require_current_schema(c)
            if metadata.core_id!=owner.authority_facts.core_id.bytes:
                raise SubstrateConfigurationError('collective core owner differs')
            proof=dict(connection=c,pin=pin,schema=metadata,cookie=c.execute('PRAGMA schema_version').fetchone()[0],thread=threading.get_ident(),failed=False)
            forbidden={getattr(sqlite3,n) for n in ('SQLITE_CREATE_INDEX','SQLITE_CREATE_TABLE','SQLITE_CREATE_TEMP_INDEX','SQLITE_CREATE_TEMP_TABLE','SQLITE_CREATE_TEMP_TRIGGER','SQLITE_CREATE_TEMP_VIEW','SQLITE_CREATE_TRIGGER','SQLITE_CREATE_VIEW','SQLITE_DROP_INDEX','SQLITE_DROP_TABLE','SQLITE_DROP_TEMP_INDEX','SQLITE_DROP_TEMP_TABLE','SQLITE_DROP_TEMP_TRIGGER','SQLITE_DROP_TEMP_VIEW','SQLITE_DROP_TRIGGER','SQLITE_DROP_VIEW','SQLITE_ALTER_TABLE','SQLITE_ATTACH','SQLITE_DETACH','SQLITE_REINDEX')}
            read_args={'table_info','table_xinfo','index_info','index_xinfo','index_list','foreign_key_list','foreign_key_check','integrity_check','quick_check'}
            writes={'hc_publication','hc_source','hc_packet','hc_packet_motif','hc_event','hc_event_source','hc_event_label','hc_tracking'}
            writes.update(('pr_payload', 'pr_registry'))
            def authorize(action,arg1,arg2,database,trigger):
                unauthorized_write=action in (sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE) and not (
                    arg1 in writes or (arg1=='operations' and action==sqlite3.SQLITE_INSERT))
                if unauthorized_write or action in forbidden or (action==sqlite3.SQLITE_PRAGMA and arg2 is not None and str(arg1).lower() not in read_args):
                    proof['failed']=True;return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            c.set_authorizer(authorize);token=_proof.set(proof)
            try:
                with backend.operation(c):yield c,runtime
                schema(c)
                owner._revalidate_authority()
            finally:
                _proof.reset(token);c.set_authorizer(None)
                if c.in_transaction:c.execute('ROLLBACK')
