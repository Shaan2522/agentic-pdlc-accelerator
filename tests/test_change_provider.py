"""Applying a change without naming a provider reuses the provider the project was ingested with."""

from hve_assurance.api.service import _change_provider


def test_explicit_provider_wins():
    assert _change_provider("offline", "groq").name == "offline"


def test_reuses_the_ingestion_provider():
    assert _change_provider(None, "offline").name == "offline"


def test_unavailable_ingestion_provider_falls_back_to_the_default(monkeypatch):
    monkeypatch.setenv("HVE_LLM_PROVIDER", "offline")
    assert _change_provider(None, "no-such-provider").name == "offline"
