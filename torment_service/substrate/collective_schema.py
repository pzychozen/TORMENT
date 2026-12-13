"""Explicit STORAGE-01A extension of the existing native v1.2 schema.

The Genesis base-schema witness stays intact, as with receipt-progress. This
extension has its own exact catalogue and native migration/maintenance record.
It is never installed by opening a runtime.
"""
import json
from .errors import SubstrateSchemaCompatibilityError

CONTRACT = 'native-collective-sql/v1'
MIGRATION = 'TMS-COLLECTIVE-STORAGE-01A-V1'
DETAIL = json.dumps({'contract':CONTRACT,'kind':'schema-extension','base':[1,2]},sort_keys=True,separators=(',',':'))
DDL = {
'hc_workspace': '''CREATE TABLE hc_workspace (workspace TEXT PRIMARY KEY, contract TEXT NOT NULL, maintenance_id BLOB NOT NULL REFERENCES maintenance_events(maintenance_id), archive_manifest TEXT NOT NULL CHECK(json_valid(archive_manifest))) STRICT''',
'hc_source': '''CREATE TABLE hc_source (source_id BLOB PRIMARY KEY CHECK(length(source_id)=16), namespace BLOB NOT NULL REFERENCES legacy_source_namespaces(legacy_source_namespace_id), object_id BLOB NOT NULL REFERENCES objects(object_id), revision_id BLOB NOT NULL REFERENCES object_revisions(object_revision_id), eid INTEGER NOT NULL, route_key TEXT NOT NULL, UNIQUE(namespace,object_id,revision_id,route_key)) STRICT''',
'hc_publication': '''CREATE TABLE hc_publication (publication_id BLOB PRIMARY KEY CHECK(length(publication_id)=16), workspace TEXT NOT NULL REFERENCES hc_workspace(workspace), namespace BLOB NOT NULL REFERENCES idempotency_namespaces(idempotency_namespace_id), operation_key TEXT NOT NULL, parent_json TEXT NOT NULL CHECK(json_valid(parent_json)), source_id BLOB NOT NULL REFERENCES hc_source(source_id), plan_digest TEXT NOT NULL, plan_metadata TEXT NOT NULL CHECK(json_valid(plan_metadata)), lifecycle TEXT NOT NULL CHECK(lifecycle IN ('PLANNED','SQL_PUBLISHED','COMPLETE')), publication_order INTEGER NOT NULL, proposal_bytes BLOB, proposal_outcome TEXT CHECK(proposal_outcome IS NULL OR json_valid(proposal_outcome)), UNIQUE(namespace,operation_key), UNIQUE(workspace,publication_order)) STRICT''',
'hc_packet': '''CREATE TABLE hc_packet (row_id BLOB PRIMARY KEY CHECK(length(row_id)=16), workspace TEXT NOT NULL REFERENCES hc_workspace(workspace), publication_id BLOB REFERENCES hc_publication(publication_id), packet_id TEXT NOT NULL, domain_id TEXT NOT NULL, agent_id TEXT NOT NULL, source_eid INTEGER NOT NULL, source_id BLOB REFERENCES hc_source(source_id), ts INTEGER NOT NULL, append_order INTEGER NOT NULL, snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)), published INTEGER NOT NULL CHECK(published IN (0,1)), UNIQUE(workspace,append_order)) STRICT''',
'hc_packet_motif': '''CREATE TABLE hc_packet_motif (packet_row BLOB NOT NULL REFERENCES hc_packet(row_id), ordinal INTEGER NOT NULL, label_json TEXT NOT NULL CHECK(json_valid(label_json)), PRIMARY KEY(packet_row,ordinal)) STRICT''',
'hc_event': '''CREATE TABLE hc_event (row_id BLOB PRIMARY KEY CHECK(length(row_id)=16), workspace TEXT NOT NULL REFERENCES hc_workspace(workspace), publication_id BLOB REFERENCES hc_publication(publication_id), event_id TEXT NOT NULL, domain_id TEXT NOT NULL, ts_start INTEGER NOT NULL, ts_end INTEGER NOT NULL, append_order INTEGER NOT NULL, snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)), published INTEGER NOT NULL CHECK(published IN (0,1)), UNIQUE(workspace,append_order)) STRICT''',
'hc_event_source': '''CREATE TABLE hc_event_source (event_row BLOB NOT NULL REFERENCES hc_event(row_id), ordinal INTEGER NOT NULL, packet_row BLOB REFERENCES hc_packet(row_id), packet_id_json TEXT NOT NULL CHECK(json_valid(packet_id_json)), eid_json TEXT NOT NULL CHECK(json_valid(eid_json)), PRIMARY KEY(event_row,ordinal)) STRICT''',
'hc_event_label': '''CREATE TABLE hc_event_label (event_row BLOB NOT NULL REFERENCES hc_event(row_id), kind TEXT NOT NULL CHECK(kind IN ('participating_agents','dominant_motifs')), ordinal INTEGER NOT NULL, label_json TEXT NOT NULL CHECK(json_valid(label_json)), PRIMARY KEY(event_row,kind,ordinal)) STRICT''',
'hc_tracking': '''CREATE TABLE hc_tracking (row_id BLOB PRIMARY KEY CHECK(length(row_id)=16), workspace TEXT NOT NULL REFERENCES hc_workspace(workspace), publication_id BLOB REFERENCES hc_publication(publication_id), kind TEXT NOT NULL CHECK(kind IN ('pattern','proposed')), event_id TEXT NOT NULL, pattern_key TEXT, domain_id TEXT, ts INTEGER NOT NULL, append_order INTEGER NOT NULL, extras_json TEXT NOT NULL CHECK(json_valid(extras_json)), published INTEGER NOT NULL CHECK(published IN (0,1)), UNIQUE(workspace,append_order)) STRICT''',
'hc_legacy_row': '''CREATE TABLE hc_legacy_row (artifact_id BLOB NOT NULL REFERENCES legacy_artifacts(legacy_artifact_id), ordinal INTEGER NOT NULL, byte_offset INTEGER NOT NULL, byte_length INTEGER NOT NULL, disposition TEXT NOT NULL, resolved_row BLOB, PRIMARY KEY(artifact_id,ordinal)) STRICT''',
'hc_pending': "CREATE INDEX hc_pending ON hc_publication(workspace,publication_order) WHERE lifecycle!='COMPLETE'",
'hc_packet_recent': 'CREATE INDEX hc_packet_recent ON hc_packet(workspace,published,append_order)',
'hc_packet_domain': 'CREATE INDEX hc_packet_domain ON hc_packet(workspace,published,domain_id,append_order)',
'hc_packet_identity': 'CREATE INDEX hc_packet_identity ON hc_packet(workspace,packet_id,append_order)',
'hc_packet_publication': 'CREATE UNIQUE INDEX hc_packet_publication ON hc_packet(publication_id) WHERE publication_id IS NOT NULL',
'hc_event_recent': 'CREATE INDEX hc_event_recent ON hc_event(workspace,published,append_order)',
'hc_event_domain': 'CREATE INDEX hc_event_domain ON hc_event(workspace,published,domain_id,append_order)',
'hc_event_identity': 'CREATE INDEX hc_event_identity ON hc_event(workspace,event_id,append_order)',
'hc_event_publication': 'CREATE UNIQUE INDEX hc_event_publication ON hc_event(publication_id) WHERE publication_id IS NOT NULL',
'hc_tracking_count': 'CREATE INDEX hc_tracking_count ON hc_tracking(workspace,published,kind,pattern_key,ts)',
'hc_tracking_event': 'CREATE INDEX hc_tracking_event ON hc_tracking(workspace,published,kind,event_id)',
'hc_tracking_domain': 'CREATE INDEX hc_tracking_domain ON hc_tracking(workspace,published,kind,domain_id,ts)',
'hc_tracking_publication': 'CREATE UNIQUE INDEX hc_tracking_publication ON hc_tracking(publication_id,kind) WHERE publication_id IS NOT NULL',
}
TABLES=frozenset(k for k,v in DDL.items() if v.startswith('CREATE TABLE'))
INDEXES=frozenset(DDL)-TABLES

