# Original TORMENT compact echo storage — FUNCTIONAL-26

This adapts accepted Nornweave STORAGE-04/04A to the original runtime. It keeps
the original kernel, numerical carrier, echo successor, recurrence, recursive
locks and file-backed default. Nornweave runtime is unchanged.

An echo is an independent recipient experience of an eligible convergence
event. SQL stores the existing delivery decisions and progress; it does not
select new experiences, change strength or reconstruct comparison caches.

## Connection map

```mermaid
flowchart LR
  E[Qualified collective event] --> P[Existing echo policy]
  P --> D[NativeCollectiveDelivery]
  D --> I[Original private ingest at step zero]
  I --> R[Native PREPARED and COMPLETE receipts]
  D --> S[Original echo successor]
  D --> H[Optional he delivery and stage indexes]
  H --> R
  H --> S
  H --> E
  C[Original numerical continuation] --> H
```

| Responsibility | Original runtime source |
|---|---|
| Choice of file or SQL; original policy and rate accounting | `collective_policy.py`, `substrate/native_collective_delivery.py` |
| Exact optional schema and migration ledger | `substrate/echo_schema.py`, `substrate/schema.py` |
| Owner-qualified event/receipt/successor references, pending and tracking indexes | `substrate/echo_sql.py` |
| Existing source successor and strength/governance mutation, unchanged | `substrate/native_collective_echo_successor.py` |
| Original per-owner carrier and step-zero recovery | `numerical_continuity.py` |
| Standard Hive versus fast-Solo public operation admission | `public_runtime.py` (existing session execution policy) |
| Archived-file verification on reopen | `substrate/local_runtime.py` |
| Explicit original data-root/profile migration | `echo_storage.py`, F25 `storage_maintenance.py` |

All paths are relative to `torment_fabric/torment_service`. Qualified original
memory, representation and native operation records remain authoritative.
`he_owner` binds the private source namespace, receipt namespace, workspace,
agent and embedding dimension. Matching EIDs never establish shared ownership.

`he_delivery` retains the original accepted decision and recipient ordering.
An exact published collective event is referenced; a differing legitimate old
snapshot is preserved inline. `he_stage` references the original COMPLETE
receipt and, once committed, the semantic successor. It removes their duplicate
active payloads only after exact validation. Patched and final results remain
distinct. `he_tracking` preserves original timestamps and tracker order;
`he_pending` indexes unfinished deliveries.

## Access and continuation

The F24 admitted owner/transaction and physical-integrity lifetimes remain the
only qualification mechanism. Consecutive immutable delivery and continuation
reads share an existing receipt phase. That phase ends before cognition or
publication begins. No mutable authority is globally cached. Current owner,
source revision, namespace, schema and connection checks still execute, and
terminal physical/FK verification remains fresh.

The original continuation host enumerates SQL delivery identities lazily and
recovers pending echoes after installing its owner-qualified dispatcher and
before opening ordinary service. Each owner keeps its original carrier and
chronology. A step-zero echo does not substitute the host's higher step into
the timer. A completed retry does not repeat cognition. An accepted but
unstarted echo can perform its first cognition during recovery.

Indexed membership can materialize a plan, so startup qualifies that lookup
inside an existing owner receipt phase as well. A real PREPARED crash exposed
this adapter boundary; its regression and recovery from the preserved failed
home are included in the execution evidence.

Public operation preflight distinguishes the session's declared execution policy
from the mere presence of a session. F24's standard Hive admitted session can
perform collective delivery; the existing fast-Solo operation limits remain.
The actual HTTP witness reproduced and verified this correction.

Original pre-PREPARED uncertainty remains a refusal. No missing process-local
world history, convergence vectors or cooldown history is reconstructed.
Full original numerical-chain qualification remains; it is not replaced by
Nornweave's distinct continuation or receipt-progress implementation.

## Explicit closed-home maintenance

Activate `torment` in Command Prompt, enter the original `torment_fabric`
directory, and close the home and all writers. Supply the original creator's
qualified profile JSON and exact workspace. Never point this at an active
operator home. Migration does not start from application startup.

```bat
python -m torment_service.collective_storage migrate --home "C:\path\data" --profile "C:\path\profile.json" --workspace repair_hive --backup-directory "C:\path\collective-preimage" --confirm-offline
python -m torment_service.echo_storage migrate --home "C:\path\data" --profile "C:\path\profile.json" --workspace repair_hive --backup-directory "C:\path\echo-preimage" --confirm-offline
python -m torment_service.echo_storage export --home "C:\path\data" --profile "C:\path\profile.json" --workspace repair_hive --destination "C:\path\echo-export" --confirm-offline
python -m torment_service.echo_storage rollback --backup-directory "C:\path\echo-preimage" --confirm-offline
```

Collective SQL is a prerequisite; proposal SQL is independently optional.
Migration refuses unfinished native, collective/proposal or compound echo
operations. Recover those with the existing host first. The admitted Genesis
roster supplies ownership. Unqualified old files are retained and reported,
not guessed into a character's namespace.

Cutover is transactional. Original files remain immutable archival evidence,
checked against their manifest on reopen. SQL becomes the sole active echo
writer. Export reconstructs inspectable stage/tracker records from qualified
references and does not change the active backend.

Rollback is protected **pre-use rollback**, not a general post-use downgrade.
It restores the coherent core preimage only while the cutover fingerprint is
unchanged. It refuses to discard later operations. Keep the backup, current
home and export; do not overwrite newer experiences with an old database.

## Supported configurations

- File stores: existing default and compatibility route.
- Collective SQL with file proposals and SQL echoes: supported partial cutover.
- Collective/proposal/echo SQL: supported full cutover.
- Collective/proposal SQL with file echoes: accepted F25 route remains valid.

Backend selection is an explicit operational choice, not a character trait.
Necessary integrity scans grow with the shared core. Indexed stores do not
promise that every operation becomes faster. Measured tradeoffs and remaining
costs accompany the executed report; no defaults or timeout values changed.

## Executed results

27 distinct checks passed; exact original F25/F26 numerical/query/SRG equality; five real process-exit boundaries; F25-created-home compatibility; actual generated Researcher/Builder, CPU BGE and 9 Claude generations through TCP. Two live file-backed recipient deliveries survived SQL migration; new SQL echo delivery passed the engineering application fixtures, while the live new event remained below its unchanged eligibility threshold. See [report](C:/TORMENT/diagnostics/FUNCTIONAL_26_ORIGINAL_ECHO_20261212/REPORT.md) for measured tradeoffs and retained limitations.


[Complete measured report](C:/TORMENT/diagnostics/FUNCTIONAL_26_ORIGINAL_ECHO_20261212/REPORT.md).
