> Current update: original stage 7 storage parity is complete within F24–F26 verified scopes. [F26 operation and evidence](ECHO_SQL_STORAGE.md). Stage 8 acceptance is prepared; historical review text below is preserved.

> Current update: F24 qualification and F25 collective/proposal SQL parity are complete within their verified scope. [F25 commands and evidence](COLLECTIVE_PROPOSAL_SQL.md). Echo STORAGE-04/04A remains next. Earlier review text below is historical.

> Current update: the qualification/integrity slice is completed in [FUNCTIONAL-24](STORAGE_QUALIFICATION_LIFETIMES.md). The F23 review below is retained as historical sequencing evidence. SQL adaptation remains pending.

# Stage 7 review — original storage parity

Review only, after FUNCTIONAL-23 communication verification. No storage implementation, schema change, migration or new performance campaign occurred. Original file-backed publication remains functional, with R19/R25/F17/F19 recovery; the accepted Nornweave engineering is a reference to adapt, not a replacement kernel.

## Current connections and proposed sequence

| Slice | Already present in original | Remaining adaptation |
|---|---|---|
| Qualification and physical integrity (01B/03) | `substrate/admitted_runtime.py`, pinned core, live session and owner operation hooks; F19 exclusive numerical ownership and recursive locks | Standard owner methods still open fresh contexts when `_admitted_runtime` is absent. Nornweave always enters the established `owner_operation` boundary, with qualified host scopes and complete physical/FK integrity reuse. Adapt that lifetime to the original host first; preserve fresh authority/source checks and fresh terminal verification. |
| Collective publication (01A) | F17 operation-bound frozen decisions and identities, original files and recovery | Optional `collective_sql`, schema and pending-index owners, with original runtime/host qualification and explicit reversible closed-home migration. Preserve file backend. |
| Proposals (02 + 03 together) | R19 coordinated proposal/counter publication, exact identities and recovery | Optional `proposal_sql` and indexed event/status ownership. Never land the historical STORAGE-02 intermediate state without STORAGE-03 integrity coverage: that introduced an application-wide regression. |
| Echoes and access (04/04A) | Qualified recipient delivery, source provenance, step-zero semantics, successor and compound recovery | Optional `echo_sql` references/tracking plus existing admitted access phases. Preserve independent owner carriers and locks; do not reconstruct lost comparison vectors/cooldowns. Apply the accepted access consolidation with its corresponding backend, not as another framework. |

The source comparison confirms the explicit difference in `substrate/schema.py`: original physical checks issue `PRAGMA integrity_check` / `foreign_key_check` directly; accepted Nornweave first asks the existing `post_write_health.physical_lifetime` for complete reusable coverage. This is physical health evidence, not permission to reuse mutable source governance or another owner's numerical state. Connection replacement, schema change, transaction boundaries and terminal verification must retain the accepted invalidation contract.

## Bounded next work

Start with original **01B/03 qualification lifetime adaptation**, without migrating stores yet. Use original standard Solo, fast Solo and Hive fixtures and the actual original host/continuation locks. Recover the exact connection/owner epochs from those implementations before importing the Nornweave host wrapper. Verify exact source order, scores, numerical carriers, recovery, changed authority/schema/connection and terminal corruption detection. Compare matched disposable homes against the preserved F23 baseline. Provider expression is not an acceptance condition.

Then qualify explicit collective and proposal SQL migration with the same established physical-integrity lifetime; finally adapt compact echo storage and access together. Keep each step bounded and recoverable. No default backend change or operator-home migration is implied by this review. Existing legitimate file stores must remain usable.

The F23 live witness measured ordinary query calls at 2.830–7.019 seconds, ordinary write requests including one completed retry at 4.115–23.796 seconds, and reflection actions up to 27.981 seconds. These are functional TCP measurements, not an exclusive SQL profile or proof that storage alone explains all latency. F22 separately observed operations over the unchanged 30-second client timeout. Reuse accepted STORAGE profiling procedures to separate qualification, SQLite, lock and numerical costs rather than extending the timeout.

## Preserve and defer

Full PREPARED numerical carriers, completed receipts and `numerical_continuity.inspect`/`reflection_records.completed_records` history reads support actual restart and thought continuity. They are not redundant blobs that can be dropped. History pruning, compression and payload sharing need separate evidence/design; they are not part of this parity transfer. Small identity/role/affect JSON stores, Archive, legacy motif/deep files and communication receipts have no newly demonstrated migration requirement.

The existing remaining-store inventory remains applicable: `STORAGE_MAP.md`, `NATIVE_QUALIFICATION_LIFETIME.md`, `PHYSICAL_INTEGRITY_LIFETIME.md`, and the accepted `STORAGE_04A_ACCESS_20261211/REMAINING_STORAGE.md`. No geometric question, kernel change, tuning or character decision is needed for the established storage engineering. Any conflict with the original host's persistence boundary must be resolved explicitly before implementation.

Stage 6 is complete within its documented provider/device scope. Stage 7 is reviewed and **not implemented**; final cross-repository completion and Brainvision remain later.
