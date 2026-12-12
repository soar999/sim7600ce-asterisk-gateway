# Offline review only; invoke with checkpoint directory. Requires Linux root in an isolated disposable environment. Never invokes production entrypoints.
import pathlib,ast,json,sys
r=pathlib.Path(sys.argv[1])
def load(p):
 p=p.resolve(); g={'__name__':'review_only','__file__':str(p)}; exec(compile(p.read_bytes(),str(p),'exec'),g);return g
for p in r.rglob('*.py'): ast.parse(p.read_text(),filename=str(p),feature_version=(3,8))
print('PYTHON38_SYNTAX=PASS')
N=load(r/'shadow/activate.py'); E=load(r/'shadow/call-event.py'); A=load(r/'live/sim7600-v74-live.py'); U=load(r/'usb/sim7600-v74-usb-event.py'); N['selftest'](); A['selftest'](N,E); U['selftest'](); m=json.loads((r/'live/v74-live-install.json').read_text()); w,s,t=A['build'](m['cutoff'],m['tick'],m['consumer']); assert w.encode()==(r/'live/call-live-worker.py').read_bytes(); assert s==(r/'systemd/sim7600-v74-call-shadow.service').read_bytes(); assert t==(r/'systemd/sim7600-v74-call-live-retry.timer').read_bytes(); print('LIVE_BUILD_BYTE_IDENTICAL=PASS')
