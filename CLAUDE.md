# HVE Assurance — project guide for Claude

HVE Assurance is an assurance layer that sits on top of Microsoft HVE Core. It connects source-backed requirements to HVE RPI tasks, code, tests, and approvals, and analyses the impact of requirement changes. It does **not** implement production code: HVE Core does that.

- Spec: [docs/spec.md](docs/spec.md). Code comments cite its § / Feature numbers.
- Plan: build steps 1–10, vertical slice first (mirrored in the README); steps 11–18 were added later (agents, HVE orchestrator, held-out evaluation, Azure deployment). Full overview: [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md).
- HVE artifact formats: [docs/hve-format.md](docs/hve-format.md).

## Architecture
- **Never use Streamlit.** The UI is a React SPA (`web/`: Vite + TypeScript) on a FastAPI backend (`src/hve_assurance/api/`).
- **PostgreSQL** is the system of record (`src/hve_assurance/db/`, Alembic migrations). It holds:
  - requirement versions;
  - trace links;
  - findings;
  - approvals;
  - the audit log.
- **The graph store** (in-memory, Neo4j from step 7) is a projection rebuilt from Postgres, used for traversal and impact.
- **Every feature step adds its own API endpoints and React page.** Every human action (approve, confirm or reject a link) is written to the audit log.
- **UI design system:** [design-system/hve-assurance/MASTER.md](design-system/hve-assurance/MASTER.md).
  - It was generated with the UI UX Pro Max skill (nextlevelbuilder/ui-ux-pro-max-skill @ 2de1134). Read it before building any page.
  - Tokens live in `web/src/index.css` (`@theme`): primary, secondary, accent, muted, border, and so on. Never hard-code hex values in components.
  - Phosphor SVG icons only (`@phosphor-icons/react`). No emoji or Unicode glyphs as icons.
  - Status always shows as icon plus text, never colour alone.
  - Keep visible focus rings and respect `prefers-reduced-motion`.
  - No horizontal scroll at 375px.
  - Fonts are Lexend (headings) and Source Sans 3 (body), self-hosted via `@fontsource-variable`.
- **LLM providers:** `offline` (generic rules), `groq` (`GROQ_API_KEY`, default model `openai/gpt-oss-120b`) and `azure`.
  - Azure accepts the classic endpoint (`AzureOpenAI` + API version) and the v1 endpoint ending in `/openai/v1` (standard `OpenAI` client). `hve-assurance llm-check --provider azure|groq` checks DNS, auth, `json_schema` and tool calling without printing secrets.
  - Groq and Azure share `ai/openai_compat.py`. The fallback chain is: strict `json_schema`, then JSON mode, then one validation retry, then a warning and an empty result.
  - LLM output is always verified by `ai/extraction.py` and `ai/linking.py`.

## Trust model
**AI proposes, deterministic evidence verifies, humans approve.**

## Agents (`src/hve_assurance/agents/`)
- `runtime.py` is a bounded tool loop. Tools are read-only, and the final `submit` is pydantic-validated. `LLMBrain` (Groq/Azure tool calling, cached per turn) and `ScriptedBrain` (deterministic offline policy) drive the same tools.
- Tool parameter schemas are pydantic's own (`tool_schema`), not the all-required strict form: Groq validates tool arguments server-side and rejects missing fields. A provider rejection is fed back to the model.
- Agent output never bypasses verification. The requirements analyst submits passages only; `integrate()` runs them through `ai/extraction.py`, which reads IDs and criteria from the source.
- The trace investigator (`trace_investigator.py`) assesses proposed links, drafts tests for untested source criteria and reviews orphan tests. `review()` verifies its citations and draft-test checks. Its proposals live in `agent_proposals` and never change a link or the repository. With an LLM it runs one short conversation per item.
- The impact analyst (`impact_analyst.py`) runs after `analyse_impact` for every change request. It proposes affected files outside the graph, each with a citation that `review()` verifies. These become `possible` items with `origin="agent"` (`impact_items.origin`, migration 0006). It never removes or re-categorises deterministic items. Ground-truth impact entries with `outside_graph: true` are reachable only by the agent; `tests/test_change.py` scores the deterministic analysis without them.
- Runs are stored in `agent_runs` (one row per run, full trace) and listed at `/api/projects/{id}/agent-runs` and on the Agent runs page.

