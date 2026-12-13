"""Original host launch choices; shared two-Boolean reflection contract."""
import json,os
DEFAULTS=dict(dreaming=False,continued_thought=False)  # old original hosts had no reflection route
def parse(value):
    if value is None:return dict(DEFAULTS)
    if not isinstance(value,dict) or set(value)!=set(DEFAULTS) or any(type(v) is not bool for v in value.values()):
        raise ValueError('Reflection options require two explicit Booleans')
    return dict(value)
def configured():
    result={}
    for key,env in (('dreaming','TORMENT_DREAMING_ENABLE'),('continued_thought','TORMENT_CONTINUED_THOUGHT_ENABLE')):
        value=os.environ.get(env,'0')
        if value not in ('0','1'):raise ValueError(env+' must be 0 or 1')
        result[key]=value=='1'
    return parse(result)
def for_chat(chat):return parse(chat.config['reflection_options'])
