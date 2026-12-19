$ErrorActionPreference = "Stop"
$cluster = "pulseai"
& kind delete cluster --name $cluster
Write-Host "Deleted kind cluster: $cluster"
