# HVE Assurance — project guide for Claude

HVE Assurance is an assurance layer that sits on top of Microsoft HVE Core. It connects source-backed requirements to HVE RPI tasks, code, tests, and approvals, and analyses the impact of requirement changes. It does **not** implement production code: HVE Core does that.

- Spec: [docs/spec.md](docs/spec.md). Code comments cite its § / Feature numbers.
- Plan: build steps 1–10, vertical slice first. The approved plan is mirrored in the README once step 10 is done.
- HVE artifact formats: [docs/hve-format.md](docs/hve-format.md).

## Trust model
**AI proposes, deterministic evidence verifies, humans approve.**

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
- Sample git repo: `python scripts/build_sample_repo.py` copies `data/kyc_poc/repo` to `build/kyc_poc_repo` (gitignored), runs `git init` there, and regenerates JUnit XML. Never create a `.git` inside `data/`.
  - `--update-data-junit` copies the fresh `junit.xml` back into `data/kyc_poc/repo/test-results/`. Do this after changing the sample tests.
  - The demo prefers `build/kyc_poc_repo`, which has git evidence, and falls back to `data/kyc_poc/repo`. Without git, file links stay at most `confirmed`.
- The sample repo has **seeded defects** that must stay in place:
  - the failing test `test_infected_document_never_stored`;
  - the orphan test `test_filename_sanitized`;
  - no tests for AC-018-01 and AC-018-02;
  - the frontend accepts `.jpg`;
  - OpenAPI declares 10 MB.

  These are recorded in `ground_truth.json`.
- Neo4j: `docker compose up -d neo4j` (bolt://localhost:7687, neo4j/hveassurance).

## Workflow rules
- **Run pytest before every commit.** Commit only when it is green.
- **After every step, also verify the real app works end-to-end**: run the CLI (`hve-assurance demo`) and, once they exist, the UI and eval script. Inspect the outputs, not only the exit code. Report anything that broke.
- Implement one build step at a time. Commit as `step N: <name>`. Stop for user confirmation between steps.
