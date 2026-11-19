"""End-to-end orchestration (spec §5): ingest -> extract -> graph -> RTM (-> later: link, change, impact, package)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from hve_assurance.ai.extraction import ExtractionResult, extract_requirements
from hve_assurance.ai.llm import LLMProvider
from hve_assurance.assurance import rtm
from hve_assurance.graph import mapping
from hve_assurance.graph.store import GraphStore
from hve_assurance.ingest.brd_parser import BRDDocument, parse_brd
from hve_assurance.models import Finding


@dataclass
class AssuranceRun:
    dataset: Path
    documents: list[BRDDocument] = field(default_factory=list)
    extraction: ExtractionResult = field(default_factory=ExtractionResult)
    findings: list[Finding] = field(default_factory=list)
    rtm_rows: list[rtm.RTMRow] = field(default_factory=list)
    summaries: list[rtm.RequirementSummary] = field(default_factory=list)
    outputs: dict[str, Path] = field(default_factory=dict)


def discover_brds(dataset: Path) -> list[Path]:
    brd_dir = dataset / "brd"
    paths = sorted(brd_dir.glob("*.md")) + sorted(brd_dir.glob("*.txt"))
    if not paths:
        raise FileNotFoundError(f"No BRD (*.md / *.txt) found in {brd_dir}")
    return paths


def ingest_and_extract(dataset: Path, provider: LLMProvider, store: GraphStore, project_id: str) -> AssuranceRun:
    run = AssuranceRun(dataset=dataset)
    for path in discover_brds(dataset):
        doc = parse_brd(path, dataset)
        run.documents.append(doc)
        mapping.load_document(store, doc)
        result = extract_requirements(doc, provider, project_id=project_id)
        run.extraction.requirements += result.requirements
        run.extraction.findings += result.findings
        for rv in result.requirements:
            mapping.load_requirement(store, rv, is_current=True)
    run.findings += run.extraction.findings
    return run


def build_outputs(run: AssuranceRun, store: GraphStore, out_dir: Path) -> AssuranceRun:
    out_dir.mkdir(parents=True, exist_ok=True)
    run.rtm_rows, run.summaries = rtm.build_rtm(store, run.findings)
    run.outputs["rtm_csv"] = rtm.write_csv(run.rtm_rows, out_dir / "rtm.csv")
    run.outputs["rtm_md"] = rtm.write_markdown(run.rtm_rows, run.summaries, out_dir / "rtm.md")

    req_path = out_dir / "requirements.json"
    req_path.write_text(json.dumps([r.model_dump(mode="json") for r in run.extraction.requirements],
                                   indent=2, ensure_ascii=False), encoding="utf-8")
    run.outputs["requirements"] = req_path
    find_path = out_dir / "findings.json"
    find_path.write_text(json.dumps([f.model_dump(mode="json") for f in run.findings], indent=2,
                                    ensure_ascii=False), encoding="utf-8")
    run.outputs["findings"] = find_path
    if hasattr(store, "save"):
        store.save(out_dir / "graph.json")
        run.outputs["graph"] = out_dir / "graph.json"
    return run


def run_demo(dataset: Path, out_dir: Path, provider: LLMProvider, store: GraphStore,
             project_id: str = "KYC-POC") -> AssuranceRun:
    store.clear()
    run = ingest_and_extract(dataset, provider, store, project_id)
    return build_outputs(run, store, out_dir)
