"""Cold-process witness for the existing legacy private application route."""
from pathlib import Path
import os,sys,json
import numpy as np
runtime,helpers,directory,phase=sys.argv[1:]
sys.path[:0]=[runtime,helpers]
from test_r21_lifecycle import setup,reopen,bank,save,FixtureFabric
from test_r21_private_ownership import add,geometry
from torment_service import public_runtime as public
directory=Path(directory);root=directory/'root'
os.environ.update(TORMENT_DATA_DIR=str(root),TORMENT_CHARACTER_ENABLE='0',TORMENT_COMPRESS_ENABLE='1')
public.TormentFabric=FixtureFabric
if phase=='prepare':
    root,rt,cfg=setup(directory,'legacy',retention=True)
    for i,v in enumerate(bank(),1):add(rt,'agent' if i%2 else 'second',i,v)
    record=dict(geometry=geometry(rt.get_workspace('workspace').motif_regs['personal']))
elif phase=='recover':
    rt=reopen(root,None)
    before=geometry(rt.get_workspace('workspace').motif_regs['personal'])
    assert before==json.loads((directory/'prepare.json').read_text())['geometry']
    assert not rt.private_graphs,'restart geometry must not materialize character graphs'
    query=rt.query('workspace','second','Controlled related experience',domain_id='personal')
    reg=rt.get_workspace('workspace').motif_regs['personal']
    graph=rt.private_graphs[rt._agent_key('workspace','second')]
    current=reg.current_memberships(graph,scope='private',qualifier='second')
    save(directory/'query.json',dict(query=query,current=current))
    assert query['results']
    attached=[hit for hit in query['results'] if hit.get('scope')=='private' and hit['eid'] in current]
    assert attached  # Derived identity anchors have their separate existing lifecycle.
    assert all(hit['motifs']==current[hit['eid']] for hit in attached)
    response=add(rt,'second',601,np.eye(128,dtype=np.float32)[127])
    graph=rt.private_graphs[rt._agent_key('workspace','second')]
    record=dict(geometry=geometry(rt.get_workspace('workspace').motif_regs['personal']),query=query,response=response,
                sources={str(eid):e.payload for eid,e in graph.entities.items()})
else:
    rt=reopen(root,None)
    assert geometry(rt.get_workspace('workspace').motif_regs['personal'])==json.loads((directory/'recover.json').read_text())['geometry']
    result=add(rt,'agent',602,np.eye(128,dtype=np.float32)[126])
    assert result['stored']
    record=dict(response=result,geometry=geometry(rt.get_workspace('workspace').motif_regs['personal']))
record.update(pid=os.getpid(),runtime=runtime,phase=phase)
save(directory/(phase+'.json'),record)
rt.close()