## HVE orchestrator (`hve_orchestrator.py`, `api/handoff_service.py`)
- Deterministic, no LLM. It hands the change package to HVE Core, follows the RPI artifacts that reference the CR ID, re-ingests, and checks the definition of done (`hve_handoffs`, migration 0008). It never implements, approves or clears evidence.
- The closure check API (`POST …/handoff/check`) returns 202 and runs in a background thread (`api/jobs.py`); the UI polls `check_running`. Only one ingestion, change request, handoff or closure check runs per project at a time (409 otherwise).
- Handoff file: `.copilot-tracking/handoff/YYYY-MM-DD/<cr>-change-package.{md,json}` (ignored by the RPI parser and the code scanner).
- Projects on the bundled sample get a git clone under `build/hve_workspace/<project>-<id>` (`HVE_WORKSPACE_DIR`), which becomes `project.repo_path`. Never hand off into `data/` or `build/kyc_poc_repo`.
- HVE Core itself is **simulated** by `scripts/hve_core_simulator.py` with the prepared set in `data/kyc_poc/hve_simulation/CR-002/`. Keep it labelled as a simulation everywhere.
- CLI: `hve-assurance handoff <CR> --actor <name>` and `hve-assurance closure-check <CR> --actor <name>` (exit 0 only when closed).
- Never edit `data/kyc_poc/brd/KYC_BRD_v1.md` to "fix" the source-outdated advisory: v1 is the baseline of every demo and the evaluation.
- A stale link can be **rejected** by a person (it no longer applies) but never confirmed. An older approval stops counting as stale once the current content hash is approved.

## Invariants (never break these)
1. **Never auto-approve AI-proposed items.** Extracted requirements and generated ACs start as `proposed-for-review`. Only an explicit human action sets `approved`.
2. **Never overwrite requirement history.** Edits and change requests create a new `RequirementVersion` (graph key `REQ-xxx@vN`). Older versions are kept and marked `superseded`.
3. **Semantic links always start as `proposed`.** Only a human makes a link `confirmed`. Only deterministic evidence (an exact ID or an execution result) makes it `verified`.
4. **Test pass/fail comes only from JUnit XML**, never from an LLM or from test names.
5. **Staleness comes only from the content hash** (`hashing.requirement_hash`: statement + ACs, whitespace-normalized; metadata excluded).
6. **Never invent missing values.** A parser stores the field as missing and emits a warning.
7. The OfflineProvider uses generic rules only. It must not contain the literals `REQ-` or `kyc`; a test enforces this.

## IDs
- An explicit BRD ID such as `REQ-014` / `AC-014-01` is kept as-is.
- A derived or AI-proposed requirement gets `REQ-X-<hash8>` of (doc | section | line span).
- A generated AC gets `AC-<req>-G<hash8>`.
- Never derive an ID from extraction order.

## HVE RPI artifacts (hve-core @ cfbba35)
```
.copilot-tracking/research/YYYY-MM-DD/<slug>-research.md
.copilot-tracking/plans/YYYY-MM-DD/<slug>-plan.md
.copilot-tracking/changes/YYYY-MM-DD/<slug>-changes.md
.copilot-tracking/reviews/logs/YYYY-MM-DD/<slug>-review.md
```
Markers: `<!-- rpi:phase id=P01 -->`, `<!-- rpi:task id=P01-T01 -->`, `<!-- rpi:review id=RV-001 -->`.

