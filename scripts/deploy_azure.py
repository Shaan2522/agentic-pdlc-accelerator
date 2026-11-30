"""Deploy HVE Assurance to one Azure VM running Docker Compose (infra/main.bicep, infra/vm/*).

    python scripts/deploy_azure.py [--resource-group <existing rg>] [--validate-only] [--skip-image]

Idempotent; re-run it to ship a new image or new stack files. Steps:
  1. Uses an EXISTING resource group (sandbox accounts cannot create one); region = the group's region.
  2. Secrets: reuses the ones already in Key Vault (PostgreSQL / Neo4j only read their password on first
     start), otherwise generates them. Azure OpenAI / Groq keys come from .env.
  3. Entra app registration (single tenant) for oauth2-proxy; a new client secret each run.
  4. Bicep: preflight validation (catches policy denials), then the deployment.
  5. Builds the image locally with Docker and pushes it to the registry.
  6. Waits for cloud-init, installs the stack files via VM run-command and (re)starts hve-stack.service.
  7. Checks container health on the VM and the public HTTPS endpoint (expects a redirect to Entra login).

Secrets never appear on a command line or in output: Bicep gets them through a temporary parameters
file that is deleted afterwards, and the VM reads them from Key Vault with its managed identity.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INFRA = ROOT / "infra"
STATE_DIR = ROOT / ".workspace" / "azure-vm"          # gitignored: SSH key + non-secret outputs
AZ = shutil.which("az") or shutil.which("az.cmd")
DEFAULT_RG = "tpl-azure-aks--mazeazusrqn9-ovtu-sbx"
STACK_FILES = {  # repo file -> path on the VM
    "vm/docker-compose.yml": "/opt/hve/docker-compose.yml",
    "vm/Caddyfile": "/opt/hve/Caddyfile",
    "vm/fetch-secrets.sh": "/opt/hve/fetch-secrets.sh",
    "vm/deallocate.sh": "/opt/hve/deallocate.sh",
    "vm/hve-stack.service": "/etc/systemd/system/hve-stack.service",
    "vm/hve-autoshutdown.cron": "/etc/cron.d/hve-autoshutdown",
}


def step(msg: str) -> None:
    print(f"\n== {msg}", flush=True)


def az(*args: str, check: bool = True) -> str:
    if not AZ:
        sys.exit("Azure CLI (az) not found on PATH.")
    p = subprocess.run([AZ, *args], cwd=ROOT, text=True, encoding="utf-8", capture_output=True)
    if check and p.returncode != 0:
        err = "\n".join(l for l in (p.stderr or "").splitlines() if not l.startswith("WARNING"))
        sys.exit(f"az {' '.join(args[:3])} failed:\n{err.strip()}")
    return (p.stdout or "").strip()


def az_json(*args: str, check: bool = True):
    out = az(*args, "-o", "json", check=check)
    try:
        return json.loads(out) if out else None
    except json.JSONDecodeError:
        return None


def load_env() -> dict[str, str]:
    vals: dict[str, str] = {}
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def ssh_public_key() -> str:
    key = STATE_DIR / "id_ed25519"
    if not key.exists():
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "hve-assurance-vm", "-f", str(key)],
                       check=True)
    return key.with_suffix(".pub").read_text(encoding="utf-8").strip()


def kv_secret(kv: str, name: str) -> str | None:
    """Existing secret value, or None (vault or secret missing). Never printed."""
    p = subprocess.run([AZ, "keyvault", "secret", "show", "--vault-name", kv, "-n", name,
                        "--query", "value", "-o", "tsv"], cwd=ROOT, text=True, capture_output=True)
    return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else None


def ensure_entra_app(display: str, redirect: str) -> tuple[str, str]:
    apps = az_json("ad", "app", "list", "--display-name", display, "--query", "[].appId") or []
    if apps:
        app_id = apps[0]
        az("ad", "app", "update", "--id", app_id, "--web-redirect-uris", redirect,
           "--enable-id-token-issuance", "true")
    else:
        app_id = az("ad", "app", "create", "--display-name", display, "--sign-in-audience", "AzureADMyOrg",
                    "--web-redirect-uris", redirect, "--enable-id-token-issuance", "true",
                    "--query", "appId", "-o", "tsv")
    if not az("ad", "sp", "list", "--filter", f"appId eq '{app_id}'", "--query", "[].id", "-o", "tsv"):
        az("ad", "sp", "create", "--id", app_id, "-o", "none")
    secret = az("ad", "app", "credential", "reset", "--id", app_id, "--display-name", "oauth2-proxy",
                "--years", "1", "--query", "password", "-o", "tsv")
    return app_id, secret


def bicep(action: str, rg: str, params: dict) -> dict:
    body = {"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
            "contentVersion": "1.0.0.0", "parameters": {k: {"value": v} for k, v in params.items()}}
    fd, path = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(body, fh)
        res = az_json("deployment", "group", action, "-g", rg, "-n", "hve-vm",
                      "-f", str(INFRA / "main.bicep"), "-p", f"@{path}", "--query", "properties.outputs")
    finally:
        os.remove(path)
    return {k: v["value"] for k, v in (res or {}).items()}


def run_on_vm(rg: str, vm: str, script: str) -> str:
    fd, path = tempfile.mkstemp(suffix=".sh")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            # run-command executes the file with /bin/sh (dash); re-exec under bash
            fh.write('[ -z "$BASH_VERSION" ] && exec /bin/bash "$0" "$@"\n' + script)
        res = az_json("vm", "run-command", "invoke", "-g", rg, "-n", vm, "--command-id", "RunShellScript",
                      "--scripts", f"@{path}")
    finally:
        os.remove(path)
    return (res or {}).get("value", [{}])[0].get("message", "")


def build_and_push(acr: str, server: str, tag: str) -> str:
    image = f"{server}/hve-assurance:{tag}"
    docker = shutil.which("docker") or sys.exit("docker not found (Docker Desktop must be running).")
    for cmd in ([docker, "build", "--platform", "linux/amd64", "-t", image, "."],
                [AZ, "acr", "login", "-n", acr], [docker, "push", image]):
        if subprocess.run(cmd, cwd=ROOT).returncode != 0:
            sys.exit(f"failed: {' '.join(cmd[:2])}")
    return image


def install_script(env_file: str) -> str:
    parts = ["set -euo pipefail",
             "test -f /var/lib/hve-bootstrap-done || cloud-init status --wait >/dev/null || true",
             "test -f /var/lib/hve-bootstrap-done || { echo 'cloud-init bootstrap not finished'; exit 1; }",
             "mountpoint -q /data || { echo '/data is not mounted'; exit 1; }",
             "mkdir -p /opt/hve /data/postgres /data/neo4j /data/caddy /data/hve_workspace",
             "chown 10001:10001 /data/hve_workspace   # the app container runs as uid 10001 (Dockerfile)"]
    files = {**{dst: (INFRA / src).read_text(encoding="utf-8").replace("\r\n", "\n")
                for src, dst in STACK_FILES.items()}, "/opt/hve/hve.env": env_file}
    for dst, content in files.items():
        b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
        parts.append(f"echo '{b64}' | base64 -d > {dst}")
    parts += ["chmod 755 /opt/hve/*.sh", "chmod 644 /etc/cron.d/hve-autoshutdown /opt/hve/hve.env",
              "systemctl daemon-reload", "systemctl enable hve-stack.service >/dev/null 2>&1",
              "systemctl restart hve-stack.service",
              "echo STACK_RESTARTED"]
    return "\n".join(parts) + "\n"


HEALTH_SCRIPT = """\
cd /opt/hve
docker compose --env-file hve.env --env-file /run/hve/secrets.env ps --format '{{.Service}}: {{.State}} {{.Health}}'
docker compose --env-file hve.env --env-file /run/hve/secrets.env exec -T app \
  python -c "import urllib.request,json;print('APP_HEALTH', urllib.request.urlopen('http://127.0.0.1:8000/api/health').read().decode())" 2>&1 | tail -1
