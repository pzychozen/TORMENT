"""Closed original native-root adapter for the accepted storage migrations.

The original creator supplies a data root and qualified profile, not a Nornweave
character-home wrapper. No kernel, model or character session is opened here.
"""
from contextlib import contextmanager
from dataclasses import asdict,is_dataclass
from pathlib import Path
import json,os

def external_home(home):
    path=Path(home).expanduser()
    if not path.is_absolute() or path.is_symlink():raise ValueError('An explicit original native data root is required')
    path=path.resolve(strict=True)
    if not path.is_dir():raise ValueError('Native data root is not a directory')
    return path

def configuration(home,profile,workspace):
    if not isinstance(workspace,str) or not workspace:raise ValueError('The original workspace identity is required')
    if profile is None:
        value=os.environ.get('TORMENT_DEPLOYMENT_PROFILE_JSON')
        if not value:raise ValueError('Supply the original qualified --profile JSON file')
        profile=json.loads(value)
    elif is_dataclass(profile):profile=asdict(profile)
    elif isinstance(profile,(str,Path)):profile=json.loads(Path(profile).read_text(encoding='utf-8'))
    from .substrate.native_retention_contract import deployment_profile_from_payload
    deployment_profile_from_payload(profile)
    return dict(data_root=str(external_home(home)),workspace=workspace,profile=profile)

@contextmanager
def maintenance(config):
    from .substrate.admitted_runtime import closed_maintenance
    from .substrate.deployment_selector import resolve_deployment_agreement
    from .substrate.native_retention_contract import deployment_profile_from_payload
    from .substrate.production_native_owner import NativeProductionResourceOwner
    root=Path(config['data_root']).resolve()
    with closed_maintenance(root):
        profile=deployment_profile_from_payload(config['profile'])
        agreement=resolve_deployment_agreement(data_root=root,effective_profile=profile)
        owner=NativeProductionResourceOwner.from_native_agreement(data_root=root,effective_profile=profile,agreement=agreement)
        try:
            completion=owner._genesis_completion
            if completion is None or completion.expanded_intent.payload()['workspace']['workspace_id']!=config['workspace']:
                raise ValueError('Storage migration requires this exact admitted Genesis workspace')
            yield owner
        finally:owner.close()

def command(module,argv=None):
    import argparse
    p=argparse.ArgumentParser(description=module['__doc__'])
    sub=p.add_subparsers(dest='action',required=True)
    for action in ('migrate','export','rollback'):
        c=sub.add_parser(action);c.add_argument('--confirm-offline',action='store_true')
        if action=='rollback':c.add_argument('--backup-directory',required=True)
        else:
            c.add_argument('--home',required=True,help='Original native data root, not a Nornweave home')
            c.add_argument('--profile',help='Qualified profile emitted by the original creator/setup')
            c.add_argument('--workspace',required=True)
            c.add_argument('--backup-directory' if action=='migrate' else '--destination',required=action=='export')
    args=vars(p.parse_args(argv));action=args.pop('action')
    print(json.dumps(module[action](**args),indent=2));return 0
