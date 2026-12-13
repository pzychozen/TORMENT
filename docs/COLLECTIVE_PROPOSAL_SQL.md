# Original collective and proposal SQLite backends

FUNCTIONAL-25 / parity 7B–7C adapts accepted Nornweave STORAGE-01A and final
STORAGE-02/03 to original TORMENT. Selection is optional and persistent per
qualified workspace. File-backed installations remain the default. Numerical
continuation, character configuration and echo storage retain their existing owners.

```mermaid
flowchart LR
  A[Original admitted experience and numerical carrier] --> B[Original collective / general proposal decisions]
  B --> C{Explicit workspace backend}
  C --> D[Existing coordinated files]
  C --> E[Selected native core: hc and pr tables]
  E --> F[Indexed records and frozen operation references]
  F --> G[Existing convergence, query, proposal and recovery consumers]
  H[F24 admitted operation and physical integrity lifetime] --> E
```

## Original runtime connections

| Owner / source | Applied connection |
|---|---|
| `CollectiveField`, `ConvergencePersistenceTracker` | Read, publish, warm bounded metadata, count, resolve events and track original convergence through the explicitly selected store |
| `NativePublicMutationReceiptStore.reserve` | New operations record their publication contract; historical file receipts retain their original contract |
| `NativePublicIngestExecutor` | Dispatches the frozen contract to file or SQL publication after original memory formation |
| `SqlCollectivePublication` | Freezes original packet/event/tracker decisions as invisible rows; atomically publishes them; resumes the original proposal UUID/outcome; indexed completion |
| `ProposalRegistry` and Fabric proposal readers | One immutable proposal payload per independent UUID; ordered registry/status events; bounded ID/status reads; original approval/rejection/quorum materializers |
| `NativeGeneralProposalRecovery` | Payload references and indexed PLAN/APPLIED progress; exact R19 identity-counter transitions remain owned by `IdentityStore` |
| `collective_qualification`, F24 `AdmittedRuntime` / `LiveSession` | One legitimate operation/connection lifetime; fresh mutable authority and source checks, exact schema catalogue, fresh terminal physical/FK verification |
| Original `storage_maintenance` | Explicit original data root, qualified profile and workspace; existing closed-home owner; no kernel/model or Nornweave home wrapper |

The `hc_*` and `pr_*` schemas, precision, ordering and publication contracts are
the accepted implementations. They do not import Nornweave's numerical codec,
receipt-progress format, echo schema, RH, Carry or IME. Original complete
operation receipts and original numerical carriers remain intact.

General and collective proposals stay distinct. General eligibility, rate
windows, minimum gaps, source facts and exact counter transitions are unchanged.
Independent experiences retain independent UUIDs even with identical content.
Collective convergence and optional-proposal fail-soft/uncertain-effect handling
retain their original decisions. Shared-memory materialization remains available
only at its existing qualified seam; SQL selection does not activate refused
native public approval/quorum fallthrough.

## Explicit closed-home migration

Use Command Prompt, `conda activate torment`, and the original `torment_fabric`
directory. Close the home and older direct writers. Use the profile JSON produced
by the original supported setup and the exact original workspace identity.

```bat
python -m torment_service.collective_storage migrate --home C:\path\to\native-root --profile C:\path\to\profile.json --workspace existing-workspace --backup-directory C:\path\to\new-collective-backup --confirm-offline
python -m torment_service.proposal_storage migrate --home C:\path\to\native-root --profile C:\path\to\profile.json --workspace existing-workspace --backup-directory C:\path\to\new-proposal-backup --confirm-offline
```

Neither launcher nor creator migrates automatically. Each command qualifies the
existing deployment, refuses unfinished operations, verifies a coherent core and
home preimage, then commits the exact schema extension and selection. A completed
retry reports `ALREADY_MIGRATED`. Original JSONL files become immutable archival
evidence; they are not a second active authority. New packet/event/tracker rows
are their frozen publication rows, not duplicated payload snapshots. Proposal
PLANS and collective carriers reference the single immutable proposal payload.
Historic receipt strings are never rewritten. Unknown historical source bindings
remain unresolved; matching EIDs alone never supply ownership.