## Commands
- Environment: `.venv` (Python 3.14). Use `./.venv/Scripts/python -m pip install -e .[dev]`.
- Tests: `./.venv/Scripts/python -m pytest`. Only `tests/` is collected. `data/` holds a deliberately failing sample test and is excluded.
- Sample git repo: `python scripts/build_sample_repo.py` copies `data/kyc_poc/repo` to `build/kyc_poc_repo` (gitignored), runs `git init` there, replays the commits in `data/<dataset>/sample_repo.json`, and regenerates JUnit XML. `--dataset data/<name>` builds another dataset; `--all` builds every one. Never create a `.git` inside `data/`.
  - `--update-data-junit` copies the fresh `junit.xml` back into `data/kyc_poc/repo/test-results/`. Do this after changing the sample tests.
  - The demo prefers `build/kyc_poc_repo`, which has git evidence, and falls back to `data/kyc_poc/repo`. Without git, file links stay at most `confirmed`.
- **Change requests** (`data/<dataset>/change_requests/*.md`; see `ingest/cr_parser.py` for the format):
  - Applying one appends a version (the old one becomes `superseded`), runs `assurance/impact.py`, carries links to the new version (stale where the change invalidates them, storing the evidence content hash), and stores the HVE change package.
  - A stale link clears **only** when its evidence's content hash changes (`repository.persist_links`).
  - Re-ingesting an outdated BRD never undoes a change-request version (`RequirementSync`).
  - `data/kyc_poc/decisions.json` holds **scripted human decisions for the CLI demo only**. The system never approves anything itself.
- The sample repo has **seeded defects** that must stay in place:
  - the failing test `test_infected_document_never_stored`;
  - the orphan test `test_filename_sanitized`;
  - no tests for AC-018-01 and AC-018-02;
  - the frontend accepts `.jpg`;
  - OpenAPI declares 10 MB.

  These are recorded in `ground_truth.json`.
- **Neo4j:** `docker compose --env-file <empty file> up -d neo4j` serves bolt://localhost:7687 with the dev login neo4j/hveassurance. These are also the config defaults.
  - Compose reads `.env` and fails if it holds non-KEY=VALUE lines, so keep `.env` clean or pass an empty `--env-file`.
  - `HVE_GRAPH_BACKEND=neo4j` makes the API push each project's projection to Neo4j after every write. The namespace is the project ID: `uid = "<project>::<key>"`.
  - `/graph` then reads from Neo4j. Postgres stays authoritative, and a Neo4j outage never fails a write.
  - CLI: `hve-assurance demo --backend neo4j` (namespace `cli-demo`).
  - The contract suite runs on both backends; it uses the namespace `contract-test`.
- **Database:**
  - `DATABASE_URL` (in `.env`) is the PostgreSQL system of record. `HVE_DATABASE_URL` overrides it.
  - With neither set, the fallback is `sqlite:///.workspace/hve_assurance.db`. The UI header shows which database is in use.
  - Migrations: `hve-assurance db-upgrade`; the API also auto-migrates on startup.
  - Each acceptance-criterion row stores its own `src_document` (migration 0007, with a backfill). After a change request, unchanged criteria still point into the BRD while the version points at the CR document.
  - New migration: change `db/models.py`, autogenerate with Alembic, then **review it**. Autogenerate emits a bare `Text()` inside `JSONB(astext_type=...)`, which must become `sa.Text()`.
- **API:** `hve-assurance serve` serves http://127.0.0.1:8000, with docs at `/docs`. It also serves the built React app from `web/dist`.
- **Web (dev):**
  - `cd web && npm run dev` serves http://localhost:5173 and proxies `/api` to :8000.
  - After any API schema change, run `hve-assurance openapi && (cd web && npm run gen:api)`.
  - `npm run build` typechecks and bundles.
  - TypeScript is pinned to 5.9.3, because openapi-typescript needs the TS 5 compiler API.
- **API tests** run on SQLite. They also run on PostgreSQL when `TEST_DATABASE_URL` connects; that database is wiped.

