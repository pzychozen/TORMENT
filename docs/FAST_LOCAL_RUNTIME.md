# Original TORMENT: fast local memory gateway

This release adds an explicit Windows local memory interface while retaining
the original standard routes. `run_local.cmd` accepts original Spine requests
and returns their response envelopes. It does not generate a character's reply
or connect an existing chat client to fast mode automatically.

## Supported modes

| Mode | Intended use |
| --- | --- |
| `fast-solo` | One admitted local Genesis private character, one owning execution thread, same Windows account and stable local profile |
| `standard` | Original legacy, shared and multi-character routes, existing REST/MCP and chat integrations |

Fast mode accepts that character's private `ingest` and ordinary `query_memory`.
It keeps the existing eligibility, ranking, trust rules, settings and mathematics.
Use standard mode for other operations. Existing REST/MCP/chat clients retain
their original behavior and do **not** automatically receive the measured speedup.

This fast-mode qualification does not cover cross-account operation, network
homes, volume aliases, profile redirection/relocation, POSIX fast mode or long
histories. It is not a general concurrent-server replacement.

## Create a new character with the existing HTML

Use the existing `torment` conda environment and dependencies described in the
repository README. The launcher activates that environment; it installs nothing.
Keep the required embedding model available locally. The release installation
check used cached **BAAI/bge-small-en-v1.5, 384 values, CPU**, with strict embedding
selection and network/model downloads disabled. Keep the embedding lane in the
export, Genesis and subsequent runtime identical.

1. Open [`start/torment_character_creator.html`](../start/torment_character_creator.html)
   locally in a browser. Choose Solo, enter the authored character and workspace,
   and select a new empty/absent absolute Windows home. Use its canonical lowercase
   path in the export. Keep compression off for the creator's qualified fresh
   Genesis profile; retain the other authored settings from the export.
2. Generate and export the setup. Save its **Step 1 Native Genesis request** as
   UTF-8 JSON outside the character home. Keep the exported setup document and
   environment alongside it. The request contains the intended character/seed;
   do not replace it with a separate personality prompt for the gateway.
3. In Command Prompt, activate `torment` and change to this repository. Use only
   the export's **WINDOWS CMD** sections. Complete **Step 2 offline Genesis**,
   substituting quoted absolute request, intent and profile filenames outside
   the data root. Its offline statement means the service, MCP, direct tools,
   Fabric hosts, root jobs and public listener are absent throughout creation.
   The browser and the confirmation flag do not perform a process census.
4. After Genesis succeeds, load the export's **Step 3 environment** and complete
   the `prepare`, `create` and `verify` initial policy commands. For fast mode,
   stop before the generated `&& python -m torment_service` server launch. Start
   the local gateway below instead. Keep the saved policy request for setup retry.

For example, after saving the actual exported request and verifying its offline
conditions (replace these example paths and workspace with your export):

```bat
call conda activate torment
cd /d C:\path\to\TORMENT
set "TORMENT_EMBED_PROVIDER=st"
set "TORMENT_EMBED_MODEL=BAAI/bge-small-en-v1.5"
set "TORMENT_EMBED_STRICT=1"
set "TORMENT_EMBED_DEVICE=cpu"
python -m torment_service.native_genesis create --request "C:\torment-setup\mara\request.json" --intent "C:\torment-setup\mara\intent.json" --operator-attestation "I confirm all listed offline conditions for this root throughout creation." --issuer-reference "local-human-operator" --public-listener http://127.0.0.1:8787 --confirm-all-offline-conditions --profile-out "C:\torment-setup\mara\profile.json"
```

Load the generated character/feature environment from Step 3, including its
`TORMENT_DATA_DIR`. Clear stale `TORMENT_PROFILE` and
`TORMENT_ADMISSION_DESCRIPTOR_PATH` as that export instructs. Then:

```bat
python -m torment_service.domain_policy_setup prepare --data-root "%TORMENT_DATA_DIR%" --workspace "mara" --posture solo_private_v1 --request "C:\torment-setup\mara\policy.json"
python -m torment_service.domain_policy_setup create --data-root "%TORMENT_DATA_DIR%" --workspace "mara" --posture solo_private_v1 --request "C:\torment-setup\mara\policy.json"
python -m torment_service.domain_policy_setup verify --data-root "%TORMENT_DATA_DIR%" --workspace "mara" --posture solo_private_v1 --request "C:\torment-setup\mara\policy.json"
```

Proceed only when each command succeeds. The gateway's `--profile` reads the
whole exported JSON file, including multiline JSON. If also using the generated
Windows profile loader, its interactive `%P` becomes `%%P` inside a batch file.
Do not use `set /p` to load a multiline profile.

For later starts, load the same exported environment and profile. Do not repeat
Genesis or initial policy setup, relocate the home or create a replacement seed.
Existing legacy homes can continue through standard mode; this release does not
convert them into Genesis homes.

## Start, query, save and close

Close all other participants for this home, including older builds, then run:

```bat
run_local.cmd --data-root "%TORMENT_DATA_DIR%" --profile "C:\torment-setup\mara\profile.json" --mode fast-solo
```

`python -m torment_service.local` accepts the same arguments when the environment
is already active. Send one JSON request per line, using the exact workspace and
agent IDs in your export; the examples assume both are `mara`:

```json
{"workspace_id":"mara","agent_id":"mara","operation":"query_memory","payload":{"query":"What did we learn?","top_k":8},"mode":"fast"}
{"workspace_id":"mara","agent_id":"mara","operation":"ingest","payload":{"text":"The observation to remember.","scope":"private","domain_id":"personal","step":1},"mode":"fast","idempotency_key":"caller-owned-unique-key"}
```

