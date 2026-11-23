# Evaluation metrics

These definitions are fixed before the evaluator was written. They are computed by
[eval/evaluate.py](../eval/evaluate.py) against the hand-authored
[ground truth](../data/kyc_poc/ground_truth.json). Targets come from the spec (§12). Treat them as
experimental targets, not guarantees.

The evaluator runs the complete scenario in memory:
1. Ingest the BRD, HVE artifacts, code, tests, JUnit results and git history.
2. Run the analysis.
3. Replay the scripted reviewer approvals from `decisions.json`.
4. Apply `CR-002`.

It runs once per LLM provider (`offline`, `groq`, `azure`). Results are written to
`eval/results/<provider>-<timestamp>.json` and reported separately per provider.

## Matching rules

- **Requirements.**
  - A ground-truth requirement with an explicit ID (e.g. `REQ-014`) matches the extracted requirement with the same ID.
  - A ground-truth requirement without an ID matches an extracted requirement whose source line span overlaps its own.
  - Each ground-truth item matches at most one extracted item.
- **Criteria** match by criterion ID within their requirement.
- **Tests** match by test ID (`path::name`). **Criteria in links** match by criterion ID, ignoring the version suffix.
- **Impact items** match an `expected_impact` entry when the label is equal and the item title equals, or starts with, the entry's `match` string.
- **Units.** 1 MB = 1,048,576 bytes. A size equal only under the decimal reading is a *unit ambiguity*, not a contradiction.

## Metrics

| # | Metric | Unit counted | TP / FP / FN | Formula | Target |
|---|---|---|---|---|---|
| 1 | Requirement extraction recall | ground-truth requirement | TP: matched; FN: not extracted | TP / (TP+FN) | — |
| 2 | Requirement extraction precision | extracted requirement | TP: matches GT; FP: matches none (e.g. the "Regulators may…" trap) | TP / (TP+FP) | — |
| 3 | **Provenance coverage** | extracted requirement | covered: verified source span **or** labelled `ai-proposed` | covered / extracted | **≥ 95%** |
| 4 | Source-criterion recall | GT acceptance criterion | TP: same ID extracted under the right requirement with origin `source` | TP / GT | — |
| 5 | Test→criterion link precision / recall | (test, criterion) pair | predicted = non-rejected `VERIFIES` links; TP = pair in GT `tests` | P = TP/pred, R = TP/GT | — |
| 6 | **Missing-test detection** | GT source criterion | predicted missing = source criterion of the baseline version with no non-rejected `VERIFIES` link; TP = in GT `missing_tests` | recall = TP / GT missing; precision = TP / predicted | **recall ≥ 90%** |
| 7 | Failing / orphan test detection | test | TP = failing (from JUnit) / orphan test in GT lists | recall, precision | — |
| 8 | Contradiction detection | (requirement, artifact) pair, kind `contradiction`, baseline version | TP = pair in GT `inconsistencies` | P, R | — |
| 9 | **Impact recall** | GT `expected_impact` entry for CR-002 | TP = matched by ≥ 1 impact item | TP / GT | **≥ 80%** |
| 10 | **Impact precision** | impact item | TP = matches a GT entry; FP = matches none | TP / items | **≥ 75%** |
| 9b | Impact recall without agents | GT `expected_impact` entry | as metric 9, scored on items with `origin = deterministic` only | TP / GT | — (shows the impact-analyst agent's contribution) |
| 11 | Impact category accuracy | matched impact item | correct = category equals GT category | correct / matched | — |
| 12 | **Stale-approval detection** | approval of a changed requirement version | TP = GT `stale_approvals` entry reported stale; FP = an approval of an *unchanged* requirement reported stale | recall = TP / GT; FP count | **100%, 0 FP** |
| 13 | Change-package completeness | spec Feature 15 field | complete = present and non-empty: change_request_id, requirement_id, old/new requirement, reason, affected_criteria, candidate_components, candidate_files, tests_to_review, open_questions, required_validations, definition_of_done; plus `affected_criteria` equals GT `criteria_modified` | complete / 12 | 100% |
| 14 | Quality-rule recall | required GT quality issue | TP = rule reported (`no-acceptance-criteria` ≙ `untestable`) | TP / required | — |
| 15 | **Time to RTM + impact report** | wall-clock seconds | automated time measured by the evaluator | — | **≥ 50% reduction** vs. manual |

## Held-out dataset (step 15)

The development dataset (`data/kyc_poc`) was written by the same team as the system, so its scores
show only that the mechanisms work on that scenario. A second dataset measures generalisation. It
follows this protocol:

1. **Authored blind.** A separate author wrote the BRD, change request, repository, HVE artifacts and
   ground truth. The author read only the input formats (`docs/hve-format.md`, the change-request
   format), this file, and `data/kyc_poc` as a format example. The author did not read the system's
   source or tests, and did not run the system.
2. **Frozen before the first run.** The ground truth has `_meta.held_out: true`. It was committed
   before the system ever ran on the dataset. Only one field was filled in after authoring and before
   that commit: the `expected_id` of untagged requirements, computed with the documented ID rule
   (`ids.derived_requirement_id`). That field is a matching key only; requirements without an ID are
   scored by line span.
3. **First run recorded and never overwritten.** `python eval/evaluate.py --dataset data/<name>
   --record-first-run` writes `eval/holdout/<name>/first-run-<provider>.json`, which is tracked in git.
   It refuses to overwrite an existing file. That file holds the held-out score.
4. **Fixes come after, and are labelled as such.** Results after a code change made in response to
   the held-out run are reported as "after fixes". They are no longer held-out evidence. Changing the
   ground truth after the freeze is allowed only to correct a factual error against the dataset's own
   files, never to match system output. Every such correction is listed with its reason in
   `_meta.corrections`.

The ground-truth file's sha256 (line endings normalised) is stored with every result, so a result
can always be tied to the exact ground truth it was scored against.

## Notes and limitations

- **Metric 15 — time reduction.** The evaluator measures only the automated time. The manual baseline has to come from a timed exercise in which an analyst builds the RTM and the CR-002 impact list by hand from the same artifacts. That exercise has **not** been performed, so the reduction is reported as *not measured*. Never present an estimate as a measurement.
- **Dataset size.** The dataset is small: 10 requirements, 13 tests, 1 change request. The same team wrote both the ground truth and the system, though the ground truth was written first, with a reason for every expected item. High scores show the mechanisms work on this scenario. They are not evidence of generalisation.
- **LLM runs.** LLM providers run with a validated-response cache. Clear `.workspace/llm-cache` (or set `HVE_LLM_CACHE=off`) for a fresh measurement.
