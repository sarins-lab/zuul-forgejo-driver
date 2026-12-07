"""Create synthetic users, tokens, org and repo in the lab Forgejo. Tokens go to .secrets.json, never printed."""
import json, subprocess, secrets, urllib.request, base64
def cli(*a): return subprocess.run(["docker","exec","-u","git","forgejo-lab","forgejo",*a],capture_output=True,text=True)
S={}
for u in ("root","dev","reviewer","bot"):
    pw=secrets.token_urlsafe(16)
    r=cli("admin","user","create","--username",u,"--email",f"{u}@lab.invalid","--password",pw,"--must-change-password=false",*(["--admin"] if u=="root" else []))
    if r.returncode and "already exists" not in r.stderr+r.stdout: raise SystemExit(r.stderr)
    t=cli("admin","user","generate-access-token","--username",u,"--token-name",f"t{secrets.token_hex(3)}","--scopes","all","--raw")
    S[u]=t.stdout.strip()
json.dump(S,open(".secrets.json","w"))
print({u:bool(v) for u,v in S.items()})
