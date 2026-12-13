"""Exact original I4D/public-route engineering fixture; no new character or dialogue."""
from pathlib import Path
import json
from torment_service.character import CharacterSeed,CharacterState
from torment_service.fabric import TormentFabric
from torment_service.substrate.native_public_ingest_executor import NativePublicIngestRequest
from torment_service.public_runtime import PublicRuntimeConfiguration,create_public_runtime
from test_b5_a3_production_native_resource_owner import _active_fixture,_Embedder


def _request(key: str, text: str, vector: list[float], *, step: int) -> NativePublicIngestRequest:
    return NativePublicIngestRequest(
        workspace_id="orchard", agent_id="aria", text=text, public_mutation_key=key,
        step=step, domain_id="personal", supplied_embedding=vector,
    )


def _enable_character(
    runtime,
    *,
    seed_eid: int,
    seed_motif_id: str,
    threshold: float = 0.10,
) -> CharacterSeed:
    """Install only synthetic external Character facts under the test root."""
    fabric = runtime.cognition_fabric
    identity = fabric.ident_store.load("orchard", "aria")
    assert identity is not None
    identity.seed.update({
        "seed_id": "i4d-aria-v1",
        "character_name": "Aria",
        "seed_text": "Aria is patient and enduring. Aria remains carefully grounded.",
    })
    fabric.ident_store.save(identity)
    seed = CharacterSeed(
        seed_id="i4d-aria-v1",
        character_name="Aria",
        seed_text=str(identity.seed["seed_text"]),
        seed_motif_id=seed_motif_id,
        seed_eids=[seed_eid],
        drift_window_steps=500,
        drift_correction_threshold=threshold,
    )
    fabric.character_store.save_seed("orchard", seed)
    fabric.character_store.save_state(
        "orchard", CharacterState("orchard", "aria", seed.seed_id, distance_to_seed=0.0),
    )
    fabric._character_enable = True
    fabric._character_drift_every = 1
    return seed


def _native_runtime(tmp_path: Path, monkeypatch):
    """Build an active synthetic root with pre-existing external facts only."""
    import torment_service.public_runtime as public_runtime

    monkeypatch.setattr(public_runtime, "TormentFabric", _NativeLaneFabric)
    root, _core, descriptor, profile, _agreement = _active_fixture(tmp_path)
    _prime_external_identity(root)
    runtime = create_public_runtime(root, _configuration(root, descriptor, profile))
    return root, runtime


class _NativeLaneFabric(TormentFabric):
    """Test-only Fabric construction matching B5-A3's admitted 3D lane."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.kernel.embedder = _Embedder()


def _prime_external_identity(root: Path) -> bytes:
    """Create frozen external identity/config before native service startup."""
    fabric = _NativeLaneFabric(data_dir=str(root))
    try:
        workspace = fabric.get_workspace("orchard", domains=["personal", "archive", "research"])
        # Auto-merge is a separately-qualified maintenance operation.  The
        # public NATIVE fixture retains a persisted, inactive external policy
        # before the runtime factory can consume it.
        workspace.domain_policies["personal"]["auto_merge_motifs"] = False
        Path(workspace.domain_policies_path).write_text(
            json.dumps({"policies": workspace.domain_policies}, sort_keys=True),
            encoding="utf-8",
        )
        fabric.create_agent("orchard", "aria")
        graph_path = root / "workspaces" / "orchard" / "agents" / "aria" / "private" / "nodes.jsonl"
        return graph_path.read_bytes() if graph_path.exists() else b""
    finally:
        fabric.close()


def _configuration(root: Path, descriptor: Path, profile) -> PublicRuntimeConfiguration:
    return PublicRuntimeConfiguration(
        effective_profile=profile,
        admission_descriptor_path=descriptor,
    )
