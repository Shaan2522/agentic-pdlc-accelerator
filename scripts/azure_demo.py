"""Demo-day helpers for the Azure deployment (infra/README.md). Run from the project folder.

    python scripts/azure_demo.py start                       # start the VM after the nightly shutdown, wait until healthy
    python scripts/azure_demo.py status                      # VM power state + app health + projects
    python scripts/azure_demo.py new-project DEMO-1          # fresh, empty project on the KYC sample
    python scripts/azure_demo.py simulate DEMO-1 [--leave-out docs/support-macros.md]
                                                             # SIMULATED HVE Core run for CR-002 inside the app container

Everything runs through `az vm run-command` (no SSH, no secrets printed); each call takes 20-60 s.
`simulate` is the Azure equivalent of the "Demo only" command shown in the Handoff panel.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deploy_azure as dz  # noqa: E402

STATE = dz.STATE_DIR / "deploy.json"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,40}$")
DC = "cd /opt/hve && docker compose --env-file hve.env --env-file /run/hve/secrets.env"


def _target() -> tuple[str, str]:
    if not STATE.exists():
        sys.exit("No deployment recorded (.workspace/azure-vm/deploy.json). Run scripts/deploy_azure.py first.")
    s = json.loads(STATE.read_text(encoding="utf-8"))
    return s.get("resource_group", dz.DEFAULT_RG), s["vm"]


def _in_app(py: str) -> str:
    """Run a Python snippet inside the app container (talks to the API on localhost:8000)."""
    rg, vm = _target()
    out = dz.run_on_vm(rg, vm, f"{DC} exec -T app python - <<'PYEOF'\n{py}\nPYEOF\n")
    stdout, _, stderr = out.split("[stdout]", 1)[-1].partition("[stderr]")
    return (stdout.strip() + ("\n" + stderr.strip() if stderr.strip() else "")).strip()


API = """import json, urllib.request
def api(path, body=None):
    req = urllib.request.Request("http://127.0.0.1:8000" + path, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return r.status, json.loads(r.read() or "null")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:300]
"""


def status() -> None:
    rg, vm = _target()
    power = dz.az("vm", "get-instance-view", "-g", rg, "-n", vm, "--query",
                  "instanceView.statuses[?starts_with(code,'PowerState/')].displayStatus | [0]", "-o", "tsv")
    print(f"VM {vm}: {power}")
    if power != "VM running":
        return
    print(_in_app(API + """
s, h = api("/api/health"); print("health:", h.get("status"), "| db", h.get("database_backend"), "| graph", h.get("graph_backend"), "| providers", h.get("available_providers"))
s, ps = api("/api/projects"); print("projects:", [p["id"] for p in ps])
"""))


def start() -> None:
    rg, vm = _target()
    print(f"Starting {vm} (the stack starts on boot; allow 3-5 minutes) ...")
    dz.az("vm", "start", "-g", rg, "-n", vm)
    for _ in range(30):
        out = _in_app(API + 's, h = api("/api/health"); print("HEALTH", h.get("status"), h.get("graph_ok"))')
        if "HEALTH ok True" in out:
            print("App healthy.")
            return status()
        print("  waiting for the stack ...")
        time.sleep(15)
    sys.exit("Stack not healthy yet; check `python scripts/azure_demo.py status`.")


def new_project(pid: str) -> None:
    if not ID_RE.match(pid):
        sys.exit("Project ID: letters, digits, - and _ only.")
    print(_in_app(API + f"""
s, b = api("/api/projects", {{"id": "{pid}", "name": "KYC document upload (demo {pid})", "dataset_path": "data/kyc_poc"}})
print("create {pid}:", s, "" if s == 201 else b)
"""))
    print(f"Select '{pid}' in the Project dropdown (top left), then click Run ingestion.")


def simulate(pid: str, cr: str, leave_out: list[str]) -> None:
    if not ID_RE.match(pid) or not ID_RE.match(cr) or any(not re.match(r"^[\w./-]+$", p) for p in leave_out):
        sys.exit("invalid argument")
    lo = " ".join(f"--leave-out {p}" for p in leave_out)
    print(f"*** SIMULATED HVE Core run for {cr} in project {pid} ***")
    print(_in_app(API + f"""
import subprocess
s, h = api("/api/projects/{pid}/change-requests/{cr}/handoff")
if s != 200 or not isinstance(h, dict):
    print("No handoff yet: click 'Hand off to HVE Core' on {cr} first." + ("" if s == 200 else f" (API {{s}}: {{h}})"))
else:
    p = subprocess.run("python scripts/hve_core_simulator.py --workspace " + h["workspace"] + " --cr {cr} {lo}",
                       shell=True, capture_output=True, text=True)
    print((p.stdout + p.stderr).strip()[-1500:])
"""))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("start")
    sub.add_parser("status")
    p = sub.add_parser("new-project")
    p.add_argument("project_id")
    p = sub.add_parser("simulate")
    p.add_argument("project_id")
    p.add_argument("--cr", default="CR-002")
    p.add_argument("--leave-out", action="append", default=[])
    a = ap.parse_args()
    if a.cmd == "start":
        start()
    elif a.cmd == "status":
        status()
    elif a.cmd == "new-project":
        new_project(a.project_id)
    else:
        simulate(a.project_id, a.cr, a.leave_out)


if __name__ == "__main__":
    main()
