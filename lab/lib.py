import json, os, urllib.request, urllib.error, time
BASE="http://localhost:3000/api/v1"
T=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),".secrets.json")))
def api(path,user="root",method="GET",data=None):
    r=urllib.request.Request(BASE+path,method=method,data=None if data is None else json.dumps(data).encode(),
        headers={"Authorization":"token "+T[user],"Content-Type":"application/json"})
    try:
        resp=urllib.request.urlopen(r); b=resp.read(); return resp.status,(json.loads(b) if b else {})
    except urllib.error.HTTPError as e:
        return e.code,e.read().decode()[:200]
def show(label,ok,detail=""): print(f"{'PASS' if ok else 'FAIL'} | {label} | {detail}",flush=True)
