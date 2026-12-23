# PulseAI local Kubernetes lab (kind)

This is a **learning environment**. It runs the same container images you would deploy, but on a single-node Kubernetes cluster inside Docker. It is enough to learn the Kubernetes primitives you will use in production: Pods, Deployments, Services, ConfigMaps, Secrets, Probes, StatefulSets/PVCs, Jobs, resource requests/limits, rollouts/rollbacks, HPA, and debugging.

It is **not** a perfect replica of production cloud (see "What this does not teach" at the end).

---

## 1. Mental model (read this first)

Kubernetes is a **reconciliation loop**. You declare *desired state* in YAML, and controllers keep the *actual state* close to it.

| Object | What it really does | PulseAI example |
| --- | --- | --- |
| Pod | Smallest unit: one or more containers, shared network/storage | one `backend` container |
| Deployment | "Keep N identical Pods running"; handles rolling updates | `backend` with 2 replicas |
| ReplicaSet | Created by Deployment; owns the Pods | hidden behind Deployment |
| Service | Stable DNS name + IP that forwards to a set of Pods | `backend:8000` |
| ConfigMap | Non-secret configuration | Groq model, limits, Redis URL |
| Secret | Base64-encoded (not encrypted!) config | JWT key, DB password, API keys |
| Probe | Kubernetes health check: startup/readiness/liveness | `/healthz`, `/readyz` |
| StatefulSet | Pods with stable identity + storage | Postgres with a PVC |
| PVC / PV | Request for durable disk | Postgres data volume |
| Job | Run to completion | Alembic migrations |
| HPA | Adds/removes Pods from metrics | scale `backend` at 70% CPU |
| Namespace | Logical boundary/name scope | `pulseai` |

Key idea: **you almost never create a bare Pod**. You create a Deployment/StatefulSet/Job and it creates Pods for you.

### Cluster topology

```mermaid
flowchart TB
  subgraph Kind["kind cluster: pulseai"]
    subgraph NS["namespace: pulseai"]
      FE["frontend Deployment<br/>NodePort 30080"]
      API["backend Deployment<br/>Service :8000"]
      W["worker Deployment"]
      MS["model-service Deployment<br/>Service :8001"]
      PG["postgres StatefulSet<br/>PVC, pgvector"]
      RD[("Redis")]
      RP["Redpanda / Kafka"]
      MIG["migrate Job<br/>runs once"]
    end
  end

  HOST["Developer machine"] -->|port-forward 30080| FE
  HOST -.->|optional port-forward 8000| API
  FE -->|nginx proxies /api and /healthz| API
  API --> PG
  API --> RD
  API --> RP
  API --> MS
  RP --> W
  W --> PG
  W --> MS
  MIG --> PG
```

A request follows `frontend -> backend -> Postgres`. Analysis follows `backend outbox -> broker -> worker -> model-service -> Postgres`. The migration Job runs once before workloads need the schema.

### Reconciliation loop

```mermaid
flowchart LR
  YAML["YAML desired state"] --> API["Kubernetes API"]
  API --> CTRL["Controllers"]
  CTRL --> OBS["Observe actual state"]
  OBS --> DIFF{"Difference?"}
  DIFF -->|yes| ACT["Create, update, or delete Pods"]
  ACT --> OBS
  DIFF -->|no| STABLE["Stable"]
```

### Dockerfile vs docker-compose vs Kubernetes (easy distinction)

| Thing | What it is | Contains Kubernetes? |
| --- | --- | --- |
| `backend/Dockerfile`, `frontend/Dockerfile` | Recipe to build **one app image** (Python deps + code, or Node build + nginx) | No |
| `docker-compose.yml` | Runs supporting services on your laptop (pgvector Postgres, Redis, Redpanda) | No |
| `infra/k8s/*.yaml` | Tells a cluster how to run those same images and services | Yes |

Flow:

```text
code → Dockerfile → docker build → image
     → kind load (local) or docker push (production registry)
     → Kubernetes YAML → cluster runs Pods from the image
```

The YAML is basically the same in the local lab and in production. You change the image tag, real secret values, Ingress/TLS, storage class, and replica counts: not the whole approach.

---

## 2. Prerequisites (Windows)

1. Docker Desktop running (Linux containers).
2. `kubectl` and `kind`:
   ```powershell
   winget install -e --id Kubernetes.kubectl
   winget install -e --id Kubernetes.kind
   ```
   If `winget` does not have them, download `kubectl.exe` and `kind.exe` from their GitHub releases and put both on your `PATH`. Verify:
   ```powershell
   kubectl version --client
   kind version
   docker info
   ```

