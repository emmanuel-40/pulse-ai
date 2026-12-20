from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import joblib
from metrics import classification_metrics, rouge_scores

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
ARTIFACT_DIR = ROOT / "artifacts"
NOTES_PATH = DATA_DIR / "notes_labeled.jsonl"
SUMMARIES_PATH = DATA_DIR / "summaries_labeled.jsonl"
CATEGORY_SPLIT_PATH = ARTIFACT_DIR / "category_baseline" / "split.json"
SUMMARY_SPLIT_PATH = ARTIFACT_DIR / "summarizer_finetuned" / "split.json"
BASELINE_PATH = ARTIFACT_DIR / "category_baseline" / "model.joblib"
CATEGORY_BASELINE_METRICS = ARTIFACT_DIR / "category_baseline" / "metrics.json"
CATEGORY_TRANSFORMER_METRICS = ARTIFACT_DIR / "category_transformer" / "metrics.json"
SUMMARY_BASELINE_METRICS = ARTIFACT_DIR / "summarizer_finetuned" / "metrics.json"


def extractive_summary(text: str) -> str:
    """Mirror the model-service rule path so the learned path has a fair baseline."""
    parts = [part.strip(" -\t") for part in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if part.strip(" -\t")]
    if not parts:
        words = text.split()
        if not words:
            return "Empty note"
        snippet = " ".join(words[:40])
        return snippet if len(words) <= 40 else f"{snippet}..."
    summary = " ".join(parts[:2])
    words = summary.split()
    if len(words) > 45:
        return " ".join(words[:45]) + "..."
    return summary


