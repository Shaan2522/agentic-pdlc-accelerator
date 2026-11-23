"""Browser end-to-end and accessibility checks against a running HVE Assurance instance.

Usage:
    python scripts/e2e/run_all.py [--base http://127.0.0.1:8000] [--shots out/e2e]

Needs Playwright (dev dependency) and an installed Microsoft Edge or Google Chrome (no browser download).
Checks, on every page:
  * renders without console errors or HTTP 5xx;
  * has a descriptive document title;
  * uses no emoji / Unicode glyphs as icons (design-system rule);
  * no horizontal scroll at 375px;
  * axe-core WCAG 2.2 A/AA: 0 violations, light and dark colour scheme (needs web/node_modules/axe-core).
If the project has not been ingested yet it runs an ingestion first. It does NOT change approvals or
apply change requests (it is safe to run against any instance).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
PAGES = ["/", "/requirements", "/requirements/REQ-014", "/rtm", "/graph", "/links", "/changes", "/coverage",
         "/consistency", "/quality", "/findings", "/agents", "/investigation", "/handoffs", "/audit", "/evaluation"]
GLYPHS = re.compile("[✓✗▲◐↻⬇↺●○]")
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]


def _api(base: str, path: str, data: dict | None = None):
    req = urllib.request.Request(base + path, method="POST" if data is not None else "GET",
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def _browser(p):
    for channel in ("msedge", "chrome", None):
        try:
            return p.chromium.launch(channel=channel, headless=True) if channel else p.chromium.launch(headless=True)
        except Exception:
            continue
    raise SystemExit("No Chromium-based browser available (install Edge or Chrome, or `playwright install chromium`)")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--shots", type=Path, default=ROOT / "out" / "e2e")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    args.shots.mkdir(parents=True, exist_ok=True)

    projects = _api(base, "/api/projects")
    pid = projects[0]["id"]
    if projects[0].get("last_run") is None:
        print(f"ingesting {pid} ...")
        _api(base, f"/api/projects/{pid}/runs", {})
    crs = _api(base, f"/api/projects/{pid}/change-requests")
    pages = PAGES + [f"/changes/{c['cr_id']}" for c in crs]

    axe_path = ROOT / "web" / "node_modules" / "axe-core" / "axe.min.js"
    axe = axe_path.read_text(encoding="utf-8") if axe_path.exists() else None
    problems: list[str] = []
    with sync_playwright() as p:
        browser = _browser(p)
        for scheme in ("light", "dark"):
            page = browser.new_page(viewport={"width": 1440, "height": 900}, color_scheme=scheme)
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("response", lambda r: errors.append(f"HTTP {r.status} {r.url}") if r.status >= 500 else None)
            for path in pages:
                errors.clear()
                page.goto(base + path)
                page.wait_for_selector("main h1", timeout=30000)
                page.wait_for_timeout(700)
                title = page.title()
                glyphs = GLYPHS.findall(page.locator("main").inner_text())
                violations = []
                if axe:
                    page.add_script_tag(content=axe)
                    violations = page.evaluate(
                        "async (tags) => (await axe.run(document, {runOnly: {type: 'tag', values: tags}})).violations"
                        ".map(v => `${v.id} (${v.impact}) x${v.nodes.length}`)", AXE_TAGS)
                if scheme == "light":
                    page.screenshot(path=str(args.shots / f"{path.strip('/').replace('/', '_') or 'dashboard'}.png"), full_page=True)
                ok = not errors and not glyphs and not violations and "HVE Assurance" in title and title != "HVE Assurance"
                print(f"{'ok ' if ok else 'FAIL'} {scheme:5} {path:26} title={title!r} axe={len(violations)}")
                problems += [f"{scheme} {path}: {x}" for x in errors + glyphs + violations]
                if "HVE Assurance" not in title or title == "HVE Assurance":
                    problems.append(f"{scheme} {path}: missing page title")
            page.close()
        mobile = browser.new_page(viewport={"width": 375, "height": 812})
        for path in pages:
            mobile.goto(base + path)
            mobile.wait_for_selector("main h1", timeout=30000)
            mobile.wait_for_timeout(500)
            if mobile.evaluate("document.documentElement.scrollWidth > window.innerWidth"):
                problems.append(f"375px {path}: horizontal overflow")
        print(f"mobile: {len(pages)} pages checked at 375px")
        browser.close()

    if not axe:
        print("note: axe-core not installed (cd web && npm ci) - accessibility audit skipped")
    print("\nRESULT:", "PASS" if not problems else f"FAIL ({len(problems)})")
    for prob in problems:
        print("  -", prob)
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
