param(
    [string]$Url = "https://www.linkedin.com/jobs/view/4427787182/"
)
$ErrorActionPreference = "Stop"
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    uv run python -m product2.cli source $Url
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}
