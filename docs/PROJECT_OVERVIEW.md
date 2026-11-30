# HVE Assurance: project overview

This document describes HVE Assurance (repository `agentic-pdlc-accelerator`) for a reader who has never seen the code.

It is based on the repository as of commit `a74aae2` (2026-11-23). Statements cite the file, and where useful the function or class, that backs them. Numbers come from the recorded result files named next to them.

Where something is unknown, unmeasured or not built, this document says so. No secrets or `.env` values appear here; settings are named only.

---

## 1. Summary

**One sentence.** HVE Assurance is an assurance layer for Microsoft HVE Core. It traces every requirement in a business requirements document to the AI-produced plans, code, tests and human approvals that implement it. When a requirement changes, it finds everything affected, hands the work back to HVE Core, and closes the change only when deterministic evidence shows it is done.

**One paragraph.** HVE Core uses AI agents to turn requirements into research notes, plans, code changes and reviews. That is fast, but nobody can quickly answer two questions:

- Is every requirement actually built, tested and signed off?
- What else breaks when a requirement changes?

HVE Assurance answers both. It ingests:

- the business requirements document (BRD);
- HVE Core's tracking artifacts;
- the code, the pytest tests and the JUnit test results;
- the git history;
- API contracts and user documents.

From these it extracts source-backed requirements and links everything into a traceability graph. It reports gaps: untested criteria, failing tests, orphan tests, and contradictions between the requirement and the code or contract. When a change request arrives, it creates a new requirement version and marks the old approval stale. It ranks every affected artifact and writes an HVE-compatible change package. It then hands that package to HVE Core and checks a definition of done against evidence.

The governing rule is **"AI proposes, deterministic evidence verifies, humans approve"** (`src/hve_assurance/__init__.py`). HVE Assurance never writes production code; HVE Core does that (CLAUDE.md, first paragraph).

---

## 2. Context

### 2.1 What Microsoft HVE Core is

HVE Core is an external Microsoft project (`github.com/microsoft/hve-core`). It is not part of this repository.

HVE Core runs GitHub Copilot agents in VS Code through an "RPI" workflow: research → plan → implement → review. `scripts/hve_core_simulator.py` names the agents `rpi-research`, `rpi-plan`, `rpi-implement` and `rpi-review`. Each phase writes Markdown tracking files under `.copilot-tracking/` in the target repository.

The formats this project relies on were verified against hve-core commit `cfbba35` and are documented in [docs/hve-format.md](hve-format.md):

| Artifact | Path pattern |
|---|---|
| Research | `.copilot-tracking/research/YYYY-MM-DD/<slug>-research.md` |
| Plan | `.copilot-tracking/plans/YYYY-MM-DD/<slug>-plan.md` |
| Changes log | `.copilot-tracking/changes/YYYY-MM-DD/<slug>-changes.md` |
| Review log | `.copilot-tracking/reviews/logs/YYYY-MM-DD/<slug>-review.md` |

Artifacts contain HTML-comment markers:

- `<!-- rpi:phase id=P01 -->` marks a phase.
- `<!-- rpi:task id=P01-T01 -->` marks a plan step.
- `<!-- rpi:review id=RV-001 -->` marks a review finding.

They also contain field labels such as `Task ID:`, `Requirements:`, `References:`, `Files:` and `Validation:` (CLAUDE.md, "HVE RPI artifacts").

**Handoff files.** These are written by HVE Assurance, not by HVE Core. HVE Assurance writes a change package for HVE Core to consume at `.copilot-tracking/handoff/YYYY-MM-DD/<cr>-change-package.{md,json}`. The RPI parser and the code scanner ignore these files (CLAUDE.md, "HVE orchestrator"; `src/hve_assurance/hve_orchestrator.py`, `write_handoff`).

### 2.2 Where HVE Assurance sits

```
Business requirements (BRD, change requests)
        │
        ▼
HVE Assurance ──change package──▶ HVE Core (research → plan → implement → review, in VS Code)
        ▲                                   │
        └──── re-ingest: HVE artifacts, code, tests, JUnit, git ◀──┘
```

HVE Assurance sits around HVE Core, not inside it. It reads what HVE Core produces and decides nothing on HVE Core's behalf. It gives HVE Core a ranked list of candidates and a definition of done, and it verifies the result.

The change package states this boundary explicitly in its `hve_boundary` field: HVE Core owns repository research, the final technical plan, exact file selection, implementation, test changes and code review (`src/hve_assurance/assurance/change_package.py`).

In this repository HVE Core is **simulated** for demos and tests by `scripts/hve_core_simulator.py`. The simulator applies a prepared change set from `data/kyc_poc/hve_simulation/CR-002/` and is labelled "SIMULATED … This is NOT HVE Core" in its docstring.

### 2.3 What the capstone spec asks for

**`docs/spec.md` is missing from the repository.** CLAUDE.md links to it and the code cites its section (§) and Feature numbers, but the file was never added. What follows is reconstructed only from those citations. Feature titles are inferred from the module that cites them, so treat them as approximate.

| Spec reference | Cited in | Inferred subject |
|---|---|---|
| Feature 1 | `ingest/brd_parser.py`, `ingest/code_scanner.py` | Ingesting source documents and repositories |
| Feature 2 | `ai/extraction.py`, `textnorm.py`, `api/service.py`, `models.py` | Source-backed requirement extraction with quote validation |
| Feature 3 | `ai/extraction.py` | Acceptance-criterion extraction and generation |
| Feature 4 | `assurance/quality.py` | Requirement-quality assessment (advisory) |
| Feature 5 | `ingest/hve_parser.py` | Parsing HVE Core RPI artifacts |
| Feature 6 | `models.py` | Canonical artifact model |
| Feature 7 | `graph/store.py`, `graph/mapping.py`, `graph/neo4j_store.py` | Assurance graph (ontology and storage) |
| Feature 8 | `ai/linking.py` | Trace-link generation and its evidence hierarchy |
| Feature 9 | `assurance/rtm.py` | Requirements traceability matrix with green/amber/red status |
| Feature 10 | `assurance/coverage.py`, `ingest/code_scanner.py` | Requirement-to-test assurance |
| Feature 11 | `assurance/contradictions.py` | Cross-artifact consistency (contradictions) |
| Feature 12 | `assurance/versioning.py`, `ingest/cr_parser.py`, `db/repository.py` | Requirement versioning through change requests |
| Feature 13 | `assurance/impact.py` | Change-impact analysis |
| Feature 14 | `assurance/approvals.py`, `hashing.py` | Approvals bound to content hashes; stale approvals |
| Feature 15 | `assurance/change_package.py` | HVE-compatible change package |
| §5 | `pipeline.py` docstring | End-to-end pipeline |
| §6 | README "What it does" | Feature list |
| §12 | `evaluation.py`, `docs/metrics.md`, `api/schemas.py` | Evaluation metrics and targets |
| §14 | README limitations ("multi-role") | Approvals; multi-role approval is not built |
| §15 | `pipeline.py` (`run_demo`), README demo, `scripts/demo/record_demo.py` | The demo scenario and definition of done |

The §12 targets the code enforces are in `src/hve_assurance/evaluation.py` (`TARGETS`) and `docs/metrics.md`:

| Metric | Target |
|---|---|
| Provenance coverage | ≥ 95% |
| Missing-test detection recall | ≥ 90% |
| Impact recall | ≥ 80% |
| Impact precision | ≥ 75% |
| Stale-approval detection | 100%, with no false stale approvals |
| Change-package completeness | 100% |
| Time reduction against a manual baseline | ≥ 50%; not measured (see §12 of this document) |

---

## 3. Core principles

**"AI proposes, deterministic evidence verifies, humans approve."** This rule is stated in `src/hve_assurance/__init__.py`, repeated in every LLM prompt (`ai/prompts.py`, `SYSTEM_BASE`), and enforced in code as follows.

### 3.1 AI proposes

- **Providers return candidates only.** LLM providers implement the `LLMProvider` protocol in `ai/llm.py`:
  - `extract_requirements`
  - `generate_criteria`
  - `recommend_links`
  - `assess_quality`
  - `explain_impact`

  Their outputs are "candidate shapes" (`ai/schemas.py`) that are never trusted directly.
- **Agents only submit.** The three agents (`agents/`) have read-only tools and finish with a pydantic-validated `submit` call (`agents/runtime.py`). Nothing they submit is applied directly.

### 3.2 Deterministic evidence verifies

| What is verified | How | Where |
|---|---|---|
| Extracted text exists in the source | Quotes are matched after normalisation, and the original line span becomes the pointer. If there is no match, the item is relabelled `ai-proposed`. | `ai/extraction.py`, `textnorm.py` |
| Requirement IDs are real | An explicit ID is kept only if it appears next to the matched passage. Otherwise a pointer-derived ID is used. | `ai/extraction.py`, `ids.py` |
| A criterion is "from source" | It must carry an explicit AC ID on the cited line, or be a list item under its own requirement before the next heading. | `ai/extraction.py`, `_in_criteria_block` (added in step 16) |
| Link strength | Exact IDs, git commits, test imports and JUnit executions make links `verified`. Semantic similarity only makes them `proposed`. | `ai/linking.py` |
| Test pass/fail | JUnit XML only. | `ingest/junit_parser.py`; CLAUDE.md invariant 4 |
| Staleness | Content hash of statement plus criteria, with whitespace normalised. | `hashing.py`, `assurance/approvals.py`; invariant 5 |
| Agent citations | Every cited passage must appear at the cited lines. | `agents/repo_tools.py`, `verify_citation`; each agent's `review()` |
| Contradictions, impact categories, closure checks | Rules and graph traversal; no LLM. | `assurance/contradictions.py`, `assurance/impact.py`, `hve_orchestrator.py` |

