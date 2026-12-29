<#
  Exports the live OpenAPI document into packages/contracts/openapi/openapi.v1.json
  (the shared, versioned contract). Starts the API on a scratch SQLite database, fetches the document, stops the API.
#>
$root = Split-Path $PSScriptRoot -Parent
$out = Join-Path $root 'packages/contracts/openapi'
New-Item -ItemType Directory -Force $out | Out-Null
$env:ConnectionStrings__Default = "Data Source=$([IO.Path]::GetTempPath())podesk-openapi.db"
$env:Seed__Demo = 'false'
$p = Start-Process dotnet -ArgumentList "run --project `"$root/apps/api/PoDesk.Api.csproj`" --no-launch-profile --urls http://localhost:5299" -PassThru -WindowStyle Hidden
try {
  for ($i = 0; $i -lt 60; $i++) {
    try { Invoke-RestMethod http://localhost:5299/api/v1/health | Out-Null; break } catch { Start-Sleep 1 }
  }
  Invoke-WebRequest http://localhost:5299/openapi/v1.json -OutFile (Join-Path $out 'openapi.v1.json')
  Write-Host "Wrote $out/openapi.v1.json"
} finally {
  Stop-Process -Id $p.Id -ErrorAction SilentlyContinue
}