def catalog(connection,tables,indexes):
    actual=dict(connection.execute("SELECT name,sql FROM sqlite_master WHERE name GLOB 'hc_*'"))
    if not actual:return tables,indexes
    if actual!=DDL:raise SubstrateSchemaCompatibilityError('collective SQL catalogue differs')
    return tables|TABLES,indexes|INDEXES

def ledger(connection,rows):
    """Validate this additive migration; leave base history validation unchanged."""
    found=[r for r in rows if r[0]==MIGRATION]
    present=connection.execute("SELECT 1 FROM sqlite_master WHERE name='hc_workspace'").fetchone()
    if bool(found)!=bool(present) or (found and (len(found)!=1 or found[0][:5]!=(MIGRATION,1,2,1,2))):
        raise SubstrateSchemaCompatibilityError('collective migration evidence differs')
    if found:
        from .schema import _validate_migration_maintenance
        _validate_migration_maintenance(connection,found[0][5],DETAIL)
        if not connection.execute('SELECT 1 FROM hc_workspace LIMIT 1').fetchone():
            raise SubstrateSchemaCompatibilityError('collective migration workspace missing')
        if connection.execute('SELECT 1 FROM hc_workspace WHERE contract!=? OR maintenance_id!=?',(CONTRACT,found[0][5])).fetchone():
            raise SubstrateSchemaCompatibilityError('collective workspace migration binding differs')
    return [r for r in rows if r[0]!=MIGRATION]
