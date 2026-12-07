"""Create repositories lab/lib and lab/app, their protection and webhooks, and the cross-repository Zuul config.
Run on the Zuul VM from lab/ after add_node.py:  python3 proxmox/add_crossrepo.py"""
import base64, json, pathlib, subprocess, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from lib import api
HERE = pathlib.Path(__file__).resolve().parent
CR = HERE / "crossrepo"
lab = json.load(open(HERE.parent / ".lab.json"))

def put(repo, path, text, msg):
    body = {"content": base64.b64encode(text.encode()).decode(), "message": msg, "branch": "main"}
    c, r = api(f"/repos/{repo}/contents/{path}?ref=main")
    if c == 200:
        body["sha"] = r["sha"]; c, r = api(f"/repos/{repo}/contents/{path}", "root", "PUT", body)
    else:
        c, r = api(f"/repos/{repo}/contents/{path}", "root", "POST", body)
    assert c in (200, 201), (repo, path, c, r)

for name in ("lib", "app"):
    repo = f"lab/{name}"
    api(f"/repos/{repo}", "root", "DELETE")
    c, r = api("/orgs/lab/repos", "root", "POST", {"name": name, "auto_init": True, "default_branch": "main"})
    assert c in (200, 201), (name, c)
    for u in ("dev", "reviewer", "bot"):
        api(f"/repos/{repo}/collaborators/{u}", "root", "PUT", {"permission": "write"})
    for f in sorted((CR / name).iterdir()):
        put(repo, f.name, f.read_text(), f"seed {f.name}")
    c, r = api(f"/repos/{repo}/hooks", "root", "POST", {
        "type": "forgejo", "active": True,
        "config": {"url": "http://web:9000/api/connection/forgejo/payload", "content_type": "json", "secret": lab["webhook"]},
        "events": ["push", "issue_comment", "pull_request", "pull_request_label", "pull_request_sync",
                   "pull_request_review_approved", "pull_request_review_rejected"]})
    assert c in (200, 201), c
    c, r = api(f"/repos/{repo}/branch_protections", "root", "POST", {
        "branch_name": "main", "required_approvals": 1, "dismiss_stale_approvals": True,
        "enable_status_check": True, "status_check_contexts": ["zuul/check"], "enable_push": False,
        "enable_merge_whitelist": True, "merge_whitelist_usernames": ["bot"], "block_on_rejected_reviews": True})
    assert c in (200, 201), c
put("lab/zuul-config", "zuul.d/cross.yaml", (CR / "zuul/cross.yaml").read_text(), "cross-repo jobs")
put("lab/zuul-config", "playbooks/cross-two-node.yaml", (CR / "zuul/cross-two-node.yaml").read_text(), "cross-repo playbook")
main = HERE.parent / "etc" / "main.yaml"
t = main.read_text()
if "lab/lib" not in t:
    main.write_text(t.replace("          - lab/demo\n", "          - lab/demo\n          - lab/lib\n          - lab/app\n"))
subprocess.run(["docker", "exec", "lab-scheduler-1", "zuul-scheduler", "full-reconfigure"], check=True)
print("cross-repo repositories and config ready")
