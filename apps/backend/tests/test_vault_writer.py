"""Vault OUT: the ops journal writes valid Obsidian notes (frontmatter, callouts,
wikilinks) and is idempotent per day."""

from __future__ import annotations

import pytest

from upm_backend.config import Settings
from upm_backend import vault_writer

_BRIEFING = {
    "tables_scanned": 3,
    "headline": "North is a high traffic outlier.",
    "lines": ["North is a high traffic outlier.", "All tables fresh."],
    "findings": [{
        "table": "kpi_daily", "metric": "traffic_gb", "dimension": "region",
        "top": {"key": "North", "value": 1234.5, "direction": "high", "score": 8.5},
        "count": 1,
    }],
}


def test_write_briefing_and_incident(tmp_path):
    settings = Settings(docs_dir=str(tmp_path / "vault"))
    known = {"north"}

    bp = vault_writer.write_briefing(_BRIEFING, settings, known)
    btext = bp.read_text(encoding="utf-8")
    assert bp.name.endswith("Briefing.md")
    assert "type: briefing" in btext
    assert "> [!summary]" in btext
    assert "[[North]]" in btext  # known label -> wikilink
    assert "tags:\n  - upm/briefing" in btext

    ip = vault_writer.write_incident(_BRIEFING["findings"][0], settings, known)
    itext = ip.read_text(encoding="utf-8")
    assert "type: incident" in itext
    assert "severity: sev-1" in itext  # |z|=8.5 -> sev-1
    assert "> [!warning]" in itext
    assert "[[North]]" in itext
    assert "[[Escalation Runbook]]" in itext

    base = vault_writer.ensure_incidents_base(settings)
    assert base.name == "Incidents.base"
    assert 'type == "incident"' in base.read_text(encoding="utf-8")


def test_unknown_area_is_not_linked(tmp_path):
    settings = Settings(docs_dir=str(tmp_path / "vault"))
    ip = vault_writer.write_incident(_BRIEFING["findings"][0], settings, known=set())
    text = ip.read_text(encoding="utf-8")
    assert "Affected area: North" in text
    assert "[[North]]" not in text  # not a known node -> plain text


def test_idempotent_same_day(tmp_path):
    settings = Settings(docs_dir=str(tmp_path / "vault"))
    for _ in range(3):
        vault_writer.write_briefing(_BRIEFING, settings, {"north"})
        vault_writer.write_incident(_BRIEFING["findings"][0], settings, {"north"})
    briefings = list((tmp_path / "vault" / "UPM Journal" / "Briefings").glob("*.md"))
    incidents = list((tmp_path / "vault" / "UPM Journal" / "Incidents").glob("*.md"))
    assert len(briefings) == 1 and len(incidents) == 1


def test_unconfigured_raises(tmp_path):
    settings = Settings(docs_dir=None)
    with pytest.raises(vault_writer.VaultNotConfigured):
        vault_writer.write_briefing(_BRIEFING, settings, set())


def test_severity_bands():
    assert vault_writer._severity(9.0) == "sev-1"
    assert vault_writer._severity(4.0) == "sev-2"
    assert vault_writer._severity(2.0) == "info"