---

## 3. Bring up the cluster and app

Run all commands from the **repo root** (`...\pulseai`). There is also a script that does steps 1–7 for you: `powershell -File infra\k8s\setup.ps1` (and `teardown.ps1` to delete the cluster). If the script fails, follow the manual steps below to see what each command does.

```powershell
# 1) Create a local cluster
kind create cluster --name pulseai
kubectl cluster-info --context kind-pulseai

# 2) Create your local secret (gitignored). Edit the placeholders.
Copy-Item infra\k8s\02-secret.example.yaml infra\k8s\secret.yaml
notepad infra\k8s\secret.yaml

# 3) Namespace + secret must exist before workloads start
kubectl apply -f infra\k8s\00-namespace.yaml
kubectl apply -f infra\k8s\secret.yaml

# 4) Build the two images from the repo root
docker build -f backend\Dockerfile  -t pulseai-backend:local .
docker build -f frontend\Dockerfile -t pulseai-frontend:local .

# 5) kind does not pull from your local Docker daemon by default: load them
kind load docker-image pulseai-backend:local  --name pulseai
kind load docker-image pulseai-frontend:local --name pulseai

# 6) Apply everything else
kubectl apply -k infra\k8s

# 7) Watch it converge
kubectl -n pulseai get pods -w
```

Wait until all Pods are `Running` (Postgres first, then migrate Job completes, then backend/worker/frontend).

```powershell
kubectl -n pulseai get jobs
kubectl -n pulseai logs job/pulseai-migrate
kubectl -n pulseai get pvc
```

### Reach the app

```powershell
# Frontend (NodePort 30080 may not be reachable from Windows Docker Desktop)
kubectl -n pulseai port-forward svc/frontend 30080:80

# Optional: direct API access for curl or Swagger
kubectl -n pulseai port-forward svc/backend 8000:8000

# Optional model service
kubectl -n pulseai port-forward svc/model-service 8001:8001
```

- App (UI, API proxy, health): <http://127.0.0.1:30080>
- API health via the proxy: <http://127.0.0.1:30080/healthz>
- Direct API health (only with the 8000 forward): <http://127.0.0.1:8000/healthz>

The frontend image is built with an empty `VITE_API_URL` (same-origin), and nginx in the frontend pod proxies `/api/` and `/healthz` to `http://backend:8000`. Only the 30080 forward is needed to use the app. Cookies use `COOKIE_SECURE=false` / `SameSite=lax` because this lab is plain HTTP on localhost. **Production must use HTTPS + secure cookies.**

### Model service (trained HF artifacts)

`model-service` uses its own image (`pulseai-model-service:local`) because it needs CPU PyTorch, `transformers`, `sentence-transformers`, and the trained files under `ml/artifacts/`. `setup.ps1` builds and loads it automatically with Buildx attestations disabled (`--provenance=false --sbom=false`); kind's importer can otherwise stall on the extra OCI manifests.

The ConfigMap sets `ANALYZER_ENGINE=hf`, so `/analyze` uses the fine-tuned category transformer and loads the fine-tuned T5 summarizer for long notes. Notes under 25 words still use extractive rules on purpose: that is a product decision, not a missing model. Action-item and keyword extraction remain deterministic rules by design. `/embed` serves real sentence-transformer vectors to the backend; the backend only falls back to hash vectors if the service is unreachable. See `ml/README.md` before treating the summarizer as production-quality.

Verify the trained path:

```powershell
kubectl -n pulseai exec deploy/backend -- python -c "import httpx,json; text='The product team held a long planning meeting about the upcoming launch. We discussed the roadmap, agreed the landing page must ship on Friday, and confirmed the demo needs to be ready before the customer call.'; r=httpx.post('http://model-service:8001/analyze', json={'content':text}, timeout=60); print(json.dumps(r.json(), indent=2))"
```

You should see `model_version` starting with `ft-sum:t5-small|ft-transformer:model`.

After retraining, rebuild and reload the model image before trusting the cluster:

```powershell
docker build --provenance=false --sbom=false -f model-service\Dockerfile -t pulseai-model-service:local .
& $kind load docker-image pulseai-model-service:local --name pulseai
kubectl -n pulseai rollout restart deployment/model-service
```

To compare baseline vs transformer on validation and sealed test ids (and ROUGE for summaries), run the evaluation script against the forwarded model service:

```powershell
& ".\backend\.venv\Scripts\python.exe" "ml\evaluate.py" --url http://127.0.0.1:8001
```

