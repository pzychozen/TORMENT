TORMENT Roadmap Working Memo
Do now / do next / do later / do not do yet

This memo is the working guardrail for roadmap execution.

Its purpose is to keep sequencing clean, avoid category collapse, and stop MCP/automation from expanding faster than the architecture they depend on.

It reflects the current agreed direction:

keep automation light for now
do not add lots of MCP tools
make extension easy for developers
keep the roadmap as the main track
let later autonomy grow only when the architecture is ready
Core stance

TORMENT is not trying to become a generic tool-driven agent shell.

TORMENT’s direction is:

memory as substrate
continuity as lifecycle
action governed by runtime policy
automation as bounded internal mechanics
MCP as a secondary external interface
ratification preserved where identity, persistence, or self-write are at stake

So the build order must protect that.

DO NOW
1. Keep the roadmap as the main track

Treat the regrouped roadmap as the real architecture baseline.

That means:

Block A is foundational
Block B is next
Block C is late and careful

Do not reopen the roadmap structure unless a real contradiction appears.

2. Make only small MCP developer-experience improvements

Do the low-risk improvements that help developers extend TORMENT without widening the architecture.

Good examples:

clearer docs
extension walkthroughs
contract/stability notes
structured boundary errors
better provenance visibility
typed wrapper for already-existing important governed flows
smoke-test updates

Rule:

improve developer extension clarity
do not expand MCP breadth for its own sake
3. Keep automation light

Do not build broad automation.
Do not chase “full life” yet.

Allowed now:

bounded operational support
light resurfacing/reporting patterns
developer-facing clarity around what is or is not automated
4. Preserve narrow write surfaces

Keep self-write and writeback narrow, explicit, provenance-heavy, and reversible.

5. Protect terminology and category boundaries

Be strict about the distinction between:

substrate
baton
reference memory
environment memory
closure
runtime intent
assimilation outcome
reflex
MCP surface
external capability

Do not let these blur in code or docs.

DO NEXT
1. Block A

Build/spec first:

semantic substrate
baton as transient continuity state/class inside it

This is the memory foundation.
Everything else depends on these classes being real and distinct.

2. Early runtime slice

Bring the runtime slice in early, either immediately after Block A is stable enough or in parallel with Block A where it helps prove doctrine.

Priority runtime goals:

outer loop phases
clean inner/outer seam
mode→legal-intents enforcement
policy gate before execution
drift veto of outward action
one bounded tool family
one behavior pack
one no-LLM stabilization reflex

Why this comes early:

it proves TORMENT’s doctrine in code
it prevents the runtime from drifting into generic agent habits
it makes the “math steers behavior” claim real
3. MCP refinement only where it supports the above

Any MCP work in this stage must help:

observability
extension clarity
provenance visibility
confidence in governed flows

Not expansion.

DO LATER
1. Block B

After Block A and the runtime slice have real shape, build:

loadable full-reference memory
environment memory

This is the right point to add more meaningful bounded mechanics.

2. Small bounded automation attached to settled blocks

Only add automation when the thing being automated already has a clean ontology.

Examples:

After baton is real:

resurfacing
age signaling
resolution proposals

After environment memory is real:

consult-on-action
probe-on-fail patterns
scoped self-healing operational checks

After runtime policy is real:

stabilization reflex growth
governance-triggered bounded reflexes
additional internal event entry points

Rule:

automation follows architecture
architecture does not follow automation
3. Better developer extension path

Once the main categories are stable, improve the modder/developer path more fully:

“first extension” guide
clearer extension contracts
examples for adding tools/families cleanly
structured errors that teach boundary rules

This is important, but still secondary to core architecture.

4. Block C

Closure / end-of-arc synthesis comes after A and B.
Treat it as high-value but high-risk.

Closure lands only when:

substrate is clear
baton is clear
reference and environment memory are clear
ratification flow is clean
false-finality risks are well understood
DO NOT DO YET
1. Do not make MCP the center of internal architecture

MCP is secondary.
Do not dogfood your own MCP as the inner runtime path.
Do not let MCP define the ontology before the ontology is stable.

2. Do not add lots of MCP tools

The goal is not tool count.
The goal is making extension easy and governance clear.

Avoid:

wrapper sprawl
convenience-tool inflation
exposing half-settled concepts too early
3. Do not build broad automation

Avoid:

autonomous loops
background self-directed behavior
persistent scheduling complexity
automation that crosses ratification boundaries
anything that silently shapes durable memory or identity
4. Do not do closure early

Closure too early risks:

myth-making
false finality
revisionist self-history
architecture distortion
5. Do not widen self-write surfaces

Keep archivist/self-write paths narrow.
Do not widen them through MCP.
Do not widen them through general Spine routes unless separately ratified.

6. Do not let temporary/contextual material silently become durable

No silent promotion from:

baton
working state
contextual retrieval
tool-result observations
into durable truth without an explicit rule or ratified synthesis path.
7. Do not give the LLM open-ended memory search or open tool menus

No generic “search memory” visible to the model.
No “here are 5 tools, choose one.”
No silent permissive fallback when legality is unresolved.

Ordering rule

Use this rule whenever sequencing is unclear:

If a feature depends on a memory category, lifecycle state, or governance boundary that is not yet stable, do not automate or expose it broadly yet.

That rule should settle most debates.

Practical sequence
Small MCP DX/documentation fixes
Block A
Early runtime slice
Block B
bounded automation tied to settled Block A/B/runtime structures
Block C
any wider autonomy questions after all of the above
Non-negotiable guardrails
Guardrail 1

TORMENT remains architecture-first, not interface-first.

Guardrail 2

Automation stays subordinate to doctrine.

Guardrail 3

MCP stays a governed external interface, not the inner brain path.

Guardrail 4

Ratification stays where persistence, identity, or self-write are involved.

Guardrail 5

Developer extension should get easier without making the core sloppier.

What to ask during implementation

When deciding whether something should be built now, ask:

Does this clarify the architecture, or freeze it too early?
Does this reduce category confusion, or increase it?
Does this preserve ratification where it matters?
Does this help developers extend TORMENT cleanly without widening the core?
Is this bounded automation attached to a settled concept, or premature system behavior?
Would this make TORMENT feel more like a generic agent shell? If yes, be suspicious.
Additional important notes
A. Developer extension is a real priority

Not “more MCP tools,” but:

easier extension points
clearer contracts
better examples
less insider-only friction

That should stay visible in the memo so it is not forgotten.

B. Runtime proof matters early

Do not treat the runtime slice as an optional later polish step.
It is one of the main proof points that TORMENT is actually different.

C. Writeback is special

Self-write is not just another feature.
Keep it gated, auditable, and rollbackable.

D. Closure is powerful enough to be dangerous

Treat closure as a late-stage synthesis layer, not as a convenience summary system.

Final line

Build the memory ontology and runtime contract first. Improve MCP only to support extension and visibility. Add automation only after the thing being automated is real. Keep self-write narrow. Keep closure late.