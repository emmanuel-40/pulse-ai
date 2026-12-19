$ErrorActionPreference = "Stop"

$manifest = "https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml"

Write-Host "Installing/updating metrics-server..."
& kubectl apply -f $manifest
if ($LASTEXITCODE -ne 0) {
    throw "Could not download metrics-server manifest. Check internet access, or apply a local copy manually."
}

# kind's kubelet certificates are not trusted by metrics-server by default.
$currentArgs = & kubectl -n kube-system get deployment metrics-server -o jsonpath='{.spec.template.spec.containers[0].args}'
if ($currentArgs -notmatch "kubelet-insecure-tls") {
    Write-Host "Patching metrics-server for kind..."
    & kubectl -n kube-system patch deployment metrics-server --type=json -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
}

& kubectl -n kube-system rollout status deployment/metrics-server --timeout=180s

Write-Host "`nNode metrics:"
& kubectl top nodes

Write-Host "`nPulseAI pod metrics:"
& kubectl top pods -n pulseai

Write-Host "`nHPA status:"
& kubectl -n pulseai get hpa
