from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import torch
from datasets import Dataset
from sklearn.metrics import accuracy_score, precision_recall_fscore_support
from transformers import (
    AutoModelForSequenceClassification,
    AutoTokenizer,
    DataCollatorWithPadding,
    EarlyStoppingCallback,
    Trainer,
    TrainingArguments,
    set_seed,
)

ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT / "ml" / "data" / "notes_labeled.jsonl"
SPLIT_PATH = ROOT / "ml" / "artifacts" / "category_baseline" / "split.json"
ARTIFACT_DIR = ROOT / "ml" / "artifacts" / "category_transformer"
ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

# Small/standard model for CPU laptop. distilbert is reliable and still small.
MODEL_NAME = "distilbert-base-uncased"
MAX_LENGTH = 128


def load_rows() -> list[dict]:
    return [json.loads(line) for line in DATA_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_split(rows: list[dict]) -> dict[str, list[dict]]:
    by_id = {r["id"]: r for r in rows}
    if not SPLIT_PATH.exists():
        raise FileNotFoundError(f"Missing split file: {SPLIT_PATH}. Run baseline training first.")
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    return {
        "train": [by_id[i] for i in split["train_ids"]],
        "val": [by_id[i] for i in split["val_ids"]],
        "test": [by_id[i] for i in split["test_ids"]],
    }


def to_dataset(rows: list[dict], label2id: dict[str, int]) -> Dataset:
    return Dataset.from_list(
        [{"text": r["text"], "label": label2id[r["label"]], "id": r["id"]} for r in rows]
    )


def compute_metrics(eval_pred):
    logits, labels = eval_pred
    preds = np.argmax(logits, axis=-1)
    precision, recall, f1, _ = precision_recall_fscore_support(labels, preds, average="macro", zero_division=0)
    acc = accuracy_score(labels, preds)
    return {
        "accuracy": float(acc),
        "macro_f1": float(f1),
        "macro_precision": float(precision),
        "macro_recall": float(recall),
    }


def main() -> None:
    set_seed(42)

    rows = load_rows()
    labels = sorted({r["label"] for r in rows})
    label2id = {label: i for i, label in enumerate(labels)}
    id2label = {i: label for label, i in label2id.items()}
    split_rows = load_split(rows)
    split_ids = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))

    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)

    def tokenize(batch):
        return tokenizer(batch["text"], truncation=True, max_length=MAX_LENGTH)

    train_ds = to_dataset(split_rows["train"], label2id).map(tokenize, batched=True)
    val_ds = to_dataset(split_rows["val"], label2id).map(tokenize, batched=True)
    test_ds = to_dataset(split_rows["test"], label2id).map(tokenize, batched=True)

    model = AutoModelForSequenceClassification.from_pretrained(
        MODEL_NAME,
        num_labels=len(labels),
        id2label=id2label,
        label2id=label2id,
    )

    # CPU-friendly settings. For GPU, increase batch_size and reduce epochs as needed.
    use_fp16 = torch.cuda.is_available()
    args = TrainingArguments(
        output_dir=str(ARTIFACT_DIR / "checkpoints"),
        learning_rate=5e-5,
        per_device_train_batch_size=8,
        per_device_eval_batch_size=16,
        num_train_epochs=10,
        weight_decay=0.01,
        eval_strategy="epoch",
        save_strategy="epoch",
        load_best_model_at_end=True,
        metric_for_best_model="macro_f1",
        greater_is_better=True,
        logging_steps=10,
        save_total_limit=1,
        report_to="none",
        fp16=use_fp16,
        seed=42,
    )

    trainer = Trainer(
        model=model,
        args=args,
        train_dataset=train_ds,
        eval_dataset=val_ds,  # validation used for model selection/checkpoints
        processing_class=tokenizer,
        data_collator=DataCollatorWithPadding(tokenizer=tokenizer),
        compute_metrics=compute_metrics,
        callbacks=[EarlyStoppingCallback(early_stopping_patience=2)],
    )

    trainer.train()

    # Final unbiased evaluation on test set (held out).
    test_metrics = trainer.evaluate(test_ds, metric_key_prefix="test")
    val_metrics = trainer.evaluate(val_ds, metric_key_prefix="val")

    # Save deployable model artifact (best checkpoint already loaded).
    model_dir = ARTIFACT_DIR / "model"
    trainer.save_model(str(model_dir))
    tokenizer.save_pretrained(str(model_dir))

    meta = {
        "model_name": MODEL_NAME,
        "task": "note_category_classification",
        "labels": labels,
        "label2id": label2id,
        "max_length": MAX_LENGTH,
        "early_stopping_patience": 2,
        "max_epochs": 10,
        "split_sizes": {name: len(ids) for name, ids in split_ids.items()},
        "val_metrics": {k: float(v) for k, v in val_metrics.items() if isinstance(v, (int, float))},
        "test_metrics": {k: float(v) for k, v in test_metrics.items() if isinstance(v, (int, float))},
    }
    (ARTIFACT_DIR / "metrics.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    print("Transformer fine-tuning complete")
    print(f"model: {MODEL_NAME}")
    print(f"val:  accuracy={val_metrics['val_accuracy']:.3f} macro_f1={val_metrics['val_macro_f1']:.3f}")
    print(f"test: accuracy={test_metrics['test_accuracy']:.3f} macro_f1={test_metrics['test_macro_f1']:.3f}")
    print(f"saved: {ARTIFACT_DIR}")


if __name__ == "__main__":
    main()
