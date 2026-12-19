"""One local systemd snapshot, no journal or environment content."""
import subprocess
import time
from health_metrics import atomic
from common import STATE


def inventory():
    props='Id,ActiveState,SubState,UnitFileState,Result,ActiveEnterTimestamp,InactiveEnterTimestamp,ExecMainStartTimestamp,ExecMainExitTimestamp,LastTriggerUSec,NextElapseUSecRealtime,Requires,Triggers,TriggeredBy,NRestarts,MainPID,ExecMainStartTimestampMonotonic,ExecMainExitTimestampMonotonic'
    def read(*args):
        return subprocess.check_output(['systemctl',*args],text=True,timeout=12)
    names=[x.split()[0] for x in read('list-unit-files','bubus-*','volodymyr-*','--no-legend').splitlines()
           if x.split()[0].endswith(('.service','.timer'))]
    if not names:
        raise ValueError('empty inventory')
    result={}
    for block in read('show','-p',props,*names).strip().split('\n\n'):
        x=dict(l.split('=',1) for l in block.splitlines() if '=' in l)
        if x.get('Id') not in names:
            continue
        a,b=[int(x.get('ExecMain'+k+'TimestampMonotonic',0)) for k in ('Start','Exit')]
        x['seconds']=round((b-a)/1e6,2) if b>=a>0 else None
        result[x['Id']]=x
    if set(result)!=set(names):
        raise ValueError('partial inventory')
    return result


if __name__=='__main__':
    data=inventory()
    atomic(STATE/'health'/'inventory.json',dict(checked=time.time(),units=data))
    print(len(data))