It writes `ml/artifacts/evaluation.json` and prints explicit category and summary recommendations. Compare the fine-tuned summarizer using `service_rouge_long_only` versus `extractive_baseline_rouge_long_only`; it does not yet beat the baseline on the sealed test split.

---

## 4. Everyday commands you will actually use

```powershell
kubectl -n pulseai get pods                      # list
kubectl -n pulseai get pods -o wide              # + node/IP
kubectl -n pulseai describe pod <pod>            # events, probes, env, why Pending
kubectl -n pulseai logs <pod>                    # stdout
kubectl -n pulseai logs <pod> --previous         # logs of a crashed container
kubectl -n pulseai logs -f deploy/backend        # follow, all pods of deployment
kubectl -n pulseai exec -it <pod> -- sh          # shell inside a pod
kubectl -n pulseai port-forward svc/backend 8000:8000
kubectl -n pulseai top pods                      # needs metrics-server
kubectl -n pulseai apply -f file.yaml            # declarative create/update
kubectl -n pulseai delete -f file.yaml           # declarative delete
kubectl -n pulseai explain deployment.spec       # built-in docs
```

Useful shortcuts: `po` (pods), `svc`, `deploy`, `cm`, `sec`, `no` (nodes), `-o yaml`, `--watch`.

---

## 5. Labs (do these in order)

### Lab A: Reconciliation / self-healing

```powershell
kubectl -n pulseai get pods
kubectl -n pulseai delete pod -l app=backend
kubectl -n pulseai get pods -w
```

The Deployment recreates the Pod automatically. **You declared 2 replicas; Kubernetes made it so.** This is the core idea.

### Lab B: Scale up and down

```powershell
kubectl -n pulseai scale deployment/backend --replicas=3
kubectl -n pulseai get pods
kubectl -n pulseai describe service backend | Select-String Endpoints
```

The Service endpoints list grows. Requests through `backend:8000` are load-balanced across the 3 Pods. Scale back to 2 when done.

### Lab C: Rolling update and rollback

```powershell
# Force a new ReplicaSet by restarting the Deployment
kubectl -n pulseai rollout restart deployment/backend
kubectl -n pulseai rollout status deployment/backend
kubectl -n pulseai rollout history deployment/backend
kubectl -n pulseai rollout undo deployment/backend
```

Watch the Pods: new ones come up, readiness probe passes, then old ones are terminated. No downtime if readiness is correct.

### Lab D: ConfigMap vs Secret

```powershell
kubectl -n pulseai get configmap pulseai-config -o yaml
kubectl -n pulseai get secret pulseai-secret -o yaml
```

Secret values are only **base64**, readable by anyone with `get secret` access. That is why real production uses a secret manager / encryption at rest / RBAC. To change config:

```powershell
# Edit LOG_LEVEL in 01-configmap.yaml, then:
kubectl apply -f infra\k8s\01-configmap.yaml
kubectl -n pulseai rollout restart deployment/backend
```

`envFrom` is read at **Pod start**, so a ConfigMap change requires a restart (mounted files can update without one: a useful advanced exercise).

### Lab E: Probes: readiness vs liveness

- **Readiness** = "send me traffic?" (failure removes the Pod from Service endpoints).
- **Liveness** = "restart me if I am stuck".

Exercise: temporarily change the backend readiness path to `/does-not-exist`, apply, and watch:

```powershell
kubectl -n pulseai get pods -w
kubectl -n pulseai describe pod -l app=backend | Select-String -Pattern "Readiness|Liveness|Events" -Context 0,6
```

The Pod stays `Running` but `NOT READY` and gets no traffic. Restore the file and re-apply.

### Lab F: Persistent storage with StatefulSet

```powershell
kubectl -n pulseai get pvc
kubectl -n pulseai delete pod -l app=postgres
kubectl -n pulseai get pods -w
```

The replacement Postgres Pod reattaches the **same PVC**. Data survives Pod deletion. (Deleting the PVC is what actually destroys it.)

### Lab G: Migration Job

```powershell
kubectl -n pulseai delete job pulseai-migrate
kubectl apply -f infra\k8s\06-db-migrate-job.yaml
kubectl -n pulseai logs -f job/pulseai-migrate
```

A Job runs once to completion; a Deployment runs forever. Same image, different workload type. The `wait-for-postgres` initContainer demonstrates startup dependencies (production should still make the app retry, not rely only on init containers).

### Lab H: HPA (autoscaling)

```powershell
# Metrics-server is needed for CPU metrics. setup.ps1 already attempts this;
# to install/repair it on its own, run:
powershell -File infra\k8s\metrics.ps1

kubectl -n pulseai top pods
kubectl -n pulseai get hpa
```

