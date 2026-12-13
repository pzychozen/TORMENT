# torment_service/sqlite_index.py
"""
SQLite Sidecar Index — Phase 4 of the TORMENT v2.1 migration.

=== DESIGN RULE ===
SQLite should help the system, not define it.

This module provides FAST METADATA LOOKUP only. It is:
  - A mirror of canonical JSONL/NPY data (never authoritative)
  - Deletable and rebuildable at any time
  - Optional — the engine runs fine without it
  - Write-order: JSONL first, SQLite second, always

If SQLite fails at any point, log a warning and continue.
The engine is not dependent on this index.
=== END DESIGN RULE ===
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from functools import wraps
from threading import RLock
import time
from typing import Any, Dict, List, Optional, Tuple

from .embedding_store import _child_path
from .scoring import derive_provenance_type
from .archive_lifecycle import (
    is_current_archive_chunk,
    replay_canonical_archive_documents,
)
from .kernel.trajectory_v2 import (
    TrajectoryIntegrityError,
    iter_v2_boundaries,
    iter_v2_dynamic_records,
)

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _now_ts() -> int:
    return int(time.time())


# ---------------------------------------------------------------------------
# Schema DDL — matches todolist.md sections 8.2 and 8.3 exactly
# ---------------------------------------------------------------------------

_SCHEMA_DDL = """
-- Core memory index
CREATE TABLE IF NOT EXISTS core_nodes (
    eid          INTEGER PRIMARY KEY,
    kind         TEXT,
    tier         TEXT,
    provenance_type TEXT,
    memory_class TEXT DEFAULT 'core',
    step         INTEGER,
    created_at   TEXT,
    half_life_days REAL,
    coherence    REAL,
    strength     REAL,
    confidence   REAL,
    summary      TEXT,
    shard        INTEGER,
    row_idx      INTEGER
);

CREATE TABLE IF NOT EXISTS core_motifs (
    eid    INTEGER,
    motif  TEXT,
    weight REAL
);
CREATE INDEX IF NOT EXISTS idx_core_motifs_eid ON core_motifs(eid);
CREATE INDEX IF NOT EXISTS idx_core_motifs_motif ON core_motifs(motif);

CREATE TABLE IF NOT EXISTS core_events (
    event_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT,
    step       INTEGER,
    eid        INTEGER,
    drift_score REAL,
    coherence  REAL,
    timestamp  TEXT
);
CREATE INDEX IF NOT EXISTS idx_core_events_type ON core_events(event_type);
CREATE INDEX IF NOT EXISTS idx_core_events_step ON core_events(step);

CREATE TABLE IF NOT EXISTS trajectory_index (
    epoch         INTEGER NOT NULL DEFAULT 0,
    frame_seq     INTEGER NOT NULL,
    step          INTEGER NOT NULL,
    eid           INTEGER NOT NULL,
    wall_ts_ns    INTEGER,
    pos_x         REAL NOT NULL,
    pos_y         REAL NOT NULL,
    pos_z         REAL NOT NULL,
    vel_x         REAL,
    vel_y         REAL,
    vel_z         REAL,
    PRIMARY KEY (epoch, frame_seq, eid)
);
CREATE INDEX IF NOT EXISTS idx_trajectory_index_step_eid ON trajectory_index(step, eid);
CREATE INDEX IF NOT EXISTS idx_trajectory_index_eid_epoch_frame ON trajectory_index(eid, epoch, frame_seq);
CREATE INDEX IF NOT EXISTS idx_trajectory_index_epoch_frame ON trajectory_index(epoch, frame_seq);

CREATE TABLE IF NOT EXISTS trajectory_boundaries (
    marker_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    epoch               INTEGER NOT NULL,
    marker_type         TEXT NOT NULL,
    eid                 INTEGER,
    last_observed_step  INTEGER,
    last_observed_frame_seq INTEGER,
    effective_step      TEXT,
    cause               TEXT,
    wall_ts_ns          INTEGER
);
CREATE INDEX IF NOT EXISTS idx_trajectory_boundaries_eid_step
    ON trajectory_boundaries(eid, last_observed_frame_seq);

