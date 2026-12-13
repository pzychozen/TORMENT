# motifs.py  (auto-split motif sub-basins patch)
from __future__ import annotations
from dataclasses import dataclass, asdict, field
from typing import Any, Dict, List, Optional, Tuple
import os, json, time
from pathlib import Path
import numpy as np

from .embedding_store import (
    EmbeddingShardReader,
    load_embedding as _load_embedding_universal,
    _canonical_storage_root,
    _child_path,
)
from .pathing import safe_slug
from .legacy_motif_sources import LegacyMotifSources
from .motif_decision import (
    MotifDecisionPolicy,
    MotifReadModel,
    _unit,
    cosine,
    decide_attach_or_create,
    motif_density,
    motif_gravity_bonus,
    motif_label_from_summary,
    realize_attach_next_state,
    realize_create_next_state,
)
from .motif_geometry import motif_radius_from_member_vectors
from .motif_maintenance import entropy_report_for_geometry, merge_candidates_for_geometry
from .motif_split_policy import MotifSplitPlan, decide_motif_auto_split

def _now_ts() -> int:
    return int(time.time())

@dataclass
class Motif:
    motif_id: str
    domain_id: str
    label: str
    centroid: List[float]
    strength: float
    members: List[int]
    contributing_agents: List[str]
    stability_score: float
    created_ts: int
    last_active_ts: int
    member_sources: List[Any] = field(default_factory=list)

    def centroid_np(self) -> np.ndarray:
        return np.asarray(self.centroid, dtype=np.float32)

class _SourceBoundRegistry:
    """Carry an existing writer's graph through unchanged legacy consumers."""
    def __init__(self, registry, graph):
        self._registry, self._graph = registry, graph

    def __getattr__(self, name):
        return getattr(self._registry, name)

    def attach_or_create(self, *args, **kwargs):
        kwargs['source_graph'] = self._graph
        return self._registry.attach_or_create(*args, **kwargs)


