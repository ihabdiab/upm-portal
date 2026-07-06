# start-local.ps1 - bring up the UPM backend locally (Quickstart A) with a switchable LLM.
#
# Why a script instead of .env? Local 'uv run' reads real environment variables only - the
# backend intentionally does NOT load .env (that file is the Docker Compose env-file). See the
# note in apps/backend/upm_backend/config.py.
#
#     .\start-local.ps1                       # gemma via local Ollama (default, free, compact mode)
#     .\start-local.ps1 -LLM qwen             # company Qwen (set UPM_QWEN_BASE_URL first)
#     .\start-local.ps1 -LLM anthropic        # Claude — COSTS MONEY; needs UPM_LLM_API_KEY set by you
#     .\start-local.ps1 -LLM none             # no AI
#     .\start-local.ps1 -Seed                 # force re-seed / reload demo data + rebuild graph
#     .\start-local.ps1 -Model qwen2.5:14b-instruct   # override the model tag for the profile
#
# Then in a SECOND terminal:  cd apps/frontend ; npm run dev   ->  http://localhost:5173

param(
    [switch]$Seed,
    [ValidateSet("gemma", "qwen", "anthropic", "none")]
    [string]$LLM = "gemma",
    [string]$Model = "",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"

# --- LLM profile (a switch, governed by you). We never store an API key in this script. ---
switch ($LLM) {
    "gemma" {
        $env:UPM_LLM_PROVIDER = "openai"
        $env:UPM_LLM_BASE_URL = "http://localhost:11434/v1"
        if (-not $Model) { $Model = "gemma4:e4b" }   # your Ollama tag - verify: ollama list
        $env:UPM_LLM_MODEL = $Model
        # Compact mode auto-detects small models (config.compact_mode) - 7 core tools, tight windows.
        try {
            $tags = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 3
            Write-Host "Ollama reachable." -ForegroundColor Green
            if (-not ($tags.models.name -contains $Model)) {
                Write-Warning "Model '$Model' not in Ollama. Pull it: ollama pull $Model"
            }
        } catch {
            Write-Warning "Ollama not reachable at localhost:11434 - run 'ollama serve'. The API still boots; only AI chat is unavailable."
        }
    }
    "qwen" {
        $env:UPM_LLM_PROVIDER = "openai"
        if (-not $env:UPM_QWEN_BASE_URL) {
            Write-Warning "Set UPM_QWEN_BASE_URL to your company vLLM/OpenAI endpoint (.../v1). Falling back to localhost:8001."
        }
        $env:UPM_LLM_BASE_URL = if ($env:UPM_QWEN_BASE_URL) { $env:UPM_QWEN_BASE_URL } else { "http://localhost:8001/v1" }
        if ($env:UPM_QWEN_API_KEY) { $env:UPM_LLM_API_KEY = $env:UPM_QWEN_API_KEY }
        if (-not $Model) { $Model = "Qwen2.5-32B-Instruct" }
        $env:UPM_LLM_MODEL = $Model
        $env:UPM_LLM_COMPACT = "0"   # a 32B model drives the full tool set fine
        Write-Host "Qwen profile -> $($env:UPM_LLM_BASE_URL) ($Model)" -ForegroundColor Green
    }
    "anthropic" {
        if (-not $env:UPM_LLM_API_KEY) {
            Write-Error "The anthropic profile needs UPM_LLM_API_KEY set in your environment (this script never stores a key). Set it, then re-run."
            exit 1
        }
        $env:UPM_LLM_PROVIDER = "anthropic"
        if (-not $Model) { $Model = "claude-sonnet-4-6" }
        $env:UPM_LLM_MODEL = $Model
        Write-Host "Anthropic profile ($Model) - THIS COSTS MONEY. Guards: max_tokens 1500, AI rate limit 20/min/user, prompt caching on. Rehearse on gemma/qwen; flip here only for the live demo." -ForegroundColor Yellow
    }
    "none" {
        $env:UPM_LLM_PROVIDER = "none"
        Write-Host "AI disabled (no LLM profile)." -ForegroundColor DarkGray
    }
}

# --- Knowledge base: a working vault (copy of the sample) the assistant reads and the
#     ops journal writes into. Kept out of git (see .gitignore /vault/). ---
$env:UPM_DOCS_DIR = (Join-Path (Get-Location) "vault")
if (-not (Test-Path $env:UPM_DOCS_DIR)) {
    Copy-Item -Recurse "docs/vault-sample" $env:UPM_DOCS_DIR
    Write-Host "Seeded working vault at .\vault (from docs/vault-sample)." -ForegroundColor Cyan
}

# --- First-time setup (or -Seed): init DB + seed users + load demo data + build the graph ---
if ($Seed -or -not (Test-Path "control.sqlite3")) {
    Write-Host "Seeding demo data (uv run upm demo)..." -ForegroundColor Cyan
    uv run upm demo
    Write-Host "Building knowledge graph from the vault..." -ForegroundColor Cyan
    uv run upm kg-build --docs $env:UPM_DOCS_DIR
}

# --- Serve the API (hosts the in-process DuckDB Gateway) ---
Write-Host "Starting API on http://localhost:$Port  (LLM: $LLM$(if ($Model) { " / $Model" }))" -ForegroundColor Cyan
uv run uvicorn upm_backend.main:app --port $Port