### 3.3 Humans approve

- **Requirements start unapproved.** They are created as `proposed-for-review`; only a person can set `approved` (`models.ReviewStatus`; CLAUDE.md invariant 1). Approval happens through `POST /api/projects/{id}/requirements/{rid}/approvals`.
- **Proposed links need a person.** They become `confirmed` or `rejected` only through `PATCH .../links/{link_id}`. A stale link can be rejected but never confirmed; the API returns 409 (`api/app.py`, `decide_link`).
- **Impact items need a person.** They are marked affected or not affected through `PATCH .../change-requests/{cr}/impact/{item}`.
- **Agent proposals need a person.** They are accepted or dismissed through `PATCH .../agent-proposals/{id}`.
- **Findings need a person.** They are dismissed, resolved or reopened through `PATCH .../findings/{id}`.
- **Every human action is audited.** It writes an `audit_log` row (`db/models.py`, `AuditLog`; `db/repository.py`, `audit`).
- **Nothing approves itself.** The orchestrator's closure check reports approval as `human` ("HVE Assurance never approves") (`hve_orchestrator.py`, `closure_checks`).
- **The CLI demo's approvals are scripted human decisions.** They come from `data/kyc_poc/decisions.json`, which is labelled as such in its own `_note`.

### 3.4 What is AI and what is deterministic

| Deterministic | AI-driven when an LLM provider is selected |
|---|---|
| All parsing | Requirement and criterion extraction (then verified) |
| Exact-ID, git, import and JUnit linking | Semantic link proposals (always `proposed`) |
| RTM status | Generated criteria for requirements with none (`ai-proposed`) |
| Coverage | Quality review, merged and labelled `source: ai` |
| Contradictions | Impact explanations (text only; never adds items) |
| Impact selection and ranking | The three agents' LLM brains |
| Change package | |
| Closure checks | |
| Evaluation | |

With the `offline` provider, the AI column is replaced by generic rules (§7.3), and the agents run scripted policies (§8).

---

## 4. Inputs

A **dataset** is a folder `data/<name>/` containing `brd/`, `change_requests/`, `repo/`, `decisions.json`, `ground_truth.json` and `sample_repo.json`. The repository the system reads is chosen by `pipeline.resolve_repo`, in this order:

1. an explicit path;
2. `build/<dataset>_repo`, which has git history;
3. `data/<dataset>/repo`.

| Input | Parser | Expected format |
|---|---|---|
| BRD (Markdown or plain text) | `ingest/brd_parser.py` (`parse_brd`, `parse_markdown`) | Heading sections and blocks (paragraphs, list items, tables, quotes), each with its 1-based line span. Tagged requirements look like `**REQ-014**: …`. Criteria are bullets `- **AC-014-01**: …` after an "Acceptance criteria" lead-in. Untagged obligation sentences are also extracted. |
| Change requests | `ingest/cr_parser.py` | A metadata table (or `Field: value` bullets) with Change request, Requirement, Requestor, Date and Category. Then `## Reason`, `## New statement`, `## Acceptance criteria changes` (`- **AC-ID**: text`, or `removed`) and `## Open questions`. Missing values are left empty and reported as warnings. |
| HVE Core RPI artifacts | `ingest/hve_parser.py` | `.copilot-tracking/{research,plans,changes,reviews/logs}/…`, with markers and field labels as in [docs/hve-format.md](hve-format.md). Aggregated per task slug into `HVETask`, `PlanStep` and `ReviewFinding`. A missing field produces a `parse-warning` finding. |
| Code | `ingest/code_scanner.py` | Code files become `CodeArtifact` objects with symbols and module-level constants, the source kept verbatim. Python, JS/TS, YAML and JSON are among the extensions consistency checks read. |
| Tests (Python/pytest) | `ingest/code_scanner.py` | `TestCase` objects with docstring, declared criterion IDs (in the docstring, comments or `@pytest.mark.verifies(...)`), assertions, literal values and imported repository files. |
| JUnit XML | `ingest/junit_parser.py` | pytest `--junitxml` or generic JUnit, read from `repo/test-results/junit.xml`. The only source of pass/fail. |
| Git history | `ingest/git_parser.py` | Commits with their changed files, read only from a repository whose own `.git` is at the repo root, so it never reads the parent repository. Commit subjects naming `HVE-TASK-…` and plan steps become evidence. |
| OpenAPI / YAML / JSON | `assurance/contradictions.py` (`_structured_constraints`, `_structured_durations`) | `x-max-size` and `maxLength` on binary fields, size phrases in descriptions, `encoding.*.contentType`, and duration keys, values and phrases (step 16). |
| HTML/JSX | `assurance/contradictions.py` | `accept=` attributes for allowed file types. |
| Documents (`docs/` in the target repo) | Read by the agents' repository search (`agents/repo_tools.py`) | Free text. Not linked into the graph, so only the impact-analyst agent can find them. |
| Scripted decisions | `pipeline.run_demo`, `evaluation.evaluate` | `decisions.json`: approvals to replay in the CLI demo and evaluation, plus the change-request list. |
| Ground truth | `evaluation.py` | `ground_truth.json`, hand-written per dataset (§11). |

---

## 5. Data model

### 5.1 PostgreSQL system of record

PostgreSQL is authoritative (`db/models.py` docstring). The graph is a projection rebuilt from it. Tables (`__tablename__` in `db/models.py`):

| Table | Holds |
|---|---|
| `projects` | Project ID, name, dataset path, repository path |
| `runs` | Ingestion runs and their statistics |
| `source_documents` | Ingested BRD and change-request documents |
| `requirement_versions` | Append-only requirement versions: statement, content hash, status, classification, source pointer |
| `acceptance_criteria` | Criteria per version, each with its own `src_document` (migration 0007) |
| `artifacts` | Evidence artifacts (tasks, plan steps, code, tests, executions, review findings), stored as JSON; they mirror the current repository |
| `trace_links` | Links with type, status, source, confidence, evidence, creator, `stale_reason` and evidence hash |
| `findings` | Findings such as contradiction, unit ambiguity, orphan test, parse warning, `source-outdated` and `possible-missed-requirement`, with review status |
| `quality_assessments` | Per-version quality scores and issues |
| `approvals` | Approvals bound to requirement, version, approved content hash, approver, role, decision and timestamp |
| `change_requests` | Applied change requests and their diff |
| `impact_items` | Ranked impact items: category, confidence, evidence, decision, and `origin` (`deterministic` or `agent`, migration 0006) |
| `change_packages` | The JSON change package per change request |
| `hve_handoffs` | Handoff workspace, paths, base commit, file snapshot, stage, verdict, checks and progress; unique per (project, change request) (migration 0008) |
| `agent_runs` | One row per agent run, with the full trace (migration 0004) |
| `agent_proposals` | Agent proposals awaiting a human decision (migration 0005) |
| `audit_log` | Actor, action, target, before/after state and comment for every human action and every system change to requirement history |

Migrations live in `src/hve_assurance/db/migrations/versions/0001_initial_schema.py` through `0008_hve_handoffs.py`. They are applied by `hve-assurance db-upgrade`, and automatically when the API starts (CLAUDE.md, "Database").

### 5.2 Persistence rules

These rules live in `db/repository.py`:

- **Requirement versions are append-only.** A requirement with the same content hash keeps its row and its review state. A changed requirement gets version + 1, and the old row becomes `superseded` (CLAUDE.md invariant 2).
- **Re-ingesting an outdated BRD never undoes a change-request version** (`RequirementSync`).
- **Human link decisions are sticky across re-ingestion.** A rejected link stays rejected. A confirmed link stays confirmed unless deterministic evidence upgrades it to verified. Links that are no longer produced are deactivated, never deleted (`persist_links`).
- **A stale link clears only when its evidence's content hash changes** (`persist_links`, CLAUDE.md "Change requests").

### 5.3 Graph

The graph contract is in `graph/store.py`:

- Nodes have a unique `key`, one `label` and flat primitive properties.
- Edges are keyed by `(src, dst, rel_type)`.

**Node labels** (`graph/mapping.py`): Source, Requirement, AcceptanceCriterion, Decision, HVETask, PlanStep, CodeArtifact, TestCase, TestExecution, ReviewFinding, Approval, ChangeRequest.

**Relationship types** (`graph/mapping.py`): SUPPORTS, HAS_CRITERION, ADDRESSED_BY, HAS_PLAN_STEP, MODIFIES, TOUCHES_FILE, IMPLEMENTS, VERIFIES, TESTS, EXECUTES, CONCERNS, APPROVES, REFERENCES, MOTIVATES, CHANGES (change request → requirement version), IMPACTS.

**Versioned keys.** Requirement and criterion nodes are keyed per version, for example `REQ-014@v1` and `AC-014-01@v1`. `is_current` marks the latest version.

**Backends:**

| Backend | Implementation | Notes |
|---|---|---|
| In-memory | `graph/memory_store.py` | NetworkX MultiDiGraph with JSON persistence. The default (`HVE_GRAPH_BACKEND=memory`). |
| Neo4j | `graph/neo4j_store.py` | Generic `:Node` label plus the real label. Namespaced as `uid = "<project>::<key>"`. Labels and relationship types are validated; values are passed as parameters. |

Both backends must pass the same contract suite (`tests/graph/test_store_contract.py`).

`graph/sync.py` pushes each project's projection to Neo4j after every write. If Neo4j is down, the write still succeeds, `/api/health` reports the problem, and graph reads fall back to the in-memory projection.

### 5.4 Statuses and states

These enums are defined in `models.py`:

