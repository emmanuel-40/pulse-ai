# Evaluation

This folder holds evaluation outputs that are easy to view.

```mermaid
flowchart LR
  E["ml/evaluate.py"] --> R["ml/artifacts/evaluation.json"]
  R --> C["evaluation/metrics-chart.svg"]
  R --> D["Decision: promote or keep baseline"]
```

- **Chart:** `metrics-chart.svg` (generated from `../artifacts/evaluation.json`).
- **Script:** `../evaluate.py` (kept in `ml/` so existing commands still work). Run from repo root:
  `..\\backend\\.venv\\Scripts\\python.exe ml\\evaluate.py --url http://127.0.0.1:8001`
- **What it does:** compares the saved baseline vs the served model on the held-out **validation** and **test** splits, checks for split leakage (exact text overlap), computes category metrics (accuracy, macro F1, confusion matrix) and summary metrics (ROUGE), then writes a report.
- **Main report:** `../artifacts/evaluation.json`
- **Per-model training metrics:** `../artifacts/category_baseline/metrics.json`, `../artifacts/category_transformer/metrics.json`, `../artifacts/summarizer_finetuned/metrics.json`
- **Split ids (reproducibility):** `../artifacts/category_baseline/split.json`, `../artifacts/summarizer_finetuned/split.json`

See `../README.md` for the full evaluation flow and how to interpret results.