free -m | awk 'NR==2{print "MEM used/total MB:", $3"/"$2}'
"""


def check_public(fqdn: str) -> str:
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        r = opener.open(f"https://{fqdn}/", timeout=20)
        return f"HTTP {r.status} (expected a redirect to login)"
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location", "")
        return f"HTTP {e.code} -> {loc.split('?')[0]}"
    except Exception as e:  # noqa: BLE001
        return f"not reachable yet: {type(e).__name__}: {e}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--resource-group", default=DEFAULT_RG)
    ap.add_argument("--validate-only", action="store_true", help="preflight validation only, create nothing")
    ap.add_argument("--skip-image", action="store_true", help="reuse the image recorded by the last run")
    a = ap.parse_args()

    if az("account", "show", "--query", "state", "-o", "tsv", check=False) != "Enabled":
        sys.exit("Azure CLI is not logged in. Run `az login` first.")
    rg = a.resource_group
    rg_info = az_json("group", "show", "-n", rg, "--query", "{id:id, location:location}")
    location = rg_info["location"]
    suffix = hashlib.sha256(rg_info["id"].lower().encode()).hexdigest()[:8]
    fqdn = f"hve-{suffix}.{location}.cloudapp.azure.com"
    kv = f"hvekv{suffix}"
    tenant = az("account", "show", "--query", "tenantId", "-o", "tsv")
    env = load_env()
    print(f"Resource group {rg} ({location}); host {fqdn}")

    step("Secrets (reuse from Key Vault when present)")
    existing = {n: kv_secret(kv, n) for n in ("pg-password", "neo4j-password", "oauth2-cookie-secret")}
    print("  reused:", [n for n, v in existing.items() if v] or "none (first deployment)")
    params = {
        "location": location, "suffix": suffix, "sshPublicKey": ssh_public_key(),
        "pgPassword": existing["pg-password"] or secrets.token_urlsafe(24),
        "neo4jPassword": existing["neo4j-password"] or secrets.token_urlsafe(24),
        "oauth2CookieSecret": existing["oauth2-cookie-secret"] or secrets.token_hex(16),
        "azureOpenAiApiKey": env.get("AZURE_OPENAI_API_KEY", ""),
        "groqApiKey": env.get("GROQ_API_KEY", ""),
    }

    if a.validate_only:
        params["oauth2ClientSecret"] = "validate-only-placeholder"
        step("Preflight validation (no resources are created)")
        bicep("validate", rg, params)
        print("  validation passed")
        return

    step("Entra app registration for oauth2-proxy")
    client_id, client_secret = ensure_entra_app(f"hve-assurance-{suffix}", f"https://{fqdn}/oauth2/callback")
    params["oauth2ClientSecret"] = client_secret
    print(f"  client ID {client_id} (single tenant)")

    step("Preflight validation")
    bicep("validate", rg, params)
    step("Deploying infrastructure (VM, disks, network, Key Vault, registry, roles)")
    out = bicep("create", rg, params)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state_file = STATE_DIR / "deploy.json"
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}

    if a.skip_image and state.get("image"):
        image = state["image"]
    else:
        tag = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True).stdout.strip() or "latest"
        if subprocess.run(["git", "status", "--porcelain", "--", "src", "web", "data", "Dockerfile"],
                          cwd=ROOT, capture_output=True, text=True).stdout.strip():
            tag += "-dirty"
        step(f"Building and pushing image (tag {tag})")
        image = build_and_push(out["acrName"], out["acrLoginServer"], tag)
        state["image"] = image
        state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")

    hve_env = "\n".join([
        f"HVE_IMAGE={image}", f"HVE_FQDN={fqdn}", f"KV_NAME={out['kvName']}", f"ACR_NAME={out['acrName']}",
        f"TENANT_ID={tenant}", f"OAUTH2_CLIENT_ID={client_id}",
        f"HVE_LLM_PROVIDER={(env.get('HVE_LLM_PROVIDER') or 'offline').lower()}",
        f"AZURE_OPENAI_ENDPOINT={env.get('AZURE_OPENAI_ENDPOINT', '')}",
        f"AZURE_OPENAI_DEPLOYMENT={env.get('AZURE_OPENAI_DEPLOYMENT', '')}",
        f"AZURE_OPENAI_API_VERSION={env.get('AZURE_OPENAI_API_VERSION') or '2024-10-21'}",
        f"GROQ_MODEL={env.get('GROQ_MODEL') or 'openai/gpt-oss-120b'}",
    ]) + "\n"

    step("Installing the stack on the VM and starting it (first run pulls images; several minutes)")
    msg = run_on_vm(rg, out["vmName"], install_script(hve_env))
    if "STACK_RESTARTED" not in msg:
        sys.exit(f"stack install failed on the VM:\n{msg[-3000:]}")

    step("Health on the VM")
    for _ in range(30):
        msg = run_on_vm(rg, out["vmName"], HEALTH_SCRIPT)
        if "APP_HEALTH" in msg:
            break
        time.sleep(20)
    print("\n".join(l for l in msg.splitlines() if l.strip() and not l.startswith("[std")))

    step("Public endpoint")
    for _ in range(12):  # Let's Encrypt issuance can take a minute
        res = check_public(fqdn)
        if res.startswith("HTTP"):
            break
        time.sleep(15)
    print(f"  https://{fqdn}/ : {res}")

    state.update(resource_group=rg, vm=out["vmName"], url=f"https://{fqdn}", image=image,
                 key_vault=out["kvName"], registry=out["acrName"], entra_client_id=client_id)
    state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(f"\nDeployed: https://{fqdn}  (sign in with your Entra account)")
    print("Auto-shutdown: 22:00 IST daily (VM deallocates). Start again: "
          f"az vm start -g {rg} -n {out['vmName']}")


if __name__ == "__main__":
    main()
