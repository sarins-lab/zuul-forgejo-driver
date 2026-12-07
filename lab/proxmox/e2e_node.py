"""Pull requests whose jobs run on a real build node (static provider), through check and gate."""
import json, sys, pathlib, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from e2e_lib import *

def builds(job):
    d = json.load(urllib.request.urlopen(f"http://localhost:9000/api/tenant/lab/builds?job_name={job}&limit=50"))
    return d

t0 = time.time()
b, n, sha = new_pr("node-good")
st = wait(lambda: statuses(sha).get("zuul/check") in ("success", "failure") and statuses(sha)["zuul/check"], 600)
result("node job: check passes on a good pull request", st == "success", f"PR #{n} zuul/check={st} ({int(time.time()-t0)}s)")
mine = [x for x in builds("demo-node-test") if x.get("ref", {}).get("change") == n]
result("demo-node-test ran and succeeded", bool(mine) and all(x["result"] == "SUCCESS" for x in mine), f"{[(x['uuid'][:8], x['result']) for x in mine]}")
b2, n2, sha2 = new_pr("node-broken", broken=True)
st = wait(lambda: statuses(sha2).get("zuul/check") in ("success", "failure") and statuses(sha2)["zuul/check"], 600)
result("node job: check fails on a broken pull request", st == "failure", f"PR #{n2}")
c, r = approve(n); assert c == 200
merged = wait(lambda: pr(n)["merged"], 600)
result("node job: gate passes and Zuul merges", bool(merged), f"PR #{n} merged_by={(pr(n).get('merged_by') or {}).get('login')}")
print(f"done in {int(time.time()-t0)}s", flush=True)
