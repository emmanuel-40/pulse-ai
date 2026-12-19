$ErrorActionPreference = "Stop"

$cluster = "pulseai"
$manifest = "https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml"

$wingetKind = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter kind.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
if ($wingetKind) { $env:Path = (Split-Path $wingetKind) + ";" + $env:Path }

Write-Host "Installing/updating metrics-server..."
& kubectl apply -f $manifest
if ($LASTEXITCODE -ne 0) {
    throw "Could not download the metrics-server manifest. Check internet access."
}

# kind cannot pull this image reliably from inside the node; preload it.
$deployJson = & kubectl -n kube-system get deployment metrics-server -o json | ConvertFrom-Json
$image = $deployJson.spec.template.spec.containers[0].image
& docker image inspect $image *> $null
if ($LASTEXITCODE -ne 0) {
    & docker pull $image
    if ($LASTEXITCODE -ne 0) { throw "Could not pull $image" }
}
"FROM $image" | docker build -t pulseai-metrics-server:local -
docker tag pulseai-metrics-server:local $image
& kind load docker-image $image --name $cluster

# kind's kubelet certificates are not trusted by metrics-server by default.
$containerName = $deployJson.spec.template.spec.containers[0].name
$argList = @($deployJson.spec.template.spec.containers[0].args)
if ($argList -notcontains "--kubelet-insecure-tls") {
    $argList += "--kubelet-insecure-tls"
    $argYaml = ($argList | ForEach-Object { "        - $_" }) -join "`n"
    $patch = @"
spec:
  template:
    spec:
      containers:
      - name: $containerName
        args:
$argYaml
"@
    Write-Host "Patching metrics-server for kind..."
    & kubectl -n kube-system patch deployment metrics-server --type=strategic -p $patch
}

& kubectl -n kube-system rollout status deployment/metrics-server --timeout=180s

# Wait for the aggregated API to come up.
for ($i = 0; $i -lt 30; $i++) {
    & kubectl top nodes *> $null
    if ($LASTEXITCODE -eq 0) { break }
    Start-Sleep -Seconds 2
}

Write-Host "`nNode metrics:"
& kubectl top nodes

Write-Host "`nPulseAI pod metrics:"
& kubectl top pods -n pulseai

Write-Host "`nHPA status:"
& kubectl -n pulseai get hpa
