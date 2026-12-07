"""Remaining driver scenarios: commit pushed during the gate, main moved, many changes queued, admin bypass."""
import base64, json, pathlib, secrets, sys, threading, time, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from lib import api, show

run = secrets.token_hex(3)
t0 = time.time()


def result(label, ok, detail=""): show(label, ok, detail)


def b64(t): return base64.b64encode(t.encode()).decode()


def put_file(repo, branch, path, text, start=False, user="dev"):
    c, r = api(f"/repos/{repo}/contents/{path}?ref={'main' if start else branch}")
    body = {"content": b64(text), "message": path, "branch": branch}
    if c == 200:
        body["sha"] = r["sha"]
    if start:
        body.update(branch="main", new_branch=branch)
    c, r = api(f"/repos/{repo}/contents/{path}", user, "PUT" if "sha" in body else "POST", body)
    assert c in (200, 201), (c, r)


def open_pr(repo, name, path, text):
    b = f"{name}-{run}"
    put_file(repo, b, path, text, start=True)
    c, p = api(f"/repos/{repo}/pulls", "dev", "POST", {"head": b, "base": "main", "title": name})
    assert c == 201, (c, p)
    return b, p["number"], p["head"]["sha"]


def pr(repo, n): return api(f"/repos/{repo}/pulls/{n}")[1]


def status(repo, sha, ctx):
    c, r = api(f"/repos/{repo}/commits/{sha}/status")
    return {s["context"]: s["status"] for s in (r.get("statuses") or [])}.get(ctx) if c == 200 else None


def wait(fn, timeout=600, step=3):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(step)
    return None


def done(repo, sha, ctx="zuul/check", timeout=600):
    return wait(lambda: status(repo, sha, ctx) in ("success", "failure") and status(repo, sha, ctx), timeout)


def approve(repo, n): return api(f"/repos/{repo}/pulls/{n}/reviews", "reviewer", "POST", {"event": "APPROVED"})


def exists(repo, path): return api(f"/repos/{repo}/contents/{path}?ref=main")[0] == 200


def gate_items():
    d = json.load(urllib.request.urlopen("http://localhost:9000/api/tenant/lab/status"))
    n = 0
    for p in d["pipelines"]:
        if p["name"] == "gate":
            for q in p["change_queues"]:
                for h in q["heads"]:
                    n += len(h)
    return n


# 1. A commit pushed while the gate runs must not be merged (GitLab merged it untested)
S = "lab/slow"
b, n, sha = open_pr(S, "late", "ok-late.txt", "ok")
result("slow job: check passes", done(S, sha) == "success", f"PR #{n}")
approve(S, n)
started = wait(lambda: status(S, sha, "zuul/gate") == "pending", 90, 1)
result("gate has started on the approved commit", bool(started), "")
put_file(S, b, "broken-late.txt", "pushed during the gate")
end = time.time() + 180
while time.time() < end and not pr(S, n)["merged"] and status(S, sha, "zuul/gate") not in ("failure", "success", "error"):
    time.sleep(3)
time.sleep(20)
p = pr(S, n)
result("commit pushed during the gate is not on main", not exists(S, "broken-late.txt"), f"merged={p['merged']}")
result("the late commit voided the approval; nothing merged without review of it", not p["merged"], f"gate on old commit={status(S, sha, 'zuul/gate')}")
new_sha = p["head"]["sha"]
result("the late commit is tested again", done(S, new_sha, timeout=240) == "failure", f"new head {new_sha[:8]}")

# 2. main moves: two approved changes edit the same line; only one can merge, main stays consistent
D = "lab/demo"
c, r = api(f"/repos/{D}/contents/README.md?ref=main"); base = base64.b64decode(r["content"]).decode()
b1, n1, s1 = open_pr(D, "edit-a", "README.md", base + f"\nline A {run}\n")
b2, n2, s2 = open_pr(D, "edit-b", "README.md", base + f"\nline B {run}\n")
done(D, s1); done(D, s2)
approve(D, n1); approve(D, n2)
wait(lambda: pr(D, n1)["merged"] or pr(D, n2)["merged"], 300)
time.sleep(60)
m1, m2 = pr(D, n1)["merged"], pr(D, n2)["merged"]
text = base64.b64decode(api(f"/repos/{D}/contents/README.md?ref=main")[1]["content"]).decode()
result("conflicting approved changes: exactly one merges", m1 != m2, f"A merged={m1} B merged={m2}")
result("main holds only the merged change, no conflict markers", ("<<<<" not in text) and (f"line A {run}" in text) != (f"line B {run}" in text), "")
loser = n2 if m1 else n1
result("the other change is refused by the gate, not merged", not pr(D, loser)["merged"], f"PR #{loser} gate={status(D, pr(D, loser)['head']['sha'], 'zuul/gate')}")

# 3. Many approved changes at once: Zuul stacks them in one queue and merges all
prs = [open_pr(D, f"par-{i}", f"ok-par-{i}-{run}.txt", "x") for i in range(4)]
for _, _, sh in prs: done(D, sh)
peak = [0]
stop = threading.Event()
def sample():
    while not stop.is_set():
        try: peak[0] = max(peak[0], gate_items())
        except Exception: pass
        time.sleep(1)
th = threading.Thread(target=sample); th.start()
t1 = time.time()
for _, nn, _ in prs: approve(D, nn)
ok = wait(lambda: all(pr(D, nn)["merged"] for _, nn, _ in prs), 900, 3)
stop.set(); th.join()
result("four approved changes at once: all merge", bool(ok), f"{int(time.time()-t1)}s")
result("they were queued together (several in the gate at once)", peak[0] >= 3, f"peak items in gate={peak[0]}")
result("all merged by the Zuul account", all((pr(D, nn).get("merged_by") or {}).get("login") == "bot" for _, nn, _ in prs), "")

# 4. Can a server administrator bypass the merge lock? (merge whitelist lists only the Zuul account)
b4, n4, s4 = open_pr(D, "admin", "ok-admin.txt", "x")
done(D, s4)
c, r = api(f"/repos/{D}/pulls/{n4}/merge", "root", "POST", {"Do": "merge", "head_commit_id": s4})
result("admin merge of an unreviewed change is refused", c not in (200, 201, 204) and not pr(D, n4)["merged"], f"HTTP {c}")
c, r = api(f"/repos/{D}/pulls/{n4}/merge", "root", "POST", {"Do": "merge", "head_commit_id": s4, "force_merge": True})
result("admin force-merge is refused too", c not in (200, 201, 204) and not pr(D, n4)["merged"], f"HTTP {c}")
print(f"done in {int(time.time()-t0)}s", flush=True)