| Concept | Values |
|---|---|
| Classification | `explicit` (quote verified), `derived`, `ai-proposed` (no verified source passage) |
| Review status | `proposed-for-review`, `approved`, `rejected`, `superseded` |
| Link status | `proposed`, `confirmed` (a human accepted it), `verified` (deterministic evidence), `rejected`, `stale` |
| Approval status | `pending`, `approved`, `rejected`, `stale` |
| Severity | `info`, `low`, `medium`, `high`, `critical` |
| Impact category | `direct`, `indirect`, `possible`, `unaffected` |
| Assurance status | `green`, `amber`, `red` |

### 5.5 Content-hash staleness

`hashing.requirement_hash` covers only the statement and its criteria (ID and text). Whitespace is normalised, and the result is serialised as sorted-key compact JSON. Status, timestamps, confidence, approver and classification are excluded.

So any wording change makes an approval stale, and no metadata change does (`hashing.py`, `assurance/approvals.py`). An older approval stops counting as stale once someone approves the current hash (`assurance/rtm.py`; CLAUDE.md).

### 5.6 Fallbacks

- **Database.** `DATABASE_URL` is the system of record, and `HVE_DATABASE_URL` overrides it. With neither set, the app uses `sqlite:///.workspace/hve_assurance.db`. The UI header shows which database is in use (CLAUDE.md, "Database"; `db/session.py`).
- **Graph.** The default is the in-memory store. Neo4j is used only when `HVE_GRAPH_BACKEND=neo4j`.

---

## 6. End-to-end pipeline

The pipeline is orchestrated by `pipeline.py`:

- `ingest_and_extract`
- `ingest_repository`
- `analyse`
- `apply_change`
- `run_demo`

In the web app, ingestion goes through `api/service.py` (`run_ingestion`) into PostgreSQL. Below, **D** means deterministic and **AI** means LLM-driven when an LLM provider is selected (offline uses rules instead).

1. **BRD ingestion (D).** `ingest/brd_parser.py` splits the document into sections and blocks with line spans.
2. **Requirement and criterion extraction (AI or offline rules, then D verification).**
   - The provider proposes candidates.
   - `ai/extraction.py` verifies quotes (`textnorm.find_quote`), keeps explicit IDs only when they are on the source line, and assigns `REQ-X-<hash8>` IDs otherwise (`ids.derived_requirement_id`).
   - It generates criteria for requirements without source criteria; these are `ai-proposed`.
   - It reports `possible-missed-requirement` when a source paragraph with an explicit ID was not returned.
   - The LLM providers extract section by section, in chunks of 1,200 characters by default (`HVE_EXTRACTION_CHUNK_CHARS`, `ai/openai_compat.py`).
   - The **requirements-analyst agent** then does a second pass (§8.1).
3. **Repository ingestion (D).** HVE artifacts, code, tests, JUnit results and git history are parsed (§4).
4. **Linking (D, with AI proposals).** `ai/linking.py` builds links in this evidence order:
   1. exact stable IDs (plan `Requirements:` IDs, test-declared criterion IDs, review scope) → `verified`;
   2. explicit metadata (plan `References:` → `proposed`; changes `Files:` → `confirmed`);
   3. repository evidence (git commits naming the task, test imports, JUnit executions) → `verified`;
   4. rule or semantic recommendations from the provider for items without IDs → `proposed`;
   5. human confirmation in the UI.

   The **trace-investigator agent** then assesses open items (§8.2).
5. **RTM (D).** `assurance/rtm.py` builds one row per (current requirement version, criterion):
   - **Green:** approved requirement; verified implementation link; passing test evidence for every criterion; all links verified.
   - **Amber:** proposed or confirmed-but-unverified links; missing review; unapproved items; tests not run.
   - **Red:** missing test; failing test; unresolved contradiction or high-severity finding; stale evidence or stale approval.

   Exported as `rtm.csv` and `rtm.md` by the CLI, and through `/rtm` and `/rtm.csv` in the API.
6. **Coverage (D).** `assurance/coverage.py` reports, per requirement:
   - positive, negative and boundary coverage, and which kinds are backed by linked and passing tests;
   - advisory gaps: no positive case; no negative case for functional and security requirements; no boundary case when there is a numeric threshold;
   - acceptance-criterion coverage, passing-evidence coverage and the orphan-test count.
7. **Missing and orphan tests (D).**
   - A **missing test** is a source criterion with no non-rejected `VERIFIES` link.
   - An **orphan test** verifies no criterion and is reported as an `orphan-test` finding.
8. **Quality (D rules, optional AI review).** `assurance/quality.py` checks:
   - `vague-term`;
   - `missing-threshold`: performance or timing words with no threshold, or (from step 16) a vague claim with no measurable target;
   - `multiple-behaviours`;
   - `missing-failure-condition`;
   - `untestable` (no criteria).

   The score is advisory. An LLM review is merged in and labelled `source: ai`.
9. **Consistency and contradictions (D).** `assurance/contradictions.py` covers:
   - **Sizes**, with MB = 2^20 bytes. A match only under the decimal reading is a low-severity `unit-ambiguity`, not a contradiction (`assurance/units.py`).
   - **File types**, normalised: `application/pdf` → `pdf`, `jpeg` → `jpg`.
   - **Durations** (step 16): "7 days", "seven days", "one week", `HOLD_DAYS = 10`, `timedelta(...)`, ISO `PT168H`. A duration in code or a contract is compared only with the one requirement whose statement shares the most context words with it: at least 1 for a constant or key name, 2 for free text. Ties are skipped. Business days are never equated with calendar days.
   - **Scope rule** (sizes and types): if one requirement states a kind of constraint, every artifact of that kind is compared with it. If several do, each is compared only with files of the HVE tasks addressing it.
   - **Not covered:** counts, money amounts and logical comparisons such as `>=` versus `>` (§16).
10. **Change request handling and versioning (D).**
    - `ingest/cr_parser.py` parses the change request.
    - `assurance/versioning.apply_change_request` creates version + 1 with source quotes verified against the change-request document, plus a `ChangeDiff`. The diff holds the modified, added, removed and unchanged criteria, and the old and new hashes.
    - The diff also holds `constraint_changes` for `max-size`, `file-types` and (step 16) `duration`.
    - The old version becomes `superseded`. Links are carried to the new version and marked stale where the change invalidates them.
    - The change is applied through `POST /api/projects/{id}/change-requests` or `pipeline.apply_change`. Editing a requirement in the UI goes through the same path (`POST …/requirements/{rid}/edits`, producing IDs such as `EDIT-REQ-017-v2`).
11. **Impact analysis (D, with an AI agent for extra items).** `assurance/impact.py`, `analyse_impact`:
    - **Direct:** one hop from the old version or its criteria over non-proposed edges: the implementing HVE task, verifying tests, approvals, review findings and the source document.
    - **Indirect:** two hops, from task → plan step or file (only plan steps citing the requirement), or from test → imported code.
    - **Possible:** reached only through proposed links, or by a rule hit with no edge. Rule hits are:
      - an artifact declaring the old size, the old file types, or (step 16) the old duration;
      - a test hard-coding the old limit, or naming the old duration;
      - a file the same task touched for other requirements.
    - Traversal never exceeds two hops. Items rank by category, then confidence.
    - An LLM may add explanation text only (`explain_impact`).
    - **Outside the graph:** the **impact-analyst agent** may add `possible` items for files no link reaches, such as help documents. Each needs a verified citation and is marked `origin="agent"` (§8.3).
    - Every item stays `proposed` until a person marks it affected or not affected.
12. **Change package (D).** `assurance/change_package.py` contains:
    - `change_request_id`, `requirement_id`, from/to version;
    - old and new requirement, reason, requestor, category;
    - `constraint_changes`, `affected_criteria`, criteria with their change type;
    - `candidate_components`, `candidate_files` (with impact, confidence, why and origin), `documents_to_update`, `tests_to_review`;
    - `hve_tasks`, `stale_approvals`, `open_contradictions`, `open_questions`;
    - `required_validations`, `definition_of_done`;
    - `hve_boundary`, `trust_note`, `generated_at`, `source_documents`.

    Downloadable as JSON or Markdown (`…/package`, `…/package.md`).
13. **Handoff to HVE Core (D).** `hve_orchestrator.py` and `api/handoff_service.py`:
    - `prepare_workspace` makes a git clone of the bundled sample under `build/hve_workspace/<project>-<id>` (`HVE_WORKSPACE_DIR`). It becomes `project.repo_path`, and this is audited.
    - `write_handoff` writes the package under `.copilot-tracking/handoff/…` and commits it.
    - `snapshot` records file hashes.
    - A change request can be handed off only once.
14. **Progress tracking (D).**
    - `rpi_progress` finds RPI artifacts that mention the change-request ID as a whole word.
    - `stage` reports the furthest phase: handed-off, research, plan, changes or review.
15. **Closure check (D).** `closure_checks` runs after re-ingesting the workspace:

    | Check | Blocking | Passes when |
    |---|---|---|
    | `rpi` | yes | Research, plan, changes and review artifacts all reference the change request |
    | `review` | yes | No unresolved blocking review findings |
    | `criteria` | yes | Every criterion of the new version has a passing, linked test |
    | `stale` | yes | No stale evidence |
    | `contradictions` | yes | No contradictions |
    | `files` | yes | Every file confirmed as affected, and every undecided direct item, changed since the handoff |
    | `approval` | yes (status `human`) | The new version is approved by a person, bound to its content hash |
    | `candidates` | no (warn) | Undecided indirect or possible candidates are reported |
    | `source` | no (warn) | The BRD no longer states the superseded wording |

    The verdict is:
    - `closed` when no blocking check fails;
    - `awaiting-human` when only `human` checks remain;
    - `open` otherwise.

    The orchestrator never approves and never clears stale evidence.

---

## 7. AI layer

### 7.1 Provider interface

