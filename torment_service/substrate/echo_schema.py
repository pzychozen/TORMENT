"""Explicit compact echo extension of the existing core, never an auto-upgrade."""
import json
from .errors import SubstrateSchemaCompatibilityError

CONTRACT = 'native-echo-sql/v1'
MIGRATION = 'TMS-ECHO-STORAGE-04-V1'
DETAIL = json.dumps({'contract': CONTRACT, 'kind': 'schema-extension', 'base': [1, 2]}, sort_keys=True, separators=(',', ':'))
DDL = {
 'he_workspace': '''CREATE TABLE he_workspace (workspace TEXT PRIMARY KEY REFERENCES hc_workspace(workspace), contract TEXT NOT NULL, maintenance_id BLOB NOT NULL REFERENCES maintenance_events(maintenance_id), archive_manifest TEXT NOT NULL CHECK(json_valid(archive_manifest))) STRICT''',
 'he_owner': '''CREATE TABLE he_owner (namespace BLOB PRIMARY KEY REFERENCES legacy_source_namespaces(legacy_source_namespace_id), receipt_namespace BLOB NOT NULL REFERENCES idempotency_namespaces(idempotency_namespace_id), workspace TEXT NOT NULL REFERENCES he_workspace(workspace), agent TEXT NOT NULL, dimension INTEGER NOT NULL CHECK(dimension>0), UNIQUE(workspace,agent)) STRICT''',
 'he_delivery': '''CREATE TABLE he_delivery (namespace BLOB NOT NULL REFERENCES he_owner(namespace), delivery_key TEXT NOT NULL, native_key TEXT NOT NULL, event_id TEXT NOT NULL, override_json TEXT NOT NULL CHECK(json_valid(override_json)), event_row BLOB REFERENCES hc_event(row_id), event_json TEXT CHECK(event_json IS NULL OR json_valid(event_json)), accepted_json TEXT NOT NULL CHECK(json_valid(accepted_json)), accepted_digest TEXT NOT NULL, complete_json TEXT CHECK(complete_json IS NULL OR json_valid(complete_json)), append_order INTEGER NOT NULL, PRIMARY KEY(namespace,delivery_key), UNIQUE(namespace,native_key), UNIQUE(namespace,event_id), UNIQUE(namespace,append_order), CHECK((event_row IS NULL)!=(event_json IS NULL))) STRICT''',
 'he_stage': '''CREATE TABLE he_stage (namespace BLOB NOT NULL, delivery_key TEXT NOT NULL, stage TEXT NOT NULL CHECK(stage IN ('ingested','successor','patched')), payload_json TEXT CHECK(payload_json IS NULL OR json_valid(payload_json)), operation_id BLOB REFERENCES operations(operation_id), payload_digest TEXT NOT NULL, PRIMARY KEY(namespace,delivery_key,stage), FOREIGN KEY(namespace,delivery_key) REFERENCES he_delivery(namespace,delivery_key), CHECK((operation_id IS NULL)!=(payload_json IS NULL))) STRICT''',
 'he_tracking': '''CREATE TABLE he_tracking (tracking_order INTEGER PRIMARY KEY, workspace TEXT NOT NULL REFERENCES he_workspace(workspace), agent TEXT NOT NULL, event_id TEXT NOT NULL, ts INTEGER NOT NULL, extras_json TEXT NOT NULL CHECK(json_valid(extras_json))) STRICT''',
 'he_pending': 'CREATE INDEX he_pending ON he_delivery(namespace,append_order) WHERE complete_json IS NULL',
 'he_order': 'CREATE INDEX he_order ON he_delivery(namespace,append_order)',
 'he_tracking_identity': 'CREATE INDEX he_tracking_identity ON he_tracking(workspace,agent,event_id)',
 'he_tracking_rate': 'CREATE INDEX he_tracking_rate ON he_tracking(workspace,agent,ts)',
}
TABLES = frozenset(k for k,v in DDL.items() if v.startswith('CREATE TABLE'))
INDEXES = frozenset(DDL)-TABLES

def catalog(c, tables, indexes):
    actual = dict(c.execute("SELECT name,sql FROM sqlite_master WHERE name GLOB 'he_*'"))
    if not actual: return tables,indexes
    if actual != DDL: raise SubstrateSchemaCompatibilityError('echo SQL catalogue differs')
    return tables|TABLES,indexes|INDEXES

def ledger(c, rows):
    found = [r for r in rows if r[0] == MIGRATION]
    present = c.execute("SELECT 1 FROM sqlite_master WHERE name='he_workspace'").fetchone()
    if bool(found)!=bool(present) or (found and (len(found)!=1 or found[0][:5]!=(MIGRATION,1,2,1,2))):
        raise SubstrateSchemaCompatibilityError('echo migration evidence differs')
    if found:
        from .schema import _validate_migration_maintenance
        _validate_migration_maintenance(c, found[0][5], DETAIL)
        if not c.execute('SELECT 1 FROM he_workspace LIMIT 1').fetchone() or c.execute('SELECT 1 FROM he_workspace WHERE contract!=? OR maintenance_id!=?',(CONTRACT,found[0][5])).fetchone():
            raise SubstrateSchemaCompatibilityError('echo workspace migration differs')
    return [r for r in rows if r[0]!=MIGRATION]
