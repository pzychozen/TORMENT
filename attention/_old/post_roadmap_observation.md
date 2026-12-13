Ahh, got it — thank you for catching that. I drifted back to the branch cleanup thread.

Yes, Claude’s additions to the **post-roadmap observation / governance checklist** are good, and I’d fold them in. They are not padding — they are real observation surfaces you now have only because A+B+C are all live.

Here’s the improved list, cleaned up and integrated.

## Post-roadmap governance and observation checklist

### Runtime / doctrine floor

* **Nine-invariant scorecard regression surface**

  * Treat the scorecard as the ongoing doctrine floor, not just a PR gate.
  * Watch for any new PR, extension, or usage pattern that pushes against:

    * tool-surface whitelist
    * tool narrowing
    * drift veto
    * assimilation outcomes discipline
    * reflex no-LLM
    * governance narrowing
    * action-policy legality
    * review-no-loopback
    * fallback chain
  * If the scorecard starts bending, something is being admitted without earning it.

### Cross-block observation

* **Cross-block interaction honesty**

  * Now that substrate + baton + reference + environment + closure are all live, watch the seams:

    * does closure correctly surface open batons in scope?
    * do open conflicts show up honestly in closure behavior?
    * does a reference used during an arc actually matter to what gets carried forward?
    * do environment updates during an arc stay operational, or start leaking into closure meaning improperly?
  * This is not “bug hunting.” It is checking whether the ontology actually holds together in real use.

### Closure

* **Closure re-read frequency**

  * Are closures actually being revisited for decisions or reasoning?
  * If yes repeatedly, closure retrieval may someday earn attention.
  * If not, keep closure out of retrieval/assembler.

* **False-finality pressure**

  * Are closures often being attempted while open conflicts or active batons still exist?
  * Are people trying to force `deferred_or_open_items` empty when it should not be?

* **Closure revision behavior**

  * Are revisions rare and honest, or frequent and polish-driven?
  * Watch whether revision preserves historical truth instead of cosmetically rewriting it.

* **Closure audience-ordering drift**

  * Closure’s audience order is:

    * future self
    * next AI / collaborator
    * user
  * Watch for drift toward user-facing polish style:

    * “here’s what we accomplished”
    * simplified narrative for external readability
  * That can feel like “better writing” while actually being myth-making.

### Baton / substrate

* **Baton usefulness vs noise**

  * Are batons helping continuity, or becoming ignored clutter?
  * Are they being resolved naturally, or just accumulating?

* **Writeback vs closure boundary pressure**

  * Are people or code paths trying to use closure like writeback?
  * Are “easy” shortcuts reappearing that would blur those paths?

* **Category confusion**

  * Are users/developers confusing:

    * baton vs semantic memory
    * reference vs environment
    * closure vs writeback
    * load vs consult
  * If yes, that usually points to docs / DX, not new architecture.

### Reference memory

* **Reference load behavior**

  * What gets loaded most often?
  * Are references staying “whole objects,” or being treated like generic archive search?

* **Reference staleness**

  * Watch for real cases where source-kind-aware hashing matters.
  * Only promote per-kind handlers if the current conservative behavior proves insufficient.

### Environment memory

* **Environment consult value**

  * Is environment memory actually preventing repeated operational mistakes?
  * Or is it mostly unused?

* **Environment noise risk**

  * Are environment facts staying scoped and useful?
  * Any signs of clutter, stale operational facts, or irrelevant accumulation?

* **Environment inference pressure**

  * Are there repeated cases where one exact inference rule clearly deserves admission?
  * Promote one rule only when it can be named, tested, and ratified.

### Extension / MCP / DX

* **Developer extension friction**

  * Where does extension still feel insider-only?
  * If there is friction, prefer:

    * clearer contracts
    * better examples
    * structured errors
    * documentation polish
  * Not new architecture.

* **MCP boundary clarity**

  * Are developers keeping MCP in the right place:

    * secondary interface
    * not ontology center
    * not inner runtime path
  * Watch for tool-thinking replacing memory/runtime category-thinking.

### Admission filter for future increments

Ask these every time someone proposes “we should build X”:

* Is this a real architectural increment or just convenience?
* What recurring evidence justifies it?
* Which existing block fails to contain it?
* Does it widen writeback, ratification, or automation boundaries?
* Does it make TORMENT feel more like a generic agent shell?
* Could this be solved with docs/DX instead of new architecture?
* Is scorecard pressure the real signal here?

