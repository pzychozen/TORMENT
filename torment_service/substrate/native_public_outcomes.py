"""Request-local observations of the authoritative native execution branches.

This is not a receipt store, recovery policy, permission decision or write path.
The executor reports facts only after the existing branch/receipt validates them.
Without an active capture the calls are inert. No caller callback can run inside
the write path, and observations never change the returned native result.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Iterator


@dataclass
class NativeWriteObservation:
    """One optional in-process view, never durable mutation authority."""

    events: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any] | None:
        if not self.events:
            return None
        begins = [item for item in self.events if item["event"] == "begin"]
        last = self.events[-1]
        facts: dict[str, Any] = {}
        for event in self.events:
            facts.update(event)
        result = {
            "schema": "nornweave.native-write-observation/1",
            "status": "uncertain",
            "execution": "uncertain",
            "original_effect": "unknown",
            "replayed": False,
            "receipt_stage": facts.get("receipt_stage"),
            "native_operation_key": facts.get("native_operation_key"),
            "workspace_id": facts.get("workspace_id"),
            "agent_id": facts.get("agent_id"),
            "scope": facts.get("scope"),
            "domain_id": facts.get("domain_id"),
        }
        if len(begins) != 1:
            result["reason"] = "Capture did not observe exactly one native execution."
            return result
        if last["event"] == "complete":
            result.update(status="completed", execution=last["execution"],
                          replayed=last["execution"] == "replayed",
                          original_effect=_original_effect(last),
                          receipt_stage="COMPLETE", eid=last.get("eid"))
            if last.get("failure_code"):
                result["failure_code"] = last["failure_code"]
                result["status"] = (
                    "refused" if last["failure_code"] == "shared_true_split_refused"
                    else "uncertain"
                )
            elif result["original_effect"] == "unknown":
                result["status"] = "uncertain"
        elif last["event"] == "idempotency_conflict" and facts.get("receipt_stage") is None:
            # A conflict from reserve is before this call's cognition/storage.
            # A later conflict must not claim that no effects have occurred.
            result.update(status="refused", execution="refused", original_effect="none",
                          reason="PUBLIC_IDEMPOTENCY_CONFLICT")
        else:
            result["reason"] = facts.get("reason", "Execution did not reach a verified completion.")
            if last.get("error_type"):
                result["error_type"] = last["error_type"]
        return result


def _original_effect(event: dict[str, Any]) -> str:
    if event.get("failure_code"):
        return "none" if event["failure_code"] == "shared_true_split_refused" else "unknown"
    if event.get("reinforced") is True:
        return "reinforcement"
    if event.get("stored") is True:
        return "new_memory"
    if event.get("stored") is False and event.get("reinforced") is False and event.get("eid") is None:
        return "no_change"
    return "unknown"


_capture: ContextVar[NativeWriteObservation | None] = ContextVar("native_write_observation", default=None)


@contextmanager
def capture_native_write() -> Iterator[NativeWriteObservation]:
    """Capture this context's executor facts; nested/parallel calls are isolated."""
    observation = NativeWriteObservation()
    token = _capture.set(observation)
    try:
        yield observation
    finally:
        _capture.reset(token)


def observe_native_write(event: str, **facts: Any) -> None:
    """Internal executor hook. Facts are content-free scalar execution metadata."""
    observation = _capture.get()
    if observation is not None:
        observation.events.append(dict(event=event, **facts))


__all__ = ["NativeWriteObservation", "capture_native_write"]
