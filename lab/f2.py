from lib import *
import base64,secrets
run=secrets.token_hex(3)
def pr(name):
    b=f"{name}-{run}"
    api("/repos/lab/demo/contents/f-"+b+".txt","dev","POST",{"branch":"main","new_branch":b,"content":base64.b64encode(b"x").decode(),"message":name})
    c,p=api("/repos/lab/demo/pulls","dev","POST",{"head":b,"base":"main","title":name}); return b,p
def ready(n):
    for _ in range(30):
        c,p=api(f"/repos/lab/demo/pulls/{n}"); 
        if p.get("mergeable") is not None and p.get("mergeable"): return p
        time.sleep(2)
    return p
def merge(n,user,sha):
    for _ in range(15):
        c,r=api(f"/repos/lab/demo/pulls/{n}/merge",user,"POST",{"Do":"fast-forward-only","head_commit_id":sha})
        if not (c==405 and "try again later" in str(r)): return c,r
        time.sleep(2)
    return c,r
def st(sha,user,state="success"): api(f"/repos/lab/demo/statuses/{sha}",user,"POST",{"state":state,"context":"ci/verdict"})
b,p=pr("t1"); n=p["number"]; sha=p["head"]["sha"]; ready(n)
st(sha,"bot"); c,r=merge(n,"bot",sha); show("no review: merge refused",c>=400,f"{c} {str(r)[:90]}")
api(f"/repos/lab/demo/pulls/{n}/reviews","reviewer","POST",{"event":"APPROVED"})
c,r=merge(n,"dev",sha); show("developer cannot merge even when approved and green",c>=400,f"{c} {str(r)[:90]}")
c,r=merge(n,"bot",sha); show("bot merges reviewed, green, tested commit",c in (200,201),f"{c} {str(r)[:90]}")
b,p=pr("t2"); n=p["number"]; sha=p["head"]["sha"]; ready(n); st(sha,"bot"); api(f"/repos/lab/demo/pulls/{n}/reviews","reviewer","POST",{"event":"APPROVED"})
c,r=merge(n,"bot","0"*40); show("merge pinned to a different commit refused",c>=400,f"{c} {str(r)[:90]}")
api("/repos/lab/demo/contents/h-"+b+".txt","dev","POST",{"branch":b,"content":base64.b64encode(b"z").decode(),"message":"late"}); time.sleep(3)
c,r=merge(n,"bot",sha); show("commit pushed after test: merge pinned to tested commit refused",c>=400,f"{c} {str(r)[:90]}")
c,hooks=api("/repos/lab/demo/hooks","root"); print("hooks api",c)
