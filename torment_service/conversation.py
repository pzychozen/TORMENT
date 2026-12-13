"""Typed conversation delivery into original TORMENT's existing native writer.

This adapter adds exact speaker provenance and observes native completion. It
does not own admission, numerical continuation, retrieval or client durability.
The shared exchange/observation schema names retain their historical spelling.
"""
from copy import deepcopy

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict

from .conversation_exchange import ATTRIBUTION_KEY, exchange_attribution, serialize_exchange


class ExchangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    workspace_id: str
    agent_id: str
    step: int
    user_text: str
    assistant_text: str
    domain_id: str | None = None
    supplied_summary: str | None = None


class ExchangeRuntime:
    """Host-only metadata bound to the qualified owner and exact original."""
    def __init__(self, runtime, req, text, attribution):
        self.runtime, self.req, self.text, self.attribution = runtime, req, text, attribution

    def __getattr__(self, name):
        return getattr(self.runtime, name)

    def ingest(self, workspace_id, agent_id, text, **kwargs):
        req = self.req
        if ((workspace_id, agent_id, text) != (req.workspace_id, req.agent_id, self.text)
                or kwargs.get("scope") != "private" or kwargs.get("domain_id") != req.domain_id
                or "extra_payload" in kwargs):
            raise ValueError("Exchange differs from its original owner or private domain")
        kwargs["extra_payload"] = {ATTRIBUTION_KEY: deepcopy(self.attribution)}
        return self.runtime.ingest(workspace_id, agent_id, text, **kwargs)


def submit_exchange(req: ExchangeRequest, request: Request, *, service):
    # Hold the original recursive owner lock across both pending-work check
    # and write. Reflection cannot start between these two operations.
    runtime=service.fabric.runtime()
    manager=vars(runtime).get('_individual_reflection')
    config=None if manager is None else manager.configs.get((req.workspace_id,req.agent_id))
    if config is None:return _submit_exchange(req,request,service=service)
    with manager.access(config):
        manager.ensure_ordinary(config)
        return _submit_exchange(req,request,service=service)


def _submit_exchange(req: ExchangeRequest, request: Request, *, service):
    from .auth import get_request_context
    from .spine import SpineRequest, submit_task
    from .substrate.native_public_outcomes import capture_native_write

    ctx = get_request_context(request, workspace_id=req.workspace_id, agent_id=req.agent_id)
    key = service._idempotency_key_from_request(request)
    if (not key or req.step < 0 or not req.user_text.strip() or not req.assistant_text.strip()
            or (req.supplied_summary is not None and not req.supplied_summary.strip())):
        raise HTTPException(422, "A complete exchange, nonnegative step and exact retry key are required")
    runtime = service.fabric.runtime()
    if not runtime.native_mode:
        raise HTTPException(409, "Typed exchange delivery requires the native runtime")
    # Existing qualification loads the admitted identity; no query or SRG
    # retrieval is performed to discover the speaker. Caller names are refused.
    identity = runtime.create_agent(req.workspace_id, req.agent_id)
    name = identity.seed.get("character_name") or req.agent_id
    try:
        text = serialize_exchange(req.user_text, req.assistant_text, name)
        if req.supplied_summary is not None:
            req.supplied_summary.encode("utf-8")
    except (ValueError, UnicodeError) as error:
        raise HTTPException(422, str(error)) from error
    proxy = ExchangeRuntime(runtime, req, text, exchange_attribution(text, name))
    with capture_native_write() as observation:
        response = submit_task(SpineRequest(workspace_id=req.workspace_id, agent_id=req.agent_id,
            operation="ingest", payload=dict(text=text, step=req.step, domain_id=req.domain_id,
                scope="private", supplied_summary=req.supplied_summary, supplied_embedding=None),
            idempotency_key=key), proxy, ctx)
    if not response.allowed:
        raise HTTPException(403, response.reason)
    if not response.ok:
        raise HTTPException(response.http_status or 500, response.reason)
    result = service._project_agent_ingest_response(response)
    if result.get("failure") is True and result.get("refused") is True:
        raise HTTPException(409, result.get("reason", service._INGEST_READ_ONLY_FAILURE_REASON))
    result["memory_outcome"] = observation.as_dict()
    return result
