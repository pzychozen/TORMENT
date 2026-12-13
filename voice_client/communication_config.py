"""Transport settings only; no character, prompt or native mathematical state."""
from copy import deepcopy
import json
from pathlib import Path
from urllib.parse import urlsplit

SCHEMA = 'torment.communication/1'
DEFAULTS = dict(schema=SCHEMA, text_output=True, voice_output=None,
    listen_while_speaking=True, duck_while_user_speaks=True, automatic_interruption=False,
    voice_volume=1.0, ducking_level=0.25, input_device=None, output_device=None,
    recognition=dict(provider='none', model='', language='en', endpoint='', credential_env=''),
    synthesis=dict(provider='none', model='', voice='', endpoint='', credential_env=''))


def validate(value=None, *, voice_mode=False):
    if value is None:value={}
    if not isinstance(value,dict) or set(value)-set(DEFAULTS):raise ValueError('Unknown communication setting')
    result=deepcopy(DEFAULTS);result.update(deepcopy(value))
    if result['schema']!=SCHEMA:raise ValueError('Unsupported communication configuration')
    if result['voice_output'] is None:result['voice_output']=bool(voice_mode)
    for name in ('text_output','voice_output','listen_while_speaking','duck_while_user_speaks','automatic_interruption'):
        if type(result[name]) is not bool:raise ValueError('Communication switch must be Boolean: '+name)
    if not (result['text_output'] or result['voice_output']):raise ValueError('Enable text output, voice output, or both')
    for name in ('voice_volume','ducking_level'):
        x=result[name]
        if type(x) not in (int,float) or not 0<=x<=1:raise ValueError('Audio gain must be between zero and one')
    for name in ('input_device','output_device'):
        if result[name] is not None and type(result[name]) not in (str,int):raise ValueError('Invalid audio device selection')
    for name,providers in (('recognition',('none','windows','whisper','openai-compatible')),('synthesis',('none','windows','voicebox','edge','openai-compatible'))):
        spec=result[name]
        if (not isinstance(spec,dict) or set(spec)!=set(DEFAULTS[name]) or
                any(not isinstance(v,str) for v in spec.values()) or spec['provider'] not in providers):
            raise ValueError('Invalid '+name+' provider selection')
        if spec['endpoint']:
            u=urlsplit(spec['endpoint'])
            if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment:
                raise ValueError('Endpoint must be HTTP(S) without embedded credentials')
        if spec['credential_env'] and not spec['credential_env'].replace('_','').isalnum():raise ValueError('Use a credential environment-variable name')
    return result


def load(path=None, *, voice_mode=False, home=None):
    """Explicit transport file overrides the home's already-bound creator export."""
    value=None
    if path:value=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    elif home:
        import re
        p=Path(home)/'setup/creator_export.md'
        if p.exists():
            match=re.search(r'^## Complete Creator Selections\s*(?P<fence>`{3,})json[^\n]*\n(?P<body>.*?)\n(?P=fence)[ \t]*(?:\n|$)',p.read_text(encoding='utf-8'),re.M|re.S)
            if match:value=json.loads(match['body']).get('communication')
    return validate(value,voice_mode=voice_mode)


def save(path,value):
    """Explicit transport export. Never writes an identity or admitted home file."""
    validate(value,voice_mode=False)
    with Path(path).open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2)
