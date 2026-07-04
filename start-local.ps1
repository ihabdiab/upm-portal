# start-local.ps1 - bring up the UPM backend locally (Quickstart A) with Gemma via Ollama.
#
# Why a script instead of .env? Local 'uv run' reads real environment variables only - the
# backend intentionally does NOT load .env (that file is the Docker Compose env-file). See the
# note in apps/backend/upm_backend/config.py. This script sets the env vars for you so you can
# start the same way every time:
#
#     .\start-local.ps1            # boot the API (seeds first time only)
#     .\start-local.ps1 -Seed      # force re-seed / reload demo data
#     .\start-local.ps1 -Model qwen2.5:7b-instruct   # use a stronger tool-calling model
#
# Then in a SECOND terminal:  cd apps/frontend ; npm run dev   ->  http://localhost:5173

param(
    [switch]$Seed,
    [string]$Model = "gemma4:e4b",   # your Ollama tag - verify with: ollama list
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"

# --- AI assistant: Gemma via local Ollama (OpenAI-compatible endpoint, no API key) ---
$env:UPM_LLM_PROVIDER = "openai"
$env:UPM_LLM_BASE_URL = "http://localhost:11434/v1"
$env:UPM_LLM_MODEL    = $Model
# Everything else falls back to safe local defaults: SQLite control plane + in-process
# Gateway + dev mode (no Redis/Postgres needed).

# --- Sanity check: is Ollama running and is the model present? ---
try {
    $tags = Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 3
    Write-Host "Ollama reachable." -ForegroundColor Green
    if (-not ($tags.models.name -contains $Model)) {
        Write-Warning "Model '$Model' not found in Ollama. Pull it with: ollama pull $Model"
    }
} catch {
    Write-Warning "Ollama not reachable at localhost:11434 - run 'ollama serve' and 'ollama pull $Model'. The API will still boot; only AI chat will be unavailable."
}

# --- First-time setup (or -Seed): init DB + seed users + load demo data ---
if ($Seed -or -not (Test-Path "control.sqlite3")) {
    Write-Host "Seeding demo data (uv run upm demo)..." -ForegroundColor Cyan
    uv run upm demo
}

# --- Serve the API (hosts the in-process DuckDB Gateway) ---
Write-Host "Starting API on http://localhost:$Port  (model: $Model)" -ForegroundColor Cyan
uv run uvicorn upm_backend.main:app --port $Port
