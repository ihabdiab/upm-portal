# UPM Platform — 10‑minute C‑level demo runbook

A scripted walkthrough that shows the platform as a **product**, not a POC: an executive
overview, an AI copilot that reads real data *and* the team's own knowledge base, a network the
platform reasons about as a graph, geospatial exploration, and a production-grade backbone
(dual‑engine + Kubernetes). Total run time ≈ 10 minutes.

## 0. Before the room (5 min, once)

```powershell
# Fresh demo data + knowledge graph + a working Obsidian vault, then serve.
.\start-local.ps1 -Seed                 # gemma (local, free) — or -LLM qwen / -LLM anthropic
# (start-local.ps1 seeds demo data, copies docs/vault-sample -> .\vault, and runs kg-build)

# Second terminal — the UI:
cd apps/frontend ; npm run dev          # http://localhost:5173
```

Write the first journal entry so the "vault OUT" moment has something to show:

```powershell
uv run upm journal                      # writes today's briefing + incident notes into .\vault
```

**Model choice for the room:** rehearse on `gemma`/`qwen` (free). For the live run, if you want
the sharpest answers, `.\start-local.ps1 -LLM anthropic` with your own `UPM_LLM_API_KEY`
(≤ $5 for the whole demo — see `docs/assistant-tuning.md` §8). The chat header shows the active
model.

## 1. The opening scene — Executive Command Center (90s)

Log in (the **admin** demo button). You land on **Overview**, not a raw table list.

- Point to the **headline KPIs**: data tables, freshness, active anomalies, job failures.
- Read the **Today's briefing** card aloud — it's generated from the live data, no hand-authoring.
- Note the **Top anomalies** chips (North is flagged) and the **knowledge‑graph teaser**.

> Talking point: "The system already knows what's worth your attention before anyone asks."

## 2. The platform keeps its own journal — vault OUT (60s)

On the briefing card, click **Write to journal**. A snackbar confirms it wrote a briefing + an
incident note.

- Open `.\vault\UPM Journal\` (in Obsidian or any editor). Show the **incident note**: proper
  frontmatter (`severity: sev-1`), a `> [!warning]` callout, and `[[North]]` / `[[Escalation
  Runbook]]` wikilinks.

> Talking point: "The platform documents what it noticed in your team's own knowledge format —
> and links it to the runbook that says what to do."

## 3. The AI copilot investigates — reads data *and* docs (3 min)

Back on Overview, click the **North** anomaly chip (or **Discuss with assistant**). The assistant
opens and auto‑investigates.

- Watch it **profile the table**, **run real SQL** (the result renders as a card — these are real
  numbers, not hallucinations), and **propose a chart**.
- Then ask: **"What's our escalation policy for this?"** — it calls `search_docs` → `read_doc` and
  cites the **Escalation Runbook** from the vault.
- Optional: show the **memory** menu (bookmark icon) — "it remembers what you care about," add a
  fact, and the **suggested‑prompt** chips on a new chat.

> Talking point: "One assistant, grounded in your data *and* your documentation. It cites its
> sources and remembers context across conversations."

## 4. The network as a knowledge graph (90s)

Open **Knowledge** (nav). The force graph shows sites, cells, areas, incidents, and the ingested
docs.

- Search or click the **North** area → its neighborhood expands (incident → area → the docs that
  mention it).
- Click a **doc** node → the right drawer renders the note; `[[wikilinks]]` are clickable.

> Talking point: "Everything is connected — an anomaly, the area it affects, and the runbook that
> resolves it, one click apart."

## 5. Geospatial finale — Explore + Kepler (90s)

- **Explore** (nav): multi‑layer map of the network (points / heatmap / hexbin), color/size by KPI.
- **Kepler**: click **Full screen** — the map goes edge‑to‑edge for the boardroom projector.

> Talking point: "From a single number down to a cell on a map, in seconds."

## 6. Close — the production backbone (60s)

- Click **Boardroom brief** on Overview → a clean one‑pager opens; **Save as PDF** to hand out.
- Slide/verbal close: this runs on a **dual analytics engine** (DuckDB for dev, **ClickHouse** for
  production scale) behind one gateway, deploys to **Kubernetes via a Helm chart**, and the
  assistant can consume **MCP** tool servers. (All built — see `infra/helm/upm`, the ClickHouse
  gateway, and `docs/deployment.md`.)

> Closing line: "A working product today, on a backbone that scales to the whole network tomorrow."

## Reset between runs

```powershell
uv run upm demo                          # reload demo data (idempotent)
uv run upm kg-build --docs .\vault       # rebuild the graph incl. journal notes
uv run upm journal                       # regenerate today's journal
```

## If the LLM is slow or offline (fallbacks)

- The **briefing, anomalies, graph, maps, journal, and boardroom PDF all work without the LLM** —
  lead with those.
- Small local model stalling? It's in **compact mode** (7 tools) already; keep prompts to the
  suggested chips ("Brief me on the network", "What's in kpi_daily?").
- For the crispest live answers, switch to `-LLM anthropic` just for the demo.

## Notes

- App name is "UPM Platform" / "Unified Performance Management". If you prefer a shorter product
  name (e.g. "UPM One"), change it in `apps/frontend/src/components/Layout.tsx`,
  `apps/frontend/index.html`, and `apps/frontend/src/pages/LoginPage.tsx`.
