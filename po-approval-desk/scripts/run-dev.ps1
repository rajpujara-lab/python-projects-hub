<#
  Starts API (5200), worker and web UI (5100) locally on SQLite (data lands in ./data). Press Ctrl+C to stop all.
#>
$root = Split-Path $PSScriptRoot -Parent
$procs = @(
  Start-Process dotnet -ArgumentList "run --project `"$root/apps/api/PoDesk.Api.csproj`" --no-launch-profile --urls http://localhost:5200" -PassThru -NoNewWindow
)
Start-Sleep 8   # let the API create the schema and seed the demo data
$procs += Start-Process dotnet -ArgumentList "run --project `"$root/workers/PoDesk.Workers.csproj`"" -PassThru -NoNewWindow
$procs += Start-Process dotnet -ArgumentList "run --project `"$root/apps/web/PoDesk.Web.csproj`"" -PassThru -NoNewWindow
Write-Host "Web: http://localhost:5100   API: http://localhost:5200   (login e.g. ram.requester@podesk.local / Passw0rd!)"
try { Wait-Process -Id ($procs | % Id) } finally { $procs | % { Stop-Process -Id $_.Id -ErrorAction SilentlyContinue } }