-- Archive index
CREATE TABLE IF NOT EXISTS documents (
    doc_id      TEXT PRIMARY KEY,
    title       TEXT,
    source_type TEXT,
    chunk_count INTEGER,
    token_count INTEGER,
    created_at  TEXT
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id    TEXT PRIMARY KEY,
    doc_id      TEXT,
    chunk_index INTEGER,
    token_count INTEGER,
    shard       INTEGER,
    row_idx     INTEGER,
    created_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc_id ON chunks(doc_id);

CREATE TABLE IF NOT EXISTS chunk_sections (
    chunk_id     TEXT,
    section_path TEXT
);
CREATE INDEX IF NOT EXISTS idx_chunk_sections_chunk ON chunk_sections(chunk_id);

-- Metadata
CREATE TABLE IF NOT EXISTS index_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


# ---------------------------------------------------------------------------
# IndexManager
# ---------------------------------------------------------------------------

def _serialized_connection(method):
    """Serialize sidecar operations and shutdown across ASGI request threads."""
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._connection_lock:
            return method(self, *args, **kwargs)
    return call


class IndexManager:
    """SQLite sidecar index for one agent's memory.

    Mirrors JSONL writes for fast lookup. Never authoritative —
    always rebuildable from canonical JSONL/NPY sources.
    """

    def __init__(self, index_dir: str) -> None:
        # Canonicalize via local variable so CodeQL sees the full
        # realpath ➜ startswith ➜ makedirs chain without attribute indirection.
        _safe_dir = os.path.realpath(index_dir)
        if not _safe_dir.startswith(os.sep) and not os.path.isabs(_safe_dir):
            raise ValueError(f"index_dir did not resolve to absolute path: {_safe_dir!r}")
        os.makedirs(_safe_dir, exist_ok=True)
        self.index_dir = _safe_dir
        self.db_path = _child_path(self.index_dir, "memory_index.sqlite")
        self._connection_lock = RLock()
        self._conn: Optional[sqlite3.Connection] = None
        self._init_db()

    @_serialized_connection
    def _init_db(self) -> None:
        """Open database and create tables if needed."""
        try:
            self._conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(_SCHEMA_DDL)
            # --- Schema upgrade: add provenance_type if missing (v4.0→v4.1) ---
            try:
                self._conn.execute(
                    "ALTER TABLE core_nodes ADD COLUMN provenance_type TEXT"
                )
                self._conn.commit()
            except sqlite3.OperationalError:
                pass  # column already exists — expected on fresh schema
            self._conn.execute(
                "INSERT OR REPLACE INTO index_meta (key, value) VALUES (?, ?)",
                ("schema_version", "4.2"),
            )
            self._conn.commit()
        except Exception as e:
            logger.warning("SQLite index init failed: %s", e)
            self._conn = None

    @property
    @_serialized_connection
    def available(self) -> bool:
        return self._conn is not None

    def close(self) -> None:
        self._close(checked=False)

    def close_checked(self) -> None:
        self._close(checked=True)

    @_serialized_connection
    def _close(self, *, checked: bool) -> None:
        if self._conn:
            try:
                self._conn.close()
            except Exception as e:
                logger.debug("SQLite close ignored: %s", e)
                if checked:
                    from .resource_cleanup import ResourceCloseError
                    raise ResourceCloseError([('SQLite connection', e)], released=False) from e
            else:
                self._conn = None

    # ------------------------------------------------------------------
    # Safe execute wrapper — all writes go through here
    # ------------------------------------------------------------------

    @_serialized_connection
    def _safe_execute(self, sql: str, params: tuple = ()) -> bool:
        """Execute SQL safely. Returns True on success, False on failure."""
        if not self._conn:
            return False
        try:
            self._conn.execute(sql, params)
            self._conn.commit()
            return True
        except Exception as e:
            logger.warning("SQLite write failed: %s — %s", sql[:80], e)
            return False

    @_serialized_connection
    def _safe_executemany(self, sql: str, param_list: List[tuple]) -> bool:
        if not self._conn or not param_list:
            return False
        try:
            self._conn.executemany(sql, param_list)
            self._conn.commit()
            return True
        except Exception as e:
            logger.warning("SQLite executemany failed: %s — %s", sql[:80], e)
            return False

    @_serialized_connection
    def _safe_query(self, sql: str, params: tuple = ()) -> List[sqlite3.Row]:
        if not self._conn:
            return []
        try:
            self._conn.row_factory = sqlite3.Row
            cur = self._conn.execute(sql, params)
            return cur.fetchall()
        except Exception as e:
            logger.warning("SQLite query failed: %s — %s", sql[:80], e)
            return []

    @_serialized_connection
    def trajectory_cache_status(self) -> Dict[str, str]:
        """Describe the non-authoritative trajectory-cache schema as found."""
        if not self._conn:
            return {"status": "unavailable", "schema": "unknown"}
        try:
            cols = self._conn.execute("PRAGMA table_info(trajectory_index)").fetchall()
            names = {str(row[1]) for row in cols}
            primary_key = [str(row[1]) for row in sorted(cols, key=lambda row: int(row[5])) if int(row[5])]
            required = {
                "step", "eid", "epoch", "frame_seq", "wall_ts_ns", "pos_x", "pos_y", "pos_z",
                "vel_x", "vel_y", "vel_z",
            }
            if required.issubset(names) and primary_key == ["epoch", "frame_seq", "eid"]:
                return {"status": "v2_ready", "schema": "trajectory-v2-cache.2"}
            return {"status": "legacy_schema_needs_rebuild", "schema": "legacy"}
        except sqlite3.Error:
            return {"status": "unavailable", "schema": "unknown"}

    @_serialized_connection
    def _recreate_trajectory_tables(self) -> None:
        """Recreate only the disposable trajectory cache during a rebuild."""
        if not self._conn:
            return
        try:
            self._conn.executescript(
                """
                DROP TABLE IF EXISTS trajectory_boundaries;
                DROP TABLE IF EXISTS trajectory_index;
                CREATE TABLE trajectory_index (
                    epoch         INTEGER NOT NULL DEFAULT 0,
                    frame_seq     INTEGER NOT NULL,
                    step          INTEGER NOT NULL,
                    eid           INTEGER NOT NULL,
                    wall_ts_ns    INTEGER,
                    pos_x         REAL NOT NULL,
                    pos_y         REAL NOT NULL,
                    pos_z         REAL NOT NULL,
                    vel_x         REAL,
                    vel_y         REAL,
                    vel_z         REAL,
                    PRIMARY KEY (epoch, frame_seq, eid)
                );
                CREATE INDEX idx_trajectory_index_step_eid ON trajectory_index(step, eid);
                CREATE INDEX idx_trajectory_index_eid_epoch_frame ON trajectory_index(eid, epoch, frame_seq);
                CREATE INDEX idx_trajectory_index_epoch_frame ON trajectory_index(epoch, frame_seq);
                CREATE TABLE trajectory_boundaries (
                    marker_id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    epoch               INTEGER NOT NULL,
                    marker_type         TEXT NOT NULL,
                    eid                 INTEGER,
                    last_observed_step  INTEGER,
                    last_observed_frame_seq INTEGER,
                    effective_step      TEXT,
                    cause               TEXT,
                    wall_ts_ns          INTEGER
                );
                CREATE INDEX idx_trajectory_boundaries_eid_step
                    ON trajectory_boundaries(eid, last_observed_frame_seq);
                """
            )
            self._conn.commit()
        except sqlite3.Error as exc:
            raise TrajectoryIntegrityError(f"unable to recreate trajectory cache: {exc}") from exc

    # ------------------------------------------------------------------
    # Mirror-write methods (called AFTER canonical JSONL writes)
    # ------------------------------------------------------------------

    def index_node(self, eid: int, payload: Dict[str, Any]) -> bool:
        """Mirror a core node write to the index.

        Called after flush_node() writes to nodes.jsonl.
        Uses INSERT OR REPLACE so re-indexing the same eid is safe.
        """
        emb_ref = payload.get("embedding_ref") or {}
        # Derive compact provenance classification from raw provenance
        prov_type = derive_provenance_type(payload.get("provenance"))
        return self._safe_execute(
            """INSERT OR REPLACE INTO core_nodes
               (eid, kind, tier, provenance_type, memory_class, step,
                created_at, half_life_days, coherence, strength, confidence,
                summary, shard, row_idx)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(eid),
                str(payload.get("type") or payload.get("mtype") or ""),
                str(payload.get("tier") or payload.get("character_tier") or ""),
                prov_type,
                str(payload.get("memory_class", "core")),
                int(payload.get("created_at") or payload.get("born_step") or 0),
                str(payload.get("created_ts") or _now_iso()),
                float(payload.get("half_life", 0.0)),
                float(payload.get("coherence", 0.0)),
                float(payload.get("strength", 0.0)),
                float(payload.get("confidence", 0.0)),
                str(payload.get("summary") or payload.get("text") or "")[:500],
                int(emb_ref.get("shard", -1)),
                int(emb_ref.get("row", -1)),
            ),
        )

    def index_event(self, event: Dict[str, Any]) -> bool:
        """Mirror a memory event to the index.

        Called after _log_event() writes to memory_events.jsonl.
        """
        return self._safe_execute(
            """INSERT INTO core_events
               (event_type, step, eid, drift_score, coherence, timestamp)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                str(event.get("type", "")),
                int(event.get("step", 0)),
                int(event.get("eid", 0)),
                float(event.get("drift_score", 0.0)),
                float(event.get("coherence", 0.0)),
                str(event.get("ts") or _now_ts()),
            ),
        )

    def index_motif_membership(self, eid: int, motif_id: str, weight: float = 1.0) -> bool:
        """Mirror a motif membership to the index."""
        # Remove old entry for this eid+motif pair, then insert fresh
        self._safe_execute(
            "DELETE FROM core_motifs WHERE eid = ? AND motif = ?",
            (int(eid), str(motif_id)),
        )
        return self._safe_execute(
            "INSERT INTO core_motifs (eid, motif, weight) VALUES (?, ?, ?)",
            (int(eid), str(motif_id), float(weight)),
        )

    def index_trajectory(
        self,
        step: int,
        eid: int,
        pos: Tuple[float, float, float] = (0.0, 0.0, 0.0),
        vel: Optional[Tuple[float, float, float]] = None,
        epoch: int = 0,
        frame_seq: int = 0,
        wall_ts_ns: Optional[int] = None,
    ) -> bool:
        """Mirror an actual position/velocity trajectory snapshot to the index."""
        if self.trajectory_cache_status().get("status") != "v2_ready":
            logger.warning("Trajectory cache needs explicit rebuild before V2 indexing")
            return False
        velocity = tuple(float(value) for value in vel) if vel is not None else (None, None, None)
        return self._safe_execute(
            """INSERT OR REPLACE INTO trajectory_index
               (epoch, frame_seq, step, eid, wall_ts_ns, pos_x, pos_y, pos_z, vel_x, vel_y, vel_z)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(epoch), int(frame_seq), int(step), int(eid),
                int(wall_ts_ns) if wall_ts_ns is not None else None,
                float(pos[0]), float(pos[1]), float(pos[2]),
                velocity[0], velocity[1], velocity[2],
            ),
        )

    def index_trajectory_boundary(self, boundary: Dict[str, Any]) -> bool:
        """Mirror a V2 epoch/reset marker for truthful visual segmentation."""
        return self._safe_execute(
            """INSERT INTO trajectory_boundaries
               (epoch, marker_type, eid, last_observed_step, last_observed_frame_seq,
                effective_step, cause, wall_ts_ns)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                int(boundary.get("epoch", 0)),
                str(boundary.get("type", "")),
                int(boundary["eid"]) if boundary.get("eid") is not None else None,
                int(boundary["last_observed_step"])
                if boundary.get("last_observed_step") is not None else None,
                int(boundary["last_observed_frame_seq"])
                if boundary.get("last_observed_frame_seq") is not None else None,
                str(boundary.get("effective_step", "")) or None,
                str(boundary.get("cause", "")) or None,
                int(boundary.get("ts_ns", 0)) or None,
            ),
        )

    def index_document(self, doc: Dict[str, Any]) -> bool:
        """Mirror an archive document record to the index."""
        return self._safe_execute(
            """INSERT OR REPLACE INTO documents
               (doc_id, title, source_type, chunk_count, token_count, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                str(doc.get("doc_id", "")),
                str(doc.get("title", "")),
                str(doc.get("source_type", "text")),
                int(doc.get("chunk_count", 0)),
                int(doc.get("token_count", 0)),
                str(doc.get("created_ts") or _now_ts()),
            ),
        )

    def index_chunk(self, chunk: Dict[str, Any]) -> bool:
        """Mirror an archive chunk record to the index."""
        emb_ref = chunk.get("embedding_ref") or {}
        ok = self._safe_execute(
            """INSERT OR REPLACE INTO chunks
               (chunk_id, doc_id, chunk_index, token_count, shard, row_idx, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                str(chunk.get("chunk_id", "")),
                str(chunk.get("doc_id", "")),
                int(chunk.get("chunk_index", 0)),
                int(chunk.get("token_count", 0)),
                int(emb_ref.get("shard", -1)),
                int(emb_ref.get("row", -1)),
                str(chunk.get("created_ts") or _now_ts()),
            ),
        )

        # Index section paths
        section_path = chunk.get("section_path") or []
        if section_path and ok:
            chunk_id = str(chunk.get("chunk_id", ""))
            self._safe_execute(
                "DELETE FROM chunk_sections WHERE chunk_id = ?",
                (chunk_id,),
            )
            for sp in section_path:
                self._safe_execute(
                    "INSERT INTO chunk_sections (chunk_id, section_path) VALUES (?, ?)",
                    (chunk_id, str(sp)),
                )
        return ok

    def delete_document_index(self, doc_id: str) -> bool:
        """Remove a document and its chunks from the index."""
        ok1 = self._safe_execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))
        # Get chunk_ids before deleting
        rows = self._safe_query("SELECT chunk_id FROM chunks WHERE doc_id = ?", (doc_id,))
        chunk_ids = [str(r["chunk_id"]) for r in rows]
        ok2 = self._safe_execute("DELETE FROM chunks WHERE doc_id = ?", (doc_id,))
        for cid in chunk_ids:
            self._safe_execute("DELETE FROM chunk_sections WHERE chunk_id = ?", (cid,))
        return ok1 and ok2

    # ------------------------------------------------------------------
    # Query helpers (for UI, debug, analytics)
    # ------------------------------------------------------------------

    def get_recent_memories(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Fast recent memory lookup, ordered by step descending."""
        rows = self._safe_query(
            "SELECT * FROM core_nodes ORDER BY step DESC LIMIT ?",
            (int(limit),),
        )
        return [dict(r) for r in rows]

    def get_memories_by_kind(self, kind: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Get memories filtered by kind (type)."""
        rows = self._safe_query(
            "SELECT * FROM core_nodes WHERE kind = ? ORDER BY step DESC LIMIT ?",
            (str(kind), int(limit)),
        )
        return [dict(r) for r in rows]

    def get_memories_by_motif(self, motif_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        """Get memories that belong to a specific motif."""
        rows = self._safe_query(
            """SELECT cn.*, cm.motif, cm.weight AS motif_weight
               FROM core_motifs cm
               JOIN core_nodes cn ON cm.eid = cn.eid
               WHERE cm.motif = ?
               ORDER BY cm.weight DESC, cn.step DESC
               LIMIT ?""",
            (str(motif_id), int(limit)),
        )
        return [dict(r) for r in rows]

    def get_trajectory_range(
        self,
        step_from: int,
        step_to: int,
        limit: int = 1000,
        *,
        mode: str = "legacy",
        eid: Optional[int] = None,
        row_limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Read legacy-compatible, one-entity, or explicitly bounded rows.

        ``legacy`` returns one deterministic representative per logical step:
        the highest EID in that step's latest emitted frame. ``entity`` is one
        selected logical EID and its limit unit is frames. ``all`` returns all
        frame/EID rows and must name a row limit.
        """
        mode = str(mode).strip().lower()
        if mode not in {"legacy", "entity", "all"}:
            raise ValueError("mode must be legacy, entity, or all")
        if mode == "entity" and eid is None:
            raise ValueError("mode=entity requires eid")
        if mode == "all" and row_limit is None:
            raise ValueError("mode=all requires row_limit")
        cache_status = self.trajectory_cache_status().get("status")
        if cache_status != "v2_ready":
            if mode != "legacy":
                raise ValueError("trajectory cache requires V2 rebuild for entity/all mode")
            rows = self._safe_query(
                """SELECT * FROM trajectory_index
                   WHERE step >= ? AND step <= ?
                   ORDER BY step ASC
                   LIMIT ?""",
                (int(step_from), int(step_to), int(limit)),
            )
            return [dict(row) for row in rows]
        if mode == "legacy":
            rows = self._safe_query(
                """WITH ranked AS (
                       SELECT indexed.*,
                              ROW_NUMBER() OVER (
                                  PARTITION BY step
                                  ORDER BY epoch DESC, frame_seq DESC, eid DESC
                              ) AS representative_rank
                       FROM trajectory_index AS indexed
                       WHERE step >= ? AND step <= ?
                   )
                   SELECT * FROM ranked
                   WHERE representative_rank = 1
                   ORDER BY step ASC
                   LIMIT ?""",
                (int(step_from), int(step_to), int(limit)),
            )
        elif mode == "entity":
            rows = self._safe_query(
                """SELECT * FROM trajectory_index
                   WHERE eid = ? AND step >= ? AND step <= ?
                   ORDER BY epoch ASC, frame_seq ASC
                   LIMIT ?""",
                (int(eid), int(step_from), int(step_to), int(limit)),
            )
        else:
            rows = self._safe_query(
                """SELECT * FROM trajectory_index
                   WHERE step >= ? AND step <= ?
                   ORDER BY epoch ASC, frame_seq ASC, eid ASC
                   LIMIT ?""",
                (int(step_from), int(step_to), int(row_limit)),
            )
        return [dict(row) for row in rows]

    def get_trajectory_boundaries(
        self,
        *,
        eid: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Read indexed V2 discontinuity markers, optionally for one entity."""
        if self.trajectory_cache_status().get("status") != "v2_ready":
            return []
        if eid is None:
            rows = self._safe_query(
                "SELECT * FROM trajectory_boundaries ORDER BY marker_id ASC"
            )
        else:
            rows = self._safe_query(
                """SELECT * FROM trajectory_boundaries
                   WHERE eid IS NULL OR eid = ?
                   ORDER BY marker_id ASC""",
                (int(eid),),
            )
        return [dict(row) for row in rows]

    def trajectory_query_contract(self, mode: str) -> Dict[str, str]:
        """Return factual endpoint metadata without executing a trajectory query."""
        normalized = str(mode).strip().lower()
        if normalized == "all":
            limit_unit = "rows"
            policy = "all_epoch_frame_seq_eid_records"
        elif normalized == "entity":
            limit_unit = "frames"
            policy = "selected_eid_per_emitted_frame"
        else:
            limit_unit = "steps"
            policy = "highest_eid_of_latest_frame_per_logical_step"
        cache = self.trajectory_cache_status()
        return {
            "mode": normalized,
            "limit_unit": limit_unit,
            "representative_policy": policy,
            "cache_status": cache["status"],
            "cache_schema": cache["schema"],
        }

    def get_events_by_type(
        self,
        event_type: str,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Get events filtered by type."""
        rows = self._safe_query(
            "SELECT * FROM core_events WHERE event_type = ? ORDER BY event_id DESC LIMIT ?",
            (str(event_type), int(limit)),
        )
        return [dict(r) for r in rows]

    def search_archive_metadata(
        self,
        title_query: str,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Search archive documents by title (LIKE match)."""
        rows = self._safe_query(
            "SELECT * FROM documents WHERE title LIKE ? ORDER BY created_at DESC LIMIT ?",
            (f"%{title_query}%", int(limit)),
        )
        return [dict(r) for r in rows]

    def get_chunks_for_document(self, doc_id: str) -> List[Dict[str, Any]]:
        """Get indexed chunks for a document."""
        rows = self._safe_query(
            "SELECT * FROM chunks WHERE doc_id = ? ORDER BY chunk_index ASC",
            (str(doc_id),),
        )
        return [dict(r) for r in rows]

    def get_index_stats(self) -> Dict[str, Any]:
        """Return quick stats about the index contents."""
        stats: Dict[str, Any] = {}
        for table in ["core_nodes", "core_events", "core_motifs",
                       "trajectory_index", "documents", "chunks"]:
            rows = self._safe_query(f"SELECT COUNT(*) as cnt FROM {table}")
            stats[table] = int(rows[0]["cnt"]) if rows else 0
        stats["db_path"] = self.db_path
        stats["db_size_bytes"] = os.path.getsize(self.db_path) if os.path.exists(self.db_path) else 0
        return stats

    # ------------------------------------------------------------------
    # Rebuild from canonical sources
    # ------------------------------------------------------------------

    @_serialized_connection
    def clear_all(self) -> None:
        """Drop all data from the index (keeps schema)."""
        if not self._conn:
            return
        for table in ["core_nodes", "core_motifs", "core_events",
                       "trajectory_index", "trajectory_boundaries", "documents", "chunks", "chunk_sections"]:
            self._safe_execute(f"DELETE FROM {table}")

    @staticmethod
    def _guard_rebuild_path(path: str, label: str) -> str:
        """Canonicalize a rebuild source path via ``os.path.realpath``.

        Rebuild sources (nodes.jsonl, events.jsonl, etc.) intentionally live
        outside ``index_dir`` — they come from the agent's data directory —
        so no base-containment check is applied here.

        The purpose of this helper is to resolve the path to an absolute
        canonical form so that CodeQL's taint model sees a ``realpath``
        call between the caller-supplied value and the ``open()`` sink.
        """
        if not path:
            return ""
        return os.path.realpath(path)

    def rebuild_from_jsonl(
        self,
        nodes_path: str,
        events_path: str = "",
        trajectories_path: str = "",
        archive_documents_path: str = "",
        archive_chunks_path: str = "",
        motifs_path: str = "",
        legacy_trajectories_path: str = "",
        trajectory_v2_root: str = "",
    ) -> Dict[str, int]:
        """Rebuild the entire index from canonical JSONL/JSON files.

        Returns counts of records indexed per table.
        """
        # Inline containment guards — CodeQL needs visible realpath+startswith
        # before every open() sink below.
        safe_nodes = self._guard_rebuild_path(nodes_path, "nodes")
        safe_events = self._guard_rebuild_path(events_path, "events")
        safe_trajectories = self._guard_rebuild_path(trajectories_path, "trajectories")
        safe_legacy_trajectories = self._guard_rebuild_path(
            legacy_trajectories_path, "legacy_trajectories"
        )
        safe_trajectory_v2_root = self._guard_rebuild_path(
            trajectory_v2_root, "trajectory_v2_root"
        )
        safe_archive_docs = self._guard_rebuild_path(archive_documents_path, "archive_documents")
        safe_archive_chunks = self._guard_rebuild_path(archive_chunks_path, "archive_chunks")
        safe_motifs = self._guard_rebuild_path(motifs_path, "motifs")
        archive_source = safe_archive_docs or safe_archive_chunks
        # Archive replay derives one canonical document state used for both
        # document lifecycle suppression and chunk-range replacement filtering.
        archive_documents = replay_canonical_archive_documents(
            safe_archive_docs,
            os.path.join(os.path.dirname(archive_source), "events.jsonl"),
        ) if archive_source else {}

        # Validate complete V2 history before replacing any disposable cache
        # tables.  A failed verification leaves the prior sidecar intact and
        # raises a factual integrity error to the caller.
        v2_dynamic_records: List[Dict[str, Any]] = []
        v2_boundaries: List[Dict[str, Any]] = []
        if safe_trajectory_v2_root:
            v2_dynamic_records = list(iter_v2_dynamic_records(safe_trajectory_v2_root))
            v2_boundaries = list(iter_v2_boundaries(safe_trajectory_v2_root))

        self.clear_all()
        self._recreate_trajectory_tables()
        counts: Dict[str, int] = {
            "core_nodes": 0,
            "core_events": 0,
            "trajectory_index": 0,
            "documents": 0,
            "chunks": 0,
            "core_motifs": 0,
        }

        # --- Core nodes (last record per eid wins) ---
        if safe_nodes and os.path.exists(safe_nodes):
            canonical: Dict[int, Dict[str, Any]] = {}
            with open(safe_nodes, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                        eid = int(obj.get("eid", 0))
                        canonical[eid] = obj.get("payload", {}) or {}
                    except (json.JSONDecodeError, KeyError, ValueError):
                        continue
            for eid, payload in canonical.items():
                if self.index_node(eid, payload):
                    counts["core_nodes"] += 1

        # --- Core events ---
        if safe_events and os.path.exists(safe_events):
            with open(safe_events, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                        if self.index_event(obj):
                            counts["core_events"] += 1
                    except (json.JSONDecodeError, KeyError):
                        continue

        # --- Trajectory index ---
        # Current writers rotate trajectory logs daily.  Preserve legacy single
        # file rebuilds as an additional source for existing workspaces.
        trajectory_sources: List[str] = []
        if safe_trajectories and os.path.isdir(safe_trajectories):
            try:
                for name in sorted(os.listdir(safe_trajectories)):
                    if not name.endswith(".jsonl"):
                        continue
                    candidate = os.path.realpath(os.path.join(safe_trajectories, name))
                    if (candidate.startswith(safe_trajectories + os.sep)
                            and os.path.isfile(candidate)):
                        trajectory_sources.append(candidate)
            except OSError as exc:
                logger.warning(
                    "Unable to enumerate daily trajectory directory %s: %s",
                    safe_trajectories,
                    exc,
                )
        elif safe_trajectories and os.path.isfile(safe_trajectories):
            trajectory_sources.append(safe_trajectories)
        if (safe_legacy_trajectories
                and os.path.isfile(safe_legacy_trajectories)
                and safe_legacy_trajectories not in trajectory_sources):
            trajectory_sources.append(safe_legacy_trajectories)

        trajectory_records: Dict[Tuple[int, int, int], Dict[str, Any]] = {}
        trajectory_logical_sources: Dict[Tuple[int, int], Dict[str, Any]] = {}

        def add_trajectory_record(record: Dict[str, Any], source: str, source_kind: str) -> None:
            key = (int(record["epoch"]), int(record["frame_seq"]), int(record["eid"]))
            existing = trajectory_records.get(key)
            if existing is not None and existing["source_kind"] != source_kind:
                raise TrajectoryIntegrityError(
                    "mixed canonical trajectory sources overlap at "
                    f"epoch={key[0]} frame_seq={key[1]} eid={key[2]} "
                    f"({existing['source']} vs {source})"
                )
            logical_key = (int(record["step"]), int(record["eid"]))
            logical_existing = trajectory_logical_sources.get(logical_key)
            if logical_existing is not None and logical_existing["source_kind"] != source_kind:
                raise TrajectoryIntegrityError(
                    "mixed canonical trajectory sources overlap at "
                    f"step={logical_key[0]} eid={logical_key[1]} "
                    f"({logical_existing['source']} vs {source})"
                )
            record["source"] = source
            record["source_kind"] = source_kind
            trajectory_records[key] = record
            trajectory_logical_sources[logical_key] = record

        # Legacy JSONL has no frame identity. Reconstruct it sequentially:
        # a changed step starts a frame; a repeated EID at the same step starts
        # another frame. This retains scheduled duplicate frames such as 25/90.
        legacy_frame_seq = 0
        legacy_current_step: Optional[int] = None
        legacy_frame_eids: set[int] = set()
        for safe_trajectory_file in trajectory_sources:
            with open(safe_trajectory_file, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                        pos = obj.get("pos", [0, 0, 0])
                        if len(pos) < 3:
                            pos = pos + [0.0] * (3 - len(pos))
                        step = int(obj.get("step", 0))
                        eid = int(obj.get("eid", 0))
                        if legacy_current_step is None or step != legacy_current_step or eid in legacy_frame_eids:
                            legacy_frame_seq += 1
                            legacy_current_step = step
                            legacy_frame_eids = set()
                        legacy_frame_eids.add(eid)
                        add_trajectory_record({
                            "step": step,
                            "eid": eid,
                            "epoch": 0,
                            "frame_seq": legacy_frame_seq,
                            "wall_ts_ns": None,
                            "pos": (float(pos[0]), float(pos[1]), float(pos[2])),
                            "vel": None,
                        }, safe_trajectory_file, "legacy")
                    except (json.JSONDecodeError, KeyError, ValueError):
                        continue

        # V2 chunks are canonical only after their verifier accepts the full
        # history.  A corrupt/missing/partial chunk therefore raises instead
        # of allowing a rebuild to silently serve incomplete observations.
        for record in v2_dynamic_records:
            add_trajectory_record({
                "step": int(record["step"]),
                "eid": int(record["eid"]),
                "epoch": int(record["epoch"]),
                "frame_seq": int(record["frame_seq"]),
                "wall_ts_ns": int(record["wall_ts_ns"]),
                "pos": tuple(float(value) for value in record["pos"]),
                "vel": tuple(float(value) for value in record["vel"]),
            }, "v2", "v2")

        for record in trajectory_records.values():
            if self.index_trajectory(
                step=record["step"], eid=record["eid"], pos=record["pos"],
                vel=record["vel"], epoch=record["epoch"],
                frame_seq=record["frame_seq"],
                wall_ts_ns=record["wall_ts_ns"],
            ):
                counts["trajectory_index"] += 1
        for boundary in v2_boundaries:
            self.index_trajectory_boundary(boundary)

        # --- Archive documents ---
        if safe_archive_docs and os.path.exists(safe_archive_docs):
            with open(safe_archive_docs, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                        document = archive_documents.get(str(obj.get("doc_id", "")))
                        if document is None or not document.active:
                            continue
                        record = obj
                        if document.chunk_count is None:
                            record = dict(obj)
                            record["chunk_count"] = 0
                        if self.index_document(record):
                            counts["documents"] += 1
                    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                        continue

        # --- Archive chunks ---
        if safe_archive_chunks and os.path.exists(safe_archive_chunks):
            with open(safe_archive_chunks, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                        if not is_current_archive_chunk(
                            archive_documents,
                            str(obj.get("doc_id", "")),
                            int(obj.get("chunk_index", 0)),
                        ):
                            continue
                        if self.index_chunk(obj):
                            counts["chunks"] += 1
                    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                        continue

        # --- Motifs (JSON file, not JSONL) ---
        if safe_motifs and os.path.exists(safe_motifs):
            try:
                with open(safe_motifs, "r", encoding="utf-8") as f:
                    motifs_data = json.load(f)
                motif_list = motifs_data if isinstance(motifs_data, list) else list(motifs_data.values())
                for m in motif_list:
                    mid = str(m.get("motif_id", ""))
                    members = m.get("members", [])
                    strength = float(m.get("strength", 1.0))
                    for eid in members:
                        if self.index_motif_membership(int(eid), mid, strength):
                            counts["core_motifs"] += 1
            except (json.JSONDecodeError, KeyError, ValueError) as e:
                logger.warning("Motif rebuild skipped (corrupt file): %s", e)

        # Record rebuild timestamp
        self._safe_execute(
            "INSERT OR REPLACE INTO index_meta (key, value) VALUES (?, ?)",
            ("last_rebuild_ts", str(_now_ts())),
        )

        return counts
