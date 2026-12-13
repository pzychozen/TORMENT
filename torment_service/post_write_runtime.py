"""Explicit legacy post-write runtime boundary for :mod:`torment_service.fabric`.

This module deliberately has no substrate imports and no native adapter.  Its
single production implementation is a narrow legacy adapter over the exact
objects selected by Fabric during the preceding legacy write.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import logging
import os
from types import MappingProxyType
from typing import Any, Callable, Mapping, Protocol

import numpy as np

from .character_drift_runtime import (
    CharacterDriftPostWriteRequest,
    CharacterDriftRuntimePort,
    LegacyCharacterDriftRuntime,
)
from .character_gravity_runtime import (
    CharacterGravityCorrectionRequest,
    CharacterGravityCorrectionRuntimePort,
    LegacyCharacterGravityCorrectionRuntime,
)
from .derived_memory_runtime import DerivedMemoryRuntimeContext, DerivedMemoryRuntimePort
from .memory_runtime_access import PostWriteMemoryEnumerationPort, PostWriteMemoryReadPort
from .motif_geometry_port import MotifGeometryPort
from .srg_runtime_state import SRGTransientRuntimePort
from .world_runtime import WorldRuntimePort


class PostWriteStorageOutcome(str, Enum):
    """Process-local classification of the already-completed storage branch."""

    NO_WRITE = "NO_WRITE"
    REINFORCED_EXISTING = "REINFORCED_EXISTING"
    CREATED_NEW = "CREATED_NEW"


@dataclass(frozen=True)
class FabricPostWriteContext:
    """Immutable facts consumed by Fabric's legacy post-write runtime.

    This is orchestration state only: it is not serialized or persisted and
    does not model a native storage operation.
    """

    workspace_id: str
    agent_id: str
    scope: str
    chosen_domain: str
    step: int
    storage_outcome: PostWriteStorageOutcome
    stored: bool
    eid: int | None
    created_motif: str | None
    motif_ids: tuple[str, ...]
    half_life_days: float | None
    summary: str
    embedding: np.ndarray
    memory_class: str
    memory_type: str
    strength: float
    confidence: float
    promotion_score: float
    stability_delta: float
    tri_mod: Mapping[str, float]
    debug: Mapping[str, Any]
    srg_state: Mapping[str, Any] | None
    phase_durations: Mapping[str, Any]
    state_symbol: str | None
    affect_tag: str | None
    affect_conf: float | None
    skip_packet_emission: bool

    @classmethod
    def make(cls, **values: Any) -> "FabricPostWriteContext":
        """Freeze mutable mapping carriers at the Fabric boundary."""
        for name in ("tri_mod", "debug", "phase_durations"):
            values[name] = MappingProxyType(dict(values[name] or {}))
        srg_state = values.get("srg_state")
        values["srg_state"] = MappingProxyType(dict(srg_state)) if isinstance(srg_state, Mapping) else None
        values["motif_ids"] = tuple(values["motif_ids"])
        return cls(**values)


@dataclass(frozen=True)
class FabricPostWriteOutcome:
    """The only post-write value currently consumed by Fabric's public reply."""

    proposal_id: str | None = None


@dataclass(frozen=True)
class LegacyFabricPostWriteDependencies:
    """Legacy-only mutable objects and callbacks selected by Fabric.

    The adapter receives the existing in-memory graph, registry, workspace and
    Fabric owner; it never reloads, recreates, or wraps any legacy state.
    """

    owner: Any
    workspace: Any
    graph: Any
    world_runtime: WorldRuntimePort
    derived_memory_runtime: DerivedMemoryRuntimePort
    memory_access: PostWriteMemoryReadPort
    memory_enumeration: PostWriteMemoryEnumerationPort
    srg_runtime: SRGTransientRuntimePort
    embedding_dimension: int
    identity: Any
    motif_registry: Any | None
    motif_runtime: Any | None
    model_state: Any
    kernel_context: Any
    agent_key: str
    detect_canon_conflict: Callable[[str, str, float], tuple[bool, float, str]]
    proposal_allowed: Callable[..., bool]
    random_chance: Callable[[float], bool]
    save_checkpoint: Callable[..., Any]
    build_motif_summary: Callable[..., Any]
    build_shard_snapshot: Callable[..., Any]
    hivemind_log: logging.Logger
    character_drift_runtime: CharacterDriftRuntimePort | None = None
    character_gravity_runtime: CharacterGravityCorrectionRuntimePort | None = None
    bridge_geometry: MotifGeometryPort | None = None


