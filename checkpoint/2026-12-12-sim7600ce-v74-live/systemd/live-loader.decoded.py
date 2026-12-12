import os,stat,hashlib,subprocess
try:
    fd=os.open('/volume2/docker/asterisk/qdc507-16k-lab/sim7600-v74-shadow-live/call-live-worker.py',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        st=os.fstat(f.fileno()); b=f.read(65537)
        if not (stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_gid==0 and st.st_nlink==1 and stat.S_IMODE(st.st_mode)==0o500 and len(b)<=65536 and hashlib.sha256(b).hexdigest()=='64f6c9a280b939fb348ed25be446f06fa3863e53704624b9a57c44ebfb471f81'): raise RuntimeError('LIVE_WORKER_PIN_DRIFT')
    code=compile(b,'/volume2/docker/asterisk/qdc507-16k-lab/sim7600-v74-shadow-live/call-live-worker.py','exec')
except Exception:
    print('V74_LIVE_LOADER_FAILED_INBOX_RETAINED=1',flush=True)
    subprocess.run(['systemctl','--no-block','stop','sim7600-v74-call-shadow.path','sim7600-v74-call-live-retry.timer'],timeout=12)
    raise
exec(code,globals())
