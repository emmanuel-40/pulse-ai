# PulseAI ML

This folder contains training/evaluation assets for PulseAI.

## Track A (category classifier)
- Goal: predict note category (`meeting`, `support`, `planning`, `personal`, `general`).
- Why: teaches the full ML lifecycle on a laptop-friendly task.
- Steps:
  1. Build/expand labeled dataset (`ml/data/notes_labeled.jsonl`)
  2. Train baseline (TF-IDF + Logistic Regression)
  3. Fine-tune tiny transformer classifier (DistilBERT/BERT-tiny)
  4. Evaluate (accuracy, precision/recall/F1, confusion matrix)
  5. Export model artifact + metrics
  6. Load best available model in `model-service` with rule fallback

## Track B (summarization fine-tuning)
- Small seq2seq fine-tuning experiment (CPU-friendly settings, small dataset).

## Track C (LLM/RAG/Agent)
- Embeddings + pgvector RAG
- Groq LLM grounded Q&A
- LangGraph tool-using agent with guardrails

## Correct evaluation flow (avoid leakage / memorising training data)

```mermaid
flowchart LR
  D["Labeled data"] --> S["Split first<br/>70 / 15 / 15"]
  S --> T["Train split"]
  S --> V["Validation split"]
  S --> TE["Test split, sealed"]
  T --> FIT["Fit preprocessing on train only"]
  FIT --> TR["Train model on train only"]
  TR --> V
  V --> PICK["Pick checkpoint and settings"]
  PICK --> TE
  TE --> REP["One final report"]
```

Follow this order every time you train or change a model:

1. **Split first, before fitting anything.** Use a stratified 70/15/15 train/validation/test split. `train_category_baseline.py` writes the ids to `artifacts/category_baseline/split.json`.
2. **Fit preprocessing on train only.** TF-IDF, tokenizers, scalers and encoders must be fitted on train, then only *transform* validation/test. The baseline `Pipeline` does this correctly.
3. **Train on train only.** Never feed validation or test rows into gradient updates.
4. **Tune on validation only.** Choose epoch count, learning rate and checkpoint using validation metrics (early stopping is recommended). Do not pick the checkpoint using test results.
5. **Evaluate once on test.** Accuracy + **macro F1** + per-class report + confusion matrix for classification; ROUGE for summaries. This is the honest estimate.
6. **If you change anything after seeing test results, the test set is contaminated**: collect a new held-out set before reporting again.
7. **Check for leakage:** no duplicate/near-duplicate text across splits, no labels derived from features, no tokenizer/vectorizer fitted on the full dataset, no summary text leaking into the input.
8. **Report the baseline alongside the transformer.** A fancier model is not better unless its test score clearly beats the baseline.
9. **Class imbalance:** stratify splits and prefer macro F1 over raw accuracy; inspect per-class F1 and the confusion matrix.

Run `python evaluate.py --url http://127.0.0.1:8001` to compare the saved baseline with the served model on **both** validation and test ids, compute ROUGE on validation and test summaries, and check for exact text overlap between splits. It writes `artifacts/evaluation.json`.

### Validation vs test

- **Validation** is used during training to choose the checkpoint and stop early. It is safe to look at repeatedly.
- **Test** is sealed until the final comparison. If you change the model after reading test results, replace the test set before reporting again.
- `evaluate.py` reports both so overfitting is obvious: high validation with low test means the model memorised training data.
- Summaries are scored with ROUGE-1/2/L. The `long only` rows show the fine-tuned path; short notes intentionally use extractive rules.

### Reproducible training commands

Run from the `pulseai` root, using the backend virtual environment:

```powershell
..\backend\.venv\Scripts\python.exe ml\data\build_dataset.py
..\backend\.venv\Scripts\python.exe ml\data\build_summaries_dataset.py
..\backend\.venv\Scripts\python.exe ml\training\train_category_baseline.py
..\backend\.venv\Scripts\python.exe ml\training\finetune_category_transformer.py
..\backend\.venv\Scripts\python.exe ml\training\finetune_summarizer.py
..\backend\.venv\Scripts\python.exe ml\evaluate.py --url http://127.0.0.1:8001
```

Current dataset sizes: 500 category notes (100 per class, 350/75/75 split) and 120 summary pairs (84/18/18 split). Both transformers use fixed seed 42, validation-based early stopping with patience 2, and save the best checkpoint only.

### What macro F1 means

Precision asks "of everything predicted as this class, how many were right?" Recall asks "of everything that actually is this class, how many did we find?" F1 is their harmonic mean. **Macro F1** averages F1 across all classes equally, so a weak minority class cannot hide behind a strong majority class. Prefer it over accuracy when comparing models here.

## Serving paths in production

```mermaid
flowchart TD
  N["Saved note"] --> L{"Length >= 25 words?"}
  L -->|no| X["Extractive summary"]
  L -->|yes| FT["Fine-tuned T5"]
  FT --> OK{"Usable output?"}
  OK -->|yes| S["Summary"]
  OK -->|no| PRE["Optional pretrained summarizer"]
  PRE --> S
  X --> S

  N --> C{"Category"}
  C --> CT["Fine-tuned transformer"]
  CT --> COK{"Usable output?"}
  COK -->|yes| CAT["Category"]
  COK -->|no| BASE["Sklearn baseline"]
  BASE --> CAT
  CAT --> RULES["Keyword and action rules"]
  RULES --> OUT["Stored analysis"]
  S --> OUT
```

Action items and keywords stay deterministic on purpose. Embeddings come from `/embed`, with a hash-vector fallback only when the model service is unreachable.

## Current verified results

Saved by `evaluate.py` in `artifacts/evaluation.json` after the 500-note / 120-summary retraining run.

![PulseAI ML evaluation chart](evaluation/metrics-chart.svg)

### Category (Track A)

| Model | Validation accuracy | Validation macro F1 | Test accuracy | Test macro F1 |
|---|---:|---:|---:|---:|
| TF-IDF + Logistic Regression | 0.920 | 0.919 | 0.880 | 0.878 |
| Fine-tuned DistilBERT | 0.987 | 0.987 | 0.987 | 0.987 |

The transformer improves held-out macro F1 by about **0.108** and is the correct model to serve. Validation macro F1 stopped improving by epoch 4, early stopping fired, and the best validation checkpoint was loaded before the sealed test evaluation.

### Summaries (Track B)

| Split | Fine-tuned ROUGE-L | Extractive baseline ROUGE-L |
|---|---:|---:|
| Validation, long notes only | 0.480 | 0.438 |
| Test, long notes only | 0.308 | 0.406 |

The fine-tuned model wins on validation but **loses on the sealed test split**. With only 6 long test examples, this is not enough evidence to promote it over the extractive rule. Treat it as a working fine-tuning demo, not a production summarizer. Improve it with hundreds of real, human-written summaries and rerun the same evaluation before claiming quality.

This is exactly why validation and test are kept separate: a model can look better during tuning and still fail on unseen data.