`ai/llm.py` defines `LLMProvider`. Its methods are listed in §3.1. `get_provider(name)` returns `offline`, `groq` or `azure`, according to `HVE_LLM_PROVIDER` or an explicit name.

Groq and Azure share `OpenAICompatibleProvider` in `ai/openai_compat.py`.

When a change request is applied without naming a provider, the provider used for ingestion is reused (`api/service.py`, `_change_provider`).

### 7.2 Azure and Groq

- **Groq.** `groq_provider` uses the OpenAI client with `GROQ_BASE_URL`, default `https://api.groq.com/openai/v1`, and `GROQ_MODEL`, default `openai/gpt-oss-120b`.
- **Azure.** `azure_provider` accepts both forms of endpoint:
  - an endpoint ending in `/openai/v1`, which uses the standard OpenAI client;
  - a classic endpoint, which uses `AzureOpenAI` with `AZURE_OPENAI_API_VERSION` (default `2024-10-21`).

  The deployment is `AZURE_OPENAI_DEPLOYMENT`. Recorded Azure results used deployment model `gpt-4.1` (the `model` field in `eval/holdout/*/first-run-azure.json`).
- **Structured-output fallback chain** (`ai/openai_compat.py` docstring):
  1. strict `json_schema` (the schema is made strict by `ai/schema_adapter.py`);
  2. JSON mode with the schema in the prompt;
  3. one retry with the validation error appended;
  4. a warning and an empty result. Results are never invented.
- **Rate limits.** Rate-limit errors are retried with back-off (`RATE_LIMIT_RETRIES`).
- **`hve-assurance llm-check --provider azure|groq`** checks DNS, chat, strict JSON schema and tool calling without printing secrets (`cli.py`).

### 7.3 Offline provider

`ai/offline.py` provides `OfflineProvider`. It is deterministic and makes no network calls.

**Why it exists:**

- The pipeline, tests, demo and Docker image run without credentials.
- It is the no-AI baseline that LLM providers are compared against.
- No data leaves the machine.

**How it works:**

- **Requirements.** A paragraph is a requirement if it starts with an `ABC-123`-style ID, or if a sentence uses a strong modal (*shall*, *must*, *should*, *is required to*). Weak modals (*may*, *will*, *can*) do not count.
- **Context sections are skipped (step 16).** Obligation-like sentences in sections titled Purpose, Background, Introduction, Overview, Scope, Glossary, Definitions, Assumptions, References and similar are skipped, unless they carry an explicit ID (`NON_NORMATIVE`, `_non_normative`).
- **Criteria.** List items after an "Acceptance criteria" lead-in, or starting with a criterion ID, become criteria of the nearest requirement.
- **Criterion kind.** Negative if the text says reject, deny, invalid, never, without or a 4xx code. Otherwise boundary if it says "or equal", "within" or "at most". Otherwise positive.
- **Link recommendations** are based on word overlap, with test names split into words.
- **Quality** uses rules; **impact explanations** use templates.
- **Integrity guard.** `tests/test_offline_integrity.py` fails if the offline rule modules contain `REQ-` or `kyc` (case-insensitive), so the rules cannot be tuned to the development dataset by name (CLAUDE.md invariant 7).

### 7.4 LLM response cache

`OpenAICompatibleProvider._cache_path` caches only answers that validated against their schema. The cache key is a sha256 of provider, model, schema name and messages. Re-ingesting unchanged inputs therefore costs no tokens, and an invalid answer is never replayed.

- The cache is on by default, at `.workspace/llm-cache` (`HVE_LLM_CACHE_DIR` overrides).
- `HVE_LLM_CACHE=off` disables it (`config.py`).
- The agents' `LLMBrain` caches per turn (`agents/runtime.py`).
- Recorded evaluation runs on held-out data were made with the cache off: `llm_cache_hits = 0` in each result file.

### 7.5 Prompts

`ai/prompts.py` defines:

- `SYSTEM_BASE`
- `EXTRACT`
- `GENERATE_CRITERIA`
- `RECOMMEND_LINKS`
- `QUALITY`
- `EXPLAIN_IMPACT`

Each restates the trust model. The extraction prompt says background, purpose, scope notes, glossary entries and assumptions are not requirements.

### 7.6 Verifying LLM output

- **Source-quote rule.** A requirement or criterion counts as "from source" only if its quote is found in the document after normalisation (`textnorm.py`: smart quotes and dashes to ASCII, emphasis dropped, lines joined, whitespace collapsed, casefolded). The match yields the original line span.
- **Criterion-block rule (step 16).** A criterion without an ID must also be a list item under its own requirement. A model that quotes the requirement statement, or any other passage, gets its "criterion" relabelled `ai-proposed` (`ai/extraction.py`, `_in_criteria_block`).
- **IDs.** Explicit IDs must be on the source line. Otherwise `REQ-X-<hash8>` or `AC-<req>-G<hash8>` is used (`ids.py`). IDs are never derived from extraction order.
- **Links.** Semantic proposals are always `proposed` (CLAUDE.md invariant 3).
- **Agent citations.** These are checked at the cited lines (§8).

---

## 8. Agents

All three agents run on `agents/runtime.py`, a bounded reason → act → observe loop:

- **Tools are read-only.** An agent sees repository text files and requirement documents, with no filesystem paths and no writes (`agents/repo_tools.py`).
- **The final answer is a `submit` call** validated by pydantic. Tool parameter schemas are pydantic's own, not the all-required strict form, because Groq validates tool arguments server-side (CLAUDE.md).
- **Two brains drive the same tools:**
  - `LLMBrain` for Groq or Azure tool calling;
  - `ScriptedBrain`, a deterministic generator policy used offline and in tests.

  `brain_for(provider, policy)` picks the LLM brain when the provider has an OpenAI-compatible client.
- **Budgets.** The default `Agent` budget is 20 steps and 40 tool calls. Each agent overrides it (below).
- **Error handling:**
  - When the tool-call budget is exhausted, the agent is told to submit.
  - When the step budget is reached, the run stops with a note.
  - If the provider rejects the model's tool calls three times in a row, the run raises `RuntimeError("the model's tool calls were rejected three times in a row")`. Each rejection is fed back to the model first.
- **Storage.** Every run is stored in `agent_runs` with its full trace and listed on the Agent runs page.

### 8.1 Requirements analyst (`agents/requirements_analyst.py`)

- **Goal:** make extraction complete after the first pass.
- **Tools:** `list_sections`, `read_section`, `completeness_check`, `verify_quote`, plus `submit`.
  - `completeness_check` reports explicit IDs that were missed, and uncovered obligation sentences outside context sections (that exclusion was added in step 16).
- **Guardrails:** it submits passages only. `integrate()` runs them through `ai/extraction.py`, so quotes are verified and IDs checked like first-pass output. It never edits or deletes requirements. Added requirements carry the warning "Added by the requirements-analyst agent (run …)".
- **Scripted brain:** closes the gaps that `completeness_check` reports.

### 8.2 Trace investigator (`agents/trace_investigator.py`)

- **Goal:** examine open items after linking:
  - proposed `VERIFIES` and `ADDRESSED_BY` links;
  - source criteria with no test;
  - orphan tests.
- **Tools:** `list_open_items`, `get_criterion`, `get_requirement`, `read_test`, `read_plan_step`, `read_file`, `search_repo`, `find_criteria`, `check_test_stub`, plus `submit`.
- **Budgets:**
  - 40 steps and 80 tool calls per run;
  - per item: 6 steps for a link, 10 for a criterion, 6 for an orphan, and 16 tool calls (`ITEM_MAX_STEPS`, `ITEM_MAX_TOOL_CALLS`).
  - With an LLM, it runs one short conversation per item.
- **Outputs:**
  - a verdict per proposed link (supports, contradicts or insufficient) with cited evidence;
  - draft tests for untested criteria;
  - for each orphan test, a matching criterion or none.
- **Guardrails:**
  - `review()` verifies every citation.
  - Draft tests must parse, declare their criterion and import only resolvable modules (`check_test_stub`).
  - Proposals go to `agent_proposals` and never change a link or the repository.
  - Accepted draft tests are meant for HVE Core to implement.

### 8.3 Impact analyst (`agents/impact_analyst.py`)

- **Goal:** find affected artifacts that no trace link reaches, such as help documents and support text.
- **Tools:** `get_change`, `list_impact`, `search_repo`, `read_file`, `graph_neighbors`, plus `submit`.
- **Budget:** 14 steps and 30 tool calls.
- **Scripted brain:** searches for `old_value_patterns(diff)`:
  - old sizes as text or bytes;
  - "only <old types>" phrases;
  - (step 16) every common spelling of an old duration ("21 days", "three weeks", `P21D` and so on, from `units.duration_text_patterns`).

  It cites the first hit per uncovered file and skips historical files.
- **Guardrails:**
  - `review()` requires the cited passage at the cited lines, an existing file, and a file not already in the impact list.
  - What passes becomes a `possible` item with `origin="agent"`.
  - It never removes or re-categorises deterministic items.
- **When it runs:** after `analyse_impact`, for every change request.

---

## 9. Interfaces

### 9.1 CLI (`hve-assurance`, `src/hve_assurance/cli.py`)

| Command | Purpose |
|---|---|
| `version` | Print the version. |
| `demo` | Run the end-to-end scenario offline (or with `--llm`, `--backend neo4j`) and write the RTM and reports to `out/`. |
| `evaluate` | Evaluate against a dataset's ground truth (`--dataset`, `--llm`, `--record-first-run`). Saves results under `eval/results/<dataset>/`. |
| `serve` | Run the FastAPI backend, which also serves the built React app from `web/dist`. |
| `llm-check` | Check an LLM provider end to end (DNS, auth, strict JSON schema, tool calling) without printing secrets. |
| `db-upgrade` | Apply Alembic migrations to `DATABASE_URL` / `HVE_DATABASE_URL`. |
| `handoff` | Hand an applied change request's package to HVE Core (`--actor`, `--project`). |
| `closure-check` | Re-ingest the workspace and check the definition of done. Exit code 0 when closed, 3 when not closed, 1 on error. |
| `openapi` | Write the OpenAPI schema used to generate the React client types. |

