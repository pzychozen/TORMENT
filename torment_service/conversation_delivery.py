"""Optional delivery adapters around the existing original native conversation.

No new search, admission, prompt instruction or numerical update. The ordinary
query executes once; exact originals are qualified afterward. Archive preparation
receives the already rendered ordinary context and uses only its remaining budget.
"""
from contextlib import contextmanager
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict


@contextmanager
def owner(service, workspace, agent):
    runtime = service.fabric.runtime()
    if not runtime.native_mode:raise HTTPException(409,'Native conversation owner required')
    continuity = vars(runtime).get('_numerical_continuity')
    lock = (continuity.access(workspace,agent) if continuity is not None
            else runtime.cognition_fabric.locks.agent_lock(workspace,agent))
    with lock:
        identity = runtime.create_agent(workspace,agent)
        domain = runtime._private_motif_domain(workspace,agent)
        if domain is None:domain = runtime.get_workspace(workspace).domains[0]
        yield runtime,dict(workspace=workspace,agent=agent,private_domain=domain,
            home_instance_id=str(runtime.native_owner.authority_facts.core_id),
            character_name=identity.seed.get('character_name') or agent,creator_hive=True)


def query(req, request: Request, *, service):
    from .auth import get_request_context
    get_request_context(request,workspace_id=req.workspace_id,agent_id=req.agent_id)
    with owner(service,req.workspace_id,req.agent_id) as (runtime,cfg):
        base=service.QueryReq(**req.model_dump(exclude={'expanded_memory_recall'}))
        result=service.query(base)
        if req.expanded_memory_recall:
            from .conversation_recall import expand_query
            try:result=expand_query(runtime,cfg,result)
            except (ValueError,RuntimeError,KeyError,TypeError) as exc:
                raise HTTPException(409,'Original-source qualification unavailable') from exc
        from .reflection_delivery import project_thoughts
        return project_thoughts(cfg,result)


class ArchiveRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    workspace_id:str
    agent_id:str
    query:str
    ordinary_prompt:str


def archive(req: ArchiveRequest, request: Request, *, service):
    from .auth import get_request_context
    from .conversation_archive import prepare_archive
    get_request_context(request,workspace_id=req.workspace_id,agent_id=req.agent_id)
    with owner(service,req.workspace_id,req.agent_id) as (runtime,cfg):
        return prepare_archive(runtime,cfg,req.query,req.ordinary_prompt,cache=service._archive_stores)
