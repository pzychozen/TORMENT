"""Serial local gateway to original TORMENT's governed Spine.

python -m torment_service.local --data-root HOME --profile PROFILE.json --mode fast-solo
One JSON Spine request per stdin line; one unchanged response envelope per line.
This process never loads a language model or writes a character prompt.
"""
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
import argparse
import json
import os
import sys

@contextmanager
def open_local_runtime(data_root, configuration=None, *, mode='standard'):
    from .substrate.local_policy import local_request
    from .public_runtime import create_public_runtime, close_public_runtime
    with local_request(data_root, mode):
        runtime = create_public_runtime(data_root, configuration)
        try:
            yield runtime
        finally:
            close_public_runtime(data_root)

def submit_local(runtime, request, context):
    from .spine import submit_task
    from .substrate.errors import SubstrateConfigurationError
    session = vars(runtime).get('_live_session')
    if session is None:
        return submit_task(request, runtime, context)
    resource = runtime.native_owner._admitted_runtime
    if (request.operation not in {'query_memory', 'ingest'}
            or request.workspace_id != resource.workspace or request.agent_id != resource.agent
            or context.workspace_id != resource.workspace or context.agent_id != resource.agent
            or request.operation == 'ingest' and request.payload.get('scope', 'private') != 'private'):
        raise SubstrateConfigurationError('fast-solo supports this owner private ingest/query only; use standard for other routes')
    with session.operation():
        result = submit_task(request, runtime, context)
        # The original governed result is complete; authorization remains fresh
        # before the local caller can use its contents in a model or display.
        session.namespace_boundary('local-governed-release')
        return result

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root', required=True, type=Path)
    parser.add_argument('--profile', type=Path)
    parser.add_argument('--mode', choices=['standard','fast-solo'], default='standard')
    parser.add_argument('--trust', type=float, default=.6)
    args = parser.parse_args(argv)
    os.environ['TORMENT_DATA_DIR'] = str(args.data_root.resolve())
    if args.profile is not None:
        os.environ['TORMENT_DEPLOYMENT_PROFILE_JSON'] = args.profile.read_text(encoding='utf-8-sig')
    from .public_runtime import load_public_runtime_configuration_from_host_environment
    from .spine import SpineRequest
    from .request_context import RequestContext
    from dataclasses import asdict
    with redirect_stdout(sys.stderr):
        configuration = load_public_runtime_configuration_from_host_environment()
        manager = open_local_runtime(args.data_root, configuration, mode=args.mode)
        runtime = manager.__enter__()
    try:
        for line in sys.stdin:
            if not line.strip():
                continue
            try:
                request = SpineRequest(**json.loads(line))
                context = RequestContext(workspace_id=request.workspace_id, agent_id=request.agent_id,
                                         client_id='torment-local', trust_tier=args.trust)
                with redirect_stdout(sys.stderr):
                    response = submit_local(runtime, request, context)
                print(json.dumps(asdict(response), ensure_ascii=False), flush=True)
            except Exception as error:
                print(json.dumps({'ok':False,'error':type(error).__name__,'detail':str(error)}), flush=True)
                if vars(runtime).get('_closed'):
                    raise
    finally:
        with redirect_stdout(sys.stderr):
            manager.__exit__(*sys.exc_info())

if __name__ == '__main__':
    main()
