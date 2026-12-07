"""Create repository lab/slow (a 45 second job) and its Zuul config. Run on the Zuul VM from lab/."""
import base64, json, pathlib, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from lib import api
HERE = pathlib.Path(__file__).resolve().parent
lab = json.load(open(HERE.parent / ".lab.json"))

def put(repo, path, text):
    body = {"content": base64.b64encode(text.encode()).decode(), "message": path, "branch": "main"}
    c, r = api(f"/repos/{repo}/contents/{path}?ref=main")
    if c == 200:
        body["sha"] = r["sha"]; c, r = api(f"/repos/{repo}/contents/{path}", "root", "PUT", body)
    else:
        c, r = api(f"/repos/{repo}/contents/{path}", "root", "POST", body)
    assert c in (200, 201), (path, c, r)

api("/repos/lab/slow", "root", "DELETE")
c, r = api("/orgs/lab/repos", "root", "POST", {"name": "slow", "auto_init": True, "default_branch": "main"})
assert c in (200, 201), c
for u in ("dev", "reviewer", "bot"):
    api("/repos/lab/slow/collaborators/" + u, "root", "PUT", {"permission": "write"})
c, r = api("/repos/lab/slow/hooks", "root", "POST", {"type": "forgejo", "active": True,
    "config": {"url": "http://web:9000/api/connection/forgejo/payload", "content_type": "json", "secret": lab["webhook"]},
    "events": ["push", "issue_comment", "pull_request", "pull_request_label", "pull_request_sync",
               "pull_request_review_approved", "pull_request_review_rejected"]})
assert c in (200, 201), c
c, r = api("/repos/lab/slow/branch_protections", "root", "POST", {
    "branch_name": "main", "required_approvals": 1, "dismiss_stale_approvals": True,
    "enable_status_check": True, "status_check_contexts": ["zuul/check"], "enable_push": False,
    "enable_merge_whitelist": True, "merge_whitelist_usernames": ["bot"], "block_on_rejected_reviews": True})
assert c in (200, 201), c
put("lab/zuul-config", "zuul.d/slow.yaml", (HERE / "slow/slow.yaml").read_text())
put("lab/zuul-config", "playbooks/slow-test.yaml", (HERE / "slow/slow-test.yaml").read_text())
main = HERE.parent / "etc" / "main.yaml"
t = main.read_text()
if "lab/slow" not in t:
    main.write_text(t.rstrip("\n") + "\n          - lab/slow\n")
subprocess.run(["docker", "exec", "lab-scheduler-1", "zuul-scheduler", "full-reconfigure"], check=True)
print("lab/slow ready")
