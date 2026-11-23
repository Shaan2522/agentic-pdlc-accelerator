# HVE Core RPI artifact formats

**Verified against:** [microsoft/hve-core](https://github.com/microsoft/hve-core) `main` @ `cfbba35a6541a39f446e1f8bde0fea46c055da6b`. The SHA was resolved with `git ls-remote` on 2026-11-19.

**Sources:** the `.github/skills/rpi/*/SKILL.md` files and their `templates/`:
- `rpi-research/templates/research.md`
- `rpi-plan/templates/implementation-plan.md`
- `rpi-plan/references/planning.md`
- `rpi-implement/templates/changes-log.md`
- `rpi-review/templates/review-log.md`

Items marked *(inferred)* are not confirmed by a template. The parser treats them as optional.

## Paths
| Artifact | Path |
|---|---|
| Research | `.copilot-tracking/research/{YYYY-MM-DD}/{task_slug}-research.md` |
| Plan | `.copilot-tracking/plans/{YYYY-MM-DD}/{task_slug}-plan.md` |
| Plan critique | `.copilot-tracking/reviews/plans/{YYYY-MM-DD}/{task_slug}-plan-critique.md` |
| Changes | `.copilot-tracking/changes/{YYYY-MM-DD}/{task_slug}-changes.md` |
| Review | `.copilot-tracking/reviews/logs/{YYYY-MM-DD}/{task_slug}-review.md` |

- `task_slug` is lower-kebab-case.
- The pair (date, slug) ties an artifact set together.
- A repeat critique or review appends `-2`, `-3`, and so on.

## Stable identity
- The plan, changes, and review artifacts each carry a `Task ID:` metadata bullet. HVE Core does not define its format.
- HVE Assurance uses the `Task ID:` value when present and falls back to the task slug.
- Within a plan, phase IDs `P01` and task IDs `P01-T01` are stable.
- Other ID families:
  - `FR-nnn` / `NFR-nnn`: requirements
  - `D#`: decisions
  - `Q#`: questions
  - `C#` / `W#`: evidence
  - `PC-xxx`: critique findings
  - `RV-xxx`: review findings
  - `RD-xxx`: review decisions

## Research — `# Task Research: {task_name}`
- No frontmatter. A metadata table follows the title (Date, Researcher / agent, Output mode).
- Sections:
  - `## Executive Summary`
  - `## What You May Not Know`
  - `## Findings`
  - `## Recommendation and Alternatives`
  - `## Scope and Questions` (Q table)
  - `## Decisions and Feedback` (D table)
  - `## Risks and Open Questions`
  - `## Planning Readiness and Next Step`
  - `## Research Record`
- Evidence rows: `C#` for codebase evidence (path plus symbol) and `W#` for external evidence (URL).

## Plan — `# RPI Plan: {task_name}`
- `## Task Metadata` bullets: `Task ID:`, `Task slug:`, `Plan date:`.
- Phases and tasks each have an HTML marker immediately above a checkbox heading:
  ```
  <!-- rpi:phase id=P01 -->
  ### [ ] P01: {phase_name}
  <!-- rpi:task id=P01-T01 -->
  #### [ ] P01-T01: {task_name}
  ```
- Task fields are plain lines ending in `:`, each followed by bullets, in this order: `Goals:`, `Requirements:`, `Details:`, (`Guidance:`), `References:`, `Dependencies:`.
- References are relative Markdown links. Line-number references are forbidden.
- `[x]` means complete, and is set only once the changes record holds evidence.
- Other sections: `## Executive Summary`, `## Phase Checklist`, `## User Decisions and Requirements`, `## Functional Requirements`, `## Non-Functional Requirements`, `## Risks and Open Questions`, `## Follow-Up Items`, `## Handoff`.

## Changes — `# RPI Changes: {task_name}`
- `## Metadata` bullets: `Task ID:`, `Related plan:`, `Implementation date:`.
- `## Execution Status`, then `## Completed Work`, which holds one `### {heading}` per work item. Each item has these bullets:
  - `Related phase or task: Pxx-Txx`
  - `Files: [path](link)`
  - `Behavior or functionality changed:`
  - `Validation:`
- Also: `## Validation Record` (table), `## Blockers`, `## Remaining Work`, `## Follow-Up Items`.

## Review — `# Review: {task_name}`
- `## Executive Summary` bullets: `Assessment`, `Assessed outcome`, `Review execution`, and others.
- **Assessed outcome** is one of: Conformant; Conformant with justified divergence; Defects found; Residual work; Not accepted.
- **Findings** use a marker and heading:
  ```
  <!-- rpi:review id=RV-001 -->
  ### RV-001 [Critical|High|Medium|Low]: {title}
  ```
  Each finding has these bullets: Related scope, Expected behavior, Observed behavior and evidence, Impact, Resolution condition, Proposed destination, Smallest useful next action.
- Other sections: `## Findings and Proposed Routes`, `## Validation Evidence`, `## Review Record` → `### Acceptance and Change Coverage` (table).
- `Task ID:` in a review is *(inferred)*: the review template ties to the task through its path slug.

## HVE Assurance conventions on top of RPI
- Requirement IDs (`REQ-nnn`) in a plan task's `Requirements:` bullets, or in a review finding's `Related scope:`, are read as exact-ID trace links.
- Plan `References:` links and changes `Files:` links become `PlanStep MODIFIES CodeArtifact` and `HVETask TOUCHES_FILE CodeArtifact`.

## Handoff file (HVE Assurance, not an hve-core format)

The HVE orchestrator writes each change package into the repository HVE Core works in:

```
.copilot-tracking/handoff/YYYY-MM-DD/<cr-slug>-change-package.md     # task description for rpi-research
.copilot-tracking/handoff/YYYY-MM-DD/<cr-slug>-change-package.json   # same package, machine-readable
```

It asks HVE Core to reference the change-request ID (for example `CR-002`) in every research, plan, changes and review
artifact. That reference is how the orchestrator follows progress. The RPI parser and the code scanner ignore the
`handoff/` folder.
