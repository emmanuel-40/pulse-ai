$ErrorActionPreference = "Stop"

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$cluster = "pulseai"

# winget installs kind into a versioned folder and may not refresh PATH yet.
$wingetKind = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter kind.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
if ($wingetKind) { $env:Path = (Split-Path $wingetKind) + ";" + $env:Path }

foreach ($cmd in @("docker", "kubectl", "kind")) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        throw "$cmd is not on your PATH. See infra/k8s/README.md."
    }
}

docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker Desktop is not running." }

$secretFile = "infra\k8s\secret.yaml"
if (-not (Test-Path $secretFile)) {
    Copy-Item "infra\k8s\02-secret.example.yaml" $secretFile
    throw "Created $secretFile. Edit it (replace CHANGE_ME), then run this script again."
}
if ((Get-Content $secretFile -Raw) -match "CHANGE_ME") {
    throw "Replace CHANGE_ME values in $secretFile first."
}

$clusters = & kind get clusters
if ($clusters -notcontains $cluster) {
    & kind create cluster --name $cluster
}
& kubectl config use-context "kind-$cluster" | Out-Null

Write-Host "Applying namespace and secret..."
& kubectl apply -f "infra\k8s\00-namespace.yaml"
& kubectl apply -f $secretFile

Write-Host "Building images..."
& docker build -f "backend\Dockerfile" -t "pulseai-backend:local" .
if ($LASTEXITCODE -ne 0) { throw "Backend image build failed." }
& docker build -f "frontend\Dockerfile" -t "pulseai-frontend:local" .
if ($LASTEXITCODE -ne 0) { throw "Frontend image build failed." }
Write-Host "Building model image (torch + trained artifacts; may take a few minutes)..."
# Disable Buildx attestations: kind's importer can stall on OCI image indexes with extra manifests.
& docker build --provenance=false --sbom=false -f "model-service\Dockerfile" -t "pulseai-model-service:local" .
if ($LASTEXITCODE -ne 0) { throw "Model-service image build failed." }

Write-Host "Loading images into kind..."
$images = @(
    "pulseai-backend:local",
    "pulseai-frontend:local",
    "pulseai-model-service:local",
    "pgvector/pgvector:pg16",
    "redis:7-alpine",
    "redpandadata/redpanda:v24.2.7",
    "busybox:1.36"
)
foreach ($image in $images) {
    & docker image inspect $image *> $null
    if ($LASTEXITCODE -ne 0) {
        & docker pull $image
        if ($LASTEXITCODE -ne 0) { throw "Could not pull $image" }
    }
    if ($image -like "*:local") {
        & kind load docker-image $image --name $cluster
    }
    else {
        # Pulled images sometimes have missing content blobs for kind's importer.
        # Rebuild them locally so all layers are present, then restore the tag.
        $localTag = "pulseai-" + ($image -replace "[/:]", "-") + ":local"
        "FROM $image" | docker build -t $localTag -
        docker tag $localTag $image
        & kind load docker-image $image --name $cluster
    }
}

Write-Host "Applying manifests..."
& kubectl apply -k "infra\k8s"

Write-Host "Waiting for rollouts..."
& kubectl -n $cluster rollout status statefulset/postgres --timeout=180s
& kubectl -n $cluster wait --for=condition=complete job/pulseai-migrate --timeout=180s
& kubectl -n $cluster rollout status deployment/backend --timeout=180s
& kubectl -n $cluster rollout status deployment/worker --timeout=180s
& kubectl -n $cluster rollout status deployment/model-service --timeout=180s
& kubectl -n $cluster rollout status deployment/frontend --timeout=180s

try {
    & "$PSScriptRoot\metrics.ps1"
}
catch {
    Write-Warning "Metrics-server could not be installed: $_. HPA will need it later."
}

Write-Host @"

Ready. In two other terminals, start:
  kubectl -n $cluster port-forward svc/backend 8000:8000
  kubectl -n $cluster port-forward svc/frontend 30080:80

Then open http://127.0.0.1:30080 (API: http://127.0.0.1:8000/healthz).
"@