The evaluation script is `python eval/evaluate.py --llm offline|groq|azure [--dataset data/<name>] [--record-first-run] [--list]`.

### 9.2 API (`src/hve_assurance/api/app.py`; 40 routes; docs at `/docs`)

| Area | Routes |
|---|---|
| System | `GET /api/health`: database backend and fallback, graph backend and health, LLM provider, version |
| Projects | `GET`/`POST /api/projects`; `GET`/`POST /api/projects/{id}/runs` (POST runs an ingestion) |
| Assurance | `GET …/dashboard`, `…/requirements`, `…/requirements/{rid}`, `…/rtm`, `…/rtm.csv`, `…/graph`, `…/coverage`, `…/consistency`, `…/quality`, `…/findings` |
| Review | `GET …/links`; `PATCH …/links/{link_id}` (confirm, reject or reset; 409 on confirming a stale link); `PATCH …/findings/{id}`; `GET …/audit` |
| Governance | `GET …/approvals`; `POST …/requirements/{rid}/approvals`; `POST …/requirements/{rid}/edits` (creates a new version) |
| Change | `GET …/change-requests`; `GET …/change-requests/available`; `POST …/change-requests` (apply); `GET …/change-requests/{cr}`; `PATCH …/change-requests/{cr}/impact/{item}`; `GET …/package`; `GET …/package.md` |
| Orchestration | `GET …/handoffs`; `GET`/`POST …/change-requests/{cr}/handoff`; `POST …/handoff/check` (202: the check runs in the background; poll the handoff until `check_running` is false, then read `verdict` or `check_error`) |
| Agents | `GET …/agent-runs`; `GET …/agent-runs/{run}`; `GET …/agent-proposals`; `PATCH …/agent-proposals/{id}`; `GET …/agent-proposals/{id}/draft.py` |
| Evaluation | `GET /api/evaluation` (datasets with first-run and latest results); `POST /api/evaluation/runs` (offline evaluation of a named dataset; LLM providers run from the CLI only) |

**One long write per project.** Ingestion, applying or editing a change, handing off and the closure check each hold the project's slot (`api/jobs.py`). A second one while the first runs gets **409** with who started what and when, instead of colliding on unique keys. The state is in process memory, which fits the single `hve-assurance serve` process.

`…` stands for `/api/projects/{project_id}`. The default project is `KYC-POC`, pointing at `data/kyc_poc` (`api/service.py`, `DEFAULT_PROJECT`).

### 9.3 UI pages (`web/src/pages/`, routes in `web/src/main.tsx`)

| Page (route) | What it shows | What a user can do |
|---|---|---|
| Dashboard (`/`) | The last ingestion, requirement and RTM counts, seeded problems, governance (approvals, change requests) | Choose an AI provider and run ingestion (in the header) |
| Requirements (`/requirements`) | Every requirement with ID, version, status and classification | Open a requirement |
| Requirement detail (`/requirements/:rid`) | Highlighted source passage, criteria with tests and JUnit results, HVE task, plan steps, files, review findings, a trace graph, approvals | Approve or reject the current version (as a named reviewer); edit it, which creates a new version |
| Traceability matrix (`/rtm`) | RTM rows with green/amber/red and reasons | Download CSV |
| Trace graph (`/graph`) | The graph (React Flow); reads from Neo4j when it is configured | Browse |
| Link review (`/links`) | Proposed and other links, with the trace investigator's verdict and whether its evidence was verified | Confirm, reject or reset. Verified links are locked; stale links cannot be confirmed. |
| Change impact (`/changes`) | Applied and available change requests | Apply a change request (with confirmation) |
| Change detail (`/changes/:crId`) | The diff, stale approvals, ranked impact items (direct, indirect, possible; agent items marked), contradictions against the new version, the change package, the HVE handoff panel | Mark items affected or not affected; "Confirm all direct"; download the package; hand off to HVE Core; run the closure check |
| HVE handoffs (`/handoffs`) | Every handed-off change, its RPI stage and verdict | Open the change |
| Agent runs (`/agents`, `/agents/:runId`) | Each run's model, tool calls, submission, and what verification kept or dropped | Inspect |
| Trace investigation (`/investigation`) | Link verdicts, draft tests, orphan-test reviews | Accept, dismiss or reset proposals; view the draft test |
| Test coverage (`/coverage`) | Positive, negative and boundary coverage; passing evidence | View |
| Consistency (`/consistency`) | Contradictions and unit ambiguities | View |
| Requirement quality (`/quality`) | Scores and issues (rule and AI labelled separately) | Filter to requirements with issues |
| Findings (`/findings`) | All active findings | Dismiss, resolve or reopen |
| Audit log (`/audit`) | Actor, action, target, before/after and comment for every decision | View |
| Evaluation (`/evaluation`) | Each dataset (development or held-out), its ground-truth sha256, first runs and latest runs with target status | Run the offline evaluation |

UI rules come from `design-system/hve-assurance/MASTER.md` and CLAUDE.md:

- tokens only, no hard-coded hex values;
- Phosphor icons only;
- status always as icon plus text;
- visible focus rings and reduced-motion support;
- no horizontal scroll at 375px.

---

## 10. Configuration and deployment

### 10.1 Settings by name

The settings live in `config.py` and `.env.example`. Values are not shown here.

