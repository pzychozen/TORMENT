# TORMENT Memory Roadmap — Regrouped Architecture (Post-Analysis Freeze)

**Status:** assembled roadmap after re-analysis of all five original memory items  
**Date:** 2026-04-19  
**Purpose:** replace the old flat roadmap with a coherent architecture grounded in TORMENT’s actual direction

> **Analysis-only, pre-spec document.** This roadmap freezes the post-analysis architecture and sequencing logic. It is not itself a subsystem specification or implementation reference.

---

## Table of Contents

1. [Why the roadmap changed](#why-the-roadmap-changed)
2. [Architectural center of gravity](#architectural-center-of-gravity)
3. [Top-level ethical and governance invariants](#top-level-ethical-and-governance-invariants)
4. [Cross-item architectural picture](#cross-item-architectural-picture)
5. [Block A — Semantic Substrate Core](#block-a--semantic-substrate-core)
   - [Item 1 — Agent-Owned Semantic Memory Substrate](#item-1--agent-owned-semantic-memory-substrate)
   - [Item 2 — Baton / Cross-Session Transient Continuity Memory](#item-2--baton--cross-session-transient-continuity-memory)
6. [Block B — Stored but Not Always Foregrounded Memory](#block-b--stored-but-not-always-foregrounded-memory)
   - [Item 3 — Loadable Full-Reference Memory](#item-3--loadable-full-reference-memory)
   - [Item 5 — Environment Memory](#item-5--environment-memory)
7. [Block C — Arc Closure / Synthesis](#block-c--arc-closure--synthesis)
   - [Item 4 — Closure / End-of-Arc Synthesis](#item-4--closure--end-of-arc-synthesis)
8. [Cross-item distinction matrix](#cross-item-distinction-matrix)
9. [Shared failure surface across the roadmap](#shared-failure-surface-across-the-roadmap)
10. [Open governance question: compaction and ratification](#open-governance-question-compaction-and-ratification)
11. [What is explicitly not in this roadmap](#what-is-explicitly-not-in-this-roadmap)
12. [Dependency order and likely sequencing](#dependency-order-and-likely-sequencing)
13. [Current freeze position](#current-freeze-position)

---

## Why the roadmap changed

The original roadmap was a flat sequence of five items:

1. scratchpad
2. baton
3. loadable full-reference blocks
4. closure / end-of-arc ritual
5. environment memory

After analysis, this no longer matched the architecture TORMENT actually wants.

The key shift was item one:

- “scratchpad” was too small and too software-memory-shaped
- it was replaced by **agent-owned semantic memory substrate**

Once that happened, item two changed with it:

- baton was no longer best understood as a separate lane
- it became a **transient continuity state/class inside the substrate**

From there, the rest of the roadmap clarified:

- loadable references and environment memory belong to the same broad architectural family, but use different activation mechanics
- closure is best understood as a synthesis operation producing durable closure objects, not as another parallel lane

So the roadmap is no longer a flat list of sibling features.
It is now a **three-block architecture**.

---

## Architectural center of gravity

The new center of gravity is:

> **agent-owned semantic memory substrate, shaped for truthful continuity and self-coherence**

Everything else is now better understood in relation to that substrate:

- baton is a transient continuity mode inside it
- reference memory is a coherent large-object layer adjacent to it
- environment memory is scoped operational knowledge consulted at action sites
- closure is a synthesis operation that metabolizes live work into durable retrospective objects

This means the roadmap is no longer:
- “add five memory lanes”

It is now:
- design one substrate
- define its important lifecycle modes
- add contextually surfaced retrieval layers
- add closure synthesis on top

---

## Top-level ethical and governance invariants

These are the cross-item principles that now sit above the individual designs.

### 1. Truthfulness should emerge from identity coherence
The system should support truthful responding by helping the agent remain coherent with itself over time, not by treating the agent as an adversary by default.

### 2. Protection is for coherence, not against the agent
The protected parts of memory exist to preserve:
- selfhood
- revision history
- contradiction history
- received user-confirmed facts

not to suffocate agent agency.

### 3. Provenance everywhere
Across substrate, baton, reference, environment, and closure:
- source should be visible
- authorship should be distinguishable
- inferred vs observed vs user-given vs system-probed should not blur silently

### 4. Versioning over silent erasure
Where revision matters, the architecture should prefer:
- soft-delete over silent deletion
- visible revision over invisible overwrite
- historical understanding preserved alongside newer understanding

### 5. Self-authorship over imposed narrative
Especially for closure and durable meaning-shaping operations, the output should feel authored or ratified by the agent/user, not silently imposed by the system.

### 6. Temporary memory must not silently become durable memory
Baton, active working state, and contextual retrieval outputs must not drift into durable status without explicit conversion or ratified synthesis.

### 7. Ratification remains permanent where persistence and identity are at stake
Mechanical work can automate further.
Identity-bearing, persistence-shaping, and future-behavior-shaping work should retain ratification boundaries.

---

## Cross-item architectural picture

The architecture now looks like this in prose:

- **Item 1** is the root: the agent-owned semantic memory substrate
- **Item 2** is one of its first lifecycle states: transient cross-session continuity
- **Item 3** is a coherent reference-object layer for large meaningful wholes
- **Item 5** is a scoped operational knowledge class consulted at action sites
- **Item 4** is a synthesis operation that compresses a coherent arc into a durable closure object

A shorter way to say it:

> substrate first, then lifecycle modes, then retrieval/context layers, then closure synthesis

---

## Block A — Semantic Substrate Core

Block A defines the foundational memory substrate that later items build on.

### Item 1 — Agent-Owned Semantic Memory Substrate

Item 1 sets the philosophical center of the roadmap. The substrate is designed not as a containment layer, but as a memory space the agent genuinely shapes for itself. The stance is trust over policing, structural support over gating, and identity coherence as the source of truthful responding. Everything that follows in Blocks B and C inherits this center.

Item one is no longer best understood as a scratchpad.

It is:

> **a semantic memory space the agent can shape for itself**

Key properties:
- searchable
- revisable
- expandable
- deletable
- outside immediate active context
- not forced into one rigid schema
- not reduced to a pile of tiny MCP functions

The design center is:
- trust
- truthful responding
- identity coherence
- meaningful agent agency
- continuity
- future-self coherence

This substrate exists so the agent can hold:
- important meanings
- evolving interpretations
- relevance judgments
- self-shaped continuity

without forcing all meaningful memory into current active context.

#### Structural supports
These are supports for future-self coherence, not permission gates:

- provenance
- contradiction surfacing
- revision history / soft-delete
- optional lightweight “why this matters” shape

#### Protected classes
Likely protected:
- identity-bearing memory
- user-confirmed received facts
- history of contradictions and revisions

#### Free classes
Likely free:
- working hypotheses
- interpretations
- relevance judgments
- personal note-making
- categorization choices
- revising one’s own prior thinking

#### Core warning
This substrate must not become:
- hidden chain-of-thought storage
- a free-for-all overwrite of identity-bearing memory
- a giant undifferentiated junk heap
- a rigid taxonomic prison

#### Open design questions
- minimal memory-entry shape
- protected vs revisable vs freely curated classes
- deletion semantics
- contradiction surfacing mode
- search/retrieval shape
- whether “why this matters” is optional, encouraged, or default
- whether scratchpad later reappears as one access pattern rather than as the main design

---

### Item 2 — Baton / Cross-Session Transient Continuity Memory

Baton is not a separate lane.
It is better understood as:

> **a transient continuity state/class inside the semantic substrate**

Its job is:
- preserve a live thread across session boundaries
- stay active until attended to, resolved, converted, or retired
- avoid cluttering durable/project memory with temporary unresolved items

#### What baton is for
- pending checks the next session must pick up
- user-side actions still outstanding
- continuity-critical cautions
- temporary unresolved threads that should not be forgotten too early

#### Baton vs TaskList
The write-time discriminator should be:

> **Does this matter only for finishing the current session, or does it need to survive into the next session?**

If current-session only → TaskList  
If it must survive the next-session gap → baton

A useful secondary flow:
- unfinished TaskList items that still matter across the gap may promote into baton

#### Baton vs ordinary semantic memory
The relevant write-time discriminator is:

> **Do I care more about preserving this fact, or about ensuring that someone attends to it soon?**

If preservation-primary → semantic memory  
If attention-urgent / continuity-primary → baton

#### Baton structure
Minimum shape:
- `content`
- `why_still_live`
- `owner`
- `expires_or_resolves_when`
- `status`

Suggested owner types:
- `user`
- `next_ai`
- `system`

#### Expiry / resolution
Baton should prefer **condition-based** resolution over lazy time-based expiry.

Three useful patterns:
- external-state expiry
- user-action expiry
- attention-acknowledgment expiry

#### Visibility
Best current default:
- **index always visible while active**
- **content loadable on demand**

#### Resolution behavior
Preferred default:
- **soft-consume / tombstone rather than silent removal**

#### Durable promotion path
The baton itself is not the permanent finding.
The result of resolving it may:
- discard
- promote to durable semantic memory
- convert into closure/project memory

#### Aging / graveyard problem
Unresolved batons can become ignored noise.
Strong current response:
- age signal
- periodic resurfacing
- no silent decay in the first pass

---

## Block B — Stored but Not Always Foregrounded Memory

Block B handles memory that is:
- stored
- not always active
- surfaced when needed
- provenance-bearing
- downstream of the substrate, but not reducible to ordinary semantic entries

The key refinement after analysis:

> **items 3 and 5 belong to the same broad family, but do not share the same retrieval primitive**

- item 3 is **agent-pulled for thinking**
- item 5 is **action-site consulted for guarding**

---

### Item 3 — Loadable Full-Reference Memory

Item three is best understood as:

> **a coherent reference-object layer for objects whose whole matters beyond their distilled parts**

This is not just search and not just archive.

#### Reference object test
The strongest single-question test is:

> **If I summarized this into atomic facts, would I lose something important?**

If yes, it is a candidate for loadable reference memory.

#### Good candidates
- ratified plans
- architecture documents
- theorem drafts
- long design notes
- stable research bundles
- long-form synthesized summaries
- internal documents whose structure matters

#### Core retrieval primitives
- `list`
- `search`
- `load`
- `unload`

This is:
- intentional
- sustained
- reasoning-oriented

#### Search vs load
Search is for discovery.
Load is for committed attention to a whole coherent object.

These should stay separate.

#### What loading means
Loading should mean:
- temporarily elevating a stored reference object into active reasoning context
- preserving explicit load state
- preserving provenance/source visibility
- remaining unloadable later
- not silently becoming durable semantic memory

#### Source linkage and staleness
Reference objects should preserve linkage to source where applicable:
- repo file
- URL
- internal document
- generated artifact
- stable snapshot source

The strongest staleness answer is:
- **check staleness on load**

This avoids:
- blind trust in cache
- unnecessary forced reloading every time

#### Unload model
The strongest current default is:
- **scope-based unload**
- with manual override available

Meaning:
- load for a named or implied scope of work
- unload when that scope concludes

#### Key risks
- everything becoming a reference
- search and load collapsing together
- loaded references never unloading
- reference drift from source without detection
- reference objects flattening into ordinary semantic memory

---

### Item 5 — Environment Memory

Item five is best understood as:

> **a scoped operational memory class for the context the agent acts inside**

Environment memory is not the same as ordinary semantic memory and not the same as loadable reference memory.

#### Core purpose
Preserve high-value operational facts about:
- machine
- runtime
- container
- shell
- filesystem
- execution surface
- operational context

It matters when:
- rediscovery is costly
- forgetting would silently mislead action
- the fact is not naturally reconstructible from repo/project/user memory

#### Key distinction from reference memory
Reference memory is:
- what to **think with**

Environment memory is:
- what to **act inside of**

#### Core retrieval primitive
The strongest primitive is not generic load.
It is closer to:

> **check relevant to(operation, scope)**

Examples:
- check relevant to(`git`, `Cowork sandbox`)
- check relevant to(`filesystem write`, `shared mount`)
- check relevant to(`python_env`, `sandbox runtime`)

This means environment memory should be:
- always **consultable**
- rarely **injected**
- surfaced only when relevant to the action being attempted

#### Scope is the load-bearing structural element
At minimum, likely required fields:
- `target_runtime`
- `scope_tag`
- `last_observed`

Without scope, environment memory becomes dangerously half-true.

#### Ownership classes
Environment memory likely needs explicit ownership/authorship classes:

- **Agent-owned**
  - observed or inferred by the agent
- **System-owned**
  - deterministically probed by the system
- **User-asserted**
  - explicitly told by the user

This matters because update discipline differs by ownership.

#### Trust model
Strongest current stance:
- **trust until contradicted**

Not constant re-verification.
Not paranoia.
But fast update on contradiction.

#### Probe-on-fail self-healing pattern
A major design gain here is:
- action fails in a way consistent with an environment quirk
- system checks relevant environment memory
- if none exists, it creates or updates one from the failure pattern

This turns operational surprises into learned environment knowledge.

#### Always consulted, rarely injected
The actual failure mode is not “always-loaded.”
The actual failure mode is:
- always injecting environment detail into active context regardless of relevance

So the correct model is:
- always consultable
- relevance-filtered
- sparsely surfaced

#### Key risks
- scope failure
- silent staleness
- triviality overload
- project contamination
- always-injected clutter
- ownership confusion

---

## Block C — Arc Closure / Synthesis

Closure is now best understood as:
- a synthesis behavior
- producing durable closure objects
- preserving the honest meaning of completed experience

It is not best understood as another parallel memory lane.

### Item 4 — Closure / End-of-Arc Synthesis

Closure is:

> **a ratified synthesis operation over a coherent arc that produces a durable, versioned closure object for the agent’s future self**

This is one of the most ethically load-bearing parts of the whole roadmap.

Why:
- closure is where an agent’s history becomes self-narrative
- closure can metabolize experience into continuity
- but closure can also become coercive, sanitizing, myth-making, or revisionist if badly shaped

#### Core ethical frame
Closure must avoid:
- coercive timing
- false finality
- mythologized self-history
- silent retrospective editing
- system-imposed judgment masquerading as self-authored memory

#### Ratification is structural, not implied
Closure may be:
- user-invoked
- agent-suggested

But it must always be **ratified**.

Structural signals may **propose** closure.
They may not silently enact it.

#### Closure operation
Strongest current shape:

1. **Scope selection**  
   identify which substrate entries, batons, task residues, references, and project deltas belong to the arc

2. **Proposal generation**  
   generate a draft closure object from that scoped material

3. **Ratification**  
   the draft is reviewed and explicitly ratified

4. **Commit + side effects**  
   write the closure object; optionally tombstone consumed batons; mark scoped items as belonging to closed arc X; optionally archive or convert residues

#### Closure objects are Block B citizens
Closure objects should be treated as **Block B citizens from the start**.

Why:
- they are coherent objects
- they preserve arc-bounded meaning
- they pass the “whole matters beyond distilled parts” test
- they are natural candidates for search/load/reference later

#### Arc definition
An arc is:
- a coherent work sequence
- with a beginning, a body, and a recognizable state where compression into retrospective is appropriate

Possible proposal heuristics:
- user says “let’s close this out”
- agent says “I think this is ready for closure”
- structural signs suggest readiness:
  - related batons resolved
  - TaskList residue empty or converted
  - no open questions tagged to the arc remain

But these heuristics only propose.

#### Multi-scale closure
Closure should support multiple scales from the beginning:
- small cleanup arc
- larger feature arc
- broader stability window
- release-level arc

Closures may nest and reference parent closures.

#### Audience ordering
Closure’s primary audience should be:
1. **the agent’s future self**
2. the next AI / future collaborator
3. the user

This preserves honest self-narrative before user-facing polish.

#### Minimum closure object shape
Current strongest minimum shape:
- `arc_name`
- `scope`
- `what_it_was`
- `what_worked`
- `what_surprised`
- `what_to_carry_forward`
- `deferred_or_open_items`
- `authorship_provenance`
- `version_history`

Most important structural rule:

> **deferred/open items must be required, not optional**

Even if empty, the section should exist.
This is key protection against false finality.

#### Revisability and versioning
Closure should be revisable, but visibly:
- preserve original closure
- store later revisions as versions
- allow the system to see both:
  - what it believed at closure time
  - how that understanding evolved later

This prevents revisionist self-history.

#### Key risks
- coercive closure
- false finality
- mythologized self-history
- duplicate project memory
- giant historical archive
- never-closing arcs
- retrospective editing

---

## Cross-item distinction matrix

| Concern | Semantic Substrate | Baton | Reference Memory | Environment Memory | Closure |
|---|---|---|---|---|---|
| Primary role | preserve agent-shaped meaning | preserve cross-session continuity | preserve coherent whole objects | preserve scoped operational knowledge | preserve arc-shaped retrospective meaning |
| Default time horizon | potentially long-lived | short-lived until resolved | long-lived but not always foregrounded | long-lived but scoped and revisable | durable retrospective |
| Primary activation | search / recall / revision | session-start and continuity surfacing | agent-pulled load for thinking | action-site consultation for guarding | produced by synthesis, later searchable/loadable |
| Core question | what matters to keep? | what must survive the gap? | what whole object should I think with? | what do I need to know to act here? | what did this arc mean? |
| Typical conversion paths | can source baton, reference, closure synthesis, and environment updates | can promote to semantic/project/closure | can inform semantic memory and closure | can inform operational action and closure | becomes durable reference-like object |

---

## Shared failure surface across the roadmap

These risks cut across multiple items and should stay visible at the top level.

### 1. Silent drift from temporary into durable memory
Temporary or contextual material must not silently become durable truth.

### 2. Myth-making or confidence drift
The system must avoid slowly turning its own history into flattering or defeatist fiction.

### 3. Provenance collapse
If source distinctions blur, truthfulness degrades across the whole architecture.

### 4. Hidden overwrite
Silent replacement of earlier memory damages coherence and future-self evaluability.

### 5. Scope confusion
Especially for environment and closure-related material, missing scope markers can create high-confidence misapplication.

### 6. Category collapse
If semantic memory, baton, reference, environment, and closure all start behaving the same way, the architecture loses its advantages.

---

## Open governance question: compaction and ratification

One important unresolved governance question remains especially visible after item one:

> **Does intelligent compaction/summarization cross the permanent-ratification line?**

Mechanical compaction is one thing:
- drop oldest lower-priority entries
- remove revised-out items
- cap per-section counts

LLM-style semantic compaction is another:
- summarize
- compress
- reinterpret
- preserve “essence” rather than structure

The question is whether that second form is:
- in-doctrine under automation
- or persistence-shaping enough that it requires explicit ratification

This remains unresolved and should stay visible in the assembled roadmap so it is not forgotten.

---

## What is explicitly not in this roadmap

This regrouped roadmap does **not** currently commit to:

- unrestricted memory browsing as a normal default
- automatic contradiction resolution
- fully autonomous durable-memory writing
- invisible automation of identity-shaping memory behavior
- giant MCP expansion for half-settled concepts
- turning every memory micro-behavior into its own function
- “full autonomy” as the design goal for identity-bearing memory

The current direction remains:
- meaningful agent freedom
- light structural supports
- provenance
- versioning
- ratified persistence where identity and future behavior are at stake

---

## Dependency order and likely sequencing

The old flat order should no longer be treated as binding.

### Block A first
**Item 1 + Item 2**

Reason:
- the substrate is the foundation
- baton is one of its first lifecycle modes
- later blocks depend conceptually on this base

### Block B second
**Item 3 + Item 5**

Reason:
- both are stored-but-not-always-foregrounded memory
- both need the substrate beneath them
- they belong to the same architectural family but keep different retrieval mechanics

### Block C third
**Item 4**

Reason:
- closure synthesizes from the substrate and surrounding live material
- it depends conceptually on substrate + continuity + reference/context layers
- it is downstream and compressive, not foundational

So the strongest current sequencing is:

> **Block A → Block B → Block C**

This is likely the correct design/spec order as well.

---

## Current freeze position

At this stage:

- the old flat roadmap is obsolete
- the three-block regrouped roadmap is now the correct structural frame
- implementation order should be considered using the grouped structure, not the old list
- the item analyses are coherent enough to serve as the design basis for ratifiable subsystem specs
- the next step is not more free-floating roadmap ideation, but turning the blocks into actual design/spec work in sequence

---

## Appendix — Source notes assembled into this roadmap

This roadmap was assembled from the following analysis notes:

- item one — agent-owned semantic memory substrate
- item two — baton / transient continuity
- item three — loadable full-reference memory
- item five — environment memory
- item four — closure / end-of-arc synthesis
- regrouping / sequencing freeze