def training_recommendation(evaluated: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compare saved artifacts using the sealed test split, independent of what is served."""
    report: dict[str, Any] = {}
    if CATEGORY_BASELINE_METRICS.exists() and CATEGORY_TRANSFORMER_METRICS.exists():
        baseline = json.loads(CATEGORY_BASELINE_METRICS.read_text(encoding="utf-8"))
        transformer = json.loads(CATEGORY_TRANSFORMER_METRICS.read_text(encoding="utf-8"))
        base_f1 = float(baseline["test"]["macro_f1"])
        trans_f1 = float(transformer["test_metrics"]["test_macro_f1"])
        gain = trans_f1 - base_f1
        report["category"] = {
            "baseline_test_macro_f1": base_f1,
            "transformer_test_macro_f1": trans_f1,
            "gain": gain,
            "decision": "promote_transformer" if gain >= 0.02 else "keep_baseline_or_collect_more_data",
        }

    if SUMMARY_BASELINE_METRICS.exists():
        summary_metrics = json.loads(SUMMARY_BASELINE_METRICS.read_text(encoding="utf-8"))
        served_test = (evaluated or {}).get("summaries", {}).get("test", {})
        model_long = served_test.get("service_rouge_long_only") or {}
        baseline_long = served_test.get("extractive_baseline_rouge_long_only") or {}
        model_rouge = model_long.get("rougeL")
        baseline_rouge = baseline_long.get("rougeL")
        if model_rouge is None or baseline_rouge is None:
            report["summaries"] = {
                "transformer_test_rougeL": float(summary_metrics["test_metrics"]["test_rougeL"]),
                "note": "Served long-only ROUGE was unavailable; compare with extractive_baseline_rouge_long_only.",
            }
        else:
            gain = float(model_rouge) - float(baseline_rouge)
            report["summaries"] = {
                "transformer_test_rougeL_long_only": float(model_rouge),
                "extractive_test_rougeL_long_only": float(baseline_rouge),
                "gain": gain,
                "long_test_examples": served_test.get("n_long_enough_for_finetuned"),
                "decision": "promote_finetuned" if gain >= 0.02 else "keep_extractive_or_collect_more_data",
            }
    return report


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_split(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        raise FileNotFoundError(f"Missing split file: {path}. Run the matching training script first.")
    return json.loads(path.read_text(encoding="utf-8"))


def leakage_check(
    rows: Sequence[dict[str, Any]],
    split: dict[str, list[str]],
    text_key: str,
) -> dict[str, Any]:
    by_id = {str(row["id"]): row for row in rows}
    split_names = ("train_ids", "val_ids", "test_ids")
    counts = {name: len(split.get(name, [])) for name in split_names}
    seen: dict[str, str] = {}
    overlap: list[dict[str, str]] = []
    missing_ids: list[str] = []

    for name in split_names:
        for item_id in split.get(name, []):
            row = by_id.get(str(item_id))
            if row is None:
                missing_ids.append(str(item_id))
                continue
            text = str(row[text_key]).strip()
            owner = seen.get(text)
            if owner and owner != name:
                overlap.append({"text": text, "splits": f"{owner}/{name}"})
            else:
                seen[text] = name

    return {
        "split_sizes": counts,
        "missing_ids": missing_ids,
        "exact_text_overlaps": overlap[:20],
        "exact_text_overlap_count": len(overlap),
    }


def analyze_many(client: httpx.Client, texts: Sequence[str]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for text in texts:
        response = client.post("/analyze", json={"content": text, "source_type": "text"})
        response.raise_for_status()
        results.append(response.json())
    return results


def evaluate_category_split(
    client: httpx.Client,
    rows_by_id: dict[str, dict[str, Any]],
    split: dict[str, list[str]],
    split_key: str,
    split_name: str,
    baseline: Any,
) -> dict[str, Any]:
    split_rows = [rows_by_id[str(note_id)] for note_id in split[split_key]]
    texts = [str(row["text"]) for row in split_rows]
    truth = [str(row["label"]) for row in split_rows]

    baseline_pred = [str(value) for value in baseline.predict(texts)]
    service_results = analyze_many(client, texts)
    service_pred = [str(row["category"]) for row in service_results]
    versions = Counter(str(row.get("model_version", "unknown")) for row in service_results)

    report = {
        "n": len(split_rows),
        "baseline": classification_metrics(truth, baseline_pred),
        "service": classification_metrics(truth, service_pred),
        "service_model_versions": dict(versions),
    }

    print(f"\n== Category {split_name} ==")
    print(f"samples: {report['n']}")
    print(f"baseline      accuracy={report['baseline']['accuracy']:.3f}  macro_f1={report['baseline']['macro_f1']:.3f}")
    print(f"model-service accuracy={report['service']['accuracy']:.3f}  macro_f1={report['service']['macro_f1']:.3f}")
    return report


def evaluate_categories(client: httpx.Client) -> dict[str, Any]:
    rows = load_jsonl(NOTES_PATH)
    rows_by_id = {str(row["id"]): row for row in rows}
    split = load_split(CATEGORY_SPLIT_PATH)
    baseline = joblib.load(BASELINE_PATH)

    report = {
        "leakage": leakage_check(rows, split, "text"),
        "val": evaluate_category_split(client, rows_by_id, split, "val_ids", "validation", baseline),
        "test": evaluate_category_split(client, rows_by_id, split, "test_ids", "test", baseline),
    }
    return report


def evaluate_summary_split(
    client: httpx.Client,
    rows_by_id: dict[str, dict[str, Any]],
    split: dict[str, list[str]],
    split_key: str,
    split_name: str,
) -> dict[str, Any]:
    split_rows = [rows_by_id[str(row_id)] for row_id in split[split_key]]
    texts = [str(row["text"]) for row in split_rows]
    references = [str(row["summary"]) for row in split_rows]
    results = analyze_many(client, texts)
    predictions = [str(row["summary"]) for row in results]
    baseline_predictions = [extractive_summary(text) for text in texts]
    versions = Counter(str(row.get("model_version", "unknown")) for row in results)

    long_indices = [i for i, text in enumerate(texts) if len(text.split()) >= 25]
    long_report = (
        rouge_scores([predictions[i] for i in long_indices], [references[i] for i in long_indices])
        if long_indices
        else None
    )
    long_baseline_report = (
        rouge_scores(
            [baseline_predictions[i] for i in long_indices],
            [references[i] for i in long_indices],
        )
        if long_indices
        else None
    )

    report = {
        "n": len(split_rows),
        "n_long_enough_for_finetuned": len(long_indices),
        "service_rouge_all": rouge_scores(predictions, references),
        "service_rouge_long_only": long_report,
        "extractive_baseline_rouge_all": rouge_scores(baseline_predictions, references),
        "extractive_baseline_rouge_long_only": long_baseline_report,
        "model_paths_used": dict(versions),
    }

    print(f"\n== Summaries {split_name} ==")
    print(f"samples: {report['n']} (long enough for fine-tuned path: {len(long_indices)})")
    print("service:")
    for name, score in report["service_rouge_all"].items():
        print(f"  all:  {name}={score:.3f}")
    print("extractive baseline:")
    for name, score in report["extractive_baseline_rouge_all"].items():
        print(f"  all:  {name}={score:.3f}")
    if long_report and long_baseline_report:
        print("long-only:")
        for name in long_report:
            print(
                f"  {name}: service={long_report[name]:.3f} "
                f"baseline={long_baseline_report[name]:.3f}"
            )
    return report


def evaluate_summaries(client: httpx.Client) -> dict[str, Any]:
    rows = load_jsonl(SUMMARIES_PATH)
    rows_by_id = {str(row["id"]): row for row in rows}
    split = load_split(SUMMARY_SPLIT_PATH)

    return {
        "leakage": leakage_check(rows, split, "text"),
        "val": evaluate_summary_split(client, rows_by_id, split, "val_ids", "validation"),
        "test": evaluate_summary_split(client, rows_by_id, split, "test_ids", "test"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate trained PulseAI models on held-out data.")
    parser.add_argument("--url", default="http://127.0.0.1:8001", help="model-service base URL")
    parser.add_argument("--timeout", type=float, default=60.0, help="request timeout in seconds")
    parser.add_argument(
        "--output",
        default=str(ARTIFACT_DIR / "evaluation.json"),
        help="where to write the JSON report",
    )
    args = parser.parse_args()

    try:
        with httpx.Client(base_url=args.url, timeout=args.timeout) as client:
            client.get("/healthz").raise_for_status()
            evaluated = {
                "category": evaluate_categories(client),
                "summaries": evaluate_summaries(client),
            }
            report = {
                **evaluated,
                "training_recommendation": training_recommendation(evaluated),
            }
    except httpx.HTTPError as exc:
        raise SystemExit(
            f"Cannot reach model-service at {args.url}: {exc}\n"
            "Start it locally or run:\n"
            "  kubectl -n pulseai port-forward svc/model-service 8001:8001 --address 127.0.0.1"
        ) from exc

    print("\n== Training recommendation ==")
    print(json.dumps(report["training_recommendation"], indent=2))

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved report: {output}")


if __name__ == "__main__":
    main()