| Name | Effect |
|---|---|
| `HVE_LLM_PROVIDER` | Default provider: `offline` (default), `groq` or `azure` |
| `GROQ_API_KEY`, `GROQ_MODEL`, `GROQ_BASE_URL` | Groq credentials, model and endpoint |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_API_VERSION` | Azure OpenAI connection |
| `HVE_LLM_CACHE`, `HVE_LLM_CACHE_DIR` | LLM response cache: on/off and location |
| `HVE_EXTRACTION_CHUNK_CHARS` | Extraction chunk size for LLM providers |
| `DATABASE_URL`, `HVE_DATABASE_URL` | System-of-record database; the second overrides the first |
| `TEST_DATABASE_URL` | PostgreSQL database for the API tests. It is wiped. |
| `HVE_GRAPH_BACKEND` | `memory` (default) or `neo4j` |
| `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` | Neo4j connection. The development login is documented in CLAUDE.md. |
| `HVE_WORKSPACE_DIR` | Where handoff workspaces are created (default `build/hve_workspace`) |
| `HVE_ROOT` | Project root for non-editable installs (`/app` in Docker) |
| `HVE_HOST`, `HVE_PORT` | API bind address and port (default 127.0.0.1:8000) |
| `HVE_PG_PASSWORD` | Optional override of the Docker PostgreSQL password (`docker-compose.yml`) |

### 10.2 Docker Compose

`docker-compose.yml` defines three services:

| Service | Image | Host ports | Notes |
|---|---|---|---|
| `postgres` | `postgres:16` | 5433 → 5432 | Database `hve_assurance`, user `hve` |
| `neo4j` | `neo4j:5-community` | 7474 (browser), 7687 (bolt) | |
| `app` | Built from `Dockerfile` | 8080 → 8000 | Sets `DATABASE_URL` to the postgres service and `HVE_GRAPH_BACKEND=neo4j`; passes through the LLM settings (default provider offline) |

The image:

- builds the React app;
- copies `src/`, `data/`, `scripts/` and `eval/` (with `eval/results/` excluded by `.dockerignore`);
- runs `scripts/build_sample_repo.py --all`.

Compose reads `.env` and fails on lines that are not `KEY=VALUE`, so CLAUDE.md says to pass a clean `--env-file`.

### 10.3 Running the stack

- **Local development:**
  1. Create `.venv` (Python 3.14) and run `./.venv/Scripts/python -m pip install -e .[dev]`.
  2. Run `python scripts/build_sample_repo.py --all`.
  3. Run `hve-assurance serve` (port 8000), or for development, `cd web && npm run dev` (port 5173, proxying `/api`).

  After an API schema change, run `hve-assurance openapi && (cd web && npm run gen:api)`.
- **Docker:** `docker compose --env-file <clean env> up -d --build`, then open http://localhost:8080.
- **Azure (step 18):** `python scripts/deploy_azure.py` deploys the same compose stack to one VM (`infra/main.bicep`, `infra/vm/`, details in `infra/README.md`). It runs in South India, inside the existing sandbox resource group.
  - The request path is Caddy (HTTPS, Let's Encrypt), then oauth2-proxy (Microsoft Entra ID, single tenant), then the app, PostgreSQL and Neo4j.
  - Secrets are in Key Vault and the VM reads them with its managed identity into RAM-only storage.
  - PostgreSQL and Neo4j data live on a separate data disk.
  - Only ports 80 and 443 are open.
  - The VM deallocates itself at 22:00 IST.
  - The sandbox policy ruled out Container Apps and Azure Database for PostgreSQL.
- **Migrations:** `hve-assurance db-upgrade`, or automatic on API start. New migrations are autogenerated with Alembic and then reviewed by hand (CLAUDE.md).

### 10.4 Sample-repository builder

`scripts/build_sample_repo.py` copies `data/<dataset>/repo` to `build/<dataset>_repo` (gitignored). It runs `git init`, replays the commits listed in `data/<dataset>/sample_repo.json`, and runs the sample tests to produce `test-results/junit.xml`.

- `--dataset data/<name>` builds one dataset; `--all` builds every dataset.
- `--update-data-junit` copies the fresh JUnit file back into `data/`.
- A `.git` folder is never created inside `data/`.

---

## 11. Datasets

All datasets are synthetic. Each has a hand-written `ground_truth.json`, scored by `evaluation.py`. The counts below come from each `ground_truth.json`.

| | `kyc_poc` | `rx_refill_holdout` | `library_holdout2` |
|---|---|---|---|
| Role | Development (written by the same team as the system) | First held-out set | Current held-out set |
| Domain | Bank customers uploading KYC (know-your-customer) documents | Online repeat-prescription refills at a fictional pharmacy | Public library lending |
| Requirements / untagged | 10 / 2 | 11 / 2 | 11 / 2 |
| Source criteria | 13 | 16 | 18 |
| Tests | 13 | 16 | 16 |
| Failing test | `test_infected_document_never_stored` | `test_request_on_expiry_date_accepted` (the code uses `>=` where the expiry date itself is valid) | `test_member_owing_exactly_threshold_can_borrow` (`>=` where the rule says "exceed") |
| Orphan tests | `test_filename_sanitized` | `test_phone_number_normalised_to_e164`, `test_reminder_sent_seven_days_before_supply_end` | `test_item_barcode_check_digit_validated` |
| Untested criteria | AC-018-01, AC-018-02 | AC-105-02, AC-106-01 | AC-201-02, AC-208-01, AC-208-02 |
| Seeded inconsistencies | REQ-014 vs `frontend/upload_form.js` (accepts JPG); REQ-014 vs `api/openapi.yaml` (10 MB) | REQ-103 vs `web/refill_form.js` (time window); REQ-106 vs `api/openapi.yaml` (hold period) | REQ-202 vs `frontend/account_page.js` (maximum loans); REQ-207 vs `api/openapi.yaml` (pickup window); REQ-205 vs `docs/member-guide.md` (fine rate); REQ-208 vs `src/circulation/config.py` (reminder lead time); REQ-206 vs `src/circulation/fines.py` (fine threshold) |
| Trap sentence (not a requirement) | "Regulators may revise document thresholds in future" | "Under most dispensing agreements the pharmacy must absorb the cost of…" | "Members should return items in the condition in which they borrowed them" |
| Vague requirement | REQ-017 ("upload documents quickly") | REQ-108 | REQ-209 |
| HVE tasks | HVE-TASK-007 (Defects found), HVE-TASK-008 (Conformant) | HVE-TASK-021 (Defects found), HVE-TASK-022 (Residual work) | HVE-TASK-031 (Defects found), HVE-TASK-032 (Residual work) |
| Change request | CR-002 on REQ-014: "PDF … maximum 5 MB" → "PDF, JPG or PNG … maximum 10 MB" | CR-031 on REQ-103: refill no earlier than 7 days before supply end → 5 days, or 2 days for a controlled medication | CR-041 on REQ-204: up to 2 renewals of 21 days from the current due date → up to 3 renewals, each setting the due date 14 days after renewal |
| Criteria modified | AC-014-01, -02, -03 | AC-103-01, -02, -04 (new) | AC-204-01, -02, -04 (new) |
| Expected impact (direct / indirect / possible; outside graph) | 20 (6 / 4 / 10; 2) | 17 (7 / 4 / 6; 2) | 13 (6 / 4 / 3; 2) |
| Scripted approvals (`decisions.json`) | REQ-011, REQ-014, REQ-016 (v1) | REQ-101, REQ-103, REQ-106 (v1) | REQ-202, REQ-204, REQ-206 (v1) |
| Frozen | 2026-11-19 | Commit `646607f` | Commit `3e52c0f` |

The KYC sample's seeded defects must stay in place (CLAUDE.md), and `data/kyc_poc/brd/KYC_BRD_v1.md` must stay at v1. It is the baseline for the demo and the evaluation.

### 11.1 Held-out protocol

The protocol is described in `docs/metrics.md`, "Held-out dataset (step 15)", and CLAUDE.md:

1. **Blind authoring.** A separate agent wrote each held-out dataset. It read only the input formats, `docs/metrics.md`, and `data/kyc_poc` as a format example. It did not read `src/` or `tests/`, and it did not run the system. The library author also did not see the pharmacy dataset. Each ground truth's `_meta.notes` records this.
2. **Frozen before the first run.** The ground truth carries `_meta.held_out: true` and was committed before the system ever ran on it (`646607f`, `3e52c0f`). Only one field was filled in between authoring and the freeze: the `expected_id` of untagged requirements, computed with `ids.derived_requirement_id`. Corrections after the freeze are allowed only for factual errors against the dataset's own files, and are listed in `_meta.corrections`. Both lists are currently empty.
3. **First runs are never overwritten.** `--record-first-run` writes the tracked `eval/holdout/<dataset>/first-run-<provider>.json` and refuses to overwrite it (`evaluation.save_result`). Every result stores the ground-truth sha256, with line endings normalised (`ground_truth_digest`).
4. **Fixes are labelled.** Results after code changed in response to a held-out run are "after fixes" and are not held-out evidence. `rx_refill_holdout` has lost its held-out status this way; `library_holdout2` is the current held-out set.

---

## 12. Evaluation

### 12.1 Metrics

Metric definitions are fixed in `docs/metrics.md` and computed in `src/hve_assurance/evaluation.py` (`evaluate`, `METRIC_ROWS`). The evaluator:

1. ingests the dataset;
2. runs the analysis;
3. replays `decisions.json`;
4. applies the change request;
5. scores the results.

| # | Metric | How it is computed | Target |
|---|---|---|---|
| 1–2 | Requirement extraction precision / recall | Ground-truth requirements matched by ID, or by overlapping line span when untagged | — |
| 3 | Provenance coverage | Extracted requirements with a verified source span, or labelled `ai-proposed`, divided by all extracted | ≥ 95% |
| 4 | Source-criterion recall | Ground-truth criteria extracted under the right requirement with origin `source` | — |
| 5 | Test → criterion links P / R | Predicted = non-rejected `VERIFIES` links, compared with ground-truth `tests` pairs | — |
| 6 | Missing-test detection | Source criteria with no non-rejected `VERIFIES` link, compared with ground-truth `missing_tests` | Recall ≥ 90% |
| 7 | Failing / orphan test detection | Failing tests from JUnit; `orphan-test` findings | — |
| 8 | Contradiction detection | (requirement, artifact) pairs of kind `contradiction`, compared with ground-truth `inconsistencies` | — |
| 9 | Impact recall | Expected impact entries matched by at least one item (same label, and a title equal to or starting with `match`) | ≥ 80% |
| 9b | Impact recall without agents | The same, using deterministic items only | — |
| 10 | Impact precision | Impact items matching an expected entry, divided by all items | ≥ 75% |
| 11 | Impact category accuracy | Matched items with the correct category | — |
| 12 | Stale-approval detection | Ground-truth stale approvals reported stale; false stale count | 100%, 0 false |
| 13 | Change-package completeness | 12 required fields present, plus `affected_criteria` equal to the ground truth | 100% |
| 14 | Quality-rule recall | Required quality issues reported | — |
| 15 | Time to RTM and impact report | Wall-clock time of the automated run | ≥ 50% reduction versus manual: **not measured** |

Matching rules, the MB convention, and the note that the manual baseline must never be estimated are in `docs/metrics.md`.

### 12.2 Recorded results

Azure means deployment model `gpt-4.1`. "Cache off" means `llm_cache_hits = 0` in the file. ✗ marks a missed target.

**Development dataset (`kyc_poc`).** These files live in the gitignored `eval/results/kyc_poc/`:

- `azure-latest.json` (2026-11-23, after step 16, 12 LLM calls, cache off);
- `offline-latest.json` (2026-11-23, after step 16);
- `groq-latest.json` (2026-11-20, model `openai/gpt-oss-120b`, before the agents existed).

The README's main table records the same figures.

| Metric | Offline | Azure | Groq (old run) |
|---|---|---|---|
| Extraction P / R | 100% / 100% | 100% / 100% | 100% / 100% |
| Provenance coverage | 100% | 100% | 100% |
| Test → criterion links P / R | 100% / 100% | 100% / 100% | 100% / 100% |
| Missing-test detection R / P | 100% / 100% | 100% / 100% | 100% / 100% |
| Contradiction detection P / R | 100% / 100% | 100% / 100% | 100% / 100% |
| Impact recall / precision | 100% / 100% | 100% / 100% | 100% / 100% (scored before the 2 outside-graph entries existed, per README) |
| Impact recall without agents | 90.0% | 90.0% | n/a |
| Stale-approval detection | 100%, 0 false | 100%, 0 false | 100%, 0 false |
| Package completeness / quality-rule recall | 100% / 100% | 100% / 100% | 100% / 100% |
| Time: analysis / change | 1.29 s / 0.04 s | 33.84 s / 26.71 s | 122.36 s / 24.16 s |

**Pharmacy dataset (`rx_refill_holdout`).**

- First runs: `eval/holdout/rx_refill_holdout/first-run-{offline,azure}.json`, 2026-11-23, Azure 14 LLM calls, cache off.
- After step 16: `after-step16-{offline,azure}.json`, Azure 13 calls, cache off.

| Metric | Offline first | Offline after | Azure first | Azure after |
|---|---|---|---|---|
| Extraction P / R | 91.7% / 100% | 100% / 100% | 100% / 100% | 100% / 100% |
| Provenance coverage | 100% | 100% | 100% | 100% |
| Source-criterion precision (from the result file) | 100% | 100% | 84.2% | 100% |
| Links P / R | 92.3% / 85.7% | 92.3% / 85.7% | 100% / 100% | 100% / 100% |
| Missing-test R / P | 100% / 50% | 100% / 50% | 100% / 40% | 100% / 100% |
| Failing / orphan recall | 100% / 50% | 100% / 50% | 100% / 100% | 100% / 100% |
| Contradiction recall | 0% (0 of 2) | 100% (2 of 2) | 0% (0 of 2) | 100% (2 of 2) |
| Impact recall | ✗ 76.5% | 94.1% | 82.3% | 94.1% |
| Impact precision | 81.2% | 84.2% | 82.3% | 84.2% |
| Impact recall without agents / agent items correct | 76.5% / 0 of 0 | 82.3% / 2 of 2 | 64.7% / 3 of 3 | 82.3% / 2 of 2 |
| Stale-approval detection | 100%, 0 false | 100%, 0 false | 100%, 0 false | 100%, 0 false |
| Package completeness | 100% | 100% | 100% | 100% |
| Quality-rule recall | 66.7% | 100% | 66.7% | 100% |
| All targets met | no | yes | yes | yes |

What the after-fixes runs still miss:

- Both providers miss `test_controlled_refill_goes_to_pharmacist_queue`.
- Both list `src/refills/models.py`, `api.py` and `audit.py`, which the ground truth does not expect.

**Library dataset (`library_holdout2`).** First runs only: `eval/holdout/library_holdout2/first-run-{offline,azure}.json`, 2026-11-23, Azure 14 LLM calls, cache off.

| Metric | Offline | Azure |
|---|---|---|
| Extraction P / R | 100% / 100% | 100% / 100% |
| Provenance coverage | 100% | 100% |
| Links P / R | 86.7% / 86.7% | 100% / 100% |
| Missing-test R / P | 100% / 75% | 100% / 100% |
| Failing / orphan recall | 100% / 0% | 100% / 100% |
| Contradiction recall | 0% (0 of 5) | 0% (0 of 5) |
| Impact recall | 100% | 84.6% |
| Impact precision | 76.5% | ✗ 73.3% |
| Impact recall without agents / agent items correct | 84.6% / 2 of 2 | 84.6% / 0 of 0 |
| Impact category accuracy | 84.6% | 81.8% |
| Stale-approval detection | 100%, 0 false | 100%, 0 false |
| Package completeness / quality-rule recall | 100% / 100% | 100% / 100% |
| Time: analysis / change | 1.24 s / 0.08 s | 39.09 s / 27.49 s |
| All targets met | yes | no (impact precision) |

What the library runs missed or over-flagged:

- **Azure** missed `docs/member-guide.md` and `docs/desk-staff-handbook.md`. Its impact agent proposed nothing on this run.
- **Both providers** listed four items the ground truth does not expect:
  - `test_item_with_waiting_hold_cannot_be_renewed`;
  - `holds.py`, `library_calendar.py` and `fines.py`.
- **Both providers found 0 of the 5 contradictions.** Three are not durations: a count, money, and `>=` versus `>`. Two are durations the step-16 rule cannot read: the unit sits mid-name in `REMINDER_DAYS_BEFORE_DUE`, and the pickup window is an OpenAPI `default:` under a `pickupDays` property. That reading of the misses is in README "Second held-out dataset".

### 12.3 What counts as evidence

| Result | Status |
|---|---|
| `library_holdout2` first runs | **Genuine held-out evidence** for the current system, written after step 16 by an author who saw neither the code nor the pharmacy dataset. |
| `rx_refill_holdout` first runs | **Genuine held-out evidence for the system as it was before step 16.** |
| `rx_refill_holdout` after-step16 runs | **Not held-out evidence.** The fixes were made after seeing that dataset's results. They were designed as general rules, tested on synthetic examples, and made without consulting its answers. |
| `kyc_poc` results | **Development results only.** The same team wrote the data and the system. |
| Time reduction | **Not measured.** No manual baseline exists. |

---

## 13. Build history

The hashes below come from `git log`. Steps were committed one at a time, each after a passing test run (CLAUDE.md, "Workflow rules").

| Commit | Step |
|---|---|
| `c0916fa` | Step 1: scaffolding (models, hashing, IDs, text normalisation, docs) |
| `cd4704d` | Step 2: minimal KYC dataset and ground truth |
| `5350ab7` | Step 3: vertical slice (BRD → extraction → in-memory graph → RTM → demo CLI) |
| `c387e44` | Step 4: HVE, JUnit, code and git parsers; full dataset; linking |
| `8945efd` | Step 4b: web app foundation (FastAPI, PostgreSQL system of record, React) |
| `b59df80` | Step 5: coverage, consistency, quality; Groq provider; design system |
| `5e53d03` | Step 6: change requests, versioning, approvals, impact analysis, change package |
| `4bd5661` | Step 7: Neo4j graph backend |
| `e1fea6d` | Step 8: LLM providers (Groq first, Azure ready) |
| `cae4411` | Step 9: UI completion (requirement editing, finding decisions, accessibility) |
| `52bcd51` | Step 10: evaluation, PostgreSQL verification, Docker full stack, README |
| `5fe4bab`, `42319f6` | Groq evaluation fixes (section-wise extraction, missed-requirement check); demo recorder |
| `1a26f85` | Step 11: agent runtime and requirements-analyst agent |
| `7e62e67` | Step 12: trace-investigator agent |
| `b7636b6` | Step 13: impact-analyst agent |
| `3783c8c` … `b1d7223` | Fixes and documentation: per-criterion source document, Azure v1 endpoints, `llm-check`, recorder, Azure results |
| `fc46e23` | Step 14: HVE orchestrator (handoff and closure check) |
| `d384ca4` | Polish: `handoff` / `closure-check` CLI, BRD-update test, live Groq agent results |
| `646607f` | Step 15a: pharmacy held-out dataset, ground truth frozen |
| `5930e6f` | Step 15: pharmacy first runs; Evaluation page and API |
| `ad139bc` | Step 16: general fixes for the gaps the pharmacy run exposed |
| `3e52c0f` | Step 17a: library held-out dataset, ground truth frozen |
| `a74aae2` | Step 17: library first runs |
| `1748551` | Docs: this overview; README, CLAUDE.md and impact docstring brought up to date |
| (step 18 commit) | Step 18: Azure deployment (one VM, Docker Compose, Entra login, Key Vault) |

The original plan covered steps 1–10, with step 4b inserted. Steps 11–18 were added later, at the user's request.

---

## 14. Testing

- **Count.** 263 tests are collected (`pytest --collect-only`). The last recorded full run passed all 263 before commit `3e52c0f`. Run them with `./.venv/Scripts/python -m pytest`.
- **Scope.** Only `tests/` is collected (`pyproject.toml`, `testpaths` / `norecursedirs`). Each dataset's sample repository contains a deliberately failing test, which is excluded.
- **Organisation.** There are 28 files. The larger ones are:
  - `tests/api/test_api.py`: 68 tests, the API and system of record;
  - `tests/graph/test_store_contract.py`: 28 tests, the graph contract run on both backends;
  - `test_consistency.py`: 14;
  - `test_generalisation_fixes.py`: 11, step 16;
  - `test_llm_provider.py`: 11;
  - `test_agents.py` and `test_extraction.py`: 10 each.

  Others cover parsers, IDs, hashing, linking, RTM, change and impact, each agent, the orchestrator, the CLI handoff, migrations and evaluation.
- **External services:**
  - API tests always run on SQLite. They also run on PostgreSQL when `TEST_DATABASE_URL` connects; that database is wiped.
  - The Neo4j variants run only when Neo4j is reachable.
  - Live Groq tests run only when `GROQ_API_KEY` is set.
  - The sample-repo git test needs `git`.
- **Guards:**
  - `tests/test_offline_integrity.py` forbids `REQ-` and `kyc` in the offline rule modules.
  - `tests/test_evaluation.py` fails if the offline baseline misses any target on `kyc_poc`, and checks that first-run results are never overwritten.
- **Browser and accessibility checks.** `python scripts/e2e/run_all.py --base <url>` uses Playwright with an installed Edge or Chrome, and `web/node_modules/axe-core`. On every page it checks for:
  - no console errors or HTTP 5xx responses;
  - a descriptive title;
  - no glyph icons;
  - no horizontal scroll at 375px;
  - zero axe WCAG 2.2 A/AA violations in light and dark mode.

  The last recorded run (step 15) passed, including `/evaluation`. It has not been re-run since step 16, and step 16 changed no UI.

---

## 15. Demo

### 15.1 Flow

The demo applies CR-002 to the KYC dataset. It is described in README "Demo script"; `scripts/demo/record_demo.py` records 27 steps.

1. **Ingest** with a chosen provider. The dashboard shows 10 requirements, 2 missing tests, 1 failing test, 1 orphan test and 2 contradictions.
2. **Drill down** on REQ-015 (red: failing malware test, high-severity review finding RV-001). Show Consistency (the frontend accepts JPG; OpenAPI declares 10 MB), Coverage and Quality (REQ-017 is vague).
3. **Link review.** Confirm a proposed link as `qa.lead`. In Trace investigation, accept a draft test.
4. **Approve** REQ-014 v1 as `pat.po`.
5. **Apply CR-002:**
   - v2 is created, v1 is superseded, and the v1 approval goes stale;
   - impact items are ranked, and the agent adds the customer FAQ and support macros with verified citations;
   - confirm all direct items, mark `storage.py` not affected, and download the change package.
6. **Hand off** to HVE Core. Run the simulator with `--leave-out docs/support-macros.md`. The closure check reports **Open**: the gap, the stale HVE-TASK-007 link, and the missing v2 approval.
7. **Finish:**
   - run the simulator again without leaving anything out;
   - reject the stale task link;
   - approve v2;
   - run the closure check again: **Closed: definition of done met**.
8. **Close out:** edit REQ-017 so that it becomes measurable (a new version; the quality score rises), then show Agent runs, the graph, the audit log and the Evaluation page.

The CLI equivalent is `hve-assurance demo`. It replays `decisions.json` and writes `out/rtm.md`, `out/change/CR-002-impact.json` and `out/change/CR-002-package.{json,md}`.

### 15.2 What the simulator stands in for

The real HVE Core runs `rpi-research`, `rpi-plan`, `rpi-implement` and `rpi-review` as Copilot agents in VS Code; it cannot be driven from this repository.

`scripts/hve_core_simulator.py` copies the prepared files from `data/kyc_poc/hve_simulation/CR-002/` (code, tests, docs and RPI artifacts that reference CR-002) into the handoff workspace. It commits them with HVE task IDs and regenerates the JUnit results.

The handoff, progress tracking and closure check are the real HVE Assurance code. Only the work HVE Core would do is pre-written.

### 15.3 Pre-demo checklist

Collected from CLAUDE.md, the README and Docker behaviour:

- [ ] Docker is up: `docker ps` shows `hve-assurance-postgres` and `hve-assurance-neo4j` healthy, and `/api/health` reports ok.
- [ ] A fresh database is available for a live walkthrough. Handoff is once per change request, and the demo starts from an empty project.
- [ ] Sample repositories are built (`python scripts/build_sample_repo.py --all`).
- [ ] If using Azure: `hve-assurance llm-check --provider azure` passes. Rehearse once so the LLM cache is warm.
- [ ] **After any Docker rebuild, open Evaluation and click "Run offline evaluation" on each dataset.**
  - Results in `eval/results/` are not in the image.
  - Until you click, the development dataset and the "latest" cards are empty.
  - The pharmacy after-fixes figures appear only after that click.
  - Tracked first runs always show.
- [ ] A terminal is open for the simulator command shown in the handoff panel.

---

## 16. Limitations and open items

### 16.1 Known gaps, measured on held-out data

- **Consistency checks are narrow.** They cover file size, file type and (from step 16) durations, and only when a duration's unit is the last word of a name, an ISO value, or a phrase. On the library dataset they found 0 of 5 inconsistencies: count, money, comparison operator, a mid-name unit, and an OpenAPI `default:` (README; `eval/holdout/library_holdout2/first-run-*.json`).
- **Impact precision is near the floor.** It is 73.3% to 84.2% on held-out data. Both providers over-flag code files touched by the same HVE task, and a test of an unchanged criterion.
- **Behavioural impact is not detected.** A test broken by a changed rule, but not containing the old value, is missed by both providers (pharmacy, controlled-medication test).
- **Offline linking relies on word overlap.** Tests that declare no criterion and share few words with it stay unlinked. The criterion is then reported as untested, and the test may be mislinked or reported as an orphan (offline orphan recall: 50% on pharmacy, 0% on library).
- **LLM run-to-run variation is real.** Azure's impact agent found the documents in the pharmacy run but proposed nothing in the library run. Groq's model has failed to draft tests after three rejected tool calls (README).

### 16.2 Features not built (README "Limitations and future work")

- Authentication, SSO and role-based approval. The reviewer name is self-declared, though every action is audited.
- Connectors for Jira, Azure DevOps or Confluence; multiple repositories; portfolio reporting.
- Mutation testing, or other assertion-level proof that a test really checks its criterion.
- General contradictions beyond size, type and duration (for example ADR versus plan, or performance thresholds).
- Languages other than Python for tests. The code scanner parses pytest tests only.

### 16.3 Items only the project owner can do

- **Add `docs/spec.md`.** The code cites its sections, but the file is missing.
- **Run a timed manual baseline** (someone builds the RTM and the CR-002 impact list by hand). This is required before any time-saving claim (`docs/metrics.md`, metric 15).
- **Run the real HVE Core** on a handoff file instead of the simulator.
- **Decide whether to commission a third blind dataset** if further fixes are made. Any fix to the library gaps would use up that dataset's held-out status.

### 16.4 Documentation that lagged the code (fixed)

When this overview was first written, three places lagged the code. All three were updated in the same commit:

- README "Limitations" now covers two held-out datasets, and states the consistency checks' actual scope (size, type and durations) and its measured gaps.
- The `assurance/impact.py` docstring now lists the duration rule hits.
- CLAUDE.md's plan line mentions steps 11–18 and links to this overview.

---

## 17. Likely stakeholder questions

| Question | Short, honest answer |
|---|---|
| What does it do, in one line? | It proves requirements are built, tested and approved, and when one changes, it lists everything affected and checks the change is really done. |
| Does it write code? | No. HVE Core implements. HVE Assurance traces, verifies, hands off and checks closure. |
| Can the AI approve something? | No. AI output starts as proposed. Only a person's action approves or confirms, and it is audited (§3.3). |
| What if the AI is wrong? | Its quotes and citations are checked against the source at exact lines, and anything unverified is dropped or labelled `ai-proposed`. Pass/fail and staleness never come from the model (§3.2). |
| What if Azure is down? | The call returns a warning and an empty result, never invented output. The offline provider runs the whole pipeline without a network, but that is a deliberate choice, not an automatic fallback (§7.2–7.3). |
| Why keep an offline mode? | Reproducible tests, credential-free demos, privacy, and a no-AI baseline to measure what the LLM adds. |
| Is HVE Core really running in the demo? | No. A labelled simulator plays its part. The handoff file and closure check are real (§15.2). |
| How good is it? | On the blind library dataset, the no-AI baseline met every target. Azure missed impact precision (73.3% against 75%). Traceability, missing tests, stale approvals and change packages held up; contradiction detection did not (§12). |
| Didn't you just tune it to the test data? | The pharmacy results after fixes can't be used as evidence, and we say so. The library dataset was written blind after the fixes, and its first run is stored and never overwritten (§11.1, §12.3). |
| How much time does it save? | Not measured. A timed manual baseline is needed first (§16.3). |
| Does our data leave the building? | Demo data is synthetic. Offline sends nothing anywhere. Azure sends text to the configured Azure OpenAI deployment. |
| Who can approve today? | Anyone who types a name. There is no sign-in or role enforcement yet (§16.2). |
| Does it work with Jira or Confluence? | Not yet. It reads Markdown requirements and change requests. |
| Why PostgreSQL and Neo4j? | PostgreSQL is the system of record. Neo4j is a rebuilt projection for graph queries, and a Neo4j outage never loses data (§5). |
| What happens to old versions and approvals? | Nothing is overwritten. Old versions are `superseded`, and old approvals become stale from the content hash (§5.2, §5.5). |
| What's the weakest part? | Consistency checking (0 of 5 found on the library dataset) and impact precision near the floor (§16.1). |

---

## 18. Glossary

| Term | Meaning |
|---|---|
| AC-014-01 | An explicit acceptance criterion ID from the BRD, kept as-is. |
| AC-\<req\>-G\<hash8\> | A generated (AI-proposed or offline-template) criterion ID, from a hash (`ids.py`). |
| Acceptance criterion (AC) | An observable, testable condition belonging to a requirement. |
| Agent | A bounded, tool-using component that proposes (§8). |
| `ai-proposed` | Classification for an item without a verified source passage. |
| Approval (stale) | An approval bound to a content hash; stale when the current version's hash differs. |
| BRD | Business requirements document: the source of requirements. |
| Change package | The JSON/Markdown package for HVE Core: what changed, candidates, definition of done (§6, step 12). |
| Closure check | The deterministic definition-of-done check after HVE Core's work (§6, step 15). |
| Content hash | sha256 over the normalised statement and criteria (`hashing.py`). |
| CR-002 | A change-request ID (CR-002, CR-031, CR-041 in the datasets). |
| Development dataset | `kyc_poc`, written by the same team as the system. |
| Direct / indirect / possible | Impact categories: one hop, two hops, or reached only by proposed links, rules or agents (§6, step 11). |
| Finding | A recorded issue: contradiction, unit ambiguity, orphan test, parse warning, source outdated and so on. |
| Ground truth | The hand-written expected answers per dataset (`ground_truth.json`). |
| Handoff | Writing the change package into HVE Core's repository workspace. |
| Held-out dataset | A dataset written blind and frozen before the system first ran on it (§11.1). |
| HVE Core | Microsoft's AI-agent workflow (research → plan → implement → review) that implements code. |
| HVE-TASK-007 | An HVE task ID, one per RPI work item (slug). |
| JUnit XML | Test-result format; the only source of pass/fail. |
| Link status | `proposed`, `confirmed`, `verified`, `rejected` or `stale` (§5.4). |
| Offline provider | The deterministic, rule-based provider with no network calls (§7.3). |
| Orphan test | A test that verifies no acceptance criterion. |
| Outside graph | Impact that no trace link reaches; only the impact-analyst agent can find it. |
| P01 / P01-T01 | Plan phase and plan step (task) IDs in HVE artifacts. |
| Provenance | The source document, section and line span an item came from. |
| REQ-014 | An explicit requirement ID from the BRD, kept as-is. |
| REQ-014@v1 | Graph key for version 1 of a requirement. |
| REQ-X-\<hash8\> | ID for a requirement without an explicit ID, hashed from document, section and line span (`ids.derived_requirement_id`). |
| RPI | Research, plan, implement (review): HVE Core's workflow phases. |
| RTM | Requirements traceability matrix: one row per requirement and criterion, with green/amber/red status. |
| RV-001 | A review-finding ID in an HVE review log. |
| ScriptedBrain / LLMBrain | The deterministic and model-driven drivers of an agent. |
| Simulator | `scripts/hve_core_simulator.py`, which stands in for HVE Core in demos and tests. |
| Superseded | A requirement version replaced by a newer one, kept for audit. |
| System of record | PostgreSQL, the authoritative store. |
| Unit ambiguity | A size that matches only under the other MB reading (10^6 versus 2^20 bytes). |
