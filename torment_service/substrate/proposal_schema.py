"""Explicit proposal storage extension; opening a home never installs it."""
import json
from .errors import SubstrateSchemaCompatibilityError

CONTRACT = 'native-proposal-sql/v1'
MIGRATION = 'TMS-PROPOSAL-STORAGE-02-V1'
DETAIL = json.dumps({'contract': CONTRACT, 'kind': 'schema-extension', 'base': [1, 2]}, sort_keys=True, separators=(',', ':'))
DDL = {
    'pr_workspace': '''CREATE TABLE pr_workspace (workspace TEXT PRIMARY KEY, contract TEXT NOT NULL, maintenance_id BLOB NOT NULL REFERENCES maintenance_events(maintenance_id), archive_manifest TEXT NOT NULL CHECK(json_valid(archive_manifest))) STRICT''',
    'pr_payload': '''CREATE TABLE pr_payload (payload_id BLOB PRIMARY KEY CHECK(length(payload_id)=16), workspace TEXT NOT NULL REFERENCES pr_workspace(workspace), domain_id TEXT NOT NULL, proposal_id TEXT NOT NULL, original_json TEXT NOT NULL CHECK(json_valid(original_json)), original_sha256 TEXT NOT NULL, UNIQUE(workspace,domain_id,proposal_id)) STRICT''',
    'pr_registry': '''CREATE TABLE pr_registry (payload_id BLOB PRIMARY KEY REFERENCES pr_payload(payload_id), workspace TEXT NOT NULL, domain_id TEXT NOT NULL, proposal_id TEXT NOT NULL, created_ts INTEGER NOT NULL, append_order INTEGER NOT NULL, effective_status TEXT NOT NULL, effective_note TEXT, effective_ts INTEGER, UNIQUE(workspace,domain_id,proposal_id), UNIQUE(workspace,domain_id,append_order)) STRICT''',
    'pr_event': '''CREATE TABLE pr_event (event_order INTEGER PRIMARY KEY, workspace TEXT NOT NULL REFERENCES pr_workspace(workspace), domain_id TEXT NOT NULL, proposal_id TEXT NOT NULL, event_json TEXT NOT NULL CHECK(json_valid(event_json))) STRICT''',
    'pr_recovery': '''CREATE TABLE pr_recovery (namespace BLOB NOT NULL REFERENCES idempotency_namespaces(idempotency_namespace_id), operation_key TEXT NOT NULL, plan_order INTEGER NOT NULL, applied INTEGER NOT NULL CHECK(applied IN (0,1)), PRIMARY KEY(namespace,operation_key)) STRICT''',
    'pr_pending': "CREATE INDEX pr_pending ON pr_registry(workspace,domain_id,created_ts,append_order) WHERE effective_status='pending'",
    'pr_order': 'CREATE INDEX pr_order ON pr_registry(workspace,domain_id,append_order)',
    'pr_status': 'CREATE INDEX pr_status ON pr_registry(workspace,domain_id,effective_status,created_ts DESC,append_order)',
    'pr_recent': 'CREATE INDEX pr_recent ON pr_registry(workspace,domain_id,created_ts DESC,append_order)',
    'pr_event_identity': 'CREATE INDEX pr_event_identity ON pr_event(workspace,domain_id,proposal_id,event_order)',
    'pr_recovery_pending': 'CREATE INDEX pr_recovery_pending ON pr_recovery(namespace,plan_order) WHERE applied=0',
    'pr_recovery_order': 'CREATE INDEX pr_recovery_order ON pr_recovery(namespace,plan_order)',
}
TABLES = frozenset(k for k, v in DDL.items() if v.startswith('CREATE TABLE'))
INDEXES = frozenset(DDL) - TABLES

def catalog(connection, tables, indexes):
    actual = dict(connection.execute("SELECT name,sql FROM sqlite_master WHERE name GLOB 'pr_*'"))
    if not actual:
        return tables, indexes
    if actual != DDL:
        raise SubstrateSchemaCompatibilityError('proposal SQL catalogue differs')
    return tables | TABLES, indexes | INDEXES

def ledger(connection, rows):
    found = [r for r in rows if r[0] == MIGRATION]
    present = connection.execute("SELECT 1 FROM sqlite_master WHERE name='pr_workspace'").fetchone()
    if bool(found) != bool(present) or (found and (len(found) != 1 or found[0][:5] != (MIGRATION, 1, 2, 1, 2))):
        raise SubstrateSchemaCompatibilityError('proposal migration evidence differs')
    if found:
        from .schema import _validate_migration_maintenance
        _validate_migration_maintenance(connection, found[0][5], DETAIL)
        if not connection.execute('SELECT 1 FROM pr_workspace LIMIT 1').fetchone():
            raise SubstrateSchemaCompatibilityError('proposal workspace missing')
        if connection.execute('SELECT 1 FROM pr_workspace WHERE contract!=? OR maintenance_id!=?', (CONTRACT, found[0][5])).fetchone():
            raise SubstrateSchemaCompatibilityError('proposal workspace migration differs')
    return [r for r in rows if r[0] != MIGRATION]
