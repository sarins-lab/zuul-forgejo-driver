from lib import *
import base64,secrets
run=secrets.token_hex(3)
api("/orgs","root","POST",{"username":"lab"})
c,r=api("/orgs/lab/repos","root","POST",{"name":"demo","auto_init":True,"default_branch":"main"}); 
for u in ("dev","reviewer","bot"): api(f"/repos/lab/demo/collaborators/{u}","root","PUT",{"permission":"write"})
api("/repos/lab/demo/branch_protections","root","POST",{"branch_name":"main","required_approvals":1,"dismiss_stale_approvals":True,
  "enable_status_check":True,"status_check_contexts":["ci/verdict"],"enable_push":False,"enable_merge_whitelist":True,"merge_whitelist_usernames":["bot"],
  "enable_approvals_whitelist":False,"block_on_rejected_reviews":True})
def pr(name):
    b=f"{name}-{run}"
    c,_=api("/repos/lab/demo/contents/f-"+b+".txt","dev","POST",{"branch":"main","new_branch":b,"content":base64.b64encode(b"x").decode(),"message":name})
    c,p=api("/repos/lab/demo/pulls","dev","POST",{"head":b,"base":"main","title":name}); return b,p
def status(sha,user,state="success"): return api(f"/repos/lab/demo/statuses/{sha}",user,"POST",{"state":state,"context":"ci/verdict"})[0]
b,p=pr("selfapprove"); n=p["number"]; sha=p["head"]["sha"]
c,r=api(f"/repos/lab/demo/pulls/{n}/reviews","dev","POST",{"event":"APPROVED","body":"me"}); show("author approves own PR refused",c>=400,f"{c}")
c,r=api(f"/repos/lab/demo/pulls/{n}/reviews","reviewer","POST",{"event":"APPROVED"}); show("independent review accepted",c==200,f"{c}")
c=status(sha,"dev"); show("any writer can post a status (forgery possible)",c in (200,201),f"{c}")
c,r=api(f"/repos/lab/demo/pulls/{n}/merge","dev","POST",{"Do":"fast-forward-only","head_commit_id":sha}); show("developer merge refused by merge whitelist",c>=400,f"{c} {r if c>=400 else ''}")
# stale approval after new commit
c,_=api("/repos/lab/demo/contents/g-"+b+".txt","dev","POST",{"branch":b,"content":base64.b64encode(b"y").decode(),"message":"more"})
time.sleep(2); c,p2=api(f"/repos/lab/demo/pulls/{n}","dev"); sha2=p2["head"]["sha"]
c,revs=api(f"/repos/lab/demo/pulls/{n}/reviews","dev"); live=[x for x in revs if x["state"]=="APPROVED" and not x.get("dismissed") and not x.get("stale")]
show("approval dismissed or stale after new commit",len(live)==0,f"{[(x['state'],x.get('dismissed'),x.get('stale')) for x in revs]}")
status(sha2,"bot")
c,r=api(f"/repos/lab/demo/pulls/{n}/merge","bot","POST",{"Do":"fast-forward-only","head_commit_id":sha2}); show("bot merge without a fresh approval refused",c>=400,f"{c} {r if c>=400 else ''}")
api(f"/repos/lab/demo/pulls/{n}/reviews","reviewer","POST",{"event":"APPROVED"})
c,r=api(f"/repos/lab/demo/pulls/{n}/merge","bot","POST",{"Do":"fast-forward-only","head_commit_id":sha}); show("merge pinned to an old commit id refused",c>=400,f"{c} {r if c>=400 else ''}")
c,r=api(f"/repos/lab/demo/pulls/{n}/merge","bot","POST",{"Do":"fast-forward-only","head_commit_id":sha2}); show("bot merges the tested commit",c in (200,201),f"{c} {r if c>=400 else ''}")