class FabricPostWriteRuntimePort(Protocol):
    def run(self, context: FabricPostWriteContext) -> FabricPostWriteOutcome:
        """Run post-write work without changing Fabric's storage selection."""


class LegacyFabricPostWriteAdapter:
    """Exact legacy runtime adapter for Fabric's post-storage tail."""

    def __init__(self, dependencies: LegacyFabricPostWriteDependencies) -> None:
        self._deps = dependencies

    def run(self, context: FabricPostWriteContext) -> FabricPostWriteOutcome:
        if context.storage_outcome is PostWriteStorageOutcome.CREATED_NEW:
            self._run_created_memory_consumers(context)
        self._run_world_step(context)
        self._run_character_drift(context)
        self._run_checkpoint(context)
        self._run_compression(context)
        proposal_id = self._run_proposal(context)
        self._run_bridges(context)
        return FabricPostWriteOutcome(proposal_id=proposal_id)

    def _run_created_memory_consumers(self, context: FabricPostWriteContext) -> None:
        self._run_contradiction_surface(context)
        self._run_srg_collision(context)
        self._run_hivemind(context)
        self._run_motif_maintenance_and_anchors(context)

    def _run_contradiction_surface(self, context: FabricPostWriteContext) -> None:
        deps = self._deps
        if not (context.scope == "private" and context.memory_class == "core" and context.eid is not None):
            return
        try:
            outcome = deps.memory_access.search_by_embedding(
                context.embedding, top_k=3, user_id=context.agent_id,
            )
            if outcome.status == "ZERO_NORM":
                return
            for hit in outcome.hits:
                old_eid = int(hit.eid)
                if old_eid <= 0 or old_eid == context.eid:
                    continue
                if hit.view.memory_class != "core":
                    continue
                similarity = float(hit.raw_score)
                is_conflict, score, reason = deps.detect_canon_conflict(
                    context.summary, hit.view.summary, similarity,
                )
                if is_conflict:
                    deps.workspace.conflicts[context.chosen_domain].add(
                        eid_a=old_eid,
                        eid_b=int(context.eid),
                        sim=similarity,
                        conflict_score=float(score),
                        reason=str(reason or "heuristic"),
                        origin_scope="private",
                        origin_agent_id=context.agent_id,
                        origin_domain_id=None,
                    )
                    break
        except Exception as exc:
            deps.owner._log.debug("private contradiction surface skipped: %s", exc)

    def _run_srg_collision(self, context: FabricPostWriteContext) -> None:
        deps = self._deps
        if not (deps.owner._srg_enable and context.srg_state and context.eid is not None):
            return
        try:
            # A native public retry may have a partially/applied pair owned by
            # that operation. Direct/legacy calls retain their original law.
            resume = getattr(deps.srg_runtime, "resume_public_collision", None)
            if resume is not None and resume():
                return
            from .srg_engine import SRGMemoryState, collision

            new_normalized = context.embedding / (np.linalg.norm(context.embedding) + 1e-12)
            best_similarity = 0.0
            selected = None
            selected_state = None
            for candidate in deps.memory_enumeration.list_current():
                if candidate.eid == int(context.eid):
                    continue
                effective_state = deps.srg_runtime.effective_srg_state(candidate)
                if not effective_state:
                    continue
                qualified = deps.memory_access.read_current_embedding(
                    candidate.eid, expected_dimension=deps.embedding_dimension,
                )
                if qualified is None:
                    continue
                vector = qualified.as_float32()
                norm = float(np.linalg.norm(vector))
                if norm < 1e-12:
                    continue
                similarity = float(np.dot(new_normalized, vector / norm))
                if similarity > best_similarity:
                    best_similarity = similarity
                    selected = candidate
                    selected_state = effective_state
            if selected is not None and selected_state is not None and best_similarity >= 0.75:
                incoming_view = deps.memory_access.get_current(int(context.eid))
                if incoming_view is None:
                    return
                # The freshly created legacy payload normally contains this
                # exact context state.  Prefer an already-effective overlay
                # for a same-process retry, but retain the original context
                # fallback when a live payload has not exposed it yet.
                incoming_state = (
                    deps.srg_runtime.effective_srg_state(incoming_view)
                    or context.srg_state
                )
                existing = SRGMemoryState.from_dict(dict(selected_state))
                incoming = SRGMemoryState.from_dict(dict(incoming_state))
                report = collision(existing, incoming, best_similarity, int(context.step))
                if report.get("collision"):
                    deps.srg_runtime.apply_collision(
                        existing=selected,
                        incoming=incoming_view,
                        existing_state=existing.to_dict(),
                        incoming_state=incoming.to_dict(),
                        incoming_report=report,
                    )
        except Exception as exc:
            deps.owner._log.debug("Failed to process SRG collision for eid=%s: %s", context.eid, exc)

    def _prepare_hivemind_packet(self, context):
        from .collective_models import ResonancePacket
        deps = self._deps
        owner = deps.owner
        emit_ok = True
        skip_reason = None
        provenance_class = None
        try:
            view = deps.memory_access.get_current(int(context.eid))
            if view is not None:
                emit_ok = not (
                    view.governance.non_shareable
                    or view.governance.collective_export_blocked
                )
                if not emit_ok:
                    skip_reason = "governance: non_shareable or export_blocked"
                if view.provenance.collective_echo:
                    provenance_class = "collective_echo"
                    emit_ok = False
                    skip_reason = "governance: collective provenance (echo invariant)"
        except Exception as exc:
            deps.hivemind_log.exception(
                "Hivemind packet governance evaluation failed ws=%s agent=%s eid=%s: %s",
                context.workspace_id, context.agent_id, context.eid, exc,
            )
        coherence = float(context.debug.get("coherence", 0.0) or 0.0)
        if emit_ok and coherence >= 0.15:
            embedding_hash = ""
            try:
                embedding_hash = hashlib.md5(context.embedding.tobytes()).hexdigest()[:12]
            except Exception as exc:
                owner._log.debug("Failed to compute embedding hash: %s", exc)
            resonance_score = None
            loop_type = None
            try:
                view = deps.memory_access.get_current(int(context.eid))
                if view is not None:
                    resonance_score = view.payload.get("resonance_score")
                    loop_type = view.payload.get("loop_type")
            except Exception as exc:
                owner._log.debug("Failed to extract resonance data for packet: %s", exc)
            drift = drift_direction = seed_id = None
            try:
                character_state = owner.character_store.load_state(context.workspace_id, context.agent_id)
                if character_state:
                    drift = character_state.drift_score
                    drift_direction = character_state.drift_direction
                    seed_id = character_state.seed_id
            except Exception as exc:
                owner._log.debug("Failed to load character state for packet: %s", exc)
            srg = context.srg_state or {}
            packet = ResonancePacket(
                workspace_id=context.workspace_id,
                agent_id=context.agent_id,
                domain_id=context.chosen_domain,
                source_eid=int(context.eid),
                summary=str(context.summary),
                embedding_hash=embedding_hash,
                cycle_stage=str(context.tri_mod.get("cycle_stage", "")),
                identity_state=str(context.tri_mod.get("identity_state", "")),
                coherence=coherence,
                stability_delta=float(context.stability_delta),
                corridor_angle_deg=context.phase_durations.get("corridor_angle_deg"),
                corridor_duration_steps=int(context.phase_durations.get("corridor_duration_steps", 0)),
                phase_duration_steps=int(context.phase_durations.get("phase_duration_steps", 0)),
                motifs=list(context.motif_ids),
                created_motif=context.created_motif,
                state_symbol=context.state_symbol,
                resonance_score=float(resonance_score) if resonance_score is not None else None,
                loop_type=str(loop_type) if loop_type else None,
                drift_score=float(drift) if drift is not None else None,
                drift_direction=str(drift_direction) if drift_direction else None,
                seed_id=str(seed_id) if seed_id else None,
                srg_band=srg.get("R_band"),
                srg_heartbeat_class=srg.get("heartbeat_class"),
                srg_is_crystal=bool(srg.get("is_crystal", False)),
            )
            return packet, coherence, provenance_class, None
        return None, coherence, provenance_class, (skip_reason if not emit_ok else "coherence_below_threshold")

    def _run_hivemind(self, context: FabricPostWriteContext) -> None:
        deps = self._deps
        owner = deps.owner
        if owner._hivemind_enable and context.stored and context.eid is not None and not context.skip_packet_emission:
            try:
                from .collective_models import ResonancePacket

                packet, coherence, provenance_class, skip_reason = self._prepare_hivemind_packet(context)
                if packet is not None:
                    convergence = owner._get_collective_field(context.workspace_id).append_packet(
                        packet, embedding=context.embedding,
                    )
                    if owner._hivemind_telemetry_enable:
                        owner._emit_hivemind_packet_telemetry(
                            workspace_id=context.workspace_id, agent_id=context.agent_id,
                            domain_id=context.chosen_domain, source_eid=int(context.eid),
                            packet_emitted=True, gate_outcome="emitted", skip_reason=None,
                            coherence=coherence, provenance_class=provenance_class,
                            convergence_event=convergence,
                        )
                    if convergence is not None:
                        try:
                            owner._get_proposal_bridge(context.workspace_id).maybe_draft_proposal(
                                event=convergence.to_dict(),
                                proposal_registry=deps.workspace.proposals.get(context.chosen_domain),
                                embedding=context.embedding,
                            )
                        except Exception:
                            pass
                elif owner._hivemind_telemetry_enable:
                    owner._emit_hivemind_packet_telemetry(
                        workspace_id=context.workspace_id, agent_id=context.agent_id,
                        domain_id=context.chosen_domain, source_eid=int(context.eid),
                        packet_emitted=False, gate_outcome="skipped",
                        skip_reason=skip_reason,
                        coherence=coherence, provenance_class=provenance_class,
                    )
            except Exception as exc:
                deps.hivemind_log.exception(
                    "Hivemind packet emission failed ws=%s agent=%s eid=%s: %s",
                    context.workspace_id, context.agent_id, context.eid, exc,
                )
                if owner._hivemind_telemetry_enable:
                    owner._emit_hivemind_packet_telemetry(
                        workspace_id=context.workspace_id, agent_id=context.agent_id,
                        domain_id=context.chosen_domain, source_eid=int(context.eid),
                        packet_emitted=False, gate_outcome="error",
                        skip_reason="packet_emission_error", coherence=None,
                    )
        elif owner._hivemind_telemetry_enable:
            reasons = []
            if not owner._hivemind_enable:
                reasons.append("hivemind_disabled")
            if context.eid is None:
                reasons.append("source_eid_missing")
            if context.skip_packet_emission:
                reasons.append("packet_emission_skipped")
            owner._emit_hivemind_packet_telemetry(
                workspace_id=context.workspace_id, agent_id=context.agent_id,
                domain_id=context.chosen_domain,
                source_eid=int(context.eid) if context.eid is not None else None,
                packet_emitted=False, gate_outcome="blocked",
                skip_reason=",".join(reasons) or "outer_gate_blocked", coherence=None,
            )

    def _run_motif_maintenance_and_anchors(self, context: FabricPostWriteContext) -> None:
        deps = self._deps
        if deps.motif_runtime is None:
            return
        policy = deps.workspace.domain_policies.get(context.chosen_domain, {})
        try:
            deps.motif_runtime.update_entropy_and_suggest(
                target_n=int(policy.get("motif_entropy_target_n", 24)),
                entropy_high=float(policy.get("motif_entropy_high", 0.72)),
                sim_threshold=float(policy.get("motif_merge_similarity", 0.93)),
                max_suggestions=int(policy.get("motif_merge_max_suggestions", 20)),
                auto_merge=bool(policy.get("auto_merge_motifs", False)),
                auto_merge_trigger=float(policy.get("auto_merge_entropy_trigger", 0.80)),
            )
        except Exception as exc:
            deps.owner._log.debug("motif entropy update failed for domain=%s: %s", context.chosen_domain, exc)
        self._run_derived_memory(context)

    def _run_derived_memory(self, context: FabricPostWriteContext) -> None:
        """Run the fixed derived-memory slot with its three legacy boundaries.

        The native staging adapter reuses this semantic orchestration after
        explicitly reserving the operationally-excluded motif-maintenance
        slot.  The legacy caller above retains its existing ``motif_runtime``
        gate, so production behavior is unchanged.
        """
        deps = self._deps
        derived_context = DerivedMemoryRuntimeContext(
            workspace_id=context.workspace_id,
            agent_id=context.agent_id,
            domain_id=context.chosen_domain,
            trigger_scope=context.scope,
            step=int(context.step),
            motif_ids=tuple(context.motif_ids),
            affect_tag=context.affect_tag,
            affect_conf=context.affect_conf,
        )
        try:
            deps.derived_memory_runtime.maybe_emit_identity_anchor(derived_context)
        except Exception as exc:
            deps.owner._log.debug("identity anchor emission failed: %s", exc)
        try:
            deps.derived_memory_runtime.refine_identity_anchors(derived_context)
        except Exception as exc:
            deps.owner._log.debug("identity anchor refinement failed: %s", exc)
        try:
            deps.derived_memory_runtime.maybe_emit_mood_drift(derived_context)
        except Exception as exc:
            deps.owner._log.debug("mood drift emission failed: %s", exc)

    def _run_world_step(self, context: FabricPostWriteContext) -> None:
        deps = self._deps
        try:
            deps.world_runtime.advance_for_post_write(step=int(context.step))
        except Exception as exc:
            deps.owner._log.debug(
                "step_world failed at step=%s for workspace_id=%s agent_id=%s: %s",
                context.step, context.workspace_id, context.agent_id, exc,
            )

    def _run_character_drift(self, context: FabricPostWriteContext) -> None:
        deps = self._deps
        owner = deps.owner
        try:
            seed_id = str(deps.identity.seed.get("seed_id", "") or "").strip()
            runtime = deps.character_drift_runtime or LegacyCharacterDriftRuntime(
                character_enabled=owner._character_enable,
                drift_every=owner._character_drift_every,
                seed_id=seed_id,
                store=owner.character_store,
                graph=deps.graph,
                motif_registry=deps.motif_registry,
            )
            result = runtime.measure_for_post_write(CharacterDriftPostWriteRequest(
                workspace_id=context.workspace_id,
                agent_id=context.agent_id,
                current_step=int(context.step),
                stored=context.stored,
                storage_outcome=context.storage_outcome.value,
                trigger_scope=context.scope,
            ))
            if not result.measured or result.seed is None or result.drift is None:
                return
            drift = result.drift
            if result.high_drift:
                correction = deps.character_gravity_runtime or LegacyCharacterGravityCorrectionRuntime(
                    graph=deps.graph, motif_registry=deps.motif_registry, embedder=owner.kernel.embedder,
                )
                correction.correct_for_post_write(CharacterGravityCorrectionRequest(
                    workspace_id=context.workspace_id, agent_id=context.agent_id,
                    step=int(context.step), seed=result.seed, drift=drift,
                ))
            # Reflex remains an ordinary existing Fabric callback. The neutral
            # measurement port only reports its edge; it cannot invoke actions.
            reflex_key = (context.workspace_id, context.agent_id)
            was_high = owner._last_drift_was_high.get(reflex_key, False)
            owner._last_drift_was_high[reflex_key] = result.high_drift
            if result.high_drift and not was_high and owner.drift_reflex_callback is not None:
                try:
                    owner.drift_reflex_callback(context.workspace_id, context.agent_id, dict(drift))
                except Exception:
                    owner._log.exception("drift_reflex_callback raised for ws=%s agent=%s", context.workspace_id, context.agent_id)
        except Exception:
            pass

    def _run_checkpoint(self, context: FabricPostWriteContext) -> None:
        deps = self._deps
        owner = deps.owner
        if not (owner._checkpoint_enable and int(context.step) > 0 and int(context.step) % owner._checkpoint_interval == 0):
            return
        try:
            motif_summary = None
            try:
                registry = deps.workspace.motif_regs.get(context.chosen_domain)
                if registry:
                    motif_summary = deps.build_motif_summary(registry)
            except Exception as exc:
                owner._log.debug("checkpoint motif summary build failed: %s", exc)
            shard_snapshot = None
            try:
                private_directory = os.path.join(owner.data_dir, "workspaces", context.workspace_id, "agents", context.agent_id, "private", "embeddings")
                shard_snapshot = deps.build_shard_snapshot(private_directory, base_dir=owner.data_dir)
            except Exception as exc:
                owner._log.debug("checkpoint shard snapshot build failed for path=%s: %s", private_directory, exc)
            character_state = None
            try:
                from dataclasses import asdict
                state = owner.character_store.load_state(context.workspace_id, context.agent_id)
                if state:
                    character_state = asdict(state)
            except Exception as exc:
                owner._log.debug("checkpoint character state load failed: %s", exc)
            # Track-J fail-closed rule (restored from the pre-7G5A3D1 Fabric body):
            # the periodic checkpoint persists the requested agent's LIVE runtime
            # context looked up at save time.  deps.kernel_context was captured
            # before kernel.process; if the agent's context has since disappeared,
            # skip -- never save a stale context, recreate one, or use another agent's.
            checkpoint_context = owner._kernel_contexts.get(deps.agent_key)
            if checkpoint_context is None:
                owner._log.debug("checkpoint skipped: KernelRuntimeContext missing for %s", deps.agent_key)
            else:
                deps.save_checkpoint(
                    data_dir=owner.data_dir, workspace_id=context.workspace_id,
                    agent_id=context.agent_id, step=int(context.step),
                    model_state=deps.model_state, corridor_monitor=checkpoint_context.mon,
                    kernel_runtime_context=checkpoint_context, character_state_dict=character_state,
                    motif_summary=motif_summary, shard_snapshot=shard_snapshot,
                    max_checkpoints=owner._checkpoint_max_keep,
                )
        except Exception as exc:
            owner._log.debug("checkpoint save failed for step=%s: %s", context.step, exc)

    def _run_compression(self, context: FabricPostWriteContext) -> None:
        owner = self._deps.owner
        if not (owner._compress_enable and int(context.step) >= owner._compress_min_step):
            return
        try:
            from .compression import check_hard_cap, try_compress
            event = try_compress(owner, context.agent_id, dict(context.tri_mod), int(context.step), workspace_id=context.workspace_id)
            if event and (event.compressed + event.exported_deep) > 0:
                logging.getLogger("torment.compression").info("compression at step %s: %d compressed, %d exported deep (trigger=%s)", context.step, event.compressed, event.exported_deep, event.trigger)
            hard_cap_event = check_hard_cap(owner, context.agent_id, int(context.step), workspace_id=context.workspace_id)
            if hard_cap_event and (hard_cap_event.compressed + hard_cap_event.exported_deep) > 0:
                logging.getLogger("torment.compression").warning("HARD CAP compression at step %s: %d compressed, %d exported deep", context.step, hard_cap_event.compressed, hard_cap_event.exported_deep)
        except Exception:
            pass

    def _run_proposal(self, context: FabricPostWriteContext) -> str | None:
        deps = self._deps
        coupling_mode = str(deps.identity.seed.get("coupling_mode", "read_only"))
        if not (context.stored and context.scope == "private" and coupling_mode in ("propose", "sync") and context.half_life_days is not None):
            return None
        if not deps.proposal_allowed(
            deps.identity, deps.workspace.domain_policies.get(context.chosen_domain, {}),
            context.created_motif, context.promotion_score, context.strength,
            context.confidence, tri_mod=dict(context.tri_mod),
        ):
            return None
        registry = deps.workspace.proposals.get(context.chosen_domain)
        if registry is None:
            return None
        proposal = registry.submit(
            agent_id=context.agent_id, summary=context.summary, embedding=context.embedding,
            mtype=context.memory_type, confidence=context.confidence, strength=context.strength,
            half_life_days=float(context.half_life_days),
        )
        deps.owner.ident_store.save(deps.identity)
        return proposal.proposal_id

    def _run_bridges(self, context: FabricPostWriteContext) -> None:
        run_bridge_suggestions(
            context,
            workspace=self._deps.workspace,
            random_chance=self._deps.random_chance,
            geometry=self._deps.bridge_geometry,
        )


