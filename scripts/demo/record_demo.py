"""Record the spec §15 demo against a FRESH instance (empty database): video + one screenshot per step.

Usage:
    HVE_DATABASE_URL=sqlite:///.workspace/demo.db hve-assurance serve      # fresh instance
    python scripts/demo/record_demo.py [--base http://127.0.0.1:8000] [--provider azure|groq|offline]   (default azure) [--out out/demo]

Writes out/demo/steps.json (captions), out/demo/NN-*.png and out/demo/demo.webm.
Reviewer decisions in the demo are made by the person operating it (here: scripted names such as "pat.po").
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
PAUSE = 1400


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--provider", default="azure", choices=["azure", "groq", "offline"])
    ap.add_argument("--out", type=Path, default=ROOT / "out" / "demo")
    args = ap.parse_args()
    out: Path = args.out
    shutil.rmtree(out, ignore_errors=True)
    (out / "video").mkdir(parents=True)
    base = args.base.rstrip("/")
    steps: list[dict] = []

    def shot(page: Page, name: str, title: str, caption: str, full: bool = False) -> None:
        page.wait_for_timeout(PAUSE)
        file = f"{len(steps) + 1:02d}-{name}.png"
        page.screenshot(path=str(out / file), full_page=full)
        steps.append({"file": file, "title": title, "caption": caption})
        print(f"[{len(steps):02d}] {title}")

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, record_video_dir=str(out / "video"),
                                  record_video_size={"width": 1440, "height": 900})
        page = ctx.new_page()

        # 1. empty workspace -> ingestion with the selected AI provider
        page.goto(base + "/")
        expect(page.get_by_text("No assurance data yet")).to_be_visible(timeout=30000)
        shot(page, "empty", "Fresh workspace",
             "A new project with nothing ingested yet. The header shows the database and graph back ends.")
        page.get_by_role("main").get_by_label("AI provider for ingestion").select_option(args.provider)
        page.get_by_role("main").get_by_role("button", name="Run ingestion").click()
        expect(page.get_by_role("heading", name="Assurance dashboard")).to_be_visible(timeout=300000)
        shot(page, "dashboard", "Assurance dashboard",
             f"Ingestion with the {args.provider} provider: 10 requirements extracted with their source passages, "
             "HVE tasks, tests and JUnit results linked. Seeded problems surface at once: 2 missing tests, "
             "1 failing test, 1 orphan test, 2 contradictions. Two agents ran during ingestion: the requirements analyst "
             "and the trace investigator.", full=True)

        # 2. requirements and drill-down
        page.get_by_role("link", name="Requirements").first.click()
        expect(page.get_by_text("REQ-X-7fc83c5d").first).to_be_visible()
        shot(page, "requirements", "Requirements",
             "Every requirement starts as proposed-for-review. Requirements without an ID in the BRD get a "
             "deterministic ID derived from their source location.")
        page.goto(base + "/requirements/REQ-015")
        expect(page.locator(".react-flow__node").first).to_be_visible(timeout=30000)
        shot(page, "req-015", "REQ-015 drill-down",
             "The highlighted BRD passage, each acceptance criterion with its test and JUnit result, the HVE task, "
             "plan step and files, and the review finding RV-001. Red because the malware test fails and the "
             "review found a high-severity defect.", full=True)

        # 3. assurance views
        page.goto(base + "/consistency")
        expect(page.get_by_role("heading", name="Consistency")).to_be_visible()
        shot(page, "consistency", "Consistency (deterministic)",
             "REQ-014 says PDF up to 5 MB. The frontend also accepts JPG and the OpenAPI contract declares 10 MB. "
             "A decimal 5,000,000-byte limit is flagged as a unit ambiguity.")
        page.goto(base + "/coverage")
        expect(page.get_by_role("heading", name="Test coverage")).to_be_visible()
        shot(page, "coverage", "Test coverage",
             "Positive, negative and boundary cases per requirement, with passing evidence from JUnit only.")
        page.goto(base + "/quality")
        expect(page.get_by_role("heading", name="Requirement quality")).to_be_visible()
        shot(page, "quality", "Requirement quality",
             "Advisory checks: REQ-017 (\"upload documents quickly\") scores lowest. Rule and AI review "
             "findings are labelled separately.", full=True)

        # 4. human link review
        page.goto(base + "/links")
        expect(page.get_by_role("heading", name="Link review")).to_be_visible()
        page.get_by_placeholder("your name").fill("qa.lead")
        page.get_by_role("button", name="Confirm").first.click()
        page.wait_for_timeout(800)
        shot(page, "links", "Link review",
             "Rule- and AI-proposed links wait for a person, each with the trace investigator's verdict and whether "
             "its cited evidence was verified. The QA lead confirms one. Links backed by evidence (exact IDs, git, "
             "JUnit) are locked.")

        # 4b. trace investigator proposals: verdicts, draft tests, orphan test
        page.goto(base + "/investigation")
        expect(page.get_by_role("heading", name="Trace investigation")).to_be_visible()
        expect(page.get_by_role("heading", name=re.compile(r"Draft tests for untested criteria"))).to_be_visible()
        shot(page, "investigation", "Trace investigation (agent)",
             "The trace-investigator agent read tests, HVE plans and code with read-only tools. Every cited passage "
             "was checked at the cited lines. It drafted tests for the two untested AC-018 criteria and reviewed the "
             "orphan test. Nothing here changes a link or the repository.", full=True)
        page.get_by_placeholder("your name").fill("qa.lead")
        stub = page.locator("section[aria-labelledby=stubs-h] article").first
        stub.get_by_role("button", name="Accept").click()
        expect(stub.get_by_role("button", name="Reset")).to_be_visible(timeout=20000)
        stub.scroll_into_view_if_needed()
        shot(page, "draft-test", "QA lead accepts a draft test",
             "The draft passed the deterministic checks: valid syntax, cites the criterion ID, imports resolve. "
             "Accepting it is recorded in the audit log; the test goes to HVE Core to implement.")

        # 5. human approval of REQ-014 v1
        page.goto(base + "/requirements/REQ-014")
        expect(page.get_by_role("heading", name="REQ-014 · v1")).to_be_visible(timeout=30000)
        page.get_by_label("Reviewer").first.fill("pat.po")
        page.get_by_role("button", name="Approve v1").click()
        expect(page.get_by_text("Decision recorded in the audit log.")).to_be_visible(timeout=20000)
        shot(page, "approve", "Product owner approves REQ-014 v1",
             "The approval is bound to version 1 and the content hash of its statement and criteria.")

        # 6. change request -> impact
        page.goto(base + "/changes")
        expect(page.get_by_role("heading", name="Change requests")).to_be_visible()
        page.get_by_role("button", name="Apply change request…").click()
        shot(page, "cr-confirm", "Apply CR-002",
             "CR-002 changes REQ-014 to PDF, JPG or PNG up to 10 MB. Applying it can't be undone, so the UI asks "
             "for confirmation.")
        page.get_by_role("button", name="Yes, apply").click()
        expect(page.get_by_text("CR-002 applied.")).to_be_visible(timeout=120000)
        shot(page, "impact", "Change impact",
             "v2 is created and v1 is kept as superseded. The v1 approval is now stale. Affected artifacts are "
             "ranked direct, indirect and possible, each with evidence, recommended action and reviewer. The "
             "frontend is found by a rule, with no link at all. Five contradictions against v2 show the code "
             "still implements v1.", full=True)
        agent_item = page.locator("main li.card").filter(has_text="agent-proposed · citation verified").first
        agent_item.scroll_into_view_if_needed()
        shot(page, "impact-agent", "Impact analyst finds documents outside the graph",
             "The impact-analyst agent searched the repository for the old limits and found the customer FAQ and the "
             "support macros, which no trace link reaches. Each is a possible item with a citation verified at the "
             "quoted line; a decoy release note was correctly left out.")
        page.get_by_role("button", name=re.compile(r"Confirm all direct")).click()
        expect(page.get_by_role("button", name="Confirm all direct (0)")).to_be_visible(timeout=60000)
        page.locator("main li.card").filter(has_text="src/kyc/storage.py").get_by_role("button", name="Not affected").click()
        page.wait_for_timeout(800)
        page.get_by_role("heading", name="HVE change package").scroll_into_view_if_needed()
        shot(page, "package", "HVE change package",
             "After review: direct items confirmed, storage.py marked not affected. The package lists ranked "
             "candidate files, documents to update, tests to review, required validations and the definition of done for "
             "HVE Core. It downloads as JSON or Markdown.")

        # 6b. agent traces
        page.goto(base + "/agents")
        expect(page.get_by_role("heading", name="Agent runs")).to_be_visible()
        page.get_by_role("navigation", name="Agent runs").get_by_role("link").filter(has_text="impact-analyst").first.click()
        expect(page.get_by_role("heading", name=re.compile(r"^impact-analyst"))).to_be_visible(timeout=20000)
        shot(page, "agent-runs", "Agent runs",
             "Every agent run is kept with its full trace: the model, each read-only tool call, the submission and "
             "what verification kept or dropped. Runs are bounded by step and tool-call budgets.", full=True)

        page.goto(base + "/requirements/REQ-014")
        expect(page.get_by_role("heading", name="REQ-014 · v2")).to_be_visible(timeout=30000)
        shot(page, "req-014-v2", "REQ-014 after the change",
             "The source is now the change-request document. The v1 approval is stale. Tests that still pass "
             "against v1 are linked as stale until their code actually changes.", full=True)

        # 6c. HVE orchestrator: hand off, (simulated) HVE Core, closure check, human decisions, closed
        page.goto(base + "/changes/CR-002")
        panel = page.locator("section[aria-labelledby=handoff-h]")
        expect(panel).to_be_visible(timeout=30000)
        for doc in ("docs/customer-faq.md", "docs/support-macros.md"):        # accept the agent's two finds
            card = page.locator("main li.card").filter(has_text=doc)
            card.get_by_role("button", name="Affected", exact=True).click()
            expect(card.get_by_text(re.compile(r"confirmed by"))).to_be_visible(timeout=20000)
        panel.get_by_role("button", name="Hand off to HVE Core").click()
        expect(panel.get_by_text("Not checked yet")).to_be_visible(timeout=60000)
        panel.evaluate("e => e.scrollIntoView({block: 'start'})")
        shot(page, "handoff", "Hand off to HVE Core",
             "The QA lead accepts the agent's two documents as affected, then hands CR-002 off. The change package is "
             "written into the repository HVE Core works in, as the input for rpi-research. HVE Assurance never "
             "implements the change itself.")
        workspace = page.request.get(f"{base}/api/projects/KYC-POC/change-requests/CR-002/handoff").json()["workspace"]
        simulator = [sys.executable, str(ROOT / "scripts" / "hve_core_simulator.py"), "--workspace", workspace, "--cr", "CR-002"]
        subprocess.run(simulator + ["--leave-out", "docs/support-macros.md"], check=True, capture_output=True)
        panel.get_by_role("button", name="Run closure check").click()
        expect(panel.get_by_text("Open: gaps remain")).to_be_visible(timeout=300000)
        panel.evaluate("e => e.scrollIntoView({block: 'start'})")
        shot(page, "closure-open", "Closure check: gaps remain",
             "A simulated HVE Core run (clearly labelled; real HVE Core runs in VS Code) did research, plan, "
             "implementation and review, but left the support macros unchanged. After re-ingesting, the check "
             "finds that gap, a stale link to the task that implemented v1, and the missing v2 approval. Tests, "
             "criteria and contradictions now pass.")

        subprocess.run(simulator, check=True, capture_output=True)            # HVE Core finishes the work
        page.goto(base + "/links")
        expect(page.get_by_role("heading", name="Link review")).to_be_visible()
        page.get_by_placeholder("your name").fill("qa.lead")
        stale_row = page.locator("tr").filter(has_text="HVE-TASK-007").filter(has_text=re.compile(r"stale", re.I))
        stale_row.get_by_role("button", name="Reject").click()
        expect(page.locator("tr").filter(has_text="HVE-TASK-007").filter(has_text=re.compile(r"rejected", re.I)).first
               ).to_be_visible(timeout=20000)
        shot(page, "stale-reject", "QA lead rejects the superseded task link",
             "A stale link clears only when its evidence changes; nobody can confirm it back. HVE-TASK-007 implemented "
             "v1 and HVE-TASK-009 implements v2, so the QA lead rejects the old link. The decision is audited.")
        page.goto(base + "/requirements/REQ-014")
        expect(page.get_by_role("heading", name="REQ-014 · v2")).to_be_visible(timeout=30000)
        page.get_by_label("Reviewer").first.fill("pat.po")
        page.get_by_role("button", name="Approve v2").click()
        expect(page.get_by_text("Decision recorded in the audit log.")).to_be_visible(timeout=20000)
        page.goto(base + "/changes/CR-002")
        panel = page.locator("section[aria-labelledby=handoff-h]")
        panel.get_by_role("button", name="Run closure check").click()
        expect(panel.get_by_text("Closed: definition of done met")).to_be_visible(timeout=300000)
        panel.evaluate("e => e.scrollIntoView({block: 'start'})")
        shot(page, "closure-closed", "Closure check: closed",
             "HVE Core finished the support macros and the product owner approved v2. Every definition-of-done check "
             "is met on evidence. Undecided low-confidence candidates and the outdated BRD wording are shown as "
             "advisories that do not block closure.")
        page.goto(base + "/handoffs")
        expect(page.get_by_role("heading", name="HVE handoffs")).to_be_visible()
        shot(page, "handoffs", "HVE handoffs",
             "Every change package handed to HVE Core, with its progress through research, plan, implementation and "
             "review, and its closure verdict.")

        # 7. human edit -> new version, quality improves
        page.goto(base + "/requirements/REQ-017")
        expect(page.get_by_role("heading", name="REQ-017 · v1")).to_be_visible(timeout=30000)
        page.get_by_role("button", name="Edit…").click()
        form = page.get_by_role("form", name="Edit REQ-017")
        form.get_by_label("Statement").fill("The system should complete a 5 MB upload within 3 seconds at the 95th percentile.")
        form.get_by_role("button", name="Add acceptance criterion").click()
        form.get_by_placeholder("Observable, testable outcome").fill("A 5 MB upload completes within 3 seconds at the 95th percentile.")
        form.get_by_label("Reason for the change").fill("Make the performance requirement measurable")
        form.get_by_label("Your name").fill("ba.lee")
        shot(page, "edit", "Business analyst edits REQ-017",
             "Editing never overwrites anything. Saving creates v2 through the same change path, with impact "
             "analysis and audit.")
        form.get_by_role("button", name=re.compile(r"Save as v2")).click()
        expect(page.get_by_text(re.compile(r"EDIT-REQ-017-v2 applied"))).to_be_visible(timeout=120000)
        page.goto(base + "/quality")
        page.get_by_label("Only requirements with issues").uncheck()
        shot(page, "quality-after", "Quality after the edit",
             "REQ-017 v2 is measurable and testable, and its score rises.")

        # 8. graph + audit
        page.goto(base + "/graph")
        expect(page.locator(".react-flow__node").first).to_be_visible(timeout=30000)
        shot(page, "graph", "Trace graph",
             "After closure: REQ-014 v2 traces to HVE-TASK-009 and its plan steps and code, and every criterion "
             "to a passing test. All links are verified by exact IDs, git or JUnit evidence; the v2 approval is "
             "bound to the current content hash.")
        page.goto(base + "/audit")
        expect(page.get_by_text("change-request-applied").first).to_be_visible()
        shot(page, "audit", "Audit log",
             "Every human decision, including decisions on agent proposals, and every system change to requirement "
             "history: who, what, before and after, and the comment.")
        page.goto(base + "/")
        expect(page.get_by_role("heading", name="Assurance dashboard")).to_be_visible()
        shot(page, "dashboard-after", "Dashboard after the demo",
             "Governance now shows the valid v2 approval, the stale v1 approval kept for audit, two change "
             "requests and the impact items still awaiting review.", full=True)

        video_path = page.video.path() if page.video else None
        ctx.close()
        browser.close()
    if video_path:
        shutil.move(video_path, out / "demo.webm")
    shutil.rmtree(out / "video", ignore_errors=True)
    (out / "steps.json").write_text(json.dumps(steps, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n{len(steps)} steps -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
