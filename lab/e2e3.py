"""Recheck comment and Depends-On, the two cases that needed driver fixes."""
from e2e_lib import *

t0 = time.time()
b, n, sha = new_pr("recheck")
wait(lambda: statuses(sha).get("zuul/check") == "success")
before = len(comments(n))
api(f"/repos/{REPO}/issues/{n}/comments", "dev", "POST", {"body": "recheck"})
ok = wait(lambda: len(comments(n)) > before + 1, 240)
result("'recheck' comment triggers a new check", bool(ok), f"comments {before} -> {len(comments(n))}")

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
print(f"done in {int(time.time()-t0)}s", flush=True)
