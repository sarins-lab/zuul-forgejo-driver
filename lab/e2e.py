"""End-to-end tests: pull requests through Zuul check and gate with the Forgejo driver."""
from e2e_lib import *

t0 = time.time()
# 1 check on a good pull request: status and comment from Zuul
b, n, sha = new_pr("good")
st = wait(lambda: statuses(sha).get("zuul/check") in ("success", "failure") and statuses(sha)["zuul/check"])
result("check passes on a good pull request", st == "success", f"PR #{n} zuul/check={st} ({int(time.time()-t0)}s)")
result("Zuul comments the result", any("demo-test" in c for c in comments(n)), f"{len(comments(n))} comment(s)")
# 2 check fails on a broken pull request
b2, n2, sha2 = new_pr("broken", broken=True)
st = wait(lambda: statuses(sha2).get("zuul/check") in ("success", "failure") and statuses(sha2)["zuul/check"])
result("check fails on a broken pull request", st == "failure", f"PR #{n2} zuul/check={st}")
# 3 no review: gate does not start, nothing merges
time.sleep(20)
result("no review: gate does not run and nothing merges", "zuul/gate" not in statuses(sha) and pr(n)["state"] == "open",
       f"statuses={statuses(sha)}")
# 4 review: gate runs and Zuul merges the tested commit
c, r = approve(n); assert c == 200, c
merged = wait(lambda: pr(n)["merged"], 420)
p = pr(n)
result("review: gate passes and Zuul merges the pull request", bool(merged), f"PR #{n} merged={p['merged']} merged_by={(p.get('merged_by') or {}).get('login')}")
result("merged by the Zuul account, not a person", (p.get("merged_by") or {}).get("login") == "bot", "")
# 5 approved but failing: gate fails, nothing merges
c, r = approve(n2)
st = wait(lambda: statuses(sha2).get("zuul/gate") in ("failure", "success") and statuses(sha2)["zuul/gate"], 420)
result("approved but failing: gate fails, nothing merges", st == "failure" and pr(n2)["state"] == "open", f"PR #{n2} gate={st}")
print(f"done in {int(time.time()-t0)}s", flush=True)