class MotifRegistry:
    GRAVITY_STRENGTH_W = 0.10
    GRAVITY_DENSITY_W = 0.07
    GRAVITY_STABILITY_W = 0.05

    # NEW: conservative auto-split knobs
    AUTO_SPLIT_ENABLE = True
    AUTO_SPLIT_MIN_MEMBERS = 96
    AUTO_SPLIT_RADIUS_THRESHOLD = 0.22
    AUTO_SPLIT_IMPROVEMENT_MIN = 0.08

    def __init__(
        self,
        data_dir: str,
        workspace_id: str,
        domain_id: str,
        shard_reader: Optional[EmbeddingShardReader] = None,
        entity_payload_fn: Optional[Any] = None,
        qualified_members: bool = False,
    ) -> None:
        self.workspace_id = safe_slug(workspace_id, "workspace_id")
        self.domain_id = safe_slug(domain_id, "domain_id")

        self.data_dir = _canonical_storage_root(data_dir)
        motif_dir = os.path.realpath(os.path.join(self.data_dir, "workspaces", self.workspace_id, "domains", self.domain_id))
        if not motif_dir.startswith(self.data_dir + os.sep):
            raise ValueError(f"Motif path escapes base: {motif_dir!r}")
        self._motif_base = motif_dir
        os.makedirs(motif_dir, exist_ok=True)
        self.path = _child_path(motif_dir, "motifs.json")
        self.events_path = _child_path(motif_dir, "motif_events.jsonl")
        self.merges_path = _child_path(motif_dir, "motif_merges.json")
        self._merge_suggestions: Dict[str, Dict[str, Any]] = {}
        self.motifs: Dict[str, Motif] = {}
        self._next_id: int = 1  # monotonic counter — never decreases
        # Shard-aware embedding loading
        self._shard_reader = shard_reader
        # Callable: entity_payload_fn(eid) -> dict or None  (for embedding_ref lookup)
        self._entity_payload_fn = entity_payload_fn
        self._qualified_members = qualified_members
        self.sources = LegacyMotifSources(self.data_dir, self.workspace_id, self.domain_id)
        self._load()

    def _guard(self, path: str) -> str:
        rp = os.path.realpath(path)
        base = os.path.realpath(self._motif_base)
        if rp != base and not rp.startswith(base + os.sep):
            raise ValueError(f"Path escapes motif root: {rp!r}")
        return rp

    @staticmethod
    def _extract_id_number(motif_id: str) -> int:
        """Extract the numeric suffix from a motif ID for counter recovery."""
        # Handles both "motif_domain_0005" and "motif_domain_0003_split0006"
        import re
        nums = re.findall(r'(\d+)', motif_id)
        return max(int(n) for n in nums) if nums else 0

    def _next_motif_id(self, prefix: str = "") -> str:
        """Generate a unique motif ID using the monotonic counter."""
        p = prefix or f"motif_{self.domain_id}"
        mid = f"{p}_{self._next_id:04d}"
        self._next_id += 1
        return mid

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        with open(self._guard(self.path), "r", encoding="utf-8") as f:
            obj = json.load(f)
        max_seen = 0
        for mid, md in obj.get("motifs", {}).items():
            self.motifs[mid] = Motif(
                motif_id=mid,
                domain_id=self.domain_id,
                label=md.get("label", mid),
                centroid=list(md.get("centroid", [])),
                strength=float(md.get("strength", 0.1)),
                members=list(md.get("members", [])),
                member_sources=list(md.get("member_sources", [None] * len(md.get("members", [])))), 
                contributing_agents=list(md.get("contributing_agents", [])),
                stability_score=float(md.get("stability_score", 0.5)),
                created_ts=int(md.get("created_ts", _now_ts())),
                last_active_ts=int(md.get("last_active_ts", _now_ts())),
            )
            max_seen = max(max_seen, self._extract_id_number(mid))
        # Resume counter past the highest ID ever seen — never reuse
        self._next_id = max(self._next_id, max_seen + 1)
        if os.path.exists(self.merges_path):
            try:
                with open(self._guard(self.merges_path), "r", encoding="utf-8") as f:
                    ms = json.load(f)
                self._merge_suggestions = dict(ms.get("suggestions", {}))
            except Exception:
                self._merge_suggestions = {}

    def save(self) -> None:
        obj = {"motifs": {mid: asdict(m) for mid, m in self.motifs.items()}}
        with open(self._guard(self.path), "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, sort_keys=True)

    def save_merges(self) -> None:
        obj = {"suggestions": self._merge_suggestions}
        with open(self._guard(self.merges_path), "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, sort_keys=True)

    def _log_event(self, evt: Dict[str, Any]) -> None:
        evt = dict(evt)
        evt.setdefault("ts", _now_ts())
        evt.setdefault("workspace_id", self.workspace_id)
        evt.setdefault("domain_id", self.domain_id)
        with open(self._guard(self.events_path), "a", encoding="utf-8") as f:
            f.write(json.dumps(evt, ensure_ascii=False) + "\n")

    def _density(self, m: Motif) -> float:
        # Basin depth extends to 128 members — epistemic principle:
        # deeper basins (more reinforcing observations) remain distinguishable
        return motif_density(len(m.members))

    def _gravity_bonus(self, m: Motif) -> float:
        return motif_gravity_bonus(self._read_model(m), self._decision_policy())

    def _decision_policy(self) -> MotifDecisionPolicy:
        return MotifDecisionPolicy(
            self.GRAVITY_STRENGTH_W,
            self.GRAVITY_DENSITY_W,
            self.GRAVITY_STABILITY_W,
        )

    @staticmethod
    def _read_model(motif: Motif) -> MotifReadModel:
        return MotifReadModel(
            motif.motif_id,
            motif.domain_id,
            motif.label,
            tuple(motif.centroid),
            motif.strength,
            len(motif.members),
            tuple(motif.contributing_agents),
            motif.stability_score,
            motif.created_ts,
            motif.last_active_ts,
        )

    def domain_centroid(self, dim: int) -> np.ndarray:
        if not self.motifs:
            return np.zeros(dim, dtype=np.float32)
        cs = []
        ws = []
        for m in self.motifs.values():
            c = m.centroid_np()
            if c.size != dim:
                continue
            w = max(1e-6, float(m.strength)) * (1.0 + self._gravity_bonus(m))
            cs.append(c)
            ws.append(w)
        if not cs:
            return np.zeros(dim, dtype=np.float32)
        W = np.asarray(ws, dtype=np.float32)
        C = np.vstack(cs)
        out = (C * W[:, None]).sum(axis=0) / (W.sum() + 1e-12)
        return _unit(out)

    def _member_embedding(self, eid: int) -> Optional[np.ndarray]:
        # Try universal loader (shard → legacy fallback)
        payload: Dict[str, Any] = {}
        if self._entity_payload_fn:
            try:
                payload = self._entity_payload_fn(int(eid)) or {}
            except Exception:
                payload = {}
        vec = _load_embedding_universal(
            int(eid), payload, self._shard_reader, self.data_dir
        )
        if vec is not None:
            return _unit(vec)
        # Final fallback: direct legacy file (for backward compat)
        try:
            p = _child_path(self.data_dir, f"emb_{int(eid)}.npy")
        except ValueError:
            return None
        if not os.path.exists(p):
            return None
        try:
            return _unit(np.load(self._guard(p)))
        except Exception:
            return None

    def for_source_graph(self, graph):
        return _SourceBoundRegistry(self, graph)

    def source_reference(self, graph, eid: int):
        return self.sources.bind(graph, eid)

    def _member_sources(self, m: Motif):
        if not m.member_sources:
            return [None] * len(m.members)
        if len(m.member_sources) != len(m.members):
            return [None] * len(m.members)  # retain malformed historical rows, never zip/truncate
        return m.member_sources

    def _member_vector(self, m: Motif, index: int):
        eid = int(m.members[index])
        source = self._member_sources(m)[index]
        if source is not None:
            vector = self.sources.vector(source, eid)
            return None if vector is None else _unit(vector)
        if self._qualified_members:
            return None
        return self._member_embedding(eid)  # standalone historical fixtures only

    def current_memberships(self, graph, *, scope: str, qualifier: str):
        result = {}
        for mid, motif in self.motifs.items():
            for eid, ref in zip(motif.members, self._member_sources(motif)):
                if not isinstance(ref, dict) or ref.get('scope') != scope or ref.get('qualifier') != qualifier:
                    continue
                ent = graph.entities.get(int(eid))
                if ent is None or self.sources.resolve(ref, int(eid)) is None:
                    continue
                if not self.sources._matches(ref, dict(born_step=ent.born_step, payload=ent.payload)):
                    continue
                if Path(graph.data_dir).resolve() != self.sources._path(scope, qualifier):
                    continue
                ids = result.setdefault(int(eid), [])
                if mid not in ids:
                    ids.append(mid)
        return result

    def _motif_radius(self, m: Motif) -> float:
        return motif_radius_from_member_vectors(
            m.centroid,
            (self._member_vector(m, i) for i in range(len(m.members))),
        )

    def _two_means_split(self, X: np.ndarray, seed_a: int, seed_b: int, iters: int = 12) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        ca = X[seed_a].copy()
        cb = X[seed_b].copy()
        assign = np.zeros((X.shape[0],), dtype=np.int32)
        for _ in range(iters):
            da = np.sum((X - ca[None, :]) ** 2, axis=1)
            db = np.sum((X - cb[None, :]) ** 2, axis=1)
            assign = (db < da).astype(np.int32)
            if np.all(assign == 0) or np.all(assign == 1):
                break
            ca = _unit(X[assign == 0].mean(axis=0))
            cb = _unit(X[assign == 1].mean(axis=0))
        return assign, ca, cb

    def _maybe_split_motif(self, motif_id: str) -> Optional[Dict[str, Any]]:
        m = self.motifs.get(motif_id)
        if m is None:
            return None
        vectors = [self._member_vector(m, i) for i in range(len(m.members))]
        # A split must not erase unresolved original memberships. The numerical
        # policy is unchanged; incomplete qualified source evidence cannot publish.
        if self._qualified_members and any(v is None for v in vectors):
            return None
        split = decide_motif_auto_split(
            ((i, v) for i, v in enumerate(vectors)),
            m.centroid_np(),
            enabled=self.AUTO_SPLIT_ENABLE,
            min_members=self.AUTO_SPLIT_MIN_MEMBERS,
            radius_threshold=self.AUTO_SPLIT_RADIUS_THRESHOLD,
            improvement_min=self.AUTO_SPLIT_IMPROVEMENT_MIN,
        )
        if not isinstance(split, MotifSplitPlan):
            return None

        # rewrite original motif as cluster 0, create child motif for cluster 1
        child_mid = self._next_motif_id(prefix=f"{m.motif_id}_split")
        child_label = f"{m.label} sub-basin"

        sources = self._member_sources(m)
        members0 = [m.members[i] for i in split.parent_members]
        members1 = [m.members[i] for i in split.child_members]
        sources0 = [sources[i] for i in split.parent_members]
        sources1 = [sources[i] for i in split.child_members]

        m.members = members0
        m.member_sources = sources0
        m.centroid = list(split.parent_centroid)
        m.strength = float(max(0.18, min(1.0, 0.12 + 0.88 * (1.0 - np.exp(-len(m.members) / 24.0)))))
        m.last_active_ts = _now_ts()

        self.motifs[child_mid] = Motif(
            motif_id=child_mid,
            domain_id=self.domain_id,
            label=child_label,
            centroid=list(split.child_centroid),
            strength=float(max(0.15, min(1.0, 0.12 + 0.88 * (1.0 - np.exp(-len(members1) / 24.0))))),
            members=members1,
            member_sources=sources1,
            contributing_agents=list(m.contributing_agents),
            stability_score=float(m.stability_score),
            created_ts=_now_ts(),
            last_active_ts=_now_ts(),
        )
        self.save()
        evt = {
            "type": "MOTIF_SPLIT",
            "parent": motif_id,
            "child": child_mid,
            "parent_members": len(members0),
            "child_members": len(members1),
            "radius_before": float(split.radius_before),
            "sse_improvement": float(split.sse_improvement),
        }
        self._log_event(evt)
        return evt

    def attach_or_create(
        self,
        embedding: np.ndarray,
        memory_eid: int,
        agent_id: str,
        summary: str,
        attach_threshold: float = 0.72,
        source_graph: Any = None,
    ) -> Tuple[List[str], Optional[str]]:
        source = self.source_reference(source_graph, memory_eid) if source_graph is not None else None
        decision = decide_attach_or_create(
            tuple(self._read_model(motif) for motif in self.motifs.values()),
            embedding,
            attach_threshold,
            self._decision_policy(),
        )

        if decision.kind == "ATTACH_EXISTING":
            m = self.motifs[decision.selected.runtime_motif_id]
            if m.member_sources and len(m.member_sources) != len(m.members):
                raise ValueError("motif source/member alignment is unresolved")
            next_state = realize_attach_next_state(
                decision, agent_id=agent_id, last_active_ts=_now_ts()
            )
            m.centroid = list(next_state.centroid)
            # Legacy list semantics intentionally remain append-only, including repeats.
            m.member_sources = list(self._member_sources(m)) + [source]
            m.members.append(int(memory_eid))
            m.contributing_agents = list(next_state.contributing_agents)
            m.strength = next_state.strength
            m.stability_score = next_state.stability_score
            m.last_active_ts = next_state.last_active_ts

            self.save()
            self._log_event({
                "type": "MOTIF_ATTACH",
                "motif_id": m.motif_id,
                "memory_eid": int(memory_eid),
                "agent_id": agent_id,
                "raw_sim": float(decision.raw_similarity),
                "attach_score": float(decision.attach_score),
                "effective_threshold": float(decision.effective_threshold),
                "density": float(decision.pre_mutation_density),
                "gravity_bonus": float(self._gravity_bonus(m)),
                "stability_score": float(m.stability_score),
                "strength": float(m.strength),
            })

            split_evt = self._maybe_split_motif(m.motif_id)
            if split_evt is not None:
                return [split_evt["parent"], split_evt["child"]], None

            return [m.motif_id], None

        mid = self._next_motif_id()
        next_state = realize_create_next_state(
            decision,
            runtime_motif_id=mid,
            domain_id=self.domain_id,
            summary=summary,
            agent_id=agent_id,
            created_ts=_now_ts(),
            last_active_ts=_now_ts(),
        )
        self.motifs[mid] = Motif(
            motif_id=mid,
            domain_id=next_state.domain_id,
            label=next_state.label,
            centroid=list(next_state.centroid),
            strength=next_state.strength,
            members=[int(memory_eid)],
            member_sources=[source],
            contributing_agents=list(next_state.contributing_agents),
            stability_score=next_state.stability_score,
            created_ts=next_state.created_ts,
            last_active_ts=next_state.last_active_ts,
        )
        self.save()
        self._log_event({
            "type": "MOTIF_CREATE",
            "motif_id": mid,
            "memory_eid": int(memory_eid),
            "agent_id": agent_id,
            "label": next_state.label,
        })
        return [mid], mid

    def _label_from_summary(self, summary: str) -> str:
        return motif_label_from_summary(self.domain_id, summary)

    def entropy_report(self, target_n: int = 24) -> Dict[str, Any]:
        return entropy_report_for_geometry(
            tuple(self.motifs.values()), target_n=target_n,
        )

    def suggest_merges(self, sim_threshold: float = 0.93, max_suggestions: int = 20) -> List[Dict[str, Any]]:
        candidates = merge_candidates_for_geometry(
            tuple(self.motifs.values()), sim_threshold=sim_threshold,
        )
        out: List[Dict[str, Any]] = []
        for s, a, b in candidates[:max_suggestions]:
            sid = f"merge_{a}__{b}"
            if sid in self._merge_suggestions:
                self._merge_suggestions[sid]["sim"] = float(s)
                continue
            self._merge_suggestions[sid] = {
                "suggestion_id": sid,
                "a": a,
                "b": b,
                "sim": float(s),
                "status": "suggested",
                "created_ts": _now_ts(),
                "updated_ts": _now_ts(),
            }
            self._log_event({"type": "MOTIF_MERGE_SUGGESTED", "suggestion_id": sid, "a": a, "b": b, "sim": float(s)})
            out.append(self._merge_suggestions[sid])
        if out:
            self.save_merges()
        return out

    def list_merge_suggestions(self, status: str = "suggested", limit: int = 200) -> List[Dict[str, Any]]:
        items = list(self._merge_suggestions.values())
        if status and status != "any":
            items = [x for x in items if x.get("status") == status]
        items.sort(key=lambda x: (x.get("status"), float(x.get("sim", 0.0)), int(x.get("updated_ts", 0))), reverse=True)
        return items[:limit]

    def decide_merge(self, suggestion_id: str, decision: str, note: str = "") -> Dict[str, Any]:
        if suggestion_id not in self._merge_suggestions:
            raise ValueError("unknown suggestion_id")
        sug = self._merge_suggestions[suggestion_id]
        decision = decision.strip().lower()
        if decision not in ("approve", "reject", "reset"):
            raise ValueError("invalid decision")
        if decision == "approve":
            a = sug["a"]; b = sug["b"]
            if a not in self.motifs or b not in self.motifs:
                sug["status"] = "rejected"
                sug["updated_ts"] = _now_ts()
                self.save_merges()
                self._log_event({"type": "MOTIF_MERGE_FAILED", "suggestion_id": suggestion_id, "reason": "missing motif"})
                return sug
            ma = self.motifs[a]; mb = self.motifs[b]
            keep, drop = (ma, mb) if ma.strength >= mb.strength else (mb, ma)
            ca = keep.centroid_np(); cb = drop.centroid_np()
            if ca.size == cb.size and ca.size > 0:
                wa = max(1e-6, float(keep.strength)); wb = max(1e-6, float(drop.strength))
                newc = _unit((ca * wa + cb * wb) / (wa + wb))
                keep.centroid = newc.tolist()
            # Preserve the supported union by source identity. Bare historical
            # entries stay bare; equal EIDs from different graphs are not duplicates.
            pairs = list(zip(keep.members, self._member_sources(keep))) + list(zip(drop.members, self._member_sources(drop)))
            unique = {}
            for eid, ref in pairs:
                key = (int(eid), json.dumps(ref, sort_keys=True))
                unique.setdefault(key, (eid, ref))
            # Preserve the original EID sort; equal local IDs retain the
            # existing keep-then-drop occurrence order, not an owner ranking.
            ordered = sorted(unique.values(), key=lambda pair: int(pair[0]))
            keep.members = [eid for eid, ref in ordered]
            keep.member_sources = [ref for eid, ref in ordered]
            keep.contributing_agents = sorted(list(set(keep.contributing_agents + drop.contributing_agents)))
            keep.strength = float(min(1.0, keep.strength + 0.5 * drop.strength))
            keep.last_active_ts = _now_ts()
            del self.motifs[drop.motif_id]
            self.save()
            sug["status"] = "approved"
            sug["updated_ts"] = _now_ts()
            sug["note"] = note
            self.save_merges()
            self._log_event({"type": "MOTIF_MERGED", "suggestion_id": suggestion_id, "keep": keep.motif_id, "drop": drop.motif_id})
            return sug
        elif decision == "reject":
            sug["status"] = "rejected"
            sug["updated_ts"] = _now_ts()
            sug["note"] = note
            self.save_merges()
            self._log_event({"type": "MOTIF_MERGE_REJECTED", "suggestion_id": suggestion_id, "note": note})
            return sug
        else:
            sug["status"] = "suggested"
            sug["updated_ts"] = _now_ts()
            self.save_merges()
            self._log_event({"type": "MOTIF_MERGE_RESET", "suggestion_id": suggestion_id})
            return sug

    def update_entropy_and_suggest(self, target_n: int = 24, entropy_high: float = 0.72, sim_threshold: float = 0.93, max_suggestions: int = 20, auto_merge: bool = False, auto_merge_trigger: float = 0.80) -> Dict[str, Any]:
        rep = self.entropy_report(target_n=target_n)
        self._log_event({"type": "MOTIF_ENTROPY", **rep})
        if rep.get("entropy_score", 0.0) >= entropy_high:
            self.suggest_merges(sim_threshold=sim_threshold, max_suggestions=max_suggestions)
        if auto_merge and rep.get("entropy_score", 0.0) >= auto_merge_trigger:
            suggs = self.list_merge_suggestions(status="suggested", limit=5)
            approved = 0
            for s in suggs:
                if approved >= 2:
                    break
                if float(s.get("sim", 0.0)) >= (sim_threshold + 0.01):
                    self.decide_merge(s["suggestion_id"], "approve", note="auto-merge")
                    approved += 1
            rep["auto_merged"] = approved
        return rep

    def active(self, top_k: int = 8) -> List[Dict[str, Any]]:
        ms = sorted(
            self.motifs.values(),
            key=lambda m: (m.strength + self._gravity_bonus(m), m.last_active_ts),
            reverse=True
        )[:top_k]
        return [{
            "motif_id": m.motif_id,
            "label": m.label,
            "strength": m.strength,
            "stability_score": m.stability_score,
            "density": self._density(m),
            "gravity_bonus": self._gravity_bonus(m),
            "radius": self._motif_radius(m),
            "members": len(m.members),
        } for m in ms]
