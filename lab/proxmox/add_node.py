"""Upload static-node Zuul config to lab/zuul-config, enable the static connection, start the launcher.
Run on the Zuul VM from lab/:  NODE_HOST=<host>[,<host>...] python3 proxmox/add_node.py"""
import base64, os, pathlib, subprocess, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from lib import api
HERE = pathlib.Path(__file__).resolve().parent
hosts = os.environ["NODE_HOST"].split(",")
nodes = "".join(f"      - name: '{h}'\n        label: ubuntu-normal\n        username: zuul\n" for h in hosts)
files = {"zuul.d/nodes.yaml": (HERE/"zuul-node/nodes.yaml").read_text().replace("@NODES@\n", nodes),
         "zuul.d/jobs-node.yaml": (HERE/"zuul-node/jobs.yaml").read_text(),
         "zuul.d/projects.yaml": (HERE/"zuul-node/projects.yaml").read_text(),
         "playbooks/node-test.yaml": (HERE/"zuul-node/node-test.yaml").read_text()}
for path, text in files.items():
    c, r = api(f"/repos/lab/zuul-config/contents/{path}?ref=main")
    body = {"content": base64.b64encode(text.encode()).decode(), "message": f"node: {path}", "branch": "main"}
    if c == 200:
        body["sha"] = r["sha"]; c, r = api(f"/repos/lab/zuul-config/contents/{path}", "root", "PUT", body)
    else:
        c, r = api(f"/repos/lab/zuul-config/contents/{path}", "root", "POST", body)
    assert c in (200, 201), (path, c, r)
conf = HERE.parent / "etc" / "zuul.conf"
t = conf.read_text()
if "[connection static]" not in t:
    conf.write_text(t.replace("[database]", "[connection static]\ndriver=static\n\n[database]"))
env = dict(os.environ, EXECUTOR_IMAGE=os.environ.get("EXECUTOR_IMAGE", "zuul-forgejo-executor:dev"))
subprocess.run(["docker","compose","-f","compose.yaml","-f","proxmox/compose.node.yaml","up","-d","launcher"], cwd=HERE.parent, env=env, check=True)
print("node config uploaded; launcher started")
