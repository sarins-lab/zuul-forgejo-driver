"""Zuul value test: cross-repository gating and a two-node job, on real VMs.

lab/lib is a service; lab/app is its client. The job runs the lib service on one node and the app client on another.
"""
import base64, json, pathlib, secrets, sys, time, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from lib import api, show

run = secrets.token_hex(3)
t0 = time.time()


def read(repo, path, ref="main"):
    c, r = api(f"/repos/{repo}/contents/{path}?ref={ref}")
    return base64.b64decode(r["content"]).decode(), r["sha"]


def edit(repo, branch, path, text, start=False):
    old, sha = read(repo, path, "main" if start else branch)
    body = {"content": base64.b64encode(text.encode()).decode(), "message": f"edit {path}", "sha": sha}
    if start:
        body.update(branch="main", new_branch=branch)
    else:
        body["branch"] = branch
    c, r = api(f"/repos/{repo}/contents/{path}", "dev", "PUT", body)
    assert c in (200, 201), (c, r)


def open_pr(repo, name, edits, body=""):
    b = f"{name}-{run}"
    for i, (path, fn) in enumerate(edits):
        edit(repo, b, path, fn(read(repo, path, "main")[0]), start=(i == 0))
    c, p = api(f"/repos/{repo}/pulls", "dev", "POST", {"head": b, "base": "main", "title": name, "body": body})
    assert c == 201, (c, p)
    return p["number"], p["head"]["sha"]


def pr(repo, n): return api(f"/repos/{repo}/pulls/{n}")[1]


def status(repo, sha, ctx):
    c, r = api(f"/repos/{repo}/commits/{sha}/status")
    return {s["context"]: s["status"] for s in (r.get("statuses") or [])}.get(ctx) if c == 200 else None


def wait(fn, timeout=600, step=5):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(step)
    return None


def done(repo, sha, ctx="zuul/check", timeout=600):
    return wait(lambda: status(repo, sha, ctx) in ("success", "failure") and status(repo, sha, ctx), timeout)


def approve(repo, n): return api(f"/repos/{repo}/pulls/{n}/reviews", "reviewer", "POST", {"event": "APPROVED"})


def builds(job):
    return json.load(urllib.request.urlopen(f"http://localhost:9000/api/tenant/lab/builds?job_name={job}&limit=100"))


LIB, APP = "lab/lib", "lab/app"
formal_lib = lambda t: t + '\n\ndef formal(name):\n    return f"good day, {name}"\n'
route = lambda t: t.replace('        else:\n            self.send_response(404)',
                            '        elif url.path == "/formal" and hasattr(greeting, "formal"):\n            body = greeting.formal(name)\n        else:\n            self.send_response(404)')
formal_check = lambda t: t + "/formal?name=zuul|good day, zuul\n"

def result(label, ok, detail=""): show(label, ok, detail)


def nb(job="cross-two-node"): return len(builds(job))


# 1. Baseline: a harmless app change passes the two-node job
n0, s0 = open_pr(APP, "baseline", [("README.md", lambda t: t + "\nnote\n")])
st = done(APP, s0)
result("two-node job: harmless app change passes check", st == "success", f"app PR #{n0} ({int(time.time()-t0)}s)")
b0 = [b for b in builds("cross-two-node") if b["ref"].get("project") == APP and b["ref"].get("change") == n0 and b["ref"].get("patchset") == s0]
result("the job ran as a build with result SUCCESS for this exact commit", bool(b0) and all(b["result"] == "SUCCESS" for b in b0), f"{[(b['uuid'][:8], b['result']) for b in b0]}")

# 2. Control: the app needs a new library endpoint, no dependency declared -> tested against lib main -> fails
nc, sc = open_pr(APP, "needs-formal-nodep", [("checks.txt", formal_check)])
st = done(APP, sc)
result("control: app change needing an unmerged lib change, no Depends-On: check fails", st == "failure", f"app PR #{nc}")

# 3. Library adds the endpoint (additive); app depends on it
nl, sl = open_pr(LIB, "add-formal", [("greeting.py", formal_lib), ("server.py", route)])
st = done(LIB, sl)
result("lib change (additive) passes check; the job also runs the app at main", st == "success", f"lib PR #{nl}")
na, sa = open_pr(APP, "needs-formal", [("checks.txt", formal_check)],
                 body=f"Depends-On: http://forgejo:3000/{LIB}/pulls/{nl}")
st = done(APP, sa)
result("app change with Depends-On: check passes while the lib change is still unmerged", st == "success" and not pr(LIB, nl)["merged"],
       f"app PR #{na} depends on lib PR #{nl}")

# 4. Approve the app change first: it must wait for the library change
approve(APP, na)
time.sleep(60)
result("approved app change waits: not merged while its dependency is unmerged", not pr(APP, na)["merged"], f"app merged={pr(APP, na)['merged']}")

# 5. Approve the library change: lib merges, then app, tested together
approve(LIB, nl)
ok = wait(lambda: pr(LIB, nl)["merged"] and pr(APP, na)["merged"], 900)
pl, pa = pr(LIB, nl), pr(APP, na)
result("both merge once the dependency is approved", bool(ok), f"lib merged={pl['merged']} app merged={pa['merged']}")
result("lib merged before app", bool(ok) and pl["merged_at"] <= pa["merged_at"], f"lib {pl.get('merged_at')} app {pa.get('merged_at')}")
result("both merged by the Zuul account", bool(ok) and pl["merged_by"]["login"] == "bot" and pa["merged_by"]["login"] == "bot", "")

# 6. A library change that breaks the app is stopped by the app's tests
n2, s2 = open_pr(LIB, "break-greeting", [("greeting.py", lambda t: t.replace("hello, ", "yo, "))])
st = done(LIB, s2)
result("breaking lib change: check fails (app tests run on the lib change)", st == "failure", f"lib PR #{n2}")
approve(LIB, n2)
time.sleep(60)
result("breaking lib change approved: still not merged", not pr(LIB, n2)["merged"], f"merged={pr(LIB, n2)['merged']} gate={status(LIB, s2, 'zuul/gate')}")

# 7. After the merges, main of both is consistent
n3, s3 = open_pr(APP, "after", [("README.md", lambda t: t + "\nmore\n")])
st = done(APP, s3)
result("after the merges, a fresh app change passes against the merged lib (including /formal)", st == "success", f"app PR #{n3}")
print(f"done in {int(time.time()-t0)}s", flush=True)
