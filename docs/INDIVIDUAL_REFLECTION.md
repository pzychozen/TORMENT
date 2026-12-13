# Original TORMENT: individual reflection and thought continuity

FUNCTIONAL-22 / parity stage 5. Native Solo and Hive use the accepted F06/F07/F10 reflection mechanism with original-kernel ownership and continuation. This is separate from reactive Spirit reflection, numerical CognitiveCore and the reserved Brainvision cognition. There is no collective dreaming or unattended scheduler.

## Operating it

In the original HTML creator, select **Dreaming / Incubation** and/or **Continued Thought** for native Solo or individual Hive use. Both new original settings default OFF; absent settings in old original launchers remain OFF. This intentionally preserves original application behavior. Nornweave's existing Solo ON / Hive OFF defaults are unchanged.

The complete selection is saved under `reflection_options.solo` or `.hive`. Host exports set `TORMENT_DREAMING_ENABLE` and `TORMENT_CONTINUED_THOUGHT_ENABLE` explicitly to `0` or `1`. Hive uses its existing shared launch-settings contract; each roster owner still has a separate session, private domain, numerical state, sources and history. These switches do not schedule provider calls. Restart the host to apply a different selection; do not delete stored thoughts when disabling it.

Use the generated native chat client:

- `/reflect run [optional focus]`: one incubation increment. Automatically select up to four recent eligible episodes and four older eligible memories by existing strength, with older-first ties.
- `/reflect thought`: start Continued Thought from the latest retained, qualified, typed conversation for the selected owner. A NO_WRITE conversation has no retained memory source and is not invented as one.
- `/reflect continue [optional focus]`: continue the selected thread, preserving its original evidence, previous synthesis and unfinished ending while requalifying current source eligibility.
- `/reflect preview [focus]`, `/reflect select EIDs`, `/reflect inspect`, `/reflect export PATH`: read-only status/source inspection, without private thought bodies. `/reflect run-selected EIDs` retains manual comparison.
- `/reflect retry`: settle the original saved request/result without regenerating a completed result. `/reflect cancel` cancels an uncommitted preparation; it cannot discard a durably prepared native thought. `/reflect discard` deselects the working thread, not its retained history.

Ordinary conversation continues through its original provider, prompts, context and admission. The actual model receives qualified recalled thoughts with character authorship and an `internally_generated` origin. Selected memories stay in their original order; there is no extra candidate lane. Solo's text formatter explicitly carries the compact thought provenance; Hive already serializes the selected record. Normal generated speech remains untouched, including voluntary expression of a thought. Reflection status, diagnostic capture and export do not directly display private synthesis or raw provider responses.

## Source-to-runtime connections

```mermaid
flowchart LR
  Creator[Saved creator switches] --> Host[Original native owner and recursive lock]
  Host --> Session[Per-owner reflection session]
  Memory[Qualified private memories] --> Session
  Geometry[Read-only existing relationships and Character observations] --> Session
  Session --> Provider[Existing selected provider]
  Provider --> Outbox[Exact generated-result outbox]
  Outbox --> Writer[Original native writer and numerical continuation]
  Writer --> Receipts[PREPARED and COMPLETE receipts]
  Writer --> Admission[Existing selective admission]
  Admission --> Recall[Ordinary ranked recall]
  Receipts --> Session
```

`torment_service/reflection.py`, `reflection_sources.py`, `reflection_memory.py`, `reflection_privacy.py` and `reflection_state.py` reuse the accepted session, selection, provenance and outbox contracts. Historical schema names retain their `nornweave` spelling for compatibility; they do not select a kernel.

`reflection_host.py` binds `/agent/reflection` to the original numerical owner, admitted Genesis character definition and private domain. `reflection_adapter.py` uses the existing identity renderer and original read-only Character observation. `reflection_records.py` reads original qualified completed receipts in publication order; it does not introduce Nornweave history ordinals or another clock. `reflection_delivery.py` projects compact provenance only for already-selected own thoughts. `reflection_client.py` is embedded in the actual standalone HTML-generated clients and uses their existing durable working-state store.

## Retention, recovery and limits

Every completed generated increment is automatically submitted once as a character-authored derived thought (`reflection_writeback`), with the original source bindings and an exact UTF-8 envelope. This is not another observation of its source experiences. Native mathematics remain free to create, reinforce or return NO_WRITE. Completed receipts preserve the generated occurrence and unfinished thread even after NO_WRITE; only admitted memories enter ordinary ranked recall and development.

Original R24/F19 numerical carriers remain authoritative. Native PREPARED recovery finishes the original operation without cognition or provider replay. Completed replay changes neither numerical state nor retained occurrence count. The existing pending-result outbox bridges response-loss recovery. Each owner has a separate outbox under its own agent directory. A clean restart rebuilds working threads from exact completed receipts; inspection itself does not breathe SRG or advance cognition.

The accepted limitations remain: host preparation is process-local before native durable preparation. If a client has generated a result but the host loses its bound preparation before receiving it, the client preserves the result and the host refuses to invent a source snapshot. Interrupted cognition before a recoverable PREPARED carrier remains an explicit refusal. Existing process-local world/SRG/comparison history is not reconstructed. Continued Thought uses a retained typed exchange; its prior query snapshot is not reconstructed. Deep/Archive-only reflection sources are not newly enabled.

Native receipt inspection still scales with completed publication history, as in the accepted reference. Original qualification costs remain substantial. This stage makes no storage optimization or general latency claim. Existing historical untyped sources and all earlier research limitations remain intact.

The unchanged generated HTTP client timeout is 30 seconds; measured original publication can exceed it. An unconfirmed response remains pending with its exact identity/result. Use `/reflect retry`; do not regenerate the thought. The application witness replaces TCP with TestClient, so it proves native completion and client flow rather than network-timeout-free operation. Lost-acknowledgement tests separately verify exact client recovery. This is a recorded performance limitation for later storage parity, not permission to retune memory.

## Verification and maintenance

See the FUNCTIONAL-22 report and checkpoint under `C:/TORMENT/diagnostics/FUNCTIONAL_22_ORIGINAL_REFLECTION_20261212`. Actual authorized Researcher/Builder exports come from the original HTML generator. Application verification uses CPU BGE and Claude through the generated clients and native HTTP handlers (TestClient replaces TCP only), with separate processes for restart. Engineering interruption tests supplement, rather than replace, real provider runs. Assertions inspect delivered context, source ownership and numerical state, not prescribed model wording.

Keep private diagnostic evidence internal. User-facing report/transcript omit raw reflection bodies; original raw provider/evidence records are preserved for authorized engineering review. Preserve both repository checkpoints, original equations, recursive locks and admission decisions. Generic voice parity and storage parity remain later stages.