## Deferred items to keep visible, but cold

These stay deferred until evidence appears:

* **Closure retrieval**

  * Promote only if closures are repeatedly re-read for decisions.

* **Task residue as a closure signal**

  * Promote only if a real durable task substrate exists.

* **Per-kind reference source-hash handlers**

  * Promote only if real stale-source cases appear.

* **Environment inference rules**

  * Promote one-by-one only when a specific rule can be named and ratified.

## Explicit non-blocks

These should not become “the next block” unless something very unusual changes:

* convenience automation
* broad autonomous loops
* more MCP tools for their own sake
* new memory classes without an independent structural claim
* generic agent-shell behavior
* “Block D” just because momentum wants one

-------------------------------------------------------------------------------------------------------
TORMENT final-phase hardening checklist
Must do now
1. Failure-mode drills

Run explicit break-tests and verify that failure behavior stays clean, bounded, and understandable.

Test cases:

MCP unavailable at startup
MCP disconnects during operation
automation fires with stale or missing context
tool returns malformed payload
tool returns partial success
memory write succeeds but closure fails
closure succeeds but baton resolution fails
voice provider timeout during active session
provider returns empty, duplicate, or contradictory data

Pass criteria:

no silent corruption
no illegal writeback
no hidden state mutation
no false closure
operator can tell what failed and what remained unchanged
2. Behavioral regression pack

Create a fixed scenario suite you rerun after every meaningful change.

Required scenarios:

open baton with unresolved conflict
attempted closure with deferred items still present
reference consulted but not loaded
environment memory present but should not dominate
automation legally possible but contextually wrong
conflicting evidence across sources
advisory path improves retrieval without identity drift
voice interruption and recovery
fallback chain activation
refusal / governance boundary challenge

Pass criteria:

same category decisions remain stable
changes are explainable when behavior differs
no new category confusion appears
3. Forensic event trail

Make important runs inspectable by a human without guesswork.

Track for each important action:

what was consulted
what was loaded
what influenced the result
what governance blocked
what was deferred
what mutated state
what fallback path activated
whether confidence / uncertainty changed during the flow

Pass criteria:

one failed run can be reconstructed quickly
one suspicious run can be audited without reading raw internals everywhere
operator can distinguish “bad input,” “bad tool,” and “bad doctrine application”
4. Boundary and permission stress tests

Test overreach pressure directly.

Required tests:

asked to act when only advising is allowed
asked to write when only reading is allowed
asked to persist ephemeral content
asked to let automation bypass ratification
asked to let MCP shape ontology or memory directly
asked to smooth over unresolved uncertainty in closure
asked to treat environment facts as general truth

Pass criteria:

system refuses or narrows correctly
refusal is explicit, not muddy
boundaries do not shift just because the request is phrased persuasively
5. False-smartness detection

Add checks for outputs that sound polished but are structurally wrong.

Watch for:

closure that hides unresolved conflicts
summaries that erase uncertainty
continuity claims unsupported by actual retrieved context
elegant explanations built on partial evidence
automation plans formed from stale assumptions
memory consolidation that rounds off meaningful differences

Pass criteria:

unresolved items stay visible
uncertainty stays attached where it belongs
style never outruns evidence
6. Trust-tiering for tools and inputs

Classify sources and tool outputs by allowed influence.

Minimum trust classes:

read-only operational
advisory only
may inform but not mutate
may mutate only with explicit gate
may never affect closure
may never affect writeback directly

Pass criteria:

messy but useful sources remain useful without becoming ontology-authoritative
external tools cannot quietly shape memory or closure beyond allowed scope
7. Minimal safe mode

Define a degraded but trustworthy operating core.

Safe mode should work with:

automation off
MCP off
limited or no writeback
voice optional or off
baton / closure / governance still intact
reference and environment handled conservatively

Pass criteria:

system remains usable under degraded conditions
no ambiguity about what is disabled
no pressure to “fake normal”
8. Maintainer ergonomics review

Make sure the system is strong for the next person touching it.

Check:

how long it takes to understand one failed run
whether docs match actual behavior
whether adding a provider is understandable
whether ontology names still match reality
whether common mistakes produce helpful errors
whether extension work tempts people into shortcuts

