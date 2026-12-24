"""Thin launcher for the unchanged existing evaluator, not a scoring framework.

Optional data-root selects a private dataset without modifying repository gold.
Live requires explicit local approval. No endpoint other than direct OpenAI HTTPS
is permitted. Fixture DB import doubles last for the complete existing CLI run.
"""
import argparse
import importlib
import importlib.util
import ipaddress
from pathlib import Path
import socket
import sys
import types
from unittest.mock import patch


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend',type=Path,required=True)
    p.add_argument('--mode',choices=['offline','fixture','live'],default='offline')
    p.add_argument('--split',choices=['dev','injection','validation'],default='dev')
    p.add_argument('--data-root',type=Path)
    p.add_argument('--out',type=Path)
    p.add_argument('--approve-live',action='store_true')
    a=p.parse_args()
    if a.mode=='live' and not a.approve_live:p.error('Live requires explicit --approve-live')
    if a.mode!='fixture' and a.out is None:p.error('--out is required')
    sys.dont_write_bytecode=True
    addresses=set();resolve=socket.getaddrinfo
    def dns(host,port,*args,**kwargs):
        if a.mode!='live' or host!='api.openai.com' or str(port)!='443':
            raise PermissionError('Evaluation network boundary')
        rows=resolve(host,port,*args,**kwargs)
        addresses.update(str(ipaddress.ip_address(x[4][0])) for x in rows)
        return rows
    socket.getaddrinfo=dns
    def audit(event,args):
        if event=='socket.sendto':raise PermissionError('No datagrams')
        if event=='socket.connect':
            target=args[1]
            if a.mode!='live' or not isinstance(target,tuple) or len(target)<2 or target[1]!=443 or target[0] not in addresses:
                raise PermissionError('No DB/non-API connections')
        if event=='socket.getaddrinfo' and a.mode!='live':raise PermissionError('Offline DNS blocked')
    sys.addaudithook(audit)
    backend=a.backend.resolve();sys.path.insert(0,str(backend))
    for name in ['agent.profile.extraction_pipeline','agent_test.profile_accuracy_v2.run']:
        if not Path(importlib.util.find_spec(name).origin).resolve().is_relative_to(backend):
            raise RuntimeError('Import escaped snapshot')
    if a.mode=='fixture':
        modules={}
        for name,attr in [('profile_db_service','ProfileDBService'),('profile_approval_service','ProfileApprovalService')]:
            m=types.ModuleType('agent.profile.'+name);setattr(m,attr,object);modules[m.__name__]=m
        with patch.dict(sys.modules,modules):
            cli=importlib.import_module('agent_test.run')
            return cli.main(['--agent','profile_agent','--mode','fixture','--trace-level','off'])
    cli=importlib.import_module('agent_test.profile_accuracy_v2.run')
    if a.data_root:cli.ROOT=a.data_root.resolve()
    sys.argv=['existing-accuracy','--split',a.split,'--mode',a.mode,'--repeat','1','--out',str(a.out.resolve())]
    if a.split=='validation':sys.argv.append('--unlock-validation')
    if a.mode=='live':sys.argv.append('--allow-live')
    return cli.main()


if __name__=='__main__':raise SystemExit(main())
