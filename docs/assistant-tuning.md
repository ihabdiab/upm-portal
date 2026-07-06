# Assistant tuning — making the AI effective against the data serving layer

How to configure the UPM assistant (provider, models, tool loop, MCP, caching, limits) and
what each knob trades off. Companion to `docs/deployment.md`; every knob is a `UPM_*`
environment variable (config-as-data, same as everything else).

## 1. Pick a provider + model

| Provider | Setting | Models | Notes |
|---|---|---|---|
| Anthropic | `UPM_LLM_PROVIDER=anthropic` + `UPM_LLM_API_KEY` | `claude-opus-4-8` (recommended default — most capable, best tool-loop reliability), `claude-sonnet-4-6` (high-volume cost/latency balance), `claude-haiku-4-5` (cheap triage/simple Q&A) | Prompt caching is on by default (see §4). Sampling params are never sent — newer Claude models reject them. |
| OpenAI-compatible (on-prem) | `UPM_LLM_PROVIDER=openai` + `UPM_LLM_BASE_URL` | Qwen2.5-7B/14B-Instruct (vLLM/SGLang), `gemma` via Ollama (`start-local.ps1` wires this) | Needs native tool-calling support. `UPM_LLM_TEMPERATURE` applies here only. |

Rule of thumb: the agent loop is discover → describe/profile → query → refine → answer.
Small models handle single-tool answers fine; multi-step analysis (anomalies + graph +
chart proposals) is where the model tier visibly matters.

## 2. The knobs, and how they interact

| Env var | Default | Effect |
|---|---|---|
| `UPM_LLM_MAX_STEPS` | 8 | Tool-loop cap. Raise for MCP-heavy exploration; lower to bound latency. Worst-case chat latency ≈ `max_steps x (LLM latency + slowest tool)` — with MCP live, bound it via `UPM_MCP_TOOL_TIMEOUT_S`. |
| `UPM_LLM_MAX_TOKENS` | 1500 | Per-reply cap. Deliberately small: answers are short/voice-friendly. Raise for long analyses. |
| `UPM_LLM_SQL_ROW_CAP` | 2000 | Rows the SQL tool fetches; the model sees only the first 30 (with an explicit `truncated` flag), the UI card shows 200. Bigger caps cost tokens, not accuracy. |
| `UPM_LLM_TOOL_RESULT_MAX_CHARS` | 8000 | Hard cap on any tool result string fed to the model (MCP results get `…[truncated]`). |
| `UPM_LLM_MAX_RETRIES` | 2 | Transient LLM failures (429/5xx/529/connect) retry with backoff; streams retry only before the first token. |
| `UPM_LLM_PROMPT_CACHE` | true | Anthropic-only: `cache_control` breakpoint on the system block (caches tools + system prompt). |
| `UPM_LLM_TEMPERATURE` | unset | OpenAI-compatible only. Never sent to Anthropic. |
| `UPM_RATE_LIMIT_AI_PER_MIN` | 20 | Per-user token bucket on chat endpoints; `0` disables. **Per pod** in Kubernetes — effective limit = value x backend replicas. |
| `UPM_MCP_ENABLED` / `UPM_MCP_SERVERS` / `UPM_MCP_TOOL_TIMEOUT_S` | off | See §3. |

## 3. MCP tools (external data via Model Context Protocol)

The agent can consume MCP servers; their tools appear as `mcp_<server>_<tool>` and are
gated by the `ai:mcp` capability (Admin/Builder hold it; Viewers never see MCP tools).

```jsonc
// UPM_MCP_ENABLED=1
// UPM_MCP_SERVERS =
[
  {
    "name": "clickhouse",
    "transport": "http",                       // or "stdio" with command/args/env
    "url": "http://mcp-clickhouse:8000/mcp",
    "auth_token": "<bearer token>",
    "tool_deny": ["run_query"]                 // see below
  }
]
```

**Keep `run_query` denied.** The native `run_readonly_sql` tool hits the same database in
ClickHouse mode but carries sqlglot SELECT-only validation, the row cap, auditability, and
the ChatPanel SQL result card. mcp-clickhouse's value is `list_databases`/`list_tables`
cross-database visibility. The system prompt tells the model to prefer native tools for
platform tables.

Failure behavior: a down MCP server logs one warning, its tools vanish from the list, and
the agent keeps working with native tools; reconnects are retried lazily (30s cooldown).

Note: there is **no MCP server for the dev DuckDB file** — DuckDB's single-writer lock
means no second process (e.g. `mcp-server-motherduck`) can open the live analytics file.
The native tools already cover it in-process.

