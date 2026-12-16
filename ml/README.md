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