def run_bridge_suggestions(
    context: FabricPostWriteContext,
    *,
    workspace: Any,
    random_chance: Callable[[float], bool],
    geometry: MotifGeometryPort | None = None,
) -> None:
    """Run the one existing Fabric bridge-suggestion decision.

    ``geometry`` is an explicit read-only override for a qualified native
    caller.  Omitting it retains the legacy ``workspace.motif_regs`` input
    exactly.  BridgeRegistry errors intentionally propagate: this helper
    preserves the legacy post-write failure topology.
    """
    from .motif_options import from_prepared
    if not from_prepared(context).memory:
        return
    tear = float(context.tri_mod.get("tearing_risk", 0.0))
    probability = float(context.tri_mod.get("bridge_p", 0.08)) * (1.0 - 0.40 * tear)
    threshold = float(context.tri_mod.get("bridge_sim", 0.86)) + (0.03 * tear)
    probability = float(np.clip(probability, 0.02, 0.12))
    threshold = float(np.clip(threshold, 0.84, 0.92))
    if context.stored and random_chance(probability):
        workspace.bridges.suggest(
            geometry if geometry is not None else workspace.motif_regs,
            sim_threshold=threshold,
            max_new=5,
        )


__all__ = [
    "FabricPostWriteContext",
    "FabricPostWriteOutcome",
    "FabricPostWriteRuntimePort",
    "LegacyFabricPostWriteAdapter",
    "LegacyFabricPostWriteDependencies",
    "PostWriteStorageOutcome",
    "run_bridge_suggestions",
]
