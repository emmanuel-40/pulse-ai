from __future__ import annotations

import json
import sys
from pathlib import Path
from random import Random

import numpy as np
from datasets import Dataset
from transformers import (
    AutoModelForSeq2SeqLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    EarlyStoppingCallback,
    GenerationConfig,
    Seq2SeqTrainer,
    Seq2SeqTrainingArguments,
    set_seed,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from metrics import rouge_scores

# Track B: small seq2seq summarization fine-tuning (CPU-friendly proof of concept).
# This is intentionally small. For production quality, use more curated data.

ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT / "ml" / "data" / "summaries_labeled.jsonl"
ARTIFACT_DIR = ROOT / "ml" / "artifacts" / "summarizer_finetuned"
SPLIT_PATH = ARTIFACT_DIR / "split.json"
ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

# Small seq2seq model. t5-small is CPU-feasible for a tiny demo dataset.
MODEL_NAME = "t5-small"
MAX_INPUT = 384
MAX_TARGET = 96


def load_rows() -> list[dict]:
    return [json.loads(line) for line in DATA_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    set_seed(42)
    rows = load_rows()
    by_id = {row["id"]: row for row in rows}
    ids = [row["id"] for row in rows]
    Random(42).shuffle(ids)

    # 70/15/15 split. Validation selects the checkpoint; test stays sealed.
    n_train = int(len(ids) * 0.7)
    n_val = int(len(ids) * 0.15)
    split = {
        "train_ids": ids[:n_train],
        "val_ids": ids[n_train : n_train + n_val],
        "test_ids": ids[n_train + n_val :],
    }
    SPLIT_PATH.write_text(json.dumps(split, indent=2), encoding="utf-8")
    train_rows = [by_id[item_id] for item_id in split["train_ids"]]
    val_rows = [by_id[item_id] for item_id in split["val_ids"]]

    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    model = AutoModelForSeq2SeqLM.from_pretrained(MODEL_NAME)

    def preprocess(batch):
        # T5 expects a task prefix for summarization.
        texts = ["summarize note clearly and factually: " + t for t in batch["text"]]
        inputs = tokenizer(texts, max_length=MAX_INPUT, truncation=True)
        labels = tokenizer(text_target=batch["summary"], max_length=MAX_TARGET, truncation=True)
        inputs["labels"] = labels["input_ids"]
        return inputs

    train_ds = Dataset.from_list(train_rows).map(preprocess, batched=True, remove_columns=["id", "text", "summary"])
    val_ds = Dataset.from_list(val_rows).map(preprocess, batched=True, remove_columns=["id", "text", "summary"])
    test_ds = Dataset.from_list([by_id[item_id] for item_id in split["test_ids"]]).map(
        preprocess, batched=True, remove_columns=["id", "text", "summary"]
    )

    def compute_metrics(eval_pred):
        predictions, labels = eval_pred
        if isinstance(predictions, tuple):
            predictions = predictions[0]
        # Transformers 5.x can emit negative ids in nested generation outputs.
        predictions = np.where(np.asarray(predictions) < 0, tokenizer.pad_token_id, predictions)
        labels = np.where(np.asarray(labels) != -100, labels, tokenizer.pad_token_id)
        decoded_preds = tokenizer.batch_decode(predictions, skip_special_tokens=True)
        decoded_labels = tokenizer.batch_decode(labels, skip_special_tokens=True)
        scores = rouge_scores(decoded_preds, decoded_labels)
        return {name: float(score) for name, score in scores.items()}

    generation_config = GenerationConfig(
        max_new_tokens=MAX_TARGET,
        min_new_tokens=10,
        num_beams=2,
        do_sample=False,
        pad_token_id=tokenizer.pad_token_id,
        decoder_start_token_id=tokenizer.pad_token_id,
        eos_token_id=tokenizer.eos_token_id,
    )

    args = Seq2SeqTrainingArguments(
        output_dir=str(ARTIFACT_DIR / "checkpoints"),
        learning_rate=5e-5,
        per_device_train_batch_size=2,
        per_device_eval_batch_size=2,
        num_train_epochs=8,
        weight_decay=0.01,
        eval_strategy="epoch",
        save_strategy="epoch",
        load_best_model_at_end=True,
        metric_for_best_model="rougeL",
        greater_is_better=True,
        logging_steps=5,
        save_total_limit=1,
        predict_with_generate=True,
        generation_config=generation_config,
        report_to="none",
        seed=42,
    )

    trainer = Seq2SeqTrainer(
        model=model,
        args=args,
        train_dataset=train_ds,
        eval_dataset=val_ds,  # validation selects the checkpoint, test stays sealed
        processing_class=tokenizer,
        data_collator=DataCollatorForSeq2Seq(tokenizer=tokenizer, model=model),
        compute_metrics=compute_metrics,
        callbacks=[EarlyStoppingCallback(early_stopping_patience=2)],
    )

    trainer.train()

    # Final unbiased evaluation on the sealed test split, using the best checkpoint.
    val_metrics = trainer.evaluate(val_ds, metric_key_prefix="val")
    test_metrics = trainer.predict(test_ds, metric_key_prefix="test").metrics

    model_dir = ARTIFACT_DIR / "model"
    trainer.save_model(str(model_dir))
    tokenizer.save_pretrained(str(model_dir))

    meta = {
        "model_name": MODEL_NAME,
        "task": "abstractive_summarization",
        "split_sizes": {name: len(ids) for name, ids in split.items()},
        "val_metrics": {k: float(v) for k, v in val_metrics.items() if isinstance(v, (int, float))},
        "test_metrics": {k: float(v) for k, v in test_metrics.items() if isinstance(v, (int, float))},
    }
    (ARTIFACT_DIR / "metrics.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    print("Summarizer fine-tune complete")
    print(f"val:  rougeL={val_metrics['val_rougeL']:.3f} eval_loss={val_metrics['val_loss']:.3f}")
    print(f"test: rougeL={test_metrics['test_rougeL']:.3f} eval_loss={test_metrics['test_loss']:.3f}")
    print(f"saved: {ARTIFACT_DIR}")


if __name__ == "__main__":
    main()
