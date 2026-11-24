# Azure deployment (one VM, Docker Compose)

HVE Assurance runs on Azure as the same Docker Compose stack as locally, on one Ubuntu VM. Microsoft Entra ID login sits in front of it.

```
Internet ──443/80──▶ Caddy (HTTPS, Let's Encrypt) ──▶ oauth2-proxy (Entra ID login) ──▶ app :8000
                                                                                         ├─▶ PostgreSQL 16
                                                                                         └─▶ Neo4j 5
```

## Deploy

Prerequisites:
- Azure CLI, signed in with `az login`.
- Docker Desktop running. The image is built locally and pushed to the registry.
- `ssh-keygen`, which comes with Git for Windows.

```bash
python scripts/deploy_azure.py --validate-only   # preflight + policy check, creates nothing
python scripts/deploy_azure.py                   # deploy or update: build + push image, install stack, health checks
python scripts/deploy_azure.py --skip-image      # same, reusing the last pushed image
```

The script is idempotent; re-run it to ship a new version. It does the following:

1. **Resource group.** It deploys into an **existing** resource group (`--resource-group`, which defaults to the capstone sandbox group). The sandbox account cannot create resource groups.
2. **Region and names.** The region is the group's region. Names and the DNS label carry a suffix derived from the group's ID.
3. **Secrets.** It reuses the secrets already in Key Vault. PostgreSQL and Neo4j read their passwords only on first start, so these must stay stable. Missing secrets are generated. The Azure OpenAI and Groq keys come from `.env`.
4. **Entra app registration.** It creates or updates a single-tenant app registration whose redirect URI is `https://<host>/oauth2/callback`. Every run rotates its client secret.
5. **Infrastructure.** It runs Bicep preflight validation, then deploys `infra/main.bicep`.
6. **Image.** `docker build`, then `docker push` to the registry. The tag is the git short SHA, with `-dirty` added when there are uncommitted changes.
7. **Stack.** It installs the stack files from `infra/vm/` through `az vm run-command`, then restarts `hve-stack.service`.
8. **Checks.** It checks container health on the VM. It then checks that the public URL redirects to the Entra login.

Secrets never appear on a command line or in the output. Bicep receives them through a temporary parameters file, which is deleted afterwards. The VM reads them from Key Vault.

## Demo day (`scripts/azure_demo.py`)

```bash
python scripts/azure_demo.py start                     # start the VM after the nightly shutdown, wait until healthy
python scripts/azure_demo.py status                    # power state, health, projects
python scripts/azure_demo.py new-project DEMO-2        # fresh empty project on the KYC sample (pick it in the Project dropdown)
python scripts/azure_demo.py simulate DEMO-1 [--leave-out docs/support-macros.md]   # SIMULATED HVE Core run for CR-002 on the VM
```

The site has no "new project" button, and the simulator has to run inside the app container. This script does both through `az vm run-command`; each call takes 20 to 60 seconds.

## What gets created (`infra/main.bicep`)

| Resource | Notes |
|---|---|
| VM `Standard_B2as_v2` (2 vCPU, 8 GB), Ubuntu 24.04 | It is the only 8 GB size the sandbox policy allows. It uses about 1.7 GB with the full stack. |
| OS disk + **data disk** (32 GB each, Standard SSD) | The data disk is mounted at `/data`. PostgreSQL, Neo4j and the Caddy certificates live there, so the data survives restarts and deallocation. |
| NSG | It allows inbound traffic **only on 80 and 443**; 80 is needed for the Let's Encrypt challenge. Everything else from the Internet is denied, including SSH. |
| Static public IP + DNS label | `hve-<suffix>.<region>.cloudapp.azure.com` |
| Key Vault (RBAC) | Holds `pg-password`, `neo4j-password`, `oauth2-client-secret`, `oauth2-cookie-secret`, `azure-openai-api-key` and `groq-api-key`. |
| Container registry (Basic) | Holds `hve-assurance:<tag>`. |
| VM managed identity | It holds `AcrPull` on the registry, `Key Vault Secrets User` on the vault, and `Virtual Machine Contributor` on **this VM only** (used for auto-shutdown). |

## On the VM

- **Bootstrap.** `infra/cloud-init.yaml` runs at first boot only. It installs Docker, the Compose plugin and the Azure CLI, and formats and mounts the data disk.
- **Install location.** The files in `infra/vm/` are installed to `/opt/hve`.
  - `hve-stack.service` runs `fetch-secrets.sh` and then `docker compose up`.
  - `fetch-secrets.sh` signs in with the managed identity and reads the secrets into `/run/hve/secrets.env`. That file is in RAM-only tmpfs, owned by root and mode 0600. The script also logs Docker in to the registry.
  - `/opt/hve/hve.env` holds only non-secret settings: image, host name, tenant, client ID and model settings.
  - **Nothing secret is written to disk.** The values do exist in the containers' environment while they run.
- **Auto-shutdown.** `/etc/cron.d/hve-autoshutdown` runs `deallocate.sh` every day at **22:00 IST** (16:30 UTC). Deallocation stops compute billing.
  - The portal's auto-shutdown (`Microsoft.DevTestLab/schedules`) is blocked by the sandbox policy, so the VM deallocates itself.
  - Start it again with `az vm start -g <rg> -n hve-vm-<suffix>`. The stack starts on boot.
- **Administration.** Use `az vm run-command invoke -g <rg> -n <vm> --command-id RunShellScript --scripts "..."`. For example:

  ```bash
  cd /opt/hve && docker compose --env-file hve.env --env-file /run/hve/secrets.env ps
  ```

  An SSH key exists (`.workspace/azure-vm/id_ed25519`, gitignored), but port 22 is closed.

## Sandbox constraints that shaped this design

The capstone sandbox policy allows only these resources, and only in `southindia`:
- B-series VMs (B2ms is not on the list), AKS and a registry;
- standard storage;
- Key Vault;
- networking;
- Azure SQL Basic.

It blocks Container Apps, Azure Database for PostgreSQL and DevTestLab schedules. A first design on Container Apps with PostgreSQL Flexible Server was therefore dropped.

## Cost (South India retail prices, USD, 2026-11)

| Item | 24/7 | With nightly shutdown (~12 h/day) |
|---|---|---|
| VM B2as_v2 ($0.106/h) | $77 | $39 |
| 2 × Standard SSD E4 | $5.6 | $5.6 |
| Static public IP | $3.7 | $3.7 |
| Registry Basic | $5.0 | $5.0 |
| **Total** | **≈ $92** | **≈ $54** |

## Limits

- **One VM.** There is no high availability, and the stack is down while the VM is deallocated.
- **Temporary results.** Evaluation results and HVE handoff workspaces live inside the app container and are lost when the container is recreated, as in local Docker. On the Evaluation page, click "Run offline evaluation" for each dataset after a redeploy.
- **Sign-in.** Any account in the tenant can sign in. There are no app-level roles.
