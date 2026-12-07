"""More end-to-end tests: stale approval, forged status, recheck, Depends-On, webhook signature."""
import base64, hashlib, hmac, json, secrets, time, urllib.request, urllib.error
from lib import api, show
from e2e_lib import *

lab = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".lab.json")))
t0 = time.time()

# 1 approval then a new commit: approval is stale, nothing merges, new commit is checked again
b, n, sha = new_pr("stale")
wait(lambda: statuses(sha).get("zuul/check") == "success")
approve(n)
time.sleep(1)
commit(b, "ok-late-%s.txt" % b, "y")
time.sleep(45)
p = pr(n)
result("new commit after review: nothing merges", not p["merged"], f"PR #{n} merged={p['merged']}")
sha2 = p["head"]["sha"]
st = wait(lambda: statuses(sha2).get("zuul/check") in ("success", "failure") and statuses(sha2)["zuul/check"], 240)
result("new commit is tested again", st == "success", f"zuul/check on new commit={st}")
result("old approval no longer counts", "zuul/gate" not in statuses(sha2) and not pr(n)["merged"], f"{statuses(sha2)}")
approve(n)
merged = wait(lambda: pr(n)["merged"], 300)
result("review of the new commit: Zuul merges it", bool(merged), f"PR #{n} merged={bool(merged)}")

# 2 developer forges Zuul's status on a broken change and tries to merge
b, n, sha = new_pr("forge", broken=True)
wait(lambda: statuses(sha).get("zuul/check") in ("success", "failure"))
api(f"/repos/{REPO}/statuses/{sha}", "dev", "POST", {"state": "success", "context": "zuul/check"})
approve(n)
c, r = api(f"/repos/{REPO}/pulls/{n}/merge", "dev", "POST", {"Do": "fast-forward-only", "head_commit_id": sha})
result("developer forges a green status and merges: refused", c >= 400 and not pr(n)["merged"], f"merge by dev -> {c}")
time.sleep(30)
result("Zuul gate still refuses the broken change", not pr(n)["merged"] and statuses(sha).get("zuul/gate") in ("failure", None),
       f"statuses={statuses(sha)}")

# 3 recheck comment starts a new check
b, n, sha = new_pr("recheck")
wait(lambda: statuses(sha).get("zuul/check") == "success")
before = len(comments(n))
api(f"/repos/{REPO}/issues/{n}/comments", "dev", "POST", {"body": "recheck"})
ok = wait(lambda: len(comments(n)) > before + 1, 240)
result("'recheck' comment triggers a new check", bool(ok), f"comments {before} -> {len(comments(n))}")

# 4 Depends-On: B depends on A. Approving B alone must not merge it.
bA, nA, shA = new_pr("dep-a")
wait(lambda: statuses(shA).get("zuul/check") == "success")
bB = f"dep-b-{run}"
commit(bB, f"ok-{bB}.txt", "x", start=True)
c, pB = api(f"/repos/{REPO}/pulls", "dev", "POST", {"head": bB, "base": "main", "title": "dep-b",
            "body": f"Depends-On: http://forgejo:3000/{REPO}/pulls/{nA}"})
nB, shB = pB["number"], pB["head"]["sha"]
wait(lambda: statuses(shB).get("zuul/check") in ("success", "failure"))
approve(nB)
time.sleep(40)
result("Depends-On: dependent change waits for its dependency", not pr(nB)["merged"], f"B merged={pr(nB)['merged']}")
approve(nA)
ok = wait(lambda: pr(nA)["merged"] and pr(nB)["merged"], 420)
result("Depends-On: dependency merges, then the dependent change", bool(ok), f"A merged={pr(nA)['merged']} B merged={pr(nB)['merged']}")
if ok:
    ta, tb = pr(nA)["merged_at"], pr(nB)["merged_at"]
    result("dependency merged before the dependent change", ta <= tb, f"A {ta} B {tb}")

# 5 webhook signature
body = json.dumps({"ref": "refs/heads/x", "before": "0" * 40, "after": "1" * 40, "repository": {"full_name": "lab/demo"}}).encode()
def post(sig, event="push"):
    h = {"Content-Type": "application/json", "X-Forgejo-Event": event}
    if sig is not None: h["X-Forgejo-Signature"] = sig
    try:
        return urllib.request.urlopen(urllib.request.Request("http://localhost:9000/api/connection/forgejo/payload", data=body, headers=h)).status
    except urllib.error.HTTPError as e:
        return e.code
good = hmac.new(lab["webhook"].encode(), body, hashlib.sha256).hexdigest()
result("webhook without signature refused", post(None) == 401, "")
result("webhook with a wrong signature refused", post("0" * 64) == 401, "")
result("webhook with the right signature accepted", post(good) == 200, "")
print(f"done in {int(time.time()-t0)}s", flush=True)