Generate load (`for ($i=0; $i -lt 200; $i++) { Invoke-WebRequest http://127.0.0.1:8000/healthz -UseBasicParsing }`) and watch `kubectl -n pulseai get hpa -w`. Note: HPA scales Deployments, not StatefulSets/Jobs.

### Lab I: NetworkPolicies (optional, with Calico)

kind's default CNI ignores NetworkPolicy. To enforce them, recreate the cluster with Calico, then:

```powershell
kubectl apply -f infra\k8s\12-networkpolicy.yaml
kubectl -n pulseai get networkpolicy
```

Default-deny ingress + explicit allows is the production starting point. Egress is left open in this lab because the app calls Groq/Brevo and DNS; in production you would lock egress down too.

### Lab J: Secret rotation

```powershell
# Change JWT_SECRET_KEY in secret.yaml, then:
kubectl apply -f infra\k8s\secret.yaml
kubectl -n pulseai rollout restart deployment/backend
kubectl -n pulseai rollout restart deployment/worker
```

Existing JWT cookies become invalid: expected. Never commit `secret.yaml`.

---

## 6. Troubleshooting cheat sheet

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `ImagePullBackOff` / `ErrImagePull` | Image not loaded into kind | `kind load docker-image ... --name pulseai` |
| `kind create cluster` fails pulling `kindest/node` | Docker registry/network hiccup | Retry `docker pull kindest/node:v1.37.0`, then re-run `kind create cluster` |
| `kind load` says `content digest ... not found` | Pulled image has incomplete blobs for kind's importer | `setup.ps1` rebuilds these locally first; or `docker build -t localtag -` from `FROM <image>` then `docker tag` |
| `kubectl top` / HPA shows no metrics | metrics-server missing | `powershell -File infra\k8s\metrics.ps1` |
| `CrashLoopBackOff` on backend | Bad `DATABASE_URL`, secret not created, DB not ready | `kubectl -n pulseai logs <pod> --previous`, `describe pod` |
| Job fails | Migration cannot reach Postgres | Check secret + `kubectl -n pulseai logs job/pulseai-migrate` |
| Pod `Pending` | No storage/PVC, insufficient resources | `kubectl -n pulseai describe pod <pod>` → Events |
| Health probe fails | Wrong path/port | `kubectl -n pulseai logs <pod>`, check `01-configmap.yaml` |
| Login cookie not sent | `COOKIE_SECURE=true` over HTTP, wrong CORS | Lab uses `false` + `lax`; production needs HTTPS |
| `kubectl` context wrong | Using wrong cluster | `kubectl config use-context kind-pulseai` |

---

## 7. What this teaches vs what it does not

**You will learn (and can put on your CV):** declarative desired state, Pods/Deployments/ReplicaSets, Services and cluster DNS, ConfigMap/Secret split, liveness/readiness probes, rolling updates and rollbacks, resource requests/limits, PVC/StatefulSet for stateful data, Jobs vs Deployments, HPA, namespace scoping, and real debugging (`logs`, `describe`, `events`, `exec`).

**You still need cloud/production learning:**

- Managed services: cloud DB backups/HA, managed Redis/Kafka, object storage.
- Ingress controller + real DNS + TLS/certificates (cert-manager), not NodePort.
- Cloud IAM / RBAC integration and workload identity (IRSA, GKE Workload Identity, etc.).
- Multi-node scheduling, affinity/taints/tolerations, topology spread, pod disruption budgets.
- StorageClasses, CSI drivers, volume expansion, backup/restore.
- Observability stack: Prometheus + Grafana + Loki/OpenTelemetry, SLOs, alerting.
- Secret managers (Vault, AWS Secrets Manager, SOPS) and encryption at rest.
- Helm/Kustomize at scale, GitOps (Argo CD/Flux), CI → image → deploy pipelines.
- Cluster upgrades, node pooling, cost optimization, autoscaling node groups.
- Real global concerns: CDN, WAF, DDoS protection, rate limiting at the edge, compliance.

Local kind gives you the **Kubernetes fundamentals**; the list above is the **production layer** you add later.

---

## 8. Clean up / restart

```powershell
kind delete cluster --name pulseai
# Then repeat section 3 to rebuild from scratch.
```

If local images change, rebuild and reload:

```powershell
docker build -f backend\Dockerfile  -t pulseai-backend:local .
kind load docker-image pulseai-backend:local --name pulseai
kubectl -n pulseai rollout restart deployment/backend deployment/worker
```
