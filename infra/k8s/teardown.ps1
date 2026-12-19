$ErrorActionPreference = "Stop"
$cluster = "pulseai"
$wingetKind = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter kind.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
if ($wingetKind) { $env:Path = (Split-Path $wingetKind) + ";" + $env:Path }
& kind delete cluster --name $cluster
Write-Host "Deleted kind cluster: $cluster"
