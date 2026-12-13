"""Read original qualified completed publications, without a new history clock."""
from .substrate import native_public_mutation_receipts as r
def completed_records(runtime,config):
    store=r.NativePublicMutationReceiptStore(runtime.native_owner);result=[]
    with store._open(config['workspace'],config['agent']) as (connection,namespace):
        connection.execute('BEGIN')
        try:
            rows=connection.execute('SELECT idempotency_key FROM operations WHERE idempotency_namespace_id=? AND operation_kind=? ORDER BY rowid',
                (namespace.bytes,r._COMPLETE_KIND)).fetchall()
            def read(stage,key):
                row=connection.execute('SELECT canonical_intent_json FROM operations WHERE idempotency_namespace_id=? AND idempotency_key=?',
                    (namespace.bytes,r._key(stage,key))).fetchone()
                return None if row is None else row[0]
            for row in rows:
                key=row[0].split(':',2)[2]
                reservation=r._decode_reservation(read('RESERVED',key))
                if (reservation.workspace_id!=config['workspace'] or reservation.agent_id!=config['agent']
                    or reservation.payload['native_core_id']!=config['home_instance_id'] or reservation.native_operation_key!=key):
                    raise ValueError('Reflection receipt ownership differs')
                outer=r._decode_prepared_payload(read('PREPARED',key),reservation)
                prepared=r._decode_prepared(read('PREPARED',key),reservation)
                complete=r._decode_complete(read('COMPLETE',key),reservation,expected_prepared_digest=outer['prepared_digest'],
                    expected_continuation_digest=(outer.get('continuation') or {}).get('digest'))
                result.append((reservation,prepared,complete))
            connection.execute('COMMIT')
        except BaseException:
            if connection.in_transaction:connection.execute('ROLLBACK')
            raise
    return result
