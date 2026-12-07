"""Bring up the lab: Forgejo, ZooKeeper, a database, then Zuul with the Forgejo driver.

Creates synthetic repositories, webhooks, branch protection and Zuul
configuration. Secrets are written to lab/etc (git-ignored) and never printed.
"""
import base64, json, os, secrets, subprocess, time, pathlib
from lib import api, T, show

HERE = pathlib.Path(__file__).parent
ETC = HERE / "etc"
SECRET_FILE = HERE / ".lab.json"


def sh(*a, check=True):
    return subprocess.run(a, cwd=HERE, check=check, capture_output=True, text=True)


def compose(*a):
    return sh("docker", "compose", "-f", "compose.yaml", *a)


def put_file(repo, path, content, branch="main", user="root"):
    body = {"content": base64.b64encode(content.encode()).decode(), "message": f"add {path}", "branch": branch}
    c, r = api(f"/repos/{repo}/contents/{path}", user, "POST", body)
    assert c in (200, 201), (path, c, r)


def main():
    lab = json.load(open(SECRET_FILE)) if SECRET_FILE.exists() else {"webhook": secrets.token_urlsafe(16)}
    json.dump(lab, open(SECRET_FILE, "w"))
    compose("up", "-d", "forgejo", "zk", "mysql")
    for _ in range(60):
        try:
            if api("/version")[0] == 200: break
        except Exception:
            pass
        time.sleep(2)
    for repo in ("lab/demo", "lab/zuul-config"):
        api(f"/repos/{repo}", "root", "DELETE")
    api("/orgs", "root", "POST", {"username": "lab"})
    for name in ("demo", "zuul-config"):
        c, r = api("/orgs/lab/repos", "root", "POST", {"name": name, "auto_init": True, "default_branch": "main"})
        assert c in (200, 201), (name, c)
        for u in ("dev", "reviewer", "bot"):
            api(f"/repos/lab/{name}/collaborators/{u}", "root", "PUT", {"permission": "write"})
    # Zuul configuration repository (trusted)
    for p in sorted((HERE / "zuul-config").rglob("*")):
        if p.is_file() and not p.name.endswith(".tmpl"):
            put_file("lab/zuul-config", str(p.relative_to(HERE / "zuul-config")), p.read_text())
    # Webhooks to zuul-web, inside the Docker network only
    for repo in ("lab/demo", "lab/zuul-config"):
        c, r = api(f"/repos/{repo}/hooks", "root", "POST", {
            "type": "forgejo", "active": True,
            "config": {"url": "http://web:9000/api/connection/forgejo/payload", "content_type": "json",
                       "secret": lab["webhook"]},
            "events": ["push", "issue_comment", "pull_request", "pull_request_label", "pull_request_sync",
                       "pull_request_review_approved", "pull_request_review_rejected"]})
        assert c in (200, 201), (repo, c)
    # Protection on demo/main: review, Zuul's status, only the bot may merge
    c, r = api("/repos/lab/demo/branch_protections", "root", "POST", {
        "branch_name": "main", "required_approvals": 1, "dismiss_stale_approvals": True,
        "enable_status_check": True, "status_check_contexts": ["zuul/check"], "enable_push": False,
        "enable_merge_whitelist": True, "merge_whitelist_usernames": ["bot"], "block_on_rejected_reviews": True})
    assert c in (200, 201), c
    ETC.mkdir(exist_ok=True)
    (ETC / "zuul.conf").write_text(f"""[zookeeper]
hosts=zk:2281
tls_cert=/var/certs/certs/client.pem
tls_key=/var/certs/keys/clientkey.pem
tls_ca=/var/certs/certs/cacert.pem

[keystore]
password=secret

[scheduler]
tenant_config=/etc/zuul/main.yaml
log_config=/etc/zuul/logging.conf

[connection forgejo]
driver=forgejo
server=forgejo
baseurl=http://forgejo:3000
api_user=bot
api_token={T['bot']}
webhook_secret={lab['webhook']}

[database]
dburi=mariadb+pymysql://zuul:%(ZUUL_MYSQL_PASSWORD)s@mysql/zuul

[web]
listen_address=0.0.0.0
port=9000
root=http://localhost:9000

[executor]
default_username=root
private_key_file=/var/ssh/id_rsa
""")
    (ETC / "logging.conf").write_text((HERE / "etc.logging.conf").read_text())
    (ETC / "main.yaml").write_text((HERE / "zuul-config" / "main.yaml.tmpl").read_text())
    os.chmod(ETC / "zuul.conf", 0o600)
    compose("up", "-d", "scheduler", "web", "executor")
    print("lab is up; Zuul web http://localhost:9000, Forgejo http://localhost:3000")


main()
