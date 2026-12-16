from __future__ import annotations

import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT / "ml" / "data" / "notes_labeled.jsonl"
ARTIFACT_DIR = ROOT / "ml" / "artifacts" / "category_baseline"
ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)


def load_data() -> pd.DataFrame:
    rows = [json.loads(line) for line in DATA_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    df = pd.DataFrame(rows)
    if df.empty:
        raise ValueError("Dataset is empty")
    return df


def main() -> None:
    df = load_data()
    X = df["text"]
    y = df["label"]

    # 70/15/15 split (train/val/test), stratified for class balance.
    X_train, X_temp, y_train, y_temp = train_test_split(
        X, y, test_size=0.30, random_state=42, stratify=y
    )
    X_val, X_test, y_val, y_test = train_test_split(
        X_temp, y_temp, test_size=0.50, random_state=42, stratify=y_temp
    )

    model = Pipeline(
        steps=[
            ("tfidf", TfidfVectorizer(ngram_range=(1, 2), min_df=1, max_features=5000)),
            ("clf", LogisticRegression(max_iter=1000, random_state=42)),
        ]
    )
    model.fit(X_train, y_train)

    def eval_split(name: str, Xs, ys) -> dict:
        pred = model.predict(Xs)
        return {
            "split": name,
            "accuracy": float(accuracy_score(ys, pred)),
            "macro_f1": float(f1_score(ys, pred, average="macro")),
            "report": classification_report(ys, pred, output_dict=True, zero_division=0),
            "confusion_matrix": confusion_matrix(ys, pred, labels=sorted(y.unique())).tolist(),
            "labels": sorted(y.unique()),
        }

    val_metrics = eval_split("val", X_val, y_val)
    test_metrics = eval_split("test", X_test, y_test)

    joblib.dump(model, ARTIFACT_DIR / "model.joblib")
    (ARTIFACT_DIR / "metrics.json").write_text(
        json.dumps({"val": val_metrics, "test": test_metrics}, indent=2),
        encoding="utf-8",
    )
    (ARTIFACT_DIR / "split.json").write_text(
        json.dumps(
            {
                "train_ids": df.loc[X_train.index, "id"].tolist(),
                "val_ids": df.loc[X_val.index, "id"].tolist(),
                "test_ids": df.loc[X_test.index, "id"].tolist(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    print("Baseline trained")
    print(f"val accuracy={val_metrics['accuracy']:.3f} macro_f1={val_metrics['macro_f1']:.3f}")
    print(f"test accuracy={test_metrics['accuracy']:.3f} macro_f1={test_metrics['macro_f1']:.3f}")
    print(f"saved: {ARTIFACT_DIR}")


if __name__ == "__main__":
    main()
