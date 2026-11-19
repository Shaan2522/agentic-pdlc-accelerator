"""Malware scanning adapter (simulated signature check for the PoC)."""

from __future__ import annotations

from dataclasses import dataclass

SIMULATED_SIGNATURE = b"SIMULATED-MALWARE-SIGNATURE"


@dataclass(frozen=True)
class ScanVerdict:
    infected: bool
    engine: str = "simulated-av"


def scan(content: bytes) -> ScanVerdict:
    return ScanVerdict(infected=SIMULATED_SIGNATURE in content)