The gateway's `--mode fast-solo` selects resource ownership. The request's
`"mode":"fast"` is the original Spine request option; they are distinct.
The local operator trust defaults to `0.6` and can be set with `--trust`.
This local process is not a remote authentication service.

Retry a write with **exactly the same key, text, scope, step and other request
fields**. Preserve the original response, including refusals. A pending or
uncertain receipt is not permission to repeat cognition or issue a fresh key.

Send EOF for normal close (Ctrl+Z followed by Enter in Command Prompt, or close
the input stream from a caller). Close completes the lifecycle audit. In Python,
use `open_local_runtime(...)` as a context manager and drain in-flight standard
operations before shutdown. To use the same exported native home in standard
mode after fast closes, change the launch argument to `--mode standard`.

## Cleanup failure and recovery

Checked cleanup attempts safe independent releases and retains unresolved SQLite
connections, mmaps and trajectory files on the same owner. A failed owner is
quarantined: it cannot resume reads, cognition or saving. In an embedding Python
host, retry explicitly with:

```python
from torment_service.public_runtime import close_public_runtime
close_public_runtime(home_path)
```

Run that retry on the thread which opened the SQLite connections. Thread affinity
is unchanged. Wrong-thread close reports failure and keeps the connection and
lease. If the owner thread cannot clean up, exit that process, then reopen
explicitly; Windows releases its handles, and startup follows the original
receipt recovery rules. Do not delete lock files or edit receipts to force reuse.

A flush error is reported even when its handle releases. A later cleanup success
confirms resource release, not success of the earlier failed flush or reversal of
committed memory. Optional trajectory seal failure remains diagnostic; an
unconfirmed file release blocks owner completion. Failed shared leases have
separate retry entries, so one successful release cannot erase a failed sibling.

## Validation and cooperating ownership

Fast admission and healthy close perform full database-health and historical
validation. Internal work retains RO/RW resources, uses short transactions and
owned phases, and observes current authority at use/disclosure/effect boundaries.
Per-memory eligibility checks remain fresh. Unexpected SQL changes, persistent
namespace conflicts and failures invalidate the owner and require fresh admission.

The approved tradeoff is later detection of unrelated historical inconsistency
or physical damage, and possible non-observation of temporary external-file
inconsistencies between boundaries. This is not continuous damage or revocation
detection. Administrative changes (retirement, selector/core replacement, stable
identity edits) require closing the fast session. The lifetime lock grants no
memory permission and does not replace authority or transaction checks.

Participating standard runtimes and administration share a Windows byte lock;
fast mode holds it exclusively. One Windows-supplied per-account location is
used: `FOLDERID_LocalAppData\TORMENT\home-ownership-v1\`, with a canonical-home
digest naming each inert file. Namespace directories and the file are pinned
without delete sharing. No creation beside or inside the home is required.
Access/setup failure is an error, not permission to fall back to another key.

The policy coordinates same-account cooperating builds with a stable local
profile. Older/nonparticipating builds, other accounts and arbitrary SQL writers
are not universally excluded. Stop them before fast use or maintenance. The
inert coordination files are not authority, PID or clean-shutdown records and
are not removed during normal close.

## Upgrade, backup, restore and rollback

There is no original-schema or keyed-receipt migration. Keep homes separate from
code and keep their canonical paths stable. Before an approved upgrade, stop
affected runtimes and listeners, resolve cleanup or exit failed owners, and take
a complete closed-home backup plus its external setup request, intent, exported
profile, policy request and environment. Preserve every home file; copying only
the core SQLite file is not a complete home backup. Record the code revision and
verify the backup before changing the installation.

Apply only the reviewed code/docs/tests payload to the approved code checkout.
Never use moving or renaming a real home as an upgrade technique. Restore only a
complete, consistent closed snapshot at its original canonical path while all
participants remain stopped; do not mix databases, journals or receipt histories
from different snapshots. Keep the current closed snapshot before a rollback.

Rollback selects the retained previous code under the same closed-home procedure;
it does not require a schema conversion. Do not run old and new builds together.
Older builds do not have the new fast interface and may have the previous cleanup
limitations. Pending receipts still require their original recovery decision.

## Evidence and regression checks

The **6A** matched frozen-reply replay on one 64-memory home took
37.923–38.085 seconds in the original path versus 2.082–2.702 seconds in the
experimental fast path. Compared numerical state, authorized ranking and durable
records matched. These are 6A workload observations, not a new 6D/6E benchmark,
live-chat latency, a promise for every home or evidence for months-long histories.

6D's bounded qualification recorded 221 distinct passes and one inherited
incident-redaction fixture failure. Its real-component cleanup, two-holder retry,
PREPARED/POST_WRITE hard-exit recovery and uncertain-cognition evidence is retained.
The 6A broad selection was 9,402 cases: 9,045 passed, 48 failed, 282 errors,
27 skipped and 104 passed subtests. Its 40 archived-control failures remain
unqualified. Corrected fixture/runner adjudications do not turn that into an
all-green suite. No broad campaign or new speed claim accompanies this assembly.

The permanent Windows-gated regression tests are self-contained in `tests/`:

```bat
call conda activate torment
python -m pytest -q -p no:cacheprovider -k "not brainvision" tests/test_local_runtime_ownership.py tests/test_local_runtime_cleanup.py
```

They create only disposable fixtures and spawn the current interpreter. They
cover standard/fast ownership, denied-parent creation, private gateway limits,
real SQLite/mmap/trajectory cleanup, partial acquisition and multi-holder retry.
The denied-parent test models Win32 error 5 without editing machine ACLs; the
original real denied-parent reproduction remains in the release review evidence.
Keep Brainvision disconnected. The original inherited tests are preserved.