Reversal is **pre-use rollback**, matching the accepted proposal contract. Reverse
the last migration first, while the logical database still matches its recorded
cutover:

```bat
python -m torment_service.proposal_storage rollback --backup-directory C:\path\to\new-proposal-backup --confirm-offline
python -m torment_service.collective_storage rollback --backup-directory C:\path\to\new-collective-backup --confirm-offline
```

Rollback refuses to discard later experiences/publications. After further work,
the explicit `export` action writes current records to a separate directory; it
does not switch backends or claim a lossless post-use downgrade of operation
receipts. Preserve both the current home and backup. Do not restore an old core
over a character that has continued evolving.

```bat
python -m torment_service.proposal_storage export --home C:\path\to\native-root --profile C:\path\to\profile.json --workspace existing-workspace --destination C:\path\to\new-proposal-export --confirm-offline
python -m torment_service.collective_storage export --home C:\path\to\native-root --profile C:\path\to\profile.json --workspace existing-workspace --destination C:\path\to\new-collective-export --confirm-offline
```

## Preserved boundaries

- The supported application retains outer host, recursive character and workspace
  publication lock ownership. Transactional storage does not share numerical
  state between characters or replay cognition.
- Physical integrity, exact structural schema, current authority/source checks
  and recovery consistency remain separate responsibilities. Necessary fresh
  terminal scans still grow with database size; no validation is disabled.
- Comparison vectors and detector cooldowns remain process-local. Restart warms
  packet metadata but does not reconstruct lost comparison history.
- Retained archival files are checked on startup. An obsolete direct JSONL writer
  that ignores native home ownership cannot be fenced by SQLite; it must remain
  closed. Changed archival bytes are refused, not silently reconciled.
- Rollback is intentionally bounded to an unused cutover. No operator home is
  migrated by this work. No pruning, compression or default backend change.
- F24's small startup/completed-replay regressions remain recorded. Echo storage
  and consolidated access (STORAGE-04/04A) remain the next separate slice.

## Reproduction and evidence

The external FUNCTIONAL-25 evidence preserves F24 source snapshots, source
preimages/diff, exact original creator exports, focused tests, raw SQL call chains,
matched profiles, process-exit recovery, CPU BGE/Claude TCP requests/responses and
checked archives. Timings use sequential independent disposable homes. Structural
proposal histories are separately labelled; actual public-ingestion history and
live typed conversation/thought retention are separately exercised. The fixed-age
semantic fixture is used only for numerical/score equality, never timing claims.

Private reflection captures remain internal engineering evidence. Ordinary
conversation presentation contains no internal reflection bodies; voluntary
character speech remains unchanged. Context delivery is verified against the
actual selected native memories, not required words in Claude's answer.

## Executed qualification

33 focused checks passed. Exact F24 numerical carriers,
retrieval selection/order/scores and SRG state matched in the independent fixed-input
comparison. Real process-exit recovery passed in Standard Solo, Fast Solo and Hive;
the Hive exit occurred after committed SQL collective effects. Completed replay did
not repeat cognition, and the next experience advanced the original model while
preserving the other owner.

Actual unchanged HTML-generated Researcher/Builder clients used CPU BGE and Claude
over local TCP (12 real generations). File-era typed exchanges
and retained thoughts survived explicit closed-home migration, ordinary recall and
continued reflection. A further restart verified numerical state after SQL-backed
conversation. Exact selected native context reached Claude; no response wording
was required. Private reflection bodies were absent from ordinary presentation.

At 10,000 structural proposals, publication measured 329
→ 111 ms and exact-ID lookup 367
→ 105 ms. Ordinary Hive ingestion measured
2.643 → 3.049 s and retrieval
0.727 → 1.181 s. Necessary full-core physical
checks impose a larger-history cost; they were preserved. No default adoption or
operator-home migration occurred. Full measurements and remaining costs are in the
external report.


[Complete report and raw evidence](C:/TORMENT/diagnostics/FUNCTIONAL_25_ORIGINAL_SQL_20261212/REPORT.md).
