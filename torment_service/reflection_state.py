"""Small adaptive-only outbox for exact chat-write retries.

The native runtime remains the memory and admission authority. This file is not
retrieval evidence: it keeps only a step counter and, while admission is
unsettled, one completed exchange's exact ingest arguments. Successful or
definitely refused writes remove that exchange from the outbox. Authored-only
homes are refused before any filesystem access.
"""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import stat
import uuid

from .reflection_adapter import external_home, read_json


SCHEMA = "nornweave.chat-outbox/1"
MAX_STEP = (1 << 63) - 1
_EXECUTIONS = frozenset({"completed", "replayed", "recovered_prepared"})
_EFFECTS = frozenset({"new_memory", "reinforcement", "no_change"})


class ChatStateError(RuntimeError):
    """No content-bearing details should cross the operator error boundary."""


class ChatAlreadyOpen(ChatStateError):
    pass


class PendingChatTurn(ChatStateError):
    pass


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _step(value):
    return type(value) is int and 0 <= value <= MAX_STEP


def _reject_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        raise ChatStateError("Chat state cannot use links or reparse points")


def _lock(handle):
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(handle):
    handle.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class ChatState:
    """One locked chat session, bound to the verified adaptive home.

    ``prepare(text, baseline)`` is called only after a completed model reply.
    A pending turn must be retried using its unchanged ``turn_id``, ``step`` and
    ``text`` before another turn can be prepared. No method submits a write or
    reads this outbox as answer evidence.
    """

    def __init__(self, config):
        # This guard deliberately precedes Path.resolve/is_dir/open/mkdir.
        if not isinstance(config, dict) or config.get("experience_mode") != "adaptive":
            raise ChatStateError("Chat outbox requires an adaptive home")
        identity = {"home_instance_id": config.get("home_instance_id"),
                    "workspace_id": config.get("workspace"),
                    "agent_id": config.get("agent")}
        if not all(_nonempty(value) for value in identity.values()) or not config.get("home"):
            raise ChatStateError("Chat outbox requires a verified home identity")
        if config.get("workshop"):
            raise ChatStateError("Chat outbox supports solo homes only")
        self.home = external_home(config["home"])
        self.binding = dict(identity, home=os.path.normcase(str(self.home)))
        self.character_name = config.get("character_name")
        self.config = dict(config)
        self.directory = self.home / "chat"
        self.path = self.directory / "state.json"
        self._staging = self.directory / "state.json.pending"
        self._handle = None
        self._state = None

    def __enter__(self):
        if self._handle is not None:
            raise ChatAlreadyOpen("Chat state is already open")
        if not self.home.is_dir():
            raise ChatStateError("Chat requires an existing admitted home")
        _reject_link(self.directory)
        self.directory.mkdir(exist_ok=True)
        lock_path = self.directory / "session.lock"
        _reject_link(lock_path)
        handle = lock_path.open("a+b", buffering=0)
        try:
            if os.fstat(handle.fileno()).st_size == 0:
                handle.write(b"\0")
                os.fsync(handle.fileno())
            try:
                _lock(handle)
            except OSError:
                raise ChatAlreadyOpen("Another chat session is using this home") from None
            self._handle = handle
            for path in (self.path, self._staging):
                _reject_link(path)
            state = (read_json(self.path) if self.path.exists() else
                     dict(schema=SCHEMA, binding=dict(self.binding), last_step=0, pending=None))
            self._validate(state)
            # A staging file never authorizes ingestion. Only the atomically
            # published state.json does. A crash before replace is unsaved.
            if self._staging.exists():
                self._staging.unlink()
            self._state = state
            return self
        except BaseException:
            if self._handle is not None:
                try:
                    _unlock(handle)
                finally:
                    self._handle = None
            handle.close()
            raise

    def __exit__(self, *_exc):
        handle, self._handle = self._handle, None
        self._state = None
        if handle is not None:
            try:
                _unlock(handle)
            finally:
                handle.close()

    def _active(self):
        if self._handle is None or self._state is None:
            raise ChatStateError("Chat state is not open")

    def _validate(self, state):
        if (not isinstance(state, dict) or set(state) != {"schema", "binding", "last_step", "pending"}
                or state["schema"] != SCHEMA or state["binding"] != self.binding
                or not _step(state["last_step"])):
            raise ChatStateError("Chat state is invalid or belongs to another home")
        pending = state["pending"]
        if pending is None:
            return
        allowed = ({"turn_id", "step", "text"},
                   {"turn_id", "step", "text", "chat_attribution"},
                   {"turn_id", "step", "text", "chat_attribution", "supplied_summary"},
                   {"turn_id", "step", "text", "reflection"})
        if (not isinstance(pending, dict) or set(pending) not in allowed
                or not _nonempty(pending["turn_id"]) or not pending["turn_id"].startswith("chat-")
                or len(pending["turn_id"]) != 37 or not _step(pending["step"])
                or pending["step"] < 1 or pending["step"] != state["last_step"]
                or not _nonempty(pending["text"])):
            raise ChatStateError("Pending chat exchange is invalid")
        try:
            uuid.UUID(hex=pending["turn_id"][5:])
            pending["text"].encode("utf-8")
        except (ValueError, UnicodeError):
            raise ChatStateError("Pending chat exchange is invalid") from None
        if 'reflection' in pending:
            from .reflection_memory import unpack
            unpack(pending['reflection'], self.config, pending['text'])
        if "chat_attribution" in pending:
            # The explicit optional field distinguishes newly prepared chat
            # submissions from legacy pending writes. Never infer it from text
            # labels or the turn ID, or change old native retry fingerprints.
            from .conversation_exchange import parse_exchange
            try:
                valid = (_nonempty(self.character_name) and
                         parse_exchange(pending["text"], pending["chat_attribution"],
                                        character_name=self.character_name) is not None)
            except (KeyError, TypeError, ValueError, UnicodeError):
                valid = False
            if not valid:
                raise ChatStateError("Pending chat attribution is invalid")
        if 'supplied_summary' in pending:
            from .conversation_summary import validate_frozen
            validate_frozen(pending['supplied_summary'])

    def _write(self, state):
        self._active()
        self._validate(state)
        serialized = (json.dumps(state, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
        try:
            with self._staging.open("wb") as stream:
                stream.write(serialized)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(self._staging, self.path)
        finally:
            if self._staging.exists():
                self._staging.unlink()
        self._state = state

    @property
    def pending(self):
        self._active()
        return deepcopy(self._state["pending"])

    @property
    def last_step(self):
        self._active()
        return self._state["last_step"]

    def prepare(self, text, baseline=0, *, chat_attribution=None, reflection=None, supplied_summary=None):
        """Persist exact retry arguments before calling the native write."""
        self._active()
        if self._state["pending"] is not None:
            raise PendingChatTurn("Resolve the pending exchange before another write")
        if not _nonempty(text) or not _step(baseline):
            raise ChatStateError("A complete exchange and nonnegative step baseline are required")
        try:
            text.encode("utf-8")
        except UnicodeError:
            raise ChatStateError("Exchange text must be valid UTF-8") from None
        step = max(self.last_step, baseline) + 1
        if step > MAX_STEP:
            raise ChatStateError("Chat step limit reached")
        pending = dict(turn_id="chat-" + uuid.uuid4().hex, step=step, text=text)
        if chat_attribution is not None:
            pending["chat_attribution"] = deepcopy(chat_attribution)
        if supplied_summary is not None:
            pending['supplied_summary'] = supplied_summary
        if reflection is not None:
            pending['reflection'] = deepcopy(reflection)
        self._write(dict(self._state, last_step=step, pending=pending))
        return deepcopy(pending)

    def clear_pending(self, turn_id):
        """Acknowledge exactly the active turn, without changing its step."""
        self._active()
        pending = self._state["pending"]
        if pending is None or turn_id != pending["turn_id"]:
            raise PendingChatTurn("Pending exchange identity does not match")
        self._write(dict(self._state, pending=None))

    def resolve(self, response):
        """Clear only authoritative completion or definite no-effect refusal.

        This does not infer admission from a successful Spine label. Foreign,
        malformed and uncertain responses keep the exact retry arguments.
        ``memory_outcome`` is authoritative even if another envelope field
        reports a separate transport/response problem.
        """
        pending = self.pending
        if pending is None:
            raise PendingChatTurn("There is no pending exchange to resolve")
        disposition = dict(status="uncertain", cleared=False, turn_id=pending["turn_id"],
                           step=pending["step"], original_effect="unknown", execution="uncertain")
        if (not isinstance(response, dict) or response.get("operation") != "ingest"
                or any(response.get(key) != self.binding[key] for key in
                       ("home_instance_id", "workspace_id", "agent_id"))):
            return disposition
        outcome = response.get("memory_outcome")
        if not isinstance(outcome, dict):
            return disposition
        for key in ("workspace_id", "agent_id"):
            if key in outcome and outcome[key] != self.binding[key]:
                return disposition
        if ("scope" in outcome and outcome["scope"] != "private") or (
                "domain_id" in outcome and outcome["domain_id"] != self.config.get('private_domain','personal')):
            return disposition
        complete = (outcome.get("status") == "completed" and
                    outcome.get("execution") in _EXECUTIONS and
                    outcome.get("receipt_stage") == "COMPLETE" and
                    outcome.get("original_effect") in _EFFECTS and
                    ((outcome["original_effect"] == "no_change" and outcome.get("eid") is None)
                     or (outcome["original_effect"] in ("new_memory", "reinforcement")
                         and type(outcome.get("eid")) is int and outcome["eid"] >= 0)))
        refused = (outcome.get("status") == "refused" and outcome.get("execution") == "refused"
                   and outcome.get("original_effect") == "none")
        # A refused thought still has a generated result worth preserving. Keep
        # its exact retry arguments rather than discarding the only durable copy.
        if not complete and (not refused or 'reflection' in pending):
            return disposition
        self.clear_pending(pending["turn_id"])
        disposition.update(status="completed" if complete else "refused", cleared=True,
                           original_effect=outcome["original_effect"], execution=outcome["execution"],
                           replayed=outcome.get("replayed") is True)
        if type(outcome.get("eid")) is int and outcome["eid"] >= 0:
            disposition["eid"] = outcome["eid"]
        return disposition
