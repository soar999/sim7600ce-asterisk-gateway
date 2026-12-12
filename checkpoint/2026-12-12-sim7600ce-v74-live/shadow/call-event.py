#!/usr/bin/env python3
"""V74 no-contact event emitter. Shadow only; never sends SMS."""
import hashlib, json, os, re, sys, tempfile, time
from pathlib import Path

def event(gw, no_contact, answered, status, ring, uid, channel, src, started):
    if (gw, no_contact, answered, ring) != ('SIM7600CE','1','0','') or status=='ANSWER':
        return None
    if not re.fullmatch(r'[0-9]+\.[0-9]+',uid): raise ValueError('uid')
    if not re.fullmatch(r'[A-Za-z0-9_./@:+-]{1,160}',channel): raise ValueError('channel')
    if not re.fullmatch(r'(?:[0-9+]{1,32}|unknown)',src): raise ValueError('src')
    if not re.fullmatch(r'[0-9]{1,12}',started): raise ValueError('started')
    ident='cdm2-sim-'+hashlib.sha256((uid+'|'+channel).encode()).hexdigest()[:32]
    return dict(id=ident,gw=gw,uid=uid,channel=channel,src=src,start=int(started),reason='NO_CONTACT',status=status,answered=answered,ring_ms=ring)

def publish(root,e):
    root=Path(root); target=root/(e['id']+'.json')
    fd,tmp=tempfile.mkstemp(prefix='.v74-',dir=str(root))
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(e,f,ensure_ascii=False,sort_keys=True);f.write('\n');f.flush();os.fsync(f.fileno())
        try: os.link(tmp,target)
        except FileExistsError:
            # Never overwrite a previously committed event.
            if json.loads(target.read_text())!=e: raise RuntimeError('EVENT_ID_COLLISION')
            return False
        d=os.open(str(root),os.O_DIRECTORY)
        try: os.fsync(d)
        finally: os.close(d)
        return True
    finally: os.unlink(tmp)

def selftest():
    args=['SIM7600CE','1','0','','','100.1','PJSIP/test-000001','10086','100']
    e=event(*args);assert e and e['id']=='cdm2-sim-'+hashlib.sha256(b'100.1|PJSIP/test-000001').hexdigest()[:32]
    for i,v in [(0,'QDC507'),(1,'0'),(2,'1'),(3,'ANSWER'),(4,'0')]:
        a=args[:];a[i]=v;assert event(*a) is None
    for i,v in [(5,'bad'),(6,'bad\nchannel'),(7,'bad'),(8,'bad')]:
        a=args[:];a[i]=v
        try: event(*a)
        except ValueError: pass
        else: raise AssertionError('INVALID_INPUT_ACCEPTED')
    with tempfile.TemporaryDirectory() as d:
        assert publish(d,e);assert not publish(d,e);assert len(list(Path(d).glob('*.json')))==1
    print('V74_EVENT_POLICY_AND_DEDUP=PASS')

def main():
    if sys.argv[1:]==['--selftest']: selftest();return
    # AGI environment is read before processing; channel and uniqueid come from Asterisk.
    env={}
    for line in sys.stdin:
        if not line.strip(): break
        k,sep,v=line.partition(':');
        if sep: env[k.strip()]=v.strip()
    # argv: spool, gateway, no-contact flag, answered, dialstatus, ringtime, source, epoch.
    if len(sys.argv)!=9: raise ValueError('argument count')
    spool,gw,nc,ans,status,ring,src,started=sys.argv[1:]
    e=event(gw,nc,ans,status,ring,env.get('agi_uniqueid',''),env.get('agi_channel',''),src,started)
    if e: publish(spool,e)
if __name__=='__main__': main()
