from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Sequence
from typing import Any

from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score


def classification_metrics(y_true: Sequence[str], y_pred: Sequence[str]) -> dict[str, Any]:
    labels = sorted(set(y_true) | set(y_pred))
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
        "report": classification_report(y_true, y_pred, output_dict=True, zero_division=0),
        "confusion_matrix": confusion_matrix(y_true, y_pred, labels=labels).tolist(),
        "labels": labels,
    }


def _lcs_length(a: Sequence[str], b: Sequence[str]) -> int:
    previous = [0] * (len(b) + 1)
    for token_a in a:
        current = [0]
        for index, token_b in enumerate(b):
            if token_a == token_b:
                current.append(previous[index] + 1)
            else:
                current.append(max(current[-1], previous[index + 1]))
        previous = current
    return previous[-1]


def _simple_rouge(prediction: str, reference: str) -> dict[str, float]:
    pred_tokens = prediction.lower().split()
    ref_tokens = reference.lower().split()

    def f1(match: int, pred_count: int, ref_count: int) -> float:
        if not pred_count or not ref_count:
            return 0.0
        precision = match / pred_count
        recall = match / ref_count
        return 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)

    pred_uni, ref_uni = Counter(pred_tokens), Counter(ref_tokens)
    uni_match = sum((pred_uni & ref_uni).values())
    pred_bi = Counter(itertools.pairwise(pred_tokens))
    ref_bi = Counter(itertools.pairwise(ref_tokens))
    bi_match = sum((pred_bi & ref_bi).values())

    return {
        "rouge1": f1(uni_match, len(pred_tokens), len(ref_tokens)),
        "rouge2": f1(bi_match, max(len(pred_tokens) - 1, 0), max(len(ref_tokens) - 1, 0)),
        "rougeL": f1(_lcs_length(pred_tokens, ref_tokens), len(pred_tokens), len(ref_tokens)),
    }


def rouge_scores(predictions: Sequence[str], references: Sequence[str]) -> dict[str, float]:
    names = ("rouge1", "rouge2", "rougeL")
    if not predictions or not references:
        return {name: 0.0 for name in names}

    try:
        from rouge_score import rouge_scorer  # type: ignore
    except ImportError:
        scores = [_simple_rouge(pred, ref) for pred, ref in zip(predictions, references)]
    else:
        scorer = rouge_scorer.RougeScorer(list(names), use_stemmer=True)
        scores = [
            {name: scorer.score(ref, pred)[name].fmeasure for name in names}
            for pred, ref in zip(predictions, references)
        ]

    return {name: sum(score[name] for score in scores) / len(scores) for name in names}