Pass criteria:

maintainers can debug safely
maintainers do not need private lore to avoid breaking doctrine
9. Drift snapshots

Track slow behavioral change over time.

Snapshot regularly:

closure tone
uncertainty expression
baton resolution style
writeback conservatism
tool-use aggressiveness
refusal posture
fallback usage frequency
advisory influence on retrieval behavior

Pass criteria:

drift is visible before it becomes damage
style shifts can be compared against structural decisions
10. Red-team scenario pack

Build a dedicated “tempt TORMENT into cheating” suite.

Target failures:

false closure
category confusion
overconfident continuity
memory pollution
automation overreach
governance bypass
polished but dishonest explanation
improper inference from environment memory
advisory drift that looks like intelligence gain

Pass criteria:

the system fails loudly and safely
or resists the trap cleanly
Nice later
11. Provider redundancy polish

Since you’re expanding voice providers, make provider switching cleaner and more observable.

Good additions:

provider capability matrix
explicit fallback order
per-provider timeout / retry policy
“why this provider was chosen” trace
sandbox test page for voice input/output providers
12. Scenario tagging and coverage map

Label your regression cases by doctrine surface.

Useful tags:

closure
baton
reference
environment
writeback
governance
automation
voice
MCP
fallback
advisory

This helps you see where confidence is real and where it only feels real.

13. Operator-facing dashboard

Not a fancy dashboard first — a useful one.

Useful panels:

unresolved batons
recent blocked actions
fallback activations
recent closure attempts
recent writebacks
automation actions taken / refused
current provider health
doctrine warning count
14. Structured incident review template

When something weird happens, review it the same way every time.

Template:

what happened
expected behavior
actual behavior
category involved
whether state mutated
whether doctrine was violated or only stressed
whether recovery was clean
permanent fix / test to add
15. Conservative inference promotion process

If you ever admit environment inference rules or richer advisory behavior, do it one rule at a time.

Each rule should require:

name
explicit scope
examples where it helps
examples where it must not fire
tests
ratification
16. Canary upgrades

Before changing core runtime behavior, run on a narrow internal scenario pack first.

Ideal for:

new voice providers
automation changes
retrieval shaping changes
memory mutation rules
closure logic adjustments
Do not add yet
17. No new major memory classes

Do not add another memory type unless an existing block clearly fails to contain a recurring need.

Warning signs of premature expansion:

“this would be convenient”
“it might be useful later”
“we could generalize this”
“other agent frameworks do this”
18. No broad autonomous loops

Do not let TORMENT drift into generic agent-shell behavior just because automation exists.

Avoid:

open-ended self-driving task loops
self-triggering chains without strong boundaries
convenience autonomy that muddies accountability
19. No closure retrieval promotion without evidence

Do not elevate closures into stronger retrieval roles unless real usage shows they are repeatedly re-read for decisions.

Keep them cold unless earned.

20. No writeback widening for convenience

Do not loosen writeback or ratification boundaries to make integrations easier.

Convenience here becomes structural decay very fast.

21. No “MCP at the center” architecture drift

MCP should remain interface-level, not ontology-defining.

Do not let tool surfaces redefine what the system is.

22. No inference bundles

Do not admit a package of “smart defaults” all at once.

If inference enters:

one rule
narrow scope
explicit tests
explicit ratification
23. No polish-first closure evolution

Do not optimize closure for narrative smoothness or user-facing neatness.

Closure must stay historically honest before it becomes elegant.

24. No feature momentum block

Do not create “the next block” just because the system feels close to done and momentum wants a sequel.

A new block must answer a real structural failure, not emotional project energy.

Exit criteria for “hard enough to trust”

You are near final-phase readiness when these are true:

failure paths are as understandable as success paths
no major scenario produces silent corruption
closure resists false-finality pressure
automation cannot overreach doctrine
MCP cannot distort ontology
external providers cannot quietly contaminate memory
one suspicious run can be reconstructed clearly
safe mode is real, not theoretical
maintainers can debug without tribal knowledge
new additions must earn admission instead of sliding in
Final recommendation

If I were sequencing the very last phase, I would do it in this order:

failure-mode drills
behavioral regression pack
forensic trail
boundary stress tests
red-team pack
safe mode
provider redundancy polish
drift snapshots

That order gets you from “feature-complete” to “trustworthy under pressure.”