## 4. Prompt caching (Anthropic)

With `UPM_LLM_PROMPT_CACHE=true` the system prompt is sent as a block with
`cache_control: {"type": "ephemeral"}` — one breakpoint caches the tool definitions + the
system prompt together (render order is tools → system → messages). Supporting details:

- The system prompt is ordered cache-friendly: static instructions first, volatile content
  (table catalog, memberships, memories) last. MCP tool defs are sorted by name so the
  prefix stays byte-stable between turns.
- **Minimum cacheable prefix:** ~2048 tokens on `claude-sonnet-4-6`, ~4096 on Opus-tier.
  Below the minimum the marker silently no-ops — harmless, just no savings.
- **Verify it works:** run the backend with DEBUG logging and send two chats; the second
  should log `cache_read=<n>0` in the `anthropic usage:` line
  (`usage.cache_read_input_tokens > 0`). If it stays 0, something volatile crept into the
  prefix (e.g. a timestamp in the system prompt) — that's a bug, report it.

## 5. Engine awareness (DuckDB vs ClickHouse)

The system prompt tells the model which engine is live ("The analytics engine is
{duckdb|clickhouse}; write {dialect}-dialect SQL"), and `run_readonly_sql` validates with
the matching sqlglot dialect. If the model still emits the wrong dialect, the validation
error is fed back into the loop and it self-corrects — at the cost of a step. Watch for
this in ClickHouse mode with small on-prem models; a stronger model or a memory hint
("we're on ClickHouse — use uniq(), not approx_count_distinct()") fixes chronic cases.

## 6. Writing effective long-term memories

The `remember` tool + `/api/ai/memory` seed the system prompt. Memories are **relevance-ranked**
per turn (entries sharing a keyword with the user's message rank first, then newest), capped at
15 (8 in compact mode), and **deduplicated** on write (an identical fact is not stored twice; the
store is capped at 100 newest). The memory menu in the chat header lets users view, add, and
delete facts directly. Memories that pull weight name *when* they apply: "for coverage questions,
prefer the `hybrid_cs_cell` table" beats "likes hybrid_cs_cell".

## 7. History windowing & the rolling summary

The agent never receives an unbounded transcript. Past a threshold (14 turns; 10 in compact mode)
the older turns are condensed into a **rolling summary** — one extra provider call that keeps
table names, numbers, and decisions — persisted as an `AiMessage(role="summary")` row and fed back
as a leading preamble, with only the last 12 (8 compact) turns kept verbatim. The summary row is
excluded from the conversation the UI shows. Assistant turns also carry a short **tool-use replay**
suffix (`[tools used: sql→3 rows | profiled t | …]`) so the model remembers what it computed. Net
effect: long conversations stay cheap and grounded.

## 8. Provider profiles (the LLM switch)

The LLM is a governed switch. `start-local.ps1 -LLM <profile>` sets the environment; the chat
header shows the active model as a chip.

| Profile | Command | Provider / model | Compact | Cost |
|---|---|---|---|---|
| `gemma` (default) | `.\start-local.ps1` | Ollama, `gemma4:e4b` | **auto-on** (small model) | $0 |
| `qwen` | `.\start-local.ps1 -LLM qwen` | company vLLM (`UPM_QWEN_BASE_URL`), `Qwen2.5-32B-Instruct` | off | $0 |
| `anthropic` | `.\start-local.ps1 -LLM anthropic` | Claude (`UPM_LLM_API_KEY` you set) | off | ≤ $5 — see below |
| `none` | `.\start-local.ps1 -LLM none` | disabled | — | $0 |

**Compact mode** (`UPM_LLM_COMPACT`, auto-on for models whose name contains gemma/phi/1b–4b): trims
the tool set to 7 core tools (list_tables, profile_table, run_readonly_sql, get_briefing,
search_docs, propose_chart, remember), shortens the system-prompt workflow, and tightens the
history/memory windows — this is what makes a 4B local model usable for the demo. A 32B Qwen or a
Claude model runs the full tool set (compact off).

**Anthropic cost governance (≤ $5 POC cap):** the profile is opt-in and never stores a key. Guards:
`UPM_LLM_MAX_TOKENS=1500`, `UPM_RATE_LIMIT_AI_PER_MIN=20`, prompt caching on. `claude-haiku-4-5`
(~$0.005–0.01/turn) keeps hundreds of turns under $1; `claude-sonnet-4-6` (~$0.02–0.04/turn with
caching) makes a full rehearsal + demo ≈ $1–2. Recommendation: rehearse on gemma/qwen, flip to
sonnet only for the live demo.
