"""Vault OUT — the platform keeps its own ops journal as Obsidian notes.

Turns the operational briefing + anomaly findings into Markdown notes written into
`{UPM_DOCS_DIR}/UPM Journal/`, using Obsidian-flavored syntax (frontmatter properties,
`> [!type]` callouts, [[wikilinks]]) so they render natively in a vault — and so a
subsequent `upm kg-build` re-ingests them as doc nodes linked to the areas they mention.
That closes the loop: the platform writes what it noticed, then reads it back.

Idempotent: same-day reruns overwrite the same dated files.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session
from upm_control_plane.models import KgNode

from upm_backend.config import Settings
from upm_backend.insights import briefing as build_briefing

_ILLEGAL = re.compile(r'[<>:"/\\|?*]+')


class VaultNotConfigured(RuntimeError):
    pass


def _vault(settings: Settings) -> Path:
    if not settings.docs_dir:
        raise VaultNotConfigured("UPM_DOCS_DIR is not set — no vault to write the journal into.")
    return Path(settings.docs_dir)


def _today() -> str:
    return datetime.now(UTC).date().isoformat()


def _safe(name: str) -> str:
    return _ILLEGAL.sub("-", str(name)).strip() or "unknown"


def _severity(score: float) -> str:
    z = abs(float(score))
    if z >= 5:
        return "sev-1"
    if z >= 3.5:
        return "sev-2"
    return "info"


def _frontmatter(meta: dict) -> str:
    """Emit Obsidian YAML frontmatter. Lists render as block sequences; scalars inline."""
    lines = ["---"]
    for k, v in meta.items():
        if isinstance(v, (list, tuple)):
            lines.append(f"{k}:")
            lines.extend(f"  - {item}" for item in v)
        elif isinstance(v, bool):
            lines.append(f"{k}: {'true' if v else 'false'}")
        else:
            lines.append(f"{k}: {v}")
    lines.append("---")
    return "\n".join(lines)


def _wikilink(label: str, known: set[str]) -> str:
    """[[label]] when the label exists as a KG node / vault note, else plain text."""
    return f"[[{label}]]" if label.lower() in known else str(label)


def write_briefing(briefing: dict, settings: Settings, known: set[str]) -> Path:
    day = _today()
    dest = _vault(settings) / "UPM Journal" / "Briefings"
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"{day} Briefing.md"

    findings = briefing.get("findings", [])
    areas = sorted({str(f["top"]["key"]) for f in findings})
    meta = {
        "date": day,
        "type": "briefing",
        "tables": briefing.get("tables_scanned", 0),
        "anomalies": len(findings),
        "tags": ["upm/briefing"],
    }
    body = [
        _frontmatter(meta),
        "",
        f"# Briefing — {day}",
        "",
        "> [!summary] Headline",
        f"> {briefing.get('headline', 'No briefing available.')}",
        "",
        "## Details",
    ]
    body += [f"- {line}" for line in briefing.get("lines", [])]
    if areas:
        body += ["", "## Areas flagged"]
        body += [f"- {_wikilink(a, known)}" for a in areas]
    body += ["", "See [[Escalation Runbook]] for the response path.", ""]

    path.write_text("\n".join(body), encoding="utf-8")
    return path


def write_incident(finding: dict, settings: Settings, known: set[str]) -> Path:
    day = _today()
    dest = _vault(settings) / "UPM Journal" / "Incidents"
    dest.mkdir(parents=True, exist_ok=True)

    top = finding["top"]
    dim, key = finding["dimension"], str(top["key"])
    metric, value = finding["metric"], top["value"]
    direction, score = top["direction"], top["score"]
    severity = _severity(score)
    path = dest / f"{day} {_safe(dim)}-{_safe(key)}.md"

    meta = {
        "date": day,
        "type": "incident",
        "severity": severity,
        "table": finding["table"],
        "dimension": dim,
        "key": key,
        "metric": metric,
        "value": round(float(value), 3),
        "direction": direction,
        "score": score,
        "status": "open",
        "tags": ["upm/incident"],
    }
    body = [
        _frontmatter(meta),
        "",
        f"# {direction.title()} {metric} in {key}",
        "",
        f"> [!warning] {severity.upper()} · {finding['table']}",
        f"> In table `{finding['table']}`, {dim} **{key}** is a **{direction}** outlier on "
        f"`{metric}`: value {round(float(value), 2)}, robust z-score {score} "
        f"({finding.get('count', 1)} anomalous group(s)).",
        "",
        f"Affected area: {_wikilink(key, known)}",
        "",
        "Response path: [[Escalation Runbook]].",
        "",
    ]
    path.write_text("\n".join(body), encoding="utf-8")
    return path


_INCIDENTS_BASE = """filters:
  and:
    - 'type == "incident"'
properties:
  severity:
    displayName: Severity
  metric:
    displayName: Metric
  status:
    displayName: Status
views:
  - type: table
    name: "Open incidents"
    filters:
      and:
        - 'status == "open"'
    order:
      - file.name
      - severity
      - metric
      - direction
      - value
      - date
    groupBy:
      property: severity
      direction: DESC
  - type: table
    name: "All incidents"
    order:
      - file.name
      - severity
      - date
      - status
"""


def ensure_incidents_base(settings: Settings) -> Path:
    """Write the Incidents.base table view once (never clobber a user's edits)."""
    dest = _vault(settings) / "UPM Journal"
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / "Incidents.base"
    if not path.exists():
        path.write_text(_INCIDENTS_BASE, encoding="utf-8")
    return path


def write_journal(gateway, session: Session, settings: Settings) -> dict:
    """Run the briefing and write the full journal (briefing note + one note per finding +
    the Incidents base). Returns the written paths (posix strings)."""
    _vault(settings)  # fail fast with a clear message when unconfigured
    briefing = build_briefing(gateway, session, settings)
    known = {
        n.label.lower()
        for n in session.query(KgNode).filter(KgNode.type.in_(("area", "site", "doc"))).all()
    }
    briefing_path = write_briefing(briefing, settings, known)
    incident_paths = [write_incident(f, settings, known) for f in briefing.get("findings", [])]
    base_path = ensure_incidents_base(settings)
    return {
        "briefing": briefing_path.as_posix(),
        "incidents": [p.as_posix() for p in incident_paths],
        "base": base_path.as_posix(),
        "count": len(incident_paths),
    }
