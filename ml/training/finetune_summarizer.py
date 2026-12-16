from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from datasets import Dataset
from transformers import (
    AutoModelForSeq2SeqLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    Seq2SeqTrainer,
    Seq2SeqTrainingArguments,
    set_seed,
)

# Track B: small seq2seq summarization fine-tuning (CPU-friendly proof of concept).
# This is intentionally small. For production quality, use more curated data.

ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT / "ml" / "data" / "summaries_labeled.jsonl"
ARTIFACT_DIR = ROOT / "ml" / "artifacts" / "summarizer_finetuned"
ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)

# Small seq2seq model. t5-small is CPU-feasible for a tiny demo dataset.
MODEL_NAME = "t5-small"
MAX_INPUT = 256
MAX_TARGET = 64


def load_rows() -> list[dict]:
    return [json.loads(line) for line in DATA_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    set_seed(42)
    rows = load_rows()
    # tiny dataset: simple deterministic split
    split = int(len(rows) * 0.8)
    train_rows = rows[:split]
    val_rows = rows[split:]

    tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
    model = AutoModelForSeq2SeqLM.from_pretrained(MODEL_NAME)

    def preprocess(batch):
        # T5 expects a task prefix for summarization.
        texts = ["summarize: " + t for t in batch["text"]]
        inputs = tokenizer(texts, max_length=MAX_INPUT, truncation=True)
        labels = tokenizer(text_target=batch["summary"], max_length=MAX_TARGET, truncation=True)
        inputs["labels"] = labels["input_ids"]
        return inputs

    train_ds = Dataset.from_list(train_rows).map(preprocess, batched=True, remove_columns=["id", "text", "summary"])
    val_ds = Dataset.from_list(val_rows).map(preprocess, batched=True, remove_columns=["id", "text", "summary"])

    args = Seq2SeqTrainingArguments(
        output_dir=str(ARTIFACT_DIR / "checkpoints"),
        learning_rate=5e-5,
        per_device_train_batch_size=2,
        per_device_eval_batch_size=2,
        num_train_epochs=5,
        weight_decay=0.01,
        eval_strategy="epoch",
        save_strategy="epoch",
        logging_steps=5,
        save_total_limit=1,
        predict_with_generate=True,
        report_to="none",
        seed=42,
    )

    trainer = Seq2SeqTrainer(
        model=model,
        args=args,
        train_dataset=train_ds,
        eval_dataset=val_ds,
        processing_class=tokenizer,
        data_collator=DataCollatorForSeq2Seq(tokenizer=tokenizer, model=model),
    )

    trainer.train()
    metrics = trainer.evaluate()
    model_dir = ARTIFACT_DIR / "model"
    trainer.save_model(str(model_dir))
    tokenizer.save_pretrained(str(model_dir))
    (ARTIFACT_DIR / "metrics.json").write_text(json.dumps({k: float(v) for k, v in metrics.items() if isinstance(v, (int, float))}, indent=2), encoding="utf-8")
    print("Summarizer fine-tune complete")
    print(f"saved: {ARTIFACT_DIR}")


if __name__ == "__main__":
    main()
