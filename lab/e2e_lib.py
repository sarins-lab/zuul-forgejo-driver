"""End-to-end tests: Forgejo pull requests through Zuul check and gate, using the Forgejo driver."""
import base64, os, secrets, time, json, urllib.request
from lib import api, show

REPO = "lab/demo"
run = secrets.token_hex(3)


def commit(branch, path, content, start=False, user="dev"):
    body = {"content": base64.b64encode(content.encode()).decode(), "message": path, "branch": branch}
    if start:
        body = {"content": body["content"], "message": path, "branch": "main", "new_branch": branch}
    c, r = api(f"/repos/{REPO}/contents/{path}", user, "POST", body)
    assert c in (200, 201), c


def new_pr(name, broken=False):
    b = f"{name}-{run}"
    commit(b, ("broken-" if broken else "ok-") + b + ".txt", "x", start=True)
    c, p = api(f"/repos/{REPO}/pulls", "dev", "POST", {"head": b, "base": "main", "title": name})
    assert c == 201, c
    return b, p["number"], p["head"]["sha"]


def pr(n): return api(f"/repos/{REPO}/pulls/{n}")[1]


def statuses(sha):
    c, r = api(f"/repos/{REPO}/commits/{sha}/status")
    return {s["context"]: s["status"] for s in (r.get("statuses") or [])} if c == 200 else {}


def wait(fn, timeout=420, step=5):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(step)
    return None


def comments(n):
    c, r = api(f"/repos/{REPO}/issues/{n}/comments")
    return [x["body"] for x in r] if c == 200 else []


def approve(n, user="reviewer"): return api(f"/repos/{REPO}/pulls/{n}/reviews", user, "POST", {"event": "APPROVED"})


def result(label, ok, detail=""): show(label, ok, detail)


