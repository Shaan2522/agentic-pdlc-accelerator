# HVE Assurance

**HVE Assurance** answers four questions about each requirement:
- why a requirement exists;
- what proves it is done;
- what a change to it affects;
- what to hand to HVE Core next.

It is an assurance layer on top of [Microsoft HVE Core](https://github.com/microsoft/hve-core) that:
- connects source-backed requirements to HVE Core's RPI tasks, code, tests and approvals;
- analyses what a requirement change affects;
- generates a structured change package for HVE Core.

HVE Core performs the engineering change. HVE Assurance explains why the change is needed, what it affects, what evidence is missing, and whether the result satisfies the requirement.

> **Trust model: AI proposes, deterministic evidence verifies, humans approve.**

## What it does (spec §6)

| Area | Behaviour |
|---|---|
| **Source-backed extraction** (F2, F3) | Requirements and acceptance criteria are extracted with the verbatim BRD passage and line span. A quote that isn't in the source is relabelled `ai-proposed`. IDs the model invents are replaced by deterministic IDs. Nothing is auto-approved. |
| **HVE ingestion** (F5, F6) | Reads HVE Core RPI artifacts in the real format (`.copilot-tracking/{research,plans,changes,reviews}`, pinned to hve-core `cfbba35`), plus code, pytest tests, JUnit XML and git history. Missing fields are recorded as missing, never invented. |
| **Assurance graph** (F7) | PostgreSQL is the system of record. The graph projection lives in memory or in **Neo4j**. Both pass the same 14-test contract suite. |
| **Trace links** (F8) | Evidence hierarchy: exact ID → metadata → git / test imports / JUnit → rules / LLM. Rule and LLM links are always `proposed` until a person confirms them; only deterministic evidence makes a link `verified`. |
| **RTM** (F9) | Green / amber / red per criterion, each with the reason it has that colour. CSV export. |
| **Test assurance** (F10) | Positive / negative / boundary coverage, missing tests, failing tests (from JUnit only), orphan tests. |
| **Consistency** (F11) | Deterministic file-size and file-type checks across the requirement, server config, OpenAPI contract and frontend. A decimal-MB reading is flagged as a unit ambiguity. |
| **Requirement quality** (F4) | Advisory rule checks (vague terms, missing thresholds, several behaviours, untestable, missing failure condition) plus an optional AI review, labelled as such. |
| **Versioning** (F12) | Change-request documents and human edits create a new version. Old versions are kept as `superseded`, never overwritten. |
| **Change impact** (F13) | Direct / indirect / possible items (at most 2 hops) with evidence, confidence, recommended action and reviewer. The AI may only explain items, never add them. Each item needs a human decision. |
| **Stale evidence & approvals** (F14) | Approvals are bound to version and content hash, so they go stale when the wording changes. Carried links stay `stale` until their evidence's content hash changes. |
| **HVE change package** (F15) | JSON with the Feature 15 fields, plus Markdown ready for `rpi-research`. |
| **Dashboard & web app** (F16) | React app: dashboard, requirements and drill-down, RTM, trace graph, link review, change impact, coverage, consistency, quality, findings, audit log. Every human decision is audited. |

## Quick start (development)

Prerequisites: Python 3.12+ (developed on 3.14), Node 20+ (developed on 24), and optionally Docker.

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # Linux/macOS: .venv/bin/python
python scripts/build_sample_repo.py --all            # sample repos (every dataset) with git history + JUnit results
(cd web && npm ci && npm run build)                  # React app -> web/dist

# run the API, which also serves the web app. SQLite is used when no DATABASE_URL is set.
HVE_DATABASE_URL=sqlite:///.workspace/hve_assurance.db hve-assurance serve
# open http://127.0.0.1:8000. API docs: http://127.0.0.1:8000/docs
```

Optional services:

```bash
docker compose --env-file .env.docker up -d postgres neo4j  # PostgreSQL 16 on :5433, Neo4j 5 on :7687
# then e.g.
DATABASE_URL=postgresql+psycopg://hve:change-me@localhost:5433/hve_assurance HVE_GRAPH_BACKEND=neo4j hve-assurance serve
```

- For frontend development with hot reload, run `cd web && npm run dev` and open http://localhost:5173. Vite proxies `/api` to :8000.
- `.env.docker` is any file holding only `KEY=value` lines (it may be empty). Compose stops if `.env` contains anything else.

### Run the whole stack with Docker

```bash
docker compose --env-file .env.docker up -d --build    # app on http://localhost:8080 (PostgreSQL + Neo4j)
```

### Deploy to Azure

The same stack runs on one Azure VM: Caddy for HTTPS, oauth2-proxy for Microsoft Entra ID login, then the app, PostgreSQL and Neo4j. Secrets are kept in Key Vault, data lives on a persistent data disk, and only ports 80 and 443 are open. The VM shuts itself down at 22:00 IST every night. Details, costs and the sandbox constraints are in [infra/README.md](infra/README.md).

```bash
az login
python scripts/deploy_azure.py --validate-only   # preflight, creates nothing
python scripts/deploy_azure.py                   # deploy or update (builds and pushes the image with local Docker)
```

### Configuration (`.env`, see `.env.example`)

| Variable | Purpose |
|---|---|
| `DATABASE_URL` / `HVE_DATABASE_URL` | PostgreSQL system of record. `HVE_DATABASE_URL` takes precedence. If neither is set, `.workspace/hve_assurance.db` (SQLite) is used, and the UI shows "DB: sqlite (fallback)". |
| `HVE_GRAPH_BACKEND` | `memory` (default) or `neo4j`. With `neo4j`, the projection is pushed after every write. `NEO4J_URI` / `NEO4J_USER` / `NEO4J_PASSWORD` default to the compose values. |
| `HVE_LLM_PROVIDER` | `offline` (deterministic rules, no network), `groq` or `azure`. |
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq OpenAI-compatible API. Default model `openai/gpt-oss-120b`, which supports strict structured outputs. |
| `AZURE_OPENAI_ENDPOINT` / `_API_KEY` / `_DEPLOYMENT` / `_API_VERSION` | Azure OpenAI. Needs a deployment that supports `json_schema` and tool calling (gpt-4o 2024-08-06+, gpt-4o-mini, gpt-4.1, o-series). Both endpoint styles work: the classic `https://<resource>.openai.azure.com/` with API version ≥ `2024-08-01-preview`, or the v1 API `https://<resource>.openai.azure.com/openai/v1/`, where the API version is not used. Check the setup with `hve-assurance llm-check --provider azure`: it tests DNS, the key, strict JSON schema and tool calling, and never prints secrets. |
| `HVE_EXTRACTION_CHUNK_CHARS` | LLM extraction chunk size (default 1200 characters, section by section). A large value such as `100000` makes extraction a single call: cheaper, but it misses requirements, which the requirements-analyst agent then has to recover. |
| `HVE_LLM_CACHE` | `on` (default) caches validated LLM answers in `.workspace/llm-cache`; `off` disables. |

LLM calls use strict `json_schema` output. If the provider rejects that, they fall back to JSON mode, then retry once on a validation error. After that the call records a warning and returns nothing. LLM output is always checked by the same verification as the offline rules.

## Demo script (spec §15, about 5 minutes)

1. **Dashboard** → *Run ingestion*. 10 requirements are extracted with source passages. The sample defects show up: 2 missing tests, 1 failing test, 1 orphan test.
2. **Requirements → REQ-015**:
   - the BRD passage is highlighted;
   - the failing `test_infected_document_never_stored` and review finding RV-001 make it red;
   - the graph shows the full trace.
3. **Consistency**: the frontend accepts JPG, and OpenAPI declares 10 MB, while REQ-014 says PDF up to 5 MB.
4. **Link review**: confirm or reject the 6 links that rules or AI proposed, each with the trace investigator's verdict. Verified links are locked.
   **Trace investigation**: the agent's draft tests for AC-018-01/02 (checked for syntax, criterion ID and imports) and its orphan-test review. Accept one as QA lead.
5. **REQ-014 → Approve v1** as product owner.
6. **Change impact → Apply CR-002**, which changes REQ-014 to PDF/JPG/PNG up to 10 MB:
   - v2 is created and v1 is superseded;
   - the v1 approval is **stale**;
   - 18 impact items appear: direct, indirect and possible, the frontend found by a rule rather than a link;
   - the impact-analyst agent adds the customer FAQ and support macros, which no link reaches, each with a verified citation;
   - five contradictions against v2 (the code still implements v1);
   - *Confirm all direct*, then download the **HVE change package**.
   - Mark the agent's two documents affected, then **Hand off to HVE Core**.
   - Play HVE Core's part with the simulator (see [HVE orchestrator](#hve-orchestrator)), leaving one document out, and **Run closure check**: the gap, the stale link to the task that implemented v1, and the missing v2 approval are listed.
   - Finish the simulated work, reject the superseded task link in **Link review**, approve v2, and check again: **closed**, and REQ-014 is green.
7. **REQ-017 → Edit…**: make it measurable. That creates v2 through the same change path, and the quality score goes from 40 to 100.
8. **Agent runs**: the full trace of each agent run (model, tool calls, submission).
9. **Audit log**: every decision is listed with actor, before/after state and comment.

CLI equivalent: `hve-assurance demo` writes `out/before-change/rtm.md`, `out/rtm.md`, `out/change/CR-002-impact.json` and `out/change/CR-002-package.{json,md}`. The demo replays scripted reviewer decisions from `data/kyc_poc/decisions.json`; the system never approves anything itself.

Recorded walkthrough: start a fresh instance (`HVE_DATABASE_URL=sqlite:///.workspace/demo.db hve-assurance serve`), then `python scripts/demo/record_demo.py --provider azure|groq|offline` drives these steps in Edge and writes `out/demo/demo.webm`, one screenshot per step and `steps.json` captions (27 steps). Applying a change request without naming a provider reuses the provider the project was ingested with.

## Evaluation (spec §12)

Metric definitions were fixed before the evaluator was written: [docs/metrics.md](docs/metrics.md).
Run `python eval/evaluate.py --llm offline` (or `--llm groq` / `--llm azure`), adding `--dataset data/library_holdout2` (current held-out dataset) or `--dataset data/rx_refill_holdout`. Results per dataset and provider are written to `eval/results/<dataset>/`. The **Evaluation** page shows all datasets side by side, and can run the offline evaluation.

Results. Groq (2026-11-20) uses `openai/gpt-oss-120b`, measured on two fresh runs (cache cleared) with identical results. Azure (2026-11-23) uses a `gpt-4.1` deployment (`gpt-4.1-2025-04-14`) on a fresh run (0 cache hits):

| Metric | Offline rules | Groq | Azure OpenAI | Target |
|---|---|---|---|---|
| Requirement extraction precision / recall | 100% / 100% | 100% / 100% | 100% / 100% | — |
| **Provenance coverage** | **100%** | **100%** | **100%** | ≥ 95% |
| Source-criterion recall | 100% | 100% | 100% | — |
| Test→criterion links precision / recall | 100% / 100% | 100% / 100% | 100% / 100% | — |
| **Missing-test detection** recall / precision | **100%** / 100% | **100%** / 100% | **100%** / 100% | ≥ 90% |
| Contradiction detection precision / recall | 100% / 100% | 100% / 100% | 100% / 100% | — |
| **Impact recall** / **precision** (CR-002, 20 expected items; the Groq run predates the 2 out-of-graph items and was scored on 18) | **100%** / **100%** | **100%** / **100%** | **100%** / **100%** | ≥ 80% / ≥ 75% |
| Impact recall without the impact-analyst agent / agent items correct | 90% / 2 of 2 | not measured (run predates the agent) | 90% / 2 of 2 | — |
| Impact category accuracy | 100% | 100% | 100% | — |
| **Stale-approval detection** | **100%, 0 false** | **100%, 0 false** | **100%, 0 false** | 100% |
| Change-package completeness | 100% | 100% | 100% | — |
| LLM calls / warnings | 0 / 0 | 13–14 / 0 | 12 / 0 | — |
| Automated time: analysis + change | ≈ 1.2 s | ≈ 100 s (mostly Groq rate-limit back-off) | ≈ 53 s (29 s + 25 s) | ≥ 50% vs. manual: **not measured** |

The offline results hold without git history (`--repo data/kyc_poc/repo`). The change step includes the impact-analyst agent; on Azure all three agents also ran live (`hve-assurance demo --llm azure`): the trace investigator assessed 6 proposed links (all verified), drafted tests for AC-018-01/02 and reviewed the orphan test, and the impact analyst found the same two out-of-graph documents with verified citations.

A live re-run on Groq (`openai/gpt-oss-120b`, 2026-11-23, response cache off) gave the same deterministic results (10 requirements, 97 links, RTM 2 green / 2 amber / 6 red). The requirements analyst proposed nothing new, and the impact analyst found the same two documents with verified citations. The trace investigator assessed all 6 proposed links as supported and reviewed the orphan test, but drafted **no** tests. On one item Groq rejected the model's `submit` call three times in a row, because the model left out required fields (`verdict`, `rationale`, `evidence`). That item was recorded as not investigated and the run continued, as designed. The run then used up Groq's free 200k-tokens-per-day quota, so the cause for the second draft could not be traced the same day. Azure `gpt-4.1` drafts both tests, and every check on them passes.

**What the first Groq run taught us.**
- In its first run, Groq extracted the BRD in one call and returned only 6 of the 10 requirements. The JSON was valid, which strict mode guarantees, but incomplete, which strict mode doesn't prevent.
- As a result, missing-test detection fell to 0%, because REQ-018 (the requirement with the missing tests) was never extracted.
- Precision stayed at 100%: verification let nothing invented through.
- Two generic fixes followed:
  - extraction now runs **section by section** (chunks of about 1,200 characters);
  - a deterministic **completeness check** reports any source paragraph with an explicit requirement ID that the AI didn't return (`possible-missed-requirement`). It never adds the requirement silently.
- Both fixes are covered by regression tests.

**Read these numbers with care.**
- The dataset is small: 10 requirements, 13 tests, 1 change request.
- The same team wrote the ground truth and the system, although the ground truth was written first, with a reason for every expected impact item.
- The scores show the mechanisms work end to end on this scenario. They do not show generalisation: that is what the held-out dataset below is for.
- The time reduction needs a timed manual exercise, which has not been run. No estimate is presented as a measurement.

### Held-out dataset (step 15)

`data/rx_refill_holdout` is a pharmacy repeat-prescription service. It has 11 requirements, 16 criteria and 16 tests, with 1 failing test, 2 orphan tests and 2 untested criteria. Two inconsistencies are seeded, both day counts. CR-031 shortens the early-refill window from 7 days to 5 and adds a 2-day rule for controlled medications, with 17 expected impact items.

It was **authored blind**: the author did not read `src/` or `tests/` and never ran the system. Its ground truth was committed (`646607f`) **before the first run**. The protocol is in [docs/metrics.md](docs/metrics.md). The first run per provider is kept in `eval/holdout/rx_refill_holdout/first-run-<provider>.json` and is never overwritten.

First runs (2026-11-23; Azure `gpt-4.1`, cache off, 14 LLM calls):

| Metric | Offline rules | Azure OpenAI | Target |
|---|---|---|---|
| Requirement extraction precision / recall | 91.7% / 100% | 100% / 100% | — |
| **Provenance coverage** | **100%** | **100%** | ≥ 95% |
| Test→criterion links precision / recall | 92.3% / 85.7% | 100% / 100% | — |
| **Missing-test detection** recall / precision | **100%** / 50% | **100%** / 40% | ≥ 90% |
| Failing / orphan test detection recall | 100% / 50% | 100% / 100% | — |
| Contradiction detection recall | 0% (0 of 2) | 0% (0 of 2) | — |
| **Impact recall** / **precision** | **76.5% (missed)** / 81.2% | **82.3%** / **82.3%** | ≥ 80% / ≥ 75% |
| Impact recall without agents / agent items correct | 76.5% / 0 of 0 | 64.7% / 3 of 3 | — |
| **Stale-approval detection** | **100%, 0 false** | **100%, 0 false** | 100% |
| Change-package completeness | 100% | 100% | — |
| Quality-rule recall | 66.7% | 66.7% | — |

**What the held-out run shows.**
- **Azure meets every target. The offline baseline misses impact recall** (76.5% against 80%).
- **Contradictions found: 0 of 2.** The consistency checks only understand file sizes and file types. Both seeded inconsistencies are day counts: the form allows 10 days where the BRD says 7, and the API contract says 14 days where the BRD says 10.
- **Where the agent made the difference.** The offline impact policy searches for old size and file-type values. It proposed nothing for a day-count change, so the two help documents were missed. Azure's impact analyst found both documents plus the OpenAPI contract, and all three citations were verified.
- **Impact items missed by both providers:**
  - the controlled-medication test, which the new 2-day rule breaks;
  - the reminder module, which hard-codes its own 7-day lead time, and its test (Azure only; offline found these two).
- **Impact precision.** Both providers listed `models.py`, `api.py` and `audit.py`. The ground truth names `api.py` and `audit.py` as not impacted.
- **Offline linking.** Two tests that declare no criterion and share few words with it went unlinked. As a result, their criteria were also reported as untested (missing-test precision 50%), and the tests were reported as orphans.
- **Azure linking.** Every link was correct. Azure still reported 3 criteria as untested that do have tests. The cause is not yet traced.
- **Quality checks.** The vague REQ-108 ("simple enough for older patients") was flagged as vague, but not for its missing threshold.
- **Extraction (offline).** The trap sentence "the pharmacy must absorb the cost…" was extracted as a requirement. It was labelled as derived from source; the strong modal "must" triggered the rule.

These are first-run results. Any fix made after seeing them is reported separately as "after fixes" and no longer counts as held-out evidence.

### After fixes (step 16; not held-out evidence)

Step 16 fixed the gaps above with general rules. Each rule is tested on synthetic examples (`tests/test_generalisation_fixes.py`). The held-out answers were not consulted when designing the fixes.

| Gap | General fix |
|---|---|
| Durations were not checked | Consistency checks compare **durations** in seconds: "7 days", "seven days", "one week", `HOLD_DAYS = 10`, `timedelta(days=7)`, `PT168H`. A value is compared only with the one requirement it is about, the one sharing the most context words with its name or text. Ties are skipped, and business days are never equated with calendar days. |
| Impact search missed changed durations | Change requests report **duration changes**. Impact rules flag files and tests that state the old duration, and the offline impact agent searches for every common spelling of it. |
| Azure's 3 extra "source" criteria | A criterion without an ID counts as from source only if it is a **list item under its own requirement**. Quoting the requirement statement, or any other passage, makes it AI-proposed. The first Azure run had extracted 3 such criteria, and they inflated the untested count. |
| Missing-threshold check too narrow | A **vague claim with no measurable target** now gets `missing-threshold`. Durations written in words count as a target. |
| Offline extraction took a background sentence | Offline extraction and the requirements analyst's completeness check skip obligation-like sentences in **context sections**: purpose, background, scope, glossary and assumptions. An explicit requirement ID is always kept. |

After-fixes runs (2026-11-23, cache off). They are recorded in `eval/holdout/rx_refill_holdout/after-step16-<provider>.json`:

| Metric | Offline first run → after | Azure first run → after | Target |
|---|---|---|---|
| Requirement extraction precision | 91.7% → **100%** | 100% → 100% | — |
| **Missing-test detection** recall / precision | 100% / 50% → 100% / 50% | 100% / 40% → 100% / **100%** | ≥ 90% |
| Contradiction detection recall | 0% → **100%** (2 of 2) | 0% → **100%** (2 of 2) | — |
| **Impact recall** | 76.5% → **94.1%** | 82.3% → **94.1%** | ≥ 80% |
| **Impact precision** | 81.2% → 84.2% | 82.3% → 84.2% | ≥ 75% |
| Quality-rule recall | 66.7% → **100%** | 66.7% → **100%** | — |
| All targets met | no → **yes** | yes → yes | |

The development dataset is unchanged on every metric for offline and Azure, and all targets are still met.

**Still open.**
- **Controlled-medication test.** Neither provider flags the test that the new 2-day rule for controlled medications breaks. Seeing it needs an understanding of what the test does, not a search for a value.
- **Over-flagged code files.** Both providers list `models.py`, `api.py` and `audit.py` as possibly affected, and the ground truth names two of them as unaffected. These are low-confidence items that a person dismisses.
- **Offline linking.** Two tests that name no criterion and share few words with it stay unlinked. Their criteria are reported as untested, and the tests as orphans. Azure links them correctly.
- **The held-out claim is used up.** These scores come after fixing what this dataset revealed. A new blind dataset is needed to measure generalisation again; that is the second held-out dataset below.

### Second held-out dataset (step 17)

`data/library_holdout2` is a public library lending service. It has 11 requirements, 18 criteria and 16 tests, with 1 failing test, 1 orphan test and 3 untested criteria. It seeds 5 inconsistencies: a loan count, a pickup period, a fine amount, a reminder lead time, and a `>=` that should be `>`. CR-041 changes renewals from 2 × 21 days to 3 × 14 days, with 13 expected impact items.

The dataset was written blind and **after** step 16, by an author who saw neither the code nor the first held-out dataset. Its ground truth was committed (`3e52c0f`) before the first run. This run therefore tests whether the step-16 fixes generalise.

First runs (2026-11-23; Azure `gpt-4.1`, cache off, 14 LLM calls), recorded in `eval/holdout/library_holdout2/first-run-<provider>.json`:

| Metric | Offline rules | Azure OpenAI | Target |
|---|---|---|---|
| Requirement extraction precision / recall | 100% / 100% | 100% / 100% | — |
| **Provenance coverage** | **100%** | **100%** | ≥ 95% |
| Test→criterion links precision / recall | 86.7% / 86.7% | 100% / 100% | — |
| **Missing-test detection** recall / precision | **100%** / 75% | **100%** / 100% | ≥ 90% |
| Failing / orphan test detection recall | 100% / 0% | 100% / 100% | — |
| Contradiction detection recall | 0% (0 of 5) | 0% (0 of 5) | — |
| **Impact recall** / **precision** | **100%** / **76.5%** | **84.6%** / **73.3% (missed)** | ≥ 80% / ≥ 75% |
| Impact recall without agents / agent items correct | 84.6% / 2 of 2 | 84.6% / 0 of 0 | — |
| **Stale-approval detection** | **100%, 0 false** | **100%, 0 false** | 100% |
| Change-package completeness / quality-rule recall | 100% / 100% | 100% / 100% | — |

**What it shows.**
- **Offline meets every target. Azure misses impact precision by 1.7 points** (73.3% against 75%).
- **One step-16 fix generalised.** The offline impact agent searched for every spelling of the old 21-day period, found both help documents (they say "three weeks"), and reached 100% impact recall.
- **Azure's impact agent proposed nothing this time,** so it missed those two documents.
- **The extraction and quality fixes held.** Requirement extraction is 100% precise on both providers, quality-rule recall is 100%, and Azure's criterion count is now exact.
- **The duration fix did not generalise to these contradictions: 0 of 5 found.** Three of the five are not durations at all: a loan count, a fine amount, and a `>=` that should be `>`. Two are durations the rule cannot see. `REMINDER_DAYS_BEFORE_DUE = 2` has its unit in the middle of the name, not at the end. The pickup period is an OpenAPI `default:` under a `pickupDays` property, not a value on the key itself. Consistency checking remains the weakest area.
- **False positives on both providers:**
  - a renewal test of the unchanged hold rule;
  - three code files: `holds.py`, `library_calendar.py` and `fines.py`.
- **Offline missed the orphan test.** Offline linked a barcode test to a criterion by word overlap, so the orphan test was not reported as an orphan.

These first-run results are the honest held-out score for the current system.

## Architecture

```
 BRD / CR documents ─┐                    ┌─> FastAPI ──> React SPA (web/)
 HVE RPI artifacts ──┤                    │      │
 code + pytest ──────┼─> ingest/ ─> ai/ ──┼─> assurance/ (RTM, coverage, consistency,
 JUnit XML ──────────┤   parsers    extraction,   quality, versioning, impact, package)
 git log ────────────┘              linking │      │
                                     (offline│Groq│Azure)  db/ PostgreSQL (system of record)
                                                   │
                                                   └─> graph/ projection: memory | Neo4j
```

- **[src/hve_assurance/ingest](src/hve_assurance/ingest):** parsers for the BRD, HVE RPI artifacts, JUnit, code/tests, git and change requests.
- **[src/hve_assurance/ai](src/hve_assurance/ai):**
  - providers: offline rules, and Groq / Azure through `openai_compat.py`;
  - extraction with quote verification;
  - linking hierarchy;
  - strict-schema adapter.
- **[src/hve_assurance/assurance](src/hve_assurance/assurance):** RTM, coverage, units and consistency, quality, versioning, approvals, impact, change package.
- **[src/hve_assurance/db](src/hve_assurance/db):** SQLAlchemy models and Alembic migrations (`0001`–`0008`), plus the repository layer.
- **[src/hve_assurance/graph](src/hve_assurance/graph):** the `GraphStore` contract, memory and Neo4j stores, and Neo4j sync.
- **[web/](web):** React 19 + TypeScript + TanStack Query + Tailwind v4 + React Flow.
  - The design system comes from the UI UX Pro Max skill ([design-system/hve-assurance/MASTER.md](design-system/hve-assurance/MASTER.md)).
  - axe-core WCAG 2.2 AA audit: 0 violations on every page, light and dark.
- **[data/kyc_poc](data/kyc_poc):** synthetic KYC dataset with seeded defects, and the [ground truth](data/kyc_poc/ground_truth.json). It contains no real PAN, Aadhaar or customer data.

## Agents

Agents investigate and **propose**; they never decide. They run in [src/hve_assurance/agents](src/hve_assurance/agents):

- **Runtime ([runtime.py](src/hve_assurance/agents/runtime.py)):** a bounded loop of reason, call a tool, observe the result, repeat.
  - Tools are read-only. The final answer is a `submit` call validated by a pydantic model; an invalid submission goes back to the agent with the error.
  - Budgets: 20 steps and 40 tool calls by default; two turns before the step budget runs out, the model is told to submit, and on the last turn only `submit` is offered. If the provider says a request is too large (HTTP 413), older tool results are elided and the call is retried. A provider outage marks the run `failed` and never breaks ingestion.
  - Two brains drive the same loop. `LLMBrain` uses real tool calling (Groq or Azure); each turn is cached. `ScriptedBrain` is a deterministic offline procedure using the same tools.
  - Every step is stored in `agent_runs` (migration `0004`) and shown on the **Agent runs** page.
- **Requirements analyst ([requirements_analyst.py](src/hve_assurance/agents/requirements_analyst.py)):** runs after the first extraction pass, for each document.
  - Tools: `list_sections`, `read_section`, `completeness_check` (explicit IDs and obligation sentences not yet extracted) and `verify_quote`.
  - It submits only verbatim passages. The deterministic layer then builds the requirements: it reads the written ID and acceptance criteria from the source, verifies the quote, and stores everything as `proposed-for-review`. Anything unverifiable is labelled `ai-proposed`.
  - **Live result:** with single-call Groq extraction (`HVE_EXTRACTION_CHUNK_CHARS=100000`), the first pass found 5 of 10 requirements. The Groq agent recovered the other 5 in 14 tool calls, and the result matched the ground truth exactly, including AC-018-01/02 and AC-019-01. In three uncached runs it recovered every missed requirement each time. Twice Groq rejected a malformed `submit`; the error went back to the model, which corrected it.
- **Trace investigator ([trace_investigator.py](src/hve_assurance/agents/trace_investigator.py)):** runs after linking, on the *stored* links (human decisions already merged in). Its open items are proposed `VERIFIES` / `ADDRESSED_BY` links, source acceptance criteria with no test, and orphan tests.
  - Read-only tools: `list_open_items`, `get_criterion`, `get_requirement`, `read_test`, `read_plan_step`, `read_file`, `search_repo`, `find_criteria`, `check_test_stub`.
  - It submits a verdict for each proposed link (supports / contradicts / insufficient) with cited lines, a draft pytest test for each untested criterion, and an assessment of each orphan test.
  - `review()` checks everything deterministically. Each cited quote must appear at the cited lines. Links, criteria and tests must exist. A draft test must parse, declare `Verifies: <AC>`, import only stdlib, pytest or repository modules, and not replace an existing test. Items it cannot match are dropped, and a model cannot add items it was not asked about.
  - Nothing is applied. Proposals are stored in `agent_proposals` (migration `0005`). The verdict on a link is advisory: the link is still confirmed or rejected in **Link review**, which shows the agent's verdict. Draft tests are never written to the repository; an accepted draft is handed to HVE Core. Accept and dismiss decisions are audited, and a decision stays in place while the proposal's content is unchanged.
  - With an LLM, each item gets its own short conversation that starts with the evidence for that item and offers only the tools it needs, so token use stays bounded. A failure costs one item, an exhausted provider quota stops the run, and items not reached stay open.
  - The offline policy matches the ground truth: 6 of 6 proposed links "supports", every citation verified; skipped draft tests for AC-018-01/02, because no notification code exists; and `test_filename_sanitized` has no matching criterion.
  - **Live result (Groq `gpt-oss-20b`):** the model agreed with the ground truth on every link it assessed (6 of 6 in one run). Once citations were required, it cited real lines, including code it had found itself (`src/kyc/upload_validator.py:24`, `src/kyc/config.py:3`); 11 of 12 citations verified, and the one paraphrased multi-line quote was flagged as not verified. Malformed tool calls (schema mismatches, unparseable JSON) went back to the model, which corrected them. Lessons built into the runtime: one conversation per item (the single-conversation version used 82k tokens), required citations, the step-budget warning, and only `submit` offered on the last turn. Groq's free tier allows 200k tokens a day per model; when that ran out, the run stopped and the remaining items stayed open.
  - UI: **Trace investigation** page; link verdicts also appear on **Link review**.
- **Impact analyst ([impact_analyst.py](src/hve_assurance/agents/impact_analyst.py)):** runs after the deterministic impact analysis of every change request (CLI, API, and edits made in the UI).
  - Gap it closes: the graph and the constraint rules only reach linked artifacts. Help-centre text, support replies or UI copy can still state the old behaviour with no trace link.
  - Read-only tools: `get_change`, `list_impact`, `search_repo`, `read_file` and `graph_neighbors`.
  - It submits extra files, each with a reason and at least one cited passage. `review()` keeps an addition only when every citation is found at the cited lines in that file, the file exists, and it is not already covered. Historical HVE records under `.copilot-tracking/` are excluded, because the HVE task item covers them.
  - What passes becomes a `possible` impact item with `origin=agent`, shown as "agent-proposed · citation verified" on the change page and listed under "Documents to update" in the HVE change package. Deterministic items are never removed or re-categorised. A human marks each item affected or not affected, as with any other impact item.
  - The offline policy searches for the old values: the old size written as text or bytes, and `only <old types>` phrasing.
  - Sample data: two docs state the old rule (`docs/customer-faq.md`, `docs/support-macros.md`), and one decoy mentions PDF without a limit (`docs/release-notes.md`). The ground truth marks the first two as `outside_graph`.
  - Evaluation: impact recall is **90% without the agent and 100% with it**; both agent items are correct and the decoy is not flagged.
  - **Live (Groq `qwen/qwen3.8-27b`):** the model searched for the old size and the "PDF only" phrasing, read both docs and nothing else that mattered, then explored further until its conversation exceeded the provider's 7,000 input-tokens-per-minute limit (HTTP 413). The runtime now replaces older tool results with a short "elided" note and retries in that case. On the re-run the compaction kicked in once and the model recovered. It proposed exactly `docs/customer-faq.md` and `docs/support-macros.md`, both citations verified and nothing dropped. It also read the decoy `docs/release-notes.md` and correctly left it out (23 tool calls, 9 LLM calls, about 31k tokens). Groq rejected a few malformed tool calls (invented tool names, a missing argument); each went back to the model, which corrected it.
  - Migration `0006` adds `impact_items.origin`.

## HVE orchestrator

The orchestrator ([hve_orchestrator.py](src/hve_assurance/hve_orchestrator.py), [handoff_service.py](src/hve_assurance/api/handoff_service.py)) closes the loop of the spec's workflow: hand the change package to HVE Core, follow its work, and check that the change is really done. It is **deterministic**: no LLM, and it never implements, approves or clears evidence itself.

1. **Hand off** (change page → *Hand off to HVE Core*, `POST …/change-requests/{cr}/handoff`).
   - A project on the bundled sample gets its own git clone under `build/hve_workspace/<project>-<id>` (`HVE_WORKSPACE_DIR` overrides), which becomes the project's repository (audited). A project with its own repository is used in place. The sample repository keeps its seeded defects.
   - The package is written to `.copilot-tracking/handoff/<date>/<cr>-change-package.{md,json}` and committed, as the input for `rpi-research`. It asks HVE Core to reference the change-request ID in every RPI artifact.
   - The impacted files are hashed at this point.
2. **Follow.** Progress is read from the research, plan, changes and review artifacts that reference the change-request ID.
3. **Closure check** (*Run closure check*, `POST …/handoff/check`) re-ingests the repository and its JUnit results, then checks the package's definition of done:

| Check | Blocks closure | Passes when |
|---|---|---|
| RPI phases | yes | research, plan, changes and review artifacts reference the change request |
| Review findings | yes | no unresolved High/Critical finding on the requirement |
| Criteria | yes | every criterion of the new version has a linked (not only proposed) test that passes in JUnit |
| Stale evidence | yes | no stale link remains |
| Contradictions | yes | configuration, contract and UI agree with the new version |
| Files | yes | every file a person confirmed as affected (and every undecided direct item) changed since the handoff |
| Approval | yes, by a person | the new version is approved against its current content hash |
| Undecided candidates | no | flagged when indirect/possible candidates stayed the same and nobody decided |
| Source document | no | flagged while the BRD still states the superseded wording |

The verdict is `open`, `awaiting-human` (only the approval is missing) or `closed`. Every handoff and check is audited, and the **HVE handoffs** page lists them.

From the command line, on the same system of record: `hve-assurance handoff CR-002 --actor <name>` and `hve-assurance closure-check CR-002 --actor <name>`. The check prints each item and exits 0 only when the change is closed (3 otherwise), so it can gate a pipeline.

The source-document advisory clears when a business analyst brings the BRD in line with the change: re-ingesting a BRD that states the new wording creates no new version and drops the finding (covered by a test). The bundled sample keeps the v1 wording on purpose, because every demo and the evaluation start from it.

Two human rules support it. A stale link clears only when its evidence changes, so it can never be confirmed back; a person may **reject** it when it no longer applies, such as the link to the task that implemented the old version. And an older approval stops counting as stale once a person approves the current content.

**HVE Core is simulated in this repository.** It runs as Copilot agents in VS Code, which can't be driven from here. `python scripts/hve_core_simulator.py --workspace <workspace> --cr CR-002 [--leave-out <file>]` applies a prepared, clearly labelled change set in its place (`data/kyc_poc/hve_simulation/CR-002/`: code, contract, UI, tests, docs and the four RPI artifacts for HVE-TASK-009), commits it with task IDs and regenerates JUnit. With a real HVE Core you run its RPI agents on the handoff file instead; nothing else changes. Migration `0008` adds `hve_handoffs`.

## Testing

```bash
.venv/Scripts/python -m pytest          # 263 tests (PostgreSQL, Neo4j and live-Groq tests skip when unavailable)
```

Some tests need external services and are skipped when those aren't available:

| Tests | Run when | Command |
|---|---|---|
| PostgreSQL variants of the API tests | `TEST_DATABASE_URL` connects (that database is wiped) | `TEST_DATABASE_URL=postgresql+psycopg://hve:change-me@localhost:5433/hve_assurance_test pytest tests/api` |
| Neo4j contract and projection tests | Neo4j is reachable | — |
| Live Groq test | `GROQ_API_KEY` is set | — |

- Browser end-to-end and accessibility checks (Playwright + the installed Edge or Chrome): `python scripts/e2e/run_all.py`, with the app running on :8000.

## Limitations and future work

- **One project, one change scenario.** Jira, Azure DevOps and Confluence connectors, multiple repositories, and portfolio reporting are future work.
- **Small evaluation datasets.** There is one development dataset and two blind-authored held-out datasets, with one change request each. The first held-out run exposed gaps that step 16 fixed with general rules; the second dataset, written after those fixes, is the current held-out evidence (see "Second held-out dataset"). Any time-saving claim still needs a timed manual baseline.
- **Consistency checks** cover file size, file type and durations deterministically. On the second held-out dataset they found 0 of 5 inconsistencies: counts, money amounts, comparison operators, a unit in the middle of a constant name and an OpenAPI `default:` are not read. General contradictions (ADR vs. plan, performance thresholds) are future work.
- **No authentication.** The reviewer name is self-declared, and every action is still audited. SSO and role-based approval (spec §14 multi-role) are future work.
- **Assertion-level verification** of whether a test really checks its criterion relies on declared IDs, rules and the LLM. Mutation testing would be stronger.
- **HVE Core is simulated.** The orchestrator's handoff and closure check are real; the HVE Core run is a prepared change set. Running real HVE Core agents on the handoff file is the next step.
- **Generated HVE artifacts** follow hve-core `cfbba35`. Template changes upstream may need parser updates; missing fields surface as warnings.

See [docs/hve-format.md](docs/hve-format.md) for the HVE artifact formats and [CLAUDE.md](CLAUDE.md) for the project invariants.