## Evaluation, end-to-end and Docker
- **Evaluation:** `python eval/evaluate.py --llm offline|groq|azure`, or `hve-assurance evaluate`.
  - Metric definitions are in [docs/metrics.md](docs/metrics.md); change them only deliberately.
  - `tests/test_evaluation.py` fails if the offline baseline misses any spec §12 target on `data/kyc_poc`.
  - The manual time baseline is **not measured**. Never fabricate it.
  - **Held-out datasets** (`_meta.held_out: true`) are authored blind and frozen before the first run. Protocol: docs/metrics.md.
    - `data/rx_refill_holdout` was frozen in `646607f`; step 16 fixed what it exposed, so it is no longer held-out evidence.
    - `data/library_holdout2` was frozen in `3e52c0f`, after step 16. It is the current held-out dataset.
    - Never tune code, prompts or the OfflineProvider to it, and never read its ground truth while designing a fix.
    - Never edit its ground truth to match system output. Only a factual error against its own files may be corrected, and each correction is listed in `_meta.corrections`.
    - `eval/holdout/<dataset>/first-run-<provider>.json` are the held-out scores. Never overwrite or delete them; `--record-first-run` refuses to. Later runs after fixes are reported as "after fixes".
    - Results go to `eval/results/<dataset>/` (gitignored). The Evaluation page (`/api/evaluation`) shows both datasets.
- **Browser and accessibility checks:** `python scripts/e2e/run_all.py --base <url>`.
  - It needs Edge or Chrome and `web/node_modules/axe-core`.
  - It must report PASS: 0 axe violations in light and dark mode, no glyph icons, no overflow at 375px.
- **Full stack:** `docker compose --env-file <clean env> up -d --build` serves the app on :8080, with PostgreSQL on :5433 and Neo4j on :7687.
  - PostgreSQL API tests: `TEST_DATABASE_URL=postgresql+psycopg://hve:change-me@localhost:5433/hve_assurance_test`.
- **`HVE_ROOT`** sets the project root for non-editable installs. The Docker image sets it to `/app`.

## Azure deployment (step 18; [infra/README.md](infra/README.md))
- **Stack.** One VM (`Standard_B2as_v2`) runs the compose stack from `infra/vm/`: Caddy (HTTPS) → oauth2-proxy (Entra login) → app, PostgreSQL and Neo4j. Defined in `infra/main.bicep`.
- **Deploy or update:** `python scripts/deploy_azure.py` (`--validate-only`, `--skip-image`). It deploys into the **existing** sandbox resource group. The account cannot create resource groups, and the policy blocks Container Apps, Azure Database for PostgreSQL and DevTestLab auto-shutdown.
- **Secrets.** They live only in Key Vault. The VM reads them with its managed identity into `/run/hve/secrets.env` (tmpfs). Never write secrets to `hve.env`, cloud-init, Bicep outputs, run-command scripts or console output.
  - PostgreSQL and Neo4j passwords must stay stable once the data disk is initialised. The deploy script reuses them from Key Vault.
- **Networking.** The NSG allows only 80 and 443. Administer the VM with `az vm run-command`; never open port 22.
- **HVE workspaces persist.** The app container bind-mounts `/data/hve_workspace` (owned by uid 10001) at `/app/build/hve_workspace`; projects point at their clone there (`project.repo_path`), so a redeploy must not lose it.
- **Nightly shutdown.** The VM deallocates itself at 22:00 IST via cron and its managed identity (Virtual Machine Contributor on itself only).
- **First-boot setup.** `customData` (`infra/cloud-init.yaml`) cannot change on an existing VM. Put stack changes in `infra/vm/`, which the deploy script installs on every run.
- **Run-command uses `/bin/sh`.** `run_on_vm` therefore re-executes the script under bash.

## Workflow rules
- **Run pytest before every commit.** Commit only when it is green.
- **After every step, also verify the real app works end-to-end**: run the CLI (`hve-assurance demo`) and, once they exist, the UI and eval script. Inspect the outputs, not only the exit code. Report anything that broke.
- Implement one build step at a time. Commit as `step N: <name>`. Stop for user confirmation between steps.
