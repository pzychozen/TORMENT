"""Read a scoped saved CharacterState without measuring or changing it.

An observation in the saved history establishes that a score was recorded at
a caller step. The inherited state does not retain the calculation's input
provenance, so this projection never certifies those inputs or persona change.
"""
from __future__ import annotations

import hashlib
import json
import math


SCHEMA = "nornweave.saved-character-measurement/1"
_DIRECTIONS = frozenset({"toward_seed", "away_seed", "stable"})


def _absent(status, reason):
    return dict(schema=SCHEMA, status=status, reason=reason,
                last_recorded_observation=None, saved_state_snapshot=None)


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def saved_character_measurement(runtime, config):
    """Return bounded metadata after the host has checked scope/read trust.

Only the cognition owner's ``character_store.load_state`` is used. No native query, seed lookup,
embedding, measurement, receipt or save operation is available through this
helper. The authored-only branch precedes even runtime attribute access.
"""
    if config.get("character_enabled") is False:
        return _absent("unavailable", "character_disabled")
    if config.get("experience_mode", "adaptive") == "authored_only":
        return _absent("unavailable", "history_disabled")
    if runtime is None:
        return _absent("unavailable", "runtime_unavailable")
    try:
        # NativePublicTormentRuntime deliberately refuses generic facade
        # fallthrough, including runtime.character_store. This governed read
        # names the retained external-state owner explicitly and fixes scope.
        state = runtime.cognition_fabric.character_store.load_state(config["workspace"], config["agent"])
        if state is None:
            return _absent("unrecorded", "no_saved_character_state")
        projection = state.to_dict()
        definition = config["authored_definition"]
        if (not config.get("home_instance_id") or not isinstance(projection, dict)
                or projection.get("workspace_id") != config["workspace"]
                or projection.get("agent_id") != config["agent"]
                or projection.get("seed_id") != definition["seed_id"]):
            return _absent("unavailable", "saved_character_scope_mismatch")
        history = projection.get("drift_history")
        if not isinstance(history, list) or len(history) > 50:
            raise ValueError("Invalid observation history")
        for row in history:
            if (not isinstance(row, (list, tuple)) or len(row) != 2
                    or type(row[0]) is not int or row[0] <= 0
                    or not _finite(row[1]) or not -1 <= row[1] <= 1):
                raise ValueError("Invalid saved observation")
        if (not _finite(projection.get("drift_score"))
                or not -1 <= projection["drift_score"] <= 1
                or not _finite(projection.get("distance_to_seed"))
                or projection.get("drift_direction") not in _DIRECTIONS):
            raise ValueError("Invalid saved metrics")
        # Hash the whole loaded CharacterState projection, not just the visible
        # metrics. This is not a claim to hash the raw file or unknown fields.
        digest = hashlib.sha256(json.dumps(projection, sort_keys=True,
            ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")).hexdigest()
        source = dict(basis="saved_character_state", home_instance_id=config["home_instance_id"],
            workspace_id=config["workspace"], agent_id=config["agent"],
            seed_id=definition["seed_id"], state_projection_sha256=digest,
            observation_field="drift_history[-1]" if history else None)
        if not history:
            return dict(_absent("unrecorded", "no_recorded_measurement"),
                        retained_observations=0, source=source)
        last_step, last_score = history[-1]
        return dict(schema=SCHEMA, status="recorded", basis="saved_character_state",
            last_recorded_observation=dict(step=last_step, drift_score=last_score),
            saved_state_snapshot={key: projection[key] for key in
                ("drift_score", "drift_direction", "distance_to_seed")},
            retained_observations=len(history), source=source,
            input_support=dict(status="unverified", reason="measurement_input_provenance_not_saved"),
            meaning=dict(
                step="Caller-supplied write step, not elapsed time.",
                drift_score="An engineering score derived from embedding distance to the character reference; higher means closer. It does not rewrite authored identity.",
                drift_direction="The saved comparison with the previous saved distance, using a 0.03 threshold. That prior may be an initial state; this history does not retain distances for verifying the comparison.",
                snapshot="Current saved fields are separate from the last recorded step: baseline maintenance can change distance or direction without adding an observation.",
                support="Recorded does not mean the inputs were verified. A zero or stable label alone cannot establish stability or a change in personality."))
    except (AttributeError, KeyError, OSError, TypeError, ValueError, OverflowError):
        # No path, private text or raw parsing exception crosses this boundary.
        return _absent("unavailable", "saved_character_state_unreadable_or_invalid")